"""M3 invariants: every lower bound must sit at or below the true optimum. Run: pytest -q"""

import os

import pytest

from nhg_vrp.bounds.lp_cuts import CutLP, shortest_paths
from nhg_vrp.bounds.simple import fleet_bound, two_edge_bound
from nhg_vrp.methods.bruteforce import default_toy_instance, enumerate_optimum
from nhg_vrp.methods.solver import solve_day_method
from nhg_vrp.problem.data import load_instance
from nhg_vrp.problem.model import Limits, solution_cost

DATA = os.path.join(os.path.dirname(__file__), "..", "data")
INST = load_instance(DATA)
SP = shortest_paths(INST)
L0 = Limits(margin_ds=0)


@pytest.mark.parametrize("n", [5, 6, 7, 8])
def test_bounds_below_known_optimum(n):
    """On toy instances the optimum is known by enumeration (Rung 0)."""
    toy = default_toy_instance(INST, n)
    opt = enumerate_optimum(INST, toy, L0)["opt_miles"]
    assert two_edge_bound(INST, toy, L0)["lb"] <= opt + 1e-6
    assert CutLP(INST, toy, sp=SP).run(time_limit=30)["lb"] <= opt + 1e-6


def test_lp_bound_below_heuristic_plan_and_climbs():
    orders = INST.orders_on("Mon")
    routes, _ = solve_day_method(INST, orders, "cw_ls", Limits())
    res = CutLP(INST, orders, sp=SP).run(time_limit=20)
    z = [v for _, v in res["trajectory"]]
    assert all(b >= a - 1e-6 for a, b in zip(z, z[1:])), "reported bound must never decrease"
    assert res["lb"] <= solution_cost(INST, routes) + 1e-6
    assert res["lb"] >= two_edge_bound(INST, orders, L0)["lb"] - 1e-6


def test_route_count_requirement_is_consistent():
    orders = INST.orders_on("Wed")
    lp = CutLP(INST, orders, sp=SP)
    idx = range(lp.n)  # r(S) takes local order indices
    assert all(lp.r([i]) == 1 for i in idx)  # a single order needs exactly one route
    assert lp.r(idx) >= fleet_bound(INST, orders, L0)["k_min"]  # whole day needs at least the fleet bound


def test_shortest_paths_never_longer_than_direct():
    """The distance file breaks the triangle inequality; bounds use shortest paths, which can only be shorter."""
    import numpy as np

    D = np.array(INST.dist, dtype=float)
    assert (SP <= D + 1e-9).all()
    assert (SP < D - 1e-9).any()
