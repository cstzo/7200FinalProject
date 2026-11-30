"""Data loading for the NHG / MAD vehicle-routing case (Milburn et al., 2017).

All time quantities inside the solver are integers in *deciseconds* (0.1 s) so
that every drive time (miles / 40 mph) and unload time (0.03 min/ft^3, min 30 min)
is represented exactly -- no floating-point drift at the 18:00 / 11 h / 14 h limits.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

import pandas as pd

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
DEPOT_ZIP = 1887

# --- case parameters -------------------------------------------------------
SPEED_MPH = 40
UNLOAD_MIN_PER_FT3 = 0.030
MIN_UNLOAD_MIN = 30
CAPACITY_FT3 = 3200  # Van (tractor + 3,200 ft3 trailer)
ST_CAPACITY_FT3 = 1400  # Straight Truck (M2)
ST_UNLOAD_MIN_PER_FT3 = 0.043  # Straight Truck unload rate (M2)
MAX_DRIVE_H = 11
MAX_DUTY_H = 14
BREAK_H = 10
OPEN_H, CLOSE_H = 8, 18

DS_PER_H = 36000  # deciseconds per hour
DS_PER_MILE = DS_PER_H // SPEED_MPH  # 900 ds = 90 s per mile


def st_unload_ds(cube: int) -> int:
    """Straight-Truck unload time in deciseconds: max(30 min, 0.043 min/ft^3 * cube)."""
    return max(MIN_UNLOAD_MIN * 600, int(round(cube * ST_UNLOAD_MIN_PER_FT3 * 600)))


def unload_ds(cube: int, mode: str = "max") -> int:
    """Unload time in deciseconds.
    mode="max": max(30 min, 0.03 min/ft^3 * cube)  (case text + checker)
    mode="add": 30 min stop overhead + 0.03 min/ft^3 * cube  (alternative reading of the brief)"""
    var = int(round(cube * UNLOAD_MIN_PER_FT3 * 600))
    if mode == "add":
        return MIN_UNLOAD_MIN * 600 + var
    return max(MIN_UNLOAD_MIN * 600, var)


@dataclass
class Instance:
    zips: list[int]  # zip code of each matrix index
    dist: list[list[int]]  # miles, by matrix index
    depot: int  # matrix index of the Wilmington DC
    order_ids: list[int]  # order id per order row (1..261)
    order_node: dict[int, int]  # order id -> matrix index
    order_cube: dict[int, int]
    order_day: dict[int, str]
    order_unload: dict[int, int]  # ds
    order_st: dict[int, bool]  # "ST required?" flag: order must ride a Straight Truck (M2)
    city: dict[int, str] = field(default_factory=dict)  # zip -> city
    order_unload_st: dict[int, int] = field(default_factory=dict)  # ds, Straight-Truck unload
    mixed_fleet: bool = False  # M1: False (Van only, ST flags ignored); M2: True
    coords: dict[int, tuple] = field(default_factory=dict)  # zip -> (lon, lat), for clustering

    def is_st(self, o: int) -> bool:
        """True if order o must ride a Straight Truck (only when the mixed fleet is on)."""
        return self.mixed_fleet and self.order_st[o]

    def with_days(self, day_map: dict[int, str]) -> "Instance":
        """Copy of the instance with some orders moved to other delivery days (flex-day)."""
        nd = dict(self.order_day)
        nd.update(day_map)
        return replace(self, order_day=nd)

    def with_fleet(self, mixed: bool) -> "Instance":
        return replace(self, mixed_fleet=mixed)

    def orders_on(self, day: str) -> list[int]:
        return [o for o in self.order_ids if self.order_day[o] == day]

    def d(self, a: int, b: int) -> int:
        """Miles between two *orders* (0 = depot)."""
        na = self.depot if a == 0 else self.order_node[a]
        nb = self.depot if b == 0 else self.order_node[b]
        return self.dist[na][nb]


def load_instance(data_dir: str, unload_mode: str = "max", mixed_fleet: bool = False) -> Instance:
    dpath = os.path.join(data_dir, "distances.xlsx")
    opath = os.path.join(data_dir, "deliveries.xlsx")
    D = pd.read_excel(dpath, header=None)
    zips = D.iloc[0, 2:].astype(int).tolist()
    mat = D.iloc[2:, 2:].astype(int).values.tolist()
    zidx = {z: i for i, z in enumerate(zips)}

    O = pd.read_excel(opath, sheet_name="OrderTable")
    O = O[O["ORDERID"] != 0]
    L = pd.read_excel(opath, sheet_name="LocationTable", dtype={"ZIP": str})
    city = {int(z): c for z, c in zip(L["ZIP"], L["CITY"]) if str(z).isdigit()}
    coords = {int(z): (float(x), float(y)) for z, x, y in zip(L["ZIP"], L["X"], L["Y"]) if str(z).isdigit()}

    inst = Instance(
        zips=zips,
        dist=mat,
        depot=zidx[DEPOT_ZIP],
        order_ids=[],
        order_node={},
        order_cube={},
        order_day={},
        order_unload={},
        order_st={},
        city=city,
        mixed_fleet=mixed_fleet,
        coords=coords,
    )
    st_col = "ST required?" if "ST required?" in O.columns else None
    for _, r in O.iterrows():
        oid = int(r["ORDERID"])
        inst.order_ids.append(oid)
        inst.order_node[oid] = zidx[int(r["TOZIP"])]
        inst.order_cube[oid] = int(r["CUBE"])
        inst.order_day[oid] = str(r["DayOfWeek"])
        inst.order_unload[oid] = unload_ds(int(r["CUBE"]), unload_mode)
        inst.order_unload_st[oid] = st_unload_ds(int(r["CUBE"]))
        inst.order_st[oid] = bool(st_col and str(r[st_col]).strip().lower() == "yes")
    return inst
