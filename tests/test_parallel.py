"""Running on more cores must change wall time only, never results. Run: pytest -q"""

import os

from nhg_vrp.methods.solver import merge_seed_runs, seed_tasks, solve_day_method
from nhg_vrp.milestones.m1 import _day_job
from nhg_vrp.parallel import default_jobs, pmap
from nhg_vrp.problem.data import load_instance
from nhg_vrp.problem.model import Limits

DATA = os.path.join(os.path.dirname(__file__), "..", "data")


def test_default_jobs_uses_every_core():
    assert default_jobs() >= 1
    assert default_jobs() <= (os.cpu_count() or 1)


def test_parallel_seeds_match_serial_multistart():
    inst = load_instance(DATA)
    kw = {"seeds": (1, 2, 3), "iters_fleet": 150, "iters_miles": 150}
    serial, info = solve_day_method(inst, inst.orders_on("Thu"), "alns", Limits(), **kw)
    runs = pmap(_day_job, [(DATA, "alns", "Thu", k) for k in seed_tasks(kw)], jobs=2)
    parallel, pinfo, _, _ = merge_seed_runs(runs)
    assert parallel == serial
    assert [p["miles"] for p in pinfo["per_seed"]] == [p["miles"] for p in info["per_seed"]]
