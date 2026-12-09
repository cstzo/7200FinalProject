"""Milestone 3 pipeline (Direction B): certified lower bounds and optimality gaps.

Called by main.py after M1 and M2 (it bounds the plans they produced, read from
results/m1 and results/m2). For each instance and day it computes
  * the two-cheapest-edges bound      (closed form, bounds/simple.py)
  * the cutting-plane LP bound        (HiGHS LP + valid cuts, bounds/lp_cuts.py)
and reports  gap = (plan miles - lower bound) / lower bound.

Instances bounded
  M1  Vans only, case days              plan = M1 final (ALNS)
  M2C mixed fleet, case days            plan = M2 rung C
  M2F mixed fleet, the plan's own days  plan = M2 final (rung F)   <- headline
  FLEX mixed fleet, ANY legal days      pooled relaxation, bounds every flex plan
Plus a calibration: the bound on the Rung 0 toy instances, whose true optimum
is known by enumeration (a bound must never exceed it).

Writes results/m3/: M3_results.xlsx, bounds_summary.csv, convergence_chart.png,
convergence_data.csv, run_log.txt
"""

from __future__ import annotations

import os
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from nhg_vrp.bounds.lp_cuts import CutLP, shortest_paths  # noqa: E402
from nhg_vrp.bounds.simple import two_edge_bound  # noqa: E402
from nhg_vrp.methods import flexday as F  # noqa: E402
from nhg_vrp.methods.bruteforce import default_toy_instance, enumerate_optimum  # noqa: E402
from nhg_vrp.problem.data import DAYS, load_instance  # noqa: E402
from nhg_vrp.problem.model import Limits  # noqa: E402
from nhg_vrp.parallel import pmap  # noqa: E402

LOG = []
BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e5e5e5"


def log(msg=""):
    """Print a line and keep it for run_log.txt."""
    print(msg, flush=True)
    LOG.append(msg)


def gap_pct(ub, lb):
    """Optimality gap in percent: (upper bound - lower bound) / lower bound."""
    return round(100 * (ub - lb) / lb, 2)


def _load(data, mixed, day_map):
    """Load the instance (Van or mixed fleet), optionally with a plan's delivery days."""
    inst = load_instance(data, mixed_fleet=mixed)
    return inst.with_days(day_map) if day_map else inst


def _bound_job(task):
    """One independent bound computation (module-level so worker processes can run it).
    ("day", data, mixed, day_map, day, time_cap)  -> one day's two-edge and cutting-plane bounds
    ("pooled", data, time_cap)                    -> the any-legal-day relaxation of the flex problem
    ("calib", data, n)                            -> Rung 0 toy instance: enumerated optimum vs bound"""
    kind, data = task[0], task[1]
    if kind == "day":
        _, _, mixed, day_map, d, cap = task
        inst = _load(data, mixed, day_map)
        orders = inst.orders_on(d)
        t = time.perf_counter()
        simple = two_edge_bound(inst, orders, Limits(margin_ds=0))["lb"]
        res = CutLP(inst, orders, sp=shortest_paths(inst)).run(time_limit=cap)
        traj = [(0.0, simple)] + [(tt, z) for tt, z in res["trajectory"]]
        return {
            "orders": len(orders),
            "two_edge_lb": simple,
            "lb": res["lb"],
            "edges": res["edges"],
            "cuts": res["cuts"],
            "rounds": res["rounds"],
            "stop": res["status"],
            "sec": time.perf_counter() - t,
            "traj": traj,
        }
    if kind == "pooled":
        mixed = load_instance(data, mixed_fleet=True)
        forbidden = set()  # two visits of one store fall on different days, so their orders never share a route
        for s in F.build_stores(mixed).values():
            for a in range(s.k):
                for b in range(a + 1, s.k):
                    forbidden |= {(min(o, p), max(o, p)) for o in s.visits[a] for p in s.visits[b]}
        t = time.perf_counter()
        res = CutLP(mixed, mixed.order_ids, sp=shortest_paths(mixed), forbidden=forbidden).run(time_limit=task[2])
        return {**res, "sec": time.perf_counter() - t}
    van = load_instance(data)
    toy = default_toy_instance(van, task[2])
    opt = enumerate_optimum(van, toy, Limits(margin_ds=0))["opt_miles"]
    lb = CutLP(van, toy, sp=shortest_paths(van)).run(time_limit=60)["lb"]
    return {
        "stops": task[2],
        "true_optimum": opt,
        "cut_lp_lb": round(lb, 2),
        "bound_below_optimum": lb <= opt + 1e-6,
        "gap_pct": gap_pct(opt, lb),
    }


def weekly_curve(per_day: dict, grid: np.ndarray, kind: str) -> np.ndarray:
    """Sum of per-day step functions on a common time grid (days solved in parallel).
    kind='ub' keeps the running minimum, 'lb' the running maximum."""
    total = np.zeros_like(grid, dtype=float)
    for d, pts in per_day.items():
        pts = sorted(pts)
        vals = np.full_like(grid, np.nan, dtype=float)
        best = None
        k = 0
        for gi, g in enumerate(grid):
            while k < len(pts) and pts[k][0] <= g:
                v = pts[k][1]
                best = v if best is None else (min(best, v) if kind == "ub" else max(best, v))
                k += 1
            vals[gi] = np.nan if best is None else best
        total += vals
    return total


def _curves(ub_trace: pd.DataFrame, lb_trajs: dict):
    """Weekly UB and LB step curves on one log-spaced time grid."""
    ub_days = {d: list(zip(g.t_sec, g.miles)) for d, g in ub_trace.groupby("day")}
    pts = [t for v in lb_trajs.values() for t, _ in v] + list(ub_trace.t_sec)
    grid = np.unique(np.concatenate([np.geomspace(0.01, max(pts) * 1.02, 400), pts]))
    grid = grid[grid > 0]
    return grid, weekly_curve(ub_days, grid, "ub"), weekly_curve(lb_trajs, grid, "lb")


def convergence_chart(panels: list, out_png: str, out_csv: str):
    """Small multiples, one panel per instance: best plan (UB) falling, certified bound (LB) climbing.
    panels = [(title, ub_trace DataFrame, lb trajectories by day)]"""
    fig, axes = plt.subplots(1, len(panels), figsize=(4.6 * len(panels), 4.0), dpi=160, sharex=True)
    frames = []
    for ax, (title, ub_trace, trajs) in zip(np.atleast_1d(axes), panels):
        grid, ub, lb = _curves(ub_trace, trajs)
        frames.append(pd.DataFrame({"instance": title, "t_sec": grid, "best_plan_miles": ub, "certified_lb_miles": lb}))
        ok = ~np.isnan(ub) & ~np.isnan(lb)
        ub_end, lb_end = ub[ok][-1], lb[ok][-1]
        ax.fill_between(grid[ok], lb[ok], ub[ok], step="post", color="#efefef", lw=0)
        ax.step(grid, ub, where="post", color=BLUE, lw=2, label="Best legal plan found (upper bound)")
        ax.step(grid, lb, where="post", color=ORANGE, lw=2, label="Certified lower bound")
        ax.set_xscale("log")
        ax.set_ylim(lb[~np.isnan(lb)][0] * 0.97, np.nanmax(ub) * 1.02)
        ax.annotate(
            f"{ub_end:,.0f}",
            (grid[ok][-1], ub_end),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            color=INK,
            fontsize=9,
        )
        ax.annotate(
            f"{lb_end:,.0f}",
            (grid[ok][-1], lb_end),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            color=INK,
            fontsize=9,
        )
        ax.set_title(f"{title}: gap {100 * (ub_end - lb_end) / lb_end:.1f}%", loc="left", color=INK, fontsize=10)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        for sp in ("left", "bottom"):
            ax.spines[sp].set_color(GRID)
        ax.tick_params(colors=INK2, labelsize=8)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:,.0f}"))
        ax.grid(axis="y", color=GRID, lw=0.6)
        ax.set_xlabel("Seconds of compute (log scale; days and seeds run in parallel)", color=INK2, fontsize=9)
    np.atleast_1d(axes)[0].set_ylabel("Weekly miles", color=INK2)
    h, lab = np.atleast_1d(axes)[0].get_legend_handles_labels()
    fig.legend(h, lab, loc="lower center", ncol=2, frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0.07, 0.97, 1))
    fig.savefig(out_png)
    plt.close(fig)
    pd.concat(frames).to_csv(out_csv, index=False)


def run(settings) -> dict:
    """Run Milestone 3 with nhg_vrp.config.Settings; needs results/m1 and results/m2."""
    LOG.clear()
    t_all = time.perf_counter()
    out = os.path.join(settings.results_dir, "m3")
    os.makedirs(out, exist_ok=True)
    m1_dir, m2_dir = os.path.join(settings.results_dir, "m1"), os.path.join(settings.results_dir, "m2")
    tpd = settings.m3.lp_time_per_day
    log(f"NHG M3 (Direction B): certified lower bounds | jobs={settings.jobs}")

    # upper bounds: the plans produced by M1 and M2
    m1_routes = pd.read_excel(os.path.join(m1_dir, "M1_results.xlsx"), sheet_name="Final_Routes")
    ub_m1 = m1_routes.groupby("day").miles.sum().to_dict()
    byday = pd.read_excel(os.path.join(m2_dir, "M2_results.xlsx"), sheet_name="ByDay")
    ub_c = byday[byday.rung == "C"].set_index("day").miles.to_dict()
    ub_f = byday[byday.rung == "F"].set_index("day").miles.to_dict()
    days_f = pd.read_csv(os.path.join(m2_dir, "final_order_days.csv"))
    map_f = {int(r.ORDERID): r.plan_day for r in days_f.itertuples()}
    instances = (("M1", False, None, ub_m1), ("M2C", True, None, ub_c), ("M2F", True, map_f, ub_f))

    # every bound is independent: one pool, longest task (the time-capped pooled bound) first
    data = settings.data_dir
    day_tasks = [("day", data, mixed, dmap, d, tpd) for _, mixed, dmap, _ in instances for d in DAYS]
    toy_sizes = list(range(6, min(settings.m1.toy_max, 9) + 1))
    res = pmap(
        _bound_job,
        [("pooled", data, settings.m3.pooled_time)] + day_tasks + [("calib", data, n) for n in toy_sizes],
        settings.jobs,
    )
    pooled, day_res, calib = res[0], res[1 : 1 + len(day_tasks)], res[1 + len(day_tasks) :]

    rows, summary, all_trajs = [], [], {}
    for k, (name, _, _, ub) in enumerate(instances):
        r = []
        for i, d in enumerate(DAYS):
            x = day_res[k * len(DAYS) + i]
            all_trajs.setdefault(name, {})[d] = x["traj"]
            r.append(
                {
                    "instance": name,
                    "day": d,
                    "orders": x["orders"],
                    "plan_miles": ub[d],
                    "two_edge_lb": round(x["two_edge_lb"], 1),
                    "cut_lp_lb": round(x["lb"], 2),
                    "gap_pct": gap_pct(ub[d], x["lb"]),
                    "edges": x["edges"],
                    "cuts": x["cuts"],
                    "rounds": x["rounds"],
                    "stop": x["stop"],
                    "sec": round(x["sec"], 1),
                }
            )
            log(
                f"  {name:4s} {d}: plan {ub[d]:5d}  LB {x['lb']:8.1f}  gap {r[-1]['gap_pct']:5.1f}%  "
                f"({x['cuts']} cuts, {x['rounds']} rounds, {r[-1]['sec']}s)"
            )
        rows += r
        ubw, lbw = sum(ub.values()), sum(x["cut_lp_lb"] for x in r)
        summary.append(
            {
                "instance": name,
                "plan_miles": ubw,
                "two_edge_lb": round(sum(x["two_edge_lb"] for x in r), 1),
                "certified_lb": round(lbw, 1),
                "gap_pct": gap_pct(ubw, lbw),
                "bound_sec": round(sum(x["sec"] for x in r), 1),
            }
        )
        log(f"{name}: plan {ubw} mi, certified LB {lbw:,.1f} mi, gap {summary[-1]['gap_pct']}%")

    ubw = sum(ub_f.values())
    summary.append(
        {
            "instance": "FLEX",
            "plan_miles": ubw,
            "two_edge_lb": None,
            "certified_lb": round(pooled["lb"], 1),
            "gap_pct": gap_pct(ubw, pooled["lb"]),
            "bound_sec": round(pooled["sec"], 1),
        }
    )
    log(
        f"FLEX (any legal days, pooled): plan {ubw} mi, certified LB {pooled['lb']:,.1f} mi, "
        f"gap {summary[-1]['gap_pct']}% ({pooled['rounds']} rounds, stopped: {pooled['status']})"
    )
    for c in calib:
        log(
            f"  calibration n={c['stops']}: optimum {c['true_optimum']}, bound {c['cut_lp_lb']:.1f} "
            f"(gap {c['gap_pct']}%)"
        )

    # convergence chart: UB traces recorded by the M1/M2 ALNS runs, LB traces from the cutting-plane rounds above
    png, csv = os.path.join(out, "convergence_chart.png"), os.path.join(out, "convergence_data.csv")
    convergence_chart(
        [
            ("M1 plan (Vans, case days)", pd.read_csv(os.path.join(m1_dir, "ub_trace_alns.csv")), all_trajs["M1"]),
            ("M2 final plan (its own days)", pd.read_csv(os.path.join(m2_dir, "ub_trace_F.csv")), all_trajs["M2F"]),
        ],
        png,
        csv,
    )

    pd.DataFrame(summary).to_csv(os.path.join(out, "bounds_summary.csv"), index=False)
    with pd.ExcelWriter(os.path.join(out, "M3_results.xlsx"), engine="openpyxl") as w:
        pd.DataFrame(summary).to_excel(w, sheet_name="Summary", index=False)
        pd.DataFrame(rows).to_excel(w, sheet_name="ByDay", index=False)
        pd.DataFrame(calib).to_excel(w, sheet_name="Calibration_Rung0", index=False)
        pd.read_csv(csv).to_excel(w, sheet_name="ConvergenceData", index=False)
    log(f"Total wall time {time.perf_counter() - t_all:.0f}s. Wrote {out}/")
    with open(os.path.join(out, "run_log.txt"), "w") as f:
        f.write("\n".join(LOG) + "\n")
    return {"summary": summary, "calibration": calib, "by_day": rows}
