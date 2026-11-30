"""Milestone 2 pipeline: mixed Van + Straight Truck fleet and flexible delivery days.

Called by main.py.
Two-stage heuristic: stage 1 assigns each store's visits to weekdays, stage 2
routes each day with the M1 engine (now vehicle-type aware).

Ladder (every rung uses the same routing engine and budget):
  A  M1 baseline          Van only, case days            (ignores the Straight-Truck rule)
  B  Split fleet          ST orders on ST-only routes, case days
  C  Joint fleet          ST routes may also carry unflagged orders, case days
  D  + balance-greedy     days balanced by volume only (geography-blind)
  E  + geographic sweep   cluster-first: angular sectors around the DC
  F  + routing-aware      simulated annealing on days, scored by re-routing (final)

Rules: per-order ST flags; daily volume within +/-10% of the mean; stores keep
their number of visit days; 2- and 3-day stores get no back-to-back days; single
shift (every route back at the DC within 11 h driving / 14 h on duty).

Writes results/m2/:
    M2_results.xlsx, benchmark_m2.csv, final_checker_sequence.txt, final_order_days.csv, run_log.txt,
    ub_trace_F.csv  (time-stamped best-plan miles of the final rung, for M3's convergence chart)
"""

from __future__ import annotations

import multiprocessing as mp
import os
import platform
import time
from types import SimpleNamespace

import pandas as pd

from nhg_vrp.methods import flexday as F
from nhg_vrp.checks.checker import excel_check, to_sequence
from nhg_vrp.reporting.cost import CostRates, cost_drivers, dominates, weekly_cost
from nhg_vrp.problem.data import DAYS, load_instance
from nhg_vrp.problem.model import ST, VAN, Limits, route_cost, route_type
from nhg_vrp.problem.schedule import assign_drivers, fleet_mix_options, hms, recommend_fleet_mix, route_timetable
from nhg_vrp.methods.solver import solve_day_method
from nhg_vrp.checks.validate import check_m2

LOG = []
TOL = 0.10

CONFIGS = [
    ("A", "M1 baseline: Van only, case days (ignores ST rule)", "van", "fixed"),
    ("B", "Split fleet: ST orders on ST-only routes, case days", "split", "fixed"),
    ("C", "Joint mixed fleet, case days", "joint", "fixed"),
    ("D", "Joint fleet + balance-greedy days", "joint", "greedy"),
    ("E", "Joint fleet + geographic sweep days", "joint", "sweep"),
    ("F", "Joint fleet + routing-aware day search (final)", "joint", "search"),
]


def log(msg=""):
    print(msg, flush=True)
    LOG.append(msg)


def _day_job(args):
    data, method, day, kw, fleet, day_map = args
    inst = load_instance(data, mixed_fleet=(fleet != "van")).with_days(day_map)
    L = Limits()
    orders = inst.orders_on(day)
    t = time.perf_counter()
    trace = [] if method == "alns" else None
    if fleet == "split":
        st = [o for o in orders if inst.is_st(o)]
        rest = [o for o in orders if not inst.is_st(o)]
        routes, info = [], {"per_seed": []}
        for part in (st, rest):
            if part:
                r, i = solve_day_method(inst, part, method, L, **kw)
                routes += r
                info["per_seed"] += i.get("per_seed", [])
    else:
        routes, info = solve_day_method(inst, orders, method, L, trace=trace, **kw)
    # convergence trace in seconds since this day's solve started
    rel = [(tt - t, miles) for tt, miles in (trace or []) if miles is not None]
    return day, routes, info, time.perf_counter() - t, rel


def _search_job(args):
    data, seed, iters, rotations = args
    inst = load_instance(data, mixed_fleet=True)
    S = F.build_stores(inst)
    start = F.sweep_assignment(inst, S, TOL, rotations=rotations)
    t = time.perf_counter()
    a = F.routing_aware_search(inst, S, start, TOL, iters=iters, seed=seed)
    return seed, a.pat, F.proxy_cost(inst, a, Limits()), time.perf_counter() - t


def route_week(data, method, kw, fleet, day_map, jobs):
    tasks = [(data, method, d, kw, fleet, day_map) for d in DAYS]
    if jobs > 1 and method == "alns":
        with mp.get_context("spawn").Pool(jobs) as pool:
            res = pool.map(_day_job, tasks)
    else:
        res = [_day_job(t) for t in tasks]
    return {d: (r, i, s, tr) for d, r, i, s, tr in res}


def evaluate(base, plan, rbd, flex):
    L = Limits()
    tts = []
    for d in DAYS:
        for k, r in enumerate(rbd[d], 1):
            tt = route_timetable(plan, r, d, L)
            tt["route_id"] = f"{d}-{k:02d}"
            tt["orders"] = r
            tts.append(tt)
    mix = recommend_fleet_mix(tts)
    drivers = assign_drivers(tts)
    chk = excel_check(plan, to_sequence(rbd))
    m2 = check_m2(base, plan, rbd, TOL, flex=flex)
    peak = lambda t: max(sum(1 for x in tts if x["day"] == d and x["vehicle"] == t) for d in DAYS)
    return {
        "tts": tts,
        "mix": mix,
        "drivers": drivers,
        "chk": chk,
        "m2": m2,
        "miles": sum(x["miles"] for x in tts),
        "routes": len(tts),
        "vans_planned": peak(VAN),
        "sts_planned": peak(ST),
        "util": sum(x["cube"] for x in tts) / sum(x["capacity"] for x in tts),
    }


def run(settings) -> dict:
    """Run Milestone 2 with nhg_vrp.config.Settings; returns the headline numbers."""
    LOG.clear()
    m = settings.m2
    a = SimpleNamespace(
        data=settings.data_dir,
        out=os.path.join(settings.results_dir, "m2"),
        jobs=settings.jobs,
        seeds=m.seeds,
        iters_fleet=m.iters_fleet,
        iters_miles=m.iters_miles,
        day_iters=m.day_iters,
        day_seeds=m.day_seeds,
        rotations=m.rotations,
    )
    rates = CostRates.from_json(m.cost_rates) if m.cost_rates else None
    os.makedirs(a.out, exist_ok=True)
    t_all = time.perf_counter()
    log(f"NHG M2 benchmark | python {platform.python_version()} | cpus={os.cpu_count()} jobs={a.jobs}")
    log(
        f"ALNS seeds=1..{a.seeds} iters={a.iters_fleet}/{a.iters_miles} | day search seeds=1..{a.day_seeds} "
        f"iters={a.day_iters} | sweep rotations={a.rotations} | balance tol=+/-{TOL:.0%}"
    )
    base = load_instance(a.data, mixed_fleet=False)
    mixed = load_instance(a.data, mixed_fleet=True)
    S = F.build_stores(mixed)
    L = Limits()

    # ---------------- stage 1: day assignments ----------------
    assign, stage1_sec = {}, {}
    t = time.perf_counter()
    assign["fixed"] = F.fixed_assignment(S)
    stage1_sec["fixed"] = time.perf_counter() - t
    t = time.perf_counter()
    assign["greedy"] = F.balance_greedy(S)
    stage1_sec["greedy"] = time.perf_counter() - t
    t = time.perf_counter()
    assign["sweep"] = F.sweep_assignment(mixed, S, TOL, rotations=a.rotations)
    stage1_sec["sweep"] = time.perf_counter() - t
    log(f"\nStage 1 (days): sweep proxy {F.proxy_cost(mixed, assign['sweep'], L)} mi in {stage1_sec['sweep']:.1f}s")
    t = time.perf_counter()
    tasks = [(a.data, s, a.day_iters, a.rotations) for s in range(1, a.day_seeds + 1)]
    if a.jobs > 1:
        with mp.get_context("spawn").Pool(min(a.jobs, len(tasks))) as pool:
            res = pool.map(_search_job, tasks)
    else:
        res = [_search_job(x) for x in tasks]
    cands = []
    for seed, pat, proxy, sec in res:
        cand = F.Assignment(S, pat)
        rescore = sum(
            route_cost(mixed, r)
            for d in DAYS
            for r in solve_day_method(
                mixed.with_days(cand.day_map()), mixed.with_days(cand.day_map()).orders_on(d), "cw_ls", L
            )[0]
        )
        cands.append((rescore, seed, cand))
        log(f"  day search seed {seed}: proxy {proxy} mi, CW+LS re-score {rescore} mi ({sec:.0f}s)")
    rescore, seed, assign["search"] = min(cands, key=lambda c: (c[0], c[1]))
    stage1_sec["search"] = time.perf_counter() - t + stage1_sec["sweep"]
    log(f"  -> keep seed {seed} ({rescore} mi)")
    for k, x in assign.items():
        log(f"  {k:7s} daily volume {x.vol}  max dev {x.max_dev():.1%}  spacing ok {x.spacing_ok()}")

    # ---------------- stage 2: routing per rung ----------------
    kw = {"seeds": tuple(range(1, a.seeds + 1)), "iters_fleet": a.iters_fleet, "iters_miles": a.iters_miles}
    rows, byday, seeds_rows, evals = [], [], [], {}
    log("")
    for key, desc, fleet, dm in CONFIGS:
        day_map = assign[dm].day_map()
        plan = (base if fleet == "van" else mixed).with_days(day_map)
        flex = dm != "fixed"
        out = {}
        for method in ("cw_ls", "alns"):
            t = time.perf_counter()
            res = route_week(a.data, method, kw, fleet, day_map, a.jobs)
            wall = time.perf_counter() - t
            rbd = {d: res[d][0] for d in DAYS}
            ev = evaluate(base, plan, rbd, flex)
            ev["solve_sec"] = sum(res[d][2] for d in DAYS)
            ev["wall"] = wall
            ev["rbd"] = rbd
            out[method] = ev
            if method == "alns" and key == "F":
                pd.DataFrame(
                    [{"day": d, "t_sec": round(tt, 3), "miles": mi} for d in DAYS for tt, mi in res[d][3]]
                ).to_csv(os.path.join(a.out, "ub_trace_F.csv"), index=False)
            if method == "alns":
                for d in DAYS:
                    byday.append(
                        {
                            "rung": key,
                            "day": d,
                            "miles": sum(route_cost(plan, r) for r in rbd[d]),
                            "routes": len(rbd[d]),
                            "st_routes": sum(1 for r in rbd[d] if route_type(plan, r) == ST),
                            "cube": sum(plan.order_cube[o] for o in plan.orders_on(d)),
                            "orders": len(plan.orders_on(d)),
                            "sec": round(res[d][2], 2),
                        }
                    )
                    for p in res[d][1].get("per_seed", []):
                        seeds_rows.append({"rung": key, "day": d, **p, "sec": round(p["sec"], 2)})
        ev = out["alns"]
        assert ev["chk"]["feasible_strict"] and all(r["brk"] == 0 for r in ev["chk"]["routes"]), key
        evals[key] = (plan, ev)
        m2ok = ev["m2"]["ok"] if fleet != "van" else None
        cd = cost_drivers(ev["tts"], ev["mix"]["vans"], ev["mix"]["sts"], ev["drivers"])
        ev["cd"] = cd
        rows.append(
            {
                "rung": key,
                "method": desc,
                "weekly_miles": ev["miles"],
                "annual_miles_x52": ev["miles"] * 52,
                "cw_ls_miles": out["cw_ls"]["miles"],
                "routes": ev["routes"],
                "vans_as_planned": ev["vans_planned"],
                "sts_as_planned": ev["sts_planned"],
                "fleet_vans": ev["mix"]["vans"],
                "fleet_sts": ev["mix"]["sts"],
                "fleet_total": ev["mix"]["total"],
                "drivers": len(ev["drivers"]),
                "driver_on_duty_h": cd["driver_hours"],
                "van_miles": cd["van_miles"],
                "st_miles": cd["st_miles"],
                **({"weekly_cost": round(weekly_cost(cd, rates), 2)} if rates else {}),
                "avg_utilization": round(ev["util"], 4),
                "max_daily_volume_dev": round(ev["m2"]["max_daily_dev"], 4),
                "spacing_rule_ok": ev["m2"]["spacing_ok"],
                "st_rule_ok": ev["m2"]["flags"]["st_orders_on_straight_trucks"] if fleet != "van" else False,
                "all_m2_rules_ok": m2ok,
                "excel_checker_port": ev["chk"]["feasible_strict"],
                "stage1_days_sec": round(stage1_sec[dm], 2),
                "stage2_alns_sec": round(ev["solve_sec"], 2),
            }
        )
        log(
            f"{key} {desc:50s} ALNS {ev['miles']:5d} mi (CW+LS {out['cw_ls']['miles']}) routes {ev['routes']:2d} "
            f"fleet {ev['mix']['vans']}V+{ev['mix']['sts']}ST drivers {len(ev['drivers'])} "
            f"util {ev['util']:.1%} maxdev {ev['m2']['max_daily_dev']:.1%} "
            f"rules {'OK' if m2ok else ('n/a' if m2ok is None else 'FAIL')} "
            f"time {stage1_sec[dm] + ev['solve_sec']:.0f}s"
        )
    A = next(r for r in rows if r["rung"] == "A")
    C = next(r for r in rows if r["rung"] == "C")
    cds = {k: v[1]["cd"] for k, v in evals.items()}
    for r in rows:
        r["cheaper_than_M1_at_any_rates"] = dominates(cds[r["rung"]], cds["A"])
        r["cheaper_than_C_at_any_rates"] = dominates(cds[r["rung"]], cds["C"])
        r["miles_vs_M1_pct"] = round(100 * (r["weekly_miles"] - A["weekly_miles"]) / A["weekly_miles"], 2)
        r["miles_vs_C_pct"] = round(100 * (r["weekly_miles"] - C["weekly_miles"]) / C["weekly_miles"], 2)

    # ---------------- outputs for the final plan ----------------
    plan, ev = evals["F"]
    fin = assign["search"]
    route_rows, stop_rows, drv_rows = [], [], []
    for x in ev["tts"]:
        route_rows.append(
            {
                "route_id": x["route_id"],
                "day": x["day"],
                "vehicle": x["vehicle"],
                "stops": len(x["orders"]),
                "st_orders": sum(1 for o in x["orders"] if plan.is_st(o)),
                "dispatch": hms(x["dispatch"]),
                "back_at_DC": hms(x["return"]),
                "miles": x["miles"],
                "cube": x["cube"],
                "capacity": x["capacity"],
                "util": round(x["cube"] / x["capacity"], 3),
                "drive_h": round(x["drive_h"], 3),
                "unload_h": round(x["unload_h"], 3),
                "on_duty_h": round(x["duty_h"], 3),
                "st_capable": x["st_capable"],
                "sequence": " > ".join(["DC"] + [str(o) for o in x["orders"]] + ["DC"]),
            }
        )
        for k, s in enumerate(x["stops"], 1):
            stop_rows.append(
                {
                    "route_id": x["route_id"],
                    "vehicle": x["vehicle"],
                    "seq": k,
                    "order": s["order"],
                    "zip": f"{s['zip']:05d}",
                    "city": s["city"],
                    "cube": s["cube"],
                    "st_required": plan.is_st(s["order"]),
                    "arrive": hms(s["arrive"]),
                    "depart": hms(s["depart"]),
                }
            )
    for k, d in enumerate(ev["drivers"], 1):
        row = {"driver": f"D{k:02d}", **{day: "" for day in DAYS}}
        for i in d["routes"]:
            x = ev["tts"][i]
            row[x["day"]] = f"{x['route_id']} {x['vehicle']} ({hms(x['dispatch'])}-{hms(x['return'])})"
        row.update({"routes": len(d["routes"]), "weekly_on_duty_h": round(d["duty"], 2)})
        drv_rows.append(row)
    day_rows = []
    for z, s in sorted(S.items()):
        day_rows.append(
            {
                "zip": f"{z:05d}",
                "city": mixed.city.get(z, ""),
                "visit_days": s.k,
                "weekly_cube": sum(s.cubes),
                "st_orders": sum(1 for v in s.visits for o in v if mixed.is_st(o)),
                "case_days": "/".join(DAYS[d] for d in s.orig),
                "new_days": "/".join(DAYS[d] for d in fin.pat[z]),
                "moved": tuple(fin.pat[z]) != s.orig,
            }
        )
    bal_rows = [
        {
            "assignment": k,
            **{DAYS[i]: v for i, v in enumerate(x.vol)},
            "max_dev": round(x.max_dev(), 4),
            "spacing_ok": x.spacing_ok(),
        }
        for k, x in assign.items()
    ]
    mix_rows = fleet_mix_options(ev["tts"])
    order_rows = [
        {
            "ORDERID": o,
            "TOZIP": f"{mixed.zips[mixed.order_node[o]]:05d}",
            "CUBE": mixed.order_cube[o],
            "ST_required": mixed.order_st[o],
            "case_day": mixed.order_day[o],
            "plan_day": plan.order_day[o],
        }
        for o in mixed.order_ids
    ]
    chk_rows = [{"check": k, "pass": v} for k, v in ev["chk"]["flags"].items()]
    chk_rows += [{"check": f"M2: {k}", "pass": v} for k, v in ev["m2"]["flags"].items()]

    pd.DataFrame(rows).to_csv(os.path.join(a.out, "benchmark_m2.csv"), index=False)
    pd.DataFrame(order_rows).to_csv(os.path.join(a.out, "final_order_days.csv"), index=False)
    with open(os.path.join(a.out, "final_checker_sequence.txt"), "w") as f:
        f.write("\n".join(map(str, to_sequence(ev["rbd"]))) + "\n")
    xl = os.path.join(a.out, "M2_results.xlsx")
    with pd.ExcelWriter(xl, engine="openpyxl") as w:
        pd.DataFrame(rows).to_excel(w, sheet_name="Summary", index=False)
        pd.DataFrame(byday).to_excel(w, sheet_name="ByDay", index=False)
        pd.DataFrame(bal_rows).to_excel(w, sheet_name="DailyBalance", index=False)
        pd.DataFrame(day_rows).to_excel(w, sheet_name="Final_StoreDays", index=False)
        pd.DataFrame(route_rows).to_excel(w, sheet_name="Final_Routes", index=False)
        pd.DataFrame(stop_rows).to_excel(w, sheet_name="Final_StopSchedule", index=False)
        pd.DataFrame(drv_rows).to_excel(w, sheet_name="Final_DriverRoster", index=False)
        pd.DataFrame(mix_rows).to_excel(w, sheet_name="Final_FleetMixOptions", index=False)
        pd.DataFrame(seeds_rows).to_excel(w, sheet_name="ALNS_PerSeed", index=False)
        pd.DataFrame(chk_rows).to_excel(w, sheet_name="Final_Checks", index=False)
        pd.DataFrame(order_rows).to_excel(w, sheet_name="Final_OrderDays", index=False)
    F_ = next(r for r in rows if r["rung"] == "F")
    log(
        f"\nFinal plan (F): {F_['weekly_miles']} mi/week ({F_['annual_miles_x52']:,} mi/yr), {F_['routes']} routes, "
        f"fleet {F_['fleet_vans']} Vans + {F_['fleet_sts']} Straight Trucks, {F_['drivers']} drivers; "
        f"vs M1 {F_['miles_vs_M1_pct']:+.1f}% miles"
    )
    log(
        "Cost drivers (F vs A vs C): "
        + "; ".join(
            f"{k} " + "/".join(str(cds[x][k]) for x in ("F", "A", "C"))
            for k in ("van_miles", "st_miles", "vans", "sts", "drivers", "driver_hours")
        )
    )
    log(
        f"F cheaper than C at any rates: {F_['cheaper_than_C_at_any_rates']}; "
        f"than M1 at any rates: {F_['cheaper_than_M1_at_any_rates']}"
    )
    log(f"Total wall time {time.perf_counter() - t_all:.0f}s. Wrote {xl}")
    with open(os.path.join(a.out, "run_log.txt"), "w") as f:
        f.write("\n".join(LOG) + "\n")
    return {
        "ladder": rows,
        "final_miles": F_["weekly_miles"],
        "routes": F_["routes"],
        "vans": F_["fleet_vans"],
        "sts": F_["fleet_sts"],
        "drivers": F_["drivers"],
        "m1_miles": next(r for r in rows if r["rung"] == "A")["weekly_miles"],
        "rules_ok": bool(F_["all_m2_rules_ok"]),
        "checker_ok": bool(F_["excel_checker_port"]),
        "by_day": byday,
    }
