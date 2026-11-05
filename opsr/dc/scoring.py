"""DC scoring (SPEC_DC 5), reward dc-r1."""
from __future__ import annotations

REWARD_VERSION = "dc-r1"


def compute_dc_reward(metrics: dict) -> float:
    cc = float(metrics.get("controllable_cost_per_order", 0.0))
    viol = int(metrics.get("violations", 0))
    return -cc - 0.01 * min(viol, 100)


def build_dc_metrics(
    *,
    orders_due: list,
    shipped: dict,
    unshipped_due: set,
    next_day_shipped: int = 0,
    lines_picked: int = 0,
    pick_busy_min: float = 0.0,
    walk_min: float = 0.0,
    tour_min: float = 0.0,
    tour_lengths: list | None = None,
    congestion_wait_min: float = 0.0,
    stockout_blocked_order_min: float = 0.0,
    replenishments: int = 0,
    regular_cost: float = 0.0,
    overtime_cost: float = 0.0,
    penalty_cost: float = 0.0,
    pick_busy_by_skill: float = 0.0,
    pick_present_min: float = 1.0,
    pack_busy_min: float = 0.0,
    pack_present_min: float = 1.0,
    station_down_min: float = 0.0,
    conveyor_down_min: float = 0.0,
    violations: int = 0,
    policy_errors: int = 0,
    first_error=None,
    penalty_late: dict | None = None,
    penalty_unshipped: dict | None = None,
) -> dict:
    penalty_late = penalty_late or {"standard": 4.0, "express": 12.0}
    penalty_unshipped = penalty_unshipped or {"standard": 10.0, "express": 30.0}
    n_due = len(orders_due)
    n_on = 0
    n_late = 0
    n_un = len(unshipped_due)
    n_exp = 0
    n_exp_on = 0
    n_std = 0
    n_std_on = 0
    for o in orders_due:
        if o.id in unshipped_due:
            late = False
            on = False
        else:
            s = shipped.get(o.id)
            if s is None:
                n_un += 0  # safety; counted in unshipped_due
                on, late = False, False
            else:
                on = bool(s["on_time"])
                late = not on
            if on:
                n_on += 1
            elif late:
                n_late += 1
        if o.service == "express":
            n_exp += 1
            if on:
                n_exp_on += 1
        else:
            n_std += 1
            if on:
                n_std_on += 1
    on_time_rate = (n_on / n_due) if n_due else 1.0
    exp_rate = (n_exp_on / n_exp) if n_exp else 1.0
    std_rate = (n_std_on / n_std) if n_std else 1.0
    lph = (lines_picked / (pick_busy_min / 60.0)) if pick_busy_min > 0 else 0.0
    travel_share = (walk_min / tour_min) if tour_min > 0 else 0.0
    mean_tour = sum(tour_lengths) / len(tour_lengths) if tour_lengths else 0.0
    total_cost = regular_cost + overtime_cost + penalty_cost
    cpo = (total_cost / n_due) if n_due else 0.0
    ccpo = ((overtime_cost + penalty_cost) / n_due) if n_due else 0.0
    return {
        "n_orders_due": int(n_due),
        "n_on_time": int(n_on),
        "n_late": int(n_late),
        "n_unshipped": int(n_un),
        "n_next_day_shipped": int(next_day_shipped),
        "on_time_rate": float(on_time_rate),
        "express_on_time_rate": float(exp_rate),
        "standard_on_time_rate": float(std_rate),
        "lines_picked": int(lines_picked),
        "lines_per_picker_hour": float(lph),
        "travel_share": float(travel_share),
        "mean_tour_m": float(mean_tour),
        "congestion_wait_min": float(congestion_wait_min),
        "stockout_blocked_order_min": float(stockout_blocked_order_min),
        "replenishments": int(replenishments),
        "regular_cost": float(regular_cost),
        "overtime_cost": float(overtime_cost),
        "penalty_cost": float(penalty_cost),
        "total_cost": float(total_cost),
        "cost_per_order": float(cpo),
        "controllable_cost_per_order": float(ccpo),
        "util_pick": float((pick_busy_by_skill / pick_present_min) if pick_present_min > 0 else 0.0),
        "util_pack": float((pack_busy_min / pack_present_min) if pack_present_min > 0 else 0.0),
        "station_down_min": float(station_down_min),
        "conveyor_down_min": float(conveyor_down_min),
        "violations": int(violations),
        "policy_errors": int(policy_errors),
        "first_error": first_error,
    }
