# NHG Fleet Optimizer: code base v0.3 (IE 7200, Milestones 1–3)

This project plans vehicle routes for the Northeastern Home Goods case:
- one distribution centre (zip 01887), 123 stores, 261 weekly orders;
- store time windows of 08:00–18:00;
- DOT hours of service: a single shift, at most 11 h of driving and 14 h on duty, including the drive back.

[![CI](https://github.com/cstzo/7200FinalProject/actions/workflows/ci.yml/badge.svg)](https://github.com/cstzo/7200FinalProject/actions/workflows/ci.yml)

## How to run it

**Requirements:** Python 3.10 or newer. From this folder:

```bash
pip install -r requirements.txt
python main.py            # Run this to check all milestones entirely M1 -> M2 -> M3 (~30 min on 2 cores, faster with more)
python main.py --report   # reprint just the final results from results/ in 1 second, no recomputing

python main.py --quick    # 4-minute smoke test -> results_quick/ (NOT the reported numbers)
python main.py --only m3  # one milestone; M3 reads the M1/M2 plans already in results/
python main.py --jobs 4   # cap the CPU cores used (default: use all available). You can ignore this
python main.py --scenario all                     # disruption re-plans: truck out, Friday +20%, cost shock (~2 min)
python main.py --data data/2027-W02 --results results/2027-W02 --only m2   # plan a new week (see runbook.md)
```

**Operating it week to week** (setup, weekly workflow, exception handling, limitations) is covered in the **[Operational Runbook](runbook.md)**.

The finished results are already committed in `results/`, so the quickest way to see them is `python main.py --report`.

## What you will see

0. **An input check.** `Inputs OK (data/): 261 orders, 123 stores, 60 Straight-Truck orders`. If a file is wrong, the run stops here with `INPUT ERROR` and a list of what to fix (runbook.md, section 3.1).
1. **A banner.** It says what will run, how many cores it will use, about how long it will take, and where the files go.
2. **Progress for each milestone**, under the headers `[1/3] M1`, `[2/3] M2` and `[3/3] M3`. Each prints the method it is running and the miles it reaches. Each ends with `done in X min`.
3. **A one-screen final report of how the results improved from M1 to M3.** It is also saved to `results/RESULTS.txt`, and `results/SUMMARY.md` holds the same tables in markdown. It ends with:

```
==============================================================================
 THE JOURNEY
------------------------------------------------------------------------------
   Direct shipping (starting point)            40,908 mi/week
   M1  best Van-only plan                       7,538 mi/week  -81.6%
   M2  mixed fleet + new delivery days          6,831 mi/week  -9.4% vs M1
   M3  proven floor, M2 plan's days             6,415 mi/week  gap 6.5%
==============================================================================
```

The full report is in [`results/RESULTS.txt`](results/RESULTS.txt).

**Parallelism.** `main.py` uses every core by default (`nhg_vrp/parallel.py`):
- each (day, ALNS seed) pair is its own task;
- all M2 rungs share one pool, with the day search running alongside rungs A-E;
- all M3 bounds share one pool.

Each task depends only on the data and its own seed. Seeds are merged with the same best-seed rule as a serial run (`methods/solver.py: merge_seed_runs`), so `--jobs 1` and `--jobs 32` give identical plans; `tests/test_parallel.py` checks this.

**Reproducibility.**
- Every plan uses fixed seeds and fixed iteration counts, so a rerun gives the same routes and miles on any machine.
- Each daily M3 bound stops when the cut search finds no violated cut (the `stop` column in `results/m3/M3_results.xlsx`), so it is machine-independent too.
- Only the weak pooled flex bound stops at a time cap (`M3Settings.pooled_time`), so its last digits can vary by machine.

## Headline results

| Milestone | Question | Answer |
|---|---|---|
| **M1** | Best weekly routes with today's Van fleet and delivery days | **7,538 mi/week**, 29 routes, 6 Vans, 7 drivers |
| **M2** | Add Straight Trucks (required for some stores) and let stores change delivery days | **6,831 mi/week** (−9.4% vs M1), 5 Vans + 3 Straight Trucks, 8 drivers |
| **M3** | How far from optimal are these plans? (Direction B: certified lower bounds) | M2 final plan proven within **6.5%** of optimal for its delivery days; M1 plan within **16.0%**. No routing of the case days with Straight Trucks can beat 6,913 mi, so moving days is provably worth ≥ 82 mi/week |

The full tables are in `results/SUMMARY.md`.

![Convergence: best plan falling, certified bound climbing](results/m3/convergence_chart.png)

## Where to look (repo map)

```
main.py                     THE entry point: checks inputs, runs M1 -> M2 -> M3, writes results/RESULTS.txt
runbook.md                  Operational Runbook: setup, weekly workflow, exceptions, limitations
src/nhg_vrp/
  config.py                 every tunable parameter in one place (Settings / Settings.quick())
  parallel.py               runs independent tasks on every core (results never depend on it)
  scenarios.py              disruption re-plans: truck out, Friday +20%, cost shock -> results/scenarios/
  milestones/               one file per milestone: the pipeline that produces its results
    m1.py                     improvement ladder + Rung 0 brute force          -> results/m1/
    m2.py                     fleet-mix and flex-day ladder (rungs A-F)         -> results/m2/
    m3.py                     lower bounds, gaps, convergence chart             -> results/m3/
  problem/                  WHAT the problem is (case rules, no algorithms)
    data.py                   reads the two case workbooks, rejects bad rows with a clear DataError
    ingest.py                 step 0 of every run: load + check that each order is deliverable
    model.py                  route feasibility = four O(1) tests (cube, window, drive, duty)
    schedule.py               stop-by-stop clock, fleet size, driver roster
  methods/                  HOW we build plans (upper bounds)
    bruteforce.py             Rung 0: exact enumeration on 6-10-stop toy instances
    construct.py              direct shipping, nearest neighbour, Clarke-Wright
    localsearch.py            VND: relocate, swap, 2-opt*, or-opt, 2-opt
    alns.py                   two-phase multi-start ALNS (final M1 method)
    flexday.py                M2 day assignment: balance-greedy, sweep, routing-aware SA
    solver.py                 one call per method: solve_day_method / solve_week
  bounds/                   HOW we prove plans are near-optimal (M3, lower bounds)
    simple.py                 fleet-size bound, two-cheapest-edges bound
    lp_cuts.py                two-index LP + valid capacity/time cuts (HiGHS)
  checks/                   independent verification
    checker.py                line-by-line Python port of the Excel SolutionCheck macro
    validate.py               M2 rules (ST rule, day spacing, +/-10% balance)
  reporting/cost.py         cost drivers and "cheaper at any prices" dominance
tests/                      pytest: 28 tests for M1, M2, M3, ingestion and scenarios (CI, every push)
tools/                      audit scripts that re-check plans from the raw files only
experiments/                tried and set aside (column generation; see its README)
data/                       the two case workbooks, unchanged
results/                    committed outputs of `python main.py`
```


## Milestone 1: baseline optimizer

The improvement ladder on the case's Van fleet and delivery days:

| Method | Miles/week |
|---|---|
| Direct shipping (1 truck per order) | 40,908 |
| Nearest neighbour | 8,750 |
| Clarke-Wright savings (λ sweep) | 7,732 |
| CW + VND local search | 7,622 |
| **Two-phase multi-start ALNS + VND** | **7,538** |

- **Rung 0** solves 6–10-stop instances exactly by enumeration. This calibrates the heuristics, and in M3 it also checks the bounds.
- Every plan is checked by the Python port of the Excel macro.
- `results/m1/checker_sequence_alns.txt` pastes straight into column B of `Solution_Check.xlsm`.
- The port found two checks in the macro that can never fail:
  - the on-duty check compares dispatch time to 14 h;
  - the operating-hours check reads header text.

  The solver therefore enforces both limits itself.

## Milestone 2: mixed fleet and flexible delivery days

Pod decisions:
- An order flagged *ST required* rides a Straight Truck (1,400 ft³, 0.043 min/ft³ to unload). A Straight Truck may also carry other orders.
- A store keeps its number of delivery days. 2- and 3-day stores get no back-to-back days.
- Daily volume stays within ±10% of the weekly mean.
- No dollar values are used. Plans are compared on cost drivers: Van miles, Straight Truck miles, vehicles, drivers, driver hours.

| Rung | Fleet | Delivery days | Miles/week |
|---|---|---|---|
| A | Van only (M1; ignores the ST rule) | case | 7,538 |
| B | ST orders on ST-only routes | case | 8,600 |
| C | Joint mixed fleet | case | 8,005 |
| D | Joint | balance-greedy | 8,297 |
| E | Joint | geographic sweep | 7,427 |
| **F** | **Joint** | **routing-aware simulated annealing** | **6,831** |

To validate the M2 plan:
- Open `results/m2/Solution_Check_filled_M2.xlsm`. It is pre-filled with the plan and its new days.
- Or run `python tools/audit_m2.py results/m2/final_checker_sequence.txt results/m2/final_order_days.csv`.

To price plans with the client's own rates, copy and fill in `cost_rates.example.json`, then run `python main.py --only m2 --cost-rates my_rates.json`.

## Milestone 3, Direction B: how close to optimal?

A heuristic plan is an **upper bound** on the best possible miles. M3 adds a **certified lower bound**: no legal plan can use fewer miles. The gap between the two is the most the plan could still improve.

**The bound** (`bounds/lp_cuts.py`):
- **The LP.** A two-index linear program over which pairs of orders a truck drives between. It is solved with HiGHS (inside SciPy).
- **The cuts.** It is tightened round by round with cuts of the form "the orders in group S need at least r(S) trucks".
- **How r(S) is computed.** From cube (counting Straight Trucks separately), the 10-hour window, and the 11 h drive / 14 h duty limits. It uses a minimum spanning forest of S plus the shortest depot legs, so it stays valid even though the distance file breaks the triangle inequality.
- **Why it can be trusted.** Every row holds for every legal schedule, so every round's LP value is a valid bound, and the bound only climbs.
- **Pair elimination.** Pairs no legal route could join are dropped. This uses Floyd–Warshall shortest paths.

| Instance | Plan miles | Certified lower bound | Gap |
|---|---|---|---|
| M1 plan (Vans, case days) | 7,538 | 6,497.0 | 16.0% |
| M2 rung C (mixed fleet, case days) | 8,005 | 6,912.7 | 15.8% |
| **M2 final plan F (on its chosen days)** | **6,831** | **6,414.6** | **6.5%** |
| Any legal day assignment (pooled relaxation) | 6,831 | ~4,000 | 71% (weak; time-capped) |

- **Calibration.** On the Rung 0 toy instances, where the optimum is known by enumeration, the bound never exceeds it. A test checks this.
- **Where it plateaus.** The two-index LP cannot see that a route's time depends on stop order, so the bound stalls on days with long routes.
- **Column generation** (`experiments/`) points to a much tighter Monday value (1,506 vs plan 1,516). Exact pricing did not finish in pure Python, so that value is not certified and does not ship.

Outputs in `results/m3/`:
- `M3_results.xlsx`: Summary, ByDay, Calibration_Rung0, ConvergenceData;
- `bounds_summary.csv`;
- `convergence_chart.png` and `convergence_data.csv`;
- `run_log.txt`.

## Engineering

- **Data ingestion.** Every run starts by reading `deliveries.xlsx` and `distances.xlsx` (`problem/data.py`). It checks files, sheets, columns, zip codes, days, cube values and duplicates, then confirms that every order can be delivered on its own (`problem/ingest.py`). Point `--data` at a folder to plan any week in the same format.
- **Benchmark logs.** Each run writes machine-readable benchmarks and full logs: `m1/benchmark_summary.csv`, `m2/benchmark_m2.csv`, `m3/bounds_summary.csv`, `scenarios/scenario_summary.csv`, `*/run_log.txt` and `RESULTS.txt`.
- **Comments.** Every module, class and function has a docstring. The validity argument for each lower-bound cut is written out in `bounds/lp_cuts.py`.
- **CI.** GitHub Actions runs on every push (`.github/workflows/ci.yml`). It runs lint (`ruff`), the test suite (`pytest`), and the whole M1→M2→M3 pipeline in quick mode, on Python 3.11 and 3.12.
- **Tests.** Locally: `pip install -r requirements-dev.txt && pytest -q` (28 tests).
- **AI use.** Logged in [`AI_USAGE.md`](AI_USAGE.md).

## Data quirks
- The data has 261 orders; the case text says 262.
- The depot zip is 01887 (Wilmington).
- The distance matrix breaks the triangle inequality in places. This is why the bounds use shortest paths and why Rung 0's optimum can drop when a stop is added.
