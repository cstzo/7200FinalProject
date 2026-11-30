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

LOG = []
BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e5e5e5"


def log(msg=""):
    print(msg, flush=True)
    LOG.append(msg)


def gap_pct(ub, lb):
    return round(100 * (ub - lb) / lb, 2)


def bound_instance(name, inst, ub_by_day, sp, time_per_day):
    """Bound one weekly instance day by day. Returns rows and per-day LB trajectories."""
    rows, trajs = [], {}
    for d in DAYS:
        orders = inst.orders_on(d)
        t = time.perf_counter()
        simple = two_edge_bound(inst, orders, Limits(margin_ds=0))["lb"]
        res = CutLP(inst, orders, sp=sp).run(time_limit=time_per_day)
        trajs[d] = [(0.0, simple)] + [(tt, z) for tt, z in res["trajectory"]]
        rows.append(
            {
                "instance": name,
                "day": d,
                "orders": len(orders),
                "plan_miles": ub_by_day[d],
                "two_edge_lb": round(simple, 1),
                "cut_lp_lb": round(res["lb"], 2),
                "gap_pct": gap_pct(ub_by_day[d], res["lb"]),
                "edges": res["edges"],
                "cuts": res["cuts"],
                "rounds": res["rounds"],
                "stop": res["status"],
                "sec": round(time.perf_counter() - t, 1),
            }
        )
        log(
            f"  {name:4s} {d}: plan {ub_by_day[d]:5d}  LB {res['lb']:8.1f}  gap {rows[-1]['gap_pct']:5.1f}%  "
            f"({res['cuts']} cuts, {res['rounds']} rounds, {rows[-1]['sec']}s)"
        )
    return rows, trajs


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
        ax.set_xlabel("Seconds of compute per day (log scale)", color=INK2, fontsize=9)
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
    van = load_instance(settings.data_dir)
    mixed = load_instance(settings.data_dir, mixed_fleet=True)
    sp = shortest_paths(van)
    tpd = settings.m3.lp_time_per_day
    log("NHG M3 (Direction B): certified lower bounds")

    # upper bounds: the plans produced by M1 and M2
    m1_routes = pd.read_excel(os.path.join(m1_dir, "M1_results.xlsx"), sheet_name="Final_Routes")
    ub_m1 = m1_routes.groupby("day").miles.sum().to_dict()
    byday = pd.read_excel(os.path.join(m2_dir, "M2_results.xlsx"), sheet_name="ByDay")
    ub_c = byday[byday.rung == "C"].set_index("day").miles.to_dict()
    ub_f = byday[byday.rung == "F"].set_index("day").miles.to_dict()
    days_f = pd.read_csv(os.path.join(m2_dir, "final_order_days.csv"))
    plan_f = mixed.with_days({int(r.ORDERID): r.plan_day for r in days_f.itertuples()})

    rows, summary, all_trajs = [], [], {}
    for name, inst, ub in (("M1", van, ub_m1), ("M2C", mixed, ub_c), ("M2F", plan_f, ub_f)):
        r, trajs = bound_instance(name, inst, ub, sp, tpd)
        rows += r
        all_trajs[name] = trajs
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

    # pooled any-day bound for the flexible-day problem
    stores = F.build_stores(mixed)
    forbidden = set()
    for s in stores.values():
        for a in range(s.k):
            for b in range(a + 1, s.k):
                for o in s.visits[a]:
                    for p in s.visits[b]:
                        forbidden.add((min(o, p), max(o, p)))
    t = time.perf_counter()
    pooled = CutLP(mixed, mixed.order_ids, sp=sp, forbidden=forbidden).run(time_limit=settings.m3.pooled_time)
    ubw = sum(ub_f.values())
    summary.append(
        {
            "instance": "FLEX",
            "plan_miles": ubw,
            "two_edge_lb": None,
            "certified_lb": round(pooled["lb"], 1),
            "gap_pct": gap_pct(ubw, pooled["lb"]),
            "bound_sec": round(time.perf_counter() - t, 1),
        }
    )
    log(
        f"FLEX (any legal days, pooled): plan {ubw} mi, certified LB {pooled['lb']:,.1f} mi, "
        f"gap {summary[-1]['gap_pct']}% ({pooled['rounds']} rounds, stopped: {pooled['status']})"
    )

    # calibration where the optimum is known (Rung 0 toy instances)
    calib = []
    for n in range(6, min(settings.m1.toy_max, 9) + 1):
        toy = default_toy_instance(van, n)
        opt = enumerate_optimum(van, toy, Limits(margin_ds=0))["opt_miles"]
        lb = CutLP(van, toy, sp=sp).run(time_limit=60)["lb"]
        calib.append(
            {
                "stops": n,
                "true_optimum": opt,
                "cut_lp_lb": round(lb, 2),
                "bound_below_optimum": lb <= opt + 1e-6,
                "gap_pct": gap_pct(opt, lb),
            }
        )
        log(f"  calibration n={n}: optimum {opt}, bound {lb:.1f} (gap {calib[-1]['gap_pct']}%)")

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
