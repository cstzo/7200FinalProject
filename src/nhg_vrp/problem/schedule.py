"""Route timetables, fleet sizing and driver rostering for a weekly plan."""

from __future__ import annotations

from nhg_vrp.problem.data import BREAK_H, DAYS, DS_PER_H, DS_PER_MILE, OPEN_H, Instance
from nhg_vrp.problem.model import DRIVE, DUTY, ST, VAN, Limits, route_cost, route_type, st_capable

WEEK_DS = 24 * DS_PER_H


def hms(ds: int) -> str:
    """Clock time (with +Nd suffix past midnight) from deciseconds since Monday 00:00."""
    s = int(round(ds / 10))
    day, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def route_timetable(inst: Instance, r: list[int], day: str, L: Limits | None = None):
    """Event-by-event schedule that reproduces the checker's clock logic.
    Times are absolute deciseconds from Monday 00:00 of the planning week.
    Unload times follow the route's vehicle type (Van or Straight Truck)."""
    L = L or Limits()
    vtype = route_type(inst, r)
    unload = inst.order_unload_st if vtype == ST else inst.order_unload
    base = DAYS.index(day) * WEEK_DS
    d0 = inst.d(0, r[0])
    t = base + OPEN_H * DS_PER_H  # arrive first store 08:00
    dispatch = t - d0 * DS_PER_MILE
    drive = d0 * DS_PER_MILE
    stops = []
    prev = 0
    for k, o in enumerate(r):
        if k > 0:
            leg = inst.d(prev, o) * DS_PER_MILE
            t += leg
            drive += leg
        arr = t
        t += unload[o]
        stops.append(
            {
                "order": o,
                "zip": inst.zips[inst.order_node[o]],
                "city": inst.city.get(inst.zips[inst.order_node[o]], ""),
                "cube": inst.order_cube[o],
                "arrive": arr,
                "depart": t,
                "miles_from_prev": inst.d(prev, o),
            }
        )
        prev = o
    ret = inst.d(r[-1], 0) * DS_PER_MILE
    duty_at_last = t - dispatch
    sleeper = (drive + ret > DRIVE) or (duty_at_last + ret > DUTY)
    brk = BREAK_H * DS_PER_H if sleeper else 0
    back = t + ret + brk
    return {
        "day": day,
        "dispatch": dispatch,
        "return": back,
        "stops": stops,
        "miles": route_cost(inst, r),
        "cube": sum(inst.order_cube[o] for o in r),
        "drive_h": (drive + ret) / DS_PER_H,
        "unload_h": sum(unload[o] for o in r) / DS_PER_H,
        "vehicle": vtype,
        "capacity": L.st_cap if vtype == ST else L.cap,
        "st_capable": vtype == ST or st_capable(inst, r, L),
        "duty_h": (duty_at_last + ret) / DS_PER_H,
        "break_h": brk / DS_PER_H,
        "sleeper": sleeper,
        "last_delivery_end": t,
        "drive_at_last_h": drive / DS_PER_H,
        "duty_at_last_h": duty_at_last / DS_PER_H,
    }


def fleet_size(tts: list[dict]) -> dict:
    """Minimum tractors/trailers = max number of routes out simultaneously in the week
    (interval graph: max clique = chromatic number). Sleeper cabs needed = max
    simultaneous sleeper routes. Weekend breaks the Fri->Mon cycle."""

    def peak(items):
        """Largest number of routes on the road at the same moment."""
        ev = []
        for x in items:
            ev.append((x["dispatch"], 1))
            ev.append((x["return"], -1))
        ev.sort(key=lambda e: (e[0], e[1]))
        cur = best = 0
        for _, v in ev:
            cur += v
            best = max(best, cur)
        return best

    per_day = {d: sum(1 for x in tts if x["day"] == d) for d in DAYS}
    total = peak(tts)
    sleepers = peak([x for x in tts if x["sleeper"]])
    vans = peak([x for x in tts if x.get("vehicle", VAN) == VAN])
    sts = peak([x for x in tts if x.get("vehicle", VAN) == ST])
    return {
        "vehicles": total,
        "sleeper_cabs": sleepers,
        "day_cabs": total - sleepers,
        "trailers": total,
        "routes_per_day": per_day,
        "route_count": len(tts),
        "vans_as_planned": vans,
        "sts_as_planned": sts,
    }


def fleet_mix_options(tts: list[dict]) -> list[dict]:
    """Every sensible (Vans, Straight Trucks) lease mix that can run the week's routes.

    Single-shift routes all start and end on their own day, so each day is checked
    on its own. A route with an ST-flagged order needs an ST; a Van route that a
    Straight Truck could also run legally (cube <= 1,400 ft3 and still on time with
    the slower unload) may be covered by a spare ST; every other route needs a Van.
    For each ST count we compute the fewest Vans that cover every day."""
    days = sorted({x["day"] for x in tts}, key=DAYS.index)
    need_s = {d: sum(1 for x in tts if x["day"] == d and x["vehicle"] == ST) for d in days}
    need_v = {d: sum(1 for x in tts if x["day"] == d and x["vehicle"] == VAN and not x["st_capable"]) for d in days}
    either = {d: sum(1 for x in tts if x["day"] == d and x["vehicle"] == VAN and x["st_capable"]) for d in days}
    out = []
    s_min = max(need_s.values()) if need_s else 0
    s_max = max(need_s[d] + either[d] for d in days) if days else 0
    for s in range(s_min, s_max + 1):
        v = max(need_v[d] + max(0, either[d] - (s - need_s[d])) for d in days)
        out.append({"vans": v, "sts": s, "total": v + s})
    # keep only non-dominated options
    out = [o for o in out if not any(p["total"] < o["total"] and p["vans"] <= o["vans"] for p in out)]
    return out


def recommend_fleet_mix(tts: list[dict]) -> dict:
    """Fewest vehicles in total; ties go to more Vans (they can serve any unflagged store)."""
    opts = fleet_mix_options(tts)
    return min(opts, key=lambda o: (o["total"], o["sts"]))


def assign_drivers(tts: list[dict], rest_h: float = BREAK_H, weekly_cap_h: float = 60.0):
    """Greedy best-fit rostering. A driver can take a route if they have had a full
    10 h off since their previous route ended and the route keeps their weekly
    on-duty hours <= 60 (DOT 60 h / 7-day rule). Without the 60 h cap this
    earliest-start best-fit greedy is optimal (interval scheduling)."""
    rest = rest_h * DS_PER_H
    drivers = []  # each: {"free_at":, "duty":, "routes": []}
    order = sorted(range(len(tts)), key=lambda i: tts[i]["dispatch"])
    for i in order:
        x = tts[i]
        cands = [d for d in drivers if d["free_at"] + rest <= x["dispatch"] and d["duty"] + x["duty_h"] <= weekly_cap_h]
        if cands:
            d = max(cands, key=lambda d: d["free_at"])  # best fit
        else:
            d = {"free_at": 0, "duty": 0.0, "routes": []}
            drivers.append(d)
        d["free_at"] = x["return"]
        d["duty"] += x["duty_h"]
        d["routes"].append(i)
    return drivers
