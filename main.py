#!/usr/bin/env python3
"""NHG fleet optimizer - ONE command reproduces every reported result.

HOW TO RUN (from this folder, Python 3.10+):
    pip install -r requirements.txt
    python main.py               # M1 -> M2 -> M3, the reported numbers (~30 min on 2 cores, less on more)
    python main.py --report      # reprint the final results from results/ in 1 second, no recomputing
    python main.py --quick       # 4-minute smoke test -> results_quick/ (NOT the reported numbers)
    python main.py --only m3     # one milestone (M3 reads the M1/M2 plans already in results/)
    python main.py --jobs 4      # cap the CPU cores used (default: all; results never change)

WHAT YOU WILL SEE
    1. A banner: what will run, how long it takes, where the files go.
    2. Progress logs for each milestone, as [1/3] M1, [2/3] M2, [3/3] M3.
    3. A final one-screen report of how the results improved from M1 to M3
       (also saved to results/RESULTS.txt), ending in
           Direct shipping 40,908 -> M1 7,538 -> M2 6,831 mi/week,
           M3: proven within 6.5% of optimal.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
import time

# One math-library (BLAS/OpenMP) thread per process. The parallel workers already use every core;
# extra BLAS threads only compete with them, and on Windows each one reserves memory at start-up,
# which with many workers exhausts virtual memory ("DLL load failed ... paging file is too small").
# Set before numpy/scipy load; the spawned workers inherit it.
for _var in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from nhg_vrp.config import Settings  # noqa: E402
from nhg_vrp.problem.data import DataError  # noqa: E402
from nhg_vrp.problem.ingest import check_inputs  # noqa: E402
from nhg_vrp.reporting.journey import journey_report  # noqa: E402


def summary_markdown(results_dir: str, quick: bool) -> str:
    """Rebuild the one-page summary from the files in results_dir (so a partial --only run keeps it complete)."""
    import pandas as pd

    def path(*p):
        """Path inside the results folder."""
        return os.path.join(results_dir, *p)

    out = [
        "# NHG optimizer - results summary",
        "",
        f"Built from `{results_dir}/` by `python main.py{' --quick' if quick else ''}`."
        + (" **Quick mode: NOT the reported numbers.**" if quick else ""),
        "",
    ]
    if os.path.exists(path("m1", "benchmark_summary.csv")):
        b = pd.read_csv(path("m1", "benchmark_summary.csv"))
        out += [
            "## M1 - baseline optimizer (Vans only, case days)",
            "",
            "| Method | Miles/week | Routes | Trucks | Drivers | Solver time (s) | Checker |",
            "|---|---|---|---|---|---|---|",
        ]
        for x in b.itertuples():
            out.append(
                f"| {x.method} | {x.weekly_miles:,} | {x.routes_per_week} | {x.vehicles_needed} | "
                f"{x.drivers_needed} | {x.solve_sec_sum} | {'PASS' if x.checker_strict else 'FAIL'} |"
            )
        f = b.iloc[-1]
        out += [
            "",
            f"Final plan: **{f.weekly_miles:,} miles/week**, {f.vehicles_needed} trucks, {f.drivers_needed} drivers.",
            "",
        ]
    if os.path.exists(path("m2", "benchmark_m2.csv")):
        b = pd.read_csv(path("m2", "benchmark_m2.csv"))
        out += [
            "## M2 - mixed fleet and flexible delivery days",
            "",
            "| Rung | Method | Miles/week | Fleet (Vans + ST) | Drivers | M2 rules |",
            "|---|---|---|---|---|---|",
        ]
        for x in b.itertuples():
            rules = "n/a" if pd.isna(x.all_m2_rules_ok) else ("PASS" if x.all_m2_rules_ok else "FAIL")
            out.append(
                f"| {x.rung} | {x.method} | {x.weekly_miles:,} | {x.fleet_vans} + {x.fleet_sts} | "
                f"{x.drivers} | {rules} |"
            )
        f = b[b.rung == "F"].iloc[0]
        out += [
            "",
            f"Final plan (F): **{f.weekly_miles:,} miles/week** ({f.miles_vs_M1_pct:+.1f}% vs M1), "
            f"{f.fleet_vans} Vans + {f.fleet_sts} Straight Trucks, {f.drivers} drivers.",
            "",
        ]
    if os.path.exists(path("m3", "bounds_summary.csv")):
        b = pd.read_csv(path("m3", "bounds_summary.csv"))
        cal = pd.read_excel(path("m3", "M3_results.xlsx"), sheet_name="Calibration_Rung0")
        names = {
            "M1": "M1 plan (Vans, case days)",
            "M2C": "M2 rung C (mixed fleet, case days)",
            "M2F": "M2 final plan F (on its chosen days)",
            "FLEX": "Any legal day assignment (pooled)",
        }
        out += [
            "## M3 - certified lower bounds (Direction B)",
            "",
            "| Instance | Plan miles | Certified lower bound | Gap |",
            "|---|---|---|---|",
        ]
        for x in b.itertuples():
            out.append(f"| {names[x.instance]} | {x.plan_miles:,} | {x.certified_lb:,.1f} | {x.gap_pct}% |")
        ok = bool(cal.bound_below_optimum.all())
        out += [
            "",
            "Calibration on Rung 0 toy instances (optimum known by enumeration): "
            f"bound <= optimum in every case: {'PASS' if ok else 'FAIL'}.",
            "",
            "![convergence](m3/convergence_chart.png)",
            "",
        ]
    return "\n".join(out)


STAGES = [
    ("m1", "nhg_vrp.milestones.m1", "baseline optimizer, Vans only, case delivery days"),
    ("m2", "nhg_vrp.milestones.m2", "mixed fleet (Vans + Straight Trucks) and flexible delivery days"),
    ("m3", "nhg_vrp.milestones.m3", "certified lower bounds: how close to optimal are the plans?"),
]


def banner(settings: Settings, stages) -> str:
    """Start-of-run banner: what will run, cores, expected time and output folders."""
    mins = {"m1": 10, "m2": 15, "m3": 5} if not settings.quick_mode else {"m1": 1, "m2": 2, "m3": 1}
    scale = 2 / max(1, settings.jobs)  # timings measured on 2 cores; work spreads over all cores
    est = max(1, round(sum(mins[n] for n, _, _ in stages) * (scale if settings.jobs > 2 else 1)))
    lines = [
        "=" * 78,
        " NHG FLEET OPTIMIZER v0.3  (IE 7200, Milestones 1-3)",
        "=" * 78,
        f" Running : {', '.join(n.upper() for n, _, _ in stages)}"
        + ("   [QUICK MODE: smoke test, NOT the reported numbers]" if settings.quick_mode else ""),
        f" Cores   : {settings.jobs} (results are identical on any number of cores)",
        f" Expect  : about {est} min{'' if settings.jobs <= 2 else ' (about 30 min on 2 cores)'}; "
        "progress is printed as it goes",
        f" Output  : {settings.results_dir}/m1, m2, m3 (Excel workbooks, checker paste lists, chart)",
        f"           {settings.results_dir}/RESULTS.txt and SUMMARY.md (the final report)",
        " At the end, a one-screen report shows how the results improved from M1 to M3.",
        "=" * 78,
    ]
    return "\n".join(lines)


def main() -> int:
    """Command-line entry point; see the module docstring for usage."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="smoke test; writes results_quick/")
    ap.add_argument("--report", action="store_true", help="only reprint the final report from existing results")
    ap.add_argument(
        "--scenario",
        nargs="+",
        choices=["all", "truck-out", "friday-surge", "cost-shock"],
        help="re-plan the final M2 week under a disruption (writes results/scenarios/)",
    )
    ap.add_argument("--data", default=None, help="folder with deliveries.xlsx and distances.xlsx (default: data/)")
    ap.add_argument("--results", default=None, help="output folder (default: results/, or results_quick/ with --quick)")
    ap.add_argument("--only", nargs="+", choices=["m1", "m2", "m3"], default=["m1", "m2", "m3"])
    ap.add_argument(
        "--jobs", type=int, default=None, help="worker processes (default: all cores); results never depend on it"
    )
    ap.add_argument(
        "--cost-rates",
        default=None,
        help="optional JSON of the client's own rates for M2 "
        "(see cost_rates.example.json); no prices ship with the code",
    )
    a = ap.parse_args()
    settings = Settings.quick(results_dir="results_quick") if a.quick else Settings()
    if a.jobs:
        settings.jobs = a.jobs
    if a.data:
        settings.data_dir = a.data
    if a.results:
        settings.results_dir = a.results
    settings.m2.cost_rates = a.cost_rates
    # step 0: ingest and check the raw files before anything else runs
    try:
        info = check_inputs(settings.data_dir)
    except DataError as e:
        print(f"INPUT ERROR in {settings.data_dir}/: {e}\nNothing was run. See runbook.md, Exception handling.")
        return 2
    print(
        f"Inputs OK ({settings.data_dir}/): {info['orders']} orders, {info['stores']} stores, "
        f"{info['st_orders']} Straight-Truck orders",
        flush=True,
    )

    if a.scenario:
        from nhg_vrp import scenarios

        scenarios.run(settings, a.scenario)
        return 0

    if a.report:
        print(journey_report(settings.results_dir, settings.quick_mode))
        return 0

    stages = [(n, m, d) for n, m, d in STAGES if n in a.only]
    print(banner(settings, stages), flush=True)
    t0 = time.perf_counter()
    for k, (name, module, desc) in enumerate(stages, 1):
        print(f"\n[{k}/{len(stages)}] {name.upper()}: {desc}\n{'-' * 78}", flush=True)
        t = time.perf_counter()
        # Imported here, not at the top: every parallel worker re-imports this file, and a
        # top-level import would make each one load scipy and matplotlib (M3) for nothing.
        importlib.import_module(module).run(settings)
        print(f"[{k}/{len(stages)}] {name.upper()} done in {(time.perf_counter() - t) / 60:.1f} min", flush=True)

    with open(os.path.join(settings.results_dir, "SUMMARY.md"), "w", encoding="utf-8") as f:
        f.write(summary_markdown(settings.results_dir, settings.quick_mode) + "\n")
    report = journey_report(settings.results_dir, settings.quick_mode)
    with open(os.path.join(settings.results_dir, "RESULTS.txt"), "w", encoding="utf-8") as f:
        f.write(report + "\n")
    print(f"\nAll done in {(time.perf_counter() - t0) / 60:.0f} min.\n\n{report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
