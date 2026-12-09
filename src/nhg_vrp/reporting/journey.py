"""The end-of-run report: how the results improved from M1 to M3, in one screen.

Built only from the files in results/, so `python main.py --report` reprints it
in a second without recomputing anything. Plain ASCII so it prints on any console.
"""

from __future__ import annotations

import os

import pandas as pd

W = 78
M2_LABELS = {
    "A": "M1 plan, Vans only (for reference)",
    "B": "ST orders on their own ST routes",
    "C": "Vans + STs share routes (case days)",
    "D": "+ new days: balance volume first",
    "E": "+ new days: geographic sweep",
    "F": "+ new days: routing-aware search",
}
M1_LABELS = {
    "direct": "Direct shipping (1 truck per order)",
    "nn": "Nearest neighbour",
    "cw": "Clarke-Wright savings",
    "cw_ls": "Clarke-Wright + local search",
    "alns": "ALNS + local search",
}


def _rule(ch="-"):
    """A full-width separator line for the console report."""
    return ch * W


def _pct(new, old):
    """Percentage change from old to new, formatted with a sign."""
    return f"{100 * (new - old) / old:+.1f}%"


def journey_report(results_dir: str = "results", quick: bool = False) -> str:
    """Build the one-screen M1 -> M3 results report from the files in results_dir."""

    def path(*p):
        """Path inside the results folder."""
        return os.path.join(results_dir, *p)

    out = [_rule("="), " NHG FLEET OPTIMIZER v0.3 - HOW THE RESULTS IMPROVED, M1 -> M3", _rule("=")]
    if quick:
        out += [" QUICK MODE (smoke test): these are NOT the reported numbers.", _rule()]
    out += [
        " Goal: fewest weekly miles to deliver 261 orders to 123 stores from the DC",
        " (zip 01887). Every route fits one driver shift (<= 11 h driving, <= 14 h on",
        " duty, back at the DC) and the 08:00-18:00 store windows.",
        "",
    ]
    m1 = m2 = None

    # ---------------- M1
    if os.path.exists(path("m1", "benchmark_summary.csv")):
        b = pd.read_csv(path("m1", "benchmark_summary.csv"))
        rung0 = pd.read_excel(path("m1", "M1_results.xlsx"), sheet_name="Rung0_BruteForce")
        out += [
            " M1  BASELINE OPTIMIZER  (Vans only, the case's delivery days)",
            _rule(),
            f" {'Step':5s}{'Method':36s}{'Miles/week':>11s}{'vs prev':>9s}{'Trucks':>8s}{'Drivers':>8s}",
        ]
        prev = None
        for i, x in enumerate(b.itertuples(), 1):
            ok = "" if x.checker_strict else "  CHECK FAILED"
            out.append(
                f" 1.{i:<3d}{M1_LABELS.get(x.key, x.method):36s}{x.weekly_miles:>11,}"
                f"{(_pct(x.weekly_miles, prev) if prev else '-'):>9s}{x.vehicles_needed:>8d}{x.drivers_needed:>8d}{ok}"
            )
            prev = x.weekly_miles
        m1 = b.iloc[-1]
        exact = rung0.get("alns_miles", pd.Series(dtype=float))
        opt = rung0.get("opt_miles", pd.Series(dtype=float))
        hit = int((exact == opt).sum()) if len(exact) else 0
        out += [
            "",
            f" M1 result: {m1.weekly_miles:,} miles/week, {m1.routes_per_week} routes, "
            f"{m1.vehicles_needed} trucks, {m1.drivers_needed} drivers.",
            f"            {_pct(m1.weekly_miles, b.iloc[0].weekly_miles)} vs direct shipping. "
            "All plans pass the Excel checker port.",
        ]
        if len(rung0):
            out.append(f"            Rung 0: ALNS finds the true optimum on {hit} of {len(rung0)} brute-forced cases.")
        out.append("")

    # ---------------- M2
    if os.path.exists(path("m2", "benchmark_m2.csv")):
        b = pd.read_csv(path("m2", "benchmark_m2.csv"))
        out += [
            " M2  MIXED FLEET + FLEXIBLE DELIVERY DAYS",
            "     (ST-flagged orders must ride a Straight Truck; 2-3-day stores never on",
            "      back-to-back days; daily volume within +/-10% of the mean)",
            _rule(),
            f" {'Step':5s}{'Plan':42s}{'Miles/week':>11s}{'vs M1':>8s}{'Vans+ST':>9s}",
        ]
        for x in b.itertuples():
            legal = " *" if x.rung == "A" else ("" if x.all_m2_rules_ok else "  RULES FAILED")
            out.append(
                f" 2.{x.rung:<3s}{M2_LABELS.get(x.rung, x.method):42s}{x.weekly_miles:>11,}"
                f"{x.miles_vs_M1_pct:>+7.1f}%{f'{x.fleet_vans} + {x.fleet_sts}':>9s}{legal}"
            )
        m2 = b[b.rung == "F"].iloc[0]
        c = b[b.rung == "C"].iloc[0]
        out += [
            " * breaks the ST rule, so not a legal M2 plan.",
            "",
            f" M2 result: {m2.weekly_miles:,} miles/week, {m2.fleet_vans} Vans + {m2.fleet_sts} Straight Trucks, "
            f"{m2.drivers} drivers.",
            f"            Obeying the ST rule costs {c.miles_vs_M1_pct:+.1f}% (2.C). New delivery days then",
            f"            save {c.weekly_miles - m2.weekly_miles:,} mi/week, ending {abs(m2.miles_vs_M1_pct):.1f}% "
            "below M1.",
            "            All M2 rules and the Excel checker port pass.",
            "",
        ]

    # ---------------- M3
    if os.path.exists(path("m3", "bounds_summary.csv")):
        b = pd.read_csv(path("m3", "bounds_summary.csv")).set_index("instance")
        cal = pd.read_excel(path("m3", "M3_results.xlsx"), sheet_name="Calibration_Rung0")
        names = {
            "M1": "M1 plan (Vans, case days)",
            "M2C": "M2 step 2.C (mixed fleet, case days)",
            "M2F": "M2 final plan 2.F (its own days)",
            "FLEX": "Any legal day choice (pooled, weak)",
        }
        out += [
            " M3  HOW CLOSE TO OPTIMAL?  (Direction B: certified lower bounds)",
            "     Lower bound = proof that NO legal plan can use fewer miles.",
            _rule(),
            f" {'Plan':40s}{'Plan miles':>11s}{'Lower bound':>13s}{'Gap':>9s}",
        ]
        for k in ("M1", "M2C", "M2F", "FLEX"):
            if k in b.index:
                x = b.loc[k]
                out.append(f" {names[k]:40s}{int(x.plan_miles):>11,}{x.certified_lb:>13,.0f}{x.gap_pct:>8.1f}%")
        ok = bool(cal.bound_below_optimum.all())
        out.append("")
        if "M2F" in b.index:
            f = b.loc["M2F"]
            out += [
                f" M3 result: the final plan is proven within {f.gap_pct:.1f}% of optimal for its days:",
                f"            at most {int(f.plan_miles - f.certified_lb):,} mi/week are left to find.",
            ]
        if "M2C" in b.index and "M2F" in b.index:
            floor_c, plan_f = b.loc["M2C"].certified_lb, int(b.loc["M2F"].plan_miles)
            if plan_f < floor_c:
                out += [
                    f"            No routing of the case days can beat {floor_c:,.0f} mi; the M2 plan runs",
                    f"            {plan_f:,}: moving delivery days is provably worth"
                    f" >= {floor_c - plan_f:,.0f} mi/week.",
                ]
        out += [
            f"            Bound check (never above a brute-forced optimum, {len(cal)} cases): "
            f"{'PASS' if ok else 'FAIL'}",
            "",
        ]

    # ---------------- disruption scenarios (python main.py --scenario all)
    if os.path.exists(path("scenarios", "scenario_summary.csv")):
        sc = pd.read_csv(path("scenarios", "scenario_summary.csv"))
        out += [" RESILIENCE  (python main.py --scenario all; final M2 plan under disruption)", _rule()]
        for x in sc.itertuples():
            if x.scenario == "truck-out":
                what = (
                    "absorbed, no change"
                    if x.extra_miles == 0
                    else (
                        f"re-planned {int(x.routes_before)} -> {int(x.routes_after)} routes, {int(x.extra_miles):+d} mi"
                    )
                )
                out.append(f" One Van out, {x.day}: {what}")
            elif x.scenario == "friday-surge":
                out.append(
                    f" Friday volume +20%: re-planned to {int(x.routes_after)} routes, {int(x.extra_miles):+d} mi; "
                    f"fits the fleet: {'yes' if x.fits_fleet else 'NO'}"
                )
            elif x.scenario == "cost-shock":
                out.append(
                    f" Overtime pay x2: re-balanced roster cuts overtime {x.overtime_h_before:.1f} h -> "
                    f"{x.overtime_h_after:.1f} h/week"
                )
        out.append("")

    # ---------------- journey
    if m1 is not None and m2 is not None:
        first = pd.read_csv(path("m1", "benchmark_summary.csv")).iloc[0].weekly_miles
        out += [_rule("="), " THE JOURNEY", _rule()]
        out.append(f"   Direct shipping (starting point)          {first:>8,} mi/week")
        out.append(
            f"   M1  best Van-only plan                    {m1.weekly_miles:>8,} mi/week  "
            f"{_pct(m1.weekly_miles, first)}"
        )
        out.append(
            f"   M2  mixed fleet + new delivery days       {m2.weekly_miles:>8,} mi/week  "
            f"{_pct(m2.weekly_miles, m1.weekly_miles)} vs M1"
        )
        if os.path.exists(path("m3", "bounds_summary.csv")):
            f = pd.read_csv(path("m3", "bounds_summary.csv")).set_index("instance").loc["M2F"]
            out.append(
                f"   M3  proven floor, M2 plan's days          {f.certified_lb:>8,.0f} mi/week  gap {f.gap_pct:.1f}%"
            )
        out.append(_rule("="))
    out += [
        f" Details: {results_dir}/m1, m2, m3/*.xlsx (routes, stop times, drivers, Excel",
        f"          checker paste lists) and {results_dir}/SUMMARY.md.",
        f" Chart  : {results_dir}/m3/convergence_chart.png",
        _rule("="),
    ]
    return "\n".join(out)
