"""Rung 0: ground truth by exhaustive enumeration on a tiny single-truck instance."""

from __future__ import annotations

import itertools
import time

from nhg_vrp.problem.data import Instance
from nhg_vrp.problem.model import Limits, feasible_stats


def enumerate_optimum(inst: Instance, orders: list[int], L: Limits):
    """Enumerate all n! visiting orders of one truck. Returns the cheapest
    feasible tour, the number of feasible permutations and the runtime."""
    t0 = time.perf_counter()
    nodes = [0] + list(orders)
    m = len(nodes)
    dm = [[inst.d(a, b) for b in nodes] for a in nodes]
    cube = sum(inst.order_cube[o] for o in orders)
    unl = sum(inst.order_unload[o] for o in orders)
    best, best_p, n_feas = None, None, 0
    for p in itertools.permutations(range(1, m)):
        d0 = dm[0][p[0]]
        dint = 0
        for a, b in zip(p, p[1:]):
            dint += dm[a][b]
        cost = d0 + dint + dm[p[-1]][0]
        if feasible_stats(cube, d0, dint, unl, L, dm[p[-1]][0]):
            n_feas += 1
            if best is None or cost < best:
                best, best_p = cost, p
    sec = time.perf_counter() - t0
    tour = [nodes[i] for i in best_p] if best_p else None
    return {"opt_miles": best, "tour": tour, "feasible_perms": n_feas, "sec": sec}


def default_toy_instance(inst: Instance, n: int = 9, day: str = "Mon", radius: int = 60) -> list[int]:
    """Deterministic toy instance drawn from the real network: the first n orders
    of `day` (by order id) at *distinct* store zips within `radius` miles of the
    DC, skipping any order that would push one Van over capacity."""
    out, cube, zips = [], 0, set()
    for o in sorted(inst.orders_on(day)):
        z = inst.order_node[o]
        if z in zips or inst.d(0, o) > radius or cube + inst.order_cube[o] > 3200:
            continue
        out.append(o)
        zips.add(z)
        cube += inst.order_cube[o]
        if len(out) == n:
            break
    return out
