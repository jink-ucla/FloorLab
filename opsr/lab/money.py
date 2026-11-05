"""Weekly hours and Money (run AN2, SPEC sections 1.10 and 4.11)."""
from __future__ import annotations


def _quantile(values: list, p: float) -> float:
    try:
        from opsr.lab.score import quantile as _q
        return float(_q(list(values), float(p)))
    except Exception:
        vals = sorted(float(v) for v in (values or []))
        if not vals:
            return 0.0
        if len(vals) == 1:
            return float(vals[0])
        import math
        pos = float(p) * (len(vals) - 1)
        lo = int(math.floor(pos))
        hi = int(math.ceil(pos))
        if lo == hi:
            return float(vals[lo])
        return float(vals[lo] + (vals[hi] - vals[lo]) * (pos - lo))


def _R(point: float, low: float, high: float) -> dict:
    return {"point": float(point), "low": float(low), "high": float(high)}


def weekly_hours(savings_by_type: dict, calendar: dict) -> dict:
    """Point = days_per_week * sum(mix * median); low/high use q25/q75."""
    cal = calendar or {}
    dpw = int(cal.get("days_per_week", 5))
    mix = cal.get("day_mix", None) or {}
    if not mix:
        mix = {"march": 0.67, "november": 0.08, "off_sick": 0.05,
               "monday_backlog": 0.2}
    point = low = high = 0.0
    for dtype, weight in mix.items():
        vals = list((savings_by_type or {}).get(dtype, []) or [])
        if not vals:
            continue
        med = _quantile(vals, 0.5)
        q25 = _quantile(vals, 0.25)
        q75 = _quantile(vals, 0.75)
        point += float(weight) * med
        low += float(weight) * q25
        high += float(weight) * q75
    return {"point": float(point * dpw), "low": float(low * dpw),
            "high": float(high * dpw)}


def one_off_hours(items_moved: int, people: int, changed_rules: int) -> float:
    """0.05 h per moved item + 1 h per person per changed rule."""
    return float(0.05 * float(items_moved or 0)
                 + 1.0 * float(people or 0) * float(changed_rules or 0))


def _scale(rng: dict, factor: float) -> dict:
    return {"point": float(rng["point"] * factor),
            "low": float(rng["low"] * factor),
            "high": float(rng["high"] * factor)}


def money(hours_week: dict, wage=None, one_off_h: float = 0.0,
          weeks_per_year: int = 50, counts: dict | None = None) -> dict:
    """Price weekly freed hours at the owner's wage (never cash saved)."""
    hw = {"point": float((hours_week or {}).get("point", 0.0)),
          "low": float((hours_week or {}).get("low", 0.0)),
          "high": float((hours_week or {}).get("high", 0.0))}
    wyp = int(weeks_per_year or 50)
    year = _scale(hw, float(wyp))
    one = float(one_off_h or 0.0)
    net = {"point": year["point"] - one, "low": year["low"] - one,
           "high": year["high"] - one}
    try:
        w = None if wage is None else float(wage)
    except (TypeError, ValueError):
        w = None
    if w is None:
        usd_w = usd_y = one_usd = net_usd = pay = None
    else:
        usd_w = _scale(hw, w)
        usd_y = _scale(year, 1.0)  # placeholder replaced below
        usd_y = {"point": year["point"] * w, "low": year["low"] * w,
                 "high": year["high"] * w}
        one_usd = one * w
        net_usd = {"point": net["point"] * w, "low": net["low"] * w,
                   "high": net["high"] * w}
        pay = _payback(one, hw)
    counts = counts or {}
    return {"hours_per_week": hw, "usd_per_week": usd_w,
            "hours_per_year": year, "usd_per_year": usd_y,
            "one_off_hours": float(one), "one_off_usd": one_usd,
            "net_year_one_hours": net, "net_year_one_usd": net_usd,
            "payback_weeks": pay,
            "not_priced": {
                "late_orders_avoided_per_week": counts.get(
                    "late_orders_avoided_per_week", 0.0),
                "overtime_h_avoided_per_week": counts.get(
                    "overtime_h_avoided_per_week", 0.0)}}


def _payback(one_off: float, hw: dict) -> dict | None:
    """Payback weeks from Money low/high (None when never pays back)."""
    if one_off <= 0:
        return {"point": 0.0, "low": 0.0, "high": 0.0}
    pt = hw.get("point", 0.0)
    lo = hw.get("low", 0.0)
    hi = hw.get("high", 0.0)
    if pt <= 0 and hi <= 0:
        return None
    def _div(a: float, b: float):
        if b <= 0:
            return None
        return float(a / b)
    p = _div(one_off, pt)
    l = _div(one_off, hi)
    h = _div(one_off, lo)
    if p is None and l is None and h is None:
        return None
    return {"point": p, "low": l, "high": h}
