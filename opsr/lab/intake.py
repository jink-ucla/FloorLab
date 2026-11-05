"""Intake backends for all four methods (FloorLab v4, M1b).

Standard library only. Every method returns an IntakeResult dict.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import random
import time
from pathlib import Path

from opsr.lab import fmt as _fmt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
MEDIA_DIR = ROOT / "results" / "v4" / "media"

MAX_IMAGE_BYTES = 10_000_000
MAX_WORDS_CHARS = 4000
MAX_WORDS_IMAGES = 2

READING_KEYS = ("family", "n_aisles", "bays_per_side", "n_cross_aisles",
                "door_wall", "pack_position", "n_docks", "n_pack_stations",
                "narrow")
COUNT_READINGS = {"n_aisles", "bays_per_side", "n_cross_aisles",
                  "n_docks", "n_pack_stations"}

COLUMN_TARGETS = ("order_id", "time", "sku", "qty", "description", "customer")

CHECKLIST_ITEMS = ("floor", "orders", "items", "current_way", "crew_money",
                   "trucks", "calibration")
GROUP_OF_ITEM = {"floor": "floor", "orders": "orders", "items": "items",
                 "current_way": "current_way", "crew_money": "crew_money",
                 "trucks": "trucks", "calibration": "calibration"}
ITEM_PATHS = {
    "floor": ("layout.", "preset"),
    "orders": ("orders.",),
    "items": ("rules.storage",),
    "current_way": ("rules.cart", "rules.walk", "rules.zones", "rules.release"),
    "crew_money": ("people", "shift.", "money."),
    "trucks": ("carriers",),
    "calibration": ("calibration", "stopwatch"),
}

CONCENTRATION = {"few": 0.80, "somewhat": 0.65, "even": 0.50}


def _txt(en: str, source: str = "template") -> dict:
    """English Text object."""
    return {"en": en, "source": source, "raw": None}


def _deps(deps=None):
    if deps is not None:
        return deps
    from opsr.lab import muse_deps as _md
    return _md.DEFAULT


def load_questions() -> dict:
    """Raw intake questions document."""
    with open(HERE / "intake_questions.json", encoding="utf-8") as f:
        return json.load(f)


def load_examples() -> list:
    """Worked examples for the plain-words prompt."""
    with open(HERE / "muse_examples.json", encoding="utf-8") as f:
        doc = json.load(f)
    if isinstance(doc, dict):
        return list(doc.get("examples", []))
    return list(doc)


def pick_examples(text: str, n: int = 6) -> list:
    """Deterministic draw of n examples seeded by the text."""
    pool = load_examples()
    if len(pool) <= n:
        return list(pool)
    seed = int(hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(seed)
    idx = list(range(len(pool)))
    rng.shuffle(idx)
    return [pool[i] for i in idx[:n]]


def _field(path: str, label: str, value, source: str, conf,
           needs: str, amber: bool = False, question=None,
           bounds=None, default_confirm: bool = False, at=None) -> dict:
    if at is not None and len(list(at)) == 2:
        at = [float(at[0]), float(at[1]), 0.05]
    elif at is not None:
        at = [float(v) for v in list(at)]
    return {"path": path, "label": _txt(label, "code"), "value": value,
            "source": source, "confidence": conf, "needs": needs,
            "amber": bool(amber), "question": question, "bounds": bounds,
            "default_confirm": bool(default_confirm), "confirmed": False,
            "at": at}


def _checklist(filled: set, by: str) -> list:
    out = []
    for item in CHECKLIST_ITEMS:
        prefixes = ITEM_PATHS.get(item, ())
        done = any(any(str(p).startswith(pre) or str(p) == pre
                       for pre in prefixes) for p in filled)
        out.append({"item": item, "status": "done" if done else "todo",
                    "by": by if done else "", "group": GROUP_OF_ITEM[item]})
    return out


def _base_config(base, deps) -> dict:
    if base is None or (isinstance(base, dict) and not base):
        return deps.default_config()
    return deps.validate(copy.deepcopy(base))


def _blank(value) -> bool:
    """True for None and for a string with nothing but whitespace."""
    return value is None or (isinstance(value, str) and not value.strip())


def _rule_lines_safe(rules, cfg, deps) -> list:
    try:
        return deps.rule_lines(rules, cfg)
    except Exception:
        try:
            return deps.rule_lines(rules)
        except Exception:
            return []


def _line_for(lines, rule: str) -> str:
    for entry in lines or []:
        if isinstance(entry, dict) and entry.get("rule") == rule:
            for key in ("text", "line", "short"):
                if entry.get(key):
                    return str(entry[key])
    return ""


def _new_result(method: str, cfg, filled: set, by: str, fields: list,
                understood: list, extras: dict, deps,
                clarify=None, geometry=None, photo_url=None,
                problems=None, muse=None) -> dict:
    try:
        config = deps.validate(cfg)
    except Exception:
        config = copy.deepcopy(cfg)
    return {"method": method, "ok": True, "patch": {}, "config": config,
            "fields": fields, "understood": understood, "clarify": clarify,
            "extras": extras, "geometry": geometry, "photo_url": photo_url,
            "problems": problems or [],
            "checklist": _checklist(set(filled or ()), by),
            "muse": muse or {"calls": 0, "usd": 0.0, "cached": False,
                             "mode": "cache", "note": "Muse: off"}}


# One pick at the shelf takes between these many seconds, or the timing
# was mistyped (a negative total, a missing zero, a total in minutes).
STOPWATCH_PICK_S = (2.0, 600.0)
STOPWATCH_MAX_PICKS = 100


def _config_number(cfg, section: str, key: str, default: float) -> float:
    """A number from cfg[section][key], or the default when it is missing."""
    try:
        value = float(cfg[section][key])
    except (KeyError, TypeError, ValueError):
        return default
    return value if value == value else default


def _stopwatch_obj(measured_s, n_picks: int, cfg: dict) -> dict | None:
    """Build the §1.10 stopwatch object from a timed total.

    The shelf time is what is left of a pick after the handling per unit,
    so it uses the owner's own units per line (the order file's, when one
    was loaded) and falls back to the default floor only when the config
    has none. A timing outside STOPWATCH_PICK_S per pick is refused in
    plain words and nothing is saved.
    """
    if _blank(measured_s):
        return None
    try:
        total = float(measured_s)
        n = 20 if _blank(n_picks) else int(n_picks)
    except (TypeError, ValueError):
        return None
    if total != total or total in (float("inf"), float("-inf")):
        return None
    if n < 1 or n > STOPWATCH_MAX_PICKS:
        raise ValueError("Time between 1 and %d picks, then enter how many "
                         "you timed." % STOPWATCH_MAX_PICKS)
    per_pick = total / n
    lo, hi = STOPWATCH_PICK_S
    if not lo <= per_pick <= hi:
        raise ValueError(
            "That stopwatch time does not look right: a pick should take "
            "between %d and %d seconds, and yours came to %s. Check the "
            "total and the number of picks." % (
                lo, hi, ("%d" % round(per_pick)) if abs(per_pick) >= 10
                else ("%.1f" % per_pick)))
    pick_unit = _config_number(cfg, "handling", "pick_unit_s", 3.0)
    units = _config_number(cfg, "orders", "units_per_line", 5.5)
    shelf = per_pick - pick_unit * units
    # A pick shorter than its handling plus the 2 s a shelf takes at least
    # cannot be followed: the shelf time is raised to that floor and the
    # model check does not use it (calibrate._stopwatch_floored).
    floored = shelf < 2.0
    if floored:
        shelf = 2.0
    return {"measured_s_per_pick": round(per_pick, 2), "n_picks": n,
            "shelf_s_per_line": round(shelf, 2),
            "units_per_line": round(units, 2), "floored": bool(floored)}


def _keep_confirmed(base_rules, rules) -> None:
    """A rule whose content did not change keeps what the owner confirmed.

    Content is the method and its params. The unchanged rule comes back
    exactly as it was, so the tick (and who set it) survives a re-save.
    """
    for key, new in list(rules.items()):
        old = (base_rules or {}).get(key)
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        if not old.get("confirmed"):
            continue
        if old.get("method") == new.get("method") and                 (old.get("params") or {}) == (new.get("params") or {}):
            rules[key] = copy.deepcopy(old)


def _people_for(n_pickers: int, n_packers: int) -> list:
    people = []
    for i in range(int(n_pickers)):
        people.append({"name": "Picker%d" % (i + 1), "role": "picker",
                       "tenure_days": 365, "rate": 1.0, "temp": False,
                       "only_on": None})
    for i in range(int(n_packers)):
        people.append({"name": "Packer%d" % (i + 1), "role": "packer",
                       "tenure_days": 365, "rate": 1.0, "temp": False,
                       "only_on": None})
    return people


# The five order numbers on the Orders page: the sample shop's, never the owner's
# when the owner has an order file instead.
ORDER_NUMBER_KEYS = ("per_day", "lines_mean", "n_sku", "busiest_hour",
                     "concentration", "units_per_line")
# Words for the times the owner types, as the sentence names them.
CLOCK_LABELS = {"shift_start": "Shift starts", "shift_end": "Shift ends",
                "pickup": "Truck pickup", "cutoff": "Truck cutoff",
                "finish_time": "Finish time"}


def _norm_clock(key: str, value) -> str:
    """One clock time the everyday way (7:00, 7am, 4 pm, 16.30, 1630) as
    "HH:MM"; a time that cannot be read is refused in plain words."""
    from opsr.lab.floor_config import norm_clock
    got = norm_clock(value)
    if got is None:
        raise ValueError("%s: type a time like 07:00 or 7 am (you typed %s)"
                         % (CLOCK_LABELS.get(key, "Time"), str(value).strip()))
    return got


def _clock_list(times: list) -> str:
    if len(times) <= 1:
        return "".join(times)
    return ", ".join(times[:-1]) + " and " + times[-1]


def _move_breaks(cfg: dict) -> list:
    """Rebuild the shift's breaks from its start and end (the rule every
    preset uses); return the break times, which may be none for a short shift."""
    from opsr.lab.floor_config import shift_breaks_within
    breaks = shift_breaks_within(cfg["shift"]["start"], cfg["shift"]["end"])
    cfg["shift"]["breaks"] = breaks
    return [b["at"] for b in breaks]


def _breaks_line(times: list) -> dict:
    text = ("Breaks moved with your shift: %s." % _clock_list(times) if times
            else "Your shift is short, so no break times are kept.")
    return {"path": "shift.breaks", "line": _txt(text, "code"),
            "source": "code"}


def _adjusted_patch(cfg: dict, patch) -> dict:
    """A words-door patch with what it implies: a moved shift moves its
    breaks, and a cart that takes more orders than the carts hold grows them."""
    if not isinstance(patch, dict):
        return patch
    out = copy.deepcopy(patch)
    shift = out.get("shift")
    if isinstance(shift, dict) and ("start" in shift or "end" in shift) \
            and "breaks" not in shift:
        try:
            from opsr.lab.floor_config import norm_clock, shift_breaks_within
            cur = cfg.get("shift") or {}
            start = norm_clock(shift.get("start", cur.get("start")))
            end = norm_clock(shift.get("end", cur.get("end")))
            if start and end:
                shift["breaks"] = shift_breaks_within(start, end)
        except Exception:
            pass
    rules = out.get("rules")
    cart = rules.get("cart") if isinstance(rules, dict) else None
    if isinstance(cart, dict) and cart.get("method") in ("k", "small_only"):
        k = (cart.get("params") or {}).get("k") \
            if isinstance(cart.get("params"), dict) else None
        slots = ((cfg.get("carts") or {}).get("order_slots"))
        if isinstance(k, int) and not isinstance(k, bool) \
                and isinstance(slots, int) and k > slots and k <= 12 \
                and "carts" not in out:
            out["carts"] = {"order_slots": k}
    return out


def _busiest_hour_in_shift(cfg: dict) -> None:
    """A generated day refuses a busiest hour outside the shift (and real
    days never read it), so move it to the nearest whole hour inside the
    shift (start <= hour x 60 < end). A shift that holds it changes nothing."""
    orders = cfg.get("orders")
    shift = cfg.get("shift")
    if not isinstance(orders, dict) or not isinstance(shift, dict):
        return
    try:
        from opsr.dc.demand import _shift_start_min, _shift_len_min
        start = float(_shift_start_min(shift))
        length = float(_shift_len_min(shift))
        hour = int(orders.get("busiest_hour"))
    except Exception:
        return
    inside = [h for h in range(24) if start <= h * 60 < start + length]
    if not inside or hour in inside:
        return
    orders["busiest_hour"] = min(inside, key=lambda h: (abs(h - hour), h))


def _day_number(value):
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if num == num else None


def _own_day_line(n) -> str:
    return ("Your usual day: %s orders, made in the shape of a sample shop's "
            "orders. Load your order file for your real days."
            % _fmt.fmt_number(n, "count"))


def _size_own_day(cfg: dict, prior_per_day, understood=None) -> bool:
    """A typed usual day replaces the sample shop's real days.

    It acts only when orders.per_day differs from what the floor had before
    the write, so a save that leaves the prefilled number alone keeps the
    sample shop's days. When it acts, uci_sam becomes synthetic (real days
    ignore per_day) and one understood line says so. An order file is never
    touched. The busiest hour is moved inside the shift on every call with
    no order file. Returns True when it acted."""
    orders = cfg.get("orders") if isinstance(cfg, dict) else None
    if not isinstance(orders, dict):
        return False
    if orders.get("source") == "csv" or orders.get("csv_id"):
        return False
    acted = False
    now = _day_number(orders.get("per_day"))
    before = _day_number(prior_per_day)
    if now is not None and before is not None and abs(now - before) > 1e-9:
        acted = True
        switched = orders.get("source") == "uci_sam"
        if switched:
            orders["source"] = "synthetic"
            orders["csv_id"] = None
        if understood is not None:
            text = (_own_day_line(now) if switched else
                    "Your usual day: %s orders. Load your order file for "
                    "your real days." % _fmt.fmt_number(now, "count"))
            understood[:] = [u for u in understood
                             if u.get("path") != "orders.per_day"]
            understood.append({"path": "orders.per_day",
                               "line": _txt(text, "code"), "source": "code"})
    _busiest_hour_in_shift(cfg)
    return acted


def _sized_lines(understood: list, sized: list) -> list:
    """The words door's understood rows: the plain line for a row the day
    helper wrote, and never a raw path such as orders.per_day."""
    by_path = {u.get("path"): u for u in sized or []}
    out = []
    for row in understood or []:
        out.append(by_path.pop(row.get("path"), row))
    out.extend(by_path.values())
    return out


def _plain_path_line(path: str, cfg: dict) -> str:
    """The words for a changed path that has no rule line."""
    if path == "orders.per_day":
        try:
            return "Your usual day: %s orders." % _fmt.fmt_number(
                cfg["orders"]["per_day"], "count")
        except Exception:
            return "Your usual day changed."
    return str(path)


def answers_to_patch(answers: dict, base=None, *, deps=None) -> dict:
    """Apply template answers onto base; return an IntakeResult."""
    deps = _deps(deps)
    # A blank or whitespace answer is "not given", never a value.
    answers = {k: v for k, v in dict(answers or {}).items() if not _blank(v)}
    # An order file instead of numbers: the sample shop's numbers are not the
    # owner's, so the five order numbers are never read.
    orders_from_file = answers.get("orders_source") == "csv"
    if orders_from_file:
        for key in ORDER_NUMBER_KEYS:
            answers.pop(key, None)
    # Clock times the everyday way (7:00, 7am, 4 pm, 16.30, 1630).
    for key in ("shift_start", "shift_end", "pickup", "cutoff", "finish_time"):
        if key in answers:
            answers[key] = _norm_clock(key, answers[key])
    cfg = _base_config(base, deps)
    prior_per_day = (cfg.get("orders") or {}).get("per_day")
    base_rules = (copy.deepcopy(cfg.get("rules") or {})
                  if isinstance(base, dict) and base else {})
    # Family first: adopt that preset's layout only.
    fam = answers.get("family")
    if fam in ("A", "B", "C", "D"):
        try:
            cfg["layout"] = copy.deepcopy(deps.preset(str(fam))["layout"])
            cfg["preset"] = str(fam)
        except Exception:
            pass
    filled: set = set()
    fields: list = []
    understood: list = []

    def _mark(path: str, label: str, value, needs: str,
              bounds=None, default_confirm: bool = False):
        filled.add(path)
        fields.append(_field(path, label, value, "owner", 1.0, needs,
                             False, None, bounds, default_confirm, None))

    # Floor counts.
    if answers.get("n_aisles") is not None:
        cfg["layout"]["n_aisles"] = int(answers["n_aisles"])
        _mark("layout.n_aisles", "Aisles", cfg["layout"]["n_aisles"],
              "slider", [4, 40])
    if answers.get("bays_per_side") is not None:
        cfg["layout"]["bays_per_side"] = int(answers["bays_per_side"])
        _mark("layout.bays_per_side", "Bays", cfg["layout"]["bays_per_side"],
              "slider", [8, 60])
    if answers.get("n_blocks") is not None:
        cfg["layout"]["n_blocks"] = int(answers["n_blocks"])
        _mark("layout.n_blocks", "Blocks", cfg["layout"]["n_blocks"],
              "slider", [1, 3])
    if answers.get("pack_position") in ("left", "center", "right"):
        cfg["layout"]["depot"] = answers["pack_position"]
        _mark("layout.depot", "PACK", cfg["layout"]["depot"], "confirm")
    if fam in ("A", "B", "C", "D"):
        _mark("preset", "Floor", fam, "confirm")
    # Orders numbers.
    for key, path in (("per_day", "orders.per_day"),
                      ("lines_mean", "orders.lines.mean"),
                      ("n_sku", "orders.n_sku"),
                      ("busiest_hour", "orders.busiest_hour")):
        if answers.get(key) is not None:
            if key == "lines_mean":
                cfg["orders"]["lines"]["mean"] = float(answers[key])
                _mark("orders.lines.mean", "Lines", answers[key], "slider")
            elif key == "busiest_hour":
                cfg["orders"]["busiest_hour"] = int(answers[key])
                _mark("orders.busiest_hour", "Busiest hour", answers[key],
                      "confirm")
            else:
                cfg["orders"][key] = (int(answers[key]) if key != "per_day"
                                      else int(answers[key]))
                if key == "n_sku":
                    _mark("orders.n_sku", "SKU count", answers[key], "slider")
                else:
                    _mark("orders.per_day", "Orders per day", answers[key],
                          "slider")
    if answers.get("units_per_line") is not None:
        units = _day_number(answers["units_per_line"])
        if units is None or not 1 <= units <= 12:
            raise ValueError("Items in a usual pick: type a number from 1 "
                             "to 12.")
        cfg["orders"]["units_per_line"] = units
    if answers.get("concentration") in CONCENTRATION:
        cfg["orders"]["top20_share"] = CONCENTRATION[answers["concentration"]]
        _mark("orders.top20_share", "Concentration",
              cfg["orders"]["top20_share"], "confirm")
    # Rules.
    if answers.get("storage") is not None:
        cfg["rules"]["storage"] = {"method": answers["storage"], "params": {},
                                   "from": "owner", "confirmed": False}
        _mark("rules.storage", "Where items live", answers["storage"],
              "confirm")
    cart_k = answers.get("cart_k", 8)
    if answers.get("cart_method") in ("one", "k", "small_only"):
        method = answers["cart_method"]
        if method == "one":
            cfg["rules"]["cart"] = {"method": "one", "params": {},
                                    "from": "owner", "confirmed": False}
        elif method == "k":
            cfg["rules"]["cart"] = {"method": "k",
                                    "params": {"k": int(cart_k)},
                                    "from": "owner", "confirmed": False}
        else:
            cfg["rules"]["cart"] = {
                "method": "small_only",
                "params": {"k": int(cart_k), "max_lines": 4},
                "from": "owner", "confirmed": False}
        _mark("rules.cart", "Orders per cart", method, "confirm")
        if method in ("k", "small_only"):
            # The owner said a cart takes this many orders, so the carts hold
            # that many (both are at most 12).
            slots = int(cfg["carts"]["order_slots"])
            want = min(12, int(cart_k))
            if want > slots:
                cfg["carts"]["order_slots"] = want
                understood.append(
                    {"path": "carts.order_slots",
                     "line": _txt("Carts hold %d orders." % want, "template"),
                     "source": "template"})
    if answers.get("print_order") in ("item_code", "address"):
        cfg["rules"]["walk"] = {
            "method": "as_printed",
            "params": {"print_order": answers["print_order"]},
            "from": "owner", "confirmed": False}
        _mark("rules.walk", "Walking order", answers["print_order"], "confirm")
    if answers.get("follow_list") is False:
        cfg["rules"]["walk"] = {"method": "s_shape", "params": {},
                                "from": "default", "confirmed": False}
        filled.add("rules.walk")
        fields.append(_field("rules.walk", "Walking order", "s_shape",
                             "owner", 0.9, "confirm", False, None, None,
                             True, None))
        understood.append(
            {"path": "rules.walk",
             "line": _txt("They pick in their own order; we model that "
                          "as a snake through the aisles.", "template"),
             "source": "template"})
    elif answers.get("follow_list") is True:
        filled.add("rules.walk")
    if answers.get("zones_method") in ("free", "zones"):
        if answers["zones_method"] == "free":
            cfg["rules"]["zones"] = {"method": "free", "params": {},
                                     "from": "owner", "confirmed": False}
        else:
            cfg["rules"]["zones"] = {
                "method": "zones",
                "params": {"k": int(answers.get("zones_k", 2)),
                           "split": "picks"},
                "from": "owner", "confirmed": False}
        _mark("rules.zones", "Who works where",
              answers["zones_method"], "confirm")
    if answers.get("release") is not None:
        method = answers["release"]
        params: dict = {}
        if method == "waves":
            params = {"wave_min": int(answers.get("wave_min", 60))}
        cfg["rules"]["release"] = {"method": method, "params": params,
                                   "from": "owner", "confirmed": False}
        _mark("rules.release", "When work is released", method, "confirm")
    # Crew / shift / money / trucks.
    if answers.get("n_pickers") is not None or \
            answers.get("n_packers") is not None:
        n_pick = int(answers.get("n_pickers",
                                 sum(1 for p in cfg["people"]
                                     if p["role"] == "picker")))
        n_pack = int(answers.get("n_packers",
                                 sum(1 for p in cfg["people"]
                                     if p["role"] == "packer")))
        if max(1, n_pick) + max(1, n_pack) > 10:
            raise ValueError(
                "The model holds up to 10 people a day; you entered %d "
                "pickers and %d packers." % (n_pick, n_pack))
        cfg["people"] = _people_for(max(1, n_pick), max(1, n_pack))
        _mark("people", "Crew", "%d pickers, %d packers" % (n_pick, n_pack),
              "slider")
    if answers.get("shift_start") is not None:
        cfg["shift"]["start"] = str(answers["shift_start"])
        _mark("shift.start", "Shift start", cfg["shift"]["start"], "confirm")
    if answers.get("shift_end") is not None:
        cfg["shift"]["end"] = str(answers["shift_end"])
        _mark("shift.end", "Shift end", cfg["shift"]["end"], "confirm")
    moved_breaks = None
    if answers.get("shift_start") is not None \
            or answers.get("shift_end") is not None:
        # No door asks for breaks, so they follow the shift.
        old_breaks = copy.deepcopy(cfg["shift"].get("breaks"))
        try:
            moved_breaks = _move_breaks(cfg)
        except ValueError:
            moved_breaks = None
        # Say so only when the breaks really moved.
        if moved_breaks is not None and cfg["shift"].get("breaks") != old_breaks:
            understood.append(_breaks_line(moved_breaks))
    if answers.get("wage_per_hour") is not None:
        cfg["money"]["wage_per_hour"] = float(answers["wage_per_hour"])
        _mark("money.wage_per_hour", "Wage", answers["wage_per_hour"],
              "slider")
    if answers.get("days_per_week") is not None:
        cfg["money"]["days_per_week"] = int(answers["days_per_week"])
        _mark("money.days_per_week", "Days per week", answers["days_per_week"],
              "confirm")
    if answers.get("pickup") is not None:
        for carrier in cfg["carriers"]:
            carrier["pickup"] = str(answers["pickup"])
        _mark("carriers", "Pickup", answers["pickup"], "confirm")
    if answers.get("cutoff") is not None:
        for carrier in cfg["carriers"]:
            carrier["cutoff"] = str(answers["cutoff"])
        filled.add("carriers")
    # A typed usual day sizes the simulated day; the busiest hour stays inside
    # the shift (written above, so this comes last).
    if not orders_from_file:
        _size_own_day(cfg, prior_per_day, understood)
    # Calibration + stopwatch extras.
    calibration = None
    cap = answers.get("capacity_value")
    fin = answers.get("finish_time")
    if cap is not None or fin is not None:
        calibration = {"period": answers.get("period", "march"),
                       "capacity": {"metric": "orders_per_day", "value": cap,
                                    "kind": "rough" if cap is not None
                                    else "unknown"},
                       "misses_per_week": {"value": None, "kind": "unknown"},
                       "overtime_h_per_week": {"value": None,
                                               "kind": "unknown"},
                       "finish_time": {"value": fin,
                                       "kind": "rough" if fin is not None
                                       else "unknown"}}
        filled.add("calibration")
    stopwatch = _stopwatch_obj(answers.get("measured_s"),
                               answers.get("n_picks", 20), cfg)
    if stopwatch is not None:
        filled.add("stopwatch")
    # Unstated rules: a fresh start takes the common way, marked
    # default-confirm; a floor that already exists (base given) keeps the
    # rules the owner gave through any door. Neither counts as "said".
    has_base = isinstance(base, dict) and bool(base)
    try:
        common = deps.common_way()
    except Exception:
        common = {}
    for rule in ("storage", "cart", "walk", "zones", "release"):
        if "rules.%s" % rule not in filled:
            if rule in common and not has_base:
                cfg["rules"][rule] = copy.deepcopy(common[rule])
            fields.append(_field("rules.%s" % rule, rule, None, "default",
                                 None, "confirm", False, None, None, True,
                                 None))
    # Understood lines echo rule lines for changed rule paths.
    lines = _rule_lines_safe(cfg["rules"], cfg, deps)
    for rule in ("storage", "cart", "walk", "zones", "release"):
        if any(u.get("path") == "rules.%s" % rule for u in understood):
            continue
        text = _line_for(lines, rule)
        if not text:
            continue
        understood.append({"path": "rules.%s" % rule,
                           "line": _txt(text, "code"), "source": "code"})
    cfg = deps.validate(cfg)
    # Compared after validation, so both sides are in the same normal form.
    _keep_confirmed(base_rules, cfg["rules"])
    extras = {"calibration": calibration, "stopwatch": stopwatch,
              "demand": {"per_day": cfg["orders"]["per_day"],
                         "n_sku": cfg["orders"]["n_sku"]},
              "money": {"wage_per_hour": cfg["money"]["wage_per_hour"]}}
    if orders_from_file:
        extras["orders_source"] = "csv"
    if moved_breaks is not None:
        extras["breaks"] = list(moved_breaks)
    return _new_result("template", cfg, filled, "template", fields,
                       understood, extras, deps)

# __PART2A__ photo + columns
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPEG_MAGIC = b"\xff\xd8\xff"

READING_BOUNDS = {
    "n_aisles": (4, 40), "bays_per_side": (8, 60),
    "n_cross_aisles": (0, 2), "n_docks": (1, 6),
    "n_pack_stations": (1, 8),
}
READING_LABEL = {
    "family": "Floor", "n_aisles": "Aisles",
    "bays_per_side": "Bays", "n_cross_aisles": "Cross-aisles",
    "door_wall": "Doors", "pack_position": "PACK",
    "n_docks": "Docks", "n_pack_stations": "PACK stations",
    "narrow": "Narrow aisles",
}
# The floor numbers a reading can set, in plain words, for the sentence that
# says which came from the picture and which are standard values.
READING_PLAIN = {
    "n_aisles": "aisles", "bays_per_side": "bays along each side",
    "n_cross_aisles": "cross-aisles", "pack_position": "where PACK is",
    "n_docks": "truck docks", "n_pack_stations": "packing benches",
    "narrow": "narrow aisles",
}
NOT_READ_NO_KEY = ("This studio has no Meta key, so the picture was not "
                   "read. We started you from a standard floor: change it "
                   "below to match yours.")
NOT_READ_NO_KEY_KEPT = ("This studio has no Meta key, so the picture was "
                        "not read. We kept your saved floor: change it "
                        "below to match yours.")
NOT_READ_FAILED_KEPT = ("The picture could not be read this time. We kept "
                        "your saved floor: change it below to match "
                        "yours.")
READ_SAMPLE_KEPT = (" Your saved floor was kept as it is: change it below "
                    "if it is wrong.")
NOT_READ_FAILED = ("The picture could not be read this time. We started you "
                   "from a standard floor: change it below to match yours.")
READ_TEST_MODE = ("This studio is in test mode, so a stored sample answer "
                  "was used and your picture was not really read.")


def _not_read_sentence(reply, kept: bool = False) -> str:
    """The one plain sentence when the floor reader gave nothing usable.

    kept is True when the owner already had a floor and it was kept."""
    mode = getattr(reply, "mode", None)
    err = str(getattr(reply, "error", "") or "")
    if mode == "cache" or "cache miss" in err:
        return NOT_READ_NO_KEY_KEPT if kept else NOT_READ_NO_KEY
    return NOT_READ_FAILED_KEPT if kept else NOT_READ_FAILED


NOT_READ_OFF = ("Reading pictures is switched off in this studio, so the "
                "picture was not read. We started you from a standard "
                "floor: change it below to match yours.")
NOT_READ_OFF_KEPT = ("Reading pictures is switched off in this studio, so "
                     "the picture was not read. We kept your saved floor: "
                     "change it below to match yours.")
CLAUDE_STANDS_IN = "(instead of Meta's Muse)"
CLAUDE_TEST_MODE = ("This studio is in test mode, so a stored test reading "
                    "was used instead of %s and your picture was not "
                    "really read.")
ROUGH_GUESS = (" This reading is a rough guess: check the drawing and the "
               "numbers below and change what is wrong.")
CLAMP_NOUN = {"n_aisles": "aisles", "bays_per_side": "bays along each side",
              "n_cross_aisles": "cross-aisles", "n_docks": "truck doors",
              "n_pack_stations": "packing benches"}
TURNED_WALL = {"left_to_bottom": "left", "right_to_bottom": "right",
               "top_to_bottom": "top"}
POSITION_READING = ("turned", "dock_at", "pack_at", "in_wall", "in_at")
READING_ALL = READING_KEYS + POSITION_READING


def _claude_failed_sentence(reason: str, kept: bool = False) -> str:
    """The plain sentence when the Claude reader gave nothing usable."""
    reason = str(reason or "no reason given").strip().rstrip(".")
    tail = ("We kept your saved floor: change it below to match yours."
            if kept else "We started you from a standard floor: change it "
            "below to match yours.")
    return "Claude could not read the picture this time (%s). %s" % (reason, tail)


def _as_int(val):
    if isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if num != num or num in (float("inf"), float("-inf")):
        return None
    return int(round(num))


def _unit(val):
    """A place along a wall as a number from 0 to 1, or None."""
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    if val != val:
        return None
    return max(0.0, min(1.0, float(val)))


def _clamp_count(key: str, num: int, notes: list, extra: str = "",
                 clamped=None) -> int:
    """Clamp a count into its bounds; say so in one sentence.

    clamped (a dict) remembers what the picture said, so the row can show it."""
    lo, hi = READING_BOUNDS[key]
    noun = CLAMP_NOUN[key]
    if num > hi:
        notes.append("The picture shows %d %s; the floor model holds at "
                     "most %d, so we used %d%s." % (num, noun, hi, hi, extra))
        if clamped is not None:
            clamped[key] = num
        return hi
    if num < lo:
        notes.append("%d %s were read; the smallest floor has %d."
                     % (num, noun, lo))
        if clamped is not None:
            clamped[key] = num
        return lo
    return num


def _nearest_depot(x: float) -> str:
    if x < 0.25:
        return "left"
    return "right" if x >= 0.75 else "center"


def _pick_even(vals: list, k: int) -> list:
    if len(vals) <= k:
        return list(vals)
    if k <= 1:
        return [vals[0]]
    return [vals[int(round(i * (len(vals) - 1) / float(k - 1)))]
            for i in range(k)]


def _pct(vals) -> str:
    return _join_plain(["%d%%" % int(round(v * 100)) for v in vals])


def _join_plain(names: list) -> str:
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def sniff_image(data: bytes) -> str | None:
    """Return 'png', 'jpeg' or None from magic bytes."""
    if bytes(data)[:8] == PNG_MAGIC:
        return "png"
    if bytes(data)[:3] == JPEG_MAGIC:
        return "jpeg"
    return None


def _norm_reading(raw, default_conf=0.5) -> tuple:
    """Normalize one Muse reading to (value, confidence, at)."""
    if isinstance(raw, dict):
        return raw.get("value"), raw.get("confidence", default_conf), raw.get("at")
    return raw, default_conf, None


def _reading_problems(reading: dict) -> list:
    """Out-of-bounds problems for a reading dict."""
    problems = []
    fam = reading.get("family")
    if fam is not None:
        val, _, _ = _norm_reading(fam)
        if val not in ("A", "B", "C", "D"):
            problems.append(("family", "unknown family %r" % (val,)))
    for key, (lo, hi) in READING_BOUNDS.items():
        if reading.get(key) is None:
            continue
        val, _, _ = _norm_reading(reading.get(key))
        try:
            num = int(val)
        except (TypeError, ValueError):
            problems.append((key, "not a number"))
            continue
        if not lo <= num <= hi:
            problems.append((key, "out of bounds"))
    for key in ("pack_position",):
        if reading.get(key) is None:
            continue
        val, _, _ = _norm_reading(reading.get(key))
        if val not in ("left", "center", "right"):
            problems.append((key, "unknown depot %r" % (val,)))
    if reading.get("narrow") is not None:
        val, _, _ = _norm_reading(reading.get("narrow"))
        if val not in (True, False, 0, 1, "true", "false", "yes", "no"):
            problems.append(("narrow", "not true or false"))
    return problems


def _muse_call(role: str, system: str, user: str, images, session: str,
               mode, client):
    from opsr.lab.muse import call_muse as _call
    from opsr.lab.muse import extract_json as _extract
    reply = _call(role, system, user, images=images, session=session,
                  mode=mode, client=client)
    parsed = _extract(reply.text)
    return reply, parsed


def _photo_prompt(problems: list | None = None) -> tuple:
    from opsr.lab import photo_reader
    system = photo_reader.muse_system_prompt()
    user = json.dumps({"want": list(photo_reader.READING_FIELDS),
                       "problems": problems or []}, sort_keys=True)
    return system, user


def _apply_reading(cfg: dict, reading: dict, deps, notes=None,
                   info=None) -> tuple:
    """Apply one reading onto cfg; return (cfg, applied, problems).

    notes collects the one-sentence clamps; info collects the positions that
    were read (so the door can list them)."""
    from opsr.lab import floor_config as _fc
    notes = [] if notes is None else notes
    info = {} if info is None else info
    pos_keys = set(getattr(_fc, "POSITION_KEYS", ()) or ())
    problems = []
    applied: dict = {}
    overall = reading.get("confidence")
    if isinstance(overall, dict):
        overall = overall.get("value")
    dconf = (float(overall) if isinstance(overall, (int, float))
             and not isinstance(overall, bool) else 0.5)
    fam_val, fam_conf, fam_at = _norm_reading(reading.get("family"), dconf)
    if fam_val in ("A", "B", "C", "D"):
        try:
            cfg["layout"] = copy.deepcopy(
                deps.preset(str(fam_val))["layout"])
            cfg["preset"] = str(fam_val)
            applied["family"] = (fam_val, fam_conf, fam_at)
        except Exception:
            pass
    elif reading.get("family") is not None:
        problems.append({"code": "out_of_bounds", "path": "layout",
                         "message": _txt("Family is out of bounds; kept the base floor.",
                                          "code")})
    mapping = {"n_aisles": "layout.n_aisles",
               "bays_per_side": "layout.bays_per_side",
               "n_pack_stations": "layout.n_pack_stations",
               "narrow": "layout.narrow",
               "pack_position": "layout.depot"}
    for key, path in mapping.items():
        if reading.get(key) is None:
            continue
        val, conf, at = _norm_reading(reading.get(key), dconf)
        top, leaf = path.split(".", 1)
        ok = True
        if key in READING_BOUNDS:
            num = _as_int(val)
            if num is None:
                ok = False
            else:
                val = _clamp_count(key, num, notes,
                                   clamped=info.setdefault("clamped", {}))
        elif key == "pack_position":
            ok = val in ("left", "center", "right")
        elif key == "narrow":
            if val in (True, False):
                ok = True
            elif val in (0, 1):
                val = bool(val)
                ok = True
            elif val in ("true", "yes"):
                val = True
                ok = True
            elif val in ("false", "no"):
                val = False
                ok = True
            else:
                ok = False
        if not ok:
            problems.append({"code": "out_of_bounds", "path": path,
                             "message": _txt("Kept the base value.", "code")})
            applied[key] = (cfg[top][leaf], 0, at)
            continue
        cfg[top][leaf] = val
        applied[key] = (val, conf if isinstance(conf, (int, float)) else dconf,
                        at)
    if reading.get("n_cross_aisles") is not None:
        val, conf, at = _norm_reading(reading.get("n_cross_aisles"), dconf)
        num = _as_int(val)
        if num is None:
            problems.append({"code": "out_of_bounds",
                             "path": "layout.n_blocks",
                             "message": _txt("Kept the base value.", "code")})
            applied["n_cross_aisles"] = (cfg["layout"]["n_blocks"] - 1, 0, at)
        else:
            num = _clamp_count("n_cross_aisles", num, notes,
                               clamped=info.setdefault("clamped", {}))
            cfg["layout"]["n_blocks"] = num + 1
            applied["n_cross_aisles"] = (
                num, conf if isinstance(conf, (int, float)) else dconf, at)
    # Truck docks: a count and, when read, where each one is.
    n_raw = None
    n_conf, n_at = dconf, None
    if reading.get("n_docks") is not None:
        val, n_conf, n_at = _norm_reading(reading.get("n_docks"), dconf)
        n_raw = _as_int(val)
    pos_raw, _pc, _pa = _norm_reading(reading.get("dock_at"), dconf)
    pos = sorted(u for u in (_unit(v) for v in
                             (pos_raw if isinstance(pos_raw, list) else []))
                 if u is not None)
    hi_d = READING_BOUNDS["n_docks"][1]
    if reading.get("n_docks") is not None and n_raw is None and not pos:
        problems.append({"code": "out_of_bounds", "path": "layout.n_docks",
                         "message": _txt("Kept the base value.", "code")})
        applied["n_docks"] = (cfg["layout"]["n_docks"], 0, n_at)
    elif n_raw is not None or pos:
        picked = _pick_even(pos, hi_d)
        if n_raw is not None and n_raw > hi_d:
            n_final = len(picked) if picked else hi_d
            if picked and len(pos) < hi_d:
                # fewer places than doors were read: the places set the number, not the model's limit
                notes.append("The picture shows %d truck doors but only %d door "
                             "places were read; we used those %d."
                             % (n_raw, len(pos), n_final))
            else:
                kept = len(pos) > hi_d and "dock_at" in pos_keys
                notes.append("The picture shows %d truck doors; the floor model "
                             "holds at most %d, so we used %d%s."
                             % (n_raw, hi_d, n_final,
                                " spread like yours" if kept else ""))
            info.setdefault("clamped", {})["n_docks"] = n_raw
        elif picked:
            n_final = len(picked)
            if n_raw is None and len(pos) > hi_d:
                notes.append("%d door places were read; the floor model holds "
                             "at most %d, so we used %d%s."
                             % (len(pos), hi_d, n_final, " spread like yours"
                                if "dock_at" in pos_keys else ""))
            if n_raw is not None and n_raw != len(pos):
                notes.append("The picture shows %d truck doors but %d door "
                             "places were read; we trusted the places and "
                             "used %d." % (n_raw, len(pos), n_final))
        else:
            n_final = _clamp_count("n_docks", n_raw, notes,
                                   clamped=info.setdefault("clamped", {}))
        cfg["layout"]["n_docks"] = n_final
        applied["n_docks"] = (n_final, n_conf if isinstance(n_conf, (int, float))
                              else dconf, n_at)
        if picked:
            info["dock_at"] = [round(v, 3) for v in picked]
            if "dock_at" in pos_keys:
                cfg["layout"]["dock_at"] = list(info["dock_at"])
    # Where PACK is along the front wall.
    val, conf, at = _norm_reading(reading.get("pack_at"), dconf)
    x = _unit(val)
    if x is not None:
        info["pack_at"] = round(x, 3)
        cfg["layout"]["depot"] = _nearest_depot(x)
        applied["pack_position"] = (cfg["layout"]["depot"],
                                    conf if isinstance(conf, (int, float))
                                    else dconf, at)
        if "pack_at" in pos_keys:
            cfg["layout"]["pack_at"] = info["pack_at"]
    # Where goods are unloaded: the wall sets the flow, in_at the place.
    wall, conf, at = _norm_reading(reading.get("in_wall"), dconf)
    if wall in ("front", "back"):
        info["in_wall"] = wall
        cfg["layout"]["flow"] = "U" if wall == "front" else "I"
        applied["in_wall"] = (wall, conf if isinstance(conf, (int, float))
                              else dconf, at)
        val, _c, _a = _norm_reading(reading.get("in_at"), dconf)
        x = _unit(val)
        if x is not None:
            info["in_at"] = round(x, 3)
            if "in_at" in pos_keys:
                cfg["layout"]["in_at"] = info["in_at"]
    turned, _c, _a = _norm_reading(reading.get("turned"), dconf)
    if turned in TURNED_WALL:
        info["turned"] = turned
    return cfg, applied, problems


def _position_rows(info: dict, pos_keys: set, conf) -> list:
    """One row for each position that was read and is kept in the config."""
    rows = []

    def add(path, label, value, display, sentence=False):
        f = _field(path, label, value, "photo", conf, "confirm", False, None,
                   None, False, None)
        f["display"] = display
        if sentence:
            f["sentence"] = True
        rows.append(f)

    if info.get("turned") in TURNED_WALL:
        add("turned", "Plan turned", info["turned"],
            "We turned your plan so the truck doors are at the bottom (they "
            "were on the %s wall)" % TURNED_WALL[info["turned"]], True)
    if info.get("dock_at") and "dock_at" in pos_keys:
        add("layout.dock_at", "Truck docks", list(info["dock_at"]),
            "%s along the front wall" % _pct(info["dock_at"]))
    if "pack_at" in info and "pack_at" in pos_keys:
        add("layout.pack_at", "PACK", info["pack_at"],
            "%s along the front wall" % _pct([info["pack_at"]]))
    if info.get("in_wall") in ("front", "back"):
        wall = info["in_wall"]
        if "in_at" in info and "in_at" in pos_keys:
            add("layout.in_at", "Unloading door", info["in_at"],
                "%s along the %s wall" % (_pct([info["in_at"]]), wall))
        else:
            add("layout.flow", "Unloading door", wall, "on the %s wall" % wall)
    return rows


def read_floor_image(data: bytes, mime: str | None, base=None, *,
                     session: str = "anon", mode=None, client=None,
                     deps=None, reader=None, runner=None,
                     retry: bool = True) -> dict:
    """Read a floor-plan photo; return an IntakeResult.

    The reader is chosen by the studio's environment (FLOORLAB_PHOTO_READER),
    never by the request; reader= is for tests and the live check."""
    from opsr.lab import floor_config as _fc
    from opsr.lab import photo_reader
    deps = _deps(deps)
    if data is None or len(data) == 0:
        raise ValueError("image: empty file")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("image: too large (413)")
    kind = sniff_image(bytes(data))
    if kind is None:
        raise ValueError("Please upload a PNG or JPEG of the plan.")
    cfg = _base_config(base, deps)
    # "Saved floor": the owner's layout, when it differs from the standard one.
    has_base = not (base is None or (isinstance(base, dict) and not base))
    if has_base:
        try:
            has_base = cfg.get("layout") != deps.default_config().get("layout")
        except Exception:
            pass
    images = [{"mime": "image/%s" % ("png" if kind == "png" else "jpeg"),
               "b64": base64.b64encode(bytes(data)).decode("ascii")}]
    reader = reader or photo_reader.choose_reader()
    claude = photo_reader.is_claude(reader)
    label = photo_reader.label_of(reader)
    calls = 0
    cached_any = False
    usd = 0.0
    used_mode = mode or "mock"
    reply = None
    parsed: dict = {}
    seconds = 0.0
    claude_cost = None
    claude_model = None
    fail_reason = ""
    started = time.monotonic()
    if reader == "off":
        used_mode = "off"
    elif claude:
        if photo_reader.is_test_mode(mode):
            # Test mode: the stored reading, and the command is never started.
            used_mode = "mock"
            parsed = copy.deepcopy(photo_reader.TEST_READING)
        else:
            used_mode = "live"
            got = photo_reader.read_picture(bytes(data), images[0]["mime"],
                                            reader, runner=runner)
            seconds = float(got.get("seconds") or 0.0)
            claude_model = got.get("model")
            if got.get("ok"):
                parsed = dict(got.get("reading") or {})
                cached_any = bool(got.get("cached"))
                claude_cost = got.get("cost_usd")
            else:
                fail_reason = got.get("reason") or "no reason given"
    else:
        system, user = _photo_prompt(None)
        reply, parsed = _muse_call("floor_reader", system, user, images,
                                   session, mode, client)
        calls += 1
        cached_any = bool(reply.cached)
        usd += float(reply.usd or 0.0)
        used_mode = reply.mode
        if not isinstance(parsed, dict):
            parsed = {}
        problems_found = _reading_problems(parsed) if retry else []
        if problems_found:
            system2, user2 = _photo_prompt(
                [{"path": p, "reason": r} for p, r in problems_found])
            reply2, parsed2 = _muse_call("floor_reader", system2, user2,
                                         images, session, mode, client)
            calls += 1
            cached_any = cached_any or bool(reply2.cached)
            usd += float(reply2.usd or 0.0)
            if isinstance(parsed2, dict) and parsed2:
                parsed = parsed2
        seconds = round(time.monotonic() - started, 1)
    sample = used_mode == "mock"
    if sample:
        # A stored sample answer is not a reading of this picture: it never
        # swaps in a whole preset floor.
        parsed = {k: v for k, v in parsed.items() if k != "family"}
    read_ok = any(parsed.get(k) is not None for k in READING_ALL)
    base_kept = bool(read_ok and sample and has_base)
    if base_kept:
        # The owner already saved a floor: a sample answer must not replace it.
        read_ok = False
        parsed = {}
    notes: list = []
    info: dict = {}
    cfg, applied, problems = _apply_reading(cfg, parsed, deps, notes, info)
    pos_keys = set(getattr(_fc, "POSITION_KEYS", ()) or ())
    overall = _norm_reading(parsed.get("confidence"))[0]
    overall = (float(overall) if isinstance(overall, (int, float))
               and not isinstance(overall, bool) else None)
    low = bool(read_ok and overall is not None and overall < 0.5)
    # Fields: counts are sliders even at 0.95; low-confidence
    # non-counts get a yes/no question with at.
    fields: list = []
    filled: set = {"layout.n_aisles"}
    if not read_ok:
        # No key, no canned answer, a cache miss or an error: nothing was
        # read, so nothing is "found" and no field is marked as filled.
        applied = {}
        filled = set()
        notes = []
        info = {}
    for key in (READING_KEYS if read_ok else ()):
        if key == "door_wall":
            val, conf, at = _norm_reading(parsed.get("door_wall"))
            if val is None:
                continue
            conf_n = conf if isinstance(conf, (int, float)) else 0.5
            amber = conf_n < 0.7
            question = (_txt("Are the doors on the bottom wall?", "code")
                        if amber else None)
            needs = "yesno" if amber else "confirm"
            fields.append(_field("door_wall", "Doors", val, "photo", conf_n,
                                 needs, amber, question, None, False, at))
            continue
        if key not in applied:
            continue
        if (key == "pack_position" and "pack_at" in info
                and "pack_at" in pos_keys):
            continue  # the PACK row below says where along the wall
        val, conf, at = applied[key]
        path = {"n_aisles": "layout.n_aisles",
                "bays_per_side": "layout.bays_per_side",
                "n_cross_aisles": "layout.n_blocks",
                "n_docks": "layout.n_docks",
                "n_pack_stations": "layout.n_pack_stations",
                "narrow": "layout.narrow",
                "pack_position": "layout.depot",
                "family": "preset"}.get(key, key)
        filled.add(path)
        conf_n = conf if isinstance(conf, (int, float)) else 0.5
        if key in COUNT_READINGS:
            row = _field(path, READING_LABEL[key], val, "photo",
                         conf_n, "slider", False, None,
                         list(READING_BOUNDS.get(key, [0, 0])),
                         False, at)
            said = (info.get("clamped") or {}).get(key)
            if said is not None and said != val:
                # the value is the model's limit, not what the picture showed: say both
                lo, hi = READING_BOUNDS[key]
                row["display"] = ("%s: %s (your picture showed %d; the floor "
                                  "model holds %s %d)" % (
                                      READING_LABEL[key], val, said,
                                      "at least" if said < lo else "at most",
                                      lo if said < lo else hi))
                row["sentence"] = True
            fields.append(row)
        else:
            amber = conf_n < 0.7
            question = (_txt("Is this right?", "code") if amber else None)
            needs = "yesno" if amber else "confirm"
            row = _field(path, READING_LABEL[key], val, "photo", conf_n,
                         needs, amber, question, None, False, at)
            if isinstance(val, bool):
                row["display"] = "yes" if val else "no"
            fields.append(row)
    if read_ok:
        fields.extend(_position_rows(
            info, pos_keys, overall if overall is not None else 0.5))
    if low:
        # A rough guess: every row asks the owner to check it.
        for f in fields:
            f["amber"] = True
            f["question"] = _txt("Is this right?", "code")
            if f["needs"] != "slider":
                f["needs"] = "yesno"
    layout_keys = [k for k in READING_KEYS if k in READING_PLAIN]
    key_path = {"n_aisles": "layout.n_aisles",
                "bays_per_side": "layout.bays_per_side",
                "n_cross_aisles": "layout.n_blocks",
                "n_docks": "layout.n_docks",
                "n_pack_stations": "layout.n_pack_stations",
                "narrow": "layout.narrow", "pack_position": "layout.depot"}
    bad_paths = {p.get("path") for p in problems if isinstance(p, dict)}
    from_picture = [READING_PLAIN[k] for k in layout_keys
                    if k in applied and key_path[k] not in bad_paths]
    defaults = [READING_PLAIN[k] for k in layout_keys
                if k not in applied or key_path[k] in bad_paths]
    if "dock_at" in info and "dock_at" in pos_keys:
        from_picture.append("where the truck docks are")
    if "in_wall" in info:
        from_picture.append("where goods are unloaded")
    if read_ok:
        if claude and sample:
            lead = CLAUDE_TEST_MODE % label + " "
            source = "the test reading"
        elif claude:
            lead = "%s read your picture %s." % (label, CLAUDE_STANDS_IN)
            if cached_any:
                lead += " It was read earlier, so no new read was needed."
            lead += " "
            source = "your picture"
        else:
            lead = READ_TEST_MODE + " " if sample else ""
            source = "the sample answer" if sample else "your picture"
        message = lead
        if from_picture:
            message += "From %s: %s." % (source, _join_plain(from_picture))
        else:
            message += "Nothing in the picture matched a floor number."
        if notes:
            message += " " + " ".join(notes)
        if defaults:
            message += (" Standard values, not from %s: %s. "
                        "Change them below if they are wrong."
                        % (source, _join_plain(defaults)))
        if low:
            message += ROUGH_GUESS
        understood = [{"path": "layout", "line": _txt(message, "code"),
                       "source": "code"}]
    elif base_kept:
        message = ((CLAUDE_TEST_MODE % label if claude else READ_TEST_MODE)
                   + READ_SAMPLE_KEPT)
        understood = [{"path": "layout", "line": _txt(message, "code"),
                       "source": "code"}]
        source = "the test reading" if claude else "the sample answer"
    else:
        if reader == "off":
            message = NOT_READ_OFF_KEPT if has_base else NOT_READ_OFF
        elif claude:
            message = _claude_failed_sentence(fail_reason, has_base)
        else:
            message = _not_read_sentence(reply, has_base)
        understood = [{"path": "layout", "line": _txt(message, "code"),
                       "source": "code"}]
        source = "your picture"
    try:
        geometry = deps.geometry(cfg)
    except Exception:
        geometry = None
    digest = hashlib.sha256(bytes(data)).hexdigest()[:16]
    ext = "png" if kind == "png" else "jpg"
    try:
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        with open(MEDIA_DIR / ("%s.%s" % (digest, ext)), "wb") as f:
            f.write(bytes(data))
    except OSError:
        pass
    photo_url = "/api/v4/media/%s.%s" % (digest, ext)
    extras = {"calibration": None, "stopwatch": None,
              "demand": {"per_day": cfg["orders"]["per_day"],
                         "n_sku": cfg["orders"]["n_sku"]},
              "money": {"wage_per_hour": cfg["money"]["wage_per_hour"]}}
    if claude:
        if not read_ok:
            note = "Picture not read"
        elif sample:
            note = "%s test reading; nothing was started" % label
        else:
            note = "%s read the picture" % label
    else:
        note = "Muse read the labels" if read_ok else "Picture not read"
    # A passing cause (a timeout, an answer that could not be used) is worth
    # another try; a reader that is missing or switched off is not.
    retry_ok = False
    if not read_ok and not base_kept and reader != "off":
        if claude:
            retry_ok = bool(fail_reason) and "not installed" not in fail_reason
        else:
            err = str(getattr(reply, "error", "") or "")
            retry_ok = not (used_mode == "cache" or "cache miss" in err)
    muse = {"calls": calls, "usd": usd, "cached": cached_any,
            "mode": used_mode, "note": note,
            "read": bool(read_ok), "message": message, "retry": retry_ok,
            "base_kept": bool(base_kept or (has_base and not read_ok)),
            "from_picture": from_picture, "defaults": defaults,
            "reader": (reader if (read_ok and reader != "off") else "none"),
            "reader_label": label if read_ok else "nobody",
            "seconds": seconds, "claude_cost_usd": claude_cost,
            "model": claude_model, "source_word": source,
            "notes": notes, "low_confidence": low,
            "reading": parsed if read_ok else {}}
    return _new_result("photo", cfg, filled, "photo", fields, understood,
                       extras, deps, None, geometry, photo_url, problems,
                       muse)


# __PART2B__ columns + words + routes
def _heuristic_mapping(headers: list, deps) -> dict:
    try:
        got = dict(deps.guess_mapping(headers) or {})
        # The order-file guesser names two targets its own way: its created_at is this door's
        # time and its name is this door's description (without this, no-key studios never
        # fill Time, and Load orders fails).
        for theirs, ours in (("created_at", "time"), ("name", "description")):
            if theirs in got and ours not in got:
                got[ours] = got.pop(theirs)
        return got
    except Exception:
        pass
    norm = {}
    for header in headers:
        key = "".join(ch for ch in str(header).lower() if ch.isalnum())
        norm[key] = header
    table = {
        "order_id": ["invoice", "invoiceno", "order", "orderid",
                     "ordernumber", "orderno"],
        "time": ["invoicedate", "orderdate", "createdat", "created",
                 "datetime", "timestamp", "date", "time"],
        "sku": ["stockcode", "sku", "itemcode", "productcode", "item",
                "product", "productid", "partnumber"],
        "qty": ["quantity", "qty", "units", "qtyordered"],
        "description": ["description", "productname", "itemname", "name",
                        "title"],
        "customer": ["customerid", "customer", "country", "client"],
    }
    out = {}
    for target, keys in table.items():
        for key in keys:
            if key in norm:
                out[target] = norm[key]
                break
    return out


def propose_column_map(headers: list, types=None, *, session: str = "anon",
                       mode=None, client=None, deps=None) -> dict:
    """Map CSV headers to intake targets using Muse + heuristic fallback."""
    deps = _deps(deps)
    headers = list(headers or [])
    types = list(types or []) if types else ["text"] * len(headers)
    while len(types) < len(headers):
        types.append("text")
    view = [{"name": h, "type": t} for h, t in zip(headers, types)]
    system = ("Map order CSV columns to targets. Reply with JSON only: "
              "{mapping: {target: header}, confidence: {target: 0..1}}. "
              "Targets: order_id, time, sku, qty, description, customer. "
              "Use only the given header names.")
    user = json.dumps({"columns": view}, sort_keys=True)
    from opsr.lab.muse import call_muse as _call
    from opsr.lab.muse import extract_json as _extract
    reply = _call("columns", system, user, session=session, mode=mode,
                  client=client)
    parsed = _extract(reply.text)
    muse_map: dict = {}
    muse_conf: dict = {}
    if isinstance(parsed, dict):
        if isinstance(parsed.get("mapping"), dict):
            muse_map = dict(parsed["mapping"])
        if isinstance(parsed.get("confidence"), dict):
            muse_conf = dict(parsed["confidence"])
    type_of = {h: t for h, t in zip(headers, types)}
    used: set = set()
    mapping: dict = {}
    confidence: dict = {}
    for target in COLUMN_TARGETS:
        cand = muse_map.get(target)
        ok = False
        if isinstance(cand, list) and target == "time" and len(cand) == 2:
            ok = all(c in headers for c in cand) and \
                all(c not in used for c in cand)
            if ok:
                for c in cand:
                    used.add(c)
                mapping[target] = list(cand)
                confidence[target] = float(muse_conf.get(target, 0.8))
        elif isinstance(cand, str) and cand in headers and cand not in used:
            want_numeric = (target == "qty")
            want_time = (target == "time")
            t = str(type_of.get(cand, "text")).lower()
            clash = False
            if want_numeric and t in ("datetime", "date", "time"):
                clash = True
            if want_time and t in ("integer", "decimal"):
                clash = True
            if not clash:
                ok = True
                used.add(cand)
                mapping[target] = cand
                confidence[target] = float(muse_conf.get(target, 0.8))
        if not ok:
            mapping[target] = None
            confidence[target] = 0.0
    heuristic = _heuristic_mapping(headers, deps)
    for target in COLUMN_TARGETS:
        if mapping[target] is None and heuristic.get(target) in headers \
                and heuristic.get(target) not in used:
            mapping[target] = heuristic[target]
            confidence[target] = 0.6
            used.add(heuristic[target])
    # Time may come as a [date, time] pair from the heuristic.
    if mapping.get("time") is None:
        dates = [h for h in headers if "date" in "".join(
            ch for ch in h.lower() if ch.isalnum())]
        times = [h for h in headers if "time" in "".join(
            ch for ch in h.lower() if ch.isalnum())]
        if dates and times and dates[0] != times[0] \
                and dates[0] not in used and times[0] not in used:
            mapping["time"] = [dates[0], times[0]]
            confidence["time"] = 0.6
    missing = [t for t in ("order_id", "time", "sku", "qty")
               if not mapping.get(t)]
    source = "muse" if any(muse_map.get(t) == mapping.get(t)
                           and mapping.get(t) for t in COLUMN_TARGETS) \
        else "heuristic"
    return {"mapping": mapping, "confidence": confidence,
            "missing": missing, "source": source,
            "muse": {"calls": 1, "usd": float(reply.usd or 0.0),
                     "cached": bool(reply.cached), "mode": reply.mode,
                     "note": reply.note}}


def _words_prompt(text: str, examples: list) -> tuple:
    system = ("Translate plain words into a floor patch. Reply with JSON "
              "only: {patch, confidence: {path: 0..1}, ambiguous: "
              "[{path, question, options: [{patch}]}]}. "
              "Paths look like rules.cart or layout.n_aisles.")
    user = json.dumps({"text": text, "examples": examples}, sort_keys=True)
    return system, user


def _changed_paths(patch: dict) -> list:
    out = []

    def _walk(node, prefix: str):
        if isinstance(node, dict):
            for key, val in node.items():
                path = ("%s.%s" % (prefix, key)) if prefix else str(key)
                if isinstance(val, dict) and prefix == "":
                    _walk(val, path)
                elif isinstance(val, dict) and prefix.startswith("rules"):
                    out.append(path)
                elif prefix.startswith("rules"):
                    out.append(prefix)
                else:
                    _walk(val, path) if isinstance(val, dict) else out.append(path)
    _walk(patch, "")
    seen = []
    for path in out:
        if path not in seen:
            seen.append(path)
    return seen


def translate_words(text: str, images=None, base=None, *, answer=None,
                    session: str = "anon", mode=None, client=None,
                    deps=None) -> dict:
    """Translate plain words (+ up to 2 photos) into an IntakeResult."""
    deps = _deps(deps)
    if text is None:
        text = ""
    if len(text) > MAX_WORDS_CHARS:
        raise ValueError("text: must be at most 4000 characters")
    images = list(images or [])
    if len(images) > MAX_WORDS_IMAGES:
        raise ValueError("images: at most 2 photos")
    total = sum(len(bytes(im)) for im in images)
    if total > MAX_IMAGE_BYTES:
        raise ValueError("images: too large")
    cfg = _base_config(base, deps)
    base_rules = (copy.deepcopy(cfg.get("rules") or {})
                  if isinstance(base, dict) and base else {})
    if isinstance(answer, dict) and answer:
        sized: list = []
        before_day = (cfg.get("orders") or {}).get("per_day")
        try:
            cfg = deps.apply_patch(cfg, _adjusted_patch(cfg, answer))
        except Exception as exc:
            raise ValueError("answer: %s" % exc)
        try:
            _size_own_day(cfg, before_day, sized)
        except Exception:
            sized = []
        _keep_confirmed(base_rules, cfg.get("rules") or {})
        lines = _rule_lines_safe(cfg["rules"], cfg, deps)
        understood = []
        for path in _changed_paths(answer):
            rule = path.split(".")[1] if path.startswith("rules.") else None
            line = _line_for(lines, rule) if rule else _plain_path_line(
                path, cfg)
            understood.append({"path": path,
                               "line": _txt(line or str(path), "code"),
                               "source": "code"})
        understood = _sized_lines(understood, sized)
        extras = {"calibration": None, "stopwatch": None,
                  "demand": {"per_day": cfg["orders"]["per_day"],
                             "n_sku": cfg["orders"]["n_sku"]},
                  "money": {"wage_per_hour": cfg["money"]["wage_per_hour"]}}
        return _new_result("words", cfg, set(_changed_paths(answer)),
                           "words", [], understood, extras, deps, None, None,
                           None, [],
                           {"calls": 0, "usd": 0.0, "cached": False,
                            "mode": mode or "mock", "note": "clarify answer"})
    examples = pick_examples(text, 6)
    calls = 0
    usd = 0.0
    cached_any = False
    used_mode = mode or "mock"
    last_error = ""
    patch: dict = {}
    conf_map: dict = {}
    ambiguous: list = []
    sized: list = []
    for attempt in range(3):
        system, user = _words_prompt(text, examples)
        if last_error:
            user = user + " " + json.dumps({"fix": last_error})
        reply, parsed = _muse_call("current_way", system, user, None,
                                   session, mode, client)
        calls += 1
        cached_any = cached_any or bool(reply.cached)
        usd += float(reply.usd or 0.0)
        used_mode = reply.mode
        if not isinstance(parsed, dict):
            last_error = "reply was not JSON"
            continue
        patch = parsed.get("patch") if isinstance(
            parsed.get("patch"), dict) else {}
        conf_map = parsed.get("confidence") if isinstance(
            parsed.get("confidence"), dict) else {}
        ambiguous = parsed.get("ambiguous") if isinstance(
            parsed.get("ambiguous"), list) else []
        try:
            start_cfg = _base_config(base, deps)
            before_day = (start_cfg.get("orders") or {}).get("per_day")
            cfg = deps.apply_patch(start_cfg, _adjusted_patch(start_cfg, patch))
            sized = []
            try:
                _size_own_day(cfg, before_day, sized)
            except Exception:
                sized = []
            _keep_confirmed(base_rules, cfg.get("rules") or {})
            last_error = ""
            break
        except ValueError as exc:
            last_error = str(exc)
    else:
        pass
    if last_error:
        raise ValueError(last_error)
    # Fields: counts are sliders; unstated rules default-confirm.
    fields: list = []
    filled: set = set()
    for path in _changed_paths(patch):
        conf = conf_map.get(path, 0.8)
        try:
            conf_n = float(conf)
        except (TypeError, ValueError):
            conf_n = 0.8
        filled.add(path)
        is_count = path.startswith("layout.") or path.startswith("orders.")
        needs = "slider" if is_count else "confirm"
        fields.append(_field(path, path, None, "muse", conf_n, needs,
                             False, None, None, False, None))
    try:
        common = deps.common_way()
    except Exception:
        common = {}
    for rule in ("storage", "cart", "walk", "zones", "release"):
        if "rules.%s" % rule not in filled:
            fields.append(_field("rules.%s" % rule, rule, None, "default",
                                 None, "confirm", False, None, None, True,
                                 None))
    lines = _rule_lines_safe(cfg["rules"], cfg, deps)
    understood = []
    for path in _changed_paths(patch):
        rule = path.split(".")[1] if path.startswith("rules.") else None
        line = _line_for(lines, rule) if rule else _plain_path_line(path, cfg)
        understood.append({"path": path,
                           "line": _txt(line or str(path), "code"),
                           "source": "code"})
    understood = _sized_lines(understood, sized)
    clarify = None
    if ambiguous:
        first = ambiguous[0]
        path = str(first.get("path", "rules.cart"))
        options = []
        for opt in (first.get("options") or [])[:4]:
            opt_patch = opt.get("patch") if isinstance(opt, dict) else {}
            label = ""
            try:
                start_cfg = _base_config(base, deps)
                trial = deps.apply_patch(start_cfg, _adjusted_patch(
                    start_cfg, opt_patch or {}))
                trial_lines = _rule_lines_safe(trial["rules"], trial, deps)
                rule = path.split(".")[1] if path.startswith("rules.") \
                    else None
                label = _line_for(trial_lines, rule) if rule else path
            except Exception:
                label = path
            options.append({"label": _txt(label or path, "code"),
                            "patch": opt_patch or {}})
        if not options:
            options = [{"label": _txt(path, "code"), "patch": {}}]
        clarify = {"path": path,
                   "question": _txt(str(first.get("question") or
                                        "Which did you mean?"), "code"),
                   "options": options[:1] + options[1:2] if len(options) > 1
                   else options[:1]}
        # Exactly one clarify: keep only the first option set trimmed to 2.
        clarify["options"] = options[:2] if len(options) > 2 else options
    extras = {"calibration": None, "stopwatch": None,
              "demand": {"per_day": cfg["orders"]["per_day"],
                         "n_sku": cfg["orders"]["n_sku"]},
              "money": {"wage_per_hour": cfg["money"]["wage_per_hour"]}}
    muse = {"calls": calls, "usd": usd, "cached": cached_any,
            "mode": used_mode, "note": "Muse: words"}
    return _new_result("words", cfg, filled, "words", fields, understood,
                       extras, deps, clarify, None, None, [], muse)


def _decode_data_url(url):
    import base64 as _b64
    if not isinstance(url, str) or not url.startswith("data:"):
        raise ValueError("image: must be a data URL")
    try:
        head, b64 = url.split(",", 1)
    except ValueError:
        raise ValueError("image: bad data URL")
    mime = head[5:].split(";")[0] or "image/png"
    try:
        raw = _b64.b64decode(b64, validate=True)
    except Exception:
        raise ValueError("image: bad base64")
    return bytes(raw), mime


def route_questions(req):
    return 200, load_questions()


def route_answers(req):
    body = getattr(req, "json", None) or {}
    if not isinstance(body, dict):
        raise ValueError("answers: must be an object")
    answers = body.get("answers", {})
    if not isinstance(answers, dict):
        raise ValueError("answers: must be an object")
    return 200, answers_to_patch(answers, body.get("base"))


def route_floor_image(req):
    body = getattr(req, "json", None) or {}
    if not isinstance(body, dict):
        raise ValueError("data: must hold an image data URL")
    data_url = body.get("data") or body.get("image")
    if not data_url:
        raise ValueError("data: must hold an image data URL")
    raw, mime = _decode_data_url(data_url)
    if len(raw) > MAX_IMAGE_BYTES:
        return 413, {"error": "image too large"}
    if sniff_image(raw) is None:
        return 415, {"error": "Please upload a PNG or JPEG of the plan."}
    session = body.get("session", "anon") or "anon"
    result = read_floor_image(raw, mime, body.get("base"), session=session, mode=body.get("mode"))
    return 200, result


def route_words(req):
    body = getattr(req, "json", None) or {}
    if not isinstance(body, dict):
        raise ValueError("text: must be a string")
    text = body.get("text", "")
    if not isinstance(text, str):
        raise ValueError("text: must be a string")
    if len(text) > MAX_WORDS_CHARS:
        raise ValueError("text: must be at most 4000 characters")
    raws = []
    for url in (body.get("images") or []):
        raw, _mime = _decode_data_url(url)
        raws.append(raw)
    if len(raws) > MAX_WORDS_IMAGES:
        raise ValueError("images: at most 2 photos")
    if sum(len(r) for r in raws) > MAX_IMAGE_BYTES:
        return 413, {"error": "images too large"}
    session = body.get("session", "anon") or "anon"
    result = translate_words(text, raws, body.get("base"), answer=body.get("answer"), session=session, mode=body.get("mode"))
    return 200, result


def route_columns(req):
    body = getattr(req, "json", None) or {}
    if not isinstance(body, dict):
        raise ValueError("headers: must be a list")
    headers = body.get("headers")
    if not isinstance(headers, list) or not headers:
        raise ValueError("headers: must be a non-empty list")
    types = body.get("types") or ["text"] * len(headers)
    session = body.get("session", "anon") or "anon"
    return 200, propose_column_map(headers, types, session=session, mode=body.get("mode"))



