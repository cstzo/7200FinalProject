#!/usr/bin/env python3
"""Independent M2 audit: recomputes the final plan from the raw case files only
(no imports from vrp/), checking every M1 and M2 rule.

    python tools/audit_m2.py results/m2/final_checker_sequence.txt results/m2/final_order_days.csv
"""

import csv
import sys

import pandas as pd

seq = [int(x) for x in open(sys.argv[1]).read().split()]
plan_day = {int(r["ORDERID"]): r["plan_day"] for r in csv.DictReader(open(sys.argv[2], newline=""))}
D = pd.read_excel("data/distances.xlsx", header=None)
zips = D.iloc[0, 2:].astype(int).tolist()
M = D.iloc[2:, 2:].astype(int).values
zi = {z: i for i, z in enumerate(zips)}
O = pd.read_excel("data/deliveries.xlsx", sheet_name="OrderTable")
O = O[O.ORDERID != 0]
oz = {int(r.ORDERID): int(r.TOZIP) for r in O.itertuples()}
oc = {int(r.ORDERID): int(r.CUBE) for r in O.itertuples()}
od = {int(r.ORDERID): r.DayOfWeek for r in O.itertuples()}
ost = {int(r.ORDERID): str(r[6]).strip().lower() == "yes" for r in O.itertuples()}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
dist = lambda a, b: M[zi[1887 if a == 0 else oz[a]]][zi[1887 if b == 0 else oz[b]]]

routes, cur = [], []
for x in seq[1:]:
    if x == 0:
        routes.append(cur)
        cur = []
    else:
        cur.append(x)

bad, miles, n_st = [], 0, 0
for r in routes:
    st = any(ost[o] for o in r)
    n_st += st
    cap, rate = (1400, 0.043) if st else (3200, 0.030)
    if len({plan_day[o] for o in r}) != 1:
        bad.append(("mixed days", r))
    if sum(oc[o] for o in r) > cap:
        bad.append(("capacity", r))
    t, drive = 8.0, dist(0, r[0]) / 40
    duty = drive
    for k, o in enumerate(r):
        if k:
            leg = dist(r[k - 1], o) / 40
            t += leg
            drive += leg
            duty += leg
        u = max(0.5, oc[o] * rate / 60)
        t += u
        duty += u
        if t > 18 or drive > 11 or duty > 14:
            bad.append(("time/HOS at stop", o))
    back = dist(r[-1], 0) / 40
    if drive + back > 11 or duty + back > 14:
        bad.append(("single shift incl. return", r))
    miles += dist(0, r[0]) + sum(dist(a, b) for a, b in zip(r, r[1:])) + dist(r[-1], 0)

served = sorted(o for r in routes for o in r)
# flex-day rules, from the raw case schedule
stores = {}
for o in oz:
    stores.setdefault(oz[o], {}).setdefault(od[o], []).append(o)
freq = space = together = True
for z, visits in stores.items():
    new = []
    for day, orders in visits.items():
        ds = {plan_day[o] for o in orders}
        together &= len(ds) == 1
        new.append(DAYS.index(next(iter(ds))))
    freq &= len(set(new)) == len(visits)
    s = sorted(new)
    if len(s) in (2, 3) and any(b - a == 1 for a, b in zip(s, s[1:])):
        space = False
vol = {d: sum(oc[o] for o in oz if plan_day[o] == d) for d in DAYS}
mean = sum(vol.values()) / 5
dev = max(abs(v - mean) / mean for v in vol.values())
print(f"miles {miles}  routes {len(routes)} ({n_st} Straight Truck)  rule violations {len(bad)}")
print(
    f"every order once {served == sorted(oz)}  visits kept together {together}  frequency kept {freq}  "
    f"spacing ok {space}  max daily volume deviation {dev:.1%} (limit 10%)"
)
for b in bad[:10]:
    print("  VIOLATION", b)
