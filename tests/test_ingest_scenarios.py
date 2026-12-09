"""Ingestion checks and disruption-scenario logic. Run: pytest -q"""

import os
import shutil

import openpyxl
import pandas as pd
import pytest

from nhg_vrp.problem.data import DataError
from nhg_vrp.problem.ingest import check_inputs
from nhg_vrp.problem.model import Limits, route_feasible
from nhg_vrp.problem.schedule import route_timetable
from nhg_vrp.scenarios import _roster_overtime, final_plan, fits, merge_summary, scale_volume

ROOT = os.path.join(os.path.dirname(__file__), "..")
DATA, RESULTS = os.path.join(ROOT, "data"), os.path.join(ROOT, "results")


def test_inputs_ok():
    info = check_inputs(DATA)
    assert info["orders"] == 261 and info["stores"] == 123 and info["st_orders"] == 60


def _broken_copy(tmp_path, edit):
    for f in ("deliveries.xlsx", "distances.xlsx"):
        shutil.copy(os.path.join(DATA, f), tmp_path / f)
    wb = openpyxl.load_workbook(tmp_path / "deliveries.xlsx")
    edit(wb["OrderTable"])
    wb.save(tmp_path / "deliveries.xlsx")
    return str(tmp_path)


@pytest.mark.parametrize(
    "column,value,message",
    [("TOZIP", 99999, "not in distances.xlsx"), ("DayOfWeek", "Sat", "is not one of"), ("CUBE", 5000, "outside")],
)
def test_bad_inputs_raise_clear_errors(tmp_path, column, value, message):
    def edit(ws):
        hdr = [c.value for c in ws[1]]
        ws.cell(row=3, column=hdr.index(column) + 1, value=value)

    with pytest.raises(DataError, match=message):
        check_inputs(_broken_copy(tmp_path, edit))


def test_truck_out_monday_is_absorbed_and_tuesday_is_not(tmp_path):
    plan, week, vans, sts = final_plan(DATA, RESULTS)
    L = Limits()
    assert fits(plan, week["Mon"], L, vans - 1, sts)
    assert not fits(plan, week["Tue"], L, vans - 1, sts)

    # Re-running one scenario replaces only its rows in scenario_summary.csv, so the report
    # keeps every playbook.
    path = tmp_path / "scenario_summary.csv"
    pd.DataFrame(
        [
            {"scenario": "truck-out", "day": "Tue", "extra_miles": 999},
            {"scenario": "friday-surge", "day": "Fri", "extra_miles": 146},
            {"scenario": "cost-shock", "day": "week", "extra_miles": 0},
        ]
    ).to_csv(path, index=False)
    new = pd.DataFrame([{"scenario": "truck-out", "day": "Tue", "extra_miles": 95}])
    df = merge_summary(str(path), ["truck-out"], new)
    assert list(df["scenario"]) == ["truck-out", "friday-surge", "cost-shock"]
    assert list(df["extra_miles"]) == [95, 146, 0]


def test_surge_scales_cube_and_breaks_full_routes():
    plan, week, vans, sts = final_plan(DATA, RESULTS)
    surged = scale_volume(plan, plan.orders_on("Fri"), 1.2)
    o = plan.orders_on("Fri")[0]
    assert surged.order_cube[o] == round(plan.order_cube[o] * 1.2)
    assert any(not route_feasible(surged, r, Limits()) for r in week["Fri"])


def test_balanced_roster_cuts_overtime_and_keeps_rest_rules():
    plan, week, _, _ = final_plan(DATA, RESULTS)
    tts = [route_timetable(plan, r, d) for d in week for r in week[d]]
    before = _roster_overtime(tts, balanced=False, n_drivers=0)
    after = _roster_overtime(tts, balanced=True, n_drivers=len(before))
    ot = lambda hs: sum(max(0.0, h - 40) for h in hs)  # noqa: E731
    assert after is not None and len(after) == len(before)
    assert ot(after) < ot(before) and max(after) <= 60
    assert abs(sum(after) - sum(before)) < 1e-6  # same routes, same total hours
