"""Route representation and O(1) feasibility.

Route timing rules (case article + Solution_Check.xlsm VBA logic):
  * Truck is dispatched so it arrives at the first store at exactly 08:00.
    Drive and on-duty clocks start at dispatch.
  * No waiting is possible, so every later event happens after 08:00.
  * Each order must be fully unloaded by 18:00 on its delivery day, *before* any
    10 h DOT break. A break between deliveries pushes the next delivery to the
    following day, which the checker flags as a wrong delivery day.
  * Through the last delivery: cumulative drive <= 11 h and on-duty <= 14 h.
  * Single shift: the whole route, including the drive back to the DC, must fit
    in 11 h driving / 14 h on duty, so no driver ever needs an overnight break.

Every clock is cumulative and monotone along the route, so feasibility only
needs to be checked at the end of the last delivery. That gives four O(1) tests
on route aggregates (cube, d0, dint, U), plus the return-leg test (ret):
    cube <= 3200
    T  = 900*dint + U              <= 10 h  (08:00 -> 18:00 window)
    duty = 900*d0 + T              <= 14 h
    drive = 900*(d0 + dint)        <= 11 h
    900*(d0 + dint + ret)          <= 11 h   (single shift, incl. return)
    900*(d0 + dint + ret) + U      <= 14 h
d0 = depot->first miles, dint = miles between stops, U = total unload (ds).
"""

from __future__ import annotations

from nhg_vrp.problem.data import (
    CAPACITY_FT3,
    DS_PER_H,
    DS_PER_MILE,
    MAX_DRIVE_H,
    MAX_DUTY_H,
    OPEN_H,
    CLOSE_H,
    ST_CAPACITY_FT3,
    Instance,
)

VAN, ST = "Van", "ST"

WINDOW = (CLOSE_H - OPEN_H) * DS_PER_H
DRIVE = MAX_DRIVE_H * DS_PER_H
DUTY = MAX_DUTY_H * DS_PER_H


class Limits:
    """Constraint limits with an optional safety margin (deciseconds)."""

    def __init__(self, margin_ds: int = 600, allow_return_break: bool = False):
        """Default (False): single shift, the whole route including the return leg
        fits in 11 h driving / 14 h on duty."""
        self.margin = margin_ds
        self.allow_return_break = allow_return_break
        self.window = WINDOW - margin_ds
        self.drive = DRIVE - margin_ds
        self.duty = DUTY - margin_ds
        self.cap = CAPACITY_FT3  # Van
        self.st_cap = ST_CAPACITY_FT3  # Straight Truck


def route_agg(inst: Instance, r: list[int]):
    """Full aggregates: (cube, d0, dint, ret, unload_van, unload_st, n_st_orders)."""
    if not r:
        return 0, 0, 0, 0, 0, 0, 0
    d = inst.d
    cube = sum(inst.order_cube[o] for o in r)
    unl = sum(inst.order_unload[o] for o in r)
    unl_s = sum(inst.order_unload_st[o] for o in r)
    nst = sum(1 for o in r if inst.is_st(o))
    dint = sum(d(r[i], r[i + 1]) for i in range(len(r) - 1))
    return cube, d(0, r[0]), dint, d(r[-1], 0), unl, unl_s, nst


def route_type(inst: Instance, r: list[int]) -> str:
    """A route carrying any ST-flagged order must be a Straight Truck; otherwise a Van
    (a Van has more capacity and unloads faster, so it is never worse for the rest)."""
    return ST if any(inst.is_st(o) for o in r) else VAN


def route_stats(inst: Instance, r: list[int]):
    """Return (cube, d0, dint, ret, unload) for a route, with the unload time of the
    route's own vehicle type."""
    cube, d0, dint, ret, unl, unl_s, nst = route_agg(inst, r)
    return cube, d0, dint, ret, (unl_s if nst else unl)


def feasible_stats(cube, d0, dint, unl, L: Limits, ret: int = 0, cap: int | None = None) -> bool:
    """The four O(1) legality checks on route totals: cube, delivery window, 11 h driving, 14 h on duty."""
    if cube > (L.cap if cap is None else cap):
        return False
    if not L.allow_return_break:
        if DS_PER_MILE * (d0 + dint + ret) > L.drive:
            return False
        if DS_PER_MILE * (d0 + dint + ret) + unl > L.duty:
            return False
    T = DS_PER_MILE * dint + unl
    if T > L.window:
        return False
    if DS_PER_MILE * d0 + T > L.duty:
        return False
    if DS_PER_MILE * (d0 + dint) > L.drive:
        return False
    return True


def route_feasible(inst: Instance, r: list[int], L: Limits) -> bool:
    """True if the route (in this order) is legal for its vehicle type."""
    cube, d0, dint, ret, unl, unl_s, nst = route_agg(inst, r)
    if nst:
        return feasible_stats(cube, d0, dint, unl_s, L, ret, L.st_cap)
    return feasible_stats(cube, d0, dint, unl, L, ret)


def st_capable(inst: Instance, r: list[int], L: Limits) -> bool:
    """Could a Straight Truck run this route (for fleet-mix substitution)?"""
    cube, d0, dint, ret, unl, unl_s, nst = route_agg(inst, r)
    return feasible_stats(cube, d0, dint, unl_s, L, ret, L.st_cap)


def route_cost(inst: Instance, r: list[int]) -> int:
    """Miles of a route: DC -> stops in order -> DC."""
    if not r:
        return 0
    d = inst.d
    c = d(0, r[0]) + d(r[-1], 0)
    for i in range(len(r) - 1):
        c += d(r[i], r[i + 1])
    return c


def solution_cost(inst: Instance, routes: list[list[int]]) -> int:
    """Total miles of a list of routes."""
    return sum(route_cost(inst, r) for r in routes)


def needs_sleeper(inst: Instance, r: list[int]) -> bool:
    """Mirror of the checker's return-leg test: break needed if drive>11h or duty>14h."""
    cube, d0, dint, ret, unl = route_stats(inst, r)
    drive = DS_PER_MILE * (d0 + dint + ret)
    duty = DS_PER_MILE * (d0 + dint + ret) + unl
    return drive > DRIVE or duty > DUTY


class RouteCache:
    """Aggregates for a route, kept so insertion tests are O(1)."""

    __slots__ = ("seq", "cube", "d0", "dint", "ret", "unl", "unl_s", "nst")

    def __init__(self, inst: Instance, seq: list[int]):
        self.seq = seq
        self.refresh(inst)

    def refresh(self, inst: Instance):
        """Recompute the cached route totals after the stop sequence changed."""
        (self.cube, self.d0, self.dint, self.ret, self.unl, self.unl_s, self.nst) = route_agg(inst, self.seq)

    @property
    def cost(self):
        """Miles of the cached route."""
        return (self.d0 + self.dint + self.ret) if self.seq else 0


def insertion_delta(inst: Instance, rc: RouteCache, o: int, p: int, L: Limits):
    """Cost delta of inserting order o at position p of route rc, or None if infeasible."""
    seq = rc.seq
    cube = rc.cube + inst.order_cube[o]
    st_route = rc.nst > 0 or inst.is_st(o)
    cap = L.st_cap if st_route else L.cap
    if cube > cap:
        return None
    d = inst.d
    unl = (rc.unl_s + inst.order_unload_st[o]) if st_route else (rc.unl + inst.order_unload[o])
    k = len(seq)
    ret = rc.ret
    if k == 0:
        d0, dint, ret = d(0, o), 0, d(o, 0)
        delta = d(0, o) + d(o, 0)
    elif p == 0:
        d0 = d(0, o)
        dint = rc.dint + d(o, seq[0])
        delta = d0 + d(o, seq[0]) - rc.d0
    elif p == k:
        d0 = rc.d0
        dint = rc.dint + d(seq[-1], o)
        ret = d(o, 0)
        delta = d(seq[-1], o) + d(o, 0) - rc.ret
    else:
        a, b = seq[p - 1], seq[p]
        d0 = rc.d0
        add = d(a, o) + d(o, b) - d(a, b)
        dint = rc.dint + add
        delta = add
    if not feasible_stats(cube, d0, dint, unl, L, ret, cap):
        return None
    return delta
