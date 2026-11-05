"""Day scores, win rules and ranges (SPEC §1.9)."""
from __future__ import annotations

import math
from typing import Any

DAY_KEYS = ("day", "label", "n_orders_due", "on_truck", "late_orders",
            "picker_hours", "busy_picker_hours", "idle_charged_hours",
            "overtime_hours", "walk_hours", "search_hours", "pick_hours",
            "setup_hours", "wait_hours", "lead_p50_min", "lead_p90_min",
            "n_not_staged", "walking_km", "trips", "lines", "n_pickers",
            "walking_share", "lines_per_busy_hour", "lines_per_paid_hour",
            "finish_min", "avg_share", "left_behind", "order_m_median",
            "walk_h_per_picker", "cost_per_order", "n_workers",
            "hours_per_100_orders")

EPS = 1e-9


def quantile(values: list, p: float) -> float:
    """Linear quantile at p*(n-1) over sorted values."""
    vals = sorted(float(v) for v in values)
    if not vals:
        return 0.0
    if len(vals) == 1:
        return float(vals[0])
    pos = float(p) * (len(vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(vals[lo])
    frac = pos - lo
    return float(vals[lo] + (vals[hi] - vals[lo]) * frac)


def late_margin(n_orders_due: int) -> int:
    """Allowed late growth for never_worse (§1.10)."""
    n = int(n_orders_due)
    if n >= 1000:
        return 5
    if n >= 100:
        return 2
    return max(1, int(math.ceil(n * 0.01))) if n > 0 else 1


def _oid_row(orders: list) -> dict:
    m = {}
    for i, o in enumerate(orders):
        try:
            m[int(o[0])] = i
        except (TypeError, ValueError, IndexError):
            continue
    return m


def day_score(payload: dict, *, _tu: dict | None = None,
              _layers: dict | None = None) -> dict:
    """Score one simulated day. Empty days give zeros and never raise."""
    try:
        return _day_score(payload, _tu=_tu, _layers=_layers)
    except Exception:
        return {k: 0 for k in DAY_KEYS} | {"day": "", "label": ""}


def _day_score(payload: dict, *, _tu: dict | None = None,
               _layers: dict | None = None) -> dict:
    from opsr.lab import floormap as _fm
    from opsr.lab import timeuse as _tumod

    orders = list(payload.get("orders", []) or [])
    olife = list(payload.get("olife", []) or [])
    picks = list(payload.get("picks", []) or [])
    pick_lines = list(payload.get("pick_lines", []) or [])
    end_time = float(payload.get("end_time", payload.get("horizon", 570)))
    shift_end = float(payload.get("shift_end", 510.0))
    day_ref = ""
    day = payload.get("day", {})
    if isinstance(day, dict):
        day_ref = str(day.get("ref", day.get("label", "")))
    if not day_ref:
        day_ref = str(payload.get("scenario", ""))
    label = str(payload.get("label", day_ref))

    oid_to_row = _oid_row(orders)
    due_rows = []
    for i, o in enumerate(orders):
        try:
            due = int(o[3]) >= 0
        except (TypeError, ValueError, IndexError):
            due = True
        if due:
            due_rows.append(i)
    n_due = len(due_rows)
    if not orders and isinstance(payload.get("metrics"), dict):
        try:
            n_due = int(payload["metrics"].get("n_orders_due", 0))
        except (TypeError, ValueError):
            n_due = 0

    on_truck = 0
    n_late = 0
    n_unshipped = 0
    for i in due_rows:
        life = olife[i] if i < len(olife) else None
        if life is None or len(life) < 8:
            n_unshipped += 1
            continue
        try:
            truck = int(life[5])
            ontime = int(life[7])
        except (TypeError, ValueError):
            n_unshipped += 1
            continue
        if truck < 0:
            n_unshipped += 1
        elif ontime == 1:
            on_truck += 1
        else:
            n_late += 1
    late_orders = n_late + n_unshipped

    # Time use.
    tu = _tu if _tu is not None else _tumod.time_use(payload)
    charged = _tumod.charged_idle_min(payload, tu)
    walk = search = pick = setup = wait = 0.0
    over_min = 0.0
    paid_denom = 0.0
    n_pickers = 0
    for w in tu.get("workers", []):
        if not w.get("pick_capable"):
            continue
        n_pickers += 1
        bar = w.get("bar", {}) or {}
        ov = w.get("overtime", {}) or {}
        walk += bar.get("walk", 0.0) + ov.get("walk", 0.0)
        search += bar.get("search", 0.0) + ov.get("search", 0.0)
        pick += bar.get("pick", 0.0) + ov.get("pick", 0.0)
        setup += bar.get("setup", 0.0) + ov.get("setup", 0.0)
        wait += bar.get("wait", 0.0) + ov.get("wait", 0.0)
        over_min += sum(float(v) for v in ov.values())
        paid_denom += shift_end / 60.0 + sum(float(v) for v in ov.values()) / 60.0
    busy_min = walk + search + pick + setup + wait
    picker_hours = (busy_min + charged) / 60.0
    busy_picker_hours = busy_min / 60.0

    # Lead times for due orders.
    leads: list[float] = []
    n_not_staged = 0
    for i in due_rows:
        try:
            arr = max(float(orders[i][1]), 0.0)
        except (TypeError, ValueError, IndexError):
            arr = 0.0
        staged = -1.0
        if i < len(olife) and len(olife[i]) > 4:
            try:
                staged = float(olife[i][4])
            except (TypeError, ValueError):
                staged = -1.0
        if staged is None or staged < 0:
            leads.append(max(0.0, end_time - arr))
            n_not_staged += 1
        else:
            leads.append(max(0.0, staged - arr))
    p50 = quantile(leads, 0.5) if leads else 0.0
    p90 = quantile(leads, 0.9) if leads else 0.0

    walking_m = 0.0
    for p in picks:
        try:
            path = list(p[4])
        except (TypeError, IndexError):
            continue
        for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
            try:
                walking_m += math.hypot(float(x1) - float(x0),
                                        float(y1) - float(y0))
            except (TypeError, ValueError):
                continue
    walking_km = walking_m / 1000.0
    walking_share = (walk / busy_min) if busy_min > 0 else 0.0
    lines = len(pick_lines)
    if lines == 0 and isinstance(payload.get("metrics"), dict):
        try:
            lines = int(payload["metrics"].get("lines_picked", 0))
        except (TypeError, ValueError):
            lines = 0
    busy_h = busy_min / 60.0
    lines_busy = (lines / busy_h) if busy_h > 0 else 0.0
    lines_paid = (lines / paid_denom) if paid_denom > 0 else 0.0
    finish_min = 0.0
    for p in picks:
        try:
            finish_min = max(finish_min, float(p[2]))
        except (TypeError, ValueError, IndexError):
            continue
    try:
        layers = _layers if _layers is not None else _fm.floor_layers(payload)
        avg_share = float(layers.get("avg_share", 0.0))
    except Exception:
        avg_share = 0.0
    # Orders packed and on no truck when the day ends (the number Compare's
    # "Left behind" tile shows at the end of the day), never a count of missed
    # departures: an order that misses two trucks and then ships counts 0.
    # "End of the day" is where Compare's scrubber stops (views.end_min): twenty
    # minutes after the last truck leaves, or the horizon if that comes first.
    try:
        _last_dep = max(float(t.get("departs", 0.0)) for t in (payload.get("trucks") or []))
    except (TypeError, ValueError, AttributeError):
        _last_dep = 0.0
    day_end = min(_last_dep + 20.0, float(payload.get("horizon", 570)))
    left_behind = 0
    for i in range(min(len(olife), len(orders)) if orders else len(olife)):
        life = olife[i]
        try:
            staged = float(life[4])
            truck = int(life[5])
        except (TypeError, ValueError, IndexError):
            continue
        if 0 <= staged <= day_end and truck < 0:
            left_behind += 1
    left_behind = min(left_behind, max(n_due, len(orders)))
    # Median metres per order across tours.
    per_order_m: list[float] = []
    for p in picks:
        try:
            path = list(p[4])
            rows = list(p[3])
        except (TypeError, IndexError):
            continue
        m = 0.0
        for (t0, x0, y0), (t1, x1, y1) in zip(path, path[1:]):
            try:
                m += math.hypot(float(x1) - float(x0), float(y1) - float(y0))
            except (TypeError, ValueError):
                continue
        k = len(rows) if rows else 1
        per_order_m.append(m / max(1, k))
    order_m_med = float(sorted(per_order_m)[len(per_order_m) // 2]) \
        if per_order_m else 0.0
    walk_h_per_picker = (walk / 60.0 / n_pickers) if n_pickers else 0.0
    cost_per_order = _cost_per_order(payload, n_due)
    n_workers = sum(1 for w in (payload.get("workers", []) or [])
                    if isinstance(w, dict)
                    and w.get("role", "picker") in ("picker", "packer"))
    hours_100 = 100.0 * picker_hours / max(1, on_truck)
    return {"day": day_ref, "label": label, "n_orders_due": int(n_due),
            "on_truck": int(on_truck), "late_orders": int(late_orders),
            "picker_hours": float(picker_hours),
            "busy_picker_hours": float(busy_picker_hours),
            "idle_charged_hours": float(charged / 60.0),
            "overtime_hours": float(over_min / 60.0),
            "walk_hours": float(walk / 60.0),
            "search_hours": float(search / 60.0),
            "pick_hours": float(pick / 60.0),
            "setup_hours": float(setup / 60.0),
            "wait_hours": float(wait / 60.0),
            "lead_p50_min": float(p50), "lead_p90_min": float(p90),
            "n_not_staged": int(n_not_staged),
            "walking_km": float(walking_km), "trips": int(len(picks)),
            "lines": int(lines), "n_pickers": int(n_pickers),
            "walking_share": float(walking_share),
            "lines_per_busy_hour": float(lines_busy),
            "lines_per_paid_hour": float(lines_paid),
            "finish_min": float(finish_min), "avg_share": float(avg_share),
            "left_behind": int(left_behind),
            "order_m_median": float(order_m_med),
            "walk_h_per_picker": float(walk_h_per_picker),
            "cost_per_order": float(cost_per_order),
            "n_workers": int(n_workers),
            "hours_per_100_orders": float(hours_100)}


def _cost_per_order(payload: dict, n_due: int) -> float:
    m = payload.get("metrics")
    if not isinstance(m, dict):
        return 0.0
    try:
        if m.get("cost_per_order") is not None:
            return float(m["cost_per_order"])
        return float(m.get("total_cost", 0.0)) / max(1, int(
            m.get("n_orders_due", n_due) or n_due))
    except (TypeError, ValueError):
        return 0.0


def day_win(cur: dict, new: dict) -> bool:
    """Brief win rule: p90 rises at most 15 min, plus a late/hours gate."""
    try:
        p90_ok = float(new.get("lead_p90_min", 0)) <= float(
            cur.get("lead_p90_min", 0)) + 15.0 + EPS
        late_c = int(cur.get("late_orders", 0))
        late_n = int(new.get("late_orders", 0))
        ph_c = float(cur.get("picker_hours", 0))
        ph_n = float(new.get("picker_hours", 0))
        if not p90_ok:
            return False
        if late_n <= late_c and ph_n <= 0.99 * ph_c + EPS:
            return True
        if late_n < late_c and ph_n <= 1.02 * ph_c + EPS:
            return True
        return False
    except (TypeError, ValueError):
        return False


def never_worse(cur: dict, new: dict) -> list:
    """Names of breached never-worse gates (empty when all pass)."""
    bad = []
    try:
        n = int(cur.get("n_orders_due", 0))
        allow_late = max(1, int(math.ceil(n * 0.01))) if n > 0 else 1
        if int(new.get("late_orders", 0)) > int(cur.get("late_orders", 0)) \
                + allow_late + EPS:
            bad.append("late_orders")
        if float(new.get("picker_hours", 0)) > float(
                cur.get("picker_hours", 0)) * 1.02 + EPS:
            bad.append("picker_hours")
        if float(new.get("lead_p90_min", 0)) > float(
                cur.get("lead_p90_min", 0)) + 15.0 + EPS:
            bad.append("lead_p90_min")
    except (TypeError, ValueError):
        pass
    return bad


def across(scores: list, key: str) -> dict:
    """Min-max range of one DayScore key across days."""
    vals = []
    for s in scores or []:
        try:
            vals.append(float(s.get(key, 0)))
        except (TypeError, ValueError):
            continue
    if not vals:
        return {"lo": 0.0, "hi": 0.0, "n": 0}
    return {"lo": min(vals), "hi": max(vals), "n": len(vals)}
