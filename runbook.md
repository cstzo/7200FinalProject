# Operational Runbook: NHG Fleet Optimizer v0.3

This runbook is for the people who run the optimizer every week (dispatch analysts) and for whoever maintains it. It covers four things:

1. [Environment setup](#1-environment-setup): install it once.
2. [Standard weekly workflow](#2-standard-weekly-workflow): produce and check next week's plan.
3. [Exception handling](#3-exception-handling): what to do when inputs are wrong, a truck breaks down, volume jumps, costs change or a driver runs late.
4. [Software limitations](#4-software-limitations): what the tool does not do, so nobody relies on it for that.

For what the code does and how it is organized, see [`README.md`](README.md).

---

## 1. Environment setup

| Item | Requirement |
|---|---|
| Computer | Any Windows, macOS or Linux laptop. Uses every CPU core; 8 GB RAM is plenty. |
| Python | 3.10 or newer. CI tests 3.11 and 3.12 on every push. |
| Solver licences | None. The lower bounds use HiGHS, which ships inside SciPy. |
| Internet | Only to install packages. Runs are fully offline. |
| Excel | Optional, for the official `Solution_Check.xlsm` audit. Macros must be enabled. |

**Install (once):**

```bash
git clone https://github.com/cstzo/7200FinalProject   # or unzip the submitted archive
cd 7200FinalProject
python -m venv .venv
source .venv/bin/activate                              # Windows: .venv\Scripts\activate
pip install -r requirements.txt                        # pandas, openpyxl, numpy, scipy, matplotlib, lxml
```

On Windows, use whichever of `python` or `py` is recognized: Python from the Microsoft Store has only `python`, the python.org installer adds `py`. Open the terminal in the folder that holds `main.py` (right-click the folder, **Open in Terminal**). The virtual environment is optional; without it, run `python -m pip install -r requirements.txt` instead of the last three lines.

**Check the install (1 second):**

```bash
python main.py --report
```

You should see `Inputs OK (data/): 261 orders, 123 stores, 60 Straight-Truck orders` followed by the results report. Developers can also run `pip install -r requirements-dev.txt && pytest -q`; all 28 tests should pass.

---

## 2. Standard weekly workflow

The optimizer plans one Monday–Friday week at a time from two workbooks in the case format.

| File | Sheet | Columns the optimizer reads |
|---|---|---|
| `deliveries.xlsx` | `OrderTable` | `ORDERID`, `TOZIP`, `CUBE` (ft³), `DayOfWeek` (Mon–Fri), `ST required?` (Yes/No) |
| `deliveries.xlsx` | `LocationTable` | `ZIP`, `CITY`, `X`, `Y` (longitude, latitude) |
| `distances.xlsx` | first sheet | zip codes across row 1, a square matrix of road miles below |

### Step by step

| # | When | Action | Command / file |
|---|---|---|---|
| 1 | Thursday before the week | Export next week's orders in the format above into a new folder. Add any new store to `distances.xlsx` and `LocationTable`. | `data/2027-W02/deliveries.xlsx`, `distances.xlsx` |
| 2 | Thursday | Plan the week: mixed fleet and flexible delivery days. About 18 minutes on 2 cores, less on more. | `python main.py --data data/2027-W02 --results results/2027-W02 --only m2` |
| 3 | Same run | Confirm the first line says `Inputs OK`. If it says `INPUT ERROR`, see [3.1](#31-input-errors). | console |
| 4 | Same run | Confirm every rule passed: `Final_Checks` sheet all `True`, and the `M2 rules` column in the report says `PASS`. | `results/2027-W02/m2/M2_results.xlsx` |
| 5 | Thursday | Optional audit in Excel: pre-fill the official checker (the course's `Solution_Check.xlsm`, not in this repo), click **Check Solution**, and confirm the miles match. | `python tools/fill_checker.py Solution_Check.xlsm results/2027-W02/m2/final_checker_sequence.txt checked.xlsm results/2027-W02/m2/final_order_days.csv` |
| 6 | Thursday | Optional: an independent re-check from the raw files only. It should report 0 violations. | `python tools/audit_m2.py results/2027-W02/m2/final_checker_sequence.txt results/2027-W02/m2/final_order_days.csv` |
| 7 | Friday | Tell stores whose delivery day moved. Each order's new day is in `final_order_days.csv` (`case_day` → `plan_day`), and `Final_StoreDays` lists moved stores. | `M2_results.xlsx` → `Final_StoreDays` |
| 8 | Friday | Hand out dispatch sheets: routes, stop-by-stop arrival times and the driver roster. | `Final_Routes`, `Final_StopSchedule`, `Final_DriverRoster` |
| 9 | Optional | Measure how close the plan is to optimal (about 5 minutes). Needs the M1 results too, so run `--only m1 m3`, or the full `python main.py`. | `python main.py --data ... --results ... --only m1 m3` |

**What every run leaves behind (the automated benchmark logs):**

| Output | What it holds |
|---|---|
| `results/<run>/m1/benchmark_summary.csv` | One row per M1 method: miles, routes, trucks, drivers, fill, runtime, checker result. |
| `results/<run>/m2/benchmark_m2.csv` | One row per M2 rung (A–F), with the same measures plus fleet mix and rule checks. |
| `results/<run>/m3/bounds_summary.csv` | Plan miles, certified lower bound and gap per instance. |
| `results/<run>/*/run_log.txt` | Full console log of each milestone, with per-day solver times. |
| `results/<run>/RESULTS.txt` | The one-screen M1 → M3 report. Reprint it any time with `python main.py --report --results results/<run>`. |

Results never depend on the machine: fixed seeds and iteration counts give the same plan on 1 core or 32.

---

## 3. Exception handling

### 3.1 Input errors

The run checks the files before any solver starts. On a problem it prints `INPUT ERROR`, lists every bad row, runs nothing and exits with code 2.

| Message (excerpt) | Cause | Fix |
|---|---|---|
| `missing input file: .../deliveries.xlsx` | Wrong `--data` folder, or a file is misnamed | Both files must be named exactly `deliveries.xlsx` and `distances.xlsx`. |
| `OrderTable: missing column(s) [...]` | Export changed its column names | Rename the columns to match the table in section 2. |
| `store zip 0xxxx is not in distances.xlsx` | New store | Add its row and column to `distances.xlsx` (road miles), and a row to `LocationTable`. |
| `day 'Sat' is not one of [...]` | Weekend or typo in `DayOfWeek` | Use Mon, Tue, Wed, Thu or Fri. Weekend deliveries are out of scope. |
| `cube 5000 ft3 is outside 1..3200` | Order larger than one Van | Split it into two orders, or book a spot carrier for it. |
| `needs a Straight Truck but its ... ft3 exceed 1400` | ST-only store with an oversized order | Split it into Straight-Truck-sized orders. |
| `cannot be delivered even alone ... one shift` | The store is too far for an out-and-back inside 11 h driving / 14 h duty | Book a spot carrier or an overnight team for that order, and remove it from the file. |
| `duplicate ORDERID(s)` | Export repeated rows | Remove the duplicates. |

### 3.2 Disruptions: playbooks

Run the built-in scenarios on the current final plan with `python main.py --scenario all`, or name one. Results go to `results/scenarios/`, and every re-planned route still passes the cube, window, 11 h and 14 h checks.

| Event | Spare capacity today | Playbook | Command | Tested result |
|---|---|---|---|---|
| **A Van breaks down** | Mon, Wed and Fri leave one Van idle; Thu leaves two Straight Trucks idle; **Tue uses all 8 vehicles** | Most days: move the route to the spare vehicle, no re-plan needed. On a fully used day, re-plan that day with one vehicle fewer. | `--scenario truck-out` (one Van out Mon + Tue) | Mon absorbed. Tue re-planned from 8 to 7 routes at **+95 miles**. |
| **Volume surge** | Daily truck fill is 75–81% | Re-plan the affected day with the larger cube. Book a spot carrier only if the re-plan does not fit the fleet. | `--scenario friday-surge` (Friday +20%) | 5 of 7 Friday routes overflow. The new plan has 7 routes at **+146 miles** and fits 5 Vans + 3 Straight Trucks. |
| **Fuel or overtime cost spike** | The router already minimizes miles, so fuel exposure is as low as this plan allows | Keep the routes. Re-balance the driver roster so no one passes 40 h a week. | `--scenario cost-shock` | Overtime falls from **63.5 h to 5.8 h** a week (longest week 58.4 h → 42.3 h), with the same 8 drivers and the same routes. |
| **Driver running late** | 7 of 35 routes end within 30 minutes of the 14 h duty limit (`Final_Routes`, `on_duty_h` ≥ 13.5) | On those routes, a delay of more than the slack means the driver must stop. Dispatch calls the driver at the halfway stop, and if they are late, hands the last stop to a short route or reschedules it for the next day. | – (manual) | Not automated; see limitation 4.5. |
| **Other disruptions** (another day, another vehicle, a closed road) | – | Edit the input files to reflect the event, for example remove the order or change the day, and re-run `--only m2` for the week. | `python main.py --data ... --only m2` | Re-plans the whole week, including delivery days. |

### 3.3 Software problems

| Symptom | Likely cause | Fix |
|---|---|---|
| `ModuleNotFoundError` | Packages not installed in this environment | Activate the venv and run `pip install -r requirements.txt`. |
| `TypeError ... sheet_name` or other pandas errors | A very old pandas | `pip install -U pandas openpyxl`. Versions ≥ 2.0 work; 3.1 is tested in CI. |
| Numbers differ from `results/RESULTS.txt` | Different input files, or a code change | Run on the committed `data/` with `python main.py`; it must reproduce 7,538 / 6,831 mi. CI shows whether the last commit passed. |
| The Excel checker flags a route that the Python port passed | A disagreement between the port and the macro | Treat it as a bug: open a GitHub issue with the sequence file. Do not dispatch until it is resolved. |
| A run takes much longer than expected | Fewer cores, or another heavy program running | Use `--jobs` to see the effect. `--quick` gives a 4-minute smoke run, but its plan is not for dispatch. |
| `ImportError: DLL load failed ... The paging file is too small` (Windows) | Too many worker processes for the computer's virtual memory | Rerun with fewer workers, for example `--jobs 4`; results do not change. Close other large programs. If it persists, let Windows manage the paging file size (Settings > System > About > Advanced system settings > Performance > Virtual memory). |

---

## 4. Software limitations

1. **Not proven optimal.** Plans come from heuristics. The certified gap is 6.5% for the final plan on its own days and 16.0% for the M1 plan. The lower bound for "any legal day assignment" is weak (70.6% gap).
2. **Single-shift routes only.** Every route, including the drive back, fits one shift: 11 h driving, 14 h on duty. Overnight routes with a 10 h break, which the case allows, are not generated.
3. **One route per vehicle per day.** Fleet size counts each day's routes. A truck doing two short trips in one day is not modelled, so the fleet estimate is on the safe side.
4. **Static travel times.** Road miles from `distances.xlsx` at a constant 40 mph, with no traffic, weather or time-of-day effects. Unloading takes the larger of 30 minutes or 0.03 min/ft³ (Straight Truck: 0.043 min/ft³).
5. **Thin hours-of-service buffer.** Routes keep only a 1-minute safety margin (`Limits(margin_ds=600)` in `problem/model.py`), and 7 routes end within 30 minutes of the 14 h limit. A larger margin means editing that default, and it is not yet a command-line option.
6. **Delivery days change from week to week.** Each M2 run re-optimizes store days. There is no option yet to keep last week's days. Rules that always hold: each store keeps its number of visits, 2- and 3-visit stores never get consecutive days, and daily volume stays within ±10% (`TOL` in `milestones/m2.py`).
7. **Orders are never split.** An order larger than one vehicle must be split before the run (see 3.1).
8. **No prices.** Plans are compared on cost drivers (miles by vehicle type, vehicles, drivers, driver hours). Dollar costs appear only if you supply `--cost-rates` with your own rates.
9. **Three built-in disruption scenarios.** Other events need the input files edited by hand (3.2). There is no scenario file format yet.
10. **Roster.** The default roster uses as few drivers as possible, which concentrates overtime. The balanced roster from `--scenario cost-shock` is reported, but it is not yet the default.
11. **Data as given.** The data file holds 261 orders, while the brief says 262. The DC is at zip 01887 in the data. The optimizer uses the files as they are.
