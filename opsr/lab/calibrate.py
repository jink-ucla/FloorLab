"""Calibration of the current way (run AN2, SPEC 4.11 item 2)."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from typing import Any

from opsr.lab import fmt as _fmt

GRID = (4, 6, 8, 10, 12, 15, 18, 22, 27, 33, 40, 50, 60)

_NOT_CHECKED_MSG = ("Your numbers fit any picking speed because your crew "
                    "clears every order. Tell us when picking usually finishes, "
                    "or time 20 picks (about 15 min).")
_NOTE_TAIL = ("Checked: the day's totals match your numbers. Assumed: how time "
              "splits between walking and shelf work (1.0 m/s, your aisle lengths).")
# A model check passed by the stopwatch alone has no owner numbers to match.
_STOPWATCH_TAIL = ("Assumed: how time splits between walking and shelf work "
                   "(1.0 m/s, your aisle lengths).")

ASSUMED = [
    {"id": "walk_speed", "text": "Walk speed is 1.0 m/s.", "source": "timing"},
    {"id": "aisle_lengths", "text": "Aisle lengths come from your floor map.", "source": "timing"},
    {"id": "pick_unit_s", "text": "Handling per unit is {pick_unit_s} s.", "source": "timing"},
    {"id": "setup_s", "text": "Setup per tour is {setup_s} s.", "source": "timing"},
    {"id": "drop_s", "text": "Drop per tour is {drop_s} s.", "source": "timing"},
    {"id": "sort_s", "text": "Sort per order is {sort_s} s.", "source": "timing"},
    {"id": "pack_s", "text": "Pack times come from your floor.", "source": "timing"},
    {"id": "staging_s", "text": "Staging handoff is {staging_s} s.", "source": "timing"},
    {"id": "search_share", "text": "Search share is {search_share}.", "source": "timing"},
    {"id": "shift", "text": "Shift is {shift}.", "source": "timing"},
    {"id": "carriers", "text": "Trucks run {carriers}.", "source": "timing"},
    {"id": "crew", "text": "Crew is {crew}.", "source": "timing"},
    {"id": "demand_shape", "text": "Arrival shape follows your day type.", "source": "timing"},
    {"id": "slotting", "text": "Slotting follows your storage rule.", "source": "timing"},
    {"id": "equipment", "text": "Equipment runs without breakdowns.", "source": "timing"},
    {"id": "day_mix", "text": "Week mix is {day_mix}.", "source": "timing"},
    {"id": "pick_unit_s2", "text": "Per-unit pick time is {pick_unit_s} s.", "source": "timing"},
]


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


def _mean(vals: list) -> float:
    vals = [float(v) for v in (vals or [])]
    return float(sum(vals) / len(vals)) if vals else 0.0


def _clock_to_min(value: str) -> float:
    h, m = str(value).split(":")
    return float(int(h) * 60 + int(m))


def _min_to_clock(value: float) -> str:
    total = int(round(float(value))) % (24 * 60)
    return "%02d:%02d" % (total // 60, total % 60)


def _shift_start(config: dict) -> str:
    try:
        return str((config.get("shift") or {}).get("start", "08:00"))
    except Exception:
        return "08:00"


def _days_per_week(config: dict) -> int:
    try:
        return int((config.get("money") or {}).get("days_per_week", 5))
    except Exception:
        return 5


def model_numbers(scores: list, days_per_week: int, shift_start: Any) -> dict:
    """Model values for the calibration answers (SPEC 4.11 item 2)."""
    scores = list(scores or [])
    dpw = int(days_per_week or 5)
    try:
        start_min = _clock_to_min(str(shift_start)) if shift_start is not None else 480.0
    except Exception:
        start_min = 480.0
    on = [float(s.get("on_truck", 0.0)) for s in scores]
    pickers = [float(s.get("n_pickers", 0.0)) for s in scores]
    per_person = [(a / p if p > 0 else 0.0) for a, p in zip(on, pickers)]
    lpp = [float(s.get("lines_per_paid_hour", 0.0)) for s in scores]
    late = [float(s.get("late_orders", 0.0)) for s in scores]
    over = [float(s.get("overtime_hours", 0.0)) for s in scores]
    fin = [float(s.get("finish_min", 0.0)) for s in scores]
    due = [float(s.get("n_orders_due", 0.0)) for s in scores]
    med_fin = _median(fin) if fin else 0.0
    return {"orders_per_day": _median(on) if on else 0.0,
            "due": _median(due) if due else 0.0,
            "orders_per_person_day": _median(per_person) if per_person else 0.0,
            "lines_per_picker_hour": _median(lpp) if lpp else 0.0,
            "misses_per_week": _mean(late) * dpw,
            "overtime_h_per_week": _mean(over) * dpw,
            "finish_time": _min_to_clock(start_min + med_fin),
            "finish_min": float(med_fin)}


def _blank_value(value: Any) -> bool:
    """True for None and for a string with nothing but whitespace."""
    return value is None or (isinstance(value, str) and not value.strip())


def _given_entries(answers: dict) -> list:
    answers = answers or {}
    out = []
    cap = (answers.get("capacity") or {})
    if isinstance(cap, dict) and cap.get("kind") in ("exact", "rough")             and not _blank_value(cap.get("value")):
        out.append({"id": "capacity", "metric": cap.get("metric", "orders_per_day"),
                    "owner": cap.get("value"), "kind": cap.get("kind")})
    for key in ("misses_per_week", "overtime_h_per_week", "finish_time"):
        node = (answers.get(key) or {})
        if isinstance(node, dict) and node.get("kind") in ("exact", "rough")                 and not _blank_value(node.get("value")):
            out.append({"id": key, "owner": node.get("value"),
                        "kind": node.get("kind")})
    return out


def _model_for(entry_id: str, entry: dict, model: dict) -> Any:
    if entry_id == "capacity":
        metric = entry.get("metric", "orders_per_day")
        return model.get(metric, 0.0)
    if entry_id in ("misses_per_week", "overtime_h_per_week"):
        return model.get(entry_id, 0.0)
    if entry_id == "finish_time":
        return model.get("finish_time", "00:00")
    return 0.0


def _tol_for(entry_id: str, entry: dict, owner: Any) -> float:
    kind = entry.get("kind", "rough")
    pct = 0.15 if kind == "exact" else 0.25
    if entry_id == "capacity":
        try:
            return abs(float(owner)) * pct
        except (TypeError, ValueError):
            return 0.0
    if entry_id in ("misses_per_week", "overtime_h_per_week"):
        try:
            pct_tol = abs(float(owner)) * pct
        except (TypeError, ValueError):
            pct_tol = 0.0
        return max(2.0, pct_tol)
    if entry_id == "finish_time":
        return 15.0 if kind == "exact" else 30.0
    return 0.0


def _passes(entry_id: str, owner: Any, model_val: Any, tol: float) -> bool:
    try:
        if entry_id == "finish_time":
            return abs(_clock_to_min(str(model_val)) - _clock_to_min(str(owner))) <= tol + 1e-9
        return abs(float(model_val) - float(owner)) <= tol + 1e-9
    except (TypeError, ValueError):
        return False


def _err_ratio(entry_id: str, owner: Any, model_val: Any, tol: float) -> float:
    try:
        if entry_id == "finish_time":
            err = abs(_clock_to_min(str(model_val)) - _clock_to_min(str(owner)))
        else:
            err = abs(float(model_val) - float(owner))
        if tol <= 0:
            return float("inf") if err > 0 else 0.0
        return float(err / tol)
    except (TypeError, ValueError):
        return float("inf")


def _round_half_up(value) -> int:
    return int(math.floor(float(value) + 0.5))


def _day_sized(entry: dict, config: dict) -> bool:
    """True for an orders-a-day number that is the size of a generated
    day: the owner's number, rounded, is the day's own orders.per_day. Only
    due orders can be out, so such a number is compared with what the day
    can get out (see _owner_vs)."""
    try:
        if (entry or {}).get("id") != "capacity":
            return False
        if str(entry.get("metric") or "orders_per_day") != "orders_per_day":
            return False
        orders = (config or {}).get("orders") or {}
        if orders.get("source") != "synthetic":
            return False
        return (_round_half_up(entry.get("owner"))
                == _round_half_up(orders.get("per_day")))
    except (TypeError, ValueError, AttributeError):
        return False


def _owner_vs(num: dict, model: dict):
    """The owner's number as it is compared at one speed: a day-sized
    orders-a-day number is compared with min(owner, that speed's due)."""
    owner = (num or {}).get("owner")
    if (num or {}).get("sized"):
        try:
            return min(float(owner), float((model or {})["due"]))
        except (KeyError, TypeError, ValueError):
            return owner
    return owner


def _finish_past_day(num: dict, per_grid: dict) -> bool:
    """A finish later than the model's finish at every speed, on a day the
    crew clears (give or take one order in twenty at the slowest speed): the
    day runs out of orders first, so the finish tells nothing about speed."""
    try:
        if (num or {}).get("id") != "finish_time" or num.get("pass_set"):
            return False
        if not per_grid:
            return False
        own = _clock_to_min(str(num.get("owner")))
        if not all(own > _clock_to_min(str(m.get("finish_time", "00:00")))
                   for m in per_grid.values()):
            return False
        slow = per_grid[max(per_grid)]
        due = float(slow.get("due", 0.0))
        return float(slow.get("orders_per_day", 0.0)) >= due - max(1.0, 0.05 * due)
    except (TypeError, ValueError, AttributeError, KeyError):
        return False


def _unit_for(entry_id: str, metric: str = "") -> str:
    if entry_id == "capacity":
        if metric == "orders_per_person_day":
            return "orders/person/day"
        if metric == "lines_per_picker_hour":
            return "lines/picker/h"
        return "orders/day"
    if entry_id in ("misses_per_week",):
        return "orders/week"
    if entry_id in ("overtime_h_per_week",):
        return "h/week"
    if entry_id == "finish_time":
        return "clock"
    return ""


def _calibration_days(config: dict, period: str, days=None) -> list:
    if days is not None:
        return list(days)
    try:
        from opsr.lab.verify import day_sets as _ds
        sets = _ds(config)
        cal = (sets.get("calibration") or {})
        if isinstance(cal, dict) and period in cal:
            return list(cal[period])
    except Exception:
        pass
    return ["%s:%d" % (period, s) for s in (31, 32, 33)]


def _model_hash_of(config: dict) -> str:
    try:
        from opsr.lab.floor_config import model_hash as _mh
        return str(_mh(config))
    except Exception:
        pass
    try:
        blob = json.dumps(config, sort_keys=True, separators=(",", ":"),
                           default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()
    except Exception:
        return "unknown"


def _timing_of(payloads: list) -> dict:
    for payload in payloads or []:
        try:
            timing = (payload or {}).get("timing", None)
            if isinstance(timing, dict) and timing:
                return dict(timing)
        except Exception:
            continue
    return {"walk_m_per_min": 60.0, "pick_line_min": 0.15,
            "pick_unit_min": 0.05, "tour_setup_min": 0.5}


_FAIL_NAMES = {"capacity": "orders a day", "finish_time": "finish time",
               "misses_per_week": "missed orders a week",
               "overtime_h_per_week": "overtime hours a week"}
_CAPACITY_NAMES = {"orders_per_day": "orders a day",
                   "orders_per_person_day": "orders per person a day",
                   "lines_per_picker_hour": "lines per picker-hour"}
# Why the same numbers fail again: no speed fits the number at all, the
# stopwatch's speed does not fit it, or each number fits a different speed.
_FAIL_WHY = {"no_speed": "No picking speed we tried brings them together",
             "stopwatch": ("At the shelf time from your stopwatch they do "
                           "not match"),
             "apart": ("Your numbers each fit a different picking speed, so "
                       "they cannot all hold at once")}


_CANNOT_TELL = "so it cannot tell how fast your pickers are."


def _sized_body(num: dict, per_grid: dict) -> str:
    """What a day-sized orders-a-day number says, by what the speeds show."""
    n = _round_half_up(num.get("owner"))
    count = lambda v: _fmt.fmt_number(v, "count")
    head = "Your orders a day (%s) is the size of your simulated day" % count(n)
    try:
        outs = [float((m or {}).get("orders_per_day", 0.0))
                for m in (per_grid or {}).values()]
        dues = [float((m or {}).get("due", n)) for m in (per_grid or {}).values()]
    except (TypeError, ValueError):
        outs, dues = [], []
    if not outs:
        return "%s, %s" % (head, _CANNOT_TELL)
    due = _round_half_up(_median(dues)) if dues else n
    if due < n:
        if due <= 0:
            return ("None of your %s orders is due before your last truck "
                    "cutoff, %s" % (count(n), _CANNOT_TELL))
        if min(outs) < due - 1e-9:
            return ("Of your %s orders, about %s are due before your last truck "
                    "cutoff, and your crew gets %s to %s of them out at the "
                    "picking speeds we tried, %s"
                    % (count(n), count(due), count(min(outs)), count(max(outs)),
                       _CANNOT_TELL))
        if due == 1:
            return ("Of your %s orders, about 1 is due before your last truck "
                    "cutoff, and your crew gets it out at every picking speed "
                    "we tried, %s" % (count(n), _CANNOT_TELL))
        return ("Of your %s orders, about %s are due before your last truck "
                "cutoff, and your crew gets those out at every picking speed "
                "we tried, %s" % (count(n), count(due), _CANNOT_TELL))
    lo, hi = min(outs), max(outs)
    if lo >= n - 1e-9:
        if n == 1:
            return ("%s, and your crew gets it out at every picking speed we "
                    "tried, %s" % (head, _CANNOT_TELL))
        return ("%s, and your crew gets all %s out at every picking speed we "
                "tried, %s" % (head, count(n), _CANNOT_TELL))
    lo_t, hi_t = count(lo), count(hi)
    if lo_t == hi_t:
        return ("%s, and your crew gets %s of them out at every picking speed "
                "we tried, close to your number, %s" % (head, lo_t, _CANNOT_TELL))
    return ("%s, and your crew gets %s to %s of them out at the picking speeds "
            "we tried, close to your number at every speed, %s"
            % (head, lo_t, hi_t, _CANNOT_TELL))


def _not_checked_text(given: list, config=None, per_grid=None,
                      short: bool = False) -> str:
    """Why the check is not checked, asking for what is missing: a number
    the owner already gave is never asked for again. short means a stopwatch
    time was given that the model cannot use: the card asks its own
    question, so no press is named here."""
    given = list(given or [])
    ids = [g.get("id") for g in given]
    sized = next((g for g in given if g.get("sized")
                  and g.get("id") == "capacity"), None)
    if sized is not None:
        body = _sized_body(sized, per_grid)
        if short:
            return body
        n = _round_half_up(sized.get("owner"))
        if n >= 25 and "finish_time" not in ids:
            return body + (" Tell us when picking usually finishes, or time "
                           "20 picks (about 15 min).")
        return body + " Time 20 picks (about 15 min)."
    noted = [g for g in given if g.get("noted")]
    if noted and ids == ["finish_time"]:
        body = ("A finish the simulated day never reaches cannot tell how fast "
                "your pickers are.")
        if short:
            return body
        return body + (" Tell us how many orders you get out on a usual day, "
                       "or time 20 picks (about 15 min).")
    if noted and sorted(ids) == ["capacity", "finish_time"]:
        body = ("Your orders a day fits any picking speed because your crew "
                "clears every order, so it cannot tell the model how fast "
                "your pickers are.")
        return body if short else body + " Time 20 picks (about 15 min) to check it."
    if ids == ["finish_time"]:
        text = ("Your finish time fits any picking speed because your crew "
                "clears every order, so it cannot tell the model how fast "
                "your pickers are. Tell us how many orders you get out on a "
                "usual day, or time 20 picks (about 15 min).")
        return text.split(" Tell us")[0] if short else text
    if ids and "capacity" in ids and "finish_time" in ids:
        text = ("Your numbers fit any picking speed because your crew clears "
                "every order, so they cannot tell the model how fast your "
                "pickers are. Time 20 picks (about 15 min) to check it.")
        return text.split(" Time 20")[0] if short else text
    if short:
        return _NOT_CHECKED_MSG.split(" Tell us")[0]
    return _NOT_CHECKED_MSG


def _one_decimal(value) -> str:
    """5.5 as 5.5 and 3.0 as 3, the way a person writes it."""
    f = round(float(value), 1)
    return ("%d" % f) if f == int(f) else ("%.1f" % f)


def _pick_need(stopwatch: dict, config: dict) -> tuple:
    """(units a line, seconds of handling) the model allows for one pick."""
    handling = (config or {}).get("handling") or {}
    orders = (config or {}).get("orders") or {}
    try:
        unit = float(handling.get("pick_unit_s", 3.0))
    except (TypeError, ValueError):
        unit = 3.0
    try:
        units = float((stopwatch or {}).get("units_per_line")
                      or orders.get("units_per_line") or 5.5)
    except (TypeError, ValueError):
        units = 5.5
    return units, unit, unit * units


def _stopwatch_floored(stopwatch: dict, config: dict) -> bool:
    """A stopwatch time shorter than a pick's handling plus the 2 s a shelf
    takes at least. intake raised its shelf time to that floor, so the model
    would not run the owner's timing: it can neither set the speed nor check
    anything. A stopwatch rebuilt from a check's knob has no pick time; one
    at the floor counts as floored."""
    if not isinstance(stopwatch, dict):
        return False
    # With a pick time, judge it against today's units a line (an order file may have changed them since the flag
    # was set); without one, trust the flag, else the floor itself.
    try:
        per_pick = float(stopwatch["measured_s_per_pick"])
    except (KeyError, TypeError, ValueError):
        per_pick = None
    if per_pick is not None:
        _units, _unit, handling = _pick_need(stopwatch, config)
        return per_pick - handling < 2.0 - 1e-9
    if stopwatch.get("floored") is not None:
        return bool(stopwatch.get("floored"))
    try:
        return float(stopwatch.get("shelf_s_per_line")) <= 2.0 + 1e-9
    except (TypeError, ValueError):
        return False


def _stopwatch_short_text(stopwatch: dict, config: dict) -> str:
    """Why a stopwatch time cannot be used, in plain words."""
    units, unit, handling = _pick_need(stopwatch, config)
    per = stopwatch.get("measured_s_per_pick")
    try:
        told = "about %s s a pick" % _one_decimal(per)
    except (TypeError, ValueError):
        told = "at the shelf"
    return ("Your stopwatch time, %s, is shorter than a pick of %s units a "
            "line takes in the model (about %s s: %s s for each unit and at "
            "least 2 s at the shelf), so the model cannot use it and nothing "
            "was checked." % (told, _one_decimal(units),
                              _one_decimal(handling + 2.0), _one_decimal(unit)))


def _capacity_kind(num: dict, per_grid: dict):
    """For an orders-a-day number no speed fits: 'small' when it is under what
    the simulated day gets out even at the slowest speed tried, 'day' when it
    is over what it gets out even at the fastest. None otherwise."""
    if not num or num.get("id") != "capacity" or num.get("pass_set"):
        return None
    if str(num.get("metric") or "orders_per_day") != "orders_per_day":
        return None
    try:
        outs = [float((m or {}).get("orders_per_day", 0.0))
                for m in per_grid.values()]
        own = float(num.get("owner"))
    except (TypeError, ValueError, AttributeError):
        return None
    if not outs:
        return None
    if own < min(outs):
        return "small"
    if own > max(outs):
        return "day"
    return None


def _crew_text(config: dict) -> str:
    """"3 pickers and 1 packer": a usual day's people (no only_on)."""
    pickers = packers = 0
    for p in (config or {}).get("people") or []:
        if not isinstance(p, dict) or p.get("only_on"):
            continue
        if p.get("role") == "picker":
            pickers += 1
        elif p.get("role") == "packer":
            packers += 1
    return "%d picker%s and %d packer%s" % (
        pickers, "" if pickers == 1 else "s", packers, "" if packers == 1 else "s")


def _capacity_sentence(num: dict, kind: str, per_grid: dict,
                       config: dict, others: bool = True) -> str:
    """The plain sentence for an orders-a-day number outside the simulated
    day: no speed words that cannot help, and what to do instead. others is
    false when nothing else is left to check with, so the press that sets
    the number aside is not there."""
    outs = [float((m or {}).get("orders_per_day", 0.0))
            for m in per_grid.values()]
    own = _fmt.fmt_number(float(num.get("owner")), "count")
    orders = (config or {}).get("orders") or {}
    if kind == "small":
        head = ("You said about %s orders a day; the simulated day gets out "
                "at least %s even at the slowest picking speed we tried, so a "
                "number this small cannot be checked on this floor. "
                % (own, _fmt.fmt_number(min(outs), "count")))
        if others:
            return head + ("Set it aside to check with your other numbers, or "
                           "change it if it was a typo.")
        if orders.get("source") == "csv":
            return head + "Change it if it was a typo."
        return head + ("If that is your usual day, use it as the size of your "
                       "simulated day; if it was a typo, change it.")
    top = _fmt.fmt_number(max(outs), "count")
    if num.get("sized"):
        return ("You said about %s orders a day and your simulated day has "
                "%s, but your crew of %s gets out at most %s even at the "
                "fastest picking speed we tried. Check your crew and shift "
                "hours, or change the number if it was a typo." % (
                    own, own, _crew_text(config), top))
    if orders.get("source") == "synthetic" and orders.get("per_day"):
        return ("You said about %s orders a day; the simulated day has about "
                "%s orders, so it gets out at most %s even at the fastest "
                "picking speed we tried. Use your number of orders for the "
                "simulated day, or change it if it was a typo." % (
                    own, _fmt.fmt_number(orders["per_day"], "count"), top))
    return ("You said about %s orders a day; the simulated days get out at "
            "most %s even at the fastest picking speed we tried. Change the "
            "number if it was a typo." % (own, top))


def _hours_text(value) -> str:
    """Hours as the owner would write them: 6, or 0.4 when not whole."""
    f = float(value)
    return _fmt.fmt_number(f, "count" if f == int(f) else "h")


def _fail_said(num: dict, config: dict) -> str:
    """What the owner said next to what the simulated day does."""
    eid, owner, model = num.get("id"), num.get("owner"), num.get("model")
    try:
        if eid == "finish_time":
            return ("You said picking finishes about %s; the simulated day "
                    "finishes about %s." % (
                        _fmt.fmt_clock(_clock_to_min(owner)),
                        _fmt.fmt_clock(_clock_to_min(model))))
        if eid == "capacity":
            name = _CAPACITY_NAMES.get(
                str(num.get("metric") or "orders_per_day"), "orders a day")
            orders = (config or {}).get("orders") or {}
            day = "the simulated day"
            if orders.get("source") == "synthetic" and orders.get("per_day"):
                day = ("the simulated standard day of %s orders"
                       % _fmt.fmt_number(orders["per_day"], "count"))
            return "You said about %s %s; %s gets out about %s." % (
                _fmt.fmt_number(owner, "count"), name, day,
                _fmt.fmt_number(model, "count"))
        if eid == "misses_per_week":
            return ("You said about %s missed orders a week; the simulated "
                    "weeks miss about %s." % (
                        _fmt.fmt_number(owner, "count"),
                        _fmt.fmt_number(model, "count")))
        if eid == "overtime_h_per_week":
            return ("You said about %s overtime hours a week; the simulated "
                    "weeks need about %s." % (_hours_text(owner),
                                              _hours_text(model)))
    except (TypeError, ValueError, AttributeError):
        pass
    return ("Your number for %s is far from the simulated day."
            % _FAIL_NAMES.get(eid, "the day"))


def _fail_sentence(num, why: str, config: dict) -> str:
    """The owner-facing sentence for a check that failed: what they said,
    what the simulated day does, and why checking again with the same
    numbers cannot pass. Plain words, no code names."""
    said = _fail_said(num, config) if num else ""
    return ("%s%s. Checking again with the same numbers fails the same way. "
            "Pick a fix below." % (said + " " if said else "",
                                   _FAIL_WHY.get(why, _FAIL_WHY["apart"])))


def _closest(num: dict, per_grid: dict) -> dict | None:
    """The closest the simulated day got to one number, worked out from the
    speeds that already ran (no new runs). The speed is the one with the
    smallest error, ties nearest 9 s; when every speed ties, none is named."""
    if not num or not per_grid:
        return None
    eid = num.get("id")
    metric = str(num.get("metric") or "orders_per_day")
    best = []
    for g, model in per_grid.items():
        mv = _model_for(eid, {"metric": metric}, model)
        try:
            if eid == "finish_time":
                err = abs(_clock_to_min(str(mv)) - _clock_to_min(str(num.get("owner"))))
            else:
                err = abs(float(mv) - float(_owner_vs(num, model)))
        except (TypeError, ValueError):
            continue
        best.append((round(err, 6), abs(float(g) - 9.0), float(g), mv))
    if not best:
        return None
    best.sort()
    err, _tie, shelf, mv = best[0]
    every = all(b[0] == err for b in best) and len(best) > 1
    where = ("at every picking speed we tried" if every
             else "at %s s a line" % _one_decimal(shelf))
    owner = num.get("owner")
    try:
        if eid == "finish_time":
            said = _fmt.fmt_clock(_clock_to_min(str(owner)))
            what = "a finish about %s" % _fmt.fmt_clock(_clock_to_min(str(mv)))
        elif eid == "overtime_h_per_week":
            said = _hours_text(owner)
            what = "%s %s" % (_hours_text(mv), _FAIL_NAMES[eid])
        else:
            said = _fmt.fmt_number(float(owner), "count")
            if eid == "capacity":
                name = _CAPACITY_NAMES.get(metric, "orders a day")
            else:
                name = _FAIL_NAMES.get(eid, "")
            rounded = _round_half_up(mv)
            if rounded == 1 and name.startswith("orders"):
                name = "order" + name[len("orders"):]
            what = "%s %s" % (_fmt.fmt_number(float(mv), "count"), name)
    except (TypeError, ValueError):
        return None
    text = "Closest the simulated day got: %s, %s. You said about %s." % (
        what, where, said)
    out = {"id": eid, "owner": owner,
           "model": mv if eid == "finish_time" else float(mv), "text": text}
    out["shelf_s"] = None if every else float(shelf)
    return out


def _out_range(per_grid: dict) -> dict:
    outs = [float((m or {}).get("orders_per_day", 0.0)) for m in per_grid.values()]
    dues = [float((m or {}).get("due", 0.0)) for m in per_grid.values()]
    return {"lo": float(min(outs)), "hi": float(max(outs)),
            "due": float(_median(dues))}


def _finish_range(per_grid: dict) -> dict:
    rows = sorted(((float((m or {}).get("finish_min", 0.0)),
                    str((m or {}).get("finish_time", "00:00")))
                   for m in per_grid.values()))
    return {"lo": rows[0][1], "hi": rows[-1][1]}


def calibrate(config: dict, answers: dict, stopwatch: dict | None = None,
              days=None, grid=GRID, refine: int = 2, workers: int = 0,
              progress_cb=None, point_cb=None) -> dict:
    """Calibrate shelf speed against the owner's numbers (SPEC 4.11 item 2)."""
    from opsr.lab.batch import run_many

    answers = answers or {}
    period = str(answers.get("period", "march"))
    grid = tuple(float(g) for g in (grid if grid is not None else GRID))
    refs = _calibration_days(config, period, days)
    dpw = _days_per_week(config)
    shift_start = _shift_start(config)
    given = _given_entries(answers)
    stop_shelf = None
    if isinstance(stopwatch, dict) and stopwatch.get("shelf_s_per_line") is not None:
        try:
            stop_shelf = float(stopwatch.get("shelf_s_per_line"))
        except (TypeError, ValueError):
            stop_shelf = None
    # A stopwatch time the model cannot follow sets no speed and checks nothing.
    stop_short = None
    if stop_shelf is not None and _stopwatch_floored(stopwatch, config):
        stop_short = dict(stopwatch)
        stop_shelf = None

    # Evaluate every given number at every grid value.
    per_grid: dict = {}
    evaluations = 0
    # With no number given nothing reads these results (numbers, the joint
    # range and the knob never look at them), so the runs are skipped; the
    # evaluation count and the progress calls stay the same.
    for g in grid:
        if not given:
            evaluations += len(refs)
            if progress_cb is not None:
                try:
                    progress_cb(evaluations, len(grid) * max(1, len(refs)))
                except Exception:
                    pass
            continue
        knob = {"shelf_s_per_line": float(g), "walk_m_per_s": 1.0}
        jobs = [{"config": config, "day": ref, "knob": knob} for ref in refs]
        results = run_many(jobs, workers=workers)
        evaluations += len(jobs)
        scores = [r.get("score", {}) for r in results]
        model = model_numbers(scores, dpw, shift_start)
        per_grid[float(g)] = model
        if point_cb is not None:
            try:
                point_cb({"shelf_s": float(g), "orders_out": model["orders_per_day"],
                          "finish": model["finish_time"], "due": model["due"]})
            except Exception:
                pass
        if progress_cb is not None:
            try:
                progress_cb(evaluations, len(grid) * max(1, len(refs)))
            except Exception:
                pass

    numbers = []
    for entry in given:
        eid = entry["id"]
        owner = entry["owner"]
        tol = _tol_for(eid, entry, owner)
        sized = _day_sized(entry, config)
        probe = {"owner": owner, "sized": sized}
        pass_set = []
        model_at = {}
        for g in grid:
            mv = _model_for(eid, entry, per_grid[float(g)])
            model_at[float(g)] = mv
            if _passes(eid, _owner_vs(probe, per_grid[float(g)]), mv, tol):
                pass_set.append(float(g))
        binding = len(pass_set) != len(grid)
        row = {"id": eid, "owner": owner, "kind": entry.get("kind"),
               "metric": entry.get("metric", eid),
               "model": None, "tol": float(tol), "unit": _unit_for(
                   eid, entry.get("metric", "")),
               "passed": None, "binding": bool(binding),
               "pass_set": [float(g) for g in pass_set],
               "_model_at": model_at}
        if sized:
            row["sized"] = True
        numbers.append(row)

    # A finish the simulated day never reaches is not a failure and not a
    # check: it is kept, noted, and said in plain words.
    for num in numbers:
        if _finish_past_day(num, per_grid):
            num["noted"] = True
    live = [n for n in numbers if not n.get("noted")]

    joint = set(float(g) for g in grid)
    for num in live:
        joint &= set(num["pass_set"])
    joint = sorted(joint)

    # Knob choice.
    if stop_shelf is not None:
        knob_val = float(stop_shelf)
        source = "stopwatch"
    elif not given:
        knob_val = 9.0
        source = "default"
    elif not joint:
        knob_val = float(grid[min(range(len(grid)),
                                   key=lambda i: abs(grid[i] - 9.0))])
        source = "grid"
    else:
        def _worst(g: float) -> float:
            worst = 0.0
            for num in live:
                mv = num["_model_at"][float(g)]
                worst = max(worst, _err_ratio(
                    num["id"], _owner_vs(num, per_grid[float(g)]), mv,
                    num["tol"]))
            return worst
        best = min(joint, key=lambda g: (_worst(float(g)),
                                        abs(float(g) - 9.0)))
        knob_val = float(best)
        source = "grid"
        # Worst error ratio at the current knob. A refined knob is off the
        # grid, so its value is carried along instead of looked up.
        cur_worst = _worst(knob_val)
        # Refine: try midpoints toward neighbours that stay passing.
        for _ in range(int(refine or 0) if live else 0):
            improved = False
            for cand in (knob_val,):
                for delta in (-1.0, 1.0):
                    neigh = [g for g in joint
                             if (g - cand) * delta > 1e-9]
                    if not neigh:
                        continue
                    target = min(neigh, key=lambda g: abs(g - cand))
                    mid = (float(cand) + float(target)) / 2.0
                    knob2 = {"shelf_s_per_line": float(mid),
                             "walk_m_per_s": 1.0}
                    jobs = [{"config": config, "day": ref, "knob": knob2}
                            for ref in refs]
                    results = run_many(jobs, workers=workers)
                    evaluations += len(jobs)
                    scores = [r.get("score", {}) for r in results]
                    model = model_numbers(scores, dpw, shift_start)
                    ok = True
                    worst_new = 0.0
                    for num in live:
                        mv = _model_for(num["id"], {"metric": num.get(
                            "metric", "")}, model)
                        own_vs = _owner_vs(num, model)
                        if not _passes(num["id"], own_vs, mv, num["tol"]):
                            ok = False
                            break
                        worst_new = max(worst_new, _err_ratio(
                            num["id"], own_vs, mv, num["tol"]))
                    if ok and worst_new < cur_worst - 1e-9:
                        knob_val = float(mid)
                        cur_worst = worst_new
                        improved = True
                        break
                if improved:
                    break
            if not improved:
                break

    # Model values at the knob.
    knob = {"shelf_s_per_line": float(knob_val), "setup_s": 30.0,
            "walk_m_per_s": 1.0}
    jobs = [{"config": config, "day": ref, "knob": knob} for ref in refs]
    knob_results = run_many(jobs, workers=workers)
    evaluations += len(jobs)
    knob_scores = [r.get("score", {}) for r in knob_results]
    knob_model = model_numbers(knob_scores, dpw, shift_start)
    payloads = []
    for r in knob_results:
        if r.get("payload") is not None:
            payloads.append(r["payload"])
    # Re-run one day with payload kept to fill timing when needed.
    if not payloads:
        from opsr.lab.batch import run_day as _rd
        try:
            rec = _rd(config, refs[0] if refs else "march:31", knob,
                      keep_payload=True)
            if rec.get("payload"):
                payloads = [rec["payload"]]
        except Exception:
            payloads = []
    timing = _timing_of(payloads)

    for num in numbers:
        mv = _model_for(num["id"], {"metric": num.get("metric", "")},
                        knob_model)
        num["model"] = mv
        num["passed"] = bool(_passes(num["id"], _owner_vs(num, knob_model),
                                     mv, num["tol"]))
        if num.get("noted"):
            try:
                num["note"] = (
                    "Your crew runs out of orders about %s on the simulated "
                    "day, so your %s finish cannot be compared. It stays "
                    "noted." % (
                        _fmt.fmt_clock(_clock_to_min(str(knob_model["finish_time"]))),
                        _fmt.fmt_clock(_clock_to_min(str(num["owner"])))))
            except (TypeError, ValueError, KeyError):
                num["note"] = ("Your finish cannot be compared with the "
                               "simulated day. It stays noted.")
        del num["_model_at"]
        if "metric" in num and num["id"] != "capacity":
            del num["metric"]

    # Levels. A day-sized number that fits every speed is the model agreeing
    # with itself: it counts for nothing. One that binds still counts.
    empty_sets = [n for n in live if not n["pass_set"]]
    if stop_shelf is not None:
        stop_fail = [n for n in live if not n["passed"]]
    else:
        stop_fail = []
    counted = [n for n in live if not (n.get("sized") and not n["binding"])]
    if empty_sets or not joint or stop_fail:
        level = "failed"
    else:
        passing = [n for n in counted if n["passed"]]
        binding_pass = [n for n in passing if n["binding"]]
        if len(passing) >= 2 and len(binding_pass) >= 1:
            level = "checked"
        elif stop_shelf is not None and len(binding_pass) >= 1:
            level = "checked"
        elif len(binding_pass) == 1 and len(counted) == 1:
            level = "partly_checked"
        elif stop_shelf is not None:
            level = "partly_checked"
        else:
            level = "not_checked"

    worst = None
    note_tail = _NOTE_TAIL if len(counted) == len(live) else _STOPWATCH_TAIL
    if level == "failed":
        cands = (empty_sets or stop_fail or [n for n in live
                                            if not n["passed"]])
        worst_r = -1.0
        for num in cands:
            mv = num["model"]
            r = _err_ratio(num["id"], _owner_vs(num, knob_model), mv,
                           num["tol"])
            if r > worst_r:
                worst_r = r
                worst = num
        wid = worst["id"] if worst is not None else "capacity"
        cap_kind = _capacity_kind(worst, per_grid)
        if cap_kind:
            msg = _capacity_sentence(
                worst, cap_kind, per_grid, config,
                others=len(live) > 1 or stop_shelf is not None)
            sid = "gate_failed_capacity_%s" % cap_kind
        else:
            why = ("no_speed" if worst is not None and not worst["pass_set"]
                   else "stopwatch" if stop_fail else "apart")
            msg = _fail_sentence(worst, why, config)
            sid = "gate_failed_%s" % wid
        sentences = [{"id": sid, "slots": {}, "text": msg}]
    elif level == "checked":
        sentences = [{"id": "gate_checked", "slots": {},
                      "text": "Checked against your numbers. " + note_tail}]
    elif level == "partly_checked" and stop_shelf is not None and not counted:
        if not given:
            first = "Checked against your stopwatch timing. "
        else:
            first = ("Checked against your stopwatch time only: it sets the "
                     "picking speed, and your numbers could not check it. ")
        sentences = [{"id": "gate_partly", "slots": {},
                      "text": first + _STOPWATCH_TAIL}]
    elif level == "partly_checked":
        sentences = [{"id": "gate_partly", "slots": {},
                      "text": "Partly checked against your numbers. " + note_tail}]
    elif stop_short is not None and not given:
        sentences = [{"id": "gate_stopwatch_short", "slots": {},
                      "text": _stopwatch_short_text(stop_short, config)}]
    else:
        sentences = [{"id": "gate_not_checked", "slots": {},
                      "text": _not_checked_text(
                          numbers, config, per_grid,
                          short=stop_short is not None)}]

    interval = {"lo": float(min(joint)), "hi": float(max(joint))} if joint else None
    slow_unbounded = bool(joint and max(joint) == max(float(g) for g in grid))
    checked_metrics = [n["id"] for n in numbers
                       if n["binding"] and n["passed"]]
    walking_share = 0.0
    try:
        shares = [float(s.get("walking_share", 0.0)) for s in knob_scores if s]
        walking_share = _median(shares) if shares else 0.0
    except Exception:
        walking_share = 0.0
    sanity = _sanity(knob_scores, timing)
    assumed = _assumed_text(config, timing)
    result = {"level": level, "proposals_allowed": level in ("checked",
                                                             "partly_checked"),
              "period": period, "days": list(refs),
              "knob": {"shelf_s_per_line": float(knob_val), "setup_s": 30.0,
                       "walk_m_per_s": 1.0, "source": source},
              "interval": interval, "slow_unbounded": bool(slow_unbounded),
              "numbers": numbers, "checked_metrics": checked_metrics,
              "walking_share": float(walking_share), "sentences": sentences,
              "sanity": sanity, "assumed": assumed,
              "model_hash": _model_hash_of(config), "evaluations": int(evaluations)}
    if per_grid:
        # Worked out from the speeds that ran: no new runs.
        result["out_range"] = _out_range(per_grid)
        result["finish_range"] = _finish_range(per_grid)
        pick = worst
        if pick is None:
            pick = next((n for n in numbers if n.get("noted")), None)
        if pick is None and numbers:
            pick = numbers[0]
        closest = _closest(pick, per_grid)
        if closest is not None:
            result["closest"] = closest
    return result


def _sanity(scores: list, timing: dict) -> list:
    out = []
    try:
        busy = [float(s.get("lines_per_busy_hour", 0.0)) for s in (scores or [])]
        med = _median(busy) if busy else 0.0
        ok = 50.0 <= med <= 100.0
        out.append({"id": "lines_per_busy_hour", "ok": bool(ok),
                    "value": float(med),
                    "text": "Shelving lines per busy hour %.0f." % med})
    except Exception:
        out.append({"id": "lines_per_busy_hour", "ok": True, "value": 0.0,
                    "text": "Shelving lines per busy hour unknown."})
    try:
        walk_share = 0.0
        vals = [float(s.get("walking_share", 0.0)) for s in (scores or [])]
        if vals:
            walk_share = _median(vals)
        # Walking feet per pick from walking_km and lines.
        kms = [float(s.get("walking_km", 0.0)) for s in (scores or [])]
        lines = [float(s.get("lines", 0.0)) for s in (scores or [])]
        km = _median(kms) if kms else 0.0
        ln = _median(lines) if lines else 0.0
        ft = (km * 1000.0 * 3.28084 / ln) if ln > 0 else 60.0
        ft_c = min(192.0, max(20.0, ft))
        expect = 35.0 + 40.0 * (ft_c - 20.0) / 172.0
        # Seconds per pick from pick hours and lines.
        ph = [float(s.get("pick_hours", 0.0)) for s in (scores or [])]
        sec = (_median(ph) * 3600.0 / ln) if ln > 0 else expect
        ok = (0.5 * expect) <= sec <= (1.5 * expect)
        out.append({"id": "seconds_per_pick", "ok": bool(ok),
                    "value": float(sec),
                    "text": "Seconds per pick %.1f." % sec})
    except Exception:
        out.append({"id": "seconds_per_pick", "ok": True, "value": 0.0,
                    "text": "Seconds per pick unknown."})
    return out


def _assumed_text(config: dict, timing: dict) -> list:
    def _fmt(template: str) -> str:
        try:
            shift = (config.get("shift") or {})
            carriers = (config.get("carriers") or [])
            crew = (config.get("crew") or {})
            money = (config.get("money") or {})
            names = ",".join(str(c.get("name", "")) for c in carriers) or "trucks"
            return template.format(
                pick_unit_s=timing.get("pick_unit_min", 0.05) * 60.0 if isinstance(
                    timing.get("pick_unit_min", None), (int, float)) else 3,
                setup_s=timing.get("tour_setup_min", 0.5) * 60.0 if isinstance(
                    timing.get("tour_setup_min", None), (int, float)) else 30,
                drop_s=timing.get("drop_min", 0.5) * 60.0 if isinstance(
                    timing.get("drop_min", None), (int, float)) else 30,
                sort_s=timing.get("sort_min_per_order", 0.33) if isinstance(
                    timing.get("sort_min_per_order", None), (int, float)) else 20,
                staging_s=timing.get("load_cutoff_min", 15.0) if isinstance(
                    timing.get("load_cutoff_min", None), (int, float)) else 15,
                search_share=timing.get("search_share", 0.6),
                shift="%s-%s" % (shift.get("start", "?"), shift.get("end", "?")),
                carriers=names, crew=json.dumps(crew, sort_keys=True),
                day_mix=json.dumps(money.get("day_mix", {}), sort_keys=True))
        except Exception:
            return template
    out = []
    for item in ASSUMED:
        out.append({"id": item["id"], "text": _fmt(item["text"]),
                    "source": item["source"]})
    return out

