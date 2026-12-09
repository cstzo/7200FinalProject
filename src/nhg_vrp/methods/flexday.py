"""Milestone 2: flexible delivery-day assignment (stage 1 of a two-stage heuristic).

Unit of decision: a store *visit* = all orders a store receives on one day in the
case schedule (1-3 orders). A store keeps its number of visit days per week; its
visits move together and keep their weekly order (first visit stays first).

Rules (pod decisions, see Decision Memo):
  * frequency: a store with k visit days keeps exactly k distinct days;
  * spacing:   2- and 3-day stores get no back-to-back weekdays
               (Fri -> Mon is not back-to-back; 3-day stores are therefore Mon/Wed/Fri);
  * balance:   every day's total volume within +/- `tol` of the weekly mean (default 10%).

Methods (each returns {store_zip: pattern}, pattern = tuple of day indices):
  * fixed_assignment      - the case schedule (baseline; violates balance and spacing)
  * balance_greedy        - load balancing only, geography-blind
  * sweep_assignment      - cluster-first: angular sectors around the DC, one per day
  * routing_aware_search  - simulated annealing over day moves, each scored by
                            re-routing the affected days (Clarke-Wright proxy)
"""

from __future__ import annotations

import itertools
import math
import random
from dataclasses import dataclass

from nhg_vrp.methods.construct import clarke_wright
from nhg_vrp.problem.data import DAYS, Instance
from nhg_vrp.problem.model import Limits, route_cost


@dataclass
class Store:
    """One store's weekly visits: order ids, cube per visit and the case's original days."""

    zip: int
    visits: list[tuple[int, ...]]  # order ids per visit, chronological in the case schedule
    cubes: list[int]  # cube per visit
    orig: tuple[int, ...]  # original day index per visit

    @property
    def k(self):
        """Number of delivery days the store gets per week."""
        return len(self.visits)


def build_stores(inst: Instance) -> dict[int, Store]:
    """Group the week's orders by store zip into Store records (visits in case-day order)."""
    by = {}
    for o in inst.order_ids:
        z = inst.zips[inst.order_node[o]]
        by.setdefault(z, {}).setdefault(DAYS.index(inst.order_day[o]), []).append(o)
    out = {}
    for z, dd in by.items():
        ds = sorted(dd)
        out[z] = Store(
            z, [tuple(sorted(dd[d])) for d in ds], [sum(inst.order_cube[o] for o in dd[d]) for d in ds], tuple(ds)
        )
    return out


def allowed_patterns(k: int, spacing: bool = True) -> list[tuple[int, ...]]:
    """All day patterns (tuples of day indexes) for a k-visit store; 2- and 3-visit stores skip back-to-back days."""
    pats = []
    for p in itertools.combinations(range(5), k):
        if spacing and k in (2, 3) and any(b - a == 1 for a, b in zip(p, p[1:])):
            continue
        pats.append(p)
    return pats


class Assignment:
    """Store -> pattern, with incremental day volumes."""

    def __init__(self, stores: dict[int, Store], pat: dict[int, tuple[int, ...]]):
        self.stores = stores
        self.pat = dict(pat)
        self.vol = [0] * 5
        for z, p in self.pat.items():
            for d, c in zip(p, stores[z].cubes):
                self.vol[d] += c

    def copy(self):
        """Independent copy of the assignment (patterns and daily volumes)."""
        return Assignment(self.stores, self.pat)

    def set(self, z, p):
        """Give store zip a new day pattern and update the daily volumes."""
        s = self.stores[z]
        for d, c in zip(self.pat[z], s.cubes):
            self.vol[d] -= c
        self.pat[z] = p
        for d, c in zip(p, s.cubes):
            self.vol[d] += c

    def day_map(self) -> dict[int, str]:
        """order id -> new day name."""
        m = {}
        for z, p in self.pat.items():
            for d, visit in zip(p, self.stores[z].visits):
                for o in visit:
                    m[o] = DAYS[d]
        return m

    def orders_on(self, d: int) -> list[int]:
        """Order ids delivered on day index d under this assignment."""
        return sorted(o for z, p in self.pat.items() for dd, v in zip(p, self.stores[z].visits) if dd == d for o in v)

    def balanced(self, tol: float) -> bool:
        """True if every day's volume is within tol of the weekly mean."""
        m = sum(self.vol) / 5
        return all(abs(v - m) <= tol * m + 1e-9 for v in self.vol)

    def max_dev(self) -> float:
        """Largest relative deviation of a day's volume from the weekly mean."""
        m = sum(self.vol) / 5
        return max(abs(v - m) / m for v in self.vol)

    def spacing_ok(self) -> bool:
        """True if no 2- or 3-visit store has deliveries on consecutive days."""
        return all(p in allowed_patterns(len(p)) for p in self.pat.values())


# --------------------------------------------------------------------- methods
def fixed_assignment(stores):
    """The case's own delivery days (no flexibility), as an Assignment."""
    return Assignment(stores, {z: s.orig for z, s in stores.items()})


def balance_greedy(stores, spacing=True):
    """Largest weekly volume first; each store takes the pattern that keeps the
    heaviest day lightest (ties: smallest sum of squares, then lowest pattern)."""
    a = Assignment(stores, {})
    for z in sorted(stores, key=lambda z: (-sum(stores[z].cubes), z)):
        s = stores[z]
        best = None
        for p in allowed_patterns(s.k, spacing):
            vol = list(a.vol)
            for d, c in zip(p, s.cubes):
                vol[d] += c
            key = (max(vol), sum(v * v for v in vol), p)
            if best is None or key < best[0]:
                best = (key, p)
        a.pat[z] = best[1]
        for d, c in zip(best[1], s.cubes):
            a.vol[d] += c
    return a


def _angle(inst, z):
    """Polar angle of store zip z around the DC, used by the geographic sweep."""
    x0, y0 = inst.coords[1887]
    x, y = inst.coords[z]
    return math.atan2(y - y0, (x - x0) * math.cos(math.radians(y0)))


def sweep_assignment(inst, stores, tol=0.10, spacing=True, rotations=36, L=None):
    """Cluster-first: multi-day stores are placed by balance_greedy; once-a-week
    stores are swept by angle around the DC and poured into the days in turn,
    each day filled up to the weekly mean. Tries `rotations` start angles and the
    5! day orders' cyclic shifts; keeps the balanced candidate with the lowest
    Clarke-Wright mileage."""
    L = L or Limits()
    multi = {z: s for z, s in stores.items() if s.k > 1}
    single = [z for z, s in stores.items() if s.k == 1]
    base = balance_greedy(multi, spacing)
    mean = sum(sum(s.cubes) for s in stores.values()) / 5
    ang = {z: _angle(inst, z) for z in single}
    order0 = sorted(single, key=lambda z: (ang[z], z))
    best = None
    for r in range(rotations):
        start = int(r * len(order0) / rotations)
        order = order0[start:] + order0[:start]
        for perm in itertools.permutations(range(5)):
            pat = dict(base.pat)
            vol = list(base.vol)
            di = 0
            for z in order:
                c = stores[z].cubes[0]
                while di < 4 and vol[perm[di]] + c / 2 > mean:
                    di += 1
                pat[z] = (perm[di],)
                vol[perm[di]] += c
            a = Assignment(stores, pat)
            if not a.balanced(tol):
                continue
            cost = proxy_cost(inst, a, L)
            if best is None or cost < best[0]:
                best = (cost, a)
    return best[1] if best else None


# ---------------------------------------------------------------- proxy routing
_CACHE: dict = {}


def day_proxy(inst: Instance, orders: list[int], L: Limits, lams=(1.0, 1.4)) -> int:
    """Fast routing estimate for one day: best Clarke-Wright over a small lambda set.
    Cached on the set of orders (routing does not depend on the day's name)."""
    key = (frozenset(orders), inst.mixed_fleet, lams)
    v = _CACHE.get(key)
    if v is None:
        v = min(sum(route_cost(inst, r) for r in clarke_wright(inst, orders, L, lam)) for lam in lams)
        _CACHE[key] = v
    return v


def proxy_cost(inst, a: Assignment, L, lams=(1.0, 1.4)) -> int:
    """Cheap routing estimate of a day assignment: cached Clarke-Wright miles summed over the five days."""
    return sum(day_proxy(inst, a.orders_on(d), L, lams) for d in range(5))


def routing_aware_search(inst, stores, start: Assignment, tol=0.10, spacing=True, iters=4000, seed=0, L=None, log=None):
    """Simulated annealing over day assignments. Moves:
      * shift  - a once-a-week store goes to another day
      * follow - a once-a-week store joins the day of one of its 6 nearest stores
      * swap   - two once-a-week stores on different days trade days
      * repattern - a multi-day store takes another allowed pattern
    Every move must keep balance (+/- tol) and spacing. A move is scored by
    re-routing only the days it touches (Clarke-Wright proxy, cached)."""
    L = L or Limits()
    rng = random.Random(seed)
    a = start.copy()
    day_cost = [day_proxy(inst, a.orders_on(d), L) for d in range(5)]
    cur = sum(day_cost)
    best, best_cost = a.copy(), cur
    singles = sorted(z for z, s in stores.items() if s.k == 1)
    multis = sorted(z for z, s in stores.items() if s.k > 1)
    node = {z: inst.zips.index(z) for z in stores}
    near = {
        z: sorted((w for w in stores if w != z), key=lambda w: (inst.dist[node[z]][node[w]], w))[:6] for z in singles
    }
    T0, T1 = 0.01 * cur, 0.0002 * cur
    for it in range(iters):
        T = T0 * (T1 / T0) ** (it / max(1, iters - 1))
        r = rng.random()
        changes = []
        if r < 0.35:
            z = rng.choice(singles)
            changes = [(z, (rng.choice([d for d in range(5) if d != a.pat[z][0]]),))]
        elif r < 0.65:
            z = rng.choice(singles)
            w = rng.choice(near[z])
            ds = [d for d in a.pat[w] if d != a.pat[z][0]]
            if not ds:
                continue
            changes = [(z, (rng.choice(ds),))]
        elif r < 0.9:
            z, w = rng.sample(singles, 2)
            if a.pat[z] == a.pat[w]:
                continue
            changes = [(z, a.pat[w]), (w, a.pat[z])]
        else:
            z = rng.choice(multis)
            opts = [p for p in allowed_patterns(stores[z].k, spacing) if p != a.pat[z]]
            if not opts:
                continue
            changes = [(z, rng.choice(opts))]
        old = [(z, a.pat[z]) for z, _ in changes]
        touched = set()
        for z, p in changes:
            touched |= set(a.pat[z]) | set(p)
            a.set(z, p)
        if not a.balanced(tol):
            for z, p in old:
                a.set(z, p)
            continue
        new_costs = {d: day_proxy(inst, a.orders_on(d), L) for d in touched}
        delta = sum(new_costs[d] - day_cost[d] for d in touched)
        if delta <= 0 or rng.random() < math.exp(-delta / T):
            for d, c in new_costs.items():
                day_cost[d] = c
            cur += delta
            if cur < best_cost:
                best, best_cost = a.copy(), cur
                if log:
                    log(f"    day-search it {it:5d}: proxy {best_cost}")
        else:
            for z, p in old:
                a.set(z, p)
    return best
