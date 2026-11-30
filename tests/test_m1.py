"""M1 invariants: data, unload rule, feasibility, checker agreement, brute force. Run: pytest -q"""

import os

from nhg_vrp.methods.bruteforce import default_toy_instance, enumerate_optimum
from nhg_vrp.checks.checker import excel_check, to_sequence
from nhg_vrp.problem.data import DAYS, load_instance, unload_ds
from nhg_vrp.problem.model import Limits, route_feasible
from nhg_vrp.methods.solver import solve_week

DATA = os.path.join(os.path.dirname(__file__), "..", "data")
INST = load_instance(DATA)


def test_data_matches_case_tables():
    vol = {d: sum(INST.order_cube[o] for o in INST.orders_on(d)) for d in DAYS}
    cnt = {d: len(INST.orders_on(d)) for d in DAYS}
    # Case Table 2 lists 58 Tue / 63 Thu = 262 deliveries; the data file has 261 orders
    assert vol == {"Mon": 10223, "Tue": 11537, "Wed": 15192, "Thu": 15009, "Fri": 13468}
    assert sum(cnt.values()) == 261


def test_unload_rule():
    assert unload_ds(120) == 18000  # 30-min minimum
    assert unload_ds(2000) == 2000 * 18  # 0.03 min/ft3 = 1.8 s/ft3 = 18 ds


def test_case_example_route_is_feasible():
    # Table 3 of the case: DC-255-209-244-67-217-180-20-201-DC (Monday)
    r = [255, 209, 244, 67, 217, 180, 20, 201]
    assert route_feasible(INST, r, Limits())


def test_overloaded_route_rejected():
    mon = INST.orders_on("Mon")
    assert not route_feasible(INST, mon, Limits())
    chk = excel_check(INST, [0] + mon + [0])
    assert not chk["feasible_as_coded"]


def test_methods_feasible_and_checker_agrees():
    for m in ("nn", "cw", "cw_ls"):
        res = solve_week(INST, m)
        chk = excel_check(INST, to_sequence(res["routes"]))
        assert chk["feasible_strict"], m
        assert chk["total_miles"] == res["miles"]


def test_bruteforce_lower_than_heuristic():
    toy = default_toy_instance(INST, 7)
    bf = enumerate_optimum(INST, toy, Limits())
    res = solve_week.__globals__["solve_day_method"](INST, toy, "cw_ls", Limits())[0]
    from nhg_vrp.problem.model import solution_cost

    assert bf["opt_miles"] <= solution_cost(INST, res)
