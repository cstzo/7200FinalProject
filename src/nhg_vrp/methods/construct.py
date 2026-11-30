"""Construction heuristics (the earlier attempts / baselines)."""

from __future__ import annotations

from nhg_vrp.problem.data import Instance
from nhg_vrp.problem.model import Limits, route_cost, route_feasible


def orient(inst: Instance, r: list[int], L: Limits) -> list[int] | None:
    """Return the feasible orientation of r (both cost the same; only the
    outbound leg counts against drive/duty limits). Prefers the direction with
    the shorter outbound leg. Returns None if neither direction is feasible."""
    cands = sorted([r, r[::-1]], key=lambda s: inst.d(0, s[0]))
    for s in cands:
        if route_feasible(inst, s, L):
            return s
    return None


def direct_shipping(inst: Instance, orders: list[int], L: Limits):
    """Baseline 0: one truck per order (out-and-back)."""
    routes = [[o] for o in orders]
    assert all(route_feasible(inst, r, L) for r in routes)
    return routes


def nearest_neighbor(inst: Instance, orders: list[int], L: Limits):
    """Baseline 1: sequential nearest-neighbour. Open a truck, keep driving to
    the nearest unserved store that keeps the route feasible, then return."""
    left = set(orders)
    routes = []
    while left:
        # start with the farthest remaining order (classic tie-in for far stores)
        cur = max(left, key=lambda o: (inst.d(0, o), -o))
        r = [cur]
        left.discard(cur)
        while True:
            best = None
            for o in sorted(left):
                cand = r + [o]
                if route_feasible(inst, cand, L):
                    key = (inst.d(r[-1], o), o)
                    if best is None or key < best[0]:
                        best = (key, o)
            if best is None:
                break
            r.append(best[1])
            left.discard(best[1])
        routes.append(r)
    return routes


def clarke_wright(inst: Instance, orders: list[int], L: Limits, lam: float = 1.0):
    """Baseline 2: parallel Clarke-Wright savings, s_ij = d0i + d0j - lam*dij.
    Merges are only accepted if some orientation of the merged route is feasible."""
    d = inst.d
    route_of = {o: i for i, o in enumerate(orders)}
    routes = {i: [o] for i, o in enumerate(orders)}
    sav = []
    for a in range(len(orders)):
        for b in range(a + 1, len(orders)):
            i, j = orders[a], orders[b]
            s = d(0, i) + d(0, j) - lam * d(i, j)
            sav.append((s, i, j))
    sav.sort(key=lambda t: (-t[0], t[1], t[2]))
    for s, i, j in sav:
        if s <= 0:
            break
        ri, rj = route_of[i], route_of[j]
        if ri == rj:
            continue
        A, B = routes[ri], routes[rj]
        # i and j must be endpoints of their routes
        if i not in (A[0], A[-1]) or j not in (B[0], B[-1]):
            continue
        A2 = A if A[-1] == i else A[::-1]  # ... i
        B2 = B if B[0] == j else B[::-1]  # j ...
        merged = orient(inst, A2 + B2, L)
        if merged is None:
            continue
        routes[ri] = merged
        del routes[rj]
        for o in merged:
            route_of[o] = ri
    return [orient(inst, r, L) for r in routes.values()]


def best_clarke_wright(inst: Instance, orders: list[int], L: Limits):
    """CW with a small sweep over the shape parameter lambda (common enhancement)."""
    best = None
    for lam in (0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0):
        sol = clarke_wright(inst, orders, L, lam)
        c = sum(route_cost(inst, r) for r in sol)
        if best is None or c < best[0]:
            best = (c, sol, lam)
    return best[1], best[2]
