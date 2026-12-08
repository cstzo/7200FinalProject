# AI_USAGE.md

This log records every use of AI in this code base, as Section 5 of the project brief requires.
- **Tool:** Claude (Anthropic), used as a chat-based coding agent.
- **Who writes entries:** the pod adds a row whenever AI output enters the repository.
- **Old paths:** file paths in rows before v0.3 refer to the earlier `vrp/` layout. The v0.3 equivalents are in the README's repo map.

## Log

| Date | Version | What the AI produced | How it was verified |
|---|---|---|---|
| 2026-11-19 | v0.1 (M1) | First draft of every module, `run_benchmark.py`, the tests and the README. It also extracted the VBA from `Solution_Check.xlsm` and translated it into the Python checker port. | (1) Case Table 3 example route reproduced to the second. (2) Invariant tests. (3) Every plan passes the checker port. (4) Pod: Excel SolutionCheck run, see below. |
| 2026-11-19 | v0.1 (M1) | Switched to the single-shift rule (the return leg must fit in the same shift) after the pod pointed out that the reference optimum is ~7,500 mi. An earlier draft allowed a 10 h break on the way back. | An independent audit script (`tools/audit_m1.py`) recomputed every clock from the raw files. The checker port confirms that no route needs a break. |
| 2026-11-26 | v0.2 (M2) | Vehicle-type-aware feasibility, flex-day module, M2 rule checks, the M2 pipeline, `tools/audit_m2.py`, `tools/fill_checker.py`, M2 tests, and a first draft of the Decision Memo. | M1 numbers reproduce unchanged (7,538). M2 tests pass. An independent raw-file audit of the final plan found 0 violations. |
| 2026-11-30 | v0.2 (M2) | Cost-driver reporting without prices (`reporting/cost.py`, `cost_rates.example.json`). Restructured the Decision Memo. | Cost test. A full rerun reproduced every mile figure. |
| 2026-11-30 | v0.3 (M3) | **Restructure:** `src/nhg_vrp/` package with subpackages problem / methods / bounds / checks / reporting / milestones; a single `main.py` that runs M1→M2→M3; `config.py`. | All M1/M2 tests pass after the move. `python main.py` reproduces 7,538 (M1) and 6,831 (M2), the same as v0.2. |
| 2026-11-30 | v0.3 (M3) | **Direction B bounds:** two-cheapest-edges bound (`bounds/simple.py`); cutting-plane LP with capacity, time and hours-of-service cuts (`bounds/lp_cuts.py`); the M3 pipeline and convergence chart (`milestones/m3.py`); `tests/test_m3.py`. | (1) Each cut's validity argument is written out in the `lp_cuts.py` docstring, for pod review. (2) Tests: the bound is ≤ the brute-force optimum on 5–8-stop instances; the bound is ≤ a heuristic plan on a full day; the bound never decreases across rounds. (3) The Calibration_Rung0 sheet in `results/m3` repeats check (2) in the full run. |
| 2026-11-30 | v0.3 (M3) | **Column-generation attempt** (`experiments/column_generation/`): set-covering LP with ng-route pricing. | Exact pricing did not finish in pure Python, so no bound from it is reported. The negative result is documented in that folder's README. |
| 2026-11-30 | v0.3 (M3) | **Repository setup:** CI workflow, `pyproject.toml`, `.gitignore`, the README, and a first draft of the M3 Insight Memo. | CI runs lint, tests and a quick end-to-end pipeline on every push. |
| 2026-11-30 | v0.3 (M3) | **All-core execution:** `parallel.py`; ALNS split into (day, seed) tasks merged by the serial best-seed rule (`solver.merge_seed_runs`); M2 routing in two pools (day search runs alongside rungs A-E); M3 bounds in one pool; `--jobs` defaults to every core. | `tests/test_parallel.py` (parallel seeds give the same routes as a serial multi-start). A full rerun gave byte-identical M1/M2 checker sequences and day assignments, and the same daily bounds; only the time-capped pooled bound moved (3,990 to 4,005). Full run: 44 min to 28 min on 2 cores. |
| 2026-12-08 | v0.3 (M3) | **Run guide and final report:** `reporting/journey.py`; start banner, `[k/3]` stage headers, `--report` flag, `results/RESULTS.txt`; README "How to run" / "What you will see". | Report is built only from the committed result files; numbers checked against `benchmark_summary.csv`, `benchmark_m2.csv`, `bounds_summary.csv`. Quick end-to-end run passes. |

**What the AI did not do.** It did not run the Excel workbook. It did not decide the M2 business rules; the pod chose them (see the Decision Memo). It did not make commits under teammates' names.

## Pod verification log (fill in)

| Date | Who | Check | Result |
|---|---|---|---|
| | | Excel SolutionCheck on `results/m1/checker_sequence_alns.txt` (Z13 miles, Z14 vehicles, Y18:Y23 flags) | |
| | | Excel SolutionCheck on `results/m2/Solution_Check_filled_M2.xlsm` | |
| | | Review of `problem/model.py` feasibility tests against the case text | |
| | | Review of the r(S) validity argument in `bounds/lp_cuts.py` | |
| | | Reproduced `python main.py` on own machine, same miles | |
