"""Certified lower bound: two-index LP relaxation with valid cutting planes.

Model (one set of orders; one day, or all week pooled for the flex bound)
--------------------------------------------------------------------------
Variables  x_ij in [0,1]  for each pair of orders i<j a legal route could join,
           x_0i in [0,2]  for the depot link of order i (2 = a one-stop route).
Objective  min  sum_e miles_e * x_e
Rows       degree:  every order has exactly two route ends      x(delta(i)) = 2
           depot:   at least two depot links per route          x(delta(0)) >= 2*K_min
           cuts:    any group S of orders is entered by at least r(S) routes
                                                                 x(delta(S)) >= 2*r(S)

Why every row is valid (holds for every legal schedule):
  * degree/depot: each order is served once by one route; each route leaves and
    returns to the DC once. K_min = fewest routes that can carry the day's cube
    and unload time (bounds.simple.fleet_bound).
  * r(S): let c = x(delta(S))/2 be the number of route segments inside S, and
    k <= c the number of routes that touch S. The segments are c disjoint paths
    covering S, so their driving is at least F_c = MST(S) minus its c-1 longest
    edges (min spanning forest with c trees; no triangle inequality needed).
    Each touching route also drives at least two depot legs, together at least
    D_k = the 2k smallest shortest-path depot distances in S (each order twice).
    A legal schedule must therefore satisfy
        cube:    k_st + ceil((cube(S) - 1,400*k_st)^+ / 3,200) <= k <= c
                 (k_st = ceil(ST cube(S) / 1,400); ST orders ride 1,400 ft3 trucks)
        window:  c * 10 h  >= unload(S) + drive(F_c)
        drive:   max_{k<=c} [k * 11 h - drive(D_k)]            >= drive(F_c)
        duty:    max_{k<=c} [k * 14 h - drive(D_k)] - unload(S) >= drive(F_c)
    and r(S) is the smallest c meeting all four (each side is monotone in c).
  * edge elimination: x_ij is left out only if NO legal route can contain i and
    j next to each other. Drive time is measured with shortest-path distances
    over the whole road matrix (the matrix breaks the triangle inequality, so the
    direct entry is not a safe lower bound).
  * forbidden pairs (pooled flex bound only): two visits of the same store must
    fall on different days, so their orders never share a route.
Dropping integrality, the remaining rules (exact clocks, single shift beyond
the edge test) and any cut not yet found only enlarges the feasible set, so the
LP optimum after EVERY round of cuts is a valid lower bound, and it can only rise.

Cut separation is heuristic (connected components + greedy growth); a missed
cut weakens the bound but never invalidates it.
"""

from __future__ import annotations

import math
import time

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp
from scipy.sparse import coo_matrix

from nhg_vrp.problem.data import DS_PER_MILE, Instance
from nhg_vrp.problem.model import DRIVE, DUTY, WINDOW, Limits, route_feasible
from nhg_vrp.bounds.simple import fleet_bound


def shortest_paths(inst: Instance) -> np.ndarray:
    """All-pairs shortest road miles over every zip in the matrix (Floyd-Warshall)."""
    D = np.array(inst.dist, dtype=float)
    for k in range(len(D)):
        D = np.minimum(D, D[:, [k]] + D[[k], :])
    return D


class CutLP:
    """Cutting-plane LP lower bound for one day's orders (two-index formulation, HiGHS).

    Build it, then call run(): each round solves the LP, finds violated r(S) cuts, adds them and
    resolves. Every round's value is a valid lower bound on the day's miles.
    """

    def __init__(
        self,
        inst: Instance,
        orders: list[int],
        L: Limits | None = None,
        forbidden: set | None = None,
        sp: np.ndarray | None = None,
    ):
        self.inst, self.orders = inst, list(orders)
        self.L = L or Limits(margin_ds=0)
        n = self.n = len(self.orders)
        sp = shortest_paths(inst) if sp is None else sp
        node = [inst.order_node[o] for o in self.orders]
        dep = inst.depot
        self.st = [inst.is_st(o) for o in self.orders]
        self.dm = [[inst.d(a, b) for b in self.orders] for a in self.orders]
        self.sp0 = [float(sp[dep][node[i]]) for i in range(n)]
        self._r_cache = {}
        self.q = [inst.order_cube[o] for o in self.orders]
        self.u = [inst.order_unload_st[o] if s else inst.order_unload[o] for o, s in zip(self.orders, self.st)]
        self.u_st = [inst.order_unload_st[o] for o in self.orders]
        d = inst.d
        forbidden = forbidden or set()
        # ---- variables: depot links first, then legal order pairs
        self.edges = [(-1, i) for i in range(n)]
        self.cost = [d(0, o) for o in self.orders]
        for i in range(n):
            for j in range(i + 1, n):
                if (self.orders[i], self.orders[j]) in forbidden:
                    continue
                if self._pair_legal(i, j, sp, node, dep):
                    self.edges.append((i, j))
                    self.cost.append(d(self.orders[i], self.orders[j]))
        self.m = len(self.edges)
        self.k_min = fleet_bound(inst, self.orders, self.L)["k_min"]
        self.cuts: list[tuple[frozenset, int]] = []
        self.path_cuts: list[tuple[list[int], int]] = []  # (edge indices, max edges usable)
        self.edge_index = {e: k for k, e in enumerate(self.edges)}
        self.inc = [[] for _ in range(n)]  # edge indices touching each order
        for k, (i, j) in enumerate(self.edges):
            if i >= 0:
                self.inc[i].append(k)
            self.inc[j].append(k)

    def _pair_legal(self, i, j, sp, node, dep) -> bool:
        """True if orders i and j could ever be adjacent on one legal route (cube, window, drive, duty)."""
        L, M = self.L, DS_PER_MILE
        st = self.st[i] or self.st[j]
        cap = L.st_cap if st else L.cap
        if self.q[i] + self.q[j] > cap:
            return False
        ui, uj = (self.u_st[i], self.u_st[j]) if st else (self.u[i], self.u[j])
        dij = self.inst.d(self.orders[i], self.orders[j])
        if M * dij + ui + uj > WINDOW:
            return False
        for a, b in ((i, j), (j, i)):
            drive = M * (sp[dep][node[a]] + dij + sp[node[b]][dep])
            if drive <= DRIVE and drive + ui + uj <= DUTY:
                return True
        return False

    # ------------------------------------------------------------- the LP
    def _mst_edges(self, S):
        """Edge weights of a minimum spanning tree of S (Prim), longest first."""
        S = list(S)
        if len(S) < 2:
            return []
        dm = self.dm
        best = {v: dm[S[0]][v] for v in S[1:]}
        out = []
        while best:
            v = min(best, key=best.get)
            out.append(best.pop(v))
            for w in best:
                if dm[v][w] < best[w]:
                    best[w] = dm[v][w]
        return sorted(out, reverse=True)

    def r(self, S) -> int:
        """Fewest route pieces any legal plan needs to serve the order set S (cached); see the module docstring."""
        fs = frozenset(S)
        hit = self._r_cache.get(fs)
        if hit is not None:
            return hit
        M = DS_PER_MILE
        cube = sum(self.q[i] for i in fs)
        st_cube = sum(self.q[i] for i in fs if self.st[i])
        k_st = math.ceil(st_cube / self.L.st_cap) if st_cube else 0
        k_cube = max(1, k_st + math.ceil(max(0, cube - self.L.st_cap * k_st) / self.L.cap))
        unload = sum(self.u[i] for i in fs)
        mst = self._mst_edges(fs)
        tot = sum(mst)
        legs = sorted([self.sp0[i] for i in fs] * 2)
        F, best_drive, best_duty, c = tot, -math.inf, -math.inf, 0
        while True:
            c += 1
            if c > 1:
                F -= mst[c - 2] if c - 2 < len(mst) else 0
            if c > len(fs):  # cannot happen for legal data; stay valid
                break
            Dk = sum(legs[: 2 * c])
            best_drive = max(best_drive, c * DRIVE - M * Dk)
            best_duty = max(best_duty, c * DUTY - M * Dk)
            if c >= k_cube and c * WINDOW >= unload + M * F and best_drive >= M * F and best_duty - unload >= M * F:
                break
        self._r_cache[fs] = c
        return c

    def _matrices(self):
        """Assemble the LP: degree equalities, depot-degree and cut inequalities, variable bounds."""
        n, m = self.n, self.m
        rows, cols, vals = [], [], []
        for i in range(n):
            for k in self.inc[i]:
                rows.append(i)
                cols.append(k)
                vals.append(1.0)
        A_eq = coo_matrix((vals, (rows, cols)), shape=(n, m)).tocsr()
        b_eq = np.full(n, 2.0)
        ub_rows, ub_cols, ub_vals, b_ub = [], [], [], []
        # depot: sum x_0i >= 2 K_min
        for i in range(n):
            ub_rows.append(0)
            ub_cols.append(i)
            ub_vals.append(-1.0)
        b_ub.append(-2.0 * self.k_min)
        for c, (S, rhs) in enumerate(self.cuts, start=1):
            for k in self._delta(S):
                ub_rows.append(c)
                ub_cols.append(k)
                ub_vals.append(-1.0)
            b_ub.append(-2.0 * rhs)
        c = len(b_ub)
        for ks, rhs in self.path_cuts:  # sum of these edges <= rhs
            for k in ks:
                ub_rows.append(c)
                ub_cols.append(k)
                ub_vals.append(1.0)
            b_ub.append(float(rhs))
            c += 1
        A_ub = coo_matrix((ub_vals, (ub_rows, ub_cols)), shape=(len(b_ub), m)).tocsr()
        ub = np.array([2.0 if i < 0 else 1.0 for i, _ in self.edges])
        return A_eq, b_eq, A_ub, np.array(b_ub), ub

    def solve(self):
        """Solve the current LP with HiGHS; returns (objective, x). Raises RuntimeError if HiGHS fails."""
        A_eq, b_eq, A_ub, b_ub, ub = self._matrices()
        res = linprog(
            np.array(self.cost, float),
            A_ub=A_ub,
            b_ub=b_ub,
            A_eq=A_eq,
            b_eq=b_eq,
            bounds=list(zip(np.zeros(self.m), ub)),
            method="highs",
        )
        if res.status != 0:
            raise RuntimeError(res.message)
        return res.fun, res.x

    def _delta(self, S):
        """Indices of the LP variables on edges that cross the boundary of order set S (incl. depot edges)."""
        out = []
        for k, (i, j) in enumerate(self.edges):
            if (i < 0 and j in S) or (i >= 0 and ((i in S) != (j in S))):
                out.append(k)
        return out

    # ------------------------------------------------------ cut separation
    def separate(self, x, max_cuts=60, eps=1e-6):
        """Search the LP solution x for violated cuts x(delta(S)) >= 2 r(S); return up to max_cuts new sets S."""
        n = self.n
        w = [[0.0] * n for _ in range(n)]
        dep = [0.0] * n
        for k, (i, j) in enumerate(self.edges):
            if x[k] <= eps:
                continue
            if i < 0:
                dep[j] += x[k]
            else:
                w[i][j] += x[k]
                w[j][i] += x[k]
        have = {S for S, _ in self.cuts}
        found = {}

        def check(S):
            """Record S as a new cut if x crosses its boundary less often than 2 r(S) requires."""
            fs = frozenset(S)
            if fs in have or fs in found or len(fs) == n and self.k_min * 2 >= 2 * self.r(fs):
                return
            inside = sum(w[i][j] for i in fs for j in fs if i < j)
            cross = 2 * len(fs) - 2 * inside  # x(delta(S)) = 2|S| - 2 x(E(S))
            rhs = self.r(fs)
            if cross < 2 * rhs - 1e-6:
                found[fs] = (2 * rhs - cross, rhs)

        # connected components of the support graph
        seen = [False] * n
        for s in range(n):
            if seen[s]:
                continue
            comp, stack = [], [s]
            seen[s] = True
            while stack:
                a = stack.pop()
                comp.append(a)
                for b in range(n):
                    if not seen[b] and w[a][b] > eps:
                        seen[b] = True
                        stack.append(b)
            check(comp)
        # greedy growth from every seed: add the order most connected to S
        for s in range(n):
            S, conn = [s], list(w[s])
            inS = [False] * n
            inS[s] = True
            for _ in range(n - 1):
                b = max((j for j in range(n) if not inS[j]), key=lambda j: conn[j], default=None)
                if b is None or conn[b] <= eps:
                    break
                S.append(b)
                inS[b] = True
                for j in range(n):
                    conn[j] += w[b][j]
                check(S)
        # geographic families: each order with its nearest neighbours, and every
        # "farther than X from the DC" group (where the drive limits bind)
        for s0 in range(n):
            near = sorted(range(n), key=lambda j: (self.dm[s0][j], j))
            for m in range(2, min(n, 21)):
                check(near[:m])
        far = sorted(range(n), key=lambda i: -self.sp0[i])
        for m in range(1, n):
            check(far[:m])
        best = sorted(found.items(), key=lambda kv: -kv[1][0])[:max_cuts]
        return [(S, rhs) for S, (_, rhs) in best]

    # ------------------------------------------------ integer strengthening
    def solve_mip(self, time_limit=60.0):
        """Integer version of the same relaxation. Still a relaxation (cuts only
        remove illegal schedules), so its optimum -- or HiGHS's proven dual bound
        when stopped early -- is a valid lower bound."""
        A_eq, b_eq, A_ub, b_ub, ub = self._matrices()
        cons = [LinearConstraint(A_eq, b_eq, b_eq), LinearConstraint(A_ub, -np.inf, b_ub)]
        r = milp(
            np.array(self.cost, float),
            constraints=cons,
            integrality=np.ones(self.m),
            bounds=Bounds(np.zeros(self.m), ub),
            options={"time_limit": time_limit},
        )
        dual = getattr(r, "mip_dual_bound", None)
        if r.x is None:
            return None, dual, None, r.status
        return float(r.fun), (dual if dual is not None else float(r.fun)), np.round(r.x).astype(int), r.status

    def routes_of(self, x):
        """Decompose an integer solution into depot routes and depot-free cycles."""
        n = self.n
        adj = [[] for _ in range(n)]
        starts = []
        for k, (i, j) in enumerate(self.edges):
            for _ in range(int(x[k])):
                if i < 0:
                    starts.append(j)
                else:
                    adj[i].append(j)
                    adj[j].append(i)
        used = [False] * n
        routes = []
        ends = list(starts)
        while ends:
            a = ends.pop()
            if used[a]:
                continue
            path, prev = [a], None
            used[a] = True
            cur = a
            while True:
                nxt = [b for b in adj[cur] if b != prev and not used[b]]
                if not nxt:
                    break
                prev, cur = cur, nxt[0]
                used[cur] = True
                path.append(cur)
            routes.append(path)
            if path[-1] in ends:
                ends.remove(path[-1])
        cycles = []
        for s0 in range(n):
            if not used[s0]:
                comp, stack = [], [s0]
                used[s0] = True
                while stack:
                    a = stack.pop()
                    comp.append(a)
                    for b in adj[a]:
                        if not used[b]:
                            used[b] = True
                            stack.append(b)
                cycles.append(comp)
        return routes, cycles

    def exact_cuts(self, x):
        """Cuts that every legal schedule satisfies but this integer x violates."""
        routes, cycles = self.routes_of(x)
        new_sets, new_paths, illegal = [], [], 0
        for S in cycles:  # subtour away from the DC
            new_sets.append((frozenset(S), self.r(S)))
        for p in routes:
            if self.r(p) >= 2:  # too much cube/unload for one route
                new_sets.append((frozenset(p), self.r(p)))
                illegal += 1
                continue
            seq = [self.orders[i] for i in p]
            if route_feasible(self.inst, seq, self.L) or route_feasible(self.inst, seq[::-1], self.L):
                continue
            illegal += 1
            # shortest stretch whose unloads + internal drive exceed the 10 h window
            # (direction-free, so no legal route can contain it)
            cut = None
            for length in range(2, len(p) + 1):
                for a in range(0, len(p) - length + 1):
                    sub = p[a : a + length]
                    st = any(self.st[i] for i in sub)
                    unl = sum((self.u_st[i] if st else self.u[i]) for i in sub)
                    drv = sum(self.inst.d(self.orders[sub[t]], self.orders[sub[t + 1]]) for t in range(length - 1))
                    if unl + DS_PER_MILE * drv > WINDOW:
                        ks = [
                            self.edge_index[(min(sub[t], sub[t + 1]), max(sub[t], sub[t + 1]))]
                            for t in range(length - 1)
                        ]
                        cut = (ks, length - 2)
                        break
                if cut:
                    break
            if cut is None:  # forbid this exact route
                ks = [self.edge_index[(-1, p[0])], self.edge_index[(-1, p[-1])]]
                ks += [self.edge_index[(min(a, b), max(a, b))] for a, b in zip(p, p[1:])]
                cut = (ks, len(ks) - 1)
            new_paths.append(cut)
        return new_sets, new_paths, illegal, routes

    def run_mip(self, rounds=40, mip_time=60.0, time_limit=900.0, t0=None, traj=None, log=None):
        """Iterate: integer solve -> exact cuts, until the solution is a legal plan
        (then LB = that plan's miles = the day's optimum) or time runs out."""
        t0 = t0 or time.perf_counter()
        traj = traj if traj is not None else []
        best_lb, status, legal_plan = None, "time_limit", None
        for rnd in range(1, rounds + 1):
            obj, dual, x, st = self.solve_mip(mip_time)
            if dual is not None:
                best_lb = dual if best_lb is None else max(best_lb, dual)
                traj.append((time.perf_counter() - t0, best_lb))
            if x is None:
                break
            sets, paths, illegal, routes = self.exact_cuts(x)
            if log:
                log(
                    f"    MIP {rnd:3d}  LB {best_lb:9.2f}  obj {obj:9.2f}  illegal routes {illegal}  "
                    f"+{len(sets)} set cuts +{len(paths)} path cuts"
                )
            if not sets and not paths:
                if st == 0:  # proven optimal integer solution, all legal
                    status = "optimal"
                    legal_plan = [[self.orders[i] for i in p] for p in routes]
                    best_lb = max(best_lb, obj)
                break
            self.cuts.extend(sets)
            self.path_cuts.extend(paths)
            if time.perf_counter() - t0 > time_limit:
                break
        return {"lb": best_lb, "status": status, "plan": legal_plan, "trajectory": traj}

    def run(self, max_rounds=200, time_limit=600.0, log=None):
        """Cutting-plane loop until no violated cut is found or time runs out.

        Returns lb (best bound), trajectory [(seconds, bound)], cuts, rounds, edges, status, x.
        """
        t0 = time.perf_counter()
        traj = []
        lb = None
        status = "time_limit"
        for rnd in range(1, max_rounds + 1):
            z, x = self.solve()
            lb = z
            traj.append((time.perf_counter() - t0, z))
            new = self.separate(x)
            if log:
                log(f"    round {rnd:3d}  LB {z:9.2f}  cuts {len(self.cuts):4d}  +{len(new)}")
            if not new:
                status = "no_violated_cut_found"
                break
            self.cuts.extend(new)
            if time.perf_counter() - t0 > time_limit:
                break
        return {
            "lb": lb,
            "trajectory": traj,
            "cuts": len(self.cuts),
            "rounds": rnd,
            "edges": self.m,
            "status": status,
            "sec": time.perf_counter() - t0,
            "x": x,
        }
