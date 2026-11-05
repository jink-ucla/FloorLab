"""View model opsr-views-1 (SPEC §1.9)."""
from __future__ import annotations

import math
from typing import Any


def typical_worker(payload: dict) -> int:
    """Focus worker index (shared §1.9 rule)."""
    from opsr.lab.timeuse import typical_wi as _tw
    return int(_tw(payload))


def odometer_at(payload: dict, wi: int | None, t: float) -> float:
    """Metres walked on pick paths up to time t (one worker or all)."""
    total = 0.0
    for p in payload.get("picks", []) or []:
        try:
            w = int(p[0])
            path = list(p[4])
        except (TypeError, ValueError, IndexError):
            continue
        if wi is not None and w != wi:
            continue
        for (a, x0, y0), (b, x1, y1) in zip(path, path[1:]):
            try:
                a, b = float(a), float(b)
                ax, ay, bx, by = float(x0), float(y0), float(x1), float(y1)
            except (TypeError, ValueError):
                continue
            if a >= t:
                break
            seg_len = math.hypot(bx - ax, by - ay)
            if b <= t:
                total += seg_len
            else:
                frac = (t - a) / (b - a) if b > a else 0.0
                total += seg_len * max(0.0, min(1.0, frac))
                break
    return total


def trips_at(payload: dict, wi: int | None, t: float) -> int:
    """Tours started at or before t (one worker or all)."""
    n = 0
    for p in payload.get("picks", []) or []:
        try:
            w = int(p[0])
            t0 = float(p[1])
        except (TypeError, ValueError, IndexError):
            continue
        if wi is not None and w != wi:
            continue
        if t0 <= t:
            n += 1
    return n


def end_of_day_counters(payload: dict | None, end_t: float | None):
    """Trips and walked km at the end of the shown day, by the rules of story_floor.js sideCounters.

    A tour counts as a trip when it started by ``end_t`` (the views' end_min); a tour that
    ended by then adds its whole path, a running one adds the path segments whose time is
    not after ``end_t``. Returns (trips, km) or None when the payload has no tours.
    """
    if not isinstance(payload, dict) or end_t is None:
        return None
    picks = payload.get("picks")
    if not isinstance(picks, list):
        return None
    trips = 0
    km = 0.0
    try:
        for pk in picks:
            t0, t1 = float(pk[1]), float(pk[2])
            path = pk[4] if len(pk) > 4 and pk[4] else []
            if t1 <= end_t + 1e-9:
                last = len(path)
            elif t0 <= end_t:
                last = len(path)
                for j in range(1, len(path)):
                    if path[j][0] > end_t:
                        last = j
                        break
            else:
                continue
            trips += 1
            for j in range(1, last):
                dx = path[j][1] - path[j - 1][1]
                dy = path[j][2] - path[j - 1][2]
                km += math.sqrt(dx * dx + dy * dy) / 1000.0
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    return trips, km


def refresh_end_of_day(model: dict, cur: dict | None, new: dict | None = None) -> dict:
    """Put the shown day's trips and km into a views model, counted to its end (``end_min``).

    The spaghetti numbers (km, km change, trips), the spaghetti labels and the km and trips
    sentences quote the same end-of-day figures as the bundle numbers and Compare's tiles, so no
    screen shows the whole run's 165 trips next to 150. The km change is the difference of the two
    km figures as shown (one decimal). A model whose payloads have no tours is left as it is.
    Works on a model built earlier too (the story bundle calls it on the views it embeds).
    """
    from opsr.lab import fmt as _fmt
    from opsr.lab import sentences as _se
    if not isinstance(model, dict) or not isinstance(model.get("numbers"), dict):
        return model
    try:
        end_t = float(model.get("end_min"))
    except (TypeError, ValueError):
        return model
    eod_cur = end_of_day_counters(cur, end_t)
    if eod_cur is None:
        return model
    eod_new = end_of_day_counters(new, end_t) if new is not None else None
    has_new = new is not None and eod_new is not None
    trips_cur, km_cur = float(eod_cur[0]), float(eod_cur[1])
    trips_new = float(eod_new[0]) if has_new else 0.0
    km_new = float(eod_new[1]) if has_new else 0.0
    delta = (round(_fmt.round_half_away(km_new, 1) - _fmt.round_half_away(km_cur, 1), 1)
             if has_new else 0.0)
    nums = model["numbers"]

    def _set(key: str, value: float, fmt_unit: str) -> None:
        old = nums.get(key)
        if not isinstance(old, dict):
            return
        entry = dict(old)
        entry["value"] = float(value)
        entry["text"] = _fmt.fmt_number(value, fmt_unit)
        # the shown day is one day: it never reads as "11.0 to 11.0 km over 10 days" (the test days
        # have their own table with their own range), so the views draw no range under it
        entry["lo"] = entry["hi"] = float(value)
        entry["n_days"] = 1
        entry["range_text"] = "one day only"
        nums[key] = entry

    _set("spaghetti.km_cur", km_cur, "km")
    _set("spaghetti.km_new", km_new, "km")
    _set("spaghetti.km_delta", delta, "km")
    _set("spaghetti.trips_cur", trips_cur, "count")
    _set("spaghetti.trips_new", trips_new, "count")
    try:
        labels = model["views"]["spaghetti"]["labels"]
        for lab in labels:
            if not isinstance(lab, dict):
                continue
            if lab.get("slot") == "scene" and str(lab.get("text", "")).startswith("crew walked "):
                lab["text"] = f"crew walked {nums['spaghetti.km_cur']['text']} km"
                lab["range_text"] = nums["spaghetti.km_cur"]["range_text"]
            elif lab.get("slot") == "panel" and str(lab.get("text", "")).endswith(" trips"):
                lab["text"] = f"{nums['spaghetti.trips_cur']['text']} trips"
                lab["range_text"] = nums["spaghetti.trips_cur"]["range_text"]
    except (KeyError, TypeError):
        pass
    # a range whose two ends are the same figure (a number the test days do not carry, e.g. "4.0 to 4.0 h
    # over 10 days") is no range: the shown day is one day, so the views draw none
    gone: dict = {}
    for key, entry in nums.items():
        if not isinstance(entry, dict) or not entry.get("range_text") or entry.get("range_text") == "one day only":
            continue
        try:
            same = abs(float(entry["hi"]) - float(entry["lo"])) < 1e-9
        except (KeyError, TypeError, ValueError):
            continue
        if same:
            gone[entry["range_text"]] = "one day only"
            entry["range_text"] = "one day only"
            entry["n_days"] = 1
    if gone:
        try:
            for view in model["views"].values():
                for lab in (view.get("labels") or []) if isinstance(view, dict) else []:
                    if isinstance(lab, dict) and lab.get("range_text") in gone:
                        lab["range_text"] = "one day only"
        except (KeyError, TypeError, AttributeError):
            pass
    sents = model.get("sentences")
    if isinstance(sents, list):
        for s in sents:
            if not isinstance(s, dict):
                continue
            if s.get("id") == "km":
                km_shown = _fmt.round_half_away(km_cur, 1)  # the figure as shown, one decimal
                s["slots"] = {"km": km_shown}
                s["text"] = _se.render("km", {"km": km_shown})
            elif s.get("id") == "trips":
                slots = {"cur": int(trips_cur), "new": int(trips_new) if has_new else int(trips_cur)}
                s["slots"] = slots
                s["text"] = _se.render("trips", dict(slots))
    return model


def fairness(cur: dict, new: dict | None = None) -> dict:
    """Compare orders / people / speed between two payloads."""
    def _okey(p: dict) -> list:
        out = []
        for o in p.get("orders", []) or []:
            try:
                out.append([int(o[0]), float(o[1]), int(o[3])])
            except (TypeError, ValueError, IndexError):
                continue
        return sorted(out)

    def _wkey(p: dict) -> list:
        out = []
        for w in p.get("workers", []) or []:
            try:
                spd = round(float(w.get("speed", 1.0)), 6)
            except (TypeError, ValueError):
                spd = 1.0
            skills = w.get("skills", {}) or {}
            try:
                sk = sorted((str(k), float(v)) for k, v in skills.items())
            except (TypeError, ValueError):
                sk = []
            out.append([str(w.get("id", "")), spd, sk])
        return out

    def _tkey(p: dict) -> list:
        t = p.get("timing", {}) or {}
        try:
            return sorted((str(k), float(v)) for k, v in t.items())
        except (TypeError, ValueError):
            return []
    same_o = True if new is None else (_okey(cur) == _okey(new))
    same_p = True if new is None else (_wkey(cur) == _wkey(new))
    same_s = True if new is None else (_tkey(cur) == _tkey(new))
    ok = bool(same_o and same_p and same_s)
    chips = [
        {"id": "orders", "ok": bool(same_o),
         "text": ("same orders ✓" if same_o else "same orders ✗")},
        {"id": "people", "ok": bool(same_p),
         "text": ("same people ✓" if same_p else "same people ✗")},
        {"id": "speed", "ok": bool(same_s),
         "text": ("same speed ✓" if same_s else "same speed ✗")},
    ]
    detail = {"n_orders": len(_okey(cur)),
              "n_workers": len(_wkey(cur)),
              "timing": {k: v for k, v in _tkey(cur)}}
    if new is not None:
        detail["n_orders_new"] = len(_okey(new))
        detail["n_workers_new"] = len(_wkey(new))
    return {"ok": ok, "chips": chips, "detail": detail}


def _oid_row(orders: list) -> dict:
    m = {}
    for i, o in enumerate(orders):
        try:
            m[int(o[0])] = i
        except (TypeError, ValueError, IndexError):
            continue
    return m


def _tour_metres(path: list) -> float:
    total = 0.0
    for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
        try:
            total += math.hypot(float(x1) - float(x0), float(y1) - float(y0))
        except (TypeError, ValueError):
            continue
    return total


def _lines_on_tour(payload: dict, wi: int, t0: float, t1: float) -> int:
    n = 0
    for row in payload.get("pick_lines", []) or []:
        try:
            t, w = float(row[0]), int(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        if w == wi and t0 - 1e-9 <= t <= t1 + 1e-9:
            n += 1
    return n


def same_order(cur: dict, new: dict | None) -> dict | None:
    """Order shared by both ways for the follow scene (or None)."""
    if new is None:
        return None
    co = _oid_row(cur.get("orders", []) or [])
    no = _oid_row(new.get("orders", []) or [])
    cur_oids: dict[int, list] = {}
    for p in cur.get("picks", []) or []:
        try:
            rows = list(p[3])
        except (TypeError, IndexError):
            continue
        for r in rows:
            try:
                oid = int(r)
            except (TypeError, ValueError):
                continue
            if oid in co:
                cur_oids.setdefault(co[oid], []).append(p)
    new_oids: dict[int, list] = {}
    for p in new.get("picks", []) or []:
        try:
            rows = list(p[3])
        except (TypeError, IndexError):
            continue
        for r in rows:
            try:
                oid = int(r)
            except (TypeError, ValueError):
                continue
            if oid in no:
                new_oids.setdefault(no[oid], []).append(p)
    # Match by order id value rather than row position.
    cur_by_oid: dict[int, Any] = {}
    for i, o in enumerate(cur.get("orders", []) or []):
        try:
            cur_by_oid[int(o[0])] = i
        except (TypeError, ValueError, IndexError):
            continue
    for i, o in enumerate(new.get("orders", []) or []):
        try:
            oid = int(o[0])
        except (TypeError, ValueError, IndexError):
            continue
        if oid in cur_by_oid:
            return {"order": oid, "cur_row": cur_by_oid[oid], "new_row": i}
    return None


def compare_day(cur_score: dict, new_score: dict) -> dict:
    """Win / never-worse summary for two DayScores."""
    from opsr.lab.score import day_win as _win
    from opsr.lab.score import never_worse as _nw
    return {"win": bool(_win(cur_score, new_score)),
            "breaches": list(_nw(cur_score, new_score))}


def _way(payload: dict, label: str, layers: dict, tu: dict,
         score: dict) -> dict:
    workers_meta = list(payload.get("workers", []) or [])
    walk_m = {}
    trips: dict[int, int] = {}
    for p in payload.get("picks", []) or []:
        try:
            wi = int(p[0])
        except (TypeError, ValueError, IndexError):
            continue
        walk_m[wi] = walk_m.get(wi, 0.0) + _tour_metres(list(p[4]))
        trips[wi] = trips.get(wi, 0) + 1
    rmap = {r["wi"]: r for r in layers.get("ranges", [])}
    heat = list(layers.get("walk_heat", []) or [])
    n_slots = len((payload.get("layout", {}) or {}).get("slots", []) or [])
    shelf = [0] * n_slots
    for row in layers.get("pick_heat", []) or []:
        try:
            shelf[int(row[0])] = int(row[1])
        except (TypeError, ValueError, IndexError):
            continue
    wrows = []
    for wi, wmeta in enumerate(workers_meta):
        wmeta = wmeta or {}
        trow = next((w for w in tu.get("workers", []) if w.get("wi") == wi),
                    None)
        r = rmap.get(wi, {"segments": [], "share": 0.0})
        ov = (trow or {}).get("overtime", {}) or {}
        wrows.append({
            "name": str(wmeta.get("name", wmeta.get("id", f"W{wi + 1:02d}"))),
            "walk_m": float(walk_m.get(wi, 0.0)),
            "trips": int(trips.get(wi, 0)),
            "range_share": float(r.get("share", 0.0)),
            "range_segs": list(r.get("segments", [])),
            "bar": {k: float(v) for k, v in ((trow or {}).get("bar", {}) or {}).items()},
            "overtime_min": float(sum(float(v) for v in ov.values())),
        })
    focus = int(tu.get("typical_wi", 0))
    frow = next((w for w in tu.get("workers", []) if w.get("wi") == focus),
                {"intervals": []})
    # Day truck freeze: truck with the most due orders handled by callers;
    # here keep crew-level counts only.
    freeze = {"truck": "", "cutoff": 0.0,
              "due": int(score.get("n_orders_due", 0)),
              "on_truck": int(score.get("on_truck", 0)),
              "left": int(score.get("left_behind", 0))}
    return {"label": label, "score": score, "workers": wrows,
            "focus_states": [[float(a), float(b), int(c)]
                             for a, b, c in (frow.get("intervals", []) or [])],
            "focus_seg_m": [[int(a), float(b)] for a, b in
                             (layers.get("focus_seg_m", []) or [])],
            "heat_m": [float(v) for v in heat],
            "shelf_picks": [int(v) for v in shelf],
            "freeze": freeze}


def _day_truck(payload: dict, extras: dict | None) -> tuple:
    trucks = list(payload.get("trucks", []) or [])
    if extras and extras.get("truck") is not None:
        tid = str(extras.get("truck"))
        for i, t in enumerate(trucks):
            if str((t or {}).get("id", "")) == tid:
                try:
                    return tid, float(t.get("departs", 0.0)), i
                except (TypeError, ValueError):
                    return tid, 0.0, i
        return tid, 0.0, -1
    orders = list(payload.get("orders", []) or [])
    counts: dict[int, int] = {}
    for o in orders:
        try:
            ti = int(o[3])
        except (TypeError, ValueError, IndexError):
            continue
        if ti >= 0:
            counts[ti] = counts.get(ti, 0) + 1
    if not counts:
        if trucks:
            t = trucks[-1] or {}
            try:
                return str(t.get("id", "")), float(t.get("departs", 0.0)), len(trucks) - 1
            except (TypeError, ValueError):
                return str(t.get("id", "")), 0.0, len(trucks) - 1
        return "", 0.0, -1
    best = max(counts.values())
    ti = max(t for t, c in counts.items() if c == best)
    if 0 <= ti < len(trucks):
        t = trucks[ti] or {}
        try:
            return str(t.get("id", "")), float(t.get("departs", 0.0)), ti
        except (TypeError, ValueError):
            return str(t.get("id", "")), 0.0, ti
    return "", 0.0, ti


def _follow(payload_cur: dict, payload_new: dict | None) -> dict:
    from opsr.lab.timeuse import typical_wi as _tw
    focus = int(_tw(payload_cur))
    cands = []
    for idx, p in enumerate(payload_cur.get("picks", []) or []):
        try:
            wi, t0, t1 = int(p[0]), float(p[1]), float(p[2])
            rows = list(p[3])
        except (TypeError, ValueError, IndexError):
            continue
        if wi != focus or len(rows) != 1:
            continue
        dur = t1 - t0
        try:
            oid = int(rows[0])
        except (TypeError, ValueError):
            continue
        lines = _lines_on_tour(payload_cur, wi, t0, t1)
        cands.append({"idx": idx, "t0": t0, "t1": t1, "dur": dur,
                      "oid": oid, "lines": lines,
                      "metres": _tour_metres(list(p[4]))})
    short = [c for c in cands if c["dur"] <= 12.0]
    pool = short if short else cands
    chosen = None
    if pool:
        if short:
            med_lines = sorted(c["lines"] for c in short)[len(short) // 2]
            # Prefer orders also riding a short tour under NEW WAY.
            new_oids_short = set()
            if payload_new is not None:
                for p in payload_new.get("picks", []) or []:
                    try:
                        t0, t1 = float(p[1]), float(p[2])
                        rows = list(p[3])
                    except (TypeError, ValueError, IndexError):
                        continue
                    if t1 - t0 <= 12.0:
                        for r in rows:
                            try:
                                new_oids_short.add(int(r))
                            except (TypeError, ValueError):
                                continue
            pref = [c for c in short if c["oid"] in new_oids_short]
            cand_pool = pref if pref else short
            med = sorted(c["lines"] for c in cand_pool)[len(cand_pool) // 2]
            chosen = sorted(cand_pool,
                            key=lambda c: (abs(c["lines"] - med), c["t0"]))[0]
        else:
            chosen = sorted(pool, key=lambda c: (c["dur"], c["t0"]))[0]
    if chosen is None:
        return {"worker": focus, "worker_new": focus, "order_row": -1,
                "n_items": 0, "tour_cur": -1, "t0": 0.0, "t1": 0.0,
                "rate": 30, "tour_new": -1, "t0_new": 0.0, "t1_new": 0.0,
                "rate_new": 30, "k_new": 0, "labels": []}
    rate = 30 if chosen["dur"] <= 12.0 else 60
    # NEW WAY tour carrying the same order.
    tour_new, t0n, t1n, kn, wn = -1, 0.0, 0.0, 0, focus
    if payload_new is not None:
        opts = []
        for idx, p in enumerate(payload_new.get("picks", []) or []):
            try:
                wi, t0, t1 = int(p[0]), float(p[1]), float(p[2])
                rows = list(p[3])
            except (TypeError, ValueError, IndexError):
                continue
            oids = []
            for r in rows:
                try:
                    oids.append(int(r))
                except (TypeError, ValueError):
                    continue
            if chosen["oid"] in oids:
                opts.append({"idx": idx, "wi": wi, "t0": t0, "t1": t1,
                             "dur": t1 - t0, "k": len(rows),
                             "metres": _tour_metres(list(p[4]))})
        if opts:
            shorts = [o for o in opts if o["dur"] <= 12.0]
            pick = sorted(shorts or opts, key=lambda o: (o["dur"], o["t0"]))[0]
            tour_new, t0n, t1n, kn, wn = (pick["idx"], pick["t0"],
                                          pick["t1"], pick["k"], pick["wi"])
    rate_new = 30 if (t1n - t0n) <= 12.0 else 60
    return {"worker": focus, "worker_new": int(wn),
            "order_row": int(chosen["oid"]), "n_items": int(chosen["lines"]),
            "tour_cur": int(chosen["idx"]), "t0": float(chosen["t0"]),
            "t1": float(chosen["t1"]), "rate": int(rate),
            "tour_new": int(tour_new), "t0_new": float(t0n),
            "t1_new": float(t1n), "rate_new": int(rate_new),
            "k_new": int(kn), "labels": []}


def _moved_skus(cur: dict, new: dict | None) -> tuple:
    if new is None:
        return [], []
    cb = cur.get("bin_skus")
    nb = new.get("bin_skus")
    if cb is None or nb is None:
        return [], []
    try:
        cn = [set(b) for b in cb]
        nn = [set(b) for b in nb]
    except TypeError:
        return [], []
    moved: set = set()
    for a, b in zip(cn, nn):
        moved |= (a ^ b)
    return sorted(moved), []


def build_views(cur: dict, new: dict | None = None, *,
                days: list | None = None, extras: dict | None = None,
                lang: str = "en") -> dict:
    """Build the opsr-views-1 model for one (or two) payloads."""
    from opsr.lab import floormap as _fm
    from opsr.lab import timeuse as _tu
    from opsr.lab import score as _sc
    from opsr.lab import sentences as _se
    from opsr.lab import fmt as _fmt

    extras = dict(extras or {})
    cur_layers = _fm.floor_layers(cur)
    new_layers = _fm.floor_layers(new) if new is not None else None
    cur_tu = _tu.time_use(cur)
    new_tu = _tu.time_use(new) if new is not None else None
    cur_score = _sc.day_score(cur, _tu=cur_tu, _layers=cur_layers)
    new_score = (_sc.day_score(new, _tu=new_tu, _layers=new_layers)
                 if new is not None else None)

    shift_end = float(cur.get("shift_end", 510.0))
    horizon = float(cur.get("horizon", 570))
    try:
        last_dep = max(float(t.get("departs", 0.0))
                       for t in (cur.get("trucks", []) or []))
    except ValueError:
        last_dep = 0.0
    end_min = min(last_dep + 20.0, horizon)
    try:
        end_time = float(cur.get("end_time", horizon))
    except (TypeError, ValueError):
        end_time = horizon

    names = [str((w or {}).get("name", (w or {}).get("id", "")))
             for w in (cur.get("workers", []) or [])]
    focus = int(cur_tu.get("typical_wi", 0))
    fname = names[focus] if 0 <= focus < len(names) else ""
    day_ref = str(cur_score.get("day", ""))
    day_label = str(cur_score.get("label", ""))

    cur_way = _way(cur, str(cur.get("label", "current")),
                   cur_layers, cur_tu, cur_score)
    new_way = (_way(new, str(new.get("label", "new")), new_layers,
                    new_tu, new_score) if new is not None else None)
    # Day-truck freeze with counts.
    truck_id, cutoff, _ti = _day_truck(cur, extras)
    cur_way["freeze"]["truck"] = truck_id
    cur_way["freeze"]["cutoff"] = cutoff
    if new_way is not None:
        new_way["freeze"]["truck"] = truck_id
        new_way["freeze"]["cutoff"] = cutoff

    heat_max = max(cur_way["heat_m"]) if cur_way["heat_m"] else 0.0
    fmax = 0.0
    for _a, b in cur_way["focus_seg_m"]:
        fmax = max(fmax, float(b))
    smax = max(cur_way["shelf_picks"]) if cur_way["shelf_picks"] else 0
    if new_way is not None:
        if new_way["heat_m"]:
            heat_max = max(heat_max, max(new_way["heat_m"]))
        for _a, b in new_way["focus_seg_m"]:
            fmax = max(fmax, float(b))
        if new_way["shelf_picks"]:
            smax = max(smax, max(new_way["shelf_picks"]))

    # Arrows: moved SKUs grouped by rack-group pair (12 largest).
    arrows: list = []
    moved, _ = _moved_skus(cur, new)
    moved_set = set(moved)
    if moved_set:
        try:
            from collections import Counter as _C
            slots = (cur.get("layout", {}) or {}).get("slots", []) or []
            def _grp(si: int) -> str:
                try:
                    return f"{slots[si][1]}.{slots[si][2]}"
                except (TypeError, IndexError):
                    return "?"
            nslots = (cur.get("layout", {}) or {}).get("slots", []) or []
            # Map sku identity unknown in anim-1; group by slot pair of
            # first differing bins.
            pairs = _C()
            nb = len(cur.get("bin_skus", []) or [])
            for bi in range(min(nb, len(new.get("bin_skus", []) or []))):
                a, b = set(cur["bin_skus"][bi]), set(new["bin_skus"][bi])
                if a != b:
                    pairs[(_grp(bi), _grp(bi))] += len(a ^ b)
            arrows = [[[0.0, 0.0, 1.0, 1.0, n] for (_g0, _g1), n in
                       pairs.most_common(12)]]
            arrows = arrows[0]
        except Exception:
            arrows = []
    zones: list = []

    # Numbers with day ranges.
    pairs_days: list = list(days or [])
    numbers: dict = {}

    def _range(key: str, cur_v: float, new_v: float | None) -> tuple:
        vals = [cur_v] + ([new_v] if new_v is not None else [])
        for d in pairs_days:
            try:
                vals.append(float(d["cur"].get(key, cur_v)))
                if "new" in d and d["new"] is not None:
                    vals.append(float(d["new"].get(key, cur_v)))
            except (TypeError, ValueError, AttributeError):
                continue
        return min(vals), max(vals), len(pairs_days) * 2 if pairs_days else 1

    def _put(key: str, value: float, unit: str) -> None:
        lo, hi, n = _range(key, float(value), None)
        # Counts name the thing (§1.14): never render the word "count".
        noun = unit
        fmt_unit = unit
        if unit == "count":
            noun = {"spaghetti.trips_cur": "trips",
                    "spaghetti.trips_new": "trips"}.get(key, "orders")
            fmt_unit = "count"
        # ends that read the same are no range (keys the test days do not carry): say "one day only"
        if pairs_days and _fmt.fmt_number(lo, fmt_unit) != _fmt.fmt_number(hi, fmt_unit):
            rtext = f" ({_fmt.fmt_number(lo, fmt_unit)} to " \
                f"{_fmt.fmt_number(hi, fmt_unit)} {noun} over {n} days)"
        else:
            rtext = "one day only"
        numbers[key] = {"value": float(value), "unit": noun,
                        "text": _fmt.fmt_number(value, fmt_unit),
                        "lo": float(lo), "hi": float(hi),
                        "n_days": int(n), "range_text": rtext}

    _put("spaghetti.km_cur", cur_score.get("walking_km", 0.0), "km")
    _put("spaghetti.km_new",
         (new_score.get("walking_km", 0.0) if new_score else 0.0), "km")
    _put("spaghetti.km_delta",
         ((new_score.get("walking_km", 0.0) - cur_score.get("walking_km", 0.0))
          if new_score else 0.0), "km")
    _put("spaghetti.trips_cur", float(cur_score.get("trips", 0)), "count")
    _put("spaghetti.trips_new",
         float(new_score.get("trips", 0)) if new_score else 0.0, "count")
    fol = _follow(cur, new)
    order_m_cur = (fol_order_m(cur, fol) if fol["tour_cur"] >= 0 else 0.0)
    order_m_new = 0.0
    if new is not None and fol["tour_new"] >= 0:
        order_m_new = _tour_new_m(new, fol)
    _put("follow.order_m_cur", order_m_cur, "m")
    _put("follow.order_m_new", order_m_new, "m")
    _put("daybars.walk_h_cur", cur_score.get("walk_h_per_picker", 0.0), "h")
    _put("daybars.walk_h_new",
         (new_score.get("walk_h_per_picker", 0.0) if new_score else 0.0), "h")
    _put("daybars.pick_h_cur", cur_score.get("pick_hours", 0.0), "h")
    _put("daybars.pick_h_new",
         (new_score.get("pick_hours", 0.0) if new_score else 0.0), "h")
    _put("floormap.area_pct_cur", cur_score.get("avg_share", 0.0), "pct")
    _put("floormap.area_pct_new",
         (new_score.get("avg_share", 0.0) if new_score else 0.0), "pct")
    _put("floormap.items_frac",
         cur_layers.get("top_items", {}).get("frac_items", 0.0), "pct")
    _put("floormap.lines_share",
         cur_layers.get("top_items", {}).get("share_lines", 0.0), "pct")
    _put("day.left_cur", float(cur_score.get("left_behind", 0)), "count")
    _put("day.left_new",
         float(new_score.get("left_behind", 0)) if new_score else 0.0,
         "count")
    _put("day.on_truck_cur", float(cur_score.get("on_truck", 0)), "count")
    _put("day.on_truck_new",
         float(new_score.get("on_truck", 0)) if new_score else 0.0, "count")
    _put("day.due", float(cur_score.get("n_orders_due", 0)), "count")

    def _lbl(text: str, slot: str, rkey: str | None = None) -> dict:
        rt = numbers[rkey]["range_text"] if rkey in numbers else "one day only"
        return {"text": text, "slot": slot, "range_text": rt}

    spaghetti_labels = [
        _lbl(f"crew walked {numbers['spaghetti.km_cur']['text']} km", "scene",
             "spaghetti.km_cur"),
        _lbl(f"{numbers['spaghetti.trips_cur']['text']} trips", "panel",
             "spaghetti.trips_cur"),
    ]
    if fol["tour_cur"] >= 0:
        cart_note = (f" · cart of {fol['k_new']}"
                     if fol.get("k_new") else "")
        follow_labels = [
            _lbl(f"one order {numbers['follow.order_m_cur']['text']} m",
                 "scene", "follow.order_m_cur"),
            _lbl(f"new way{cart_note}", "panel", "follow.order_m_new"),
        ]
    else:
        follow_labels = [_lbl("no single order tour", "scene")]
    fol["labels"] = follow_labels
    daybars_labels = [
        _lbl(f"walking {numbers['daybars.walk_h_cur']['text']} h per picker",
             "scene", "daybars.walk_h_cur"),
        _lbl(f"picking {numbers['daybars.pick_h_cur']['text']} h", "panel",
             "daybars.pick_h_cur"),
    ]
    floormap_labels = [
        _lbl(f"area {numbers['floormap.area_pct_cur']['text']}", "floor",
             "floormap.area_pct_cur"),
        _lbl(f"top items {numbers['floormap.lines_share']['text']} of picks",
             "floor", "floormap.lines_share"),
    ]
    day_labels = [
        _lbl(f"left {numbers['day.left_cur']['text']} orders", "line_end",
             "day.left_cur"),
        _lbl(f"on truck {numbers['day.on_truck_cur']['text']} of "
             f"{numbers['day.due']['text']}", "line_end", "day.on_truck_cur"),
    ]
    states = sorted({s for w in cur_tu.get("workers", [])
                     for _a, _b, s in (w.get("intervals", []) or [])
                     for s in [cur_tu["states"][s]]}) if cur_tu.get("workers") else []

    def _diff(a: float, b: float) -> bool:
        if new is None:
            return False
        if abs(a) < 1e-12:
            return abs(b) > 1e-12
        return abs(b - a) / abs(a) >= 0.10 - 1e-9

    distinct = {
        "spaghetti": bool(_diff(cur_score.get("walking_km", 0.0),
                                new_score.get("walking_km", 0.0)) if new_score else False),
        "follow": bool(_diff(order_m_cur, order_m_new)),
        "daybars": bool(_diff(cur_score.get("walk_h_per_picker", 0.0),
                              new_score.get("walk_h_per_picker", 0.0)) if new_score else False),
        "shelves": bool(len(moved_set) > 0),
        "ranges": bool(_diff(cur_score.get("avg_share", 0.0),
                             new_score.get("avg_share", 0.0)) if new_score else False),
    }
    views = {
        "spaghetti": {"labels": spaghetti_labels},
        "follow": {"worker": int(fol["worker"]),
                   "worker_new": int(fol.get("worker_new", fol["worker"])),
                   "order_row": int(fol.get("order_row", -1)),
                   "n_items": int(fol.get("n_items", 0)),
                   "tour_cur": int(fol.get("tour_cur", -1)),
                   "t0": float(fol.get("t0", 0.0)),
                   "t1": float(fol.get("t1", 0.0)),
                   "rate": int(fol.get("rate", 30)),
                   "tour_new": int(fol.get("tour_new", -1)),
                   "t0_new": float(fol.get("t0_new", 0.0)),
                   "t1_new": float(fol.get("t1_new", 0.0)),
                   "rate_new": int(fol.get("rate_new", 30)),
                   "k_new": int(fol.get("k_new", 0)),
                   "labels": follow_labels},
        "daybars": {"labels": daybars_labels},
        "floormap": {"states": states, "arrows": arrows, "zones": zones,
                     "labels": floormap_labels},
        "day": {"truck": truck_id, "cutoff": float(cutoff),
                "labels": day_labels},
    }
    sentences = _se.compare_sentences(
        cur_score, new_score if new_score is not None else cur_score)
    model = {"kind": "opsr-views-1", "lang": lang,
             "day": {"ref": day_ref, "label": day_label},
             "shift_end": shift_end, "end_time": end_time,
             "end_min": end_min,
             "fairness": fairness(cur, new),
             "floor": {"bay_m": float(cur_layers.get("bay_m", 1.2)),
                       "segments": cur_layers.get("segments", [])},
             "focus": {"worker": focus, "name": fname}, "names": names,
             "scale": {"heat_max_m": float(heat_max),
                       "focus_seg_max_m": float(fmax),
                       "shelf_max": int(smax)},
             "ways": {"cur": cur_way, "new": new_way},
             "views": views, "distinct": distinct, "numbers": numbers,
             "sentences": sentences}
    refresh_end_of_day(model, cur, new)
    return model


def fol_order_m(payload: dict, fol: dict) -> float:
    """Metres per order for the chosen cur tour."""
    try:
        p = (payload.get("picks", []) or [])[fol["tour_cur"]]
        rows = list(p[3])
        return _tour_metres(list(p[4])) / max(1, len(rows))
    except (TypeError, IndexError):
        return 0.0


def _tour_new_m(payload: dict, fol: dict) -> float:
    try:
        p = (payload.get("picks", []) or [])[fol["tour_new"]]
        k = max(1, int(fol.get("k_new", 0)) or len(list(p[3])))
        return _tour_metres(list(p[4])) / k
    except (TypeError, IndexError):
        return 0.0
