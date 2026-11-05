"""Verification on held-out days (run AN2, SPEC 4.11 item 3)."""
from __future__ import annotations

import copy
import math
from typing import Any

from opsr.lab.batch import DAY_TYPES

DEFAULT_SIZES = {"n_cal": 3, "n_train": 2, "n_held": 5}

_TYPE_LABEL = {"march": "March", "november": "November",
               "off_sick": "short-staffed days", "monday_backlog": "Mondays"}
_TYPE_REASON = {"march": "loses in March", "november": "loses in November",
                "off_sick": "loses short-staffed days",
                "monday_backlog": "loses on Mondays"}

_ACROSS_KEYS = ("late_orders", "picker_hours", "walk_hours", "walking_km",
                "trips", "lead_p90_min", "avg_share")


class GateClosed(Exception):
    """Calibration gate is closed."""

    def __init__(self, message: str = "", level: str = ""):
        super().__init__(message)
        self.message = str(message)
        self.level = str(level)


def late_margin(due: int) -> int:
    """Held-out late margin: max(2, ceil(0.005 * due)). A tiny day (1 to 19
    due orders) is judged strictly: due // 10, so 0 under 10 orders."""
    try:
        n = int(due)
    except (TypeError, ValueError):
        n = 0
    if n <= 0:
        return 2
    if n < 20:
        return n // 10
    return max(2, int(math.ceil(0.005 * n)))


def _late_cmp(new_late: float, cur_late: float, due: int) -> str:
    margin = late_margin(due)
    if (cur_late - new_late) > margin:
        return "fewer"
    if abs(float(new_late) - float(cur_late)) <= margin:
        return "equal"
    return "more"


def _model_hash_of(config: dict) -> str:
    try:
        from opsr.lab.floor_config import model_hash as _mh
        return str(_mh(config))
    except Exception:
        pass
    import hashlib
    import json
    try:
        blob = json.dumps(config, sort_keys=True, separators=(",", ":"),
                           default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()
    except Exception:
        return "unknown"


def check_gate(config: dict, calibration: dict) -> None:
    """Raise GateClosed unless proposals are allowed and the model matches."""
    cal = calibration or {}
    level = str(cal.get("level", "not_checked"))
    if cal.get("accepted_unchecked") is not True and (
            not bool(cal.get("proposals_allowed", False)) or level not in (
            "checked", "partly_checked")):
        raise GateClosed("Check the model before rehearsing a change.",
                         level=level or "not_checked")
    want = str(cal.get("model_hash", ""))
    got = _model_hash_of(config)
    if want and got and want != got:
        raise GateClosed("Your current way changed; check the model again",
                         level=level)


def day_sets(config: dict) -> dict:
    """Calibration/training/held-out refs, cut to DEFAULT_SIZES."""
    n_cal = int(DEFAULT_SIZES.get("n_cal", 3))
    n_train = int(DEFAULT_SIZES.get("n_train", 2))
    n_held = int(DEFAULT_SIZES.get("n_held", 5))
    try:
        from opsr.lab.batch import kind_of as _kind
        if _kind(config) == "v4":
            from opsr.dc.demand import default_day_sets as _dds
            sets = _dds(config.get("orders", {}))
            cal = {t: list(refs)[:n_cal] for t, refs in
                   (sets.get("calibration") or {}).items()}
            train = list(sets.get("training") or [])[:4 * n_train]
            held = list(sets.get("held_out") or [])[:4 * n_held]
            return {"calibration": cal, "training": train, "held_out": held,
                    "held_out_kind": sets.get("held_out_kind", "generated"),
                    "n_late_days": sets.get("n_late_days")}
    except Exception:
        pass
    cal = {t: ["%s:%d" % (t, s) for s in (31, 32, 33)][:n_cal]
           for t in DAY_TYPES}
    train = []
    held = []
    for t in DAY_TYPES:
        train.extend(["%s:%d" % (t, s) for s in (1, 2)][:n_train])
        held.extend(["%s:%d" % (t, s) for s in
                     (101, 102, 103, 104, 105)][:n_held])
    return {"calibration": cal, "training": train, "held_out": held,
            "held_out_kind": "generated", "n_late_days": None}


def _day_type(ref: str) -> str:
    return str(ref).split(":")[0] if ":" in str(ref) else "march"


def _goal_row(goal) -> dict | None:
    """Goals-table row for a non-everything goal (None for everything)."""
    if goal in (None, "everything"):
        return None
    from opsr.lab import goals as _goals
    row = _goals.goal_def(goal)
    if row is None:
        raise ValueError("goal: unknown goal %r" % (goal,))
    return row


def _breaches(cur: dict, new: dict, goal="everything") -> list:
    row = _goal_row(goal)
    if row is not None:
        return _goal_breaches(cur, new, row)
    out = []
    try:
        due = int(cur.get("n_orders_due", 0) or 0)
    except (TypeError, ValueError):
        due = 0
    try:
        if float(new.get("late_orders", 0.0)) > float(
                cur.get("late_orders", 0.0)) + late_margin(due) + 1e-9:
            out.append("late_orders")
    except (TypeError, ValueError):
        pass
    try:
        if float(new.get("picker_hours", 0.0)) > float(
                cur.get("picker_hours", 0.0)) * 1.02 + 0.01 + 1e-9:
            out.append("picker_hours")
    except (TypeError, ValueError):
        pass
    try:
        if float(new.get("lead_p90_min", 0.0)) > float(
                cur.get("lead_p90_min", 0.0)) + 5.0 + 1e-9:
            out.append("lead_p90_min")
    except (TypeError, ValueError):
        pass
    return out


def _goal_breaches(cur: dict, new: dict, row: dict) -> list:
    out = []
    guards = row["guards"]
    try:
        due = int(cur.get("n_orders_due", 0) or 0)
    except (TypeError, ValueError):
        due = 0
    for key in ("late_orders", "picker_hours", "lead_p90_min"):
        if key not in guards:
            continue
        try:
            n, c = float(new.get(key, 0.0)), float(cur.get(key, 0.0))
        except (TypeError, ValueError):
            continue
        if key == "late_orders":
            limit = c + late_margin(due)
        elif key == "picker_hours":
            limit = c * (1.0 + row["picker_margin"]) + 0.01
        else:
            limit = c + 5.0
        if n > limit + 1e-9:
            out.append(key)
    return out


def _goal_win(cur: dict, new: dict, row: dict) -> bool:
    key = row["metric"]
    try:
        nv, cv = float(new.get(key, 0.0)), float(cur.get(key, 0.0))
        if key == "n_workers":
            return nv < cv - 1e-9
        if key == "lead_p90_min":
            return (nv <= cv - 1.0 + 1e-9
                    or float(new.get("late_orders", 0.0))
                    < float(cur.get("late_orders", 0.0)) - 1e-9)
        return nv <= cv * 0.99 - 1e-9
    except (TypeError, ValueError):
        return False


def _win(cur: dict, new: dict, breaches: list, goal="everything") -> bool:
    if breaches:
        return False
    row = _goal_row(goal)
    if row is not None:
        return _goal_win(cur, new, row)
    try:
        nl = float(new.get("late_orders", 0.0))
        cl = float(cur.get("late_orders", 0.0))
        np = float(new.get("picker_hours", 0.0))
        cp = float(cur.get("picker_hours", 0.0))
    except (TypeError, ValueError):
        return False
    if nl < cl - 1e-9:
        return True
    if abs(nl - cl) <= 1e-9 and np < cp - 1e-9:
        return True
    return False


def _patched_config(base: dict, patch: dict) -> dict:
    from opsr.lab.batch import _apply_patch, _restore_underscore, kind_of
    return _restore_underscore(base, _apply_patch(kind_of(base), base,
                                                 dict(patch or {})))


def _one_off(base: dict, patch: dict) -> dict:
    from opsr.lab.batch import kind_of
    kind = kind_of(base)
    if kind == "v4":
        try:
            from opsr.work.hooks import one_off as _oo
            return dict(_oo(base, dict(patch or {})))
        except Exception:
            pass
    try:
        from opsr.lab.batch import legacy_one_off as _loo
        return dict(_loo(base, dict(patch or {})))
    except Exception:
        return {"items_moved": 0, "changed_rules": 0, "training_only": True}


def _proposal_id(prop: Any, idx: int) -> str:
    if isinstance(prop, dict) and prop.get("id"):
        return str(prop["id"])
    return "p%02d" % idx


def _proposal_patch(prop: Any) -> dict:
    if isinstance(prop, dict):
        return dict(prop.get("patch", {}) or {})
    return {}


def _median(vals: list) -> float:
    try:
        from opsr.lab.score import quantile as _q
        return float(_q([float(v) for v in vals], 0.5)) if vals else 0.0
    except Exception:
        vals = sorted(float(v) for v in (vals or []))
        if not vals:
            return 0.0
        mid = len(vals) // 2
        if len(vals) % 2:
            return float(vals[mid])
        return float((vals[mid - 1] + vals[mid]) / 2.0)


def _across(rows: list) -> dict:
    out = {}
    for key in _ACROSS_KEYS:
        cur_vals = [float(r["cur"].get(key, 0.0)) for r in rows if r.get("cur")]
        new_vals = [float(r["new"].get(key, 0.0)) for r in rows if r.get("new")]
        out[key] = {"cur": float(sum(cur_vals)),
                    "new": float(sum(new_vals)),
                    "delta": float(sum(new_vals) - sum(cur_vals))}
    return out


def _grid_marks(rows: list) -> list:
    grid = []
    for dtype in DAY_TYPES:
        group = [r for r in rows if r.get("type") == dtype]
        cur_late = sum(float(r["cur"].get("late_orders", 0.0)) for r in group)
        new_late = sum(float(r["new"].get("late_orders", 0.0)) for r in group)
        cur_ph = sum(float(r["cur"].get("picker_hours", 0.0)) for r in group)
        new_ph = sum(float(r["new"].get("picker_hours", 0.0)) for r in group)
        wins = sum(1 for r in group if r.get("win"))
        breaches = [b for r in group for b in (r.get("breaches") or [])]
        n = len(group)
        need = 4 if n == 5 else math.ceil(0.8 * n) if n else 4
        t1 = wins >= need and n > 0
        if t1:
            mark = "pass"
        elif wins >= 2 and not breaches:
            mark = "near"
        else:
            mark = "fail"
        grid.append({"type": dtype,
                     "cur": {"late": float(cur_late), "picker_hours": float(cur_ph)},
                     "new": {"late": float(new_late), "picker_hours": float(new_ph)},
                     "wins": int(wins), "mark": mark})
    return grid


def judge(rows: list, textbook_rows: list | None, net_year_one_hours: float,
          *, textbook_ok: bool, due: int, training_only: bool,
          goal="everything") -> dict:
    """Pure verdict over held-out rows (SPEC 4.11 item 3)."""
    rows = list(rows or [])
    grow = _goal_row(goal)
    guards = ("late_orders", "picker_hours", "lead_p90_min") if grow is None \
        else grow["guards"]
    ph_limit = 0.02 if grow is None else grow["picker_margin"]
    # t2: never worse on any day.
    t2_breaches: list = []
    for r in rows:
        for b in (r.get("breaches") or []):
            t2_breaches.append({"day": r.get("day"), "breach": b})
    # Sums for t2 overall guard (>2% picker-hours is a breach).
    cur_ph = sum(float(r.get("cur", {}).get("picker_hours", 0.0)) for r in rows)
    new_ph = sum(float(r.get("new", {}).get("picker_hours", 0.0)) for r in rows)
    cur_late = sum(float(r.get("cur", {}).get("late_orders", 0.0)) for r in rows)
    new_late = sum(float(r.get("new", {}).get("late_orders", 0.0)) for r in rows)
    if not t2_breaches:
        if "late_orders" in guards and new_late > cur_late + late_margin(
                int(due)) + 1e-9:
            t2_breaches.append({"day": None, "breach": "late_orders"})
        elif "picker_hours" in guards and cur_ph > 0 and (
                new_ph - cur_ph) / cur_ph > ph_limit + 1e-9:
            t2_breaches.append({"day": None, "breach": "picker_hours"})
        elif "lead_p90_min" in guards:
            cur_p90 = _median([float(r.get("cur", {}).get("lead_p90_min", 0.0))
                               for r in rows]) if rows else 0.0
            new_p90 = _median([float(r.get("new", {}).get("lead_p90_min", 0.0))
                               for r in rows]) if rows else 0.0
            if new_p90 > cur_p90 + 5.0 + 1e-9:
                t2_breaches.append({"day": None, "breach": "lead_p90_min"})
    t2 = {"passed": not t2_breaches, "breaches": t2_breaches}
    # t1: wins on at least 4 of 5 in every type.
    by_type = {}
    t1_ok = True
    for dtype in DAY_TYPES:
        group = [r for r in rows if r.get("type") == dtype]
        wins = sum(1 for r in group if r.get("win"))
        n = len(group)
        need = 4 if n == 5 else (math.ceil(0.8 * n) if n else 4)
        passed = bool(n) and wins >= need
        by_type[dtype] = {"wins": int(wins), "n": int(n), "passed": bool(passed)}
        if not passed:
            t1_ok = False
    t1 = {"passed": bool(t1_ok), "by_type": by_type}
    # t3: proposal new sums vs textbook new sums.
    if grow is not None or not textbook_ok or not textbook_rows:
        t3 = {"result": "no_textbook", "d_late": 0.0, "d_ph_pct": 0.0}
    else:
        tb_late = sum(float(r.get("new", {}).get("late_orders", 0.0))
                      for r in (textbook_rows or []))
        tb_ph = sum(float(r.get("new", {}).get("picker_hours", 0.0))
                    for r in (textbook_rows or []))
        d_late = float(new_late - tb_late)
        d_pct = float((new_ph - tb_ph) / tb_ph) if tb_ph > 0 else (
            0.0 if abs(new_ph - tb_ph) <= 1e-9 else float("inf"))
        cmp_late = _late_cmp(new_late, tb_late, int(due))
        if cmp_late == "fewer":
            result = "beats"
        elif cmp_late == "equal" and new_ph < 0.99 * tb_ph - 1e-9:
            result = "beats"
        elif cmp_late == "equal" and abs(new_ph - tb_ph) <= 0.01 * tb_ph + 1e-9:
            result = "tie"
        else:
            result = "worse"
        t3 = {"result": result, "d_late": float(d_late), "d_ph_pct": float(d_pct)}
    # t4: pays back, or late-only with training cost.
    try:
        net = float(net_year_one_hours)
    except (TypeError, ValueError):
        net = 0.0
    cmp_cur = _late_cmp(new_late, cur_late, int(due))
    late_only = bool(cmp_cur == "fewer" and training_only)
    if grow is not None and goal != "labour":
        t4 = {"passed": True, "net_hours": float(net), "late_only": False,
              "skipped": True}
    else:
        t4 = {"passed": bool(net > 0 or late_only), "net_hours": float(net),
              "late_only": bool(late_only and not net > 0)}
    verified = bool(t1["passed"] and t2["passed"] and t4["passed"]
                    and t3["result"] in ("beats", "tie", "no_textbook"))
    if verified and t3["result"] in ("beats", "no_textbook"):
        recommend = "proposal"
    elif verified and t3["result"] == "tie":
        recommend = "textbook"
    else:
        recommend = "none"
    # Reason from the first failing test (t2, t1, t3, t4).
    reason = ""
    if not t2["passed"]:
        first = (t2_breaches[0].get("breach", "") if t2_breaches else "")
        if first == "late_orders":
            reason = "more late orders"
        elif first == "picker_hours":
            reason = "more picker hours"
        else:
            reason = "orders wait longer"
    elif not t1["passed"]:
        for dtype in DAY_TYPES:
            if not by_type.get(dtype, {}).get("passed", False):
                reason = _TYPE_REASON[dtype]
                break
    elif t3["result"] == "worse":
        reason = "textbook does better"
    elif not t4["passed"]:
        reason = "doesn't pay back"
    return {"verified": bool(verified), "recommend": recommend,
            "reason": reason,
            "tests": {"t1": t1, "t2": t2, "t3": t3, "t4": t4}}


def screen_many(base: dict, proposals: list, calibration: dict,
                workers=None, goal="everything") -> list:
    """Screen proposals on training days only (sums, wins, deltas)."""
    from opsr.lab.batch import run_many

    grow = _goal_row(goal)
    metric = "picker_hours" if grow is None else grow["metric"]

    check_gate(base, calibration or {})
    knob = dict((calibration or {}).get("knob", {}) or {})
    knob = {k: knob[k] for k in ("shelf_s_per_line", "setup_s",
                                 "walk_m_per_s") if k in knob}
    sets = day_sets(base)
    train = list(sets.get("training") or [])
    out = []
    for idx, prop in enumerate(list(proposals or [])):
        pid = _proposal_id(prop, idx)
        patch = _proposal_patch(prop)
        try:
            new_cfg = _patched_config(base, patch)
        except Exception as exc:
            out.append({"id": pid, "train": {"late_orders": 0.0,
                                             "picker_hours": 0.0,
                                             "lead_p90_median": 0.0},
                        "wins": 0, "n": len(train), "d_late": 0.0,
                        "d_ph_pct": 0.0, "d_p90": 0.0, "d_metric": 0.0,
                        "error": "%s" % (exc,)})
            continue
        jobs = []
        for ref in train:
            jobs.append({"config": base, "day": ref, "knob": knob})
        for ref in train:
            jobs.append({"config": new_cfg, "day": ref, "knob": knob})
        try:
            res = run_many(jobs, workers=workers)
        except Exception as exc:
            out.append({"id": pid, "train": {"late_orders": 0.0,
                                             "picker_hours": 0.0,
                                             "lead_p90_median": 0.0},
                        "wins": 0, "n": len(train), "d_late": 0.0,
                        "d_ph_pct": 0.0, "d_p90": 0.0, "d_metric": 0.0,
                        "error": "%s" % (exc,)})
            continue
        cur_rs = res[:len(train)]
        new_rs = res[len(train):]
        if any(r.get("error") for r in cur_rs + new_rs):
            err = next((r.get("error") for r in cur_rs + new_rs
                        if r.get("error")), "could not simulate")
            out.append({"id": pid, "train": {"late_orders": 0.0,
                                             "picker_hours": 0.0,
                                             "lead_p90_median": 0.0},
                        "wins": 0, "n": len(train), "d_late": 0.0,
                        "d_ph_pct": 0.0, "d_p90": 0.0, "d_metric": 0.0,
                        "error": str(err)})
            continue
        wins = 0
        cur_late = cur_ph = new_late = new_ph = 0.0
        p90_new = []
        p90_cur = []
        m_cur = m_new = 0.0
        for rc, rn in zip(cur_rs, new_rs):
            cs = rc.get("score", {}) or {}
            ns = rn.get("score", {}) or {}
            cur_late += float(cs.get("late_orders", 0.0))
            cur_ph += float(cs.get("picker_hours", 0.0))
            new_late += float(ns.get("late_orders", 0.0))
            new_ph += float(ns.get("picker_hours", 0.0))
            p90_new.append(float(ns.get("lead_p90_min", 0.0)))
            p90_cur.append(float(cs.get("lead_p90_min", 0.0)))
            m_cur += float(cs.get(metric, 0.0) or 0.0)
            m_new += float(ns.get(metric, 0.0) or 0.0)
            br = _breaches(cs, ns, goal)
            if _win(cs, ns, br, goal):
                wins += 1
        d_pct = ((new_ph - cur_ph) / cur_ph) if cur_ph > 0 else 0.0
        out.append({"id": pid, "train": {"late_orders": float(new_late),
                                        "picker_hours": float(new_ph),
                                        "lead_p90_median": float(
                                            _median(p90_new))},
                    "wins": int(wins), "n": int(len(train)),
                    "d_late": float(new_late - cur_late),
                    "d_ph_pct": float(d_pct),
                    "d_p90": float(_median(p90_new) - _median(p90_cur)),
                    "d_metric": float((m_new - m_cur) / m_cur)
                    if m_cur > 0 else 0.0,
                    "error": None})
    return out


def _textbook_candidates(base: dict) -> list:
    from opsr.lab.batch import kind_of
    if kind_of(base) == "v4":
        try:
            from opsr.work.hooks import textbook_candidates as _tc
            cands = _tc(base)
            return [{"id": c.get("id", "tb%d" % i),
                     "patch": dict(c.get("patch", {}) or {})}
                    for i, c in enumerate(list(cands or []))]
        except Exception:
            pass
    try:
        from opsr.lab.batch import legacy_textbook as _lt
        patches = _lt(base)
        return [{"id": "tb%d" % i, "patch": dict(p or {})}
                for i, p in enumerate(patches)]
    except Exception:
        return [{"id": "tb0", "patch": {}}]


def best_textbook(base: dict, calibration: dict, candidates=None,
                  workers=None) -> dict:
    """Pick the best textbook rule on training days; test it on held-out."""
    from opsr.lab.batch import run_many

    check_gate(base, calibration or {})
    knob = dict((calibration or {}).get("knob", {}) or {})
    knob = {k: knob[k] for k in ("shelf_s_per_line", "setup_s",
                                 "walk_m_per_s") if k in knob}
    sets = day_sets(base)
    train = list(sets.get("training") or [])
    held = list(sets.get("held_out") or [])
    if candidates is None:
        raw = _textbook_candidates(base)
        candidates = [{"id": c["id"], "patch": c["patch"],
                       "one_off": _one_off(base, c["patch"])} for c in raw]
        candidates.append({"id": "current", "patch": {},
                           "one_off": _one_off(base, {})})
    else:
        candidates = list(candidates)
    # Training scores for the current way.
    cur_res = run_many([{"config": base, "day": r, "knob": knob}
                        for r in train], workers=workers)
    cur_scores = [r.get("score", {}) for r in cur_res]
    cur_p90 = _median([float(s.get("lead_p90_min", 0.0)) for s in cur_scores])
    try:
        weeks = int((base.get("money") or {}).get("weeks_per_year", 50))
    except Exception:
        weeks = 50
    try:
        from opsr.lab.money import one_off_hours as _ooh, weekly_hours as _wh
        cal = {"days_per_week": int((base.get("money") or {}).get(
            "days_per_week", 5)),
               "day_mix": dict((base.get("money") or {}).get("day_mix", {}))}
        people = _people_present(base)
    except Exception:
        cal, weeks, people = None, 50, 3
    ranked = []
    for cand in candidates:
        patch = dict(cand.get("patch", {}) or {})
        try:
            new_cfg = _patched_config(base, patch)
        except Exception:
            continue
        res = run_many([{"config": new_cfg, "day": r, "knob": knob}
                        for r in train], workers=workers)
        if any(r.get("error") for r in res):
            continue
        scores = [r.get("score", {}) for r in res]
        med_p90 = _median([float(s.get("lead_p90_min", 0.0)) for s in scores])
        if med_p90 > cur_p90 + 15.0 + 1e-9:
            continue
        late_sum = sum(float(s.get("late_orders", 0.0)) for s in scores)
        save = {t: [] for t in DAY_TYPES}
        for ref, cs, ns in zip(train, cur_scores, scores):
            save[_day_type(ref)].append(float(cs.get("picker_hours", 0.0))
                                       - float(ns.get("picker_hours", 0.0)))
        try:
            hw = _wh(save, cal)
            oo = cand.get("one_off") or _one_off(base, patch)
            hrs = _ooh(oo.get("items_moved", 0), people,
                       oo.get("changed_rules", 0))
            key2 = -(float(hw["point"]) * weeks - float(hrs))
        except Exception:
            key2 = 0.0
        ranked.append((float(late_sum), float(key2), cand, scores))
    ranked.sort(key=lambda r: (r[0], r[1]))
    if not ranked:
        return {"id": None, "patch": {}, "verified": False,
                "textbook_ok": False, "rows": [], "judge": None}
    _, _, winner, _ = ranked[0]
    # Held-out verdict for the winner (tests 1, 2 and 4 only).
    patch = dict(winner.get("patch", {}) or {})
    try:
        new_cfg = _patched_config(base, patch)
    except Exception:
        return {"id": winner.get("id"), "patch": patch, "verified": False,
                "textbook_ok": False, "rows": [], "judge": None}
    jobs = []
    for ref in held:
        jobs.append({"config": base, "day": ref, "knob": knob})
    for ref in held:
        jobs.append({"config": new_cfg, "day": ref, "knob": knob})
    res = run_many(jobs, workers=workers)
    cur_rs, new_rs = res[:len(held)], res[len(held):]
    rows = []
    for ref, rc, rn in zip(held, cur_rs, new_rs):
        cs, ns = rc.get("score", {}) or {}, rn.get("score", {}) or {}
        br = _breaches(cs, ns)
        rows.append({"day": ref, "type": _day_type(ref), "cur": cs,
                     "new": ns, "win": bool(_win(cs, ns, br)),
                     "breaches": list(br)})
    due = sum(int(r["cur"].get("n_orders_due", 0) or 0) for r in rows)
    oo = winner.get("one_off") or _one_off(base, patch)
    try:
        from opsr.lab.money import one_off_hours as _ooh2
        hrs = _ooh2(oo.get("items_moved", 0), people,
                    oo.get("changed_rules", 0))
    except Exception:
        hrs = 0.0
    verdict = judge(rows, None, -float(hrs), textbook_ok=False, due=due,
                    training_only=bool(oo.get("training_only", True)))
    t = verdict["tests"]
    ok = bool(t["t1"]["passed"] and t["t2"]["passed"] and t["t4"]["passed"])
    return {"id": winner.get("id"), "patch": patch, "verified": bool(ok),
            "textbook_ok": bool(ok), "rows": rows, "judge": verdict,
            "one_off": oo}


def _people_present(config: dict) -> int:
    try:
        crew = config.get("crew", {}) or {}
        return int(crew.get("pickers", 3))
    except Exception:
        return 3


def verify_many(base: dict, proposals: list, calibration: dict,
                textbook=None, workers=None, progress_cb=None,
                sensitivity_for=None, goal="everything") -> dict:
    """Verify proposals on held-out days with money and sensitivity."""
    from opsr.lab.batch import run_many
    from opsr.lab.money import money as _money
    from opsr.lab.money import one_off_hours as _ooh
    from opsr.lab.money import weekly_hours as _wh

    grow = _goal_row(goal)
    check_gate(base, calibration or {})
    knob = dict((calibration or {}).get("knob", {}) or {})
    knob = {k: knob[k] for k in ("shelf_s_per_line", "setup_s",
                                 "walk_m_per_s") if k in knob}
    sets = day_sets(base)
    held = list(sets.get("held_out") or [])
    interval = (calibration or {}).get("interval", None)
    if grow is not None:
        textbook = None
    elif textbook is None:
        textbook = best_textbook(base, calibration, workers=workers)
    tb_rows = list((textbook or {}).get("rows", []) or [])
    tb_ok = bool((textbook or {}).get("textbook_ok", False))
    # Base held-out scores once.
    base_res = run_many([{"config": base, "day": r, "knob": knob}
                         for r in held], workers=workers)
    base_scores = [r.get("score", {}) for r in base_res]
    try:
        cal = {"days_per_week": int((base.get("money") or {}).get(
            "days_per_week", 5)),
               "day_mix": dict((base.get("money") or {}).get("day_mix", {}))}
        wage = (base.get("money") or {}).get("wage_per_hour", None)
        weeks = int((base.get("money") or {}).get("weeks_per_year", 50))
        people = _people_present(base)
    except Exception:
        cal, wage, weeks, people = {"days_per_week": 5, "day_mix": {}}, None, 50, 3
    results = []
    total = max(1, len(list(proposals or [])))
    for idx, prop in enumerate(list(proposals or [])):
        pid = _proposal_id(prop, idx)
        patch = _proposal_patch(prop)
        oo = (prop.get("one_off", None) if isinstance(prop, dict) else None
              ) or _one_off(base, patch)
        try:
            new_cfg = _patched_config(base, patch)
        except Exception as exc:
            results.append({"id": pid, "level": (calibration or {}).get(
                "level", ""), "verified": False, "recommend": "none",
                "reason": "could not simulate",
                "tests": judge([], [], 0.0, textbook_ok=False, due=0,
                               training_only=True)["tests"],
                "rows": [], "grid": _grid_marks([]),
                "across": _across([]),
                "money": _money({"point": 0.0, "low": 0.0, "high": 0.0},
                                wage, 0.0, weeks),
                "sensitivity": None, "sentences": [], "error": "%s" % (exc,)})
            continue
        jobs = [{"config": new_cfg, "day": r, "knob": knob} for r in held]
        new_res = run_many(jobs, workers=workers)
        if any(r.get("error") for r in new_res):
            err = next((r.get("error") for r in new_res if r.get("error")),
                       "could not simulate")
            results.append({"id": pid, "level": (calibration or {}).get(
                "level", ""), "verified": False, "recommend": "none",
                "reason": "could not simulate",
                "tests": judge([], [], 0.0, textbook_ok=False, due=0,
                               training_only=True)["tests"],
                "rows": [], "grid": _grid_marks([]),
                "across": _across([]),
                "money": _money({"point": 0.0, "low": 0.0, "high": 0.0},
                                wage, 0.0, weeks),
                "sensitivity": None, "sentences": [], "error": str(err)})
            continue
        rows = []
        save = {t: [] for t in DAY_TYPES}
        late_save = {t: [] for t in DAY_TYPES}
        over_save = {t: [] for t in DAY_TYPES}
        for ref, cs, rn in zip(held, base_scores,
                               [r.get("score", {}) for r in new_res]):
            ns = rn or {}
            br = _breaches(cs, ns, goal)
            rows.append({"day": ref, "type": _day_type(ref), "cur": cs,
                         "new": ns, "win": bool(_win(cs, ns, br, goal)),
                         "breaches": list(br)})
            save[_day_type(ref)].append(float(cs.get("picker_hours", 0.0))
                                       - float(ns.get("picker_hours", 0.0)))
            late_save[_day_type(ref)].append(
                float(cs.get("late_orders", 0.0))
                - float(ns.get("late_orders", 0.0)))
            over_save[_day_type(ref)].append(
                float(cs.get("overtime_hours", 0.0))
                - float(ns.get("overtime_hours", 0.0)))
        due = sum(int(r["cur"].get("n_orders_due", 0) or 0) for r in rows)
        hw = _wh(save, cal)
        late_hw = _wh(late_save, cal)
        over_hw = _wh(over_save, cal)
        hrs = _ooh(oo.get("items_moved", 0), people,
                   oo.get("changed_rules", 0))
        mon = _money(hw, wage, hrs, weeks,
                     {"late_orders_avoided_per_week": float(
                         late_hw["point"]),
                      "overtime_h_avoided_per_week": float(over_hw["point"])})
        net = float(mon["net_year_one_hours"]["point"])
        verdict = judge(rows, tb_rows, net, textbook_ok=tb_ok, due=due,
                        training_only=bool(oo.get("training_only", True)),
                        goal=goal)
        sens = None
        if sensitivity_for is not None and pid == sensitivity_for and verdict[
                "recommend"] == "proposal":
            sens = _sensitivity(base, patch, calibration, held, cal, wage,
                                weeks)
        results.append({"id": pid, "level": (calibration or {}).get(
            "level", ""), "verified": bool(verdict["verified"]),
            "recommend": verdict["recommend"], "reason": verdict["reason"],
            "tests": verdict["tests"], "rows": rows,
            "grid": _grid_marks(rows), "across": _across(rows),
            "money": mon, "sensitivity": sens, "sentences": [],
            "error": None})
        if progress_cb is not None:
            try:
                progress_cb(len(results), total)
            except Exception:
                pass
    return {"base": {"scores": base_scores, "days": list(held)},
            "textbook": textbook, "results": results}


def _sensitivity(base: dict, patch: dict, calibration: dict, held: list,
                 cal: dict, wage, weeks: int) -> dict | None:
    from opsr.lab.batch import run_many
    from opsr.lab.money import money as _money
    from opsr.lab.money import weekly_hours as _wh

    interval = (calibration or {}).get("interval", None)
    hi = None
    try:
        hi = float((interval or {}).get("hi")) if interval else None
    except (TypeError, ValueError):
        hi = None
    knob = {"walk_m_per_s": 1.3}
    if hi is not None:
        knob["shelf_s_per_line"] = float(hi)
    else:
        knob.update({k: v for k, v in ((calibration or {}).get("knob", {})
                                       or {}).items()
                     if k in ("shelf_s_per_line",)})
        knob["walk_m_per_s"] = 1.3
    try:
        new_cfg = _patched_config(base, patch)
    except Exception:
        return None
    cur_res = run_many([{"config": base, "day": r, "knob": knob}
                        for r in held], workers=0)
    new_res = run_many([{"config": new_cfg, "day": r, "knob": knob}
                        for r in held], workers=0)
    save = {t: [] for t in DAY_TYPES}
    for ref, rc, rn in zip(held, cur_res, new_res):
        cs, ns = rc.get("score", {}) or {}, rn.get("score", {}) or {}
        save[_day_type(ref)].append(float(cs.get("picker_hours", 0.0))
                                   - float(ns.get("picker_hours", 0.0)))
    hw = _wh(save, cal)
    return {"hours_per_week": dict(hw),
            "sentence": "At faster walking the weekly gain is %.1f h." % (
                float(hw.get("point", 0.0)),)}

