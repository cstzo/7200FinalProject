"""Python port of the Solution_Check.xlsm VBA macro (Module1.Button1_Click).

Lets every solution be validated in code exactly as the Excel tool validates it,
and adds a stricter independent audit that also catches the checks the macro
leaves out (see notes in `excel_check`).

Input format (same as the workbook's column B): [0, o, o, ..., 0, o, ..., 0].
"""

from __future__ import annotations

from nhg_vrp.problem.data import DAYS, Instance

NEXT_DAY = {"Mon": "Tue", "Tue": "Wed", "Wed": "Thu", "Thu": "Fri", "Fri": "Mon"}


def to_sequence(routes_by_day: dict[str, list[list[int]]]) -> list[int]:
    """Flatten routes into the checker's column-B list: 0 (depot) between routes, Mon to Fri."""
    seq = [0]
    for day in DAYS:
        for r in routes_by_day.get(day, []):
            seq += r + [0]
    return seq


def _fmt(h: float) -> float:
    """Excel Format(t,'HH:MM:SS') then re-read: time of day, rounded to the second."""
    s = round(h * 3600) % 86400
    return s / 3600


def excel_check(inst: Instance, seq: list[int]) -> dict:
    """Re-run the Excel SolutionCheck macro's formulas on a column-B sequence; returns miles, flags, per-row clocks."""
    n = len(seq)
    B = seq
    D = ["(Depot)" if o == 0 else inst.order_day[o] for o in B]
    H = [0 if o == 0 else inst.order_cube[o] for o in B]
    J = [0.0 if o == 0 else max(0.5, h * 0.03 / 60) for o, h in zip(B, H)]
    E = [0] + [inst.d(B[j - 1], B[j]) for j in range(1, n)]
    F = [e / 40 for e in E]
    K = [J[i] + F[i] for i in range(n)]
    M = [0.0] * n
    P = [0.0] * n
    N = [0.0] * n
    O = [0.0] * n
    Q = [""] * n

    def F_at(i):
        """Column F (unload hours) of row i, or 0 past the last row, as the spreadsheet reads it."""
        return F[i] if i < n else 0.0

    P[0] = M[0] = _fmt(8 - F_at(1))
    Q[0] = D[0]
    Q[1] = D[1]
    cduty = cdrive = 0.0
    for i in range(1, n):
        cur, drive, duty, prev_dep = B[i], F[i], K[i], P[i - 1]
        if cur == 0:
            if cdrive + drive > 11 or cduty + drive > 14:
                N[i] = 10
                M[i] = _fmt(prev_dep + drive + 10)
            else:
                M[i] = _fmt(prev_dep + drive)
            cduty = cdrive = 0.0
            P[i] = _fmt(8 - F_at(i + 1))
            Q[i] = D[i]
            if i + 1 < n:
                Q[i + 1] = D[i + 1]
        elif cdrive + drive > 11 or cduty + drive > 14:
            until = (11 - cdrive) if cdrive + drive > 11 else (14 - cduty)
            after = drive - until
            N[i] = 10
            arr = _fmt(prev_dep + drive + 10)
            M[i] = arr
            cdrive = after
            if not (8 <= arr <= 18):
                wait = (8 - arr) % 24
                O[i] = wait
                P[i] = _fmt(arr + duty - drive + wait)
                cduty = after + duty - drive + wait
            else:
                P[i] = _fmt(arr + duty - drive)
                cduty = after + duty - drive
            Q[i] = NEXT_DAY[Q[i - 1]] if Q[i - 1] in NEXT_DAY else Q[i - 1]
        else:
            arr = _fmt(prev_dep + drive)
            M[i] = arr
            cdrive += drive
            cduty += drive
            nxt = arr + duty - drive
            if arr > 18 or nxt > 18:
                N[i] = 10
                arr = _fmt(arr + 10)
                M[i] = arr
                cdrive = 0.0
                if arr < 8:
                    wait = 8 - arr
                    O[i] = wait
                    P[i] = _fmt(arr + duty - drive + wait)
                    cduty = duty - drive + wait
                else:
                    P[i] = _fmt(arr + duty - drive)
                    cduty = duty - drive
                Q[i] = NEXT_DAY[Q[i - 1]] if Q[i - 1] in NEXT_DAY else Q[i - 1]
            else:
                same = Q[i - 1] == D[i] or B[i - 1] == 0 or N[i - 1] == 10
                if same and not (cduty + duty - drive > 14):
                    P[i] = _fmt(arr + duty - drive)
                    cduty += duty - drive
                    if B[i - 1] != 0:
                        Q[i] = Q[i - 1]
                else:  # Line1: wait out the duty clock, then 10 h break
                    wl = 14 - cduty
                    N[i] = 10
                    cdrive = 0.0
                    a2 = _fmt(arr + wl + 10)
                    if not (8 <= a2 <= 18):
                        wait = (8 - a2) % 24
                        O[i] = wait + wl
                        P[i] = _fmt(a2 + duty - drive + wait)
                        cduty = duty - drive + wait
                    else:
                        P[i] = _fmt(a2 + duty - drive)
                        cduty = duty - drive
                    Q[i] = NEXT_DAY[Q[i - 1]] if Q[i - 1] in NEXT_DAY else Q[i - 1]

    # ---- route summaries and the macro's feasibility flags --------------------
    routes = []
    start = 0  # VBA: first route sums rows 2..end, later routes start one row after the depot
    for i in range(1, n):
        if B[i] == 0:
            rng = range(start, i + 1)
            cust = [j for j in range(start, i) if B[j] != 0]
            dep_row = cust[0] - 1
            routes.append(
                {
                    "stops": len(cust),
                    "drive": sum(F[j] for j in rng),
                    "cube": sum(H[j] for j in rng),
                    "unload": sum(J[j] for j in rng),
                    "duty": sum(K[j] for j in rng),
                    "miles": sum(E[j] for j in rng),
                    "brk": sum(N[j] for j in rng),
                    "wait": sum(O[j] for j in rng),
                    "dispatch": P[dep_row],
                    "rows": cust,
                }
            )
            start = i + 1
    flags = {
        "stops_261": sum(r["stops"] for r in routes) == len(inst.order_ids),
        "capacity": all(r["cube"] <= 3200 for r in routes),
        "drive": all(not (r["drive"] > 11 and r["brk"] < 10) for r in routes),
        # VBA bug: compares the *dispatch time* (column AG) to 14, so it never fails
        "onduty_as_coded": all(not (r["dispatch"] / 24 > 14 and r["brk"] < 10) for r in routes),
        # VBA bug: median against P1:Q1 (header text) instead of S1:T1, so it never fails
        "hours_as_coded": True,
        "day": all(Q[j] == D[j] for r in routes for j in r["rows"]),
    }
    # stricter versions of the two checks the macro effectively skips
    flags["onduty_strict"] = all(not (r["duty"] > 14 and r["brk"] < 10) for r in routes)
    flags["hours_strict"] = all(
        8 - 1e-9 <= P[j] <= 18 + 1e-9 and 8 - 1e-9 <= M[j] <= 18 + 1e-9 for r in routes for j in r["rows"]
    )
    seen = [o for o in B if o != 0]
    flags["each_order_once"] = sorted(seen) == sorted(inst.order_ids)
    return {
        "feasible_as_coded": all(
            flags[k] for k in ("stops_261", "capacity", "drive", "onduty_as_coded", "hours_as_coded", "day")
        ),
        "feasible_strict": all(flags.values()),
        "flags": flags,
        "total_miles": sum(r["miles"] for r in routes),
        "vehicles": len(routes),
        "routes": routes,
        "rows": {"B": B, "D": D, "M": M, "P": P, "Q": Q, "N": N},
    }
