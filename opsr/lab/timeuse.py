"""Per-worker time use over one simulated day (SPEC §1.9, run §4.4).

Decomposes each pick tour into walk / search / pick / setup / wait from the
timed path, adds pack and break intervals, and fills uncovered shift time
with idle. Overtime (past ``shift_end``) is reported separately.
"""
from __future__ import annotations

import bisect
import math
from typing import Any

STATES = ("walk", "search", "pick", "setup", "wait", "idle", "break", "pack")
_STATE_IDX = {s: i for i, s in enumerate(STATES)}

_WALK = "walk_m_per_min"
_SETUP = "tour_setup_min"


def _timing(payload: dict) -> dict:
    t = dict(payload.get("timing", {}) or {})
    eff = payload.get("eff", {})
    if isinstance(eff, dict):
        for k in (_WALK, _SETUP, "drop_min", "pick_line_min",
                  "pick_unit_min", "sort_min_per_order"):
            if k not in t and k in eff:
                t[k] = eff[k]
    t.setdefault(_WALK, 60.0)
    t.setdefault(_SETUP, 0.5)
    t.setdefault("drop_min", 0.5)
    return t


def _is_anim2(payload: dict) -> bool:
    for w in payload.get("workers", []) or []:
        if isinstance(w, dict) and "role" in w:
            return True
    if payload.get("v2") is True:
        return True
    for row in payload.get("pick_lines", []) or []:
        if len(row) >= 9:
            return True
    return False


def is_pick_capable(payload: dict, wi: int) -> bool:
    """Shared pick-capable rule (§1.9)."""
    workers = list(payload.get("workers", []) or [])
    if not 0 <= wi < len(workers):
        return False
    tours = 0
    for p in payload.get("picks", []) or []:
        try:
            if int(p[0]) == wi:
                tours += 1
        except (TypeError, ValueError, IndexError):
            continue
    if _is_anim2(payload):
        role = str((workers[wi] or {}).get("role", ""))
        if role == "picker":
            return True
        return tours > 0
    skills = (workers[wi] or {}).get("skills", {}) or {}
    try:
        return float(skills.get("pick", 0.0)) > 0
    except (TypeError, ValueError):
        return False


def _tour_km(path: list) -> float:
    total = 0.0
    for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
        try:
            total += math.hypot(float(x1) - float(x0), float(y1) - float(y0))
        except (TypeError, ValueError):
            continue
    return total


def typical_wi(payload: dict) -> int:
    """Index of the focus worker (§1.9 median-km rule)."""
    picks = list(payload.get("picks", []) or [])
    km: dict[int, float] = {}
    for p in picks:
        try:
            wi = int(p[0])
        except (TypeError, ValueError, IndexError):
            continue
        km[wi] = km.get(wi, 0.0) + _tour_km(list(p[4]))
    cands = sorted(km)
    if not cands:
        return 0
    vals = sorted(km[w] for w in cands)
    med = vals[len(vals) // 2] if len(vals) % 2 else (
        (vals[len(vals) // 2 - 1] + vals[len(vals) // 2]) / 2.0)
    best = cands[0]
    best_d = abs(km[best] - med)
    for w in cands[1:]:
        d = abs(km[w] - med)
        if d < best_d - 1e-9:
            best, best_d = w, d
    return int(best)


def _subtract(intervals: list, covers: list) -> list:
    """Remove cover [a,b] spans from (t0,t1,state) intervals."""
    out = list(intervals)
    for a, b in covers:
        if b <= a:
            continue
        nxt = []
        for t0, t1, s in out:
            if t1 <= a or t0 >= b:
                nxt.append((t0, t1, s))
                continue
            if t0 < a:
                nxt.append((t0, min(t1, a), s))
            if t1 > b:
                nxt.append((max(t0, b), t1, s))
        out = nxt
    return out


def _tour_intervals(path: list, t0: float, t1: float, speed: float,
                    setup_cap: float, shelf_times: set,
                    search_share: float = 0.6) -> list:
    """Split one tour into (t0,t1,state) spans (state names)."""
    pts = []
    for p in path:
        try:
            pts.append((float(p[0]), float(p[1]), float(p[2])))
        except (TypeError, ValueError, IndexError):
            continue
    if not pts:
        return []
    # Moving-segment positions (first/last) for edge-dwell setup rule.
    is_move = []
    for (a, x0, y0), (b, x1, y1) in zip(pts, pts[1:]):
        is_move.append(math.hypot(x1 - x0, y1 - y0) > 1e-9)
    first_move = next((i for i, m in enumerate(is_move) if m), None)
    last_move = next((i for i in range(len(is_move) - 1, -1, -1)
                      if is_move[i]), None)
    out: list = []
    first_move_done = False
    for i, ((a, x0, y0), (b, x1, y1)) in enumerate(zip(pts, pts[1:])):
        dt = b - a
        if dt <= 0:
            continue
        length = math.hypot(x1 - x0, y1 - y0)
        if length <= 1e-9:
            key = round(float(b), 3)
            if key in shelf_times:
                out.append((a, b, "search_shelf"))
            elif first_move is None or i < first_move or (
                    last_move is not None and i > last_move):
                out.append((a, b, "setup"))
            else:
                out.append((a, b, "wait"))
            continue
        walk_exp = length / max(speed, 1e-6)
        excess = dt - walk_exp
        if not first_move_done:
            first_move_done = True
            if excess <= 0:
                out.append((a, b, "walk"))
            elif excess <= setup_cap:
                out.append((a, a + walk_exp, "walk"))
                out.append((a + walk_exp, b, "setup"))
            else:
                out.append((a, a + walk_exp, "walk"))
                out.append((a + walk_exp, a + walk_exp + setup_cap, "setup"))
                rest = excess - setup_cap
                base = a + walk_exp + setup_cap
                if rest > 0.002:
                    out.append((base, b, "wait"))
                else:
                    out.append((base, b, "walk"))
        else:
            if excess <= 0.002:
                out.append((a, b, "walk"))
            else:
                out.append((a, a + walk_exp, "walk"))
                out.append((a + walk_exp, b, "wait"))
    return out


def time_use(payload: dict) -> dict:
    """Decompose one payload into per-worker states.

    Returns ``{"states", "shift_end", "typical_wi", "workers": [...]}``.
    Each worker row carries ``bar`` (minutes per state over
    [0, shift_end], sums to shift_end), ``overtime`` (minutes per state
    past shift_end), and ``intervals`` ([[t0, t1, state_i]]).
    """
    shift_end = float(payload.get("shift_end", 510.0))
    # Precomputed override: use verbatim when a full decomposition is given.
    st = payload.get("states")
    if isinstance(st, dict) and "workers" in st:
        workers = []
        for w in st["workers"]:
            workers.append({
                "wi": int(w.get("wi", 0)),
                "id": str(w.get("id", "")),
                "name": str(w.get("name", w.get("id", ""))),
                "role": str(w.get("role", "")),
                "pick_capable": bool(w.get("pick_capable", False)),
                "bar": {s: float(v) for s, v in (w.get("bar", {}) or {}).items()},
                "overtime": {s: float(v) for s, v in
                             (w.get("overtime", {}) or {}).items()},
                "intervals": [[float(a), float(b), int(c)]
                              for a, b, c in (w.get("intervals", []) or [])],
            })
        return {"states": list(STATES),
                "shift_end": shift_end,
                "typical_wi": int(st.get("typical_wi", typical_wi(payload))),
                "workers": workers}
    timing = _timing(payload)
    walk_rate = float(timing.get(_WALK, 60.0))
    setup_cap = float(timing.get(_SETUP, 0.5))
    anim2 = _is_anim2(payload)
    workers_meta = list(payload.get("workers", []) or [])
    picks = list(payload.get("picks", []) or [])
    pick_lines = list(payload.get("pick_lines", []) or [])
    packs = list(payload.get("packs", []) or [])
    breaks = list(payload.get("breaks", []) or [])

    shelf_by_worker: dict[int, dict[float, tuple]] = {}
    for row in pick_lines:
        try:
            t, wi = float(row[0]), int(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        if anim2 and len(row) >= 9:
            try:
                sm, pm = float(row[7]), float(row[8])
            except (TypeError, ValueError, IndexError):
                sm, pm = 0.6, 0.4
            shelf_by_worker.setdefault(wi, {})[round(t, 3)] = (sm, pm)
        else:
            shelf_by_worker.setdefault(wi, {})[round(t, 3)] = (0.6, 0.4)

    tour_spans: dict[int, list] = {i: [] for i in range(len(workers_meta))}
    for p in picks:
        try:
            wi = int(p[0])
            t0, t1 = float(p[1]), float(p[2])
            path = list(p[4])
        except (TypeError, ValueError, IndexError):
            continue
        if not 0 <= wi < len(workers_meta):
            continue
        try:
            speed = float((workers_meta[wi] or {}).get("speed", 1.0)) * walk_rate
        except (TypeError, ValueError):
            speed = walk_rate
        shelf = set((shelf_by_worker.get(wi, {}) or {}).keys())
        spans = _tour_intervals(path, t0, t1, speed, setup_cap, shelf)
        # Expand shelf dwells into search/pick by row split.
        smap = shelf_by_worker.get(wi, {})
        for a, b, s in spans:
            if s == "search_shelf":
                sm, pm = smap.get(round(float(b), 3), (0.6, 0.4))
                tot = sm + pm
                if tot <= 0:
                    fs, fp = 0.6, 0.4
                else:
                    fs, fp = sm / tot, pm / tot
                dt = b - a
                tour_spans[wi].append((a, a + dt * fs, "search"))
                tour_spans[wi].append((a + dt * fs, b, "pick"))
            else:
                tour_spans[wi].append((a, b, s))

    pack_spans: dict[int, list] = {i: [] for i in range(len(workers_meta))}
    for row in packs:
        try:
            wi, a, b = int(row[0]), float(row[1]), float(row[2])
        except (TypeError, ValueError, IndexError):
            continue
        if not 0 <= wi < len(workers_meta) or b <= a:
            continue
        try:
            if len(row) > 5 and int(row[5]) == -1 and a >= float(
                    payload.get("end_time", 570)):
                continue  # open at horizon: not real packing time
        except (TypeError, ValueError):
            pass
        pack_spans[wi].append((a, b, "pack"))

    break_spans: dict[int, list] = {i: [] for i in range(len(workers_meta))}
    for row in breaks:
        try:
            wi, a, b = int(row[0]), float(row[1]), float(row[2])
        except (TypeError, ValueError, IndexError):
            continue
        if not 0 <= wi < len(workers_meta) or b <= a:
            continue
        break_spans[wi].append((a, b, "break"))

    workers = []
    for wi, wmeta in enumerate(workers_meta):
        wmeta = wmeta or {}
        spans = list(tour_spans.get(wi, []))
        # Pack wins over tours; break overrides any overlap.
        spans = _subtract(spans, [(a, b) for a, b, _ in pack_spans.get(wi, [])])
        spans = spans + list(pack_spans.get(wi, []))
        spans = _subtract(spans, [(a, b) for a, b, _ in break_spans.get(wi, [])])
        spans = spans + list(break_spans.get(wi, []))
        spans.sort(key=lambda s: (s[0], s[1]))
        bar = {s: 0.0 for s in STATES}
        over = {s: 0.0 for s in STATES}
        intervals: list = []
        for a, b, s in spans:
            if b <= 0 or a >= shift_end and False:
                pass
            lo, hi = max(a, 0.0), b
            if hi > 0 and lo < shift_end and hi > lo:
                c0, c1 = max(lo, 0.0), min(hi, shift_end)
                if c1 > c0:
                    bar[s] += c1 - c0
                    intervals.append([c0, c1, _STATE_IDX[s]])
            if b > shift_end and hi > shift_end:
                over[s] += min(b, max(b, shift_end)) - max(a, shift_end)
        # Idle fills uncovered shift time.
        covered = sum(bar.values())
        idle = max(0.0, shift_end - covered)
        bar["idle"] += idle
        # Idle intervals for gaps.
        busy = sorted([(a, b) for a, b, _ in intervals])
        cur = 0.0
        gaps = []
        for a, b in busy:
            if a > cur:
                gaps.append((cur, a))
            cur = max(cur, b)
        if cur < shift_end:
            gaps.append((cur, shift_end))
        for a, b in gaps:
            if b > a:
                intervals.append([a, b, _STATE_IDX["idle"]])
        intervals.sort(key=lambda r: (r[0], r[1]))
        role = str(wmeta.get("role", wmeta.get("kind", "flex")))
        workers.append({
            "wi": wi,
            "id": str(wmeta.get("id", f"W{wi + 1:02d}")),
            "name": str(wmeta.get("name", wmeta.get("id", f"W{wi + 1:02d}"))),
            "role": role,
            "pick_capable": bool(is_pick_capable(payload, wi)),
            "bar": bar,
            "overtime": over,
            "intervals": intervals,
        })
    return {"states": list(STATES), "shift_end": shift_end,
            "typical_wi": int(typical_wi(payload)), "workers": workers}


def charged_idle_min(payload: dict, tu: dict) -> float:
    """Idle pick-capable time while orders wait for a tour (minutes)."""
    shift_end = float((tu or {}).get("shift_end",
                                    payload.get("shift_end", 510.0)))
    orders = list(payload.get("orders", []) or [])
    picks = list(payload.get("picks", []) or [])
    if not orders or not picks:
        # Still integrate: no waiting orders -> zero.
        if not orders:
            return 0.0
    oid_to_row = {}
    for i, o in enumerate(orders):
        try:
            oid_to_row[int(o[0])] = i
        except (TypeError, ValueError, IndexError):
            continue
    arrivals: list[float] = []
    for o in orders:
        try:
            arrivals.append(float(o[1]))
        except (TypeError, ValueError, IndexError):
            arrivals.append(0.0)
    tour_start = [float("inf")] * len(orders)
    for p in picks:
        try:
            t0 = float(p[1])
            rows = list(p[3])
        except (TypeError, ValueError, IndexError):
            continue
        for r in rows:
            try:
                ri = int(r)
            except (TypeError, ValueError):
                continue
            if ri in oid_to_row:
                ri = oid_to_row[ri]
            if 0 <= ri < len(orders) and t0 < tour_start[ri]:
                tour_start[ri] = t0
    wrows = (tu or {}).get("workers", []) or []
    busy_starts: list[list] = []
    busy_ends: list[list] = []
    for w in wrows:
        spans = sorted((float(a), float(b)) for a, b, s in
                       (w.get("intervals", []) or [])
                       if int(s) != _STATE_IDX["idle"])
        busy_starts.append([s[0] for s in spans])
        busy_ends.append([s[1] for s in spans])

    def _busy_at(wi: int, t: float) -> bool:
        st, en = busy_starts[wi], busy_ends[wi]
        i = bisect.bisect_right(st, t) - 1
        return i >= 0 and st[i] <= t < en[i]

    arr_sorted = sorted(arrivals)
    tst_sorted = sorted(s for s in tour_start if s != float("inf"))

    bounds = {0.0, shift_end}
    for a in arrivals:
        if 0 <= a <= shift_end:
            bounds.add(a)
    for s in tour_start:
        if 0 <= s <= shift_end:
            bounds.add(s)
    for w in wrows:
        for a, b, _s in (w.get("intervals", []) or []):
            if 0 <= a <= shift_end:
                bounds.add(float(a))
            if 0 <= b <= shift_end:
                bounds.add(float(b))
    pts = sorted(bounds)
    total = 0.0
    for a, b in zip(pts, pts[1:]):
        if b <= a:
            continue
        mid = (a + b) / 2.0
        waiting = (bisect.bisect_right(arr_sorted, mid)
                   - bisect.bisect_right(tst_sorted, mid))
        if waiting <= 0:
            continue
        idle_n = 0
        for wi, w in enumerate(wrows):
            if not w.get("pick_capable"):
                continue
            if not _busy_at(wi, mid):
                idle_n += 1
        total += min(idle_n, waiting) * (b - a)
    return float(total)
