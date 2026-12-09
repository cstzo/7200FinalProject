"""Run independent tasks on every CPU core.

Each ALNS seed, each day and each lower-bound LP is independent: it depends only
on the data and its own seed, never on timing or on another task. Running them in
parallel therefore changes wall time, never results (tests/test_parallel.py checks this).
"""

from __future__ import annotations

import multiprocessing as mp
import os


def default_jobs() -> int:
    """All available cores (respects CPU affinity / container limits where the OS reports them)."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:  # macOS, Windows
        return max(1, os.cpu_count() or 1)


def pmap(fn, tasks: list, jobs: int) -> list:
    """[fn(t) for t in tasks], spread over `jobs` processes; results keep the order of `tasks`.

    fn must be a module-level function (it is pickled to 'spawn' workers, which works the
    same on Linux, macOS and Windows). Tasks are handed out one at a time, so list the
    longest first to keep every core busy until the end.
    """
    tasks = list(tasks)
    if jobs <= 1 or len(tasks) <= 1:
        return [fn(t) for t in tasks]
    for var in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
        os.environ.setdefault(var, "1")  # one BLAS thread per worker (inherited); see main.py
    with mp.get_context("spawn").Pool(min(jobs, len(tasks))) as pool:
        return pool.map(fn, tasks, chunksize=1)
