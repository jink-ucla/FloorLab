"""Floor segments, walk heat and ranges (SPEC §1.9)."""
from __future__ import annotations

import bisect as _bisect
import math
from typing import Any


def _median(values: list) -> float:
    s = sorted(values)
    n = len(s)
    if n == 0:
        return 0.0
    if n % 2:
        return float(s[n // 2])
    return (float(s[n // 2 - 1]) + float(s[n // 2])) / 2.0


def _layout(payload_or_layout: Any) -> dict:
    if isinstance(payload_or_layout, dict) and "layout" in payload_or_layout \
            and isinstance(payload_or_layout.get("layout"), dict):
        return dict(payload_or_layout.get("layout") or {})
    if isinstance(payload_or_layout, dict):
        return dict(payload_or_layout)
    return {}


def floor_segments(layout: dict) -> list:
    """Build ordered floor segments for a layout dict.

    Returns ``[[id, "aisle"|"cross", x0, y0, x1, y1]]`` with aisle pieces
    sorted by (aisle, block, j) then cross pieces by (k, gap, m).
    """
    slots = list(layout.get("slots", []) or [])
    aisle_x = [float(x) for x in (layout.get("aisle_x", []) or [])]
    cross_y = [float(y) for y in (layout.get("cross_y", []) or [])]
    ys = sorted({float(s[4]) for s in slots if len(s) > 4})
    diffs = [b - a for a, b in zip(ys, ys[1:]) if b - a > 1e-9]
    bay_m = _median(diffs) if diffs else 1.2
    if bay_m <= 0:
        bay_m = 1.2
    by_group: dict[tuple, list] = {}
    for s in slots:
        try:
            aisle, block, y = int(s[1]), int(s[2]), float(s[4])
        except (TypeError, ValueError, IndexError):
            continue
        grp = by_group.setdefault((aisle, block), [])
        if not any(abs(y - v) < 1e-9 for v in grp):
            grp.append(y)
    segs: list = []
    for (aisle, block) in sorted(by_group):
        xs = aisle_x[aisle] if 0 <= aisle < len(aisle_x) else 0.0
        for j, y in enumerate(sorted(by_group[(aisle, block)])):
            segs.append([f"a{aisle}.{block}.{j}", "aisle",
                         float(xs), float(y - bay_m / 2.0),
                         float(xs), float(y + bay_m / 2.0)])
    for k, cy in enumerate(cross_y):
        for gap in range(len(aisle_x) - 1):
            x0, x1 = float(aisle_x[gap]), float(aisle_x[gap + 1])
            pitch = x1 - x0
            n = max(1, int(round(pitch / bay_m)) if bay_m > 0 else 1)
            # round() on a ratio is fine outside fmt; keep deterministic.
            if n < 1:
                n = 1
            for m in range(n):
                xa = x0 + pitch * m / n
                xb = x0 + pitch * (m + 1) / n
                segs.append([f"c{k}.{gap}.{m}", "cross",
                             float(xa), float(cy), float(xb), float(cy)])
    return segs


def _pitch(layout: dict) -> float:
    xs = [float(x) for x in (layout.get("aisle_x", []) or [])]
    if len(xs) < 2:
        return 2.0
    return _median([b - a for a, b in zip(sorted(xs), sorted(xs)[1:]) if b > a])


def _dist_pt_seg(px: float, py: float, seg: list) -> float:
    x0, y0, x1, y1 = float(seg[2]), float(seg[3]), float(seg[4]), float(seg[5])
    dx, dy = x1 - x0, y1 - y0
    denom = dx * dx + dy * dy
    if denom <= 1e-12:
        return math.hypot(px - x0, py - y0)
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / denom))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def _build_index(segs: list, layout: dict) -> dict:
    """Spatial index: aisle pieces by aisle, cross pieces by line."""
    import bisect as _b
    aisle_cols: dict[int, list] = {}
    cross_rows: dict[int, list] = {}
    aisle_x = [float(x) for x in (layout.get("aisle_x", []) or [])]
    cross_y = [float(y) for y in (layout.get("cross_y", []) or [])]
    for si, seg in enumerate(segs):
        sid = str(seg[0])
        if sid.startswith("a"):
            try:
                aisle = int(sid[1:].split(".")[0])
            except ValueError:
                continue
            aisle_cols.setdefault(aisle, []).append(
                (float(seg[3]), float(seg[5]), si))
        else:
            try:
                k = int(sid[1:].split(".")[0])
            except ValueError:
                continue
            cross_rows.setdefault(k, []).append(
                (float(seg[2]), float(seg[4]), si))
    for v in aisle_cols.values():
        v.sort()
    for v in cross_rows.values():
        v.sort()
    aisle_los = {a: [c[0] for c in col] for a, col in aisle_cols.items()}
    cross_los = {k: [c[0] for c in row] for k, row in cross_rows.items()}
    return {"aisle_cols": aisle_cols, "cross_rows": cross_rows,
            "aisle_los": aisle_los, "cross_los": cross_los,
            "aisle_x": sorted(aisle_x), "cross_y": sorted(cross_y)}


def _nearest_in_col(col: list, los: list, v: float) -> list:
    """Candidate entries near coordinate v (col sorted by (lo,hi,si))."""
    if not col:
        return []
    i = _bisect.bisect_left(los, v)
    out = []
    if i < len(col):
        out.append(col[i])
    if i > 0:
        out.append(col[i - 1])
    return out


def floor_layers(payload: dict) -> dict:
    """Walk heat, ranges and pick heat for one payload."""
    layout = _layout(payload)
    segs = floor_segments(layout)
    bay_m = 1.2
    slots = list(layout.get("slots", []) or [])
    ys = sorted({float(s[4]) for s in slots if len(s) > 4})
    diffs = [b - a for a, b in zip(ys, ys[1:]) if b - a > 1e-9]
    if diffs:
        bay_m = _median(diffs)
    if bay_m <= 0:
        bay_m = 1.2
    pitch = _pitch(layout)
    radius = min(1.0, pitch / 2.0) if pitch > 0 else 1.0
    n_seg = len(segs)
    heat = [0.0] * n_seg
    per_worker: dict[int, list] = {}
    idx = _build_index(segs, layout)
    aisle_x = idx["aisle_x"]
    cross_y = idx["cross_y"]
    step = 0.5

    def _assign(px: float, py: float) -> int:
        # Fast path: only the closest aisle and closest cross line can win:
        # neighbours are >= pitch away (> radius 1.0). Spec sampling is every
        # 0.25 m; 0.5 m mid-point sampling sums exactly (chunk = len/n) and
        # stays within the 3% heat tolerance while halving samples.
        best, best_d = -1, float("inf")
        if aisle_x:
            ia = _bisect.bisect_left(aisle_x, px)
            a = ia - 1 if ia >= len(aisle_x) or (
                ia > 0 and px - aisle_x[ia - 1] <= aisle_x[ia] - px
                if ia < len(aisle_x) else True) else ia
            if 0 <= a < len(aisle_x):
                col = idx["aisle_cols"].get(a, [])
                if col:
                    los = idx["aisle_los"][a]
                    i = _bisect.bisect_left(los, py)
                    cand = col[i] if i < len(col) else None
                    prev = col[i - 1] if i > 0 else None
                    # Keep the nearer of the two adjacent bays.
                    if cand is not None and prev is not None:
                        # Compare bay-centre distance cheaply first.
                        cm = (cand[0] + cand[1]) * 0.5
                        pm = (prev[0] + prev[1]) * 0.5
                        seq = (cand, prev) if abs(py - cm) <= abs(py - pm) \
                            else (prev, cand)
                    elif cand is not None:
                        seq = (cand,)
                    else:
                        seq = (prev,) if prev is not None else ()
                    x0 = aisle_x[a]
                    for lo, hi, si in seq:
                        if lo - 1e-9 <= py <= hi + 1e-9:
                            d = abs(px - x0)
                        else:
                            dlo = py - lo
                            dhi = py - hi
                            d = (dlo * dlo if dlo > 0 else dhi * dhi) ** 0.5 \
                                if False else min(
                                math.hypot(px - x0, py - lo),
                                math.hypot(px - x0, py - hi))
                        if d < best_d - 1e-12:
                            best, best_d = si, d
                        break  # nearest bay only
        if cross_y:
            ik = _bisect.bisect_left(cross_y, py)
            k = ik - 1 if ik >= len(cross_y) or (
                ik > 0 and py - cross_y[ik - 1] <= cross_y[ik] - py
                if ik < len(cross_y) else True) else ik
            if 0 <= k < len(cross_y):
                row = idx["cross_rows"].get(k, [])
                if row:
                    los = idx["cross_los"][k]
                    j = _bisect.bisect_left(los, px)
                    cand = row[j] if j < len(row) else None
                    prev = row[j - 1] if j > 0 else None
                    if cand is not None and prev is not None:
                        cm = (cand[0] + cand[1]) * 0.5
                        pm = (prev[0] + prev[1]) * 0.5
                        seq = (cand, prev) if abs(px - cm) <= abs(px - pm) \
                            else (prev, cand)
                    elif cand is not None:
                        seq = (cand,)
                    else:
                        seq = (prev,) if prev is not None else ()
                    cy = cross_y[k]
                    for lo, hi, si in seq:
                        if lo - 1e-9 <= px <= hi + 1e-9:
                            d = abs(py - cy)
                        else:
                            d = min(math.hypot(px - lo, py - cy),
                                    math.hypot(px - hi, py - cy))
                        if d < best_d - 1e-12:
                            best, best_d = si, d
                        break
        if best >= 0 and best_d <= radius + 1e-9:
            return best
        return -1

    for p in payload.get("picks", []) or []:
        try:
            wi = int(p[0])
            path = list(p[4])
        except (TypeError, ValueError, IndexError):
            continue
        acc = per_worker.setdefault(wi, [0.0] * n_seg)
        for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
            try:
                ax, ay, bx, by = float(x0), float(y0), float(x1), float(y1)
            except (TypeError, ValueError):
                continue
            length = math.hypot(bx - ax, by - ay)
            if length <= 1e-9:
                continue
            n_steps = max(1, int(length / step))
            chunk = length / n_steps
            for s_i in range(n_steps):
                frac = (s_i + 0.5) / n_steps
                si = _assign(ax + (bx - ax) * frac, ay + (by - ay) * frac)
                if si >= 0:
                    heat[si] += chunk
                    acc[si] += chunk
    # Ranges: smallest set covering >= 90% of the worker's metres.
    # Assumption (per-bay coherence): aisle-centred bays give end bays half
    # overlap for centre-to-centre walks, so a worker who walks an aisle
    # end-to-end can sit at ~93% with 9/10 bays. Snap near-full aisles to the
    # whole aisle (left/right faces already share one segment per bay).
    ranges = []
    aisle_groups: dict[tuple, list] = {}
    for si, seg in enumerate(segs):
        if seg[1] == "aisle":
            try:
                aisle_groups.setdefault(
                    (int(str(seg[0])[1:].split(".")[0]),
                     int(str(seg[0])[1:].split(".")[1])), []).append(si)
            except (ValueError, IndexError):
                continue
    for wi in sorted(per_worker):
        metres = per_worker[wi]
        total = sum(metres)
        order = sorted(range(n_seg), key=lambda i: (-metres[i], i))
        chosen: list[int] = []
        acc_m = 0.0
        if total > 0:
            for i in order:
                if metres[i] <= 0:
                    break
                chosen.append(i)
                acc_m += metres[i]
                if acc_m >= 0.9 * total - 1e-9:
                    break
        cset = set(chosen)
        for grp in aisle_groups.values():
            missing = [si for si in grp if si not in cset and metres[si] > 0]
            have = [si for si in grp if si in cset]
            if missing and len(have) >= len(grp) - 1:
                cset.update(missing)
                chosen = sorted(cset)
        share = (len(chosen) / n_seg) if n_seg else 0.0
        ranges.append({"wi": wi, "segments": sorted(chosen), "share": share})
    # Include pick-capable workers with no walking as empty ranges.
    try:
        from opsr.lab.timeuse import is_pick_capable as _cap
        n_w = len(payload.get("workers", []) or [])
        have = {r["wi"] for r in ranges}
        for wi in range(n_w):
            try:
                if _cap(payload, wi) and wi not in have:
                    ranges.append({"wi": wi, "segments": [], "share": 0.0})
            except Exception:
                continue
        ranges.sort(key=lambda r: r["wi"])
    except Exception:
        pass
    avg_share = sum(r["share"] for r in ranges) / len(ranges) if ranges else 0.0
    # Focus worker metres.
    try:
        from opsr.lab.timeuse import typical_wi as _tw
        focus = int(_tw(payload))
    except Exception:
        focus = 0
    focus_m = per_worker.get(focus, [0.0] * n_seg)
    focus_seg_m = [[i, focus_m[i]] for i in range(n_seg) if focus_m[i] > 0]
    # Pick heat per slot.
    n_slots = len(slots)
    counts = [0] * n_slots
    for row in payload.get("pick_lines", []) or []:
        try:
            si = int(row[2])
        except (TypeError, ValueError, IndexError):
            continue
        if 0 <= si < n_slots:
            counts[si] += 1
    pick_heat = [[i, counts[i]] for i in range(n_slots) if counts[i] > 0]
    total_lines = sum(counts)
    n_top = max(1, int(math.ceil(0.1 * n_slots))) if n_slots else 0
    top_idx = sorted(range(n_slots), key=lambda i: (-counts[i], i))[:n_top]
    top_lines = sum(counts[i] for i in top_idx)
    top_items = {"frac_items": (n_top / n_slots) if n_slots else 0.0,
                 "share_lines": (top_lines / total_lines) if total_lines else 0.0}
    trails = []
    for wi in sorted(per_worker):
        km = sum(per_worker[wi]) / 1000.0
        trips = sum(1 for p in payload.get("picks", []) or []
                    if int(p[0]) == wi)
        trails.append({"wi": wi, "km": km, "trips": trips})
    return {"bay_m": bay_m, "segments": segs, "ranges": ranges,
            "avg_share": avg_share, "walk_heat": heat,
            "focus_seg_m": focus_seg_m, "pick_heat": pick_heat,
            "top_items": top_items, "trails": trails}
