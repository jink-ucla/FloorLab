"""DC simulator-feedback formatting for LLM revision prompts (SPEC_DC 6).

Mirrors v1's ``opsr.search.feedback`` contract: ``format_feedback`` stays
within 4,000 chars, and with ``show_reward=False`` no reward, cost,
penalty or on-time number appears -- only operational diagnostics
(throughput, utilisation, travel share, tour metres, congestion,
stock-out minutes, replenishments, equipment downtime) plus
rejected-assignment notes and the first policy error.
"""

from __future__ import annotations

__all__ = ["format_feedback", "headline"]


def _f(metrics: dict, key: str, nd: int = 1) -> str:
    try:
        return f"{float(metrics.get(key, 0.0)):.{nd}f}"
    except (TypeError, ValueError):
        return f"{0.0:.{nd}f}"


def _i(metrics: dict, key: str) -> str:
    try:
        return str(int(metrics.get(key, 0)))
    except (TypeError, ValueError):
        return "0"


def _diag_line(metrics: dict) -> str:
    """Shared diagnostics line (safe for both full and no-reward feedback)."""
    return (
        f"picked {_i(metrics, 'lines_picked')} lines "
        f"({_f(metrics, 'lines_per_picker_hour', 0)}/picker-h) | "
        f"travel share {_f(metrics, 'travel_share', 2)} "
        f"tour {_f(metrics, 'mean_tour_m', 0)}m | "
        f"congest {_f(metrics, 'congestion_wait_min')}m "
        f"stockout {_f(metrics, 'stockout_blocked_order_min', 0)} order-m | "
        f"replen {_i(metrics, 'replenishments')} | "
        f"util pick {_f(metrics, 'util_pick', 2)} "
        f"pack {_f(metrics, 'util_pack', 2)} | "
        f"down station {_f(metrics, 'station_down_min', 0)}m "
        f"conveyor {_f(metrics, 'conveyor_down_min', 0)}m | "
        f"errors {_i(metrics, 'policy_errors')}"
    )


def _reward_line(entry: dict) -> str:
    metrics = entry.get("metrics", {})
    return (
        f"- {entry.get('name', '?')}: "
        f"reward {float(entry.get('reward', 0.0)):.3f} | "
        f"on-time {_f(metrics, 'on_time_rate', 3)} "
        f"(express {_f(metrics, 'express_on_time_rate', 3)} / "
        f"standard {_f(metrics, 'standard_on_time_rate', 3)}) | "
        f"late {_i(metrics, 'n_late')} "
        f"unshipped {_i(metrics, 'n_unshipped')} | "
        f"ctrl $ {_f(metrics, 'controllable_cost_per_order', 3)}/order "
        f"(overtime {_f(metrics, 'overtime_cost', 0)} "
        f"penalty {_f(metrics, 'penalty_cost', 0)}) | "
        f"violations {_i(metrics, 'violations')}"
    )


def _reasons(entry: dict) -> list:
    reasons = entry.get("violation_reasons", []) or []
    return [str(r) for r in reasons[:3]]


def format_feedback(eval_result: dict, show_reward: bool) -> str:
    """Format an ``evaluate_source`` result for the next LLM prompt (<=4000 chars).

    With ``show_reward=False`` no reward and no reward component appears:
    no reward, costs, penalties or on-time numbers -- only operational
    diagnostics remain.
    """
    if not eval_result.get("ok", False):
        error = eval_result.get("error") or "unknown error"
        return f"Evaluation failed: {error}"[:4000]
    per = eval_result.get("per_scenario", []) or []
    episodes = eval_result.get("episodes", len(per))
    wall_s = eval_result.get("wall_s", 0.0)
    lines: list[str] = []
    if show_reward:
        reward = float(eval_result.get("reward", 0.0))
        lines.append(f"DEV evaluation: mean reward {reward:.3f} over "
                     f"{len(per)} scenarios ({episodes} episodes, "
                     f"{wall_s:.1f}s wall)")
        for entry in per:
            lines.append(_reward_line(entry))
            lines.append("  " + _diag_line(entry.get("metrics", {})))
            reasons = _reasons(entry)
            if reasons:
                lines.append("  examples: " + "; ".join(reasons))
            first_error = entry.get("metrics", {}).get("first_error")
            if first_error:
                lines.append(f"  first error: {str(first_error)[:200]}")
        lines.append(f"eval took {wall_s:.1f} s for {episodes} episodes")
    else:
        lines.append(f"DEV evaluation summary (scores hidden): {len(per)} "
                     f"scenarios ({episodes} episodes)")
        for entry in per:
            lines.append(f"- {entry.get('name', '?')}:")
            lines.append("  " + _diag_line(entry.get("metrics", {})))
            reasons = _reasons(entry)
            if reasons:
                lines.append("  rejected-assignment notes: "
                             + "; ".join(reasons))
            first_error = entry.get("metrics", {}).get("first_error")
            if first_error:
                lines.append(f"  first error: {str(first_error)[:200]}")
        lines.append(f"eval took {wall_s:.1f} s for {episodes} episodes")
    return "\n".join(lines)[:4000]


def headline(eval_result: dict, show_reward: bool) -> str:
    """One-line history summary of an evaluation result."""
    if not eval_result.get("ok", False):
        error = eval_result.get("error") or "unknown error"
        return f"invalid: {error}"[:200].replace("\n", " ")
    if show_reward:
        return f"reward {float(eval_result.get('reward', 0.0)):.3f}"
    per = eval_result.get("per_scenario", []) or []
    if not per:
        return "travel 0.00, tour 0m, congest 0.0m, stockout 0 order-m"
    travel = sum(float(p.get("metrics", {}).get("travel_share", 0.0))
                 for p in per) / len(per)
    tour = sum(float(p.get("metrics", {}).get("mean_tour_m", 0.0))
               for p in per) / len(per)
    congest = sum(float(p.get("metrics", {}).get("congestion_wait_min", 0.0))
                  for p in per) / len(per)
    stockout = sum(float(p.get("metrics", {}).get(
        "stockout_blocked_order_min", 0.0)) for p in per) / len(per)
    return (f"travel {travel:.2f}, tour {tour:.0f}m, "
            f"congest {congest:.1f}m, stockout {stockout:.0f} order-m")
