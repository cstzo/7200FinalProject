"""Closed-form lower bounds for one day's routing.

Fleet bound (minimum number of routes K_min):
    every route carries <= capacity ft3 and spends <= 10 h between its first
    arrival (08:00) and its last unload (18:00), so
        K_min = max(ceil(total cube / cap), ceil(total unload / 10 h)).
    With the mixed fleet the Straight-Truck orders need their own
        K_st = ceil(ST cube / 1,400) routes at least.

Two-cheapest-edges bound:
    In any solution every order has exactly two route edges touching it (the
    depot edge counts twice for a one-stop route), and the depot has two edges
    per route. Summing edge costs over all endpoints counts every edge twice:
        miles = 1/2 * ( sum_i edges at i  +  edges at depot ).
    Each order's two edges cost at least its two cheapest options; the depot's
    2K edges cost at least the 2K cheapest depot links (each order can supply
    at most two of them). With K >= K_min this gives a valid lower bound. It
    needs neither the triangle inequality nor any solver.
"""

from __future__ import annotations

import math

from nhg_vrp.problem.data import DS_PER_H, Instance
from nhg_vrp.problem.model import Limits


def fleet_bound(inst: Instance, orders: list[int], L: Limits) -> dict:
    """Fewest routes any legal plan needs for these orders, from cube (Vans and STs) and total unload time."""
    cube = sum(inst.order_cube[o] for o in orders)
    st = [o for o in orders if inst.is_st(o)]
    rest = [o for o in orders if not inst.is_st(o)]
    window = 10 * DS_PER_H
    # unload of ST orders is at least the ST rate (they must ride an ST)
    unl = sum(inst.order_unload_st[o] if inst.is_st(o) else inst.order_unload[o] for o in orders)
    k_cap = (
        math.ceil(cube / L.cap)
        if not st
        else (
            math.ceil(sum(inst.order_cube[o] for o in st) / L.st_cap)
            + max(
                0,
                math.ceil(
                    (
                        sum(inst.order_cube[o] for o in rest)
                        - (
                            math.ceil(sum(inst.order_cube[o] for o in st) / L.st_cap) * L.st_cap
                            - sum(inst.order_cube[o] for o in st)
                        )
                    )
                    / L.cap
                ),
            )
        )
    )
    k_time = math.ceil(unl / window)
    k_st = math.ceil(sum(inst.order_cube[o] for o in st) / L.st_cap) if st else 0
    return {"k_min": max(k_cap, k_time, 1), "k_cap": k_cap, "k_time": k_time, "k_st": k_st}


def two_edge_bound(inst: Instance, orders: list[int], L: Limits) -> dict:
    """Half the sum of each order's two cheapest incident edges, plus the cheapest depot links for k_min routes."""
    d = inst.d
    k_min = fleet_bound(inst, orders, L)["k_min"]
    total = 0.0
    for i in orders:
        opts = [d(i, j) for j in orders if j != i] + [d(0, i), d(0, i)]
        opts.sort()
        total += opts[0] + opts[1]
    depot = sorted([d(0, i) for i in orders] * 2)[: 2 * k_min]
    lb = 0.5 * (total + sum(depot))
    return {"lb": lb, "k_min": k_min}
