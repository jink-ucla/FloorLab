"""Sentence templates and day labels (SPEC §1.14)."""
from __future__ import annotations

import re
from typing import Any

TEMPLATES = {"en": {
    "late": "Late orders: {cur} → {new} a day",
    "picker_hours": "Picker-hours: {cur} h → {new} h a day",
    "lead_p90": "90% of orders ready within {cur} min → {new} min",
    "walk_per_picker": "walking: {cur} h → {new} h per picker per day",
    "km": "−{km} km",
    "trips": "trips today: {cur} vs {new}",
    "overtime": "Overtime: {cur} h → {new} h a day",
    "aisle_wait": "Waiting in aisles: {cur} min → {new} min a day",
    "idle_charged": "Idle while orders waited: {cur} min → {new} min",
    "worker_km": "{name} · {km} km",
    "range_share": "{name} walks mostly in {pct} of the floor",
    "avg_share": "average area per picker: {cur} → {new}",
    "top_items": "{items} of items = {lines} of picks",
    "on_truck": "on the truck: {on} of {due} orders · same crew",
    "same_order": "{a} m → {b} m",
    "sensitivity": "If walking takes less of the day than we assumed, the saving shrinks to {h} h a week.",
    "money_hours": "{lo}-{hi} picker-hours a week (typical weeks)",
    "money_usd": "worth {lo}-{hi} a week at your wage",
    "not_cash": "This is time freed, not cash. It saves money only when you cut overtime, temp hours or shifts.",
    "not_priced_late": "late orders avoided: {n} a week · not priced",
    "model_only": "in the model (you don't track this; check it)",
    "range": " ({lo} to {hi} {unit} over {n} days)",
    "one_day": "one day only",
}}

_DIGIT = re.compile(r"[0-9]")

ORDER = ("late", "picker_hours", "lead_p90", "walk_per_picker", "km",
         "trips", "overtime", "aisle_wait", "idle_charged")


def digits_free(text: str) -> bool:
    """True when the text carries no digits (Muse-word rule)."""
    return _DIGIT.search(str(text)) is None


def render(sid: str, slots: dict | None = None, lang: str = "en") -> str:
    """Render template ``sid`` with ``slots`` (ko falls back to English)."""
    table = TEMPLATES.get(lang, TEMPLATES["en"])
    if sid not in table:
        table = TEMPLATES["en"]
    text = table.get(sid, sid)
    slots = dict(slots or {})
    try:
        return text.format(**slots)
    except (KeyError, IndexError):
        return text


def compare_sentences(cur: dict, new: dict, ranges: dict | None = None) -> list:
    """Build the nine comparison sentences in fixed order."""
    _ = ranges
    out = []
    out.append({"id": "late", "slots": {"cur": cur.get("late_orders", 0),
                                        "new": new.get("late_orders", 0)},
                "text": render("late", {"cur": cur.get("late_orders", 0),
                                        "new": new.get("late_orders", 0)})})
    out.append({"id": "picker_hours",
                "slots": {"cur": cur.get("picker_hours", 0),
                          "new": new.get("picker_hours", 0)},
                "text": render("picker_hours",
                               {"cur": cur.get("picker_hours", 0),
                                "new": new.get("picker_hours", 0)})})
    out.append({"id": "lead_p90",
                "slots": {"cur": cur.get("lead_p90_min", 0),
                          "new": new.get("lead_p90_min", 0)},
                "text": render("lead_p90",
                               {"cur": cur.get("lead_p90_min", 0),
                                "new": new.get("lead_p90_min", 0)})})
    out.append({"id": "walk_per_picker",
                "slots": {"cur": cur.get("walk_h_per_picker", 0),
                          "new": new.get("walk_h_per_picker", 0)},
                "text": render("walk_per_picker",
                               {"cur": cur.get("walk_h_per_picker", 0),
                                "new": new.get("walk_h_per_picker", 0)})})
    out.append({"id": "km",
                "slots": {"km": cur.get("walking_km", 0)},
                "text": render("km", {"km": cur.get("walking_km", 0)})})
    out.append({"id": "trips",
                "slots": {"cur": cur.get("trips", 0),
                          "new": new.get("trips", 0)},
                "text": render("trips", {"cur": cur.get("trips", 0),
                                         "new": new.get("trips", 0)})})
    out.append({"id": "overtime",
                "slots": {"cur": cur.get("overtime_hours", 0),
                          "new": new.get("overtime_hours", 0)},
                "text": render("overtime",
                               {"cur": cur.get("overtime_hours", 0),
                                "new": new.get("overtime_hours", 0)})})
    out.append({"id": "aisle_wait",
                "slots": {"cur": cur.get("wait_hours", 0),
                          "new": new.get("wait_hours", 0)},
                "text": render("aisle_wait",
                               {"cur": cur.get("wait_hours", 0),
                                "new": new.get("wait_hours", 0)})})
    out.append({"id": "idle_charged",
                "slots": {"cur": cur.get("idle_charged_hours", 0),
                          "new": new.get("idle_charged_hours", 0)},
                "text": render("idle_charged",
                               {"cur": cur.get("idle_charged_hours", 0),
                                "new": new.get("idle_charged_hours", 0)})})
    return out


def day_type_label(type: str, source: str, peak_factor: float = 1.0) -> str:
    """Human label for a day type and source family (§1.14)."""
    t = str(type)
    src = str(source)
    if t == "march":
        return "Normal day (March)" if src == "uci_sam" else "Normal day"
    if t == "november":
        if src == "uci_sam":
            return "Peak day (November)"
        peak = float(peak_factor)
        shown = int(peak) if peak == int(peak) else round(peak, 1)
        # Avoid round(); format one decimal then strip.
        if isinstance(shown, float):
            s = f"{shown:.1f}".rstrip("0").rstrip(".")
        else:
            s = str(shown)
        return f"Busy day (×{s})"
    if t == "off_sick":
        return "Someone off sick"
    if t == "monday_backlog":
        return "Monday backlog"
    return str(type)
