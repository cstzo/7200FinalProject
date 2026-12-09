"""NHG fleet optimizer (IE 7200). Entry point: main.py at the repository root.

problem/     what is legal (case data, route feasibility, schedules)
methods/     how plans are built (upper bounds)
bounds/      how plans are proven near-optimal (lower bounds, M3)
checks/      independent verification (Excel checker port, M2 rules)
reporting/   cost drivers
milestones/  one pipeline per milestone
config.py    every tunable parameter
"""

import warnings

__version__ = "0.3.0"

# The case workbooks carry an Excel extension openpyxl does not read; it warns on every load,
# but the extension holds no data we use. Silenced here so every process (workers included)
# prints clean output.
warnings.filterwarnings("ignore", message="Unknown extension is not supported", category=UserWarning)
