"""Disruption scenarios: re-plan the final M2 week when something goes wrong.

    python main.py --scenario all          # every scenario below (~3 min on 2 cores)
    python main.py --scenario truck-out    # one scenario

Built-in scenarios follow Appendix A.6 of the project brief:
  truck-out     one Van out of service on Monday and Tuesday
  friday-surge  Friday's order volume (cube) jumps 20%
  cost-shock    fuel +35% and overtime pay doubles: driver overtime exposure, before and
                after re-balancing the driver roster (routes are unchanged)

Each re-plan starts from the final M2 plan (results/m2/final_order_days.csv) and
re-routes only the affected day. A day is re-planned with ALNS under a fleet cap:
the route penalty is raised step by step (150 -> 400 -> 1,000 miles per route)
until the day fits the vehicles available, and the cheapest plan that fits wins.
Fixed seeds make every scenario reproducible.

Writes results/scenarios/: scenario_summary.csv (all scenarios run so far), <scenario>_routes.csv,
run_log.txt (the latest run)
"""

from __future__ import annotations

import os
import time
from dataclasses import replace

import pandas as pd

from nhg_vrp.methods.alns import alns
from nhg_vrp.methods.solver import solve_day_method
from nhg_vrp.parallel import pmap
from nhg_vrp.problem.data import BREAK_H, DAYS, DS_PER_H, load_instance, st_unload_ds, unload_ds
from nhg_vrp.problem.model import ST, VAN, Limits, route_cost, route_feasible, route_type, st_capable
from nhg_vrp.problem.schedule import route_timetable

SCENARIOS = {
    "truck-out": "One Van out of service on Monday and Tuesday",
    "friday-surge": "Friday order volume up 20%",
    "cost-shock": "Fuel +35% and overtime pay doubled",
}
PENALTIES = (150.0, 400.0, 1000.0)  # miles charged per route while searching for a plan that fits
SEEDS = (1, 2, 3)
LOG = []


def log(msg=""):
    """Print a line and keep it for run_log.txt."""
    print(msg, flush=True)
    LOG.append(msg)


# ---------------------------------------------------------------- plan helpers
def final_plan(data_dir: str, results_dir: str):
    """The final M2 week: mixed fleet, each order on the day the M2 search picked."""
    inst = load_instance(data_dir, mixed_fleet=True)
    days = pd.read_csv(os.path.join(results_dir, "m2", "final_order_days.csv"))
    plan = inst.with_days({int(r.ORDERID): r.plan_day for r in days.itertuples()})
    routes = pd.read_excel(os.path.join(results_dir, "m2", "M2_results.xlsx"), sheet_name="Final_StopSchedule")
    by_route = routes.sort_values(["route_id", "seq"]).groupby("route_id")["order"].apply(list)
    week = {d: [list(map(int, r)) for rid, r in by_route.items() if rid.startswith(d)] for d in DAYS}
    fleet = pd.read_excel(os.path.join(results_dir, "m2", "M2_results.xlsx"), sheet_name="Summary")
    f = fleet[fleet.rung == "F"].iloc[0]
    return plan, week, int(f.fleet_vans), int(f.fleet_sts)


def scale_volume(inst, orders, factor: float):
    """Copy of the instance with the cube (and unload time) of `orders` scaled by `factor`."""
    cube, unl, unl_st = dict(inst.order_cube), dict(inst.order_unload), dict(inst.order_unload_st)
    for o in orders:
        cube[o] = int(round(inst.order_cube[o] * factor))
        unl[o], unl_st[o] = unload_ds(cube[o]), st_unload_ds(cube[o])
    return replace(inst, order_cube=cube, order_unload=unl, order_unload_st=unl_st)


def fleet_need(inst, routes, L):
    """(ST routes, Van-only routes, Van routes a Straight Truck could also run)."""
    st = sum(1 for r in routes if route_type(inst, r) == ST)
    van_only = sum(1 for r in routes if route_type(inst, r) == VAN and not st_capable(inst, r, L))
    either = sum(1 for r in routes if route_type(inst, r) == VAN and st_capable(inst, r, L))
    return st, van_only, either


def fits(inst, routes, L, vans, sts) -> bool:
    """Can `vans` Vans and `sts` Straight Trucks run these routes (one route per vehicle per day)?
    Every route must also be legal: cube, window, 11 h driving, 14 h on duty."""
    if not all(route_feasible(inst, r, L) for r in routes):
        return False
    st, v, e = fleet_need(inst, routes, L)
    return st <= sts and v + max(0, e - (sts - st)) <= vans


def _alns_job(args):
    """One capped re-plan attempt (module-level so worker processes can run it)."""
    inst, orders, pen, seed, iters = args
    L = Limits()
    base, _ = solve_day_method(inst, orders, "cw_ls", L)
    p1 = alns(inst, base, L, iters=iters, seed=seed, route_penalty=pen, t_start=0.05, q_frac=0.5)
    p2 = alns(inst, p1, L, iters=iters, seed=1000 + seed, route_penalty=pen)
    return p2


def replan_day(inst, day, vans, sts, jobs, iters=3000):
    """Cheapest plan for `day` that fits the fleet, trying higher route penalties in turn.
    Returns (routes, penalty) or (None, None) if no attempt fits."""
    L = Limits()
    orders = inst.orders_on(day)
    for pen in PENALTIES:
        runs = pmap(_alns_job, [(inst, orders, pen, s, iters) for s in SEEDS], jobs)
        ok = [r for r in runs if fits(inst, r, L, vans, sts)]
        if ok:
            return min(ok, key=lambda r: (sum(route_cost(inst, x) for x in r), len(r))), pen
    return None, None


def day_row(scenario, day, inst, before, after, vans, sts, note):
    """One summary row: routes and miles before and after a re-plan, and whether it fits the fleet."""
    L = Limits()
    mb = sum(route_cost(inst, r) for r in before)
    row = {
        "scenario": scenario,
        "day": day,
        "vans_available": vans,
        "sts_available": sts,
        "routes_before": len(before),
        "miles_before": mb,
    }
    if after is None:
        row.update({"routes_after": None, "miles_after": None, "extra_miles": None, "fits_fleet": False})
    else:
        ma = sum(route_cost(inst, r) for r in after)
        row.update(
            {
                "routes_after": len(after),
                "miles_after": ma,
                "extra_miles": ma - mb,
                "fits_fleet": fits(inst, after, L, vans, sts),
            }
        )
    row["action"] = note
    return row


# ---------------------------------------------------------------- scenarios
def truck_out(plan, week, vans, sts, jobs, out):
    """Scenario: one Van out on Monday and Tuesday; re-plan a day only if it has no Van to spare."""
    rows, routes_out = [], []
    for day in ("Mon", "Tue"):
        cur = week[day]
        if fits(plan, cur, Limits(), vans - 1, sts):
            rows.append(
                day_row("truck-out", day, plan, cur, cur, vans - 1, sts, "absorbed: the day already leaves a Van spare")
            )
            new = cur
        else:
            new, pen = replan_day(plan, day, vans - 1, sts, jobs)
            note = (
                f"re-planned: {len(cur)} -> {len(new)} routes (route penalty {pen:.0f} mi)"
                if new
                else "cannot cover with the fleet left: hire a spot carrier or move orders to Wed-Fri"
            )
            rows.append(day_row("truck-out", day, plan, cur, new, vans - 1, sts, note))
        routes_out += _route_rows("truck-out", plan, day, new or [])
    return rows, routes_out


def friday_surge(plan, week, vans, sts, jobs, out, factor=1.2):
    """Scenario: Friday cube +20%; re-plan Friday if its routes no longer fit the trucks."""
    day = "Fri"
    surged = scale_volume(plan, plan.orders_on(day), factor)
    cur = week[day]
    L = Limits()
    if fits(surged, cur, L, vans, sts):
        new, note = cur, "absorbed: today's routes still fit the trucks"
    else:
        broken = [r for r in cur if not route_feasible(surged, r, L)]
        new, pen = replan_day(surged, day, vans, sts, jobs)
        note = (
            f"re-planned: {len(broken)} of {len(cur)} routes no longer fit; new plan {len(new)} routes "
            f"(route penalty {pen:.0f} mi)"
            if new
            else "cannot cover with the current fleet: add a vehicle or spot carrier"
        )
    row = day_row("friday-surge", day, surged, cur, new, vans, sts, note)
    row["miles_before"] = sum(route_cost(plan, r) for r in cur)  # the original Friday plan
    if new:
        row["extra_miles"] = row["miles_after"] - row["miles_before"]
    return [row], _route_rows("friday-surge", surged, day, new or [])


def _roster_overtime(tts, balanced: bool, n_drivers: int, ot_h=40.0, cap_h=60.0):
    """Weekly on-duty hours per driver. balanced=False: the M2 roster rule (fewest drivers, best fit).
    balanced=True: same drivers, each day's longest routes go to whoever has worked least so far,
    still with a full 10 h off between shifts and <= 60 h a week."""
    from nhg_vrp.problem.schedule import assign_drivers

    if not balanced:
        return [d["duty"] for d in assign_drivers(tts)]
    rest = BREAK_H * DS_PER_H
    drv = [{"free_at": -rest, "duty": 0.0} for _ in range(n_drivers)]
    for day in DAYS:
        todays = sorted([x for x in tts if x["day"] == day], key=lambda x: -x["duty_h"])
        for x in todays:
            ok = [d for d in drv if d["free_at"] + rest <= x["dispatch"] and d["duty"] + x["duty_h"] <= cap_h]
            if not ok:  # fall back to the M2 rule if balancing cannot place a route
                return None
            d = min(ok, key=lambda d: d["duty"])
            d["free_at"], d["duty"] = x["return"], d["duty"] + x["duty_h"]
    return [d["duty"] for d in drv]


def cost_shock(plan, week, vans, sts, jobs, out):
    """Scenario: fuel +35% and overtime x2; measure driver overtime and re-balance the roster."""
    tts = [route_timetable(plan, r, d) for d in DAYS for r in week[d]]
    before = _roster_overtime(tts, balanced=False, n_drivers=0)
    after = _roster_overtime(tts, balanced=True, n_drivers=len(before))
    ot = lambda hs: sum(max(0.0, h - 40.0) for h in hs)  # noqa: E731
    miles = sum(route_cost(plan, r) for d in DAYS for r in week[d])
    row = {
        "scenario": "cost-shock",
        "day": "week",
        "vans_available": vans,
        "sts_available": sts,
        "routes_before": len(tts),
        "miles_before": miles,
        "routes_after": len(tts),
        "miles_after": miles,
        "extra_miles": 0,
        "fits_fleet": True,
        "drivers": len(before),
        "overtime_h_before": round(ot(before), 1),
        "overtime_h_after": None if after is None else round(ot(after), 1),
        "max_driver_h_before": round(max(before), 1),
        "max_driver_h_after": None if after is None else round(max(after), 1),
        "action": "routes unchanged (the router already minimizes miles, which fuel cost follows); "
        "re-balance the roster so no driver passes 40 h",
    }
    return [row], []


def _route_rows(scenario, inst, day, routes):
    """Route-level rows (vehicle, stops, miles, cube, hours, sequence) for a scenario's CSV."""
    out = []
    for k, r in enumerate(routes, 1):
        t = route_timetable(inst, r, day)
        out.append(
            {
                "scenario": scenario,
                "day": day,
                "route": f"{day}-{k:02d}",
                "vehicle": t["vehicle"],
                "stops": len(r),
                "miles": t["miles"],
                "cube": t["cube"],
                "capacity": t["capacity"],
                "drive_h": round(t["drive_h"], 2),
                "on_duty_h": round(t["duty_h"], 2),
                "sequence": "-".join(map(str, r)),
            }
        )
    return out


def merge_summary(path, names, new: pd.DataFrame) -> pd.DataFrame:
    """Combine this run's rows with the saved summary so a single-scenario run keeps the others.

    Rows for the scenarios just run replace their old rows; the other scenarios keep their last
    results, so `python main.py --report` still shows every playbook. Rows follow SCENARIOS order.
    """
    if not os.path.exists(path):
        return new
    old = pd.read_csv(path)
    old = old[~old["scenario"].isin(names)]
    df = pd.concat([old, new], ignore_index=True) if len(old) else new
    order = {n: i for i, n in enumerate(SCENARIOS)}
    return df.sort_values("scenario", key=lambda s: s.map(order), kind="stable").reset_index(drop=True)


RUNNERS = {"truck-out": truck_out, "friday-surge": friday_surge, "cost-shock": cost_shock}


def run(settings, names) -> pd.DataFrame:
    """Run the named scenarios (or 'all') against the final M2 plan; write results/scenarios/."""
    LOG.clear()
    names = list(SCENARIOS) if "all" in names else names
    out = os.path.join(settings.results_dir, "scenarios")
    os.makedirs(out, exist_ok=True)
    plan, week, vans, sts = final_plan(settings.data_dir, settings.results_dir)
    log(f"Disruption scenarios on the final M2 plan ({vans} Vans + {sts} Straight Trucks) | jobs={settings.jobs}")
    rows = []
    for name in names:
        t = time.perf_counter()
        r, routes = RUNNERS[name](plan, week, vans, sts, settings.jobs, out)
        rows += r
        if routes:
            pd.DataFrame(routes).to_csv(os.path.join(out, f"{name}_routes.csv"), index=False)
        for x in r:
            delta = "" if x.get("extra_miles") is None else f"{x['extra_miles']:+d} mi"
            log(f"  {name:12s} {x['day']:4s} {SCENARIOS[name]}: {x['action']} {delta}".rstrip())
            if name == "cost-shock":
                log(
                    f"  {'':17s} overtime above 40 h/driver: {x['overtime_h_before']} h -> "
                    f"{x['overtime_h_after']} h per week (longest week {x['max_driver_h_before']} h -> "
                    f"{x['max_driver_h_after']} h)"
                )
        log(f"  ({time.perf_counter() - t:.0f}s)")
    path = os.path.join(out, "scenario_summary.csv")
    df = merge_summary(path, names, pd.DataFrame(rows))
    df.to_csv(path, index=False)
    with open(os.path.join(out, "run_log.txt"), "w") as f:
        f.write("\n".join(LOG) + "\n")
    return df
