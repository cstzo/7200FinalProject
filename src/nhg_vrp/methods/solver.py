"""Public API: one entry point per method so the benchmark, M2 and M3 can call
the same solver with different parameters.

    from nhg_vrp.problem.data import load_instance
    from nhg_vrp.methods.solver import solve_week
    inst = load_instance("data")
    res = solve_week(inst, method="alns", seeds=(1, 2, 3, 4, 5))
"""

from __future__ import annotations

import time

from nhg_vrp.methods.alns import best_seed, solve_day
from nhg_vrp.methods.construct import best_clarke_wright, direct_shipping, nearest_neighbor
from nhg_vrp.problem.data import DAYS, Instance
from nhg_vrp.methods.localsearch import vnd
from nhg_vrp.problem.model import Limits, route_cost, route_feasible

METHODS = ("direct", "nn", "cw", "cw_ls", "alns")
METHOD_LABELS = {
    "direct": "M0 Direct shipping (1 truck per order)",
    "nn": "M1 Nearest-neighbour construction",
    "cw": "M2 Clarke-Wright savings (lambda sweep)",
    "cw_ls": "M3 CW + VND local search",
    "alns": "M4 Multi-start 2-phase ALNS + VND (final)",
}


def solve_day_method(
    inst: Instance,
    orders: list[int],
    method: str,
    L: Limits,
    seeds=(1, 2, 3, 4, 5),
    iters_fleet=3000,
    iters_miles=3000,
    orders_key=None,
    trace: list | None = None,
):
    """trace (optional, ALNS only): receives (perf_counter time, best miles so far) after
    construction, after local search, and at every new ALNS best; for convergence charts."""
    info = {}
    if method == "direct":
        routes = direct_shipping(inst, orders, L)
    elif method == "nn":
        routes = nearest_neighbor(inst, orders, L)
    elif method == "cw":
        routes, info["lambda"] = best_clarke_wright(inst, orders, L)
    elif method == "cw_ls":
        cw, info["lambda"] = best_clarke_wright(inst, orders, L)
        routes = vnd(inst, cw, L)
    elif method == "alns":
        t_start = time.perf_counter()
        cw, info["lambda"] = best_clarke_wright(inst, orders, L)
        if trace is not None:
            trace.append((t_start, None))
            trace.append((time.perf_counter(), sum(route_cost(inst, r) for r in cw)))
        init = vnd(inst, cw, L)
        if trace is not None:
            trace.append((time.perf_counter(), sum(route_cost(inst, r) for r in init)))
        routes, info["per_seed"] = solve_day(
            inst, init, L, seeds=seeds, trace=trace, iters_fleet=iters_fleet, iters_miles=iters_miles
        )
    else:
        raise ValueError(f"unknown method {method!r}; choose from {METHODS}")
    # invariants: every order exactly once, every route feasible
    assert sorted(o for r in routes for o in r) == sorted(orders), "coverage violated"
    assert all(route_feasible(inst, r, L) for r in routes), "infeasible route"
    return routes, info


def seed_tasks(kw: dict) -> list[dict]:
    """Split one multi-seed ALNS call into one keyword set per seed (for parallel runs)."""
    return [{**kw, "seeds": (s,)} for s in kw["seeds"]]


def merge_seed_runs(runs: list[tuple]) -> tuple:
    """Combine single-seed runs of one day, given in seed order, into what one multi-seed call returns.

    runs: [(routes, info, sec, trace)] -> (best routes, info with every seed, total sec, all traces).
    Uses the same winner rule as alns.solve_day, so results do not depend on how seeds were scheduled.
    Traces are kept relative to each run's own start: the chart then shows seeds running side by side.
    """
    per_seed = [p for _, info, _, _ in runs for p in info["per_seed"]]
    k = best_seed(per_seed)
    info = {"lambda": runs[0][1].get("lambda"), "per_seed": per_seed}
    return runs[k][0], info, sum(r[2] for r in runs), [pt for r in runs for pt in r[3]]


def solve_week(inst: Instance, method: str = "alns", limits: Limits | None = None, **kw):
    """Solve all five days with one method; returns routes, solver info and seconds per day."""
    L = limits or Limits()
    out = {"method": method, "routes": {}, "info": {}, "sec": {}}
    for day in DAYS:
        t = time.perf_counter()
        routes, info = solve_day_method(inst, inst.orders_on(day), method, L, **kw)
        out["sec"][day] = time.perf_counter() - t
        out["routes"][day] = routes
        out["info"][day] = info
    out["miles"] = sum(route_cost(inst, r) for rs in out["routes"].values() for r in rs)
    out["total_sec"] = sum(out["sec"].values())
    return out
