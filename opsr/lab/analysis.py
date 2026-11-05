"""FloorLab analysis: the "why" behind a simulated day (SPEC_FLOORLAB 3).

:func:`analyse` reads one animation payload
(:func:`opsr.dc.anim.build_dc_payload`); :func:`compare` turns two analyses
into plain-word sentences with numbers, largest difference first.
"""

from __future__ import annotations

import math

# Late-cause buckets (SPEC_FLOORLAB.md section 3), in classification order.
CAUSES = (
    "packed, missed loading",
    "being packed",
    "waiting for a packing station",
    "waiting for its other zone parts",
    "being picked",
    "shelf empty (waiting for stock)",
    "not picked yet",
)

_CAUSE_PHRASE = {
    "packed, missed loading": "had been packed but missed loading",
    "being packed": "were being packed",
    "waiting for a packing station": "were still waiting for a packing station",
    "waiting for its other zone parts": "were waiting for their other zone parts",
    "being picked": "were still being picked",
    "shelf empty (waiting for stock)": "were stuck behind an empty shelf",
    "not picked yet": "had still not been picked",
}


def _moving_length(path: list) -> float:
    """Metres walked along a timed [[t, x, y], ...] path (dwells excluded)."""
    total = 0.0
    for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
        total += math.hypot(float(x1) - float(x0), float(y1) - float(y0))
    return total


def _path_segments(path: list):
    """Yield (t_end, length, x0, y0, x1, y1) for each path segment."""
    for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
        yield (float(t1), math.hypot(float(x1) - float(x0),
                                     float(y1) - float(y0)),
               float(x0), float(y0), float(x1), float(y1))


def measure(payload: dict) -> dict:
    """Behaviour measured from a payload (shared by analysis and rule cards)."""
    picks = list(payload.get("picks", []) or [])
    metrics = dict(payload.get("metrics", {}) or {})
    orders = list(payload.get("orders", []) or [])
    olife = list(payload.get("olife", []) or [])
    tours = len(picks)
    orders_per_trip = (sum(len(p[3]) for p in picks) / tours) if tours else 0.0
    route_share: dict[str, float] = {}
    if tours:
        counts: dict[str, int] = {}
        for pick in picks:
            method = str(pick[5]) if len(pick) > 5 else "s_shape"
            counts[method] = counts.get(method, 0) + 1
        route_share = {k: v / tours for k, v in counts.items()}
    walking_m = sum(_moving_length(list(p[4])) for p in picks)
    walking_m += sum(_moving_length(list(r[4])) for r in
                     (payload.get("replen", []) or []) if len(r) > 4)
    lines = max(1, int(metrics.get("lines_picked", 0)))
    exp_times, std_times = [], []
    for row, life in zip(orders, olife):
        if len(life) < 8 or life[5] < 0:
            continue
        if len(row) > 2 and row[3] < 0:
            continue  # next-day promise: not due today
        (exp_times if row[2] == 1 else std_times).append(float(life[6]))
    return {
        "orders_per_trip": orders_per_trip,
        "n_tours": tours,
        "route_share": route_share,
        "walking_m": walking_m,
        "metres_per_line": walking_m / lines,
        "express_mean_ship": (sum(exp_times) / len(exp_times)
                              if exp_times else None),
        "standard_mean_ship": (sum(std_times) / len(std_times)
                               if std_times else None),
        "express_on_time_rate": metrics.get("express_on_time_rate"),
        "standard_on_time_rate": metrics.get("standard_on_time_rate"),
    }


def analyse(payload: dict) -> dict:
    """Analyse one animation payload into totals/time-use/late-causes/...."""
    metrics = dict(payload.get("metrics", {}) or {})
    shift_end = float(payload.get("shift_end", 510.0))
    horizon = int(payload.get("horizon", 570))
    measured = measure(payload)
    totals = {
        "n_orders_due": int(metrics.get("n_orders_due", 0)),
        "n_on_time": int(metrics.get("n_on_time", 0)),
        "n_late": int(metrics.get("n_late", 0)),
        "n_unshipped": int(metrics.get("n_unshipped", 0)),
        "on_time_rate": float(metrics.get("on_time_rate", 1.0)),
        "walking_km": measured["walking_m"] / 1000.0,
        "lines_per_picker_hour": float(metrics.get("lines_per_picker_hour",
                                                   0.0)),
        "overtime_hours": float(metrics.get("overtime_hours", 0.0)),
        "cost_per_order": float(metrics.get("cost_per_order", 0.0)),
        "controllable_cost_per_order": float(
            metrics.get("controllable_cost_per_order", 0.0)),
        "congestion_wait_min": float(metrics.get("congestion_wait_min", 0.0)),
        "stockout_blocked_order_min": float(
            metrics.get("stockout_blocked_order_min", 0.0)),
        "total_cost": float(metrics.get("total_cost", 0.0)),
        "regular_cost": float(metrics.get("regular_cost", 0.0)),
        "overtime_cost": float(metrics.get("overtime_cost", 0.0)),
        "penalty_cost": float(metrics.get("penalty_cost", 0.0)),
    }
    return {
        "totals": totals,
        "measured": measured,
        "time_use": _time_use(payload, shift_end),
        "late_causes": _late_causes(payload),
        "heat": _heat(payload),
        "timeline": _timeline(payload, horizon),
    }


def _time_use(payload: dict, shift_end: float) -> dict:
    """Minutes + shares per role.

    Approximation (documented): a tour's walking time is its moving path
    length at the worker's speed; the rest of the tour (shelf handling,
    setup/drop, congestion waits) counts as picking. Idle time on shift is
    the paid window minus busy/break minutes. The payload only carries
    present workers, so absent minutes are zero by construction.
    """
    roles: dict[str, dict[str, float]] = {}
    counts: dict[str, int] = {}

    def _role(kind: str) -> dict[str, float]:
        return roles.setdefault(kind, {"walking": 0.0, "picking": 0.0,
                                       "packing": 0.0, "replenishing": 0.0,
                                       "waiting": 0.0, "break": 0.0,
                                       "absent": 0.0})

    workers = list(payload.get("workers", []) or [])
    speeds = [float(w.get("speed", 1.0)) for w in workers]
    kinds = [str(w.get("kind", "flex")) for w in workers]
    busy = [0.0] * len(workers)
    for worker in roles:
        _role(worker)
    for wi, kind in enumerate(kinds):
        counts[kind] = counts.get(kind, 0) + 1
        _role(kind)
    for pick in payload.get("picks", []) or []:
        wi = int(pick[0])
        if not 0 <= wi < len(workers):
            continue
        dur = max(0.0, float(pick[2]) - float(pick[1]))
        walk = _moving_length(list(pick[4])) / (60.0 * max(speeds[wi], 1e-6))
        walk = min(walk, dur)
        acc = _role(kinds[wi])
        acc["walking"] += walk
        acc["picking"] += dur - walk
        busy[wi] += dur
    for pack in payload.get("packs", []) or []:
        wi = int(pack[0])
        if not 0 <= wi < len(workers):
            continue
        if len(pack) > 5 and pack[5] == -1 and float(pack[2]) >= float(
                payload.get("end_time", 570)):
            continue  # open at horizon: not real packing time
        dur = max(0.0, float(pack[2]) - float(pack[1]))
        _role(kinds[wi])["packing"] += dur
        busy[wi] += dur
    for rep in payload.get("replen", []) or []:
        wi = int(rep[0])
        if not 0 <= wi < len(workers):
            continue
        dur = max(0.0, float(rep[2]) - float(rep[1]))
        _role(kinds[wi])["replenishing"] += dur
        busy[wi] += dur
    for brk in payload.get("breaks", []) or []:
        wi = int(brk[0])
        if not 0 <= wi < len(workers):
            continue
        dur = max(0.0, float(brk[2]) - float(brk[1]))
        _role(kinds[wi])["break"] += dur
        busy[wi] += dur
    for wi, kind in enumerate(kinds):
        idle = max(0.0, shift_end - busy[wi])
        _role(kind)["waiting"] += idle
    out: dict[str, dict] = {}
    for kind, acc in roles.items():
        total = sum(acc.values())
        shares = {k: (v / total if total > 0 else 0.0) for k, v in acc.items()}
        out[kind] = {"minutes": {k: round(v, 2) for k, v in acc.items()},
                     "shares": {k: round(v, 4) for k, v in shares.items()},
                     "n_workers": counts.get(kind, 0)}
    return out


def _late_causes(payload: dict) -> dict:
    """Where each late/unshipped-due order was at its promised cutoff.

    ``shelf empty`` is a heuristic: the order was still unpicked at the
    cutoff while a slot sat empty (payload ``slot_dark``) at that minute.
    Every late or due-unshipped order lands in exactly one bucket.
    """
    orders = list(payload.get("orders", []) or [])
    olife = list(payload.get("olife", []) or [])
    trucks = list(payload.get("trucks", []) or [])
    cutoffs = [float(t.get("cutoff", float(t.get("departs", 0.0)) - 15.0))
               for t in trucks]
    dark = list(payload.get("slot_dark", []) or [])
    # Zone splits: one parent order rides several pick tours (one per zone
    # part). A late order with a finished part tour but an unfinished
    # consolidation was "waiting for its other zone parts" at the cutoff.
    tours_by_row: dict[int, list] = {}
    for pick in payload.get("picks", []) or []:
        if len(pick) < 5:
            continue
        try:
            _ps, _pe = float(pick[1]), float(pick[2])
        except (TypeError, ValueError):
            continue
        for _row in pick[3] or []:
            try:
                tours_by_row.setdefault(int(_row), []).append((_ps, _pe))
            except (TypeError, ValueError):
                continue

    def _dark_at(cutoff: float) -> bool:
        for _si, t0, t1 in dark:
            if float(t0) <= cutoff and (float(t1) < 0
                                        or float(t1) >= cutoff):
                return True
        return False

    def _zone_waiting(tours: list, cutoff: float) -> bool:
        """True when a part tour finished by the cutoff but the last did not.

        Single-tour orders (today's engine, and single-zone orders under
        zones) never trigger: consolidation only spans tours for split
        multi-zone orders.
        """
        if len(tours) < 2:
            return False
        ends = [e for _, e in tours]
        return min(ends) <= cutoff < max(ends)

    counts = {cause: 0 for cause in CAUSES}
    examples: dict[str, list[int]] = {cause: [] for cause in CAUSES}
    by_truck: dict[str, dict[str, int]] = {}
    total = 0
    for idx, (row, life) in enumerate(zip(orders, olife)):
        if len(row) < 5 or len(life) < 8:
            continue
        oid = int(row[0])
        prom = int(row[3])
        shipped = life[5] >= 0
        ontime = bool(life[7])
        if prom < 0 or (shipped and ontime):
            continue  # not due today, or fine
        total += 1
        cutoff = cutoffs[prom] if 0 <= prom < len(cutoffs) else 0.0
        pk0, pk1, pa0, pa1, staged = (float(life[0]), float(life[1]),
                                     float(life[2]), float(life[3]),
                                     float(life[4]))
        if staged >= 0 and staged <= cutoff:
            cause = "packed, missed loading"
        elif pa0 >= 0 and pa0 <= cutoff and (pa1 < 0 or pa1 > cutoff):
            cause = "being packed"
        elif pk1 >= 0 and pk1 <= cutoff:
            cause = "waiting for a packing station"
        elif _zone_waiting(tours_by_row.get(idx, []), cutoff):
            cause = "waiting for its other zone parts"
        elif pk0 >= 0 and pk0 <= cutoff and (pk1 < 0 or pk1 > cutoff):
            cause = "being picked"
        elif _dark_at(cutoff):
            cause = "shelf empty (waiting for stock)"
        else:
            cause = "not picked yet"
        counts[cause] += 1
        if len(examples[cause]) < 3:
            examples[cause].append(oid)
        truck_id = str(trucks[prom].get("id", f"T{prom + 1}"))
        cell = by_truck.setdefault(truck_id, {})
        cell[cause] = cell.get(cause, 0) + 1
    return {"counts": counts, "examples": examples, "by_truck": by_truck,
            "n_late_unshipped": total}


def _heat(payload: dict) -> dict:
    """Walking metres per aisle segment (``"aisle:block"``), approximate.

    Timed path points are matched to aisle centrelines (2 cm tolerance, the
    payload rounds coordinates to 2 decimals); only segments with both ends
    inside one block interior count towards that segment.
    """
    layout = dict(payload.get("layout", {}) or {})
    aisle_x = [float(x) for x in layout.get("aisle_x", [])]
    cross_y = [float(y) for y in layout.get("cross_y", [])]

    def _segment(x0, y0, x1, y1):
        if abs(x1 - x0) > 0.02:
            return None
        aisle = -1
        for i, ax in enumerate(aisle_x):
            if abs(x0 - ax) <= 0.02 and abs(x1 - ax) <= 0.02:
                aisle = i
                break
        if aisle < 0:
            return None
        for b in range(len(cross_y) - 1):
            if (cross_y[b] < y0 < cross_y[b + 1]
                    and cross_y[b] < y1 < cross_y[b + 1]):
                return f"{aisle}:{b}"
        return None

    heat: dict[str, float] = {}
    paths = [list(p[4]) for p in (payload.get("picks", []) or [])]
    paths += [list(r[4]) for r in (payload.get("replen", []) or [])
              if len(r) > 4]
    for path in paths:
        for _t1, length, x0, y0, x1, y1 in _path_segments(path):
            if length <= 1e-9:
                continue
            key = _segment(x0, y0, x1, y1)
            if key is not None:
                heat[key] = heat.get(key, 0.0) + length
    return {k: round(v, 1) for k, v in sorted(heat.items())}


def _timeline(payload: dict, horizon: int) -> dict:
    """Per-minute cumulative shipped on time / late / walking km / cost."""
    orders = list(payload.get("orders", []) or [])
    olife = list(payload.get("olife", []) or [])
    n = max(0, horizon) + 1
    on_time = [0] * n
    late = [0] * n
    for row, life in zip(orders, olife):
        if len(row) < 5 or len(life) < 8 or life[5] < 0:
            continue
        if len(row) > 2 and row[3] < 0:
            continue
        minute = max(0, min(horizon, int(float(life[6]))))
        if life[7]:
            on_time[minute] += 1
        else:
            late[minute] += 1
    for minute in range(1, n):
        on_time[minute] += on_time[minute - 1]
        late[minute] += late[minute - 1]
    walk = [0.0] * n
    end_time = float(payload.get("end_time", horizon))
    for path in ([list(p[4]) for p in (payload.get("picks", []) or [])]
                 + [list(r[4]) for r in (payload.get("replen", []) or [])
                    if len(r) > 4]):
        for t1, length, _x0, _y0, _x1, _y1 in _path_segments(path):
            if length <= 1e-9:
                continue
            minute = max(0, min(horizon, int(min(t1, end_time))))
            walk[minute] += length / 1000.0
    for minute in range(1, n):
        walk[minute] += walk[minute - 1]
    series = dict(payload.get("series", {}) or {})
    cost = [float(v) for v in series.get("cost", [])] or [0.0] * n
    if len(cost) < n:
        cost = cost + [cost[-1]] * (n - len(cost))
    return {"minute": list(range(n)),
            "shipped_on_time": on_time,
            "shipped_late": late,
            "walking_km": [round(v, 3) for v in walk[:n]],
            "cost": [round(v, 2) for v in cost[:n]]}


def _pct(delta: float, base: float) -> float | None:
    if base == 0:
        return None
    return 100.0 * delta / abs(base)


def _fmt_pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.0f} %"


def _show_pct(va: float, vb: float) -> bool:
    """True when a percentage change reads honestly, else show raw values.

    A percentage misleads when the smaller value is tiny next to the larger
    one (under 5 % of it) or tiny on its own (under 30 in absolute terms):
    "from 11 to 2,677 minutes" says more than "+24418 %".
    """
    small, big = sorted((abs(va), abs(vb)))
    if big <= 0:
        return False
    return not (small < 30 or small < 0.05 * big)


def _waiting_minutes(analysis: dict) -> float:
    """Total crew minutes spent waiting for work (idle on shift)."""
    total = 0.0
    for block in (analysis.get("time_use", {}) or {}).values():
        try:
            total += float((block.get("minutes", {}) or {}).get("waiting",
                                                                0.0))
        except (TypeError, ValueError, AttributeError):
            continue
    return total


def compare(a: dict, b: dict) -> dict:
    """Plain-word differences between two analyses (B vs A).

    Returns the legacy ``sentences``/``summary``/``diffs`` keys plus
    ``headline`` (one full-day sentence), ``better`` (sentences where B is
    better for the business), ``worse`` (where B is worse) and ``capacity``
    (a neutral note about idle crew time, or None when both sides waited
    about the same). Outcomes come first (cost per order, late or unshipped
    orders, on-time rate, overtime), then how it was achieved (orders per
    trip, walking, items per picker-hour), then side effects (crowded aisles,
    waits for restocking). Idle time is spare capacity on a fixed roster, not
    a cost, so it never lands in better/worse. Percentages are printed only
    when both values are solid (else "from X to Y"). Plain words only.
    """
    ta, tb = a["totals"], b["totals"]
    ma, mb = a["measured"], b["measured"]
    late_a = ta["n_late"] + ta["n_unshipped"]
    late_b = tb["n_late"] + tb["n_unshipped"]
    wait_a = _waiting_minutes(a)
    wait_b = _waiting_minutes(b)
    # (key, a-value, b-value, lower-is-better, good-word, bad-word, format,
    #  value-format for the "from X to Y" fallback).
    specs = [
        ("cost_per_order", float(ta["cost_per_order"]),
         float(tb["cost_per_order"]), True, "less", "more",
         lambda d, w, p: f"B costs ${d:.2f} per order {w} ({p})",
         lambda v: f"${v:.2f}"),
        ("late_total", float(late_a), float(late_b), True, "fewer", "more",
         lambda d, w, p: f"B leaves {d:.0f} {w} orders late or "
                         f"unshipped ({p})",
         lambda v: f"{v:,.0f}"),
        ("on_time_rate", 100.0 * float(ta["on_time_rate"]),
         100.0 * float(tb["on_time_rate"]), False, "higher", "lower",
         lambda d, w, p: f"B's on-time rate is {d:.1f} points {w} ({p})",
         lambda v: f"{v:.1f}%"),
        ("overtime", float(ta["overtime_hours"]),
         float(tb["overtime_hours"]), True, "fewer", "more",
         lambda d, w, p: f"B works {d:.1f} {w} overtime hours ({p})",
         lambda v: f"{v:.1f} hours"),
        ("orders_per_trip", float(ma["orders_per_trip"]),
         float(mb["orders_per_trip"]), False, "more", "fewer",
         lambda d, w, p: f"B takes {d:.1f} {w} orders per trip ({p})",
         lambda v: f"{v:.1f}"),
        ("walking_km", float(ta["walking_km"]), float(tb["walking_km"]),
         True, "less", "more",
         lambda d, w, p: f"B walks {d:.1f} km {w} ({p})",
         lambda v: f"{v:.1f} km"),
        ("metres_per_line", float(ma["metres_per_line"]),
         float(mb["metres_per_line"]), True, "fewer", "more",
         lambda d, w, p: f"B walks {d:.1f} {w} metres per item ({p})",
         lambda v: f"{v:.1f} metres"),
        ("lines_per_picker_hour", float(ta["lines_per_picker_hour"]),
         float(tb["lines_per_picker_hour"]), False, "more", "fewer",
         lambda d, w, p: f"B picks {d:.1f} {w} items per "
                         f"picker-hour ({p})",
         lambda v: f"{v:.1f}"),
        ("congestion", float(ta["congestion_wait_min"]),
         float(tb["congestion_wait_min"]), True, "less", "more",
         lambda d, w, p: f"B spends {d:.1f} minutes {w} waiting in "
                         f"crowded aisles ({p})",
         lambda v: f"{v:,.1f} minutes"),
        ("stockout", float(ta["stockout_blocked_order_min"]),
         float(tb["stockout_blocked_order_min"]), True, "fewer", "more",
         lambda d, w, p: f"B's orders waited {d:.0f} {w} minutes for "
                         f"empty shelves to be restocked ({p})",
         lambda v: f"{v:,.0f} minutes"),
    ]
    # Legacy diffs (kept for compatibility; the controllable-cost sentence
    # is dropped as a duplicate, but its numbers stay here).
    legacy = [
        ("walking_km", ta["walking_km"], tb["walking_km"]),
        ("cost_per_order", ta["cost_per_order"], tb["cost_per_order"]),
        ("controllable", ta["controllable_cost_per_order"],
         tb["controllable_cost_per_order"]),
        ("on_time_rate", 100.0 * ta["on_time_rate"],
         100.0 * tb["on_time_rate"]),
        ("late_total", float(late_a), float(late_b)),
        ("lines_per_picker_hour", ta["lines_per_picker_hour"],
         tb["lines_per_picker_hour"]),
        ("overtime", ta["overtime_hours"], tb["overtime_hours"]),
        ("congestion", ta["congestion_wait_min"],
         tb["congestion_wait_min"]),
        ("stockout", ta["stockout_blocked_order_min"],
         tb["stockout_blocked_order_min"]),
        ("orders_per_trip", ma["orders_per_trip"], mb["orders_per_trip"]),
        ("metres_per_line", ma["metres_per_line"], mb["metres_per_line"]),
    ]
    diffs: dict[str, dict] = {}
    for key, va, vb in legacy:
        va_f, vb_f = float(va), float(vb)
        pct = _pct(vb_f - va_f, va_f)
        diffs[key] = {"a": round(va_f, 3), "b": round(vb_f, 3),
                      "delta_b_minus_a": round(vb_f - va_f, 3),
                      "pct": (None if pct is None else round(pct, 1))}
    pct_w = _pct(wait_b - wait_a, wait_a)
    diffs["waiting_for_work"] = {
        "a": round(wait_a, 3), "b": round(wait_b, 3),
        "delta_b_minus_a": round(wait_b - wait_a, 3),
        "pct": (None if pct_w is None else round(pct_w, 1))}
    better: list[str] = []
    worse: list[str] = []
    for key, va_f, vb_f, lower_better, good, bad, fmt, fmt_val in specs:
        raw = vb_f - va_f
        if abs(raw) <= 1e-9:
            continue
        is_better = (raw < 0) if lower_better else (raw > 0)
        if _show_pct(va_f, vb_f):
            paren = _fmt_pct(_pct(raw, va_f))
        else:
            paren = f"from {fmt_val(va_f)} to {fmt_val(vb_f)}"
        sentence = fmt(abs(raw), good if is_better else bad, paren)
        (better if is_better else worse).append(sentence)
    # Idle time is spare capacity on a fixed roster, not a cost: a neutral
    # note, never a better/worse sentence. One worker-shift is 8 hours.
    capacity: str | None = None
    wait_raw = wait_b - wait_a
    if abs(wait_raw) > 1e-9:
        shifts = abs(wait_raw) / 480.0
        span = f"from {wait_a:,.0f} to {wait_b:,.0f} minutes"
        if wait_raw > 0:
            capacity = (
                f"B's crew had {wait_raw:,.0f} more minutes with nothing "
                f"to do ({span}): about {shifts:.1f} worker-shifts of "
                f"spare capacity, so this day may need fewer people.")
        else:
            capacity = (
                f"B's crew had {abs(wait_raw):,.0f} fewer minutes with "
                f"nothing to do ({span}): about {shifts:.1f} "
                f"worker-shifts less spare capacity, so B kept the same "
                f"crew busier.")
    truck_lines: list[str] = []
    for side, analysis, name in (("A", a, "A"), ("B", b, "B")):
        late = analysis["late_causes"]
        by_truck = late.get("by_truck", {}) or {}
        if not by_truck:
            continue
        worst_truck = max(by_truck, key=lambda t: sum(by_truck[t].values()))
        cell = by_truck[worst_truck]
        n_miss = sum(cell.values())
        if n_miss <= 0:
            continue
        top_cause = max(cell, key=lambda c: cell[c])
        truck_lines.append(
            f"{name} misses truck {worst_truck} with {n_miss} orders: "
            f"{cell[top_cause]} {_CAUSE_PHRASE[top_cause]}.")
    sentences = better + worse + truck_lines
    if not sentences:
        sentences.append("A and B perform nearly identically on every KPI.")
    summary = sentences[0]
    dcost = float(tb["cost_per_order"]) - float(ta["cost_per_order"])
    dlate = float(late_b) - float(late_a)
    if abs(dcost) <= 0.005:
        cost_part = "costs about the same per order"
    else:
        cost_part = (f"costs ${abs(dcost):.2f} "
                     f"{'less' if dcost < 0 else 'more'} per order")
    if dlate == 0:
        late_part = "leaves about as many orders late or unshipped"
    else:
        late_part = (f"leaves {abs(dlate):.0f} "
                     f"{'fewer' if dlate < 0 else 'more'} orders late "
                     f"or unshipped")
    headline = f"Over the full day, B {cost_part} and {late_part}."
    return {"sentences": sentences, "summary": summary, "diffs": diffs,
            "headline": headline, "better": better, "worse": worse,
            "capacity": capacity}
