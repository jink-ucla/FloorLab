"""Dependency indirection for the MS1 improvement loop (SPEC 4.15).

Every call into AN2, W1, E1a and M1a goes through here with lazy
imports, so missing sibling modules never break the loop. Tests inject
a stub object with the same attribute names via :func:`resolve`.
"""

from __future__ import annotations

import copy
import math
from types import SimpleNamespace


NAMES = ("check_gate", "day_sets", "train_stats", "train_due",
         "screen_many", "verify_many", "best_textbook", "call_muse",
         "model_hash", "apply_patch", "one_off", "change_lines",
         "textbook_candidates")

#: Marker on stub screening/verification rows that never ran the simulator.
NOT_WIRED = "not wired"

#: Knob keys the simulator accepts (as verify.screen_many builds them).
_KNOB_KEYS = ("shelf_s_per_line", "setup_s", "walk_m_per_s")

#: Per-loop caches, keyed by model hash (runs also keyed by knob).
_LOOP_RUNS: dict = {}
_LOOP_TEXTBOOK: dict = {}


def clear_loop_cache() -> None:
    """Drop cached training runs and the textbook for the next loop."""
    _LOOP_RUNS.clear()
    _LOOP_TEXTBOOK.clear()


def _model_hash_default(config):
    """Model hash via floor_config, else a canonical JSON hash."""
    try:
        from opsr.lab.floor_config import model_hash as _mh
        return _mh(config)
    except Exception:
        import hashlib
        import json
        slim = copy.deepcopy(config) if isinstance(config, dict) else {}
        for key in ("title", "preset", "money", "day"):
            try:
                slim.pop(key, None)
            except Exception:
                pass
        try:
            rules = slim.get("rules", {})
            if isinstance(rules, dict):
                for entry in rules.values():
                    if isinstance(entry, dict):
                        entry.pop("from", None)
                        entry.pop("confirmed", None)
        except Exception:
            pass
        canon = json.dumps(slim, sort_keys=True, separators=(",", ":"))
        return __import__("hashlib").hexdigest() if False else hashlib.sha256(
            canon.encode("utf-8")).hexdigest()[:16]


def _apply_patch_default(config, patch):
    try:
        from opsr.lab.floor_config import apply_floor_patch as _app
        return _app(copy.deepcopy(config), copy.deepcopy(patch or {}))
    except Exception:
        out = copy.deepcopy(config)
        for key, value in (patch or {}).items():
            if key == "rules" and isinstance(value, dict):
                sub = dict(out.get("rules", {}))
                for rk, rv in value.items():
                    sub[rk] = copy.deepcopy(rv)
                out["rules"] = sub
            else:
                out[key] = copy.deepcopy(value)
        return out


def _check_gate_default(config, calibration):
    try:
        from opsr.lab import verify as _verify  # AN2, may be missing
    except ImportError:
        _verify = None
    if _verify is not None:
        # Raises GateClosed when closed; let that propagate as before.
        _verify.check_gate(config, calibration)
        cal = calibration if isinstance(calibration, dict) else {}
        out = {"level": cal.get("level", "not_checked"),
               "proposals_allowed": True,
               "model_hash": cal.get("model_hash") or
               _model_hash_default(config)}
        if cal.get("accepted_unchecked") is True:
            out["accepted_unchecked"] = True
        return out
    gate = calibration if isinstance(calibration, dict) else {}
    level = gate.get("level", "not_checked")
    if level not in ("checked", "partly_checked"):
        exc = Exception("gate closed: %s" % level)
        exc.level = level  # type: ignore[attr-defined]
        exc.message = "gate closed: %s" % level  # type: ignore[attr-defined]
        raise exc
    return {"level": level, "proposals_allowed": True,
            "model_hash": gate.get("model_hash",
                                   _model_hash_default(config))}


def _legacy_day_sets(config):
    """Pre-wire day refs (kept for when the verify module is missing)."""
    try:
        from opsr.lab.floor_config import day_sets as _ds  # type: ignore
        return _ds(config)
    except Exception:
        pass
    day = {}
    try:
        day = (config or {}).get("day", {})
    except AttributeError:
        day = {}
    ref = day.get("ref", "march:1") if isinstance(day, dict) else "march:1"
    train = [ref.replace(":", ":%s" % i) if ":" in ref else ref
             for i in range(1, 9)]
    verify = ["november:%d" % i for i in range(1, 21)]
    return {"train": train, "verify": verify}


def _day_sets_default(config):
    try:
        from opsr.lab import verify as _verify  # AN2, may be missing
        sets = _verify.day_sets(config)
    except ImportError:
        return _legacy_day_sets(config)
    except Exception:
        return _legacy_day_sets(config)
    out = dict(sets or {})
    out["train"] = list((sets or {}).get("training", []) or [])
    out["verify"] = list((sets or {}).get("held_out", []) or [])
    return out


def _knob_of(calibration):
    """Knob dict as verify.screen_many builds it from the calibration."""
    try:
        raw = (calibration or {}).get("knob", {}) or {}
    except AttributeError:
        raw = {}
    knob = {}
    for key in _KNOB_KEYS:
        try:
            if key in raw and raw[key] is not None:
                knob[key] = raw[key]
        except TypeError:
            continue
    return knob


def _knob_key(calibration):
    import json
    try:
        return json.dumps(_knob_of(calibration), sort_keys=True,
                          separators=(",", ":"), default=str)
    except Exception:
        return ""


def _training_runs(config, calibration=None):
    """Current-way (refs, payloads, scores) on training days, cached."""
    key = (_model_hash_default(config), _knob_key(calibration))
    hit = _LOOP_RUNS.get(key)
    if hit is not None:
        return hit["refs"], hit["payloads"], hit["scores"]
    from opsr.lab import verify as _verify  # may raise ImportError
    from opsr.lab.batch import run_many as _run_many
    sets = _verify.day_sets(config)
    refs = list(sets.get("training", []) or [])
    knob = _knob_of(calibration)
    jobs = [{"config": config, "day": ref, "knob": dict(knob)}
            for ref in refs]
    res = _run_many(jobs, keep_payload=True)
    payloads = [(r.get("payload") or {}) if isinstance(r, dict) else {}
                for r in res]
    scores = [(r.get("score") or {}) if isinstance(r, dict) else {}
              for r in res]
    _LOOP_RUNS[key] = {"refs": list(refs), "payloads": payloads,
                       "scores": scores}
    return refs, payloads, scores


def _median(vals):
    nums = []
    for value in vals or []:
        try:
            num = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(num):
            nums.append(num)
    if not nums:
        return 0.0
    nums.sort()
    mid = len(nums) // 2
    if len(nums) % 2:
        return float(nums[mid])
    return float((nums[mid - 1] + nums[mid]) / 2.0)


def _sku_counts(payload):
    """Pick-line counts keyed by SKU (item index, else slot index)."""
    counts: dict = {}
    for row in payload.get("pick_lines", []) or []:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            continue
        sku = None
        if len(row) >= 6:
            try:
                item = int(row[5])
            except (TypeError, ValueError):
                item = -1
            if item >= 0:
                sku = ("item", item)
        if sku is None:
            try:
                slot = int(row[2])
            except (TypeError, ValueError):
                continue
            if slot < 0:
                continue
            sku = ("slot", slot)
        counts[sku] = counts.get(sku, 0) + 1
    return counts


def _order_line_counts(payload):
    """Lines per picked order, or None when the payload lacks order items."""
    items = payload.get("order_items", None)
    if not isinstance(items, list) or not items:
        return None
    out = []
    for entry in items:
        try:
            n = len(entry or [])
        except TypeError:
            continue
        if n > 0:
            out.append(n)
    return out


def _tour_aisle_stats(payload):
    """(lines, aisle visits) per pick tour; aisles via the slot geometry."""
    order_items = payload.get("order_items", None)
    aisle_of: dict = {}
    try:
        slots = ((payload.get("layout") or {}).get("slots", []) or [])
        for idx, srow in enumerate(slots):
            aisle_of[idx] = int(srow[1])
    except (TypeError, ValueError, IndexError):
        aisle_of = {}
    by_worker: dict = {}
    for line in payload.get("pick_lines", []) or []:
        if not isinstance(line, (list, tuple)) or len(line) < 3:
            continue
        try:
            by_worker.setdefault(int(line[1]), []).append(line)
        except (TypeError, ValueError):
            continue
    out = []
    for tour in payload.get("picks", []) or []:
        if not isinstance(tour, (list, tuple)) or len(tour) < 4:
            continue
        try:
            wi = int(tour[0])
            t0 = float(tour[1])
            t1 = float(tour[2])
            orows = list(tour[3] or [])
        except (TypeError, ValueError):
            continue
        lines = 0
        if isinstance(order_items, list):
            for ref in orows:
                try:
                    lines += len(order_items[int(ref)] or [])
                except (TypeError, ValueError, IndexError):
                    continue
        aisles = set()
        for line in by_worker.get(wi, []):
            try:
                moment = float(line[0])
                slot = int(line[2])
            except (TypeError, ValueError, IndexError):
                continue
            if moment < t0 - 1e-9 or moment > t1 + 1e-9:
                continue
            if slot in aisle_of:
                aisles.add(aisle_of[slot])
        out.append((lines, len(aisles)))
    return out


def _worker_minutes(payload):
    """(worker id, busy min, wait min) per pick-capable worker via timeuse."""
    try:
        from opsr.lab import timeuse as _tu
        worked = _tu.time_use(payload)
    except Exception:
        return []
    out = []
    for worker in worked.get("workers", []) or []:
        if not isinstance(worker, dict) or not worker.get("pick_capable"):
            continue
        bar = worker.get("bar", {}) or {}
        over = worker.get("overtime", {}) or {}
        busy = 0.0
        wait = 0.0
        for state in ("walk", "search", "pick", "setup", "wait"):
            try:
                span = float(bar.get(state, 0.0)) + \
                    float(over.get(state, 0.0))
            except (TypeError, ValueError):
                span = 0.0
            busy += span
            if state == "wait":
                wait += span
        out.append((str(worker.get("id", "")), busy, wait))
    return out


def _zone_imbalance(payload, minutes):
    """Max/min zone picker-hours, 1.0 when zones do not apply."""
    zones = payload.get("zones", None)
    if not isinstance(zones, dict):
        return 1.0
    mapping = zones.get("worker_zone", {}) or {}
    if not isinstance(mapping, dict):
        return 1.0
    per_zone: dict = {}
    for idx, (wid, busy, _wait) in enumerate(minutes):
        zone = None
        for key in (wid, str(idx), idx):
            try:
                if key in mapping:
                    zone = mapping[key]
                    break
            except TypeError:
                continue
        if zone is None:
            continue
        try:
            hours = float(busy) / 60.0
        except (TypeError, ValueError):
            continue
        label = str(zone)
        per_zone[label] = per_zone.get(label, 0.0) + hours
    vals = [v for v in per_zone.values() if v > 0]
    if len(vals) < 2:
        return 1.0
    return max(vals) / min(vals)


def _diagnosis_metrics(config, payloads, scores):
    """Code diagnosis metrics from training payloads and DayScores."""
    live_scores = [s for s in scores if isinstance(s, dict) and s]
    walking_share = _median([s.get("walking_share", 0.0)
                             for s in live_scores])
    late_orders = int(round(_median([s.get("late_orders", 0)
                                     for s in live_scores])))
    walking_km = _median([s.get("walking_km", 0.0) for s in live_scores])
    picker_hours = _median([s.get("picker_hours", 0.0)
                            for s in live_scores])
    sku_total: dict = {}
    line_counts: list = []
    legacy_lines = False
    per_day_picks: list = []
    per_day_wait: list = []
    per_day_zone: list = []
    for payload, score in zip(payloads, scores):
        if not isinstance(payload, dict) or not payload:
            continue
        for sku, n in _sku_counts(payload).items():
            sku_total[sku] = sku_total.get(sku, 0) + n
        counts = _order_line_counts(payload)
        if counts is None:
            legacy_lines = True
        else:
            line_counts.extend(counts)
        tours = _tour_aisle_stats(payload)
        if tours:
            per_day_picks.append(_median(
                [lines / max(1, aisles) for lines, aisles in tours]))
        minutes = _worker_minutes(payload)
        if minutes:
            busy = sum(b for _w, b, _t in minutes)
            wait = sum(w for _w, _b, w in minutes)
            per_day_wait.append(wait / busy if busy > 0 else 0.0)
            per_day_zone.append(_zone_imbalance(payload, minutes))
    total_lines = sum(sku_total.values())
    n_sku = len(sku_total)
    if total_lines > 0 and n_sku > 0:
        ranked = sorted(sku_total.values(), reverse=True)
        take10 = max(1, int(math.ceil(0.1 * n_sku)))
        take20 = max(1, int(math.ceil(0.2 * n_sku)))
        top10 = sum(ranked[:take10]) / total_lines
        top20 = sum(ranked[:take20]) / total_lines
    else:
        top10 = 0.0
        top20 = 0.0
    if line_counts:
        median_lines = _median(line_counts)
        small_share = (sum(1 for n in line_counts if n <= 4)
                       / len(line_counts))
    elif legacy_lines and live_scores:
        per_due = []
        for s in live_scores:
            try:
                due = int(s.get("n_orders_due", 0) or 0)
                lines = int(s.get("lines", 0) or 0)
            except (TypeError, ValueError):
                continue
            if due > 0:
                per_due.append(lines / due)
        median_lines = _median(per_due) if per_due else 0.0
        small_share = 0.0
    else:
        median_lines = 0.0
        small_share = 0.0
    try:
        orders = (config or {}).get("orders", {}) or {}
    except AttributeError:
        orders = {}
    if not isinstance(orders, dict):
        orders = {}
    return {"top10_share": float(top10), "top20_share": float(top20),
            "median_lines": float(median_lines),
            "small_share": float(small_share),
            "picks_per_aisle": float(_median(per_day_picks))
            if per_day_picks else 10.0,
            "wait_share": float(_median(per_day_wait))
            if per_day_wait else 0.0,
            "zone_imbalance": float(_median(per_day_zone))
            if per_day_zone else 1.0,
            "walking_share": float(walking_share),
            "late_orders": int(late_orders),
            "walking_km": float(walking_km),
            "picker_hours_per_day": float(picker_hours),
            "synthetic_demand": bool(orders.get("source") == "synthetic"),
            "no_times": bool(orders.get("no_times", False))}


_STUB_TRAIN_STATS = {"top10_share": 0.0, "top20_share": 0.0,
                     "median_lines": 1.0, "small_share": 0.0,
                     "picks_per_aisle": 10.0, "wait_share": 0.0,
                     "zone_imbalance": 1.0, "walking_share": 0.0,
                     "late_orders": 0, "walking_km": 0.0,
                     "picker_hours_per_day": 20.0,
                     "synthetic_demand": False, "no_times": False}


def _train_stats_default(config, calibration=None):
    try:
        _refs, payloads, scores = _training_runs(config, calibration)
    except ImportError:
        return dict(_STUB_TRAIN_STATS)
    except Exception:
        return dict(_STUB_TRAIN_STATS)
    try:
        return _diagnosis_metrics(config, payloads, scores)
    except Exception:
        return dict(_STUB_TRAIN_STATS)


def _train_due_default(config):
    try:
        key = _model_hash_default(config)
        scores = None
        for (seen, _knob), entry in _LOOP_RUNS.items():
            if seen == key:
                scores = entry.get("scores")
                break
        if scores is None:
            _refs, _payloads, scores = _training_runs(config)
        total = 0
        for score in scores or []:
            try:
                total += int((score or {}).get("n_orders_due", 0) or 0)
            except (TypeError, ValueError):
                continue
        return int(total)
    except ImportError:
        return 400
    except Exception:
        return 400


def _not_wired_screen(prop):
    pid = prop.get("id", "?") if isinstance(prop, dict) else "?"
    return {"id": pid, "train": {"late_orders": 0.0, "picker_hours": 0.0,
                                 "lead_p90_median": 0.0},
            "wins": 0, "n": 0, "d_late": 0.0, "d_ph_pct": 0.0,
            "d_p90": 0.0, "error": NOT_WIRED}


def _screen_many_default(config, proposals, calibration=None, **kw):
    try:
        from opsr.lab import verify as _verify  # AN2, may be missing
    except ImportError:
        return [_not_wired_screen(p) for p in proposals or []]
    try:
        extra = {}
        if kw.get("goal") not in (None, "everything"):
            extra["goal"] = kw["goal"]
        return _verify.screen_many(config, list(proposals or []),
                                   calibration,
                                   workers=kw.get("workers", None), **extra)
    except ImportError:
        return [_not_wired_screen(p) for p in proposals or []]


def _not_wired_verify(prop):
    pid = prop.get("id", "?") if isinstance(prop, dict) else "?"
    return {"id": pid, "level": "", "verified": False,
            "recommend": "none", "reason": "not tested",
            "tests": {}, "rows": [], "grid": [], "across": {},
            "money": {}, "sensitivity": None, "sentences": [],
            "error": NOT_WIRED}


def _loop_textbook(config, calibration=None):
    """Raw verify.best_textbook result, computed once per model hash."""
    key = _model_hash_default(config)
    if key not in _LOOP_TEXTBOOK:
        from opsr.lab import verify as _verify  # may raise ImportError
        _LOOP_TEXTBOOK[key] = _verify.best_textbook(config, calibration)
    return _LOOP_TEXTBOOK[key]


def _verify_many_default(config, proposals, calibration=None, **kw):
    try:
        from opsr.lab import verify as _verify  # AN2, may be missing
    except ImportError:
        return [_not_wired_verify(p) for p in proposals or []]
    try:
        if kw.get("goal") not in (None, "everything"):
            # A goal run never verifies the textbook way.
            result = _verify.verify_many(config, list(proposals or []),
                                         calibration, **kw)
        else:
            kw.pop("goal", None)
            textbook = _loop_textbook(config, calibration)
            result = _verify.verify_many(config, list(proposals or []),
                                         calibration, textbook=textbook,
                                         **kw)
    except ImportError:
        return [_not_wired_verify(p) for p in proposals or []]
    if isinstance(result, dict):
        return list(result.get("results", []) or [])
    return list(result or [])


def _canned_textbook(config):
    """Pre-wire textbook entry (kept for when verify is missing)."""
    try:
        from opsr.work import hooks as _hooks
        cands = _hooks.textbook_candidates(config)
        if cands:
            return cands[0]
    except Exception:
        pass
    try:
        from opsr.work.rules import default_rules as _dr
        base = (config.get("rules") or _dr())
    except Exception:
        base = {}
    import copy as _copy
    rules = _copy.deepcopy(base) if isinstance(base, dict) else {}
    if isinstance(rules, dict) and "walk" in rules:
        rules["walk"] = {"method": "s_shape", "params": {},
                         "from": "textbook", "confirmed": False}
    patch = {"rules": rules}
    return {"id": "tb-base", "title": "textbook rule", "patch": patch,
            "origin": "textbook", "practice": "textbook rule",
            "one_off": {"items_moved": 0, "changed_rules": 1,
                        "training_only": True}}


def _best_textbook_default(config, calibration=None):
    try:
        raw = _loop_textbook(config, calibration)
    except ImportError:
        return _canned_textbook(config)
    entry = dict(raw or {})
    patch = dict(entry.get("patch", {}) or {})
    pid = entry.get("id") or "tb-base"
    practice = "textbook rule"
    try:
        from opsr.lab.improve import derive_practice as _derive
        base_rules = (config or {}).get("rules", {}) \
            if isinstance(config, dict) else {}
        derived = _derive(base_rules, patch)
        if isinstance(derived, dict) and derived.get("practice"):
            practice = str(derived["practice"])
    except Exception:
        pass
    one_off = entry.get("one_off") or {"items_moved": 0, "changed_rules": 1,
                                       "training_only": True}
    judge = entry.get("judge", None)
    try:
        tests = (judge or {}).get("tests", {}) or {}
    except AttributeError:
        tests = {}
    return {"id": pid, "title": practice or "textbook rule",
            "patch": patch, "origin": "textbook",
            "practice": practice or "textbook rule",
            "one_off": dict(one_off) if isinstance(one_off, dict)
            else one_off,
            "verify": {"verified": bool(entry.get("verified", False)),
                       "textbook_ok": bool(entry.get("textbook_ok", False)),
                       "rows": list(entry.get("rows", []) or []),
                       "tests": tests, "judge": judge}}


def _textbook_candidates_default(config):
    try:
        from opsr.lab import verify as _verify  # AN2, may be missing
        return _verify._textbook_candidates(config)
    except ImportError:
        return [_best_textbook_default(config)]
    except Exception:
        return [_best_textbook_default(config)]


def _call_muse_default(role, system, user, *, session="anon",
                       config_hash="", mode=None, client=None):
    try:
        from opsr.lab import muse as _muse
        if client is not None and hasattr(client, "complete"):
            res = client.complete(system, user)
            text = getattr(res, "text", "") or ""
            return SimpleNamespace(text=text, role=role, mode="mock",
                                   cached=False, usd=0.0, error=None,
                                   note="", key="")
        return _muse.call_muse(role, system, user, session=session,
                               config_hash=config_hash, mode=mode,
                               client=client)
    except Exception as exc:
        return SimpleNamespace(text="", role=role, mode="mock",
                               cached=False, usd=0.0,
                               error=str(exc)[:120], note="", key="")


def _one_off_default(config, patch):
    try:
        from opsr.work import hooks as _hooks
        return _hooks.one_off(config, patch)
    except Exception:
        n = 0
        try:
            from opsr.work.rules import changed_rules as _cr
            n = len(_cr(config.get("rules", {}),
                        _apply_patch_default(config, patch).get("rules", {})))
        except Exception:
            n = 1
        return {"items_moved": 0, "changed_rules": int(n),
                "training_only": True}


def _change_lines_default(base_rules, new_rules):
    try:
        from opsr.work import cards as _cards
        return _cards.change_lines(base_rules, new_rules)
    except Exception:
        out = []
        try:
            from opsr.work.rules import changed_rules as _cr
            names = _cr(base_rules, new_rules)
        except Exception:
            names = []
        for name in names:
            out.append({"rule": name, "label": name, "from_text": "",
                        "to_text": "", "from_short": "",
                        "to_short": "", "practice": ""})
        return out


_DEFAULTS = {
    "check_gate": _check_gate_default,
    "day_sets": _day_sets_default,
    "train_stats": _train_stats_default,
    "train_due": _train_due_default,
    "screen_many": _screen_many_default,
    "verify_many": _verify_many_default,
    "best_textbook": _best_textbook_default,
    "call_muse": _call_muse_default,
    "model_hash": _model_hash_default,
    "apply_patch": _apply_patch_default,
    "one_off": _one_off_default,
    "change_lines": _change_lines_default,
    "textbook_candidates": _textbook_candidates_default,
}


def resolve(deps=None):
    """Return a namespace with every dependency filled in."""
    if deps is not None and isinstance(deps, SimpleNamespace):
        out = SimpleNamespace(**dict(vars(deps)))
        for name, fn in _DEFAULTS.items():
            if getattr(out, name, None) is None:
                setattr(out, name, fn)
        return out
    if deps is not None:
        out = SimpleNamespace(**dict(_DEFAULTS))
        for name in NAMES:
            if hasattr(deps, name):
                setattr(out, name, getattr(deps, name))
        return out
    return SimpleNamespace(**dict(_DEFAULTS))
