"""Pricing for column generation: find routes with negative reduced cost.

Reduced cost of a route r:  c_r - sum_{i in r} pi_i   (pi = covering duals >= 0).

ng-route relaxation (Baldacci, Mingozzi & Roberti 2011): every order i has a
neighbourhood N_i (itself + its `ng` nearest orders). A label remembers which
of the recently visited orders are still "in memory"; it may not revisit an
order in memory, but may revisit one that has been forgotten. Every legal
(elementary) route is an ng-route, so pricing over ng-routes searches a
*superset* of the real routes: the LP bound stays valid, only possibly weaker.

Resources (all integer deciseconds, all only increase along a route, exactly
the four O(1) tests of vrp/model.py, without the 60 s safety margin so the
bound holds for the true rules):
    cube   <= capacity
    T      = internal drive + unloads          <= 10 h   (08:00 -> 18:00)
    duty   = drive to first stop + T           <= 14 h
    drive  = drive to first stop + internal    <= 11 h
and, on returning to the DC (single shift): drive + return <= 11 h and
duty + return <= 14 h.

Label A dominates label B at the same order if A is no worse on reduced cost
and on every resource, and A's memory is a subset of B's (so A may extend
everywhere B may). Exact mode keeps every non-dominated label, so its result
is the true minimum over all ng-routes; heuristic mode keeps only the
`max_labels` cheapest labels per order (fast, used to find columns, never to
certify a bound).
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from nhg_vrp.problem.data import DS_PER_H, DS_PER_MILE, Instance
from nhg_vrp.problem.model import DRIVE, DUTY, WINDOW


@dataclass
class VehicleSpec:
    name: str
    cap: int
    unload: dict          # order -> unload ds for this vehicle type
    allowed: list         # orders this vehicle may carry


class DayGraph:
    """Distances and ng-neighbourhoods for one day's orders."""

    def __init__(self, inst: Instance, orders: list[int], ng: int = 8):
        self.orders = list(orders)
        n = len(self.orders)
        self.n = n
        d = inst.d
        self.d0 = [d(0, o) for o in self.orders]
        self.dret = [d(o, 0) for o in self.orders]
        self.dm = [[d(a, b) for b in self.orders] for a in self.orders]
        self.cube = [inst.order_cube[o] for o in self.orders]
        self.ngmask = []
        for i in range(n):
            near = sorted((j for j in range(n) if j != i), key=lambda j: (self.dm[i][j], j))[:ng]
            m = 1 << i
            for j in near:
                m |= 1 << j
            self.ngmask.append(m)


def price(g: DayGraph, spec: VehicleSpec, pi: list[float], inst: Instance, exact: bool = True,
          max_labels: int = 30, max_cols: int = 60, eps: float = 1e-6,
          window: int = WINDOW, drive_lim: int = DRIVE, duty_lim: int = DUTY,
          label_cap: int | None = None, stats: dict | None = None):
    """Return (min_reduced_cost, columns). Columns are (cost_miles, [idx,...]).
    In exact mode min_reduced_cost is the true minimum over all ng-routes of this
    vehicle type (or 0 if none is negative)."""
    n = g.n
    allowed = set(spec.allowed)
    idx_ok = [g.orders[i] in allowed for i in range(n)]
    unl = [spec.unload[o] for o in g.orders]
    cap = spec.cap
    dm, d0, dret, cube = g.dm, g.d0, g.dret, g.cube
    M = DS_PER_MILE
    # Completion bound (keeps exactness): entering order j costs at least
    # delta_j = (cheapest edge into j) - pi_j in reduced cost. From any label the
    # remaining reduced cost is at least the most negative total of deltas that
    # fits in the remaining cube (fractional knapsack), and likewise in the
    # remaining 10 h window. The return leg adds >= 0. A label whose rc plus the
    # larger (less negative) of the two bounds is >= 0 can never close with
    # negative reduced cost, so it is discarded without losing exactness.
    min_in = [min([d0[j]] + [dm[k][j] for k in range(n) if k != j]) for j in range(n)]
    gain = sorted(((min_in[j] - pi[j], j) for j in range(n)
                   if idx_ok[j] and min_in[j] - pi[j] < 0), key=lambda t: t[0])
    by_cube = sorted(gain, key=lambda t: t[0] / max(1, cube[t[1]]))
    by_time = sorted(gain, key=lambda t: t[0] / max(1, unl[t[1]]))

    def completion_lb(cu, T):
        def frac(items, room, w):
            tot = 0.0
            for dl, j in items:
                if room <= 0:
                    break
                wj = w[j]
                if wj <= room:
                    tot += dl
                    room -= wj
                else:
                    tot += dl * room / wj
                    room = 0
            return tot
        return max(frac(by_cube, cap - cu, cube), frac(by_time, window - T, unl))

    buckets = [[] for _ in range(n)]   # non-dominated labels per node
    q = deque()
    best = {}                          # node-multiset key -> (rc, cost, path)
    rc_min = 0.0

    # label: [rc, cube, T, duty, drive, mem, node, miles, path, alive]
    def push(lab):
        if lab[0] + completion_lb(lab[1], lab[2]) >= -eps and lab[0] + g.dret[lab[6]] >= -eps:
            return
        j = lab[6]
        b = buckets[j]
        rc, cu, T, du, dr, mem = lab[0], lab[1], lab[2], lab[3], lab[4], lab[5]
        for o in b:
            if (o[0] <= rc + 1e-9 and o[1] <= cu and o[2] <= T and o[3] <= du and o[4] <= dr
                    and (o[5] & ~mem) == 0):
                return
        keep = []
        for o in b:
            if (rc <= o[0] + 1e-9 and cu <= o[1] and T <= o[2] and du <= o[3] and dr <= o[4]
                    and (mem & ~o[5]) == 0):
                o[9] = False
            else:
                keep.append(o)
        keep.append(lab)
        if not exact and len(keep) > max_labels:
            keep.sort(key=lambda x: x[0])
            for o in keep[max_labels:]:
                o[9] = False
            keep = keep[:max_labels]
            if not lab[9]:
                buckets[j] = keep
                return
        buckets[j] = keep
        q.append(lab)

    for j in range(n):
        if not idx_ok[j] or cube[j] > cap:
            continue
        T = unl[j]
        du = M * d0[j] + T
        dr = M * d0[j]
        if T > window or du > duty_lim or dr > drive_lim:
            continue
        push([d0[j] - pi[j], cube[j], T, du, dr, 1 << j, j, d0[j], (j,), True])

    n_labels = 0
    while q:
        n_labels += 1
        if label_cap and n_labels > label_cap:
            if stats is not None:
                stats["aborted"] = True
            break
        lab = q.popleft()
        if not lab[9]:
            continue
        rc, cu, T, du, dr, mem, i, miles, path, _ = lab
        # close the route
        back = dret[i]
        if dr + M * back <= drive_lim and du + M * back <= duty_lim:
            rcc = rc + back
            if rcc < -eps:
                key = tuple(sorted(path))
                if key not in best or best[key][0] > rcc:
                    best[key] = (rcc, miles + back, path)
                if rcc < rc_min:
                    rc_min = rcc
        row = dm[i]
        for j in range(n):
            if not idx_ok[j] or (mem >> j) & 1:
                continue
            cj = cu + cube[j]
            if cj > cap:
                continue
            leg = row[j]
            T2 = T + M * leg + unl[j]
            if T2 > window:
                continue
            du2 = du + M * leg + unl[j]
            if du2 > duty_lim:
                continue
            dr2 = dr + M * leg
            if dr2 > drive_lim:
                continue
            push([rc + leg - pi[j], cj, T2, du2, dr2, (mem & g.ngmask[j]) | (1 << j), j,
                  miles + leg, path + (j,), True])

    if stats is not None:
        stats["labels"] = n_labels
    cols = sorted(best.values(), key=lambda x: x[0])[:max_cols]
    return rc_min, [(c, list(p)) for _, c, p in cols]
