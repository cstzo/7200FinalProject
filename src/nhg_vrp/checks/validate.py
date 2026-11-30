"""Milestone 2 rule checks that the Excel SolutionCheck tool cannot see:
Straight-Truck assignment and the flex-day rules."""

from __future__ import annotations

from nhg_vrp.problem.data import DAYS, Instance
from nhg_vrp.methods.flexday import allowed_patterns, build_stores
from nhg_vrp.problem.model import ST, Limits, route_feasible, route_type


def check_m2(
    base: Instance,
    plan: Instance,
    routes_by_day: dict,
    tol: float = 0.10,
    spacing: bool = True,
    flex: bool = True,
    L: Limits | None = None,
) -> dict:
    """base = case schedule (original days); plan = instance with the plan's days."""
    L = L or Limits()
    flags = {}
    all_orders = [o for d in DAYS for r in routes_by_day[d] for o in r]
    flags["every_order_once"] = sorted(all_orders) == sorted(base.order_ids)
    flags["orders_on_their_plan_day"] = all(plan.order_day[o] == d for d in DAYS for r in routes_by_day[d] for o in r)
    flags["routes_feasible_for_vehicle"] = all(route_feasible(plan, r, L) for d in DAYS for r in routes_by_day[d])
    flags["st_orders_on_straight_trucks"] = all(
        route_type(plan, r) == ST for d in DAYS for r in routes_by_day[d] for o in r if plan.is_st(o)
    )
    flags["st_routes_within_1400"] = all(
        sum(plan.order_cube[o] for o in r) <= L.st_cap
        for d in DAYS
        for r in routes_by_day[d]
        if route_type(plan, r) == ST
    )
    # flex-day rules
    stores = build_stores(base)
    vol = {d: sum(plan.order_cube[o] for o in plan.order_ids if plan.order_day[o] == d) for d in DAYS}
    mean = sum(vol.values()) / 5
    max_dev = max(abs(v - mean) / mean for v in vol.values())
    visit_ok = freq_ok = space_ok = True
    for z, s in stores.items():
        new_days = []
        for visit in s.visits:
            ds = {plan.order_day[o] for o in visit}
            if len(ds) != 1:
                visit_ok = False
            new_days.append(DAYS.index(next(iter(ds))))
        if len(set(new_days)) != s.k:
            freq_ok = False
        if tuple(sorted(new_days)) not in allowed_patterns(s.k, spacing):
            space_ok = False
    flags["visits_kept_together"] = visit_ok
    flags["visit_frequency_kept"] = freq_ok
    if flex:
        flags["spacing_rule"] = space_ok
        flags["daily_balance_within_tol"] = max_dev <= tol + 1e-9
    return {
        "ok": all(flags.values()),
        "flags": flags,
        "daily_volume": vol,
        "max_daily_dev": max_dev,
        "spacing_ok": space_ok,
    }
