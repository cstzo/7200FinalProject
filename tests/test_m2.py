"""M2 invariants: Straight-Truck rule, flex-day rules, cost-driver dominance. Run: pytest -q"""

import os

from nhg_vrp.methods import flexday as F
from nhg_vrp.problem.data import DAYS, load_instance, st_unload_ds
from nhg_vrp.problem.model import ST, VAN, Limits, route_feasible, route_type
from nhg_vrp.methods.solver import solve_day_method
from nhg_vrp.checks.validate import check_m2

DATA = os.path.join(os.path.dirname(__file__), "..", "data")
BASE = load_instance(DATA)
MIX = load_instance(DATA, mixed_fleet=True)
L = Limits()


def test_st_parameters():
    assert st_unload_ds(500) == 18000  # 30-min minimum still applies
    assert st_unload_ds(1000) == round(1000 * 0.043 * 600)
    assert sum(MIX.is_st(o) for o in MIX.order_ids) == 60
    assert not any(BASE.is_st(o) for o in BASE.order_ids)  # M1 mode ignores ST flags


def test_route_type_and_capacity():
    st_orders = [o for o in MIX.order_ids if MIX.order_st[o]]
    o = st_orders[0]
    assert route_type(MIX, [o]) == ST
    big = max((x for x in MIX.order_ids if not MIX.order_st[x]), key=lambda x: MIX.order_cube[x])
    assert MIX.order_cube[big] > 1400
    assert route_feasible(MIX, [big], L) and route_type(MIX, [big]) == VAN
    assert not route_feasible(MIX, [o, big], L)  # would put >1,400 ft3 on a Straight Truck


def test_joint_routing_respects_st_rule():
    for d in ("Tue", "Thu"):
        routes, _ = solve_day_method(MIX, MIX.orders_on(d), "cw_ls", L)
        for r in routes:
            assert route_feasible(MIX, r, L)
            if any(MIX.is_st(o) for o in r):
                assert sum(MIX.order_cube[o] for o in r) <= 1400


def test_flex_rules():
    S = F.build_stores(MIX)
    assert sorted(sum(1 for s in S.values() if s.k == k) for k in range(1, 6)) == sorted([78, 25, 9, 10, 1])
    assert F.allowed_patterns(3) == [(0, 2, 4)]
    g = F.balance_greedy(S)
    assert g.balanced(0.10) and g.spacing_ok()
    plan = MIX.with_days(g.day_map())
    rbd = {d: solve_day_method(plan, plan.orders_on(d), "cw", L)[0] for d in DAYS}
    chk = check_m2(MIX, plan, rbd)
    assert chk["ok"], chk["flags"]


def test_cost_drivers_and_dominance():
    from nhg_vrp.reporting.cost import CostRates, cost_drivers, dominates, weekly_cost

    tts = [{"miles": 100, "vehicle": "Van", "duty_h": 10.0}, {"miles": 50, "vehicle": "ST", "duty_h": 5.0}]
    cd = cost_drivers(tts, vans=1, sts=1, drivers=[1, 2])
    assert cd == {"van_miles": 100, "st_miles": 50, "vans": 1, "sts": 1, "drivers": 2, "driver_hours": 15.0}
    assert weekly_cost(cd, CostRates()) == 0
    assert weekly_cost(cd, CostRates(per_van_mile=2, per_st_week=7)) == 207
    worse = dict(cd, van_miles=120)
    assert dominates(cd, worse) and not dominates(worse, cd)


def test_fixed_days_fail_balance():
    fx = F.fixed_assignment(F.build_stores(MIX))
    assert not fx.balanced(0.10) and not fx.spacing_ok()
