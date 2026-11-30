# NHG optimizer - results summary

Built from `results/` by `python main.py`.

## M1 - baseline optimizer (Vans only, case days)

| Method | Miles/week | Routes | Trucks | Drivers | Solver time (s) | Checker |
|---|---|---|---|---|---|---|
| M0 Direct shipping (1 truck per order) | 40,908 | 261 | 63 | 63 | 0.0 | PASS |
| M1 Nearest-neighbour construction | 8,750 | 32 | 7 | 8 | 0.03 | PASS |
| M2 Clarke-Wright savings (lambda sweep) | 7,732 | 32 | 8 | 8 | 0.11 | PASS |
| M3 CW + VND local search | 7,622 | 31 | 7 | 7 | 0.86 | PASS |
| M4 Multi-start 2-phase ALNS + VND (final) | 7,538 | 29 | 6 | 7 | 785.05 | PASS |

Final plan: **7,538 miles/week**, 6 trucks, 7 drivers.

## M2 - mixed fleet and flexible delivery days

| Rung | Method | Miles/week | Fleet (Vans + ST) | Drivers | M2 rules |
|---|---|---|---|---|---|
| A | M1 baseline: Van only, case days (ignores ST rule) | 7,538 | 6 + 0 | 7 | n/a |
| B | Split fleet: ST orders on ST-only routes, case days | 8,600 | 6 + 3 | 9 | PASS |
| C | Joint mixed fleet, case days | 8,005 | 5 + 4 | 8 | PASS |
| D | Joint fleet + balance-greedy days | 8,297 | 4 + 4 | 7 | PASS |
| E | Joint fleet + geographic sweep days | 7,427 | 5 + 3 | 8 | PASS |
| F | Joint fleet + routing-aware day search (final) | 6,831 | 5 + 3 | 8 | PASS |

Final plan (F): **6,831 miles/week** (-9.4% vs M1), 5 Vans + 3 Straight Trucks, 8 drivers.

## M3 - certified lower bounds (Direction B)

| Instance | Plan miles | Certified lower bound | Gap |
|---|---|---|---|
| M1 plan (Vans, case days) | 7,538 | 6,496.9 | 16.02% |
| M2 rung C (mixed fleet, case days) | 8,005 | 6,912.7 | 15.8% |
| M2 final plan F (on its chosen days) | 6,831 | 6,414.6 | 6.49% |
| Any legal day assignment (pooled) | 6,831 | 3,989.9 | 71.21% |

Calibration on Rung 0 toy instances (optimum known by enumeration): bound <= optimum in every case: PASS.

![convergence](m3/convergence_chart.png)

