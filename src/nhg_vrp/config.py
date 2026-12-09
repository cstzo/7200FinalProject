"""Every tunable parameter of the project, in one place.

`Settings()` reproduces the reported results exactly; `Settings.quick()` is a
fast smoke test (CI) whose numbers are NOT the reported ones. Problem rules
(capacities, speeds, unload rates, DOT limits) are constants of the case and
live in nhg_vrp/problem/data.py and model.py, not here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from nhg_vrp.parallel import default_jobs


@dataclass
class M1Settings:
    """Milestone 1: homogeneous Van fleet, case delivery days."""

    seeds: int = 5  # ALNS restarts per day (seeds 1..N)
    iters_fleet: int = 3000  # ALNS phase 1 iterations (fewer trucks)
    iters_miles: int = 3000  # ALNS phase 2 iterations (fewer miles)
    toy_max: int = 10  # Rung 0: largest brute-force instance (stops)


@dataclass
class M2Settings:
    """Milestone 2: Vans + Straight Trucks and flexible delivery days."""

    seeds: int = 3
    iters_fleet: int = 3000
    iters_miles: int = 3000
    day_iters: int = 12000  # day-assignment search iterations per seed
    day_seeds: int = 3
    rotations: int = 36  # sweep start angles
    cost_rates: str | None = None  # optional JSON of the client's own rates (no prices ship)


@dataclass
class M3Settings:
    """Milestone 3, Direction B: certified lower bounds."""

    lp_time_per_day: float = 300.0  # cutting-plane time cap per day (s)
    pooled_time: float = 240.0  # cap for the pooled (any-day) flex bound (s)


@dataclass
class Settings:
    """Top-level settings: data and results folders, worker processes, and per-milestone settings."""

    data_dir: str = "data"
    results_dir: str = "results"
    jobs: int = field(default_factory=default_jobs)  # all available cores; results do not depend on it
    quick_mode: bool = False
    m1: M1Settings = field(default_factory=M1Settings)
    m2: M2Settings = field(default_factory=M2Settings)
    m3: M3Settings = field(default_factory=M3Settings)

    @classmethod
    def quick(cls, **kw) -> "Settings":
        """Smoke-test settings: minutes instead of ~an hour. Not the reported numbers."""
        return cls(
            quick_mode=True,
            m1=M1Settings(seeds=2, iters_fleet=300, iters_miles=300, toy_max=8),
            m2=M2Settings(seeds=2, iters_fleet=300, iters_miles=300, day_iters=1500, day_seeds=2, rotations=6),
            m3=M3Settings(lp_time_per_day=60.0, pooled_time=30.0),
            **kw,
        )
