"""Column generation lower bound for one day (set-covering LP over legal routes).

Master LP (restricted to the columns found so far):
    min  sum_r c_r x_r   s.t.  sum_r a_ir x_r >= 1  for every order i,   x >= 0
Covering (>= 1) instead of partitioning (= 1) only enlarges the feasible set, so
its optimum is still a lower bound; it also keeps the duals pi >= 0.

Certified bound. Let rc* be the exact minimum reduced cost over *all* ng-routes
(pricing.price(exact=True)). For any integer schedule x with K routes,
    sum c_r x_r = sum (rc_r + sum_i a_ir pi_i) x_r >= K * rc* + sum_i pi_i,
so  LB = z_RMP + U * min(0, rc*)  with U >= K. We use U = number of orders that
day (every route serves at least one order). When rc* >= 0 the LP is solved and
LB = z_RMP, the LP relaxation value.

Heuristic pricing (few labels per order) generates most columns quickly; exact
pricing is only needed to certify. Every label/route relaxation errs on the side
of *more* routes, so the bound is valid for the true rules (no safety margin).
"""
from __future__ import annotations

import time

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp

from nhg_vrp.problem.data import Instance
from nhg_vrp.problem.model import Limits
from pricing import DayGraph, VehicleSpec, price
from nhg_vrp.bounds.simple import two_edge_bound


def vehicle_specs(inst: Instance, orders: list[int], L: Limits) -> list[VehicleSpec]:
    if not inst.mixed_fleet:
        return [VehicleSpec("Van", L.cap, inst.order_unload, list(orders))]
    return [VehicleSpec("Van", L.cap, inst.order_unload, [o for o in orders if not inst.is_st(o)]),
            VehicleSpec("ST", L.st_cap, inst.order_unload_st, list(orders))]


def _solve_master(cols, n):
    m = len(cols)
    A = np.zeros((n, m))
    for k, (_, _, idx) in enumerate(cols):
        for i in idx:
            A[i, k] += 1
    c = np.array([cost for cost, _, _ in cols], dtype=float)
    res = linprog(c, A_ub=-A, b_ub=-np.ones(n), bounds=(0, None), method="highs")
    if res.status != 0:
        raise RuntimeError(res.message)
    pi = list(np.maximum(0.0, -res.ineqlin.marginals))
    return res.fun, pi, res.x


def column_generation(inst: Instance, orders: list[int], ub_routes: list[list[int]] | None = None,
                      ng: int = 8, heur_labels: int = 30, time_limit: float = 1800.0,
                      exact_every: int = 0, log=None, L: Limits | None = None):
    """Returns dict with lb (certified), lp (last master value), trajectory, columns, status."""
    L = L or Limits(margin_ds=0)
    t0 = time.perf_counter()
    g = DayGraph(inst, orders, ng)
    pos = {o: i for i, o in enumerate(g.orders)}
    specs = vehicle_specs(inst, orders, L)
    cols, seen = [], {}

    def add(spec_name, cost, idx):
        key = (spec_name, tuple(sorted(idx)))
        if key in seen and cols[seen[key]][0] <= cost:
            return False
        if key in seen:
            cols[seen[key]] = (cost, spec_name, list(idx))
        else:
            seen[key] = len(cols)
            cols.append((cost, spec_name, list(idx)))
        return True

    for o in orders:  # out-and-back columns keep the master feasible
        sp = "ST" if inst.is_st(o) else "Van"
        add(sp, g.d0[pos[o]] + g.dret[pos[o]], [pos[o]])
    for r in ub_routes or []:
        miles = g.d0[pos[r[0]]] + g.dret[pos[r[-1]]] + sum(g.dm[pos[a]][pos[b]] for a, b in zip(r, r[1:]))
        sp = "ST" if any(inst.is_st(o) for o in r) else "Van"
        add(sp, miles, [pos[o] for o in r])

    simple = two_edge_bound(inst, orders, L)["lb"]
    lb = simple
    traj = [(time.perf_counter() - t0, None, lb)]
    U = len(orders)
    it, status, z = 0, "time_limit", None
    while time.perf_counter() - t0 < time_limit:
        it += 1
        z, pi, _ = _solve_master(cols, g.n)
        added = 0
        for sp in specs:
            _, new = price(g, sp, pi, inst, exact=False, max_labels=heur_labels)
            for cost, idx in new:
                added += add(sp.name, cost, idx)
        do_exact = added == 0 or (exact_every and it % exact_every == 0)
        rc_star = None
        if do_exact:
            rc_star = 0.0
            for sp in specs:
                rcs, new = price(g, sp, pi, inst, exact=True)
                rc_star = min(rc_star, rcs)
                for cost, idx in new:
                    added += add(sp.name, cost, idx)
            lb = max(lb, z + U * min(0.0, rc_star))
        traj.append((time.perf_counter() - t0, z, lb))
        if log:
            log(f"    it {it:3d}  z_LP {z:8.2f}  cols {len(cols):5d}  added {added:3d}"
                + (f"  exact rc* {rc_star:8.3f}  LB {lb:8.2f}" if rc_star is not None else ""))
        if do_exact and rc_star >= -1e-6:
            status = "optimal"
            lb = max(lb, z)
            traj[-1] = (traj[-1][0], z, lb)
            break
    return {"lb": lb, "lp": z, "simple_lb": simple, "status": status, "iters": it,
            "trajectory": traj, "columns": cols, "graph": g, "sec": time.perf_counter() - t0}


def price_and_branch(res: dict, time_limit: float = 120.0):
    """Integer set partitioning over the generated elementary columns (a heuristic
    upper bound; not part of the lower-bound proof)."""
    g, cols = res["graph"], [c for c in res["columns"] if len(set(c[2])) == len(c[2])]
    n, m = g.n, len(cols)
    A = np.zeros((n, m))
    for k, (_, _, idx) in enumerate(cols):
        for i in idx:
            A[i, k] = 1
    c = np.array([x[0] for x in cols], dtype=float)
    r = milp(c, constraints=LinearConstraint(A, np.ones(n), np.ones(n)), integrality=np.ones(m),
             bounds=Bounds(0, 1), options={"time_limit": time_limit})
    if r.x is None:
        return None
    chosen = [cols[k] for k in range(m) if r.x[k] > 0.5]
    return {"miles": float(r.fun), "routes": [(spec, [g.orders[i] for i in idx]) for _, spec, idx in chosen],
            "mip_status": r.message}
