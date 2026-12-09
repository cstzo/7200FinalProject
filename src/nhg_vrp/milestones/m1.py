"""Milestone 1 pipeline: baseline optimizer (homogeneous Van fleet, case days).

Called by main.py. Runs the improvement ladder (direct shipping -> nearest
neighbour -> Clarke-Wright -> local search -> ALNS) on all five days, plus the
Rung 0 brute-force calibration, validates every plan with the Python port of the
Excel SolutionCheck macro, and writes results/m1/:
    benchmark_summary.csv       one row per method (miles, routes, fleet, drivers, runtime, checker)
    M1_results.xlsx             summary, per day, route/stop schedules, driver roster, Rung 0
    checker_sequence_<m>.txt    column-B paste list for Solution_Check.xlsm, per method
    run_log.txt                 console log

Rule: every route, including the drive back to the DC, fits in one shift
(<= 11 h driving, <= 14 h on duty).
"""

from __future__ import annotations

import os
import platform
import time
from types import SimpleNamespace

import pandas as pd

from nhg_vrp.methods.bruteforce import default_toy_instance, enumerate_optimum
from nhg_vrp.checks.checker import excel_check, to_sequence
from nhg_vrp.problem.data import DAYS, DS_PER_H, load_instance
from nhg_vrp.problem.model import Limits, route_cost, solution_cost
from nhg_vrp.problem.schedule import assign_drivers, fleet_size, hms, route_timetable
from nhg_vrp.methods.solver import METHOD_LABELS, METHODS, merge_seed_runs, seed_tasks, solve_day_method
from nhg_vrp.parallel import pmap

LOG = []


def log(msg=""):
    """Print a line and keep it for run_log.txt."""
    print(msg, flush=True)
    LOG.append(msg)


def _day_job(args):
    """One day, one method (and for ALNS one seed). Module-level so worker processes can run it."""
    data, method, day, kw = args
    inst = load_instance(data)
    t = time.perf_counter()
    trace = [] if method == "alns" else None
    routes, info = solve_day_method(inst, inst.orders_on(day), method, Limits(), trace=trace, **kw)
    # convergence trace (seconds since this run started, best miles so far); used by M3's chart
    rel = [(tt - t, miles) for tt, miles in (trace or []) if miles is not None]
    return routes, info, time.perf_counter() - t, rel


def run_method(data, method, kw, jobs):
    """Solve all five days. ALNS runs one task per (day, seed) on every core; results are
    merged per day with the same best-seed rule as a serial run, so they are identical."""
    if method != "alns":
        return {d: _day_job((data, method, d, kw)) for d in DAYS}
    per = seed_tasks(kw)
    res = pmap(_day_job, [(data, method, d, k) for d in DAYS for k in per], jobs)
    return {d: merge_seed_runs(res[i * len(per) : (i + 1) * len(per)]) for i, d in enumerate(DAYS)}


def evaluate(inst, routes_by_day):
    """Timetable every route, size the fleet, roster drivers and run the Excel checker port on the week."""
    tts = []
    for day in DAYS:
        for k, r in enumerate(routes_by_day[day], 1):
            tt = route_timetable(inst, r, day)
            tt["route_id"] = f"{day}-{k:02d}"
            tt["orders"] = r
            tts.append(tt)
    fleet = fleet_size(tts)
    drivers = assign_drivers(tts)
    chk = excel_check(inst, to_sequence(routes_by_day))
    return tts, fleet, drivers, chk


def run(settings) -> dict:
    """Run Milestone 1 with nhg_vrp.config.Settings; returns the headline numbers."""
    LOG.clear()
    a = SimpleNamespace(
        data=settings.data_dir,
        out=os.path.join(settings.results_dir, "m1"),
        jobs=settings.jobs,
        seeds=settings.m1.seeds,
        iters_fleet=settings.m1.iters_fleet,
        iters_miles=settings.m1.iters_miles,
        toy_max=settings.m1.toy_max,
    )
    os.makedirs(a.out, exist_ok=True)
    inst = load_instance(a.data)
    L = Limits()
    log(
        f"NHG M1 benchmark | python {platform.python_version()} | {platform.machine()} | "
        f"cpus={os.cpu_count()} jobs={a.jobs}"
    )
    log(
        f"orders={len(inst.order_ids)}  ALNS seeds=1..{a.seeds}  iters fleet/miles={a.iters_fleet}/{a.iters_miles}"
        f"  safety margin={L.margin / 10:.0f}s"
    )
    kw = {"seeds": tuple(range(1, a.seeds + 1)), "iters_fleet": a.iters_fleet, "iters_miles": a.iters_miles}

    summary, byday, seeds_rows = [], [], []
    final = None
    for m in METHODS:
        t = time.perf_counter()
        res = run_method(a.data, m, kw, a.jobs)
        wall = time.perf_counter() - t
        rbd = {d: res[d][0] for d in DAYS}
        if m == "alns":
            pd.DataFrame([{"day": d, "t_sec": round(tt, 3), "miles": mi} for d in DAYS for tt, mi in res[d][3]]).to_csv(
                os.path.join(a.out, "ub_trace_alns.csv"), index=False
            )
        tts, fleet, drivers, chk = evaluate(inst, rbd)
        miles = solution_cost(inst, [r for d in DAYS for r in rbd[d]])
        assert miles == chk["total_miles"], "checker mileage mismatch"
        cpu = sum(res[d][2] for d in DAYS)
        assert all(r["brk"] == 0 for r in chk["routes"]), "single-shift plan needs a break in the checker"
        util = sum(x["cube"] for x in tts) / (3200 * len(tts))
        row = {
            "method": METHOD_LABELS[m],
            "key": m,
            "weekly_miles": miles,
            "annual_miles_x52": miles * 52,
            "routes_per_week": len(tts),
            **{f"routes_{d}": fleet["routes_per_day"][d] for d in DAYS},
            "vehicles_needed": fleet["vehicles"],
            "sleeper_cabs": fleet["sleeper_cabs"],
            "day_cabs": fleet["day_cabs"],
            "sleeper_routes": sum(x["sleeper"] for x in tts),
            "drivers_needed": len(drivers),
            "avg_cube_util": round(util, 4),
            "total_drive_h": round(sum(x["drive_h"] for x in tts), 3),
            "total_duty_h": round(sum(x["duty_h"] for x in tts), 3),
            "solve_sec_sum": round(cpu, 2),
            "wall_sec": round(wall, 2),
            "checker_as_coded": chk["feasible_as_coded"],
            "checker_strict": chk["feasible_strict"],
            "checker_return_breaks": sum(1 for r in chk["routes"] if r["brk"] > 0),
            "vs_cw_pct": None,
        }
        summary.append(row)
        for d in DAYS:
            byday.append(
                {
                    "method": m,
                    "day": d,
                    "miles": sum(route_cost(inst, r) for r in rbd[d]),
                    "routes": len(rbd[d]),
                    "orders": len(inst.orders_on(d)),
                    "cube": sum(inst.order_cube[o] for o in inst.orders_on(d)),
                    "sec": round(res[d][2], 2),
                }
            )
            for p in res[d][1].get("per_seed", []):
                seeds_rows.append({"day": d, **p, "sec": round(p["sec"], 2)})
        with open(os.path.join(a.out, f"checker_sequence_{m}.txt"), "w") as f:
            f.write("\n".join(map(str, to_sequence(rbd))) + "\n")
        log(
            f"{METHOD_LABELS[m]:45s} miles={miles:6d}  routes={len(tts):3d}  vehicles={fleet['vehicles']:2d} "
            f"drivers={len(drivers):2d}  time={cpu:8.2f}s  "
            f"checker={'PASS' if chk['feasible_as_coded'] else 'FAIL'}/{'PASS' if chk['feasible_strict'] else 'FAIL'}"
        )
        if m == "alns":
            final = (rbd, tts, fleet, drivers, chk)
    cw = next(r for r in summary if r["key"] == "cw")["weekly_miles"]
    for r in summary:
        r["vs_cw_pct"] = round(100 * (r["weekly_miles"] - cw) / cw, 2)

    # ---------------- Rung 0: brute force calibration ----------------
    log("\nRung 0 - exhaustive enumeration on toy instances (Mon, first n distinct-zip orders <=60 mi from DC, 1 Van)")
    bf_rows = []
    for n in range(6, a.toy_max + 1):
        toy = default_toy_instance(inst, n)
        bf = enumerate_optimum(inst, toy, L)
        row = {
            "n_stops": n,
            "orders": " ".join(map(str, toy)),
            "permutations": __import__("math").factorial(n),
            "feasible_perms": bf["feasible_perms"],
            "opt_miles": bf["opt_miles"],
            "enum_sec": round(bf["sec"], 3),
            "opt_tour": " ".join(map(str, bf["tour"])),
        }
        for m in ("nn", "cw", "cw_ls", "alns"):
            kw_toy = {"seeds": (1, 2, 3), "iters_fleet": 300, "iters_miles": 500}
            t = time.perf_counter()
            routes, _ = solve_day_method(inst, toy, m, L, **kw_toy)
            row[f"{m}_miles"] = solution_cost(inst, routes)
            row[f"{m}_routes"] = len(routes)
            row[f"{m}_gap_pct"] = round(100 * (row[f"{m}_miles"] - bf["opt_miles"]) / bf["opt_miles"], 2)
            row[f"{m}_sec"] = round(time.perf_counter() - t, 3)
        bf_rows.append(row)
        log(
            f"  n={n}: opt={bf['opt_miles']} mi ({bf['sec']:.2f}s enum)  NN {row['nn_gap_pct']:+.1f}%  "
            f"CW {row['cw_gap_pct']:+.1f}%  CW+LS {row['cw_ls_gap_pct']:+.1f}%  ALNS {row['alns_gap_pct']:+.1f}%"
        )

    # ---------------- outputs ----------------
    rbd, tts, fleet, drivers, chk = final
    route_rows, stop_rows = [], []
    for x in tts:
        route_rows.append(
            {
                "route_id": x["route_id"],
                "day": x["day"],
                "stops": len(x["orders"]),
                "dispatch": hms(x["dispatch"]),
                "last_delivery_done": hms(x["last_delivery_end"]),
                "return_to_DC": hms(x["return"])
                + ("" if x["return"] < (DAYS.index(x["day"]) + 1) * 24 * DS_PER_H else " (+1 day)"),
                "miles": x["miles"],
                "cube": x["cube"],
                "cube_util": round(x["cube"] / 3200, 3),
                "drive_h": round(x["drive_h"], 3),
                "unload_h": round(x["unload_h"], 3),
                "on_duty_h": round(x["duty_h"], 3),
                "break_h": x["break_h"],
                "cab": "Sleeper" if x["sleeper"] else "Day cab",
                "drive_h_at_last_stop": round(x["drive_at_last_h"], 3),
                "duty_h_at_last_stop": round(x["duty_at_last_h"], 3),
                "sequence": " > ".join(["DC"] + [str(o) for o in x["orders"]] + ["DC"]),
            }
        )
        for k, s in enumerate(x["stops"], 1):
            stop_rows.append(
                {
                    "route_id": x["route_id"],
                    "seq": k,
                    "order": s["order"],
                    "zip": f"{s['zip']:05d}",
                    "city": s["city"],
                    "cube": s["cube"],
                    "miles_from_prev": s["miles_from_prev"],
                    "arrive": hms(s["arrive"]),
                    "depart": hms(s["depart"]),
                }
            )
    drv_rows = []
    for k, d in enumerate(drivers, 1):
        plan = {day: "" for day in DAYS}
        for i in d["routes"]:
            x = tts[i]
            plan[x["day"]] += f"{x['route_id']} ({hms(x['dispatch'])}-{hms(x['return'])}{'*' if x['sleeper'] else ''})"
        drv_rows.append(
            {"driver": f"D{k:02d}", **plan, "routes": len(d["routes"]), "weekly_on_duty_h": round(d["duty"], 2)}
        )
    chk_rows = [{"check": k, "pass": v} for k, v in chk["flags"].items()]
    chk_rows += [
        {"check": "TOTAL as coded in VBA", "pass": chk["feasible_as_coded"]},
        {"check": "TOTAL strict (incl. on-duty and 8-18 checks)", "pass": chk["feasible_strict"]},
        {"check": "Total distance (Z13)", "pass": chk["total_miles"]},
        {"check": "# vehicles / routes (Z14)", "pass": chk["vehicles"]},
    ]

    pd.DataFrame(summary).to_csv(os.path.join(a.out, "benchmark_summary.csv"), index=False)
    xl = os.path.join(a.out, "M1_results.xlsx")
    with pd.ExcelWriter(xl, engine="openpyxl") as w:
        pd.DataFrame(summary).to_excel(w, sheet_name="Summary", index=False)
        pd.DataFrame(byday).to_excel(w, sheet_name="ByDay", index=False)
        pd.DataFrame(route_rows).to_excel(w, sheet_name="Final_Routes", index=False)
        pd.DataFrame(stop_rows).to_excel(w, sheet_name="Final_StopSchedule", index=False)
        pd.DataFrame(drv_rows).to_excel(w, sheet_name="Final_DriverRoster", index=False)
        pd.DataFrame(seeds_rows).to_excel(w, sheet_name="ALNS_PerSeed", index=False)
        pd.DataFrame(bf_rows).to_excel(w, sheet_name="Rung0_BruteForce", index=False)
        pd.DataFrame(chk_rows).to_excel(w, sheet_name="Final_CheckerPort", index=False)
        pd.DataFrame({"Order ID (paste into SolutionCheck!B2)": to_sequence(rbd)}).to_excel(
            w, sheet_name="Checker_Paste", index=False
        )
    log(
        f"\nFinal plan: {chk['total_miles']} mi/week ({chk['total_miles'] * 52:,} mi/yr), {len(tts)} routes, "
        f"{fleet['vehicles']} trucks, {len(drivers)} drivers"
    )
    log(f"Wrote {xl}")
    with open(os.path.join(a.out, "run_log.txt"), "w") as f:
        f.write("\n".join(LOG) + "\n")
    return {
        "ladder": summary,
        "final_miles": chk["total_miles"],
        "routes": len(tts),
        "trucks": fleet["vehicles"],
        "drivers": len(drivers),
        "checker_ok": chk["feasible_strict"],
        "rung0": bf_rows,
        "by_day": byday,
    }
