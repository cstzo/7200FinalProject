"""NHG fleet optimizer (IE 7200). Entry point: main.py at the repository root.

problem/     what is legal (case data, route feasibility, schedules)
methods/     how plans are built (upper bounds)
bounds/      how plans are proven near-optimal (lower bounds, M3)
checks/      independent verification (Excel checker port, M2 rules)
reporting/   cost drivers
milestones/  one pipeline per milestone
config.py    every tunable parameter
"""

__version__ = "0.3.0"
