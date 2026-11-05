"""FloorConfig v2 (SPEC_FLOORLAB_V4 section 1.2)."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

PRESET_IDS = ("A", "B", "C", "D")
DAY_TYPES = ("march", "november", "off_sick", "monday_backlog")

COMMON_WAY: dict = {
    "schema": "floorlab-rules-1",
    "storage": {"method": "by_arrival", "params": {}, "from": "default", "confirmed": False},
    "cart": {"method": "one", "params": {}, "from": "default", "confirmed": False},
    "walk": {"method": "as_printed", "params": {"print_order": "item_code"},
             "from": "default", "confirmed": False},
    "zones": {"method": "free", "params": {}, "from": "default", "confirmed": False},
    "release": {"method": "on_arrival", "params": {}, "from": "default", "confirmed": False},
}

_HANDLING = {"walk_m_per_s": 1.0, "shelf_line_s": 9, "pick_unit_s": 3,
             "search_share": 0.6, "setup_s": 30, "drop_s": 30,
             "sort_s_per_order": 20, "pack_base_s": 36, "pack_line_s": 7.2,
             "pack_unit_s": 2.4, "to_staging_s": 60}
_MONEY_BASE = {"currency": "$", "overtime_mult": 1.5, "days_per_week": 5,
               "weeks_per_year": 50,
               "day_mix": {"march": 0.67, "november": 0.08, "off_sick": 0.05,
                           "monday_backlog": 0.2}}
_SHIFT_BREAKS = [{"at": "+2:00", "min": 15, "paid": True},
                 {"at": "+4:00", "min": 30, "paid": False},
                 {"at": "+6:30", "min": 15, "paid": True}]

_RULE_METHODS = {"storage": ("by_arrival", "by_category", "popularity", "abc", "top_n"),
                 "cart": ("one", "k", "small_only"),
                 "walk": ("as_printed", "s_shape", "largest_gap", "combined", "return"),
                 "zones": ("free", "zones"),
                 "release": ("on_arrival", "waves", "by_truck")}


def _person(name: str, role: str, tenure: int, rate: float = 1.0,
            temp: bool = False, only_on=None) -> dict:
    return {"name": name, "role": role, "tenure_days": tenure, "rate": rate,
            "temp": temp, "only_on": only_on}


def _preset_people(pid: str) -> list[dict]:
    if pid == "A":
        return [_person("Priya", "picker", 600), _person("Tom", "picker", 250),
                _person("Jade", "picker", 40),
                _person("Leo", "picker", 5, temp=True, only_on=["november"]),
                _person("Ken", "packer", 900)]
    if pid == "B":
        return [_person("Ana", "picker", 800), _person("Ben", "picker", 400),
                _person("Chloe", "picker", 200), _person("Dev", "picker", 90),
                _person("Eli", "picker", 30), _person("Fay", "picker", 5),
                _person("Gus", "packer", 600), _person("Hana", "packer", 150)]
    if pid == "C":
        return [_person("Ivan", "picker", 900), _person("Jo", "picker", 300),
                _person("Kai", "picker", 120), _person("Lena", "picker", 20),
                _person("Nia", "picker", 700), _person("Omar", "picker", 250),
                _person("Max", "packer", 400), _person("Noor", "packer", 200)]
    return [_person("Pia", "picker", 365, 0.6), _person("Quin", "picker", 365),
            _person("Rosa", "picker", 365, 1.4), _person("Sid", "picker", 365, 2.0),
            _person("Tia", "packer", 300)]


def _preset_layout(pid: str) -> dict:
    base = {"A": {"n_aisles": 10, "bays_per_side": 16, "n_blocks": 1, "bay_width": 1.2,
                  "aisle_pitch": 3.2, "cross_aisle_width": 2.4, "narrow": False,
                  "flow": "U", "depot": "left", "n_pack_stations": 1, "n_docks": 1,
                  "bins_per_bay": 12, "shelf_depth_m": 0.5, "staging_lanes": 1,
                  "station_place": "depot"},
            "B": {"n_aisles": 12, "bays_per_side": 20, "n_blocks": 2, "bay_width": 1.2,
                  "aisle_pitch": 3.2, "cross_aisle_width": 2.75, "narrow": False,
                  "flow": "U", "depot": "center", "n_pack_stations": 2, "n_docks": 2,
                  "bins_per_bay": 20, "shelf_depth_m": 0.5, "staging_lanes": 1,
                  "station_place": "depot"},
            "C": {"n_aisles": 8, "bays_per_side": 36, "n_blocks": 1, "bay_width": 0.9,
                  "aisle_pitch": 4.8, "cross_aisle_width": 4.0, "narrow": False,
                  "flow": "U", "depot": "center", "n_pack_stations": 2, "n_docks": 3,
                  "bins_per_bay": 1, "shelf_depth_m": 1.2, "staging_lanes": 2,
                  "station_place": "depot"},
            "D": {"n_aisles": 8, "bays_per_side": 12, "n_blocks": 1, "bay_width": 1.0,
                  "aisle_pitch": 2.4, "cross_aisle_width": 2.0, "narrow": True,
                  "flow": "U", "depot": "left", "n_pack_stations": 1, "n_docks": 1,
                  "bins_per_bay": 30, "shelf_depth_m": 0.4, "staging_lanes": 1,
                  "station_place": "depot"}}[pid]
    return dict(base)


def _preset_orders(pid: str) -> dict:
    if pid == "A":
        return {"source": "uci_sam", "csv_id": None, "layout_family": "A", "per_day": 68,
                "lines": {"min": 1, "max": 200, "mean": 25}, "units_per_line": 5.5,
                "n_sku": 3826, "top20_share": 0.64, "busiest_hour": 12,
                "backlog_share": 0.25, "monday_extra_share": 0.5, "peak_factor": 2.0}
    if pid == "B":
        return {"source": "synthetic", "csv_id": None, "layout_family": "B", "per_day": 800,
                "lines": {"min": 1, "max": 3, "mean": 1.55}, "units_per_line": 1.1,
                "n_sku": 9565, "top20_share": 0.8, "busiest_hour": 10,
                "backlog_share": 0.25, "monday_extra_share": 0.5, "peak_factor": 2.0}
    if pid == "C":
        return {"source": "synthetic", "csv_id": None, "layout_family": "C", "per_day": 150,
                "lines": {"min": 8, "max": 15, "mean": 11.5}, "units_per_line": 3.0,
                "n_sku": 560, "top20_share": 0.7, "busiest_hour": 9,
                "backlog_share": 0.4, "monday_extra_share": 0.5, "peak_factor": 2.0}
    return {"source": "synthetic", "csv_id": None, "layout_family": "D", "per_day": 90,
            "lines": {"min": 10, "max": 30, "mean": 18}, "units_per_line": 2.0,
            "n_sku": 2400, "top20_share": 0.7, "busiest_hour": 8,
            "backlog_share": 0.5, "monday_extra_share": 0.5, "peak_factor": 2.0}


def _preset_carriers(pid: str) -> list[dict]:
    if pid == "A":
        return [{"name": "Truck", "arrive": None, "pickup": "16:00", "cutoff": "15:00",
                 "share": 1.0}]
    if pid == "B":
        return [{"name": "Post", "arrive": None, "pickup": "15:00", "cutoff": "13:00",
                 "share": 0.6},
                {"name": "Courier", "arrive": None, "pickup": "16:15", "cutoff": "14:30",
                 "share": 0.4}]
    if pid == "C":
        return [{"name": "North", "arrive": None, "pickup": "10:00", "cutoff": "08:00",
                 "share": 0.3333334},
                {"name": "South", "arrive": None, "pickup": "12:30", "cutoff": "10:30",
                 "share": 0.3333333},
                {"name": "Wholesale", "arrive": None, "pickup": "14:00", "cutoff": "12:00",
                 "share": 0.3333333}]
    return [{"name": "Line AM", "arrive": None, "pickup": "11:00", "cutoff": "09:00",
             "share": 0.5},
            {"name": "Line PM", "arrive": None, "pickup": "14:30", "cutoff": "12:30",
             "share": 0.5}]


def _preset_shift(pid: str) -> dict:
    start = {"A": "07:00", "B": "08:00", "C": "06:00", "D": "07:00"}[pid]
    end = {"A": "15:30", "B": "16:30", "C": "14:30", "D": "15:30"}[pid]
    return {"start": start, "end": end, "overtime_min": 60, "break_stagger_min": 15,
            "breaks": [{"at": t, "min": m, "paid": p} for (t, m, p) in
                       [("09:00" if pid != "B" else "10:00", 15, True),
                        ("11:00" if pid != "B" else "12:00", 30, False),
                        ("13:30" if pid != "B" else "14:30", 15, True)]]} \
        if False else {"start": start, "end": end, "overtime_min": 60,
                       "break_stagger_min": 15,
                       "breaks": _shift_breaks(start)}


def _shift_breaks(start: str) -> list[dict]:
    h, m = int(start.split(":")[0]), int(start.split(":")[1])
    base = h * 60 + m

    def _fmt(off: int) -> str:
        t = base + off
        return f"{t // 60:02d}:{t % 60:02d}"

    return [{"at": _fmt(120), "min": 15, "paid": True},
            {"at": _fmt(240), "min": 30, "paid": False},
            {"at": _fmt(390), "min": 15, "paid": True}]


def _preset_cfg(pid: str) -> dict:
    titles = {"A": "Small shelving room", "B": "Two-block cart floor",
              "C": "Pallet-rack DC", "D": "Parts and kitting store"}
    wages = {"A": 20.0, "B": 22.0, "C": 22.0, "D": 22.0}
    money = dict(_MONEY_BASE)
    money["currency"] = "$"
    money["wage_per_hour"] = wages[pid]
    money["day_mix"] = dict(_MONEY_BASE["day_mix"])
    rules = copy.deepcopy(COMMON_WAY)
    if pid == "D":
        rules["zones"] = {"method": "zones", "params": {"k": 4, "split": "aisles"},
                          "from": "default", "confirmed": False}
    return {"schema": "floorlab-config-2", "preset": pid, "title": {"en": titles[pid]},
            "layout": _preset_layout(pid), "storage": {"skus_per_bin": 2},
            "people": _preset_people(pid),
            "carts": {"order_slots": {"A": 8, "B": 12, "C": 2, "D": 4}[pid],
                      "unit_capacity": {"A": 240, "B": 40, "C": 80, "D": 120}[pid]},
            "orders": _preset_orders(pid), "carriers": _preset_carriers(pid),
            "shift": _preset_shift(pid), "handling": dict(_HANDLING),
            "money": money, "day": {"ref": "march:1", "absent": []},
            "rules": rules, "policy": "rules"}


def preset_config(pid: str) -> dict:
    """Normalized deep copy of preset pid."""
    if pid not in PRESET_IDS:
        raise ValueError(f"unknown preset {pid!r}")
    return validate_floor_config(_preset_cfg(pid))


def floor_bounds() -> dict:
    """Owner-facing bounds table."""
    return {
        "layout": {"n_aisles": [4, 40], "bays_per_side": [8, 60], "n_blocks": [1, 3],
                   "bay_width": [0.8, 3.0], "aisle_pitch": [2.0, 6.0],
                   "cross_aisle_width": [1.5, 5.0], "flow": ["U", "I"],
                   "depot": ["left", "center", "right"], "n_pack_stations": [1, 8],
                   "n_docks": [1, 6], "bins_per_bay": [1, 60],
                   "shelf_depth_m": [0, 3], "staging_lanes": [1, 6],
                   "station_place": ["depot", "spread"],
                   "pack_at": [0, 1], "dock_at": [0, 1], "in_at": [0, 1]},
        "storage": {"skus_per_bin": [1, 4]},
        "people": {"n": [1, 10], "tenure_days": [1, 20000], "rate": [0.5, 3.0]},
        "carts": {"order_slots": [1, 12], "unit_capacity": [1, 999]},
        "carriers": {"n": [1, 4]},
        "shift": {"hours": [4, 12], "overtime_min": [0, 240],
                  "break_stagger_min": [0, 60], "breaks": [0, 4]},
        "handling": {"walk_m_per_s": [0.5, 2.0], "shelf_line_s": [2, 120],
                     "pick_unit_s": [0, 30], "search_share": [0, 0.9],
                     "setup_s": [0, 600], "drop_s": [0, 600],
                     "pack_base_s": [0, 600], "pack_line_s": [0, 600],
                     "pack_unit_s": [0, 600], "sort_s_per_order": [0, 120],
                     "to_staging_s": [0, 1200]},
        "money": {"wage_per_hour": [0, 500], "overtime_mult": [1, 3],
                  "days_per_week": [1, 7], "weeks_per_year": [1, 52]},
    }


def floor_presets() -> dict:
    """Presets, labels and bounds for the owner UI."""
    return {"presets": {pid: preset_config(pid) for pid in PRESET_IDS},
            "labels": {pid: t for pid, t in
                       (("A", "Small shelving room"), ("B", "Two-block cart floor"),
                        ("C", "Pallet-rack DC"), ("D", "Parts and kitting store"))},
            "bounds": floor_bounds()}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _clock(s: str) -> int:
    m = re.fullmatch(r"(\d{2}):(\d{2})", str(s))
    if not m:
        raise ValueError(f"bad clock {s!r}")
    h, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mm <= 59):
        raise ValueError(f"bad clock {s!r}")
    return h * 60 + mm


_CLOCK_EVERYDAY = re.compile(r"(\d{1,2})(?:[:.h](\d{2}))?\s*(am|pm)?")
_CLOCK_FOUR = re.compile(r"(\d{2})(\d{2})")


def norm_clock(text: Any) -> str | None:
    """Read a clock time the everyday way and return "HH:MM", or None.

    Reads 07:00, 7:00, 7.00, 16.30, 7h30, 1630, 7am, 7 am, 4 pm, 4:30 pm and
    4.30 pm. A bare hour (7) or three digits (730) is never guessed: it
    returns None so the caller can offer the choices.
    """
    t = str(text if text is not None else "").strip().lower()
    t = t.replace("a.m.", "am").replace("p.m.", "pm")
    if not t:
        return None
    four = _CLOCK_FOUR.fullmatch(t)
    if four:
        h, mm = int(four.group(1)), int(four.group(2))
        return f"{h:02d}:{mm:02d}" if h <= 23 and mm <= 59 else None
    m = _CLOCK_EVERYDAY.fullmatch(t)
    if not m:
        return None
    h = int(m.group(1))
    mm = int(m.group(2)) if m.group(2) is not None else 0
    suffix = m.group(3)
    if mm > 59:
        return None
    if suffix:
        if not 1 <= h <= 12:
            return None
        h = (h % 12) + (12 if suffix == "pm" else 0)
    else:
        if m.group(2) is None or h > 23:
            return None
    return f"{h:02d}:{mm:02d}"


# Breaks every preset uses, as offsets from the shift start: (minutes in, length, paid).
_BREAK_RULE = ((120, 15, True), (240, 30, False), (390, 15, True))


def shift_breaks_within(start: str, end: str) -> list[dict]:
    """The rule-made breaks for a shift (+2:00 paid 15 min, +4:00 unpaid 30 min,
    +6:30 paid 15 min), keeping only those that fall inside start..end."""
    t0, t1 = _clock(start), _clock(end)
    out = []
    for off, length, paid in _BREAK_RULE:
        t = t0 + off
        if t0 <= t <= t1:
            out.append({"at": f"{t // 60:02d}:{t % 60:02d}", "min": length, "paid": paid})
    return out


def _check_rules(rules: Any, floor: dict | None = None) -> dict:
    try:
        from opsr.work.rules import validate_rules as _vr  # type: ignore
        return _vr(rules, floor=floor)
    except ImportError:
        pass
    if not isinstance(rules, dict):
        raise ValueError("rules: must be an object")
    for key in ("schema", "storage", "cart", "walk", "zones", "release"):
        if key not in rules:
            raise ValueError(f"rules.{key}: missing")
    if rules.get("schema") != "floorlab-rules-1":
        raise ValueError("rules.schema: must be floorlab-rules-1")
    for key, methods in _RULE_METHODS.items():
        node = rules.get(key)
        if not isinstance(node, dict):
            raise ValueError(f"rules.{key}: must be an object")
        if node.get("method") not in methods:
            raise ValueError(f"rules.{key}.method: unknown method {node.get('method')!r}")
        if not isinstance(node.get("params"), dict):
            raise ValueError(f"rules.{key}.params: must be an object")
    try:
        from opsr.dc.placement import validate_storage as _vs  # type: ignore
        _vs(str(rules["storage"]["method"]), dict(rules["storage"]["params"]))
    except ImportError:
        pass
    return copy.deepcopy(rules)


def _check_orders(block: Any) -> dict:
    try:
        from opsr.dc.demand import validate_orders_block as _vo  # type: ignore
        return _vo(block)
    except ImportError:
        pass
    if not isinstance(block, dict):
        raise ValueError("orders: must be an object")
    if block.get("source") not in ("synthetic", "uci_sam", "csv"):
        raise ValueError("orders.source: must be synthetic|uci_sam|csv")
    return copy.deepcopy(block)


_TOP_KEYS = ("schema", "preset", "title", "layout", "storage", "people", "carts",
             "orders", "carriers", "shift", "handling", "money", "day", "rules",
             "policy")
_LAYOUT_KEYS = ("n_aisles", "bays_per_side", "n_blocks", "bay_width", "aisle_pitch",
                "cross_aisle_width", "narrow", "flow", "depot", "n_pack_stations",
                "n_docks", "bins_per_bay", "shelf_depth_m", "staging_lanes",
                "station_place")
# Dragged positions (LAY2), all optional: shares 0..1 of the floor width. Never added by normalizing.
POSITION_KEYS = ("pack_at", "dock_at", "in_at")


def _check_positions(lay: dict) -> None:
    for k in ("pack_at", "in_at"):
        if k in lay:
            v = lay[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= float(v) <= 1:
                raise ValueError(f"layout.{k}: must be a number within 0..1 (got {v!r})")
    if "dock_at" in lay:
        v = lay["dock_at"]
        if not isinstance(v, list):
            raise ValueError(f"layout.dock_at: must be a list of numbers within 0..1 (got {v!r})")
        if len(v) != lay["n_docks"]:
            nd, npos = lay["n_docks"], len(v)
            raise ValueError("layout.dock_at: needs one position per dock "
                             f"({nd} dock{'' if nd == 1 else 's'}, "
                             f"{npos} position{'' if npos == 1 else 's'})")
        for x in v:
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 <= float(x) <= 1:
                raise ValueError(f"layout.dock_at: each position must be a number within 0..1 (got {x!r})")


def validate_floor_config(cfg: dict) -> dict:
    """Validate a FloorConfig v2; return a normalized deep copy."""
    if not isinstance(cfg, dict):
        raise ValueError("config: must be an object")
    unknown = sorted(k for k in cfg if k not in _TOP_KEYS)
    if unknown:
        raise ValueError(f"config: unknown keys {unknown}")
    out = copy.deepcopy(cfg)
    if out.get("schema", "floorlab-config-2") != "floorlab-config-2":
        raise ValueError("schema: must be floorlab-config-2")
    out["schema"] = "floorlab-config-2"
    # layout
    lay = out.get("layout")
    if not isinstance(lay, dict):
        raise ValueError("layout: must be an object")
    unk = sorted(k for k in lay if k not in _LAYOUT_KEYS and k not in POSITION_KEYS)
    if unk:
        raise ValueError(f"layout: unknown keys {unk}")
    for k in _LAYOUT_KEYS:
        if k not in lay:
            raise ValueError(f"layout.{k}: missing")
    for k in ("n_aisles", "bays_per_side", "n_blocks", "n_pack_stations", "n_docks",
              "bins_per_bay", "staging_lanes"):
        if not _is_int(lay[k]):
            raise ValueError(f"layout.{k}: must be an integer")
    lo = {"n_aisles": (4, 40), "bays_per_side": (8, 60), "n_blocks": (1, 3),
          "n_pack_stations": (1, 8), "n_docks": (1, 6), "bins_per_bay": (1, 60),
          "staging_lanes": (1, 6)}
    for k, (a, b) in lo.items():
        if not a <= lay[k] <= b:
            raise ValueError(f"layout.{k}: must be within {a}..{b} (got {lay[k]})")
    for k, (a, b) in (("bay_width", (0.8, 3.0)), ("aisle_pitch", (2.0, 6.0)),
                      ("cross_aisle_width", (1.5, 5.0)), ("shelf_depth_m", (0, 3))):
        v = lay[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"layout.{k}: must be within {a}..{b} (got {v!r})")
        if not a <= float(v) <= b:
            raise ValueError(f"layout.{k}: must be within {a}..{b} (got {v})")
    if not isinstance(lay["narrow"], bool):
        raise ValueError("layout.narrow: must be true or false")
    if lay["flow"] not in ("U", "I"):
        raise ValueError(f"layout.flow: must be U|I (got {lay['flow']!r})")
    if lay["depot"] not in ("left", "center", "right"):
        raise ValueError(f"layout.depot: must be left|center|right (got {lay['depot']!r})")
    if lay["station_place"] not in ("depot", "spread"):
        raise ValueError(f"layout.station_place: must be depot|spread (got {lay['station_place']!r})")
    _check_positions(lay)
    # storage
    st = out.get("storage")
    if not isinstance(st, dict) or sorted(st) != ["skus_per_bin"]:
        if not isinstance(st, dict) or set(st) != {"skus_per_bin"}:
            raise ValueError("storage: must hold only skus_per_bin")
    if not _is_int(st["skus_per_bin"]) or not 1 <= st["skus_per_bin"] <= 4:
        raise ValueError(f"storage.skus_per_bin: must be within 1..4 (got {st.get('skus_per_bin')})")
    # people
    ppl = out.get("people")
    if not isinstance(ppl, list) or not 1 <= len(ppl) <= 10:
        raise ValueError("people: must hold 1..10 people")
    names = []
    for i, p in enumerate(ppl):
        if not isinstance(p, dict):
            raise ValueError(f"people[{i}]: must be an object")
        unk = sorted(k for k in p if k not in ("name", "role", "tenure_days", "rate",
                                               "temp", "only_on"))
        if unk:
            raise ValueError(f"people[{i}]: unknown keys {unk}")
        nm = p.get("name")
        if not isinstance(nm, str) or not nm or len(nm) > 24:
            raise ValueError(f"people[{i}].name: must be 1..24 characters")
        if nm in names:
            raise ValueError(f"people[{i}].name: duplicate {nm!r}")
        names.append(nm)
        if p.get("role") not in ("picker", "packer"):
            raise ValueError(f"people[{i}].role: must be picker|packer")
        td = p.get("tenure_days")
        if not _is_int(td) or not 1 <= td <= 20000:
            raise ValueError(f"people[{i}].tenure_days: must be within 1..20000 (got {td})")
        r = p.get("rate")
        if isinstance(r, bool) or not isinstance(r, (int, float)) or not 0.5 <= float(r) <= 3.0:
            raise ValueError(f"people[{i}].rate: must be within 0.5..3.0 (got {r})")
        if not isinstance(p.get("temp"), bool):
            raise ValueError(f"people[{i}].temp: must be true or false")
        oo = p.get("only_on")
        if oo is not None:
            if not isinstance(oo, list) or not oo or any(t not in DAY_TYPES for t in oo):
                raise ValueError(f"people[{i}].only_on: must be null or a list of day types")
    # carts
    carts = out.get("carts")
    if not isinstance(carts, dict) or set(carts) != {"order_slots", "unit_capacity"}:
        raise ValueError("carts: must hold order_slots and unit_capacity")
    if not _is_int(carts["order_slots"]) or not 1 <= carts["order_slots"] <= 12:
        raise ValueError(f"carts.order_slots: must be within 1..12 (got {carts.get('order_slots')})")
    if not _is_int(carts["unit_capacity"]) or not 1 <= carts["unit_capacity"] <= 999:
        raise ValueError(f"carts.unit_capacity: must be within 1..999 (got {carts.get('unit_capacity')})")
    # shift (before carriers: need end+overtime)
    sh = out.get("shift")
    if not isinstance(sh, dict):
        raise ValueError("shift: must be an object")
    if set(sh) - {"start", "end", "overtime_min", "break_stagger_min", "breaks"}:
        raise ValueError(f"shift: unknown keys {sorted(set(sh) - {'start', 'end', 'overtime_min', 'break_stagger_min', 'breaks'})}")
    t0, t1 = _clock(sh.get("start", "")), _clock(sh.get("end", ""))
    if not 4 * 60 <= t1 - t0 <= 12 * 60:
        raise ValueError(f"shift: must be 4..12 h (got {(t1 - t0) / 60} h)")
    if not _is_int(sh.get("overtime_min", 0)) or not 0 <= sh["overtime_min"] <= 240:
        raise ValueError(f"shift.overtime_min: must be within 0..240 (got {sh.get('overtime_min')})")
    if not _is_int(sh.get("break_stagger_min", 0)) or not 0 <= sh["break_stagger_min"] <= 60:
        raise ValueError(f"shift.break_stagger_min: must be within 0..60 (got {sh.get('break_stagger_min')})")
    brs = sh.get("breaks", [])
    if not isinstance(brs, list) or len(brs) > 4:
        raise ValueError("shift.breaks: must hold at most 4 breaks")
    for i, br in enumerate(brs):
        if set(br) - {"at", "min", "paid"}:
            raise ValueError(f"shift.breaks[{i}]: unknown keys")
        ta = _clock(br.get("at", ""))
        if not t0 <= ta <= t1:
            raise ValueError(f"shift.breaks[{i}].at: must be inside the shift")
        if not _is_int(br.get("min", 0)) or not 5 <= br["min"] <= 60:
            raise ValueError(f"shift.breaks[{i}].min: must be within 5..60 (got {br.get('min')})")
        if not isinstance(br.get("paid"), bool):
            raise ValueError(f"shift.breaks[{i}].paid: must be true or false")
    # carriers
    cars = out.get("carriers")
    if not isinstance(cars, list) or not 1 <= len(cars) <= 4:
        raise ValueError("carriers: must hold 1..4 carriers")
    cnames = []
    for i, c in enumerate(cars):
        if set(c) - {"name", "arrive", "pickup", "cutoff", "share"}:
            raise ValueError(f"carriers[{i}]: unknown keys")
        if not isinstance(c.get("name"), str) or not c["name"]:
            raise ValueError(f"carriers[{i}].name: must be a non-empty string")
        if c["name"] in cnames:
            raise ValueError(f"carriers[{i}].name: duplicate {c['name']!r}")
        cnames.append(c["name"])
        pk, co = _clock(c.get("pickup", "")), _clock(c.get("cutoff", ""))
        if not (co <= pk <= t1 + sh["overtime_min"]):
            raise ValueError(f"carriers[{i}]: cutoff <= pickup <= shift end + overtime")
        if c.get("arrive") is not None and _clock(c["arrive"]) > pk:
            raise ValueError(f"carriers[{i}].arrive: must be <= pickup")
        s = c.get("share")
        if isinstance(s, bool) or not isinstance(s, (int, float)) or not 0 <= float(s) <= 1:
            raise ValueError(f"carriers[{i}].share: must be within 0..1 (got {s})")
    if abs(sum(float(c["share"]) for c in cars) - 1.0) > 1e-6:
        raise ValueError("carriers: shares must sum to 1")
    # handling
    hd = out.get("handling")
    if not isinstance(hd, dict):
        raise ValueError("handling: must be an object")
    _hb = {"walk_m_per_s": (0.5, 2.0), "shelf_line_s": (2, 120), "pick_unit_s": (0, 30),
           "search_share": (0, 0.9), "setup_s": (0, 600), "drop_s": (0, 600),
           "sort_s_per_order": (0, 120), "pack_base_s": (0, 600),
           "pack_line_s": (0, 600), "pack_unit_s": (0, 600), "to_staging_s": (0, 1200)}
    if sorted(hd) != sorted(_hb):
        raise ValueError(f"handling: unknown keys {sorted(set(hd) - set(_hb))}")
    for k, (a, b) in _hb.items():
        v = hd[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"handling.{k}: must be within {a}..{b} (got {v!r})")
        if not a <= float(v) <= b:
            raise ValueError(f"handling.{k}: must be within {a}..{b} (got {v})")
    # money
    mo = out.get("money")
    if not isinstance(mo, dict):
        raise ValueError("money: must be an object")
    if set(mo) - {"currency", "wage_per_hour", "overtime_mult", "days_per_week",
                  "weeks_per_year", "day_mix"}:
        raise ValueError("money: unknown keys")
    if not isinstance(mo.get("currency"), str) or len(mo["currency"]) > 3:
        raise ValueError("money.currency: must be at most 3 characters")
    w = mo.get("wage_per_hour")
    if w is not None and (isinstance(w, bool) or not isinstance(w, (int, float))
                          or not 0 <= float(w) <= 500):
        raise ValueError(f"money.wage_per_hour: must be within 0..500 (got {w})")
    if not 1 <= float(mo.get("overtime_mult", 0)) <= 3:
        raise ValueError(f"money.overtime_mult: must be within 1..3 (got {mo.get('overtime_mult')})")
    if not _is_int(mo.get("days_per_week", 0)) or not 1 <= mo["days_per_week"] <= 7:
        raise ValueError(f"money.days_per_week: must be within 1..7 (got {mo.get('days_per_week')})")
    if not _is_int(mo.get("weeks_per_year", 0)) or not 1 <= mo["weeks_per_year"] <= 52:
        raise ValueError(f"money.weeks_per_year: must be within 1..52 (got {mo.get('weeks_per_year')})")
    dm = mo.get("day_mix")
    if not isinstance(dm, dict) or sorted(dm) != sorted(DAY_TYPES):
        raise ValueError("money.day_mix: must hold the 4 day types")
    for k in DAY_TYPES:
        if not isinstance(dm[k], (int, float)) or isinstance(dm[k], bool) or dm[k] < 0:
            raise ValueError(f"money.day_mix.{k}: must be >= 0")
    if abs(sum(float(dm[k]) for k in DAY_TYPES) - 1.0) > 1e-6:
        raise ValueError("money.day_mix: must sum to 1")
    # day
    dy = out.get("day")
    if not isinstance(dy, dict) or set(dy) != {"ref", "absent"}:
        raise ValueError("day: must hold ref and absent")
    try:
        from opsr.dc.demand import parse_day_ref as _pdr  # type: ignore
        _pdr(str(dy["ref"]))
    except ImportError:
        _fallback_day_ref(str(dy["ref"]))
    if not isinstance(dy["absent"], list) or any(n not in names for n in dy["absent"]):
        raise ValueError("day.absent: names must exist")
    # coverage: every day type keeps a picker and a packer
    for dt in DAY_TYPES:
        ok_pick = any(p["role"] == "picker" and (p["only_on"] is None or dt in p["only_on"])
                      and p["name"] not in dy["absent"] for p in ppl)
        ok_pack = any(p["role"] == "packer" and (p["only_on"] is None or dt in p["only_on"])
                      and p["name"] not in dy["absent"] for p in ppl)
        if not (ok_pick and ok_pack):
            raise ValueError(f"people: day type {dt} needs a picker and a packer present")
    # orders + rules + policy
    out["orders"] = _check_orders(out.get("orders"))
    out["rules"] = _check_rules(out.get("rules"), floor=out)
    if out.get("policy") not in ("rules", "fifo", "wave", "template"):
        raise ValueError(f"policy: must be rules|fifo|wave|template (got {out.get('policy')!r})")
    if "preset" in out and out["preset"] not in (None,) + PRESET_IDS:
        raise ValueError(f"preset: must be one of A|B|C|D (got {out.get('preset')!r})")
    if "title" in out and not isinstance(out["title"], dict):
        raise ValueError("title: must be an object")
    return out


def _fallback_day_ref(ref: str) -> dict:
    if ":" not in ref:
        raise ValueError(f"day.ref: bad DayRef {ref!r}")
    typ, tail = ref.split(":", 1)
    if typ not in DAY_TYPES:
        raise ValueError(f"day.ref: unknown day type {typ!r}")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", tail):
        return {"type": typ, "seed": None, "date": tail}
    try:
        seed = int(tail)
    except ValueError:
        raise ValueError(f"day.ref: bad DayRef {ref!r}")
    if seed < 0:
        raise ValueError(f"day.ref: bad DayRef {ref!r}")
    return {"type": typ, "seed": seed, "date": None}


def apply_floor_patch(cfg: dict, patch: dict) -> dict:
    """Merge a patch onto a config (rule objects replaced whole); validate."""
    if not isinstance(patch, dict):
        raise ValueError("patch: must be an object")
    merged = copy.deepcopy(cfg)
    for key, value in patch.items():
        if (isinstance(value, dict) and isinstance(merged.get(key), dict)
                and key != "rules"):
            sub = dict(merged[key])
            for sk, sv in value.items():
                sub[sk] = copy.deepcopy(sv)
            merged[key] = sub
        elif key == "rules" and isinstance(value, dict):
            sub = dict(merged.get("rules", {}))
            for rk, rv in value.items():
                node = copy.deepcopy(rv)
                if isinstance(node, dict):
                    node.setdefault("from", "owner")
                    node.setdefault("confirmed", False)
                sub[rk] = node
            merged[key] = sub
        else:
            merged[key] = copy.deepcopy(value)
    return validate_floor_config(merged)


def _canon(cfg: dict) -> str:
    return json.dumps(cfg, sort_keys=True, separators=(",", ":"))


def floor_hash(cfg: dict) -> str:
    """sha256 of the canonical normalized config."""
    import hashlib as _hl

    return _hl.sha256(_canon(validate_floor_config(cfg)).encode("utf-8")).hexdigest()


def model_hash(cfg: dict) -> str:
    """floor_hash ignoring title, preset, money, day and rule from/confirmed."""
    norm = validate_floor_config(cfg)
    slim = copy.deepcopy(norm)
    slim.pop("title", None)
    slim.pop("preset", None)
    slim.pop("money", None)
    slim.pop("day", None)
    for rk, node in list(slim.get("rules", {}).items()):
        if isinstance(node, dict):
            node.pop("from", None)
            node.pop("confirmed", None)
    return hashlib.sha256(_canon(slim).encode("utf-8")).hexdigest()


def floor_to_spec(cfg: dict) -> dict:
    """Translate a FloorConfig into a DCScenarioSpec dict."""
    norm = validate_floor_config(cfg)
    from opsr.dc.layout import FLOOR_LAYOUTS, custom_layout_name_v2

    lay = norm["layout"]
    name = None
    for pname, spec in FLOOR_LAYOUTS.items():
        if any(k in lay for k in POSITION_KEYS):
            break
        if all(getattr(spec, k) == lay[k] for k in
               ("n_aisles", "bays_per_side", "n_blocks", "bay_width", "aisle_pitch",
                "cross_aisle_width", "narrow", "flow", "depot", "n_pack_stations",
                "n_docks", "bins_per_bay", "shelf_depth_m", "staging_lanes",
                "station_place")):
            name = pname
            break
    layout = name if name is not None else custom_layout_name_v2(dict(lay))
    floor = copy.deepcopy(norm)
    floor.pop("schema", None)
    seed = 0
    try:
        from opsr.dc.demand import parse_day_ref as _pdr  # type: ignore
        parsed = _pdr(str(norm["day"]["ref"]))
        seed = int(parsed.get("seed") or 0)
    except Exception:
        seed = 0
    return {"family": "normal", "seed": seed, "layout": layout,
            "overrides": {"floor": floor}}


def floor_geometry(cfg: dict, with_items: bool = True) -> dict:
    """Drawing geometry for a floor (anim layout shape + bins/staging/door)."""
    norm = validate_floor_config(cfg)
    from opsr.dc.anim import _layout_geometry  # type: ignore
    from opsr.dc.layout import build_layout

    geom = _layout_geometry(floor_to_spec(norm)["layout"])
    lay = build_layout(floor_to_spec(norm)["layout"])
    geom["bins"] = [[b.id, lay.slot_by_id[b.slot].id
                     if hasattr(lay.slot_by_id.get(b.slot, b.slot), "id") else b.slot,
                     int(b.k)] for b in lay.bins]
    geom["bins_per_bay"] = int(lay.spec.bins_per_bay)
    geom["depot_side"] = str(lay.spec.depot)
    geom["shelf_depth_m"] = float(lay.spec.shelf_depth_m)
    geom["staging"] = [[int(d), round(float(x), 2), round(float(y), 2)]
                       for d, x, y in lay.staging]
    geom["door"] = [round(float(lay.door[0]), 2), round(float(lay.door[1]), 2)]
    geom["pack"] = [round(float(lay.depot[0]), 2), round(float(lay.depot[1]), 2)]
    geom["door_wall"] = "back" if float(lay.door[1]) > float(lay.cross_y[0]) + 1e-6 else "front"
    if with_items:
        try:
            from opsr.dc.floor import compile_placement  # type: ignore
            placement, catalog, _l = compile_placement(norm)
            items = catalog.get("items", [])
            geom["items"] = [[str(it.get("code")), str(it.get("name")),
                              str(it.get("family", "OTHER")), int(it.get("sku", i))]
                             for i, it in enumerate(items)]
            idx = lay.bin_index
            geom["bin_skus"] = [list(placement["bin_skus"].get(b.id, []))
                                for b in lay.bins]
        except ImportError:
            pass
    return geom


def simulate_floor(cfg: dict, *, label: str | None = None,
                   knob: dict | None = None) -> dict:
    """Validate, build, run and pack a one-day payload plus runner extras."""
    norm = validate_floor_config(cfg)
    if knob:
        for k, v in knob.items():
            if v is None:
                continue
            if k == "shelf_s_per_line":
                norm["handling"]["shelf_line_s"] = float(v)
            elif k == "setup_s":
                norm["handling"]["setup_s"] = float(v)
            elif k == "walk_m_per_s":
                norm["handling"]["walk_m_per_s"] = float(v)
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario

    spec = DCScenarioSpec.from_dict(floor_to_spec(norm))
    scenario = make_dc_scenario(spec)
    policy = norm.get("policy", "rules")
    decide = None
    if policy == "rules":
        try:
            from opsr.work.prepare import prepare_run as _pr  # type: ignore
            _prep = _pr(scenario, norm["rules"], norm)
            scenario = _prep["scenario"]
            decide = _prep["decide"]
        except ImportError:
            policy = "template"
    if decide is None:
        from opsr.lab.config import resolve_policy as _rp
        from opsr.policy.sandbox import load_policy as _lp
        src, _lbl = _rp(policy if policy != "rules" else "template", {})
        decide = _lp(src)
    from opsr.dc.anim import build_dc_payload
    from opsr.dc.engine import simulate_dc

    trace = simulate_dc(scenario, decide, record_trace=True,
                        policy_label=label or "Your way")
    trace_doc = trace.get("trace", trace) if isinstance(trace, dict) else trace
    payload = build_dc_payload(trace_doc, label or "Your way")
    try:
        payload["metrics"] = dict(trace.get("metrics", {}))
    except Exception:
        pass
    try:
        payload["violation_reasons"] = list(trace.get("violation_reasons", []))
    except Exception:
        pass
    eff = scenario.config.get("eff", {})
    payload["timing"] = {k: eff[k] for k in
                         ("walk_m_per_min", "pick_line_min", "pick_unit_min",
                          "tour_setup_min", "drop_min", "sort_min_per_order",
                          "search_share", "load_cutoff_min") if k in eff}
    try:
        from opsr.dc.demand import parse_day_ref as _pdr  # type: ignore
        parsed = _pdr(str(norm["day"]["ref"]))
        payload["day"] = {"ref": str(norm["day"]["ref"]), "type": parsed["type"],
                          "seed": parsed.get("seed"), "date": parsed.get("date")}
    except Exception:
        payload["day"] = {"ref": str(norm["day"]["ref"])}
    payload["floor_hash"] = floor_hash(norm)
    payload["model_hash"] = model_hash(norm)
    return payload


def simulate_day(cfg: dict, ref: str, knob: dict | None = None) -> dict:
    """simulate_floor with day.ref replaced."""
    norm = copy.deepcopy(cfg)
    norm["day"] = dict(norm.get("day", {}))
    norm["day"]["ref"] = ref
    return simulate_floor(norm, knob=knob)


def route_presets(req) -> tuple[int, dict]:
    """GET /api/v4/floor/presets."""
    return 200, floor_presets()


def route_geometry(req) -> tuple[int, dict]:
    """POST /api/v4/floor/geometry with {"config": cfg}."""
    body = getattr(req, "json", None) or {}
    if not isinstance(body, dict) or "config" not in body:
        raise ValueError("config: must hold a FloorConfig")
    return 200, floor_geometry(body["config"])

