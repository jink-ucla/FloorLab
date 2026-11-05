"""Metrics and frozen reward (SPEC 3.9, 3.10)."""
from __future__ import annotations

import math

REWARD_VERSION = "r1"


def compute_reward(metrics: dict) -> float:
    """Frozen r1 reward from a metrics dict."""
    wtr = float(metrics.get("weighted_on_time_rate", 0.0))
    otr = float(metrics.get("overtime_ratio", 0.0))
    viol = int(metrics.get("violations", 0))
    return wtr - 0.5 * otr - 0.002 * min(viol, 50)


def build_metrics(
    *,
    orders: list,
    done: dict[int, float],
    violations: int = 0,
    policy_errors: int = 0,
    first_error=None,
    regular_cost: float = 0.0,
    overtime_minutes: float = 0.0,
    overtime_cost: float = 0.0,
    operating_cost: float = 0.0,
    overtime_ratio: float = 0.0,
    worker_busy_frac: float = 0.0,
    station_busy_frac: float = 0.0,
    mean_waiting_pick: float = 0.0,
    mean_waiting_pack: float = 0.0,
    max_waiting_pick: int = 0,
    max_waiting_pack: int = 0,
    n_batches: int = 0,
    mean_batch_orders: float = 0.0,
) -> dict:
    n_orders = len(orders)
    n_done = len(done)
    n_unfinished = n_orders - n_done
    n_on_time = 0
    n_late = 0
    total_weight = 0.0
    on_weight = 0.0
    n_exp = 0
    n_exp_on = 0
    n_std = 0
    n_std_on = 0
    cycles: list[float] = []
    latenesses: list[float] = []
    by_id = {o.id: o for o in orders}
    for oid, comp in done.items():
        o = by_id[oid]
        total_w = o.weight
        _ = total_w  # per-order weights counted below over all orders
        cyc = comp - o.arrival
        cycles.append(cyc)
        if comp <= o.due:
            n_on_time += 1
        else:
            n_late += 1
            latenesses.append(comp - o.due)
    for o in orders:
        total_weight += o.weight
        comp = done.get(o.id)
        on = comp is not None and comp <= o.due
        if on:
            on_weight += o.weight
        if o.priority == "express":
            n_exp += 1
            if on:
                n_exp_on += 1
        else:
            n_std += 1
            if on:
                n_std_on += 1
    if n_orders:
        on_time_rate = n_on_time / n_orders
        weighted_on_time_rate = on_weight / total_weight if total_weight else 1.0
    else:
        on_time_rate = 1.0
        weighted_on_time_rate = 1.0
    express_on_time_rate = (n_exp_on / n_exp) if n_exp else 1.0
    standard_on_time_rate = (n_std_on / n_std) if n_std else 1.0
    if cycles:
        mean_cycle = sum(cycles) / len(cycles)
        ordered = sorted(cycles)
        idx = math.ceil(0.9 * len(ordered)) - 1
        idx = max(0, min(idx, len(ordered) - 1))
        p90 = ordered[idx]
    else:
        mean_cycle = 0.0
        p90 = 0.0
    mean_lateness = sum(latenesses) / len(latenesses) if latenesses else 0.0
    return {
        "n_orders": n_orders,
        "n_done": n_done,
        "n_on_time": n_on_time,
        "n_late": n_late,
        "n_unfinished": n_unfinished,
        "on_time_rate": float(on_time_rate),
        "weighted_on_time_rate": float(weighted_on_time_rate),
        "express_on_time_rate": float(express_on_time_rate),
        "standard_on_time_rate": float(standard_on_time_rate),
        "mean_cycle_time": float(mean_cycle),
        "p90_cycle_time": float(p90),
        "mean_lateness": float(mean_lateness),
        "regular_cost": float(regular_cost),
        "overtime_minutes": float(overtime_minutes),
        "overtime_cost": float(overtime_cost),
        "operating_cost": float(operating_cost),
        "overtime_ratio": float(overtime_ratio),
        "worker_busy_frac": float(worker_busy_frac),
        "station_busy_frac": float(station_busy_frac),
        "mean_waiting_pick": float(mean_waiting_pick),
        "mean_waiting_pack": float(mean_waiting_pack),
        "max_waiting_pick": int(max_waiting_pick),
        "max_waiting_pack": int(max_waiting_pack),
        "n_batches": int(n_batches),
        "mean_batch_orders": float(mean_batch_orders),
        "violations": int(violations),
        "policy_errors": int(policy_errors),
        "first_error": first_error,
    }


def aggregate_metrics(metrics_list: list[dict]) -> dict:
    """Unweighted mean of numeric values (SPEC 3.10); first_error takes first non-None."""
    if not metrics_list:
        return {}
    out: dict = {}
    keys = list(metrics_list[0].keys())
    for k in keys:
        vals = [m[k] for m in metrics_list]
        if k == "first_error":
            chosen = None
            for v in vals:
                if v is not None:
                    chosen = v
                    break
            out[k] = chosen
        else:
            out[k] = sum(float(v) for v in vals) / len(vals)
    # Keep integer-ish keys as floats here; callers may cast. Keep n_* as float means.
    return out


def aggregate_reward(rewards: list[float]) -> float:
    if not rewards:
        return 0.0
    return sum(rewards) / len(rewards)
