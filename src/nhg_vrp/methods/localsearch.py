"""Variable-neighbourhood descent for one day's routes.

Neighbourhoods (first improvement, repeated until a local optimum):
  1. relocate  - move one order to its best position in any route
  2. swap      - exchange two orders in different routes
  3. 2-opt*    - exchange route tails between two routes
  4. intra 2-opt / reversal and orientation flip of whole routes
Every candidate is checked with the exact feasibility test before acceptance.
"""

from __future__ import annotations

from nhg_vrp.problem.data import Instance
from nhg_vrp.problem.model import Limits, RouteCache, insertion_delta, route_cost, route_feasible


def _cost(inst, r):
    """Miles of one route."""
    return route_cost(inst, r)


def relocate(inst: Instance, routes: list[list[int]], L: Limits) -> bool:
    """Move single orders to their best feasible position in any route; True if anything improved."""
    improved = False
    for ai in range(len(routes)):
        A = routes[ai]
        i = 0
        while i < len(A):
            o = A[i]
            Arem = A[:i] + A[i + 1 :]
            if Arem and not route_feasible(inst, Arem, L):
                i += 1
                continue
            gain = _cost(inst, A) - _cost(inst, Arem)
            best = None
            for bi in range(len(routes)):
                B = Arem if bi == ai else routes[bi]
                if not B and bi != ai:
                    continue
                rc = RouteCache(inst, B)
                for p in range(len(B) + 1):
                    if bi == ai and p == i:
                        continue
                    dlt = insertion_delta(inst, rc, o, p, L)
                    if dlt is not None and dlt - gain < -1e-9:
                        if best is None or dlt - gain < best[0]:
                            best = (dlt - gain, bi, p)
            if best is not None:
                _, bi, p = best
                if bi == ai:
                    routes[ai] = Arem[:p] + [o] + Arem[p:]
                else:
                    routes[ai] = Arem
                    routes[bi] = routes[bi][:p] + [o] + routes[bi][p:]
                A = routes[ai]
                improved = True
                continue
            i += 1
    routes[:] = [r for r in routes if r]
    return improved


def swap(inst: Instance, routes: list[list[int]], L: Limits) -> bool:
    """Exchange two orders between routes when that saves miles and stays feasible; True if improved."""
    improved = False
    n = len(routes)
    for ai in range(n):
        for bi in range(ai + 1, n):
            A, B = routes[ai], routes[bi]
            base = _cost(inst, A) + _cost(inst, B)
            done = False
            for i in range(len(A)):
                for j in range(len(B)):
                    A2 = A[:i] + [B[j]] + A[i + 1 :]
                    B2 = B[:j] + [A[i]] + B[j + 1 :]
                    if (
                        _cost(inst, A2) + _cost(inst, B2) < base
                        and route_feasible(inst, A2, L)
                        and route_feasible(inst, B2, L)
                    ):
                        routes[ai], routes[bi] = A2, B2
                        improved = done = True
                        break
                if done:
                    break
    return improved


def two_opt_star(inst: Instance, routes: list[list[int]], L: Limits) -> bool:
    """Exchange the tails of two routes (2-opt*) when that saves miles; True if improved."""
    improved = False
    n = len(routes)
    for ai in range(n):
        for bi in range(ai + 1, n):
            A, B = routes[ai], routes[bi]
            base = _cost(inst, A) + _cost(inst, B)
            best = None
            for i in range(len(A) + 1):
                for j in range(len(B) + 1):
                    # tail exchange, and head-to-head / tail-to-tail via reversal
                    for A2, B2 in ((A[:i] + B[j:], B[:j] + A[i:]), (A[:i] + B[:j][::-1], (A[i:][::-1] + B[j:]))):
                        c = _cost(inst, A2) + _cost(inst, B2)
                        if c < base and (best is None or c < best[0]):
                            if (not A2 or route_feasible(inst, A2, L)) and (not B2 or route_feasible(inst, B2, L)):
                                best = (c, A2, B2)
            if best is not None:
                routes[ai], routes[bi] = best[1], best[2]
                improved = True
    routes[:] = [r for r in routes if r]
    return improved


def intra_two_opt(inst: Instance, routes: list[list[int]], L: Limits) -> bool:
    """Reverse segments inside a route (2-opt) and flip route orientation; True if improved."""
    improved = False
    for ri, r in enumerate(routes):
        changed = True
        while changed:
            changed = False
            base = _cost(inst, r)
            k = len(r)
            for i in range(k - 1):
                for j in range(i + 1, k):
                    r2 = r[:i] + r[i : j + 1][::-1] + r[j + 1 :]
                    if _cost(inst, r2) < base and route_feasible(inst, r2, L):
                        r, changed, improved = r2, True, True
                        break
                if changed:
                    break
        # free orientation flip: same cost, keep the one with more slack
        rev = r[::-1]
        if inst.d(0, rev[0]) < inst.d(0, r[0]) and route_feasible(inst, rev, L):
            r = rev
        routes[ri] = r
    return improved


def or_opt(inst: Instance, routes: list[list[int]], L: Limits, seg_max: int = 3) -> bool:
    """Move a segment of 2..seg_max consecutive orders (optionally reversed)."""
    improved = False
    for ai in range(len(routes)):
        A = routes[ai]
        for s in range(2, seg_max + 1):
            i = 0
            while i + s <= len(A):
                seg = A[i : i + s]
                Arem = A[:i] + A[i + s :]
                if Arem and not route_feasible(inst, Arem, L):
                    i += 1
                    continue
                gain = _cost(inst, A) - _cost(inst, Arem)
                best = None
                for bi in range(len(routes)):
                    B = Arem if bi == ai else routes[bi]
                    for p in range(len(B) + 1):
                        if bi == ai and p == i:
                            continue
                        for sg in (seg, seg[::-1]):
                            B2 = B[:p] + sg + B[p:]
                            dlt = _cost(inst, B2) - _cost(inst, B) - gain
                            if dlt < 0 and (best is None or dlt < best[0]) and route_feasible(inst, B2, L):
                                best = (dlt, bi, B2)
                if best is not None:
                    _, bi, B2 = best
                    routes[ai] = Arem
                    routes[bi] = B2
                    A = routes[ai]
                    improved = True
                    continue
                i += 1
    routes[:] = [r for r in routes if r]
    return improved


def vnd(inst: Instance, routes: list[list[int]], L: Limits) -> list[list[int]]:
    """Variable-neighbourhood descent: cycle relocate, swap, 2-opt* and 2-opt until none improves."""
    routes = [list(r) for r in routes]
    ops = (relocate, swap, two_opt_star, or_opt, intra_two_opt)
    k = 0
    while k < len(ops):
        if ops[k](inst, routes, L):
            k = 0
        else:
            k += 1
    return routes
