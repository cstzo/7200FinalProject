"""Data ingestion check, run by main.py before any milestone.

Loads the two case workbooks (problem/data.py checks files, sheets, columns, zip codes,
days and cube values) and then confirms that every order could at least be delivered on
its own: one truck, out and back, inside the store window and the 11 h / 14 h limits.
An order that fails here can never appear in a legal plan, so the run stops with a clear
message instead of failing deep inside a solver. See runbook.md, Exception handling.
"""

from __future__ import annotations

from nhg_vrp.problem.data import DAYS, ST_CAPACITY_FT3, DataError, load_instance
from nhg_vrp.problem.model import Limits, route_feasible


def check_inputs(data_dir: str) -> dict:
    """Load and check the inputs; return a short summary, or raise DataError naming each problem."""
    van = load_instance(data_dir)
    mixed = load_instance(data_dir, mixed_fleet=True)
    L = Limits()
    problems = []
    for o in van.order_ids:
        if not route_feasible(van, [o], L):
            problems.append(f"order {o}: cannot be delivered even alone by a Van (too far for one shift or window)")
        if mixed.order_st[o]:
            if van.order_cube[o] > ST_CAPACITY_FT3:
                problems.append(
                    f"order {o}: needs a Straight Truck but its {van.order_cube[o]} ft3 exceed {ST_CAPACITY_FT3}"
                )
            elif not route_feasible(mixed, [o], L):
                problems.append(f"order {o}: needs a Straight Truck but cannot be delivered alone by one")
    if problems:
        raise DataError("%d order(s) can never be delivered legally:\n  " % len(problems) + "\n  ".join(problems[:20]))
    stores = {van.order_node[o] for o in van.order_ids}
    return {
        "orders": len(van.order_ids),
        "stores": len(stores),
        "st_orders": sum(mixed.order_st.values()),
        "cube": sum(van.order_cube.values()),
        "per_day": {d: len(van.orders_on(d)) for d in DAYS},
    }
