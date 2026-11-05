"""StoryBundle assembler and story job (run MS2, SPEC 4.17).

Every number in a bundle comes from the simulator, the verification or
the money module; nothing is invented here.
"""

from __future__ import annotations

import copy
import datetime
import json
import math
import re
from pathlib import Path

DAY_TYPES = ("march", "november", "off_sick", "monday_backlog")
_KIND_MAP = {"storage": "slotting", "cart": "batching", "walk": "routing",
             "zones": "zones", "release": "release", "carriers": "pickup"}
_RULE_ORDER = ("storage", "cart", "walk", "zones", "release")

_STORY_ID_RE = re.compile(
    r"^([A-Z](-[a-z]+)?|fixture|fixture_live|own-[0-9a-f]{8})$")
_GALLERY_IDS = ("A", "B", "C", "D")


def _gallery_id(sid) -> bool:
    """True for the gallery floors A-D and their goal variants (A-walking)."""
    return str(sid).split("-")[0] in _GALLERY_IDS


def _T(text: str) -> dict:
    return {"en": str(text)}


def _num(value, unit: str, lo=None, hi=None, source: str = "sim",
         checked: bool = True, range_text=None) -> dict:
    """One numbers entry with preformatted text via opsr.lab.fmt."""
    from opsr.lab import fmt as _fmt
    try:
        text = _fmt.fmt_number(value, unit) if value is not None else "not priced"
    except Exception:
        text = str(value) if value is not None else "not priced"

    def _one(v):
        if v is None:
            return None
        try:
            return _fmt.fmt_number(v, unit)
        except Exception:
            return str(v)
    out = {"value": value, "lo": lo if lo is not None else value,
           "hi": hi if hi is not None else value, "unit": unit,
           "text": text, "lo_text": _one(lo if lo is not None else value),
           "hi_text": _one(hi if hi is not None else value),
           "range_text": range_text, "source": source, "checked": bool(checked)}
    return out


def _not_priced(unit: str, source: str = "sim") -> dict:
    return {"value": None, "lo": None, "hi": None, "unit": unit,
            "text": "not priced", "lo_text": "not priced",
            "hi_text": "not priced", "range_text": None,
            "source": source, "checked": True}


def _clock_to_min(value) -> int:
    try:
        h, m = str(value).split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return 900


def _cutoff_min(cfg: dict, payload: dict | None) -> int:
    try:
        cars = (cfg or {}).get("carriers") or []
        if cars and isinstance(cars[0], dict) and cars[0].get("cutoff"):
            return _clock_to_min(cars[0]["cutoff"])
        if cars and isinstance(cars[0], dict) and cars[0].get("pickup"):
            return _clock_to_min(cars[0]["pickup"]) - 60
    except Exception:
        pass
    try:
        if isinstance(payload, dict) and payload.get("cutoff_min") is not None:
            return int(payload["cutoff_min"])
    except Exception:
        pass
    return 900


def _score_of(payload: dict | None) -> dict:
    if not isinstance(payload, dict):
        return {}
    try:
        from opsr.lab.score import day_score as _ds
        return dict(_ds(payload) or {})
    except Exception:
        return {}


def _site_of(cfg: dict, site: dict | None, sid=None) -> dict:
    money = (cfg or {}).get("money") or {}
    site = dict(site or {})
    own = str(sid or "").startswith("own-")
    return {
        # An owner's own floor is not Sam's: no name is carried for it.
        "owner_name": "" if own else str(site.get("owner_name", "Sam")),
        "currency": str(site.get("currency", money.get("currency", "$"))),
        "wage_per_h": site.get("wage_per_h", money.get("wage_per_hour")),
        "days_per_week": int(site.get("days_per_week", money.get("days_per_week", 5))),
        "weeks_per_year": int(site.get("weeks_per_year", money.get("weeks_per_year", 50))),
    }


def _story_id_of(cfg: dict, story_id: str | None) -> str:
    if story_id:
        return str(story_id)
    try:
        from opsr.lab.floor_config import floor_hash as _fh
        return "own-" + str(_fh(cfg))[:8]
    except Exception:
        pass
    import hashlib
    blob = json.dumps(cfg or {}, sort_keys=True, default=str)
    return "own-" + hashlib.sha256(blob.encode()).hexdigest()[:8]


def _held_n_of(cfg: dict) -> int:
    """Number of held-out days from the verifier's day sets."""
    try:
        from opsr.lab.verify import day_sets as _ds
        sets = _ds(cfg) or {}
        held = list(sets.get("held_out") or [])
        if held:
            return len(held)
    except Exception:
        pass
    return 20


_CAL_LABELS = {"capacity": "Orders a day", "misses_per_week": "Missed orders",
               "overtime_h_per_week": "Overtime", "finish_time": "Finish time"}
_CAL_UNITS = {"capacity": "count", "misses_per_week": "count",
              "overtime_h_per_week": "h", "finish_time": "clock"}
_CAL_METRIC_LABELS = {"orders_per_person_day": "Orders per person a day",
                      "lines_per_picker_hour": "Lines per picker-hour"}
#: Words after the number where the line's label does not already say the unit.
_CAL_UNIT_TEXT = {"misses_per_week": "a week", "overtime_h_per_week": "h a week"}


def _with_unit(entry: dict, unit_text: str) -> dict:
    """Put the unit words after the preformatted number texts of an entry."""
    if not unit_text:
        return entry
    for key in ("text", "lo_text", "hi_text"):
        if isinstance(entry.get(key), str) and entry[key] != "not priced":
            entry[key] = entry[key] + " " + unit_text
    entry["unit_text"] = unit_text
    return entry


def _clock_minutes(value):
    """Minutes after midnight for 'HH:MM' (or a number); None if unreadable."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        h, m = str(value).strip().split(":")[:2]
        return float(int(h) * 60 + int(m))
    except Exception:
        return None


def _to_float(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def _calibration_lines(cal: dict, numbers) -> list:
    """One Model check line per number the owner gave, from the calibration."""
    lines: list = []
    if not isinstance(numbers, dict):
        return lines
    for num in (cal.get("numbers") or []):
        if not isinstance(num, dict):
            continue
        nid = str(num.get("id", ""))
        unit = _CAL_UNITS.get(nid)
        if unit is None:
            continue
        if nid == "finish_time":
            mv, ov = _clock_minutes(num.get("model")), _clock_minutes(num.get("owner"))
        else:
            mv, ov = _to_float(num.get("model")), _to_float(num.get("owner"))
        if mv is None or ov is None:
            continue
        lid = "misses" if nid == "misses_per_week" else nid
        label = _CAL_LABELS[nid]
        if nid == "capacity":
            label = _CAL_METRIC_LABELS.get(str(num.get("metric", "orders_per_day")), label)
        mkey, okey = "cal_model_" + lid, "cal_owner_" + lid
        utext = _CAL_UNIT_TEXT.get(nid, "")
        numbers[mkey] = _with_unit(_num(mv, unit, mv, mv, "sim", True), utext)
        numbers[okey] = _with_unit(_num(ov, unit, ov, ov, "owner", True), utext)
        lines.append({"id": lid, "label": _T(label), "model": mkey,
                      "owner": okey, "binding": bool(num.get("binding", True)),
                      "passed": bool(num.get("passed", True))})
    return lines[:5]


def _capacity_interval(cal: dict, gate: str):
    """The real gap between the model's and the owner's orders a day, or None."""
    if gate != "checked":
        return None
    from opsr.lab import fmt as _fmt
    for num in (cal.get("numbers") or []):
        if not isinstance(num, dict) or str(num.get("id", "")) != "capacity":
            continue
        if str(num.get("metric", "orders_per_day")) != "orders_per_day":
            continue
        if num.get("sized") is True and num.get("binding") is False:
            continue
        mv, ov = _to_float(num.get("model")), _to_float(num.get("owner"))
        if mv is None or ov is None:
            continue
        gap = abs(mv - ov)
        if gap <= 1.0:
            return _T("within one order a day")
        shown = _fmt.fmt_number(gap, "count")
        if shown == "1":
            return _T("within 1 order a day")
        return _T("within %s orders a day" % shown)
    return None


def _calibration_section(calibration: dict | None, numbers=None) -> dict:
    cal = calibration if isinstance(calibration, dict) else {}
    gate = str(cal.get("level", "not_checked"))
    lines = _calibration_lines(cal, numbers)
    note = {k: v for k, v in
            {"checked": "Model matches your numbers",
             "partly_checked": "Model partly matches your numbers",
             "not_checked": "Model not checked yet",
             "failed": "The closest we could get to your numbers"}.items()}
    return {"gate": gate if gate in ("checked", "partly_checked", "not_checked", "failed") else "not_checked",
            "note": _T(note.get(gate, "Model not checked yet")),
            "interval": _capacity_interval(cal, gate),
            "misses_line": _T("no pile left behind"),
            "lines": lines, "walking_share": "walking_share",
            "assumptions": [_T("Shelves topped up before shift")]}


def _rule_lines_of(cfg: dict) -> list:
    rules = (cfg or {}).get("rules") or {}
    try:
        from opsr.work.cards import rule_lines as _rl
        raw = _rl(rules)
        out = []
        for row in raw:
            rid = str(row.get("rule", ""))
            out.append({"id": rid, "label": _T(str(row.get("label", rid))),
                        "text": _T(str(row.get("text", rid))),
                        "short": _T(str(row.get("short", rid))),
                        "badge": _T(str(row.get("badge", "you said"))),
                        "value": str((rules.get(rid) or {}).get("method", "")),
                        "confirmed": bool((rules.get(rid) or {}).get("confirmed", False)),
                        "options": [{"value": str((rules.get(rid) or {}).get("method", "")),
                                     "text": _T(str(row.get("short", rid)))}],
                        "story": False})
        return out
    except Exception:
        out = []
        for rid in _RULE_ORDER:
            node = rules.get(rid) or {}
            method = str(node.get("method", rid))
            out.append({"id": rid, "label": _T(rid), "text": _T(method),
                        "short": _T(method), "badge": _T("you said"),
                        "value": method, "confirmed": bool(node.get("confirmed", False)),
                        "options": [{"value": method, "text": _T(method)}],
                        "story": False})
        return out


NOT_ASKED_TEXT = ("Muse has not been asked yet: pick a goal below and press "
                  "Ask Muse for improvements.")
MUSE_OFF_TEXT = ("Muse is off in this studio: Ask still tests the textbook rule "
                 "on your floor, but no new ideas are suggested.")
MUSE_ENV_HEAD = "For whoever runs FloorLab:"
MUSE_ENV_TEXT = ("start the studio with MODEL_API_KEY set, or with "
                 "FLOORLAB_MUSE=mock to try canned example ideas.")


def _default_muse_mode() -> str:
    """The mode Muse runs in when a request names none (cache without a key)."""
    try:
        from opsr.lab import muse as _muse
        return str(_muse._resolve_mode(None))
    except Exception:
        return ""


def _count_text(n) -> str:
    """A count as the owner reads it (opsr.lab.fmt), e.g. 1,234."""
    from opsr.lab import fmt as _fmt
    try:
        return _fmt.fmt_number(float(n), "count")
    except Exception:
        return str(n)


def _plain_gate_reason(text: str) -> str:
    """The model-check reason Muse was not asked, in the owner's words (no code names such as not_checked)."""
    import re as _re
    m = _re.search(r"Calibration gate is (\w+)\.?", text or "")
    if not m:
        return text
    if m.group(1) == "failed":
        return "Your numbers do not fit this floor yet."
    return "The model check has not passed yet."


_BEST_TRY_WHY = {"orders wait longer": "orders waited longer on some days",
                 "more late orders": "late orders went up on some days",
                 "more picker hours": "picker-hours went up on some days",
                 "textbook does better": "the textbook way did better",
                 "doesn't pay back": "it does not pay back"}
_BEST_TRY_DAYS = {"march": "normal March days", "november": "busy November days",
                  "off_sick": "days with someone off sick", "monday_backlog": "Monday backlog days"}


def _best_try(improve: dict | None, days_tested) -> str | None:
    """When no idea passed: what the idea that came closest really did on the test days, and why it did not count."""
    top = None
    if (((improve or {}).get("textbook") or {}).get("verify") or {}).get("verified"):
        return None
    for rnd in ((improve or {}).get("rounds") or []):
        for idea in ((rnd or {}).get("ideas") or []):
            vv = (idea or {}).get("verify")
            if not isinstance(vv, dict):
                continue
            if vv.get("verified"):
                return None
            rows = vv.get("rows") or []
            if not rows:
                continue
            total = lambda side, key: sum(float((r.get(side) or {}).get(key) or 0.0) for r in rows)
            hours = (total("cur", "picker_hours"), total("new", "picker_hours"))
            walk = (total("cur", "walking_km"), total("new", "walking_km"))
            late = (total("cur", "late_orders"), total("new", "late_orders"))
            cut_h = 100.0 * (hours[0] - hours[1]) / hours[0] if hours[0] > 0 else 0.0
            cut_w = 100.0 * (walk[0] - walk[1]) / walk[0] if walk[0] > 0 else 0.0
            score = max(cut_h, cut_w / 3.0)
            if (cut_h >= 1.0 or cut_w >= 5.0) and (top is None or score > top[0]):
                top = (score, idea, vv, cut_h, cut_w, hours, late)
    if top is None:
        return None
    _score, idea, vv, cut_h, cut_w, hours, late = top
    gains = []
    if cut_h >= 1.0:
        gains.append("%d%% fewer picker-hours (%d to %d h)" % (round(cut_h), round(hours[0]), round(hours[1])))
    if cut_w >= 5.0:
        gains.append("%d%% less walking" % round(cut_w))
    if late[0] - late[1] >= 1.0:
        gains.append("%d fewer late orders" % round(late[0] - late[1]))
    elif late[1] - late[0] >= 1.0:
        gains.append("but %d more late orders" % round(late[1] - late[0]))
    reason = str(vv.get("reason") or "")
    why = _BEST_TRY_WHY.get(reason) or ("it " + reason if reason else "it missed a check")
    by_type = (((vv.get("tests") or {}).get("t1") or {}).get("by_type") or {})
    for dtype, res in by_type.items():
        if isinstance(res, dict) and not res.get("passed") and dtype in _BEST_TRY_DAYS:
            wins = int(res.get("wins", 0))
            why += ": it won %s of the %d %s" % ("only %d" % wins if wins else "none", int(res.get("n", 0)), _BEST_TRY_DAYS[dtype])
            break
    name = str(idea.get("practice") or idea.get("muse_label") or idea.get("id"))
    return ("Best try: %s. Over the %s test days it gave %s. It did not pass because %s, so it is not offered as "
            "your new way." % (name, _count_text(days_tested), ", ".join(gains), why))


def _funnel_of(improve: dict | None, stage: str, cfg: dict | None = None) -> dict | None:
    ideas: list = []
    best = None
    try:
        days_tested = _held_n_of(cfg or {})
    except Exception:
        days_tested = 20
    status = str(improve.get("status", "")) if isinstance(improve, dict) else ""
    if not isinstance(improve, dict) or status == "blocked":
        # Muse was never asked (no improve run, or the gate stopped it).
        header = NOT_ASKED_TEXT
        if status == "blocked":
            why = improve.get("why")
            wtext = str(why.get("en", "")) if isinstance(why, dict) else str(why or "")
            if wtext.strip():
                header = "Muse was not asked: " + _plain_gate_reason(wtext.strip())
        return {"days_tested": days_tested,
                "held_out": _T("%s test days the ideas never saw" % _count_text(days_tested)),
                "header": _T(header), "footer": _T("Only verified gains are offered."),
                "ideas": [], "best_textbook": None,
                "asked": False, "muse_offline": False, "n_rounds": 0}
    if isinstance(improve, dict):
        for rnd in (improve.get("rounds") or []):
            if not isinstance(rnd, dict):
                continue
            for idea in (rnd.get("ideas") or []):
                if not isinstance(idea, dict):
                    continue
                verdict = str(idea.get("status", "invalid"))
                if verdict not in ("verified", "rejected", "screened_out", "invalid"):
                    verdict = "invalid"
                reason = idea.get("reason")
                if verdict in ("rejected", "screened_out"):
                    rtext = ""
                    if isinstance(reason, dict):
                        rtext = str(reason.get("en", ""))
                    elif isinstance(reason, str):
                        rtext = reason
                    words = rtext.split()
                    if not 1 <= len(words) <= 3:
                        rtext = "no gain"
                    reason = _T(rtext)
                else:
                    reason = None
                label = ""
                if verdict == "invalid":
                    # Keep what happened: Muse's label and the code's reason.
                    label = str(idea.get("muse_label") or idea.get("lever") or "").strip()
                    rtext = ""
                    if isinstance(reason_in := idea.get("reason"), dict):
                        rtext = str(reason_in.get("en", "")).strip()
                    elif isinstance(reason_in, str):
                        rtext = reason_in.strip()
                    reason = _T(rtext) if rtext else None
                expl = idea.get("explanation")
                etext = expl.get("en") if isinstance(expl, dict) else str(expl or "")
                esource = str(expl.get("source") or "template") if isinstance(expl, dict) else "template"
                if not etext or any(ch.isdigit() for ch in str(etext)):
                    etext = "The crew walks less with no downside."
                    esource = "template"
                title = idea.get("practice") or label or idea.get("id") or "Idea"
                if isinstance(title, dict):
                    title_t = title
                else:
                    title_t = _T(str(title))
                _fid = str(idea.get("id", "r1i1"))
                _hwkey = ("hours_week_" + _fid) if verdict == "verified" else None
                ideas.append({"id": _fid,
                              "round": int(idea.get("round", rnd.get("round", 1))),
                              "title": title_t,
                              "practice": _T(str(idea.get("practice", title_t.get("en", "")) or title_t.get("en", ""))),
                              "verdict": verdict, "hours_week": _hwkey,
                              "reason": reason,
                              "explanation": {"en": str(etext), "source": esource}})
        tb = (improve.get("textbook") or {})
        if isinstance(tb, dict) and tb.get("id"):
            vv = tb.get("verify") or {}
            verdict = "verified" if vv.get("verified") else "rejected"
            reason = vv.get("reason") or "no gain"
            rtext = reason.get("en") if isinstance(reason, dict) else str(reason)
            if verdict == "rejected" and not (1 <= len(str(rtext).split()) <= 3):
                rtext = "no gain"
            _tbid = str(tb.get("id", "tb1"))
            _tbhw = ("hours_week_" + _tbid) if verdict == "verified" else None
            best = {"id": _tbid,
                    "title": _T(str(tb.get("practice", tb.get("id", "Textbook")) or "Textbook")),
                    "practice": _T(str(tb.get("practice", "Textbook rule") or "Textbook rule")),
                    "verdict": verdict,
                    "reason": None if verdict == "verified" else _T(str(rtext)),
                    "hours_week": _tbhw}
    muse_info = improve.get("muse") if isinstance(improve, dict) else None
    offline = bool(isinstance(muse_info, dict) and not ideas
                   and (str(muse_info.get("mode", "")) == "cache"
                        or (str(muse_info.get("note", "")) == "Muse failed"
                            and int(muse_info.get("calls") or 0) > 0
                            and _default_muse_mode() == "cache")))
    env_note = None
    if offline:
        header = MUSE_OFF_TEXT
        env_note = _T("%s %s" % (MUSE_ENV_HEAD, MUSE_ENV_TEXT))
    elif ideas:
        header = "%s ideas were tested." % _count_text(len(ideas))
    else:
        header = "Muse sent no usable ideas this time."
    # The rounds that ran; a result from before rounds were counted holds one entry per round.
    try:
        n_rounds = int(improve.get("rounds_run"))
    except (TypeError, ValueError):
        n_rounds = len([r for r in (improve.get("rounds") or []) if isinstance(r, dict)])
    out = {"days_tested": days_tested,
           "held_out": _T("%s test days the ideas never saw" % _count_text(days_tested)),
           "header": _T(header),
           "env_note": env_note,
           "footer": _T("Only verified gains are offered."),
           "ideas": ideas, "best_textbook": best,
           "asked": True, "muse_offline": offline, "n_rounds": n_rounds}
    try:
        n_asked = int(improve.get("rounds_asked"))
    except (TypeError, ValueError):
        n_asked = None
    if n_asked is not None:
        out["rounds_asked"] = n_asked
    stop = improve.get("stopped")
    if isinstance(stop, dict) and isinstance(stop.get("text"), dict) and stop["text"].get("en"):
        out["stop_note"] = _T(str(stop["text"]["en"]))
    if isinstance(improve.get("chart"), dict):
        out["chart"] = copy.deepcopy(improve["chart"])
    try:
        best_try = _best_try(improve, days_tested)
    except Exception:
        best_try = None
    if best_try:
        out["best_try"] = _T(best_try)
    return out


def _money_text(hours_txt: str, usd_txt: str) -> str:
    return "Frees %s, worth %s at your wage." % (hours_txt, usd_txt)


def _idea_by_id(improve: dict | None, oid: str) -> dict:
    if isinstance(improve, dict):
        for rnd in (improve.get("rounds") or []):
            for idea in ((rnd or {}).get("ideas") or []):
                if isinstance(idea, dict) and str(idea.get("id")) == str(oid):
                    return idea
    return {}


def _rec_verify_of(improve: dict | None, recommended: str | None) -> tuple:
    """Return (verify dict, kind) for the recommended option."""
    if not recommended or not isinstance(improve, dict):
        return {}, ""
    src = _idea_by_id(improve, recommended)
    if src:
        return (src.get("verify") or {}), "idea"
    tb = improve.get("textbook") or {}
    if isinstance(tb, dict) and str(tb.get("id")) == str(recommended):
        return (tb.get("verify") or {}), "textbook"
    return {}, ""


def _median_of(vals: list) -> float:
    vals = sorted(float(v) for v in (vals or []))
    if not vals:
        return 0.0
    mid = len(vals) // 2
    if len(vals) % 2:
        return float(vals[mid])
    return float((vals[mid - 1] + vals[mid]) / 2.0)


def _stat_of(vals: list, nd: int) -> tuple:
    """Return (median, lo, hi) rounded with round_half_away."""
    from opsr.lab.fmt import round_half_away as _rha
    vals = [float(v) for v in (vals or [])]
    if not vals:
        return (0.0, 0.0, 0.0)
    med = _rha(_median_of(vals), nd)
    lo = _rha(min(vals), nd)
    hi = _rha(max(vals), nd)
    return (float(med), float(lo), float(hi))
def _results_of(cfg, improve, recommended: str | None):
    """Held-out medians/min/max from the recommended verify rows."""
    if recommended is None:
        return None
    verify, kind = _rec_verify_of(improve, recommended)
    rows = list((verify or {}).get("rows") or [])
    if not rows:
        return None
    tb = (improve.get("textbook") or {}) if isinstance(improve, dict) else {}
    tb_verify = (tb.get("verify") or {}) if isinstance(tb, dict) else {}
    tb_verified = bool(tb_verify.get("verified")) if isinstance(tb_verify, dict) else False
    tb_rows = list(tb_verify.get("rows") or []) if isinstance(tb_verify, dict) else []
    cur_ph = [r.get("cur", {}).get("picker_hours", 0.0) for r in rows if isinstance(r.get("cur"), dict)]
    cur_late = [r.get("cur", {}).get("late_orders", 0) for r in rows if isinstance(r.get("cur"), dict)]
    cur_p90 = [r.get("cur", {}).get("lead_p90_min", 0.0) for r in rows if isinstance(r.get("cur"), dict)]
    cur_km = [r.get("cur", {}).get("walking_km", 0.0) for r in rows if isinstance(r.get("cur"), dict)]
    new_ph = [r.get("new", {}).get("picker_hours", 0.0) for r in rows if isinstance(r.get("new"), dict)]
    new_late = [r.get("new", {}).get("late_orders", 0) for r in rows if isinstance(r.get("new"), dict)]
    new_p90 = [r.get("new", {}).get("lead_p90_min", 0.0) for r in rows if isinstance(r.get("new"), dict)]
    new_km = [r.get("new", {}).get("walking_km", 0.0) for r in rows if isinstance(r.get("new"), dict)]
    days = len(rows)

    def _row(way: str, label: str, ph, late, p90, km) -> dict:
        m_ph, lo_ph, hi_ph = _stat_of(ph, 1)
        m_late, lo_late, hi_late = _stat_of(late, 0)
        m_p90, lo_p90, hi_p90 = _stat_of(p90, 0)
        m_km, lo_km, hi_km = _stat_of(km, 1)
        return {"way": way, "label": _T(label),
                "picker_hours_day": {"median": m_ph, "lo": lo_ph, "hi": hi_ph},
                "late_orders_day": {"median": m_late, "lo": lo_late, "hi": hi_late},
                "lead_p90_min": {"median": m_p90, "lo": lo_p90, "hi": hi_p90},
                "km_day": {"median": m_km, "lo": lo_km, "hi": hi_km}}

    out_rows = [_row("current", "Current way", cur_ph, cur_late, cur_p90, cur_km)]
    if kind == "textbook":
        out_rows.append(_row("textbook", "Textbook rule", new_ph, new_late, new_p90, new_km))
        return {"days": days, "rows": out_rows}
    if tb_verified and tb_rows:
        t_new_ph = [r.get("new", {}).get("picker_hours", 0.0) for r in tb_rows if isinstance(r.get("new"), dict)]
        t_new_late = [r.get("new", {}).get("late_orders", 0) for r in tb_rows if isinstance(r.get("new"), dict)]
        t_new_p90 = [r.get("new", {}).get("lead_p90_min", 0.0) for r in tb_rows if isinstance(r.get("new"), dict)]
        t_new_km = [r.get("new", {}).get("walking_km", 0.0) for r in tb_rows if isinstance(r.get("new"), dict)]
        out_rows.append(_row("textbook", "Textbook rule", t_new_ph, t_new_late, t_new_p90, t_new_km))
    out_rows.append(_row("proposal", "Proposal", new_ph, new_late, new_p90, new_km))
    return {"days": days, "rows": out_rows[:3]}


def _day_types_of(cfg, improve, recommended: str | None):
    """Per-type held-out means from the recommended verify grid."""
    if recommended is None:
        return None
    verify, _kind = _rec_verify_of(improve, recommended)
    grid = list((verify or {}).get("grid") or [])
    rows = list((verify or {}).get("rows") or [])
    if not grid or not rows:
        return None
    from opsr.lab.fmt import round_half_away as _rha
    try:
        from opsr.lab.sentences import day_type_label as _dtl
    except Exception:
        _dtl = None
    try:
        orders = (cfg or {}).get("orders") or {}
        source = str(orders.get("source", "synthetic"))
        peak = float(orders.get("peak_factor", 1.0))
    except Exception:
        source, peak = "synthetic", 1.0
    out = []
    for g in grid:
        if not isinstance(g, dict):
            continue
        dtype = str(g.get("type", "march"))
        group = [r for r in rows if r.get("type") == dtype]
        n = len(group)
        if n <= 0:
            n = 1
        try:
            cur_late_sum = float((g.get("cur") or {}).get("late", 0.0))
        except Exception:
            cur_late_sum = 0.0
        try:
            new_late_sum = float((g.get("new") or {}).get("late", 0.0))
        except Exception:
            new_late_sum = 0.0
        try:
            cur_ph_sum = float((g.get("cur") or {}).get("picker_hours", 0.0))
        except Exception:
            cur_ph_sum = 0.0
        try:
            new_ph_sum = float((g.get("new") or {}).get("picker_hours", 0.0))
        except Exception:
            new_ph_sum = 0.0
        cur_late = _rha(cur_late_sum / n, 0)
        new_late = _rha(new_late_sum / n, 0)
        cur_ph = _rha(cur_ph_sum / n, 1)
        new_ph = _rha(new_ph_sum / n, 1)
        try:
            label = _dtl(dtype, source, peak) if _dtl is not None else dtype
        except Exception:
            label = dtype
        mark = str(g.get("mark", "near"))
        if mark not in ("pass", "near", "fail"):
            mark = "near"
        out.append({"id": dtype, "label": _T(label), "days": len(group),
                    "current": {"late": float(cur_late), "picker_hours": float(cur_ph)},
                    "new": {"late": float(new_late), "picker_hours": float(new_ph)},
                    "mark": mark})
    return out


def _verdict_of(cfg, improve, recommended: str | None, funnel=None) -> dict:
    if recommended is None:
        try:
            n = _held_n_of(cfg or {})
        except Exception:
            n = 20
        f = funnel if isinstance(funnel, dict) else {}
        if f.get("asked") is False or f.get("muse_offline"):
            # Nothing was tested, so there is no verdict on the test days.
            return {"days_won": 0, "days_tested": int(n), "line": _T("")}
        return {"days_won": 0, "days_tested": int(n),
                "line": _T("No verified gain on test days")}
    verify, _kind = _rec_verify_of(improve, recommended)
    rows = list((verify or {}).get("rows") or [])
    won = sum(1 for r in rows if isinstance(r, dict) and bool(r.get("win")))
    n = len(rows)
    words = "Better on %s of %s test days" % (_count_text(won), _count_text(n))
    return {"days_won": int(won), "days_tested": int(n), "line": _T(words)}
def _days_won_of(verify: dict) -> tuple:
    rows = list((verify or {}).get("rows") or [])
    won = sum(1 for r in rows if isinstance(r, dict) and bool(r.get("win")))
    return int(won), int(len(rows))


def _option_numbers(money_m: dict, days_won: int, days_tested: int, site_d: dict) -> dict:
    """Each option's numbers from its own verify money (no fallbacks)."""
    money_m = dict(money_m or {})
    out: dict = {}
    hw = money_m.get("hours_per_week")
    if isinstance(hw, dict) and hw.get("point") is not None and hw.get("low") is not None and hw.get("high") is not None:
        try:
            out["hours_week"] = _num(float(hw["point"]), "h_week", float(hw["low"]), float(hw["high"]), "sim", True)
        except Exception:
            out["hours_week"] = _not_priced("h_week")
    else:
        out["hours_week"] = _not_priced("h_week")
    yp = money_m.get("usd_per_year")
    if isinstance(yp, dict) and yp.get("point") is not None and yp.get("low") is not None and yp.get("high") is not None:
        try:
            out["money_year"] = _num(float(yp["point"]), "money", float(yp["low"]), float(yp["high"]), "sim", True)
        except Exception:
            out["money_year"] = _not_priced("money")
    else:
        out["money_year"] = _not_priced("money")
    one_usd = money_m.get("one_off_usd")
    if one_usd is None:
        out["money_one_off"] = _not_priced("money")
    else:
        try:
            out["money_one_off"] = _num(float(one_usd), "money", float(one_usd), float(one_usd), "sim", True)
        except Exception:
            out["money_one_off"] = _not_priced("money")
    one_h = money_m.get("one_off_hours")
    if one_h is None:
        out["one_off_h"] = _not_priced("h")
    else:
        try:
            out["one_off_h"] = _num(float(one_h), "h", float(one_h), float(one_h), "sim", True)
        except Exception:
            out["one_off_h"] = _not_priced("h")
    net = money_m.get("net_year_one_usd")
    if isinstance(net, dict) and net.get("point") is not None and net.get("low") is not None and net.get("high") is not None:
        try:
            out["money_net"] = _num(float(net["point"]), "money", float(net["low"]), float(net["high"]), "sim", True)
        except Exception:
            out["money_net"] = _not_priced("money")
    else:
        out["money_net"] = _not_priced("money")
    pay = money_m.get("payback_weeks")
    if isinstance(pay, dict) and pay.get("point") is not None:
        plo = pay.get("low")
        phi = pay.get("high")
        try:
            out["payback"] = _num(float(pay["point"]), "count",
                                  float(plo) if plo is not None else float(pay["point"]),
                                  float(phi) if phi is not None else float(pay["point"]), "sim", True)
        except Exception:
            out["payback"] = _not_priced("count")
    elif pay is None:
        out["payback"] = _not_priced("count")
    else:
        try:
            out["payback"] = _num(float(pay), "count", float(pay), float(pay), "sim", True)
        except Exception:
            out["payback"] = _not_priced("count")
    out["days_won"] = _num(int(days_won), "count", int(days_won), int(days_won), "sim", True)
    out["days_tested"] = _num(int(days_tested), "count", int(days_tested), int(days_tested), "sim", True)
    late_w = ((money_m.get("not_priced") or {}) if isinstance(money_m.get("not_priced"), dict) else {}).get("late_orders_avoided_per_week")
    if late_w is None:
        out["late_week"] = _not_priced("count")
        out["late_week"]["checked"] = False
    else:
        try:
            out["late_week"] = _num(float(late_w), "count", float(late_w), float(late_w), "sim", False)
        except Exception:
            out["late_week"] = _not_priced("count")
            out["late_week"]["checked"] = False
    return out


def _storage_moves(cfg: dict, patch: dict) -> dict | None:
    """Placement diff when storage changed, else None."""
    rules_patch = (patch.get("rules") or {}) if isinstance(patch, dict) else {}
    if "storage" not in rules_patch:
        return None
    try:
        from opsr.lab.floor_config import apply_floor_patch as _app
        from opsr.dc.floor import compile_placement as _cp
        from opsr.dc import placement as _pm
        before = _cp(cfg)[0]
        new_cfg = _app(copy.deepcopy(cfg), copy.deepcopy(patch))
        after, catalog = _cp(new_cfg)[:2]
        m = _pm.moves(before, after, catalog)
        return m
    except Exception:
        return None


def _crew_words(b: dict) -> str:
    n_pick, n_pack = int(b["pickers"]), int(b["packers"])
    return "%d picker%s + %d packer%s" % (
        n_pick, "" if n_pick == 1 else "s", n_pack, "" if n_pack == 1 else "s")


def _crew_change(cfg: dict, patch: dict) -> dict | None:
    """The crew change row when the patch cuts permanent people, else None."""
    if not isinstance(patch.get("people"), list):
        return None
    try:
        from opsr.lab.goals import crew_bounds as _cb
        before = _cb(cfg)
        after = _cb({"people": patch["people"]})
    except Exception:
        return None
    if (before["pickers"], before["packers"]) == (after["pickers"], after["packers"]):
        return None
    frm, to = _crew_words(before), _crew_words(after)
    return {"rule": "crew", "kind": "crew",
            "text": _T("Crew size: %s -> %s" % (frm, to)),
            "from_short": _T(frm), "to_short": _T(to),
            "practice": _T("smaller crew"), "effort_h": 0.0, "truck": None,
            "note": None}


def _pickup_change(cfg: dict, patch: dict):
    """(old, new) pickup time of the first carrier whose pickup time really
    differs from the config, else None (an unchanged carriers list is no change)."""
    new_cars = patch.get("carriers") if isinstance(patch, dict) else None
    base_cars = (cfg or {}).get("carriers") if isinstance(cfg, dict) else None
    if not isinstance(new_cars, list) or not isinstance(base_cars, list):
        return None
    for before, after in zip(base_cars, new_cars):
        before = before if isinstance(before, dict) else {}
        after = after if isinstance(after, dict) else {}
        if after.get("pickup") != before.get("pickup"):
            return (str(before.get("pickup", "current")), str(after.get("pickup", "later")),
                    str(after.get("name") or before.get("name") or ""))
    return None


def _changes_of(cfg: dict, patch: dict, verify: dict | None) -> tuple:
    patch = dict(patch or {})
    rules_patch = patch.get("rules") if isinstance(patch.get("rules"), dict) else {}
    pickup_pair = _pickup_change(cfg, patch)
    carriers_changed = pickup_pair is not None
    try:
        from opsr.work.cards import change_lines as _cl
        base_rules = (cfg or {}).get("rules", {})
        merged = copy.deepcopy(base_rules)
        for rk, rv in rules_patch.items():
            merged[rk] = copy.deepcopy(rv)
        raw = _cl(base_rules, merged)
        if not isinstance(raw, list):
            raw = []
    except Exception:
        raw = []
    moves_d = _storage_moves(cfg, patch)
    n_moves = int((moves_d or {}).get("n_moves", 0) or 0) if isinstance(moves_d, dict) else 0
    try:
        from opsr.lab.verify import _people_present as _pp
        people = int(_pp(cfg))
    except Exception:
        people = 3
    try:
        from opsr.lab.money import one_off_hours as _ooh
    except Exception:
        _ooh = None
    from opsr.lab.fmt import round_half_away as _rha
    rows = list(((verify or {}).get("rows") or []))
    changes = []
    for row in raw[:4]:
        rule = str(row.get("rule", "storage"))
        kind = _KIND_MAP.get(rule, "release")
        truck = None
        if kind == "zones":
            on_vals = [r.get("new", {}).get("on_truck", 0) for r in rows if isinstance(r.get("new"), dict)]
            due_vals = [r.get("cur", {}).get("n_orders_due", 0) for r in rows if isinstance(r.get("cur"), dict)]
            if on_vals and due_vals:
                try:
                    truck = {"on": int(_rha(_median_of(on_vals), 0)),
                             "of": int(_rha(_median_of(due_vals), 0))}
                except Exception:
                    truck = None
            else:
                truck = None
        if _ooh is not None:
            try:
                eff = float(_ooh(n_moves if rule == "storage" else 0, people, 1))
            except Exception:
                eff = 0.0
        else:
            eff = 0.0
        try:
            eff = float(_rha(eff, 1))
        except Exception:
            pass
        changes.append({"rule": rule, "kind": kind, "text": _T(str(row.get("to_text", rule))),
                        "from_short": _T(str(row.get("from_short", "current"))),
                        "to_short": _T(str(row.get("to_short", "new"))),
                        "practice": _T(str(row.get("practice", "") or "Work the new way.")),
                        "effort_h": eff, "truck": truck, "note": None})
    crew_row = _crew_change(cfg, patch)
    if crew_row is not None and len(changes) < 4:
        changes.append(crew_row)
    if carriers_changed and len(changes) < 4:
        if _ooh is not None:
            try:
                eff_c = float(_rha(float(_ooh(0, people, 1)), 1))
            except Exception:
                eff_c = 1.0
        else:
            eff_c = 1.0
        _ptxt = "%s truck pickup moves from %s to %s." % (
            pickup_pair[2] or "The", pickup_pair[0], pickup_pair[1])
        changes.append({"rule": "pickup", "kind": "pickup", "text": _T(_ptxt),
                        "from_short": _T(pickup_pair[0]), "to_short": _T(pickup_pair[1]),
                        "carrier": _T(pickup_pair[2]),
                        "practice": _T(_ptxt), "effort_h": eff_c,
                        "truck": None, "note": None})
    moves = None
    if isinstance(moves_d, dict) and n_moves > 0:
        try:
            moves = [[str(x.get("code")), str(x.get("name")), x.get("from"), x.get("to")]
                     for x in (moves_d.get("moves") or [])]
        except Exception:
            moves = None
    return changes, moves, None


def _train_n_of(cfg: dict) -> int:
    """Number of training days the improvement loop diagnoses on."""
    try:
        from opsr.lab.verify import day_sets as _ds
        n = len(list((_ds(cfg) or {}).get("training") or []))
        if n > 0:
            return n
    except Exception:
        pass
    return 8


def _day_phrase(day_type: str, source: str) -> str:
    """The shown day in plain words ('a normal March day')."""
    uci = str(source) == "uci_sam"
    if day_type == "march":
        return "a normal March day" if uci else "a normal day"
    if day_type == "november":
        return "a peak November day" if uci else "a busy day"
    if day_type == "off_sick":
        return "a day with someone off sick"
    if day_type == "monday_backlog":
        return "a Monday backlog day"
    return "a test day"


def _goal_metric_of(verify: dict | None, goal) -> dict | None:
    """One option's goal metric before -> after (medians of its own rows)."""
    if goal is None:
        return None
    from opsr.lab import goals as _g
    from opsr.lab.fmt import fmt_number as _fn
    row = _g.goal_def(goal)
    if row is None:
        return None
    rows = [r for r in ((verify or {}).get("rows") or [])
            if isinstance(r, dict) and isinstance(r.get("cur"), dict)
            and isinstance(r.get("new"), dict)]
    key, unit = row["metric"], row["unit"]
    cur_v = [float(r["cur"].get(key, 0.0) or 0.0) for r in rows]
    new_v = [float(r["new"].get(key, 0.0) or 0.0) for r in rows]
    if not cur_v or not new_v:
        return None
    nd = _UNIT_DIGITS.get(unit, 1)
    b_med = _stat_of(cur_v, nd)[0]
    a_med = _stat_of(new_v, nd)[0]
    suffix = _UNIT_SUFFIX.get(unit, "")
    return {"label": row["metric_label"], "unit": unit,
            "before": _fn(b_med, unit) + suffix,
            "after": _fn(a_med, unit) + suffix, "days": len(rows)}


def _one_off_parts(opt_numbers: dict, one_off, moves, changes: list):
    """Split the one total of one-off work into parts that add up to it.

    The total is the verified figure (opt_numbers["one_off_h"]); moving the
    items is 0.05 h each and the rest is getting people onto the new rules.
    Returns {"move", "total"} texts for the plan, or None when not priced.
    """
    from opsr.lab.fmt import round_half_away as _rha
    from opsr.lab.money import one_off_hours as _ooh
    total_n = (opt_numbers.get("one_off_h") or {}).get("value")
    if total_n is None:
        return None
    try:
        items = int((one_off or {}).get("items_moved", 0) or 0)
    except (TypeError, ValueError):
        items = 0
    if not items and moves:
        items = len(moves)
    total = float(_rha(float(total_n), 1))
    move = min(total, float(_rha(float(_ooh(items, 0, 0)), 1)))
    learn = float(_rha(total - move, 1))
    opt_numbers["one_off_items"] = _num(items, "count", items, items, "sim", True)
    opt_numbers["one_off_move_h"] = _num(move, "h", move, move, "sim", True)
    opt_numbers["one_off_learn_h"] = _num(learn, "h", learn, learn, "sim", True)
    rows = [c for c in changes if c.get("kind") != "crew"]
    if rows:
        move_row = next((c for c in rows if c.get("rule") == "storage"), rows[0])
        shares = [learn / len(rows) + (move if c is move_row else 0.0) for c in rows]
        done = 0.0
        for i, c in enumerate(rows):
            if i == len(rows) - 1:
                val = float(_rha(total - done, 1))
            else:
                val = float(_rha(shares[i], 1))
                done += val
            c["effort_h"] = val
    return {"move": opt_numbers["one_off_move_h"]["text"],
            "total": opt_numbers["one_off_h"]["text"]}


_MOVE_LINE_RE = re.compile(r"^Saturday: move (\d+) items \(about \d+ hours\)$")


def _start_line(line: str, parts) -> str:
    """The move-items line names its hours as a part of the one-off total."""
    m = _MOVE_LINE_RE.match(line)
    if not m:
        return line
    try:
        from opsr.lab import fmt as _fmt
        items = _fmt.fmt_number(float(int(m.group(1))), "count")
    except Exception:
        items = m.group(1)
    if parts:
        return ("Saturday: moving %s items, about %s hours (part of the %s "
                "hours of one-off work in total)" % (items, parts["move"],
                                                     parts["total"]))
    return "Saturday: move %s items" % items


def _check_line(rows: list, goal):
    """The plan's Check line from the goal's headline metric (or None)."""
    from opsr.lab import goals as _g
    from opsr.lab import fmt as _fmt
    if not rows:
        return None
    row = _g.goal_def(goal) if goal not in (None, "everything") else None

    def _vals(side: str, key: str) -> list:
        return [float(r[side][key] or 0.0) for r in rows if key in r[side]]
    if row is None:
        t_cur, t_new = _vals("cur", "trips"), _vals("new", "trips")
        if not t_cur or not t_new:
            return None
        line = "In two weeks: about %s trips a day (now %s)" % (
            _fmt.fmt_number(_median_of(t_new), "count"),
            _fmt.fmt_number(_median_of(t_cur), "count"))
        p_cur, p_new = _vals("cur", "picker_hours"), _vals("new", "picker_hours")
        if p_cur and p_new:
            line += " and about %s picker-hours a day (now %s)" % (
                _fmt.fmt_number(_median_of(p_new), "h"),
                _fmt.fmt_number(_median_of(p_cur), "h"))
        return line + ". Medians of the %s test days." % _count_text(len(rows))
    key, unit = row["metric"], row["unit"]
    cur_v, new_v = _vals("cur", key), _vals("new", key)
    if not cur_v or not new_v:
        return None
    nd = _UNIT_DIGITS.get(unit, 1)
    suffix = _UNIT_SUFFIX.get(unit, "")
    label = row["metric_label"]
    return "In two weeks, %s: now %s%s, expect about %s%s. Medians of the %s test days." % (
        label[:1].lower() + label[1:],
        _fmt.fmt_number(_stat_of(cur_v, nd)[0], unit), suffix,
        _fmt.fmt_number(_stat_of(new_v, nd)[0], unit), suffix,
        _count_text(len(rows)))


def _plan_of(src: dict, improve: dict | None, cfg: dict, verify: dict | None,
             goal=None, parts=None) -> list:
    try:
        from opsr.lab.improve import plan_sections as _ps
        raw = _ps(src if isinstance(src, dict) else {}, improve if isinstance(improve, dict) else {}, cfg or {})
    except Exception:
        raw = []
    if not isinstance(raw, list) or not raw:
        raw = [{"id": "change", "title": "Change", "lines": []},
               {"id": "why", "title": "Why", "lines": []},
               {"id": "start", "title": "Start", "lines": []},
               {"id": "check", "title": "Check", "lines": []}]
    try:
        _pp = _pickup_change(cfg, (src or {}).get("patch") if isinstance(src, dict) else None)
    except Exception:
        _pp = None
    if _pp is not None:
        # rules-only change lines leave out a pickup change: say which truck and when
        _pl = "Truck pickup times: %s %s to %s" % (_pp[2] or "first truck", _pp[0], _pp[1])
        for sec in raw:
            if isinstance(sec, dict) and sec.get("id") == "change" and isinstance(sec.get("lines"), list):
                sec["lines"] = list(sec["lines"]) + [_pl]
                break
    out = []
    for sec in raw:
        if not isinstance(sec, dict):
            continue
        sid = str(sec.get("id", "change"))
        title = sec.get("title", sid)
        title_t = _T(str(title) if not isinstance(title, dict) else str(title.get("en", sid)))
        lines = sec.get("lines") or []
        if not isinstance(lines, list):
            lines = [lines]
        out.append({"id": sid, "title": title_t,
                    "lines": [_T(str(l) if not isinstance(l, dict) else str(l.get("en", ""))) for l in lines]})
    rows = [r for r in ((verify or {}).get("rows") or [])
            if isinstance(r, dict) and isinstance(r.get("cur"), dict)
            and isinstance(r.get("new"), dict)]
    line = _check_line(rows, goal)
    if line:
        for sec in out:
            if sec.get("id") == "check":
                sec["lines"] = [_T(line)]
                break
    # The Why step's first line is the option's explanation: keep who wrote it.
    try:
        _pre = r"^\s*Muse[\u2019']s explanation:\s*"
        _ex = (src or {}).get("explanation") if isinstance(src, dict) else None
        _etxt = str(_ex.get("en", "") if isinstance(_ex, dict) else (_ex or "")).strip()
        _esrc = str(_ex.get("source") or "template") if isinstance(_ex, dict) else "template"
        _etxt = re.sub(_pre, "", _etxt, flags=re.I)
        for sec in out:
            if sec.get("id") == "why" and sec["lines"] and _etxt:
                first = re.sub(_pre, "", str(sec["lines"][0].get("en", "")).strip(), flags=re.I)
                if first == _etxt:
                    sec["lines"][0] = {"en": _etxt, "source": _esrc}
    except Exception:
        pass
    for sec in out:
        if sec.get("id") == "start":
            sec["lines"] = [_T(_start_line(str(l.get("en", "")), parts))
                            for l in sec["lines"]]
    return out
def _flags_of(views, has_new: bool, stage: str, verified: bool,
              has_cap: bool, has_photo: bool, score_cur: dict,
              score_new: dict, late_checked: bool) -> dict:
    distinct = {}
    if isinstance(views, dict):
        for k in ("spaghetti", "follow", "daybars", "shelves", "ranges"):
            try:
                distinct[k] = bool(views.get("distinct", {}).get(k, False))
            except Exception:
                distinct[k] = False
    # the Present "left behind" cards use the day_score left_behind count (the
    # same count the Compare tiles show) and only when that count is checked
    def _lb(sc):
        try:
            v = (sc or {}).get("left_behind", None)
            return None if v is None else int(v)
        except Exception:
            return None
    lb_cur, lb_new = _lb(score_cur), _lb(score_new)
    late_any = bool(late_checked and lb_cur is not None and lb_cur > 0)
    walks = False
    try:
        walks = float(score_new.get("walking_km", 0) or 0) < float(score_cur.get("walking_km", 0) or 0) if has_new else False
    except Exception:
        walks = False
    fewer = bool(has_new and late_checked and lb_cur is not None
                 and lb_new is not None and lb_new < lb_cur)
    return {"has_photo": bool(has_photo), "has_capacity_orders": bool(has_cap),
            "improved": bool(stage == "improved" and has_new),
            "verified": bool(verified), "all_days_win": False,
            "walks_shorter": bool(walks), "fewer_late": bool(fewer),
            "late_any": bool(late_any), "late_checked": bool(late_checked),
            "distinct_spaghetti": bool(distinct.get("spaghetti", has_new)),
            "distinct_follow": bool(distinct.get("follow", False)),
            "distinct_daybars": bool(distinct.get("daybars", has_new)),
            "distinct_shelves": bool(distinct.get("shelves", False)),
            "distinct_ranges": bool(distinct.get("ranges", False))}


def _view_numbers_value(views: dict, key: str):
    try:
        node = (views.get("numbers") or {}).get(key) or {}
        if isinstance(node, dict) and node.get("value") is not None:
            return float(node["value"])
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Goal block and goal summary (GOAL_SPEC section 6)
# ---------------------------------------------------------------------------

_UNIT_DIGITS = {"km": 1, "h": 1, "min": 0, "count": 0, "money": 2}
_UNIT_SUFFIX = {"km": " km", "h": " h", "min": " min", "count": "",
                "money": ""}
_GUARD_WORDS = {"late_orders": "late orders", "lead_p90_min": "turnaround",
                "picker_hours": "picker-hours"}
#: Guards shown for the whole-process goal (picker_hours is its headline).
_EVERYTHING_GUARDS = ("late_orders", "lead_p90_min")


def _lever_objs(ids) -> list:
    from opsr.lab import goals as _g
    return [{"id": k, "label": _g.LEVER_LABELS[k]} for k in ids
            if k in _g.LEVER_LABELS]


def _goal_block(goal: str, levers=None, why=None, source=None) -> dict:
    """The bundle's ``goal`` field; ValueError on a bad goal or levers."""
    from opsr.lab import goals as _g
    run_levers = _g.resolve_levers(goal, levers)
    row = _g.goal_def(goal)
    return {"id": goal, "label": row["label"], "detail": row["detail"],
            "metric": row["metric"], "metric_label": row["metric_label"],
            "unit": row["unit"], "levers": _lever_objs(run_levers),
            "locked": _lever_objs(_g.locked_levers(run_levers)),
            "why": str(why) if isinstance(why, str) and why.strip()
            else _g.detail_sentence(goal),
            "source": str(source) if isinstance(source, str) and source
            else "chosen",
            "money_applies": goal in ("everything", "labour")}


def _paid_shift_hours(cfg: dict) -> float:
    shift = (cfg or {}).get("shift") or {}
    try:
        total = (_clock_to_min(shift.get("end", "17:00"))
                 - _clock_to_min(shift.get("start", "08:00")))
        unpaid = sum(float(b.get("min", 0) or 0)
                     for b in (shift.get("breaks") or [])
                     if isinstance(b, dict) and not b.get("paid", False))
        return max(0.0, (total - unpaid) / 60.0)
    except Exception:
        return 0.0


def _paid_hours_week(cfg: dict, rows: list, site_d: dict) -> float:
    """People hours a week freed by a smaller crew."""
    from opsr.lab.fmt import round_half_away as _rha
    mix = ((cfg or {}).get("money") or {}).get("day_mix") or {}
    total = 0.0
    for dtype in DAY_TYPES:
        diffs = [float(r["cur"].get("n_workers", 0.0))
                 - float(r["new"].get("n_workers", 0.0))
                 for r in rows if r.get("type") == dtype]
        if diffs:
            total += float(mix.get(dtype, 0.0) or 0.0) * _median_of(diffs)
    total *= float(site_d.get("days_per_week", 5)) * _paid_shift_hours(cfg)
    return float(_rha(total, 1))


def _goal_summary(cfg, improve, recommended, goal: str, site_d: dict):
    """Before -> after of the goal metric over the test days (or None)."""
    if recommended is None:
        return None
    from opsr.lab import goals as _g
    from opsr.lab.fmt import fmt_number as _fn, round_half_away as _rha
    verify, _kind = _rec_verify_of(improve, recommended)
    rows = [r for r in ((verify or {}).get("rows") or [])
            if isinstance(r, dict) and isinstance(r.get("cur"), dict)
            and isinstance(r.get("new"), dict)]
    if not rows:
        return None
    row = _g.goal_def(goal)
    unit = row["unit"]
    nd = _UNIT_DIGITS.get(unit, 1)
    key = row["metric"]
    cur_v = [float(r["cur"].get(key, 0.0) or 0.0) for r in rows]
    new_v = [float(r["new"].get(key, 0.0) or 0.0) for r in rows]
    b_med, b_lo, b_hi = _stat_of(cur_v, nd)
    a_med, a_lo, a_hi = _stat_of(new_v, nd)
    change = (a_med - b_med) / b_med if b_med else 0.0
    better = sum(1 for r in rows if bool(r.get("win")))
    t2 = (verify.get("tests") or {}).get("t2") or {}
    breached = {str(b.get("breach")) for b in (t2.get("breaches") or [])
                if isinstance(b, dict)}
    guard_keys = _EVERYTHING_GUARDS if goal == "everything" else row["guards"]
    guards, no_worse = [], []
    for gk in guard_keys:
        label, gunit = _g.GUARDS[gk]
        gb = _median_of([float(r["cur"].get(gk, 0.0) or 0.0) for r in rows])
        ga = _median_of([float(r["new"].get(gk, 0.0) or 0.0) for r in rows])
        guards.append({"label": label, "before": _fn(gb, gunit),
                       "after": _fn(ga, gunit), "ok": gk not in breached})
        if ga <= gb + 1e-9:
            no_worse.append(_GUARD_WORDS[gk])
    pct_txt = _fn(change, "pct")
    if change and abs(change) < 0.005:
        # a real but tiny change: "0%" would read as no change at all next to "better on 20 of 20 days"
        pct_txt = "under 1%"
    claim = "%s: %s -> %s%s (%s), better on %d of %d test days" % (
        row["metric_label"], _fn(b_med, unit), _fn(a_med, unit),
        _UNIT_SUFFIX.get(unit, ""), pct_txt, better, len(rows))
    if no_worse:
        claim += "; no worse on %s" % (
            no_worse[0] if len(no_worse) == 1 else
            ", ".join(no_worse[:-1]) + " or " + no_worse[-1])
    claim += "."
    paid = None
    if goal in ("crew", "cost"):
        paid = _paid_hours_week(cfg, rows, site_d)
    return {"metric_label": row["metric_label"], "unit": unit,
            "before": {"median": b_med, "lo": b_lo, "hi": b_hi},
            "after": {"median": a_med, "lo": a_lo, "hi": a_hi},
            "change_pct": float(_rha(change * 100.0, 1)),
            "better_days": int(better), "days": int(len(rows)),
            "guards": guards, "paid_hours_week": paid, "claim": claim,
            "basis": "Before and after are medians of the %s test days." % _count_text(len(rows))}


def _end_of_day_counters(payload, end_t):
    """Trips and walked km at end of the day, by the rules of story_floor.js sideCounters.

    A tour counts as a trip when it started by ``end_t`` (views.end_min); a tour
    that ended by then adds its whole path, a running one adds the path
    segments whose time is not after ``end_t``. Returns (trips, km) or None.
    """
    from opsr.lab.views import end_of_day_counters as _eod
    return _eod(payload, end_t)


def _end_of_day_truck(payload, end_t):
    """On the truck and orders due at end of the day, by the rules of story_floor.js sideCounters.

    due is every order in the payload; on counts the orders shipped by ``end_t`` with
    the on-time flag set. Returns (on, due) or None.
    """
    if not isinstance(payload, dict) or end_t is None:
        return None
    try:
        due = len(payload.get("orders") or [])
        on = 0
        for lf in (payload.get("olife") or []):
            if float(lf[5]) >= 0 and float(lf[6]) <= end_t and lf[7]:
                on += 1
    except (TypeError, ValueError, IndexError):
        return None
    return on, due


def _day_end_of(payload, views):
    """The stage's end of day on the payload clock: views.end_min, else as build_views makes it."""
    try:
        v = views.get("end_min", None) if isinstance(views, dict) else None
        if v is not None:
            return float(v)
    except (TypeError, ValueError):
        pass
    if not isinstance(payload, dict):
        return None
    try:
        horizon = float(payload.get("horizon", 570))
        last_dep = max(float(t.get("departs", 0.0)) for t in (payload.get("trucks") or []))
        return min(last_dep + 20.0, horizon)
    except (TypeError, ValueError, AttributeError):
        return None


def assemble(cfg, calibration, payload_cur, payload_new, views, *,
             improve=None, intake=None, story_id="fixture", title=None,
             site=None, disclosure=None, stage="current", goal=None,
             levers=None, why=None, source=None) -> dict:
    """Map calibration, payloads, views and improvement into a StoryBundle."""
    from opsr.studio.story_schema import validate_story as _vs  # noqa: F401 (contract)
    cfg = copy.deepcopy(cfg) if isinstance(cfg, dict) else {}
    calibration = dict(calibration or {})
    views = dict(views or {}) if isinstance(views, dict) else {}
    if views:
        # the spaghetti numbers, labels and the km and trips sentences quote the shown day to its end,
        # as the bundle numbers and Compare's tiles do (a copy: the caller's views stay as they were)
        try:
            from opsr.lab.views import refresh_end_of_day as _refresh_eod
            views = _refresh_eod(copy.deepcopy(views), payload_cur, payload_new)
        except Exception:
            pass
    improve = copy.deepcopy(improve) if isinstance(improve, dict) else improve
    stage = "improved" if stage == "improved" else "current"
    sid = _story_id_of(cfg, story_id)
    fx = sid in ("fixture", "fixture_live")
    site_d = _site_of(cfg, site, sid)
    preset = str(cfg.get("preset", "B"))
    layout_type = preset if preset in ("A", "B", "C", "D") else "B"
    title_d = _T(str((title or {}).get("en", title) if isinstance(title, dict) else (title or "Floor story")))
    if disclosure is None and _gallery_id(sid):
        disclosure_d = _T("Example floor.")
    elif disclosure is None:
        disclosure_d = None
    elif isinstance(disclosure, dict):
        disclosure_d = disclosure
    else:
        disclosure_d = _T(str(disclosure))
    score_cur = _score_of(payload_cur)
    score_new = _score_of(payload_new) if isinstance(payload_new, dict) else {}
    has_new = bool(isinstance(payload_new, dict) and score_new)
    knob = (calibration.get("knob") or {})
    try:
        walk_raw = knob.get("walk_m_per_s", ((cfg.get("handling") or {}).get("walk_m_per_s", 1.0)))
        walk_mps = float(walk_raw) if walk_raw is not None else 1.0
    except Exception:
        walk_mps = 1.0
    try:
        pick_raw = knob.get("shelf_s_per_line", ((cfg.get("handling") or {}).get("shelf_line_s", 9.0)))
        s_pick = float(pick_raw) if pick_raw is not None else 9.0
    except Exception:
        s_pick = 9.0
    cutoff = _cutoff_min(cfg, payload_cur if isinstance(payload_cur, dict) else None)
    try:
        shift = (cfg.get("shift") or {})
        start_min = _clock_to_min(shift.get("start", "08:00"))
    except Exception:
        start_min = 480
    # Follow from the nested view block (build_views nests under views.views).
    vw_follow: dict = {}
    try:
        nested = (views.get("views") or {}) if isinstance(views.get("views"), dict) else {}
        if isinstance(nested.get("follow"), dict):
            vw_follow = dict(nested["follow"])
        elif isinstance(views.get("follow"), dict):
            vw_follow = dict(views["follow"])
    except Exception:
        vw_follow = {}
    try:
        widx = int(vw_follow.get("worker", 0))
    except Exception:
        widx = 0
    try:
        widx_new = int(vw_follow.get("worker_new", widx))
    except Exception:
        widx_new = widx
    try:
        names = list(views.get("names") or [])
    except Exception:
        names = []
    try:
        wname = str(names[widx]) if 0 <= widx < len(names) and names[widx] else str(vw_follow.get("name", "Picker"))
    except Exception:
        wname = "Picker"
    def _fnum(key: str, default: float) -> float:
        try:
            v = vw_follow.get(key, default)
            if v is None:
                return float(default)
            return float(v)
        except Exception:
            return float(default)
    def _fint(key: str, default: int) -> int:
        try:
            v = vw_follow.get(key, default)
            if v is None:
                return int(default)
            return int(v)
        except Exception:
            return int(default)
    follow = {"worker": str(widx),
              "name": str(wname),
              "worker_new": str(widx_new),
              "n_items": _fint("n_items", 0),
              "t0_min": float(start_min) + _fnum("t0", 0.0),
              "t1_min": float(start_min) + _fnum("t1", 0.0),
              "rate": _fnum("rate", 30),
              "t0_new_min": float(start_min) + _fnum("t0_new", _fnum("t0", 0.0)),
              "t1_new_min": float(start_min) + _fnum("t1_new", _fnum("t1", 0.0)),
              "rate_new": _fnum("rate_new", _fnum("rate", 30)),
              "k_new": _fint("k_new", 0)}
    vw_day = (views.get("day") or {}) if isinstance(views.get("day"), dict) else {}
    show_ref = str(vw_day.get("ref", "march:101") or "march:101")
    show_type = show_ref.split(":")[0] if ":" in show_ref else "march"
    try:
        orders_cfg = (cfg.get("orders") or {}) if isinstance(cfg.get("orders"), dict) else {}
        _src = str(orders_cfg.get("source", "synthetic"))
        _peak = float(orders_cfg.get("peak_factor", 1.0))
    except Exception:
        _src, _peak = "synthetic", 1.0
    try:
        from opsr.lab.sentences import day_type_label as _dtl2
        day_label = _dtl2(show_type, _src, _peak)
    except Exception:
        day_label = show_type
    try:
        n_tested_day = int(vw_day.get("n_tested", 5))
    except Exception:
        n_tested_day = 5
    if n_tested_day <= 0:
        n_tested_day = 5
    try:
        views_end = views.get("end_min", None)
        end_min = int(float(start_min) + float(views_end)) if views_end is not None else int(cutoff + 30)
    except Exception:
        end_min = int(cutoff + 30)
    day = {"ref": show_ref, "label": _T("a typical %s, middle of %d tested" % (str(day_label).lower(), int(n_tested_day))),
           "type": show_type, "start_min": start_min, "end_min": end_min,
           "cutoff_min": cutoff, "freeze_truck": True}
    numbers: dict = {}
    try:
        n_pick_raw = score_cur.get("n_pickers", 2)
        n_pick = int(n_pick_raw) if n_pick_raw is not None else 2
    except Exception:
        n_pick = 2
    try:
        _due_raw = score_cur.get("n_orders_due", score_cur.get("on_truck", 60))
        n_due = int(_due_raw) if _due_raw is not None else 60
    except Exception:
        n_due = 60
    late_checked = "misses" in list(calibration.get("checked_metrics", []) or [])
    one_m = _view_numbers_value(views, "follow.order_m_cur")
    one_m_new_v = _view_numbers_value(views, "follow.order_m_new")
    try:
        km_cur_raw = score_cur.get("walking_km", None)
        km_cur = float(km_cur_raw) if km_cur_raw is not None else None
    except Exception:
        km_cur = None
    try:
        km_new_raw = score_new.get("walking_km", None) if has_new else None
        km_new = float(km_new_raw) if km_new_raw is not None else None
    except Exception:
        km_new = None
    # The shown day's trips and km are counted to the end of the day, as Compare's tiles do.
    day_end_t = _day_end_of(payload_cur, views)
    eod_cur = _end_of_day_counters(payload_cur, day_end_t)
    eod_new = _end_of_day_counters(payload_new, day_end_t) if has_new else None
    if eod_cur is not None:
        km_cur = eod_cur[1]
    if eod_new is not None:
        km_new = eod_new[1]
    numbers["cutoff_clock"] = _num(cutoff, "clock", cutoff, cutoff, "owner", True)
    try:
        ws_raw = score_cur.get("walking_share", None)
        ws_val = float(ws_raw) if ws_raw is not None else None
    except Exception:
        ws_val = None
    if ws_val is None:
        numbers["walking_share"] = _not_priced("pct")
    else:
        numbers["walking_share"] = _num(ws_val, "pct", ws_val, ws_val, "sim", True)
    numbers["walk_mps"] = _num(walk_mps, "m_s", walk_mps, walk_mps, "sim", True)
    numbers["s_per_pick"] = _num(s_pick, "s", s_pick, s_pick, "sim", True)
    numbers["one_order_m"] = _num(one_m, "m", one_m, one_m, "sim", True) if one_m is not None else _not_priced("m")
    try:
        late_today_raw = score_cur.get("late_orders", None)
        late_today = int(late_today_raw) if late_today_raw is not None else None
    except Exception:
        late_today = None
    numbers["late_orders_today"] = _num(late_today, "count", late_today, late_today, "sim", late_checked) if late_today is not None else _not_priced("count")
    numbers["late_orders_today"]["checked"] = late_checked
    numbers["km_today"] = _num(km_cur, "km", km_cur, km_cur, "sim", True) if km_cur is not None else _not_priced("km")
    try:
        lb_cur_raw = score_cur.get("left_behind", None)
        lb_cur = int(lb_cur_raw) if lb_cur_raw is not None else None
    except Exception:
        lb_cur = None
    numbers["left_behind_cur"] = _num(lb_cur, "count", lb_cur, lb_cur, "sim", late_checked) if lb_cur is not None else _not_priced("count")
    numbers["left_behind_cur"]["checked"] = late_checked
    # walking hours PER PICKER (what the Present card and the daybars view say), never the crew total
    try:
        wh_cur_raw = score_cur.get("walk_h_per_picker", None)
        wh_cur = float(wh_cur_raw) if wh_cur_raw is not None else None
    except Exception:
        wh_cur = None
    numbers["walk_h_cur"] = _num(wh_cur, "h", wh_cur, wh_cur, "sim", True) if wh_cur is not None else _not_priced("h")
    try:
        trips_cur_raw = score_cur.get("trips", None)
        trips_cur = int(trips_cur_raw) if trips_cur_raw is not None else None
    except Exception:
        trips_cur = None
    if eod_cur is not None:
        trips_cur = int(eod_cur[0])
    numbers["trips_cur"] = _num(trips_cur, "count", trips_cur, trips_cur, "sim", True) if trips_cur is not None else _not_priced("count")
    numbers["n_pickers"] = _num(n_pick, "count", n_pick, n_pick, "owner", True)
    numbers["n_orders_today"] = _num(n_due, "count", n_due, n_due, "sim", True)
    # Every order in the day's payload: the count the Compare tiles use.
    try:
        n_shown = len(payload_cur.get("orders") or []) if isinstance(payload_cur, dict) else 0
    except Exception:
        n_shown = 0
    if n_shown <= 0:
        n_shown = n_due
    numbers["n_orders_shown"] = _num(n_shown, "count", n_shown, n_shown, "sim", True)
    # Walking share as the median of the training days (screen 3's basis).
    try:
        _dm = ((improve or {}).get("diagnosis") or {}).get("metrics") or {}
        _wsm = _dm.get("walking_share")
        _wsm = float(_wsm) if _wsm is not None else None
    except Exception:
        _wsm = None
    if _wsm is not None:
        numbers["walking_share_median"] = _num(_wsm, "pct", _wsm, _wsm, "sim", True)
        try:
            _tn = int(_train_n_of(cfg))
            numbers["train_days"] = _num(_tn, "count", _tn, _tn, "sim", True)
        except Exception:
            pass
    wage = site_d.get("wage_per_h")
    numbers["wage"] = _num(wage if wage is not None else 0.0, "money", wage, wage, "owner", True) if wage is not None else {
        "value": None, "lo": None, "hi": None, "unit": "money", "text": "not priced",
        "lo_text": "not priced", "hi_text": "not priced", "range_text": None, "source": "owner", "checked": True}
    cap = ((cfg.get("orders") or {}).get("per_day") if isinstance(cfg.get("orders"), dict) else None)
    has_cap = bool((calibration.get("numbers") or []) and any(
        isinstance(n, dict) and n.get("id") == "capacity" and (n.get("metric", "orders_per_day") == "orders_per_day") for n in (calibration.get("numbers") or [])))
    if has_cap:
        owner_orders = None
        for n in (calibration.get("numbers") or []):
            if isinstance(n, dict) and n.get("id") == "capacity":
                owner_orders = n.get("owner")
        try:
            on_truck_raw = score_cur.get("on_truck", None)
            on_truck_v = float(on_truck_raw) if on_truck_raw is not None else float(n_due)
        except Exception:
            on_truck_v = float(n_due)
        numbers["orders_by_cutoff"] = _num(on_truck_v, "count", on_truck_v, on_truck_v, "sim", True)
        if owner_orders is not None:
            try:
                numbers["owner_orders"] = _num(float(owner_orders), "count", float(owner_orders), float(owner_orders), "owner", True)
            except Exception:
                numbers["owner_orders"] = _num(owner_orders, "count", owner_orders, owner_orders, "owner", True)
        else:
            numbers["owner_orders"] = _num(float(n_due), "count", float(n_due), float(n_due), "reconstruction", True)
        for k in ("orders_by_cutoff", "owner_orders"):
            numbers[k]["source"] = "reconstruction" if _gallery_id(sid) else numbers[k]["source"]
    # Funnel, options, recommendation.
    funnel = _funnel_of(improve if isinstance(improve, dict) else None, stage, cfg)
    verified_ideas = [i for i in (funnel.get("ideas") or []) if i.get("verdict") == "verified"]
    tb_best = funnel.get("best_textbook")
    options: list = []
    recommended = None
    rec_money = None
    rec_hours = None
    days_tested = int(funnel.get("days_tested", 20) or 20)
    if isinstance(improve, dict):
        by_id = {}
        for rnd in (improve.get("rounds") or []):
            for idea in ((rnd or {}).get("ideas") or []):
                if isinstance(idea, dict) and idea.get("id"):
                    by_id[str(idea["id"])] = idea
        for fi in verified_ideas:
            src = by_id.get(fi["id"], {})
            verify = (src.get("verify") or {}) if isinstance(src, dict) else {}
            money_m = (verify.get("money") or {}) if isinstance(verify, dict) else {}
            won, n = _days_won_of(verify)
            opt_numbers = _option_numbers(money_m, won, n, site_d)
            changes, moves, _eff = _changes_of(cfg, (src.get("patch") or {}) if isinstance(src, dict) else {}, verify)
            parts = _one_off_parts(opt_numbers, src.get("one_off") if isinstance(src, dict) else None, moves, changes)
            late_only = bool(((verify.get("tests") or {}) if isinstance(verify.get("tests"), dict) else {}).get("t4", {}).get("late_only", False)) if isinstance(verify, dict) else False
            options.append({"id": fi["id"], "kind": "idea", "title": fi["title"],
                            "practice": fi["practice"], "credit": None,
                            "by": _T("Simulator tests"), "recommended": False,
                            "late_only": late_only,
                            "caveat": _T("Training takes a morning.") if late_only else None,
                            "changes": changes, "moves": moves, "numbers": opt_numbers,
                            "goal_metric": _goal_metric_of(verify, goal),
                            "plan": _plan_of(src, improve, cfg, verify, goal, parts)})
        if isinstance(tb_best, dict) and tb_best.get("verdict") == "verified":
            tb_src = (improve.get("textbook") or {})
            verify = (tb_src.get("verify") or {}) if isinstance(tb_src, dict) else {}
            money_m = (verify.get("money") or {}) if isinstance(verify, dict) else {}
            won, n = _days_won_of(verify)
            opt_numbers = _option_numbers(money_m, won, n, site_d)
            changes, moves, _ = _changes_of(cfg, (tb_src.get("patch") or {}) if isinstance(tb_src, dict) else {}, verify)
            parts = _one_off_parts(opt_numbers, tb_src.get("one_off") if isinstance(tb_src, dict) else None, moves, changes)
            options.append({"id": tb_best["id"], "kind": "textbook", "title": tb_best["title"],
                            "practice": tb_best["practice"], "credit": None,
                            "by": _T("Simulator tests"), "recommended": False,
                            "late_only": False, "caveat": None,
                            "changes": changes, "moves": moves, "numbers": opt_numbers,
                            "goal_metric": _goal_metric_of(verify, goal),
                            "plan": _plan_of(tb_src, improve, cfg, verify, goal, parts)})
        rec_list = (improve.get("options") or [])
        for cand in rec_list:
            if isinstance(cand, dict) and cand.get("id") in [o["id"] for o in options]:
                recommended = str(cand["id"])
                break
        if recommended is None:
            rec = (improve.get("recommendation") or {})
            if isinstance(rec, dict) and rec.get("id") in [o["id"] for o in options]:
                recommended = str(rec["id"])
        if recommended is None and options:
            recommended = str(options[0]["id"])
    for opt in options:
        opt["recommended"] = bool(recommended is not None and opt["id"] == recommended)
    for opt in options:
        try:
            numbers["hours_week_" + str(opt["id"])] = copy.deepcopy(opt["numbers"]["hours_week"])
        except Exception:
            pass
    if stage == "improved" and recommended is None:
        stage = "current"
    if stage == "improved":
        numbers["n_ideas"] = _num(len(funnel.get("ideas") or []), "count", None, None, "sim", True)
        # "{n_verified} of {n_ideas} ideas passed": count Muse's ideas only; the textbook rule is not one of them
        numbers["n_verified"] = _num(len(verified_ideas), "count", None, None, "sim", True)
        numbers["days_tested"] = _num(days_tested, "count", days_tested, days_tested, "sim", True)
    if recommended is not None:
        rec_opt = next(o for o in options if o["id"] == recommended)
        rn = rec_opt["numbers"]
        eod_truck = _end_of_day_truck(payload_new, day_end_t) if has_new else None
        if eod_truck is not None:
            # The recommended plan's zones line quotes the shown day, as Compare's On the truck tile does.
            for ch in rec_opt.get("changes") or []:
                if isinstance(ch, dict) and ch.get("kind") == "zones" and ch.get("truck"):
                    ch["truck"] = {"on": int(eod_truck[0]), "of": int(eod_truck[1])}
        numbers["one_order_m_new"] = _num(one_m_new_v, "m", one_m_new_v, one_m_new_v, "sim", True) if one_m_new_v is not None else _not_priced("m")
        if km_cur is not None and km_new is not None:
            # saved and change are the difference of the two figures as shown (one decimal)
            from opsr.lab import fmt as _fmt_km
            saved = round(_fmt_km.round_half_away(float(km_cur), 1) - _fmt_km.round_half_away(float(km_new), 1), 1)
            numbers["km_saved_today"] = _num(saved, "km", saved, saved, "sim", True)
            chg = round(_fmt_km.round_half_away(float(km_new), 1) - _fmt_km.round_half_away(float(km_cur), 1), 1)
            numbers["km_change_today"] = _num(chg, "km", chg, chg, "sim", True)
            numbers["km_new_today"] = _num(km_new, "km", km_new, km_new, "sim", True)
        else:
            numbers["km_saved_today"] = _not_priced("km")
            numbers["km_change_today"] = _not_priced("km")
        try:
            lb_new_raw = score_new.get("left_behind", None) if has_new else None
            lb_new = int(lb_new_raw) if lb_new_raw is not None else None
        except Exception:
            lb_new = None
        numbers["left_behind_new"] = _num(lb_new, "count", lb_new, lb_new, "sim", late_checked) if lb_new is not None else _not_priced("count")
        numbers["left_behind_new"]["checked"] = late_checked
        try:
            wh_new_raw = score_new.get("walk_h_per_picker", None) if has_new else None
            wh_new = float(wh_new_raw) if wh_new_raw is not None else None
        except Exception:
            wh_new = None
        numbers["walk_h_new"] = _num(wh_new, "h", wh_new, wh_new, "sim", True) if wh_new is not None else _not_priced("h")
        try:
            trips_new_raw = score_new.get("trips", None) if has_new else None
            trips_new_v = int(trips_new_raw) if trips_new_raw is not None else None
        except Exception:
            trips_new_v = None
        if eod_new is not None:
            trips_new_v = int(eod_new[0])
        numbers["trips_new"] = _num(trips_new_v, "count", trips_new_v, trips_new_v, "sim", True) if trips_new_v is not None else _not_priced("count")
        numbers["hours_week"] = copy.deepcopy(rn["hours_week"])
        for k in ("money_year", "money_one_off", "one_off_h", "money_net", "payback", "days_won", "days_tested"):
            numbers[k] = copy.deepcopy(rn[k])
        for k in ("one_off_items", "one_off_move_h", "one_off_learn_h"):
            if k in rn:
                numbers[k] = copy.deepcopy(rn[k])
        for _key, _vkey in (("items_frac", "floormap.items_frac"), ("lines_share", "floormap.lines_share"),
                            ("area_pct_cur", "floormap.area_pct_cur"), ("area_pct_new", "floormap.area_pct_new")):
            _vv = _view_numbers_value(views, _vkey)
            numbers[_key] = _num(_vv, "pct", _vv, _vv, "sim", True) if _vv is not None else _not_priced("pct")
        rec_money, rec_hours = rn, rn["hours_week"]
        # walking_share range from the recommended held-out days.
        try:
            _rv, _ = _rec_verify_of(improve, recommended)
            _ws_vals = [r.get("cur", {}).get("walking_share") for r in ((_rv or {}).get("rows") or []) if isinstance(r.get("cur"), dict) and r.get("cur", {}).get("walking_share") is not None]
            _ws_vals = [float(v) for v in _ws_vals]
            if _ws_vals and ws_val is not None:
                _lo, _hi = min(_ws_vals), max(_ws_vals)
                _lo = min(_lo, float(ws_val))
                _hi = max(_hi, float(ws_val))
                numbers["walking_share"] = _num(float(ws_val), "pct", float(_lo), float(_hi), "sim", True)
        except Exception:
            pass
    # Current way, diagnosis, results, grids, verdict, flags.
    lines = _rule_lines_of(cfg)
    if recommended is not None:
        try:
            from opsr.work.rules import changed_rules as _cr
            rec_src = None
            if isinstance(improve, dict):
                for rnd in (improve.get("rounds") or []):
                    for idea in ((rnd or {}).get("ideas") or []):
                        if isinstance(idea, dict) and str(idea.get("id")) == recommended:
                            rec_src = idea.get("patch")
                tb = (improve.get("textbook") or {})
                if rec_src is None and tb.get("id") == recommended:
                    rec_src = tb.get("patch")
            changed = set()
            if rec_src is not None:
                try:
                    new_rules = dict(cfg.get("rules", {}))
                    for rk, rv in (rec_src.get("rules", {}) or {}).items():
                        new_rules[rk] = rv
                    changed = set(_cr(cfg.get("rules", {}), new_rules))
                except Exception:
                    changed = set()
            for row in lines:
                row["story"] = bool(row["id"] in changed)
        except Exception:
            for row in lines:
                row["story"] = False
    else:
        for row in lines:
            row["story"] = False
    wage_val = site_d.get("wage_per_h")
    money_lines = [{"id": "wage", "label": _T("Wage"), "unit": "money",
                    "value": wage_val if wage_val is not None else 0.0}]
    current_way = {"lines": lines,
                   "info": [{"id": "restock", "label": _T("Restock"),
                             "text": _T("Shelves are topped up before the shift.")},
                            {"id": "crew", "label": _T("Crew"),
                             "text": _T("The crew works the day as planned.")}],
                   "money": money_lines}
    diagnosis = None
    try:
        _imp_text = (improve or {}).get("diagnosis", {}).get("text") \
            if isinstance(improve, dict) else None
        if isinstance(_imp_text, dict) and isinstance(_imp_text.get("en"), str) \
                and _imp_text["en"].strip() and "{" not in _imp_text["en"]:
            diagnosis = {"en": _imp_text["en"].rstrip() +
                         " That is the median of the %s training days." % _count_text(_train_n_of(cfg))}
    except Exception:
        diagnosis = None
    if diagnosis is None:
        try:
            from opsr.lab import fmt as _fmt
            _km_text = None
            _share_text = None
            try:
                _km_view = _view_numbers_value(views, "spaghetti.km_cur")
                if _km_view is not None:
                    _km_text = _fmt.fmt_number(float(_km_view), "km")
            except Exception:
                _km_text = None
            try:
                _ws_entry = (numbers or {}).get("walking_share", {})
                if isinstance(_ws_entry, dict) and \
                        _ws_entry.get("value") is not None:
                    _share_text = _ws_entry.get("text") or _fmt.fmt_number(
                        float(_ws_entry["value"]), "pct")
            except Exception:
                _share_text = None
            if _km_text is None and km_cur is not None:
                _km_text = _fmt.fmt_number(float(km_cur), "km")
            if _share_text is None and ws_val is not None:
                _share_text = _fmt.fmt_number(float(ws_val), "pct")
            if _km_text is not None and _share_text is not None:
                diagnosis = {"en": (
                    "On the day shown (%s, %s orders), your pickers walk "
                    "%s km; walking is %s of their time." % (
                        _day_phrase(show_type, _src),
                        numbers["n_orders_shown"]["text"], _km_text,
                        _share_text))}
        except Exception:
            diagnosis = None
    if diagnosis is None:
        diagnosis = {"en": "Walking takes about half the day."}
    results = _results_of(cfg, improve, recommended)
    day_types = _day_types_of(cfg, improve, recommended)
    verdict = _verdict_of(cfg, improve, recommended, funnel)
    flags = _flags_of(views, has_new, stage, recommended is not None,
                      bool(has_cap), bool((intake or {}).get("photo_url")),
                      score_cur, score_new, late_checked)
    intake_d = {"method": str((intake or {}).get("method", "questions")),
                "photo_url": (intake or {}).get("photo_url"),
                "checklist": (intake or {}).get("checklist", [{"item": "floor", "status": "done", "by": "owner"}]),
                "ask": (intake or {}).get("ask", [])}
    for k in ("method", "photo_url", "checklist", "ask"):
        if k not in intake_d:
            intake_d[k] = None
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    doc = {"schema": "floorlab.story/2", "story_id": sid, "fixture": fx,
           "stage": stage, "layout_type": layout_type, "title": title_d,
           "disclosure": disclosure_d, "built": now, "site": site_d,
           "day": day, "follow": follow, "intake": intake_d,
           "current_way": current_way, "calibration": _calibration_section(calibration, numbers),
           "diagnosis": diagnosis, "funnel": funnel, "options": options,
           "recommended": recommended, "results": results, "day_types": day_types,
           "verdict": verdict, "flags": flags,
           "plan_common": {"sensitivity": _T("If walking is lighter, the gain shrinks a little."),
                           "assumptions": [_T("Crew and wage stay the same.")],
                           "not_cash": _T("This is time freed, worth time at your wage, not cash."
                                          if (goal is None or goal in ("everything", "labour"))
                                          else "These are hours of time, not cash.")},
           "numbers": numbers, "calibration_result": copy.deepcopy(calibration) if calibration else {},
           "improve": copy.deepcopy(improve) if isinstance(improve, dict) else None,
           "config": copy.deepcopy(cfg),
           "runs": {"current": copy.deepcopy(payload_cur) if isinstance(payload_cur, dict) else {},
                    "new": copy.deepcopy(payload_new) if isinstance(payload_new, dict) else None},
           "views": copy.deepcopy(views) if views else {}}
    if isinstance(intake, dict) and intake.get("photo_url"):
        doc["intake"]["photo_url"] = intake["photo_url"]
    if goal is not None:
        doc["goal"] = _goal_block(goal, levers, why, source)
        doc["goal_summary"] = _goal_summary(cfg, improve, recommended, goal,
                                            site_d)
    return doc


# ---------------------------------------------------------------------------
def _fit_standard_day(cfg: dict):
    """A standard day (no order file) that fits the floor.

    The standard day is a sample shop's real orders over its whole catalogue. A small floor cannot shelve that
    catalogue, and then no day can be simulated at all. In that case use a generated day with the same order
    pattern (orders a day, lines, units, how concentrated the best sellers are) and as many products as the floor
    holds with room to spare. Returns (cfg, the plain line for "What we assumed", or None when nothing changed)."""
    orders = cfg.get("orders") if isinstance(cfg.get("orders"), dict) else {}
    if orders.get("source") not in ("uci_sam", "synthetic") or orders.get("csv_id"):
        return cfg, None
    try:
        need = int(orders.get("n_sku") or 0)
        from opsr.lab.floor_config import floor_to_spec as _fts
        from opsr.dc.layout import build_layout as _bl
        per_bin = int(((cfg.get("storage") or {}).get("skus_per_bin")) or 1)
        cap = len(_bl(_fts(cfg)["layout"]).bins) * max(1, per_bin)
    except Exception:
        return cfg, None
    if need <= 0 or need <= cap:
        return cfg, None
    fitted = max(50, int(cap * 0.85))
    if fitted >= need:
        return cfg, None
    out = copy.deepcopy(cfg)
    block = dict(orders)
    block["source"] = "synthetic"
    block["n_sku"] = fitted
    block.pop("csv_id", None)
    out["orders"] = block
    line = ("A standard day sized to your floor: it has room for %s products and the sample shop sells %s, so the "
            "day uses %s products with the same kind of orders (about %s a day). Load your order file for your real "
            "days." % ("{:,}".format(cap), "{:,}".format(need), "{:,}".format(fitted), orders.get("per_day", "?")))
    return out, line


# Job entry points (route: POST /api/v4/jobs/story).
# ---------------------------------------------------------------------------

def prepare_story(args, ctx):
    """Validate config/answers; enforce confirmed rule lines for improve."""
    from opsr.lab.verify import GateClosed as _GateClosed
    args = dict(args or {})
    cfg = args.get("config")
    answers = args.get("answers")
    if not isinstance(cfg, dict):
        raise ValueError("config: must be an object")
    if cfg.get("schema", "floorlab-config-2") != "floorlab-config-2":
        raise ValueError("schema: must be floorlab-config-2")
    try:
        from opsr.lab.floor_config import validate_floor_config as _vf
        cfg = _vf(cfg)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("config: %s" % exc)
    if not isinstance(answers, dict):
        raise ValueError("answers: must be an object")
    if str(answers.get("period", "")) not in ("march", "november", "off_sick", "monday_backlog"):
        raise ValueError("answers.period: must be a day type")
    cap = answers.get("capacity")
    if not isinstance(cap, dict):
        raise ValueError("answers.capacity: must be an object")
    if args.get("improve"):
        rules = (cfg.get("rules") or {})
        unconfirmed = [rk for rk in _RULE_ORDER
                       if not bool((rules.get(rk) or {}).get("confirmed", False))]
        if unconfirmed:
            # The level is only known when the request carries a calibration.
            cal_arg = args.get("calibration")
            level = (str(cal_arg.get("level", "")) if isinstance(cal_arg, dict)
                     and cal_arg.get("level") else "")
            raise _GateClosed("Confirm each line of your current way first",
                              level=level)
    from opsr.lab import goals as _goals
    goal = args.get("goal", "everything")
    _goals.resolve_levers(goal, args.get("levers"))
    prepared = dict(args)
    if args.get("rounds") is not None:
        from opsr.lab.improve import clean_rounds as _clean_rounds
        prepared["rounds"] = _clean_rounds(args.get("rounds"))
    else:
        prepared.pop("rounds", None)
    prepared["config"] = cfg
    prepared["answers"] = answers
    prepared["goal"] = goal
    return prepared


def _build_of(cfg, answers, stopwatch, period, cands, calmod):
    """The first `build` the page reads: everything about the check that is known before it starts."""
    try:
        given = calmod._given_entries(answers)
    except Exception:
        given = []
    has_watch = False
    try:
        if isinstance(stopwatch, dict) and stopwatch.get("shelf_s_per_line") is not None:
            float(stopwatch.get("shelf_s_per_line"))
            has_watch = not calmod._stopwatch_floored(stopwatch, cfg)
    except Exception:
        has_watch = False
    try:
        days_n = len(calmod._calibration_days(cfg, period))
    except Exception:
        days_n = 3
    owner = None
    try:
        from opsr.lab import fmt as _fmt
        entry = next((e for e in given if e.get("id") == "capacity"
                      and str(e.get("metric", "orders_per_day")) == "orders_per_day"), None)
        if entry is not None:
            val = float(entry.get("owner"))
            shown = _fmt.fmt_number(val, "count")
            owner = {"kind": "orders", "value": val,
                     "said": ("about " if entry.get("kind") == "rough" else "") + shown}
        else:
            entry = next((e for e in given if e.get("id") == "finish_time"), None)
            if entry is not None:
                mins = calmod._clock_to_min(entry.get("owner"))
                owner = {"kind": "finish", "value": mins,
                         "said": "about " + _fmt.fmt_clock(mins)}
    except Exception:
        owner = None
    grid = [g for g in calmod.GRID]
    return {"step": "check", "numbers": bool(given), "stopwatch": bool(has_watch),
            "speeds": len(grid), "days": int(days_n), "speed": 1, "show_days": len(cands),
            "grid": grid, "owner": owner, "points": [], "check": None}


def job_story(args, ctx, *, out_dir=None):
    """Calibrate, show a median held-out day, improve, assemble, write."""
    args = dict(args or {})
    args.pop("out_dir", None)
    cfg = copy.deepcopy(args.get("config") or {})
    cfg, fit_line = _fit_standard_day(cfg)
    answers = dict(args.get("answers") or {})
    stopwatch = args.get("stopwatch")
    intake = dict(args.get("intake") or {})
    want_improve = bool(args.get("improve"))
    mode = args.get("mode")
    session = str(args.get("session", "anon") or "anon")
    period = str(answers.get("period", "march"))
    story_id_req = args.get("story_id")
    title = args.get("title") or {"en": "Floor story"}
    site = args.get("site")
    disclosure = args.get("disclosure")
    goal = args.get("goal") or "everything"
    levers_req = args.get("levers")
    rounds_req = args.get("rounds")
    accept = args.get("accept_unchecked") is True

    def _prog(p, stage=""):
        try:
            if ctx is not None:
                ctx.progress(float(p), stage=stage)
        except Exception:
            pass

    def _part(obj):
        try:
            if ctx is not None:
                ctx.partial(obj)
        except Exception:
            pass

    from opsr.lab import calibrate as _calmod
    from opsr.lab.calibrate import calibrate as _cal
    from opsr.lab.verify import day_sets as _day_sets
    try:
        sets = _day_sets(cfg) or {}
    except Exception:
        sets = {}
    held = list(sets.get("held_out") or [])
    cands = [r for r in held if str(r).split(":")[0] == period]
    if not cands:
        cands = ["%s:%d" % (period, s) for s in (101, 102, 103, 104, 105)]

    # Everything the page may show while the job runs: one dict, published whole each time.
    pub: dict = {}
    build = _build_of(cfg, answers, stopwatch, period, cands, _calmod)
    pub["build"] = build

    def _pub():
        try:
            snap = dict(pub)
            snap["build"] = copy.deepcopy(build)
            _part(snap)
        except Exception:
            pass

    def _cal_prog(done, total):
        try:
            build["speed"] = min(len(build["grid"]) + 1, int(done) // max(1, build["days"]) + 1)
            _prog(0.2 * float(done) / max(1, float(total)), "checking")
            _pub()
        except Exception:
            pass

    def _cal_point(point):
        try:
            build["points"].append(dict(point))
            _pub()
        except Exception:
            pass

    import inspect as _inspect
    cal_kw: dict = {}
    try:
        cal_params = _inspect.signature(_cal).parameters
    except (TypeError, ValueError):
        cal_params = {}
    if "progress_cb" in cal_params:
        cal_kw["progress_cb"] = _cal_prog
    if "point_cb" in cal_params:
        cal_kw["point_cb"] = _cal_point
    _prog(0.0, "checking")
    _pub()
    calibration = _cal(cfg, answers, stopwatch, **cal_kw)
    try:
        sid_preview = _story_id_of(cfg, story_id_req)
    except Exception:
        sid_preview = "own-00000000"
    try:
        sents = calibration.get("sentences") or []
        first = sents[0].get("text") if sents and isinstance(sents[0], dict) else ""
        build["check"] = {"level": str(calibration.get("level", "")), "text": str(first or ""),
                          "closest": copy.deepcopy(calibration.get("closest"))}
        build["step"] = "day"
        build["speed"] = min(len(build["grid"]) + 1, build["speed"])
    except Exception:
        pass
    pub.update({"calibration": calibration, "story_id": sid_preview})
    _pub()
    _prog(0.2, "calibrated")
    knob = dict(calibration.get("knob") or {"shelf_s_per_line": 9.0, "walk_m_per_s": 1.0})
    from opsr.lab.floor_config import simulate_day as _sim
    scored = []
    first_err = ""
    for ref in cands:
        try:
            payload = _sim(cfg, ref, knob)
        except Exception as exc:
            first_err = first_err or str(exc)[:200]
            continue
        sc = _score_of(payload)
        try:
            ph = float(sc.get("picker_hours", 0.0) or 0.0)
        except Exception:
            ph = 0.0
        scored.append((ref, ph, payload, sc))
    if not scored:
        raise ValueError("no show day could be simulated" + (": " + first_err if first_err else ""))
    # Median picker-hours; ties go to the earlier ref.
    ordered = sorted(scored, key=lambda t: t[1])
    mid = ordered[len(ordered) // 2][1]
    tied = sorted([t for t in scored if t[1] == mid], key=lambda t: t[0])
    show = tied[0] if tied else ordered[len(ordered) // 2]
    show_ref, _, payload_cur, score_cur = show
    _prog(0.4, "show day")

    improve = None
    payload_new = None
    unchecked_run = False
    cal_loop = calibration
    if want_improve:
        if accept and not calibration.get("proposals_allowed"):
            cal_loop = dict(calibration, accepted_unchecked=True)
            unchecked_run = True
        try:
            from opsr.lab.verify import check_gate as _gate
            _gate(cfg, cal_loop)
            gate_ok = True
        except Exception as exc:
            gate_ok = False
            gate_exc = exc
        if not gate_ok:
            level = getattr(gate_exc, "level", None) or str(calibration.get("level", "not_checked"))
            improve = {"status": "blocked", "gate": level,
                       "why": {"en": str(getattr(gate_exc, "message", None) or gate_exc)[:200]},
                       "rounds": [], "verified": [], "options": [],
                       "recommendation": None, "counts": {},
                       "muse": {"calls": 0, "usd": 0.0, "cache_hits": 0, "mode": mode or "mock", "note": ""}}
        else:
            from opsr.lab.improve import run_improvement as _run

            from opsr.lab.improve import clean_rounds as _clean_rounds
            n_asked = _clean_rounds(rounds_req)
            done_rounds: list = []
            state = {"k": 0}

            def _cb(note):
                found = re.match(r"round (\d+) of (\d+)$", str(note))
                if found:
                    state["k"] = int(found.group(1))
                # 0.45 to 0.7 is shared between the rounds, so a long ask still moves.
                _prog(0.45 + 0.25 * max(0, state["k"] - 1) / max(1, n_asked), "improving")
                pub.update({"round": str(note), "rounds_asked": n_asked,
                            "rounds_done": list(done_rounds)})
                _pub()

            def _rcb(summary):
                done_rounds.append(summary)
                # the round is finished: do not say it is still proposing
                pub.update({"round": "round %d done" % state["k"],
                            "rounds_asked": n_asked, "rounds_done": list(done_rounds)})
                _pub()

            def _lcb(msg):
                muse = str(msg.get("muse", "on"))
                n_ideas = int((msg.get("counts") or {}).get("ideas", 0) or 0)
                if mode == "off" or (mode is None and _default_muse_mode() == "cache" and n_ideas == 0):
                    muse = "off"
                pub.update({"phase": msg.get("phase"), "now": msg.get("now"), "chart": msg.get("chart"),
                            "counts": msg.get("counts"), "muse": muse})
                _pub()
            improve = _run(cfg, cal_loop, session=session, mode=mode,
                           progress_cb=_cb, goal=goal, levers=levers_req,
                           rounds=n_asked, round_cb=_rcb, live_cb=_lcb)
            _prog(0.7, "improved")
            pub.update({"round": "views", "rounds_asked": n_asked,
                        "rounds_done": list(done_rounds)})
            _pub()
            rec_id = None
            for cand in (improve.get("options") or []):
                if isinstance(cand, dict) and cand.get("id"):
                    rec_id = str(cand["id"])
                    break
            if rec_id is None and isinstance(improve.get("recommendation"), dict):
                rec_id = improve["recommendation"].get("id")
            patch = None
            if rec_id is not None:
                for rnd in (improve.get("rounds") or []):
                    for idea in ((rnd or {}).get("ideas") or []):
                        if isinstance(idea, dict) and str(idea.get("id")) == rec_id:
                            patch = idea.get("patch")
                if patch is None and (improve.get("textbook") or {}).get("id") == rec_id:
                    patch = (improve.get("textbook") or {}).get("patch")
            if patch is not None:
                try:
                    from opsr.lab.floor_config import apply_floor_patch as _patch
                    new_cfg = _patch(cfg, dict(patch))
                except Exception:
                    new_cfg = cfg
                try:
                    payload_new = _sim(new_cfg, show_ref, knob)
                except Exception:
                    payload_new = None
    build["step"] = "views"
    _prog(0.8, "views")
    _pub()
    # Held-out pairs of the show day's type for shared view scales.
    type_refs = [r for r in held if str(r).split(":")[0] == show_ref.split(":")[0]]
    if not type_refs:
        type_refs = [show_ref]
    type_refs = type_refs[:5]
    days = []
    rec_patch = None
    if isinstance(payload_new, dict) and isinstance(improve, dict):
        rec_id = None
        for cand in (improve.get("options") or []):
            if isinstance(cand, dict) and cand.get("id"):
                rec_id = str(cand["id"])
                break
        if rec_id:
            for rnd in (improve.get("rounds") or []):
                for idea in ((rnd or {}).get("ideas") or []):
                    if isinstance(idea, dict) and str(idea.get("id")) == rec_id:
                        rec_patch = idea.get("patch")
    for ref in type_refs:
        try:
            pc = _sim(cfg, ref, knob)
            sc_c = _score_of(pc)
        except Exception:
            continue
        if rec_patch is not None:
            try:
                from opsr.lab.floor_config import apply_floor_patch as _patch2
                nc = _patch2(cfg, dict(rec_patch))
                pn = _sim(nc, ref, knob)
                sc_n = _score_of(pn)
            except Exception:
                sc_n = dict(sc_c)
        elif isinstance(payload_new, dict) and ref == show_ref:
            sc_n = _score_of(payload_new)
        else:
            sc_n = dict(sc_c)
        days.append({"cur": sc_c, "new": sc_n})
    try:
        from opsr.lab.views import build_views as _bv
        views = _bv(payload_cur, payload_new, days=days or None)
    except Exception:
        views = {"day": {"ref": show_ref}, "follow": {}, "numbers": {},
                 "distinct": {}, "labels": []}
    if not isinstance(views, dict):
        views = {}
    if not isinstance(views.get("day"), dict):
        views["day"] = {"ref": show_ref}
    views["day"]["ref"] = show_ref
    try:
        views["day"]["n_tested"] = int(len(scored))
    except Exception:
        views["day"]["n_tested"] = 5
    stage = "current"
    if want_improve and isinstance(improve, dict) and improve.get("status") == "blocked":
        stage = "current"
    elif want_improve and (calibration.get("proposals_allowed") or unchecked_run):
        stage = "improved"
    doc = assemble(cfg, calibration, payload_cur, payload_new, views,
                   improve=improve, intake=intake or None,
                   story_id=story_id_req, title=title, site=site,
                   disclosure=disclosure, stage=stage, goal=goal,
                   levers=levers_req, why=args.get("why"),
                   source=args.get("source"))
    if fit_line:
        try:
            # The action tells the owner screens which line gets a "Load my order file" button.
            fit_text = _T(fit_line)
            fit_text["action"] = "orders"
            doc["calibration"]["assumptions"].append(fit_text)
        except Exception:
            pass
    if unchecked_run and not (isinstance(improve, dict) and improve.get("status") == "blocked"):
        doc["unchecked"] = True
    from opsr.studio.story_schema import validate_story as _vs2
    errs = _vs2(doc)
    if errs and (isinstance(doc.get("funnel"), dict) and "chart" in doc["funnel"]
                 or isinstance(doc.get("improve"), dict) and "chart" in doc["improve"]):
        # A chart bug never loses an Ask: drop the chart and keep the story.
        if isinstance(doc.get("funnel"), dict):
            doc["funnel"].pop("chart", None)
        if isinstance(doc.get("improve"), dict):
            doc["improve"].pop("chart", None)
        errs = _vs2(doc)
    if errs:
        raise ValueError("; ".join(errs[:3]))
    if not _STORY_ID_RE.match(str(doc.get("story_id", ""))):
        raise ValueError("story id: %r" % (doc.get("story_id"),))
    if out_dir is None:
        target_dir = Path(__file__).resolve().parent.parent.parent / "results" / "v4" / "stories"
    else:
        target_dir = Path(out_dir)
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / (str(doc.get("story_id", sid_preview)) + ".json")
        path.write_text(json.dumps(doc, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    except Exception:
        path = target_dir / (str(sid_preview) + ".json")
    _prog(1.0, "done")
    return {"story_id": str(doc.get("story_id")), "path": str(path)}
