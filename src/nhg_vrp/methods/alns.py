"""Adaptive Large Neighbourhood Search (Ropke & Pisinger 2006 style) for one day.

destroy: random, worst (savings-based), related (Shaw: distance + cube), route removal
repair : greedy cheapest insertion, regret-2, regret-3 (with optional noise)
accept : simulated annealing on total miles (+ small penalty per route as tie-break)
Every new global best is polished with the VND local search.
Deterministic for a given seed.
"""

from __future__ import annotations

import math
import random
import time

from nhg_vrp.problem.data import Instance
from nhg_vrp.methods.localsearch import vnd
from nhg_vrp.problem.model import Limits, RouteCache, insertion_delta, route_cost

ROUTE_PENALTY = 0.01  # miles; tie-break that prefers fewer trucks at equal mileage


def _obj(inst, routes, pen=ROUTE_PENALTY):
    """ALNS objective: total miles plus a small penalty per route (prefers fewer trucks at equal miles)."""
    return sum(route_cost(inst, r) for r in routes) + pen * sum(1 for r in routes if r)


# ---------------------------------------------------------------- destroy ops
def d_random(inst, routes, q, rng):
    """Destroy: remove q orders chosen uniformly at random."""
    allo = [o for r in routes for o in r]
    return rng.sample(allo, min(q, len(allo)))


def d_worst(inst, routes, q, rng, p=3):
    """Destroy: remove orders whose detour costs the most miles (randomized with exponent p)."""
    d = inst.d
    cand = []
    for r in routes:
        for i, o in enumerate(r):
            a = r[i - 1] if i > 0 else 0
            b = r[i + 1] if i < len(r) - 1 else 0
            cand.append((d(a, o) + d(o, b) - d(a, b), o))
    cand.sort(key=lambda t: -t[0])
    out = []
    while len(out) < q and cand:
        k = int(len(cand) * rng.random() ** p)
        out.append(cand.pop(k)[1])
    return out


def d_related(inst, routes, q, rng, p=6):
    """Destroy (Shaw): remove a seed order and the orders most related to it by distance and cube."""
    allo = [o for r in routes for o in r]
    seed = rng.choice(allo)
    out = [seed]
    rest = [o for o in allo if o != seed]
    while len(out) < q and rest:
        ref = rng.choice(out)
        rest.sort(key=lambda o: inst.d(ref, o) + 0.02 * abs(inst.order_cube[ref] - inst.order_cube[o]))
        k = int(len(rest) * rng.random() ** p)
        out.append(rest.pop(k))
    return out


def d_route(inst, routes, q, rng):
    """Remove one or two whole (preferably small) routes; drives fleet reduction."""
    rs = sorted([r for r in routes if r], key=len)
    if not rs:
        return []
    k = min(len(rs) - 1, int(len(rs) * rng.random() ** 2))
    out = list(rs[k])
    if len(out) < q // 2 and len(rs) > 1:
        other = rng.choice([r for i, r in enumerate(rs) if i != k])
        out += other
    return out


DESTROY = [d_random, d_worst, d_related, d_route]


# ----------------------------------------------------------------- repair ops
def _best_positions(inst, caches, o, L, noise, rng, pen=ROUTE_PENALTY):
    """List of (delta, route_idx, pos) for order o over all routes (+ new route)."""
    res = []
    for ri, rc in enumerate(caches):
        best = None
        for p in range(len(rc.seq) + 1):
            dl = insertion_delta(inst, rc, o, p, L)
            if dl is not None and (best is None or dl < best[0]):
                best = (dl, ri, p)
        if best is not None:
            res.append(best)
    # opening a new route is always feasible (every single order is feasible alone)
    res.append((inst.d(0, o) + inst.d(o, 0) + pen, -1, 0))
    if noise:
        res = [(dl * (1 + noise * (2 * rng.random() - 1)), ri, p) for dl, ri, p in res]
    res.sort(key=lambda t: t[0])
    return res


def _apply(inst, caches, o, ri, p):
    """Insert order o at position p of route ri (ri = -1 opens a new route), updating the route caches."""
    if ri == -1:
        caches.append(RouteCache(inst, [o]))
    else:
        rc = caches[ri]
        rc.seq.insert(p, o)
        rc.refresh(inst)


def r_regret(inst, routes, removed, L, rng, k=1, noise=0.0, pen=ROUTE_PENALTY):
    """Repair: insert removed orders one by one, choosing the order with the largest regret-k first."""
    caches = [RouteCache(inst, list(r)) for r in routes if r]
    left = list(removed)
    rng.shuffle(left)
    while left:
        best = None
        for o in left:
            pos = _best_positions(inst, caches, o, L, noise, rng, pen)
            if k <= 1:
                score = -pos[0][0]
            else:
                score = sum(pos[min(j, len(pos) - 1)][0] - pos[0][0] for j in range(1, k))
                score += 1e-6 * -pos[0][0]
            if best is None or score > best[0]:
                best = (score, o, pos[0][1], pos[0][2])
        _, o, ri, p = best
        _apply(inst, caches, o, ri, p)
        left.remove(o)
    return [rc.seq for rc in caches if rc.seq]


def r_greedy(inst, routes, removed, L, rng, pen=ROUTE_PENALTY):
    """Repair: cheapest feasible insertion (regret-1)."""
    return r_regret(inst, routes, removed, L, rng, k=1, pen=pen)


def r_greedy_noise(inst, routes, removed, L, rng, pen=ROUTE_PENALTY):
    """Repair: cheapest insertion with random noise on insertion costs, to diversify the search."""
    return r_regret(inst, routes, removed, L, rng, k=1, noise=0.15, pen=pen)


def r_regret2(inst, routes, removed, L, rng, pen=ROUTE_PENALTY):
    """Repair: regret-2 insertion (looks one alternative ahead)."""
    return r_regret(inst, routes, removed, L, rng, k=2, pen=pen)


def r_regret3(inst, routes, removed, L, rng, pen=ROUTE_PENALTY):
    """Repair: regret-3 insertion (looks two alternatives ahead)."""
    return r_regret(inst, routes, removed, L, rng, k=3, pen=pen)


REPAIR = [r_greedy, r_greedy_noise, r_regret2, r_regret3]


# ---------------------------------------------------------------------- ALNS
def alns(
    inst: Instance,
    init: list[list[int]],
    L: Limits,
    iters: int = 5000,
    seed: int = 0,
    time_limit: float | None = None,
    q_min: int = 4,
    q_frac: float = 0.35,
    t_start: float = 0.03,
    t_end: float = 0.0005,
    segment: int = 100,
    reaction: float = 0.2,
    polish_every_best: bool = True,
    log=None,
    route_penalty: float = ROUTE_PENALTY,
    trace: list | None = None,
):
    """trace (optional): list that receives (perf_counter time, miles) every time a
    new best plan is found. Recording only; it never changes the search."""
    pen = route_penalty
    rng = random.Random(seed)
    cur = [list(r) for r in init if r]
    cur_obj = _obj(inst, cur, pen)
    best, best_obj = [list(r) for r in cur], cur_obj
    n = sum(len(r) for r in cur)
    q_max = max(q_min + 1, int(q_frac * n))

    wD = [1.0] * len(DESTROY)
    wR = [1.0] * len(REPAIR)
    sD = [0.0] * len(DESTROY)
    cD = [0] * len(DESTROY)
    sR = [0.0] * len(REPAIR)
    cR = [0] * len(REPAIR)
    T0 = t_start * sum(route_cost(inst, r) for r in cur)  # temperature: accept +3% worse with prob 1/e at start
    T1 = t_end * sum(route_cost(inst, r) for r in cur)
    seen = set()
    t0 = time.perf_counter()
    for it in range(iters):
        if time_limit and time.perf_counter() - t0 > time_limit:
            break
        T = T0 * (T1 / T0) ** (it / max(1, iters - 1))
        di = rng.choices(range(len(DESTROY)), weights=wD)[0]
        ri = rng.choices(range(len(REPAIR)), weights=wR)[0]
        q = rng.randint(q_min, q_max)
        removed = DESTROY[di](inst, cur, q, rng)
        rs = set(removed)
        partial = [[o for o in r if o not in rs] for r in cur]
        partial = [r for r in partial if r]
        cand = REPAIR[ri](inst, partial, removed, L, rng, pen)
        c_obj = _obj(inst, cand, pen)
        score = 0
        key = tuple(sorted(tuple(r) for r in cand))
        if c_obj < best_obj - 1e-9:
            if polish_every_best:
                cand = vnd(inst, cand, L)
                c_obj = _obj(inst, cand, pen)
            best, best_obj = [list(r) for r in cand], c_obj
            if trace is not None:
                trace.append((time.perf_counter(), sum(route_cost(inst, r) for r in best)))
            cur, cur_obj = cand, c_obj
            score = 33
            if log:
                log(f"  it {it:5d}  best {best_obj:.2f}  routes {len(best)}")
        elif c_obj < cur_obj - 1e-9:
            cur, cur_obj = cand, c_obj
            score = 9 if key not in seen else 0
        elif rng.random() < math.exp(-(c_obj - cur_obj) / max(T, 1e-9)):
            cur, cur_obj = cand, c_obj
            score = 13 if key not in seen else 0
        seen.add(key)
        sD[di] += score
        cD[di] += 1
        sR[ri] += score
        cR[ri] += 1
        if (it + 1) % segment == 0:
            for w, s, c in ((wD, sD, cD), (wR, sR, cR)):
                for j in range(len(w)):
                    if c[j]:
                        w[j] = (1 - reaction) * w[j] + reaction * s[j] / c[j]
                    w[j] = max(w[j], 0.05)
                    s[j] = 0.0
                    c[j] = 0
    best = vnd(inst, best, L)
    if trace is not None:
        trace.append((time.perf_counter(), sum(route_cost(inst, r) for r in best)))
    return best


def solve_day(
    inst: Instance,
    init: list[list[int]],
    L: Limits,
    seeds=(1, 2, 3, 4, 5),
    iters_fleet: int = 3000,
    iters_miles: int = 3000,
    log=None,
    trace: list | None = None,
):
    """Final method: multi-start two-phase ALNS.
    Phase 1 (fleet): ALNS with a 150-mile penalty per route and larger destroy
    moves (up to 50% of orders) pushes toward fewer trucks.
    Phase 2 (miles): ALNS on pure mileage (0.01 tie-break) from the phase-1 result.
    Best over all seeds is returned with per-seed results for the benchmark."""
    per_seed, runs = [], []
    for s in seeds:
        t = time.perf_counter()
        p1 = alns(inst, init, L, iters=iters_fleet, seed=s, route_penalty=150.0, t_start=0.05, trace=trace, q_frac=0.5)
        p2 = alns(inst, p1, L, iters=iters_miles, seed=1000 + s, trace=trace)
        c = sum(route_cost(inst, r) for r in p2)
        per_seed.append({"seed": s, "miles": c, "routes": len(p2), "sec": time.perf_counter() - t})
        if log:
            log(f"    seed {s}: {c} mi, {len(p2)} routes")
        runs.append(p2)
    return runs[best_seed(per_seed)], per_seed


def best_seed(per_seed: list[dict]) -> int:
    """Index of the winning seed: fewest miles, then fewest routes; the earlier seed wins a tie.
    The one rule used both here and when seeds run in parallel (milestones merge per-seed tasks)."""
    return min(range(len(per_seed)), key=lambda k: (per_seed[k]["miles"], per_seed[k]["routes"], k))
