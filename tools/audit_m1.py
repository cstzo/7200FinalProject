#!/usr/bin/env python3
"""Independent audit: recompute every route clock from the raw case files, without importing vrp/.
Usage: python tools/audit.py results/m1/checker_sequence_alns.txt"""

import sys

# Independent audit from raw files only (no vrp package): recompute every route clock from scratch.
import pandas as pd

D = pd.read_excel("data/distances.xlsx", header=None)
zips = D.iloc[0, 2:].astype(int).tolist()
M = D.iloc[2:, 2:].astype(int).values
zi = {z: i for i, z in enumerate(zips)}
O = pd.read_excel("data/deliveries.xlsx", sheet_name="OrderTable")
O = O[O.ORDERID != 0]
oz = {int(r.ORDERID): int(r.TOZIP) for r in O.itertuples()}
oc = {int(r.ORDERID): int(r.CUBE) for r in O.itertuples()}
od = {int(r.ORDERID): r.DayOfWeek for r in O.itertuples()}
seq = [
    int(x) for x in open(sys.argv[1] if len(sys.argv) > 1 else "results/m1/checker_sequence_alns.txt").read().split()
]
routes = []
cur = []
for x in seq[1:]:
    if x == 0:
        routes.append(cur)
        cur = []
    else:
        cur.append(x)
dist = lambda a, b: M[zi[1887 if a == 0 else oz[a]]][zi[1887 if b == 0 else oz[b]]]
tot = 0
bad = []
ret_viol = 0
seen = []
for r in routes:
    seen += r
    days = {od[o] for o in r}
    t = 8.0
    drive = dist(0, r[0]) / 40
    duty = drive
    for k, o in enumerate(r):
        if k:
            leg = dist(r[k - 1], o) / 40
            t += leg
            drive += leg
            duty += leg
        u = max(0.5, oc[o] * 0.03 / 60)
        t += u
        duty += u
        if t > 18 or drive > 11 or duty > 14:
            bad.append((r, o, t, drive, duty))
    back = dist(r[-1], 0) / 40
    if drive + back > 11 or duty + back > 14:
        ret_viol += 1
    if sum(oc[o] for o in r) > 3200 or len(days) > 1:
        bad.append(("cap/day", r))
    tot += dist(0, r[0]) + sum(dist(a, b) for a, b in zip(r, r[1:])) + dist(r[-1], 0)
print(
    "miles",
    tot,
    "routes",
    len(routes),
    "violations",
    len(bad),
    "all orders once",
    sorted(seen) == sorted(oc),
    "routes needing return-leg break",
    ret_viol,
)
