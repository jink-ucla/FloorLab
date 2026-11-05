"""Number, clock and slot formatting (SPEC §1.14).

Only Python number formatter for FloorLab v4. Rounds half away from zero;
never uses ``round()``. Negative values use U+2212.
"""
from __future__ import annotations

import math
from typing import Any

MINUS = "\u2212"


def round_half_away(x: float, ndigits: int = 0) -> float:
    """Round half away from zero."""
    f = float(x)
    if not math.isfinite(f):
        return f
    mult = 10.0 ** ndigits
    scaled = f * mult
    if scaled >= 0:
        out = math.floor(scaled + 0.5) / mult
    else:
        out = math.ceil(scaled - 0.5) / mult
    # Avoid negative zero.
    if out == 0:
        out = 0.0
    return out


def _sign_prefix(value: float) -> str:
    if float(value) < 0:
        return MINUS
    return ""


def _group_int(n: int) -> str:
    neg = n < 0
    s = str(abs(n))
    parts = []
    while len(s) > 3:
        parts.append(s[-3:])
        s = s[:-3]
    parts.append(s)
    out = ",".join(reversed(parts))
    if neg:
        out = MINUS + out
    return out


def fmt_number(value: Any, unit: str, lang: str = "en", currency: str = "$") -> str:
    """Format a value for display. See §1.14 table."""
    _ = lang
    f = float(value)
    neg = f < 0
    a = abs(f)
    if unit == "count" or unit in ("trips", "orders", "items", "workers",
                                   "lines", "slots", "bays"):
        return _group_int(int(round_half_away(f, 0)))
    if unit in ("km", "h", "m_s"):
        v = round_half_away(f, 1)
        s = f"{abs(v):.1f}"
        return (_sign_prefix(f) + s) if v != 0 else "0.0"
    if unit == "h_week":
        return _group_int(int(round_half_away(f, 0)))
    if unit in ("m", "min"):
        return _group_int(int(round_half_away(f, 0)))
    if unit == "s":
        if a < 10:
            v = round_half_away(f, 1)
            s = f"{abs(v):.1f}"
            return (_sign_prefix(f) + s) if v != 0 else "0.0"
        return _group_int(int(round_half_away(f, 0)))
    if unit == "pct":
        pct = int(round_half_away(f * 100.0, 0))
        # pct already carries sign via f; recompute prefix.
        return _sign_prefix(f) + f"{abs(pct)}%"
    if unit == "money":
        if a < 100:
            if a == int(a):
                return _sign_prefix(f) + f"{currency}{int(a)}"
            v = round_half_away(f, 2)
            av = abs(v)
            if av == int(av):
                return _sign_prefix(f) + f"{currency}{int(av)}"
            return _sign_prefix(f) + f"{currency}{av:.2f}"
        if a < 10000:
            v = int(round_half_away(f / 10.0, 0)) * 10
            av = abs(v)
            return _sign_prefix(f) + f"{currency}{_group_int(av) if False else format(av, ',d')}"
        v = int(round_half_away(f / 100.0, 0)) * 100
        av = abs(v)
        return _sign_prefix(f) + f"{currency}{format(av, ',d')}"
    if unit == "clock":
        return fmt_clock(f)
    raise ValueError(f"unknown unit: {unit!r}")


def fmt_clock(min_after_midnight: Any) -> str:
    """Minutes after midnight -> '4 pm' / '4:30 pm'."""
    total = int(round_half_away(float(min_after_midnight), 0))
    total %= 24 * 60
    h24 = total // 60
    mm = total % 60
    suffix = "am" if h24 < 12 else "pm"
    h12 = h24 % 12
    if h12 == 0:
        h12 = 12
    if mm == 0:
        return f"{h12} {suffix}"
    return f"{h12}:{mm:02d} {suffix}"


def fmt_clock_running(min_after_midnight: Any) -> str:
    """Minutes after midnight -> '7:05 am' (always with minutes)."""
    total = int(round_half_away(float(min_after_midnight), 0))
    total %= 24 * 60
    h24 = total // 60
    mm = total % 60
    suffix = "am" if h24 < 12 else "pm"
    h12 = h24 % 12
    if h12 == 0:
        h12 = 12
    return f"{h12}:{mm:02d} {suffix}"


def _slot_val(slot: Any, default: Any = 0) -> Any:
    """Value payload per SPEC §1.11 (``v``), with ``value`` as an alias."""
    if isinstance(slot, dict):
        if "v" in slot:
            return slot["v"]
        if "value" in slot:
            return slot["value"]
    return default


def fmt_slot(slot: Any) -> str:
    """Render a Muse slot dict to text.

    Per SPEC §1.11 a slot is ``{"v": number|str|[lo,hi], "unit": ...}``
    (``kind`` accepted as a ``unit`` alias). ``value`` is kept as an
    accepted alias for ``v`` so existing callers keep working.
    """
    if isinstance(slot, str):
        return slot
    if not isinstance(slot, dict):
        return str(slot)
    kind = str(slot.get("kind", slot.get("unit", "text")))
    if kind == "text":
        if "v" in slot:
            return str(slot["v"])
        return str(slot.get("value", slot.get("text", "")))
    if kind in ("h", "hour", "hours"):
        return f"{fmt_number(_slot_val(slot, 0), 'h')} h"
    if kind in ("km",):
        return f"{fmt_number(_slot_val(slot, 0), 'km')} km"
    if kind in ("m", "metre", "metres", "meter"):
        return f"{fmt_number(_slot_val(slot, 0), 'm')} m"
    if kind in ("min", "mins", "minute"):
        return f"{fmt_number(_slot_val(slot, 0), 'min')} min"
    if kind == "h_week":
        if "lo" in slot or "hi" in slot:
            lo = slot.get("lo", slot.get("hi", _slot_val(slot, 0)))
            hi = slot.get("hi", lo)
        else:
            v = _slot_val(slot, 0)
            if isinstance(v, (list, tuple)):
                lo, hi = (v[0], v[1]) if len(v) >= 2 else (v[0], v[0])
            else:
                lo, hi = v, v
        if isinstance(lo, (list, tuple)) and hi is lo:
            lo, hi = lo[0], lo[1]
        lo_s = fmt_number(lo, "h_week")
        hi_s = fmt_number(hi, "h_week")
        if str(lo_s) == str(hi_s):
            return f"{lo_s} h a week"
        return f"{lo_s}-{hi_s} h a week"
    if kind == "late_delta":
        v = int(round_half_away(float(_slot_val(slot, 0)), 0))
        if v == 0:
            return "no change"
        if v < 0:
            return f"{abs(v)} fewer"
        return f"{v} more"
    if kind in ("pct", "percent"):
        return fmt_number(_slot_val(slot, 0), "pct")
    if kind in ("money", "usd"):
        return fmt_number(_slot_val(slot, 0), "money",
                           currency=str(slot.get("currency", "$")))
    if kind in ("clock",):
        return fmt_clock(_slot_val(slot, 0))
    if ("v" in slot or "value" in slot) and "unit" in slot:
        try:
            return fmt_number(_slot_val(slot), str(slot["unit"]))
        except ValueError:
            pass
    if "v" in slot:
        return str(slot["v"])
    if "value" in slot:
        return str(slot["value"])
    return str(slot)
