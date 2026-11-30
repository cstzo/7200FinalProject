# Experiment: column-generation lower bound (negative result, kept for the record)

**Not part of `main.py`.** This folder documents a route we tried for the M3 bound and
set aside. The certified bound that ships is the cutting-plane LP in
`src/nhg_vrp/bounds/lp_cuts.py`.

## Idea

Set-covering LP over legal routes (`colgen.py`), with new routes found by an
ng-route labeling algorithm that respects cube, the 08:00-18:00 window and the
11 h drive / 14 h duty limits (`pricing.py`). This is the formulation behind the
strongest published VRP bounds; its LP value is usually within a few percent of
the optimum.

## What happened

| Run (Monday, 50 orders) | Result |
|---|---|
| Heuristic pricing (few labels per order) | LP value 1,506.2 mi after 3,821 columns, 46 s. Plan is 1,516 mi. **Not certified**: heuristic pricing can miss negative-reduced-cost routes. |
| Exact pricing, initial duals | Label count explodes; stopped by hand. |
| Exact pricing, near-converged duals, ng = 8 | More than 300,000 labels after 9+ min, still not finished. |

A valid bound needs the exact pricing step to finish (to prove that no route
with negative reduced cost is left). In pure Python it did not finish on one
day in reasonable time, so the result could not be certified.

## Why it is still informative

The uncertified 1,506 mi suggests that Monday's true gap is under 1%. If so,
most of the 16% M1 gap reported by the shipped LP bound comes from a weak bound,
not from a weak plan. To certify a number like this, you would need:
- compiled pricing (C++/Rust or numba);
- bidirectional labeling with completion bounds;
- or a dedicated solver such as VRPSolver.

## Run it

```bash
cd experiments/column_generation
PYTHONPATH=../../src python -c "import colgen; help(colgen.column_generation)"
```
