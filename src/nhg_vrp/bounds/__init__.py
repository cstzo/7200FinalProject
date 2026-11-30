"""Milestone 3, Direction B: provable lower bounds on weekly routing miles.

Every bound here is a *relaxation*: it allows at least every schedule the real
rules allow, so its optimum can only be lower than the true optimum.
  * simple.py   - fleet-size bound and the two-cheapest-edges bound (closed form)
  * pricing.py  - exact ng-route labelling for column-generation pricing
  * colgen.py   - set-covering LP solved by column generation (HiGHS via SciPy)
"""
