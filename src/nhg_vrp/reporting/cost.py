"""Cost model without built-in prices.

NHG's weekly cost is driven by five quantities, which every plan reports:
    Van miles, Straight-Truck miles, Vans leased, Straight Trucks leased,
    driver on-duty hours (and driver headcount).
No dollar rates ship with the code. To price a plan, pass a JSON rates file
(see cost_rates.example.json) to run_m2.py --cost-rates; every rate is the
client's own figure, in whatever currency or unit it uses.

    weekly_cost = van_miles * per_van_mile + st_miles * per_st_mile
                + vans * per_van_week + sts * per_st_week
                + driver_hours * per_driver_hour + drivers * per_driver_week
"""

from __future__ import annotations

import json
from dataclasses import dataclass, fields

from nhg_vrp.problem.model import ST, VAN


@dataclass
class CostRates:
    """The client's own unit rates (all zero by default: no prices ship with the code)."""

    per_van_mile: float = 0.0
    per_st_mile: float = 0.0
    per_van_week: float = 0.0
    per_st_week: float = 0.0
    per_driver_hour: float = 0.0
    per_driver_week: float = 0.0

    @classmethod
    def from_json(cls, path: str) -> "CostRates":
        """Load rates from a JSON file shaped like cost_rates.example.json."""
        raw = json.load(open(path))
        names = {f.name for f in fields(cls)}
        return cls(**{k: float(v) for k, v in raw.items() if k in names})


def cost_drivers(tts: list[dict], vans: int, sts: int, drivers: list) -> dict:
    """The quantities a weekly cost is made of, for one plan."""
    return {
        "van_miles": sum(x["miles"] for x in tts if x.get("vehicle", VAN) == VAN),
        "st_miles": sum(x["miles"] for x in tts if x.get("vehicle", VAN) == ST),
        "vans": vans,
        "sts": sts,
        "drivers": len(drivers),
        "driver_hours": round(sum(x["duty_h"] for x in tts), 2),
    }


def weekly_cost(cd: dict, r: CostRates) -> float:
    """Weekly cost of a plan's cost drivers at the given rates."""
    return (
        cd["van_miles"] * r.per_van_mile
        + cd["st_miles"] * r.per_st_mile
        + cd["vans"] * r.per_van_week
        + cd["sts"] * r.per_st_week
        + cd["driver_hours"] * r.per_driver_hour
        + cd["drivers"] * r.per_driver_week
    )


def dominates(a: dict, b: dict) -> bool:
    """True if plan a costs no more than plan b at ANY non-negative rates, i.e. a
    uses no more of any cost driver (ST miles may replace Van miles only if total
    miles fall and the per-mile rates are equal, so miles are compared per type)."""
    keys = ("van_miles", "st_miles", "vans", "sts", "drivers", "driver_hours")
    return all(a[k] <= b[k] for k in keys)
