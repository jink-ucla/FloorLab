"""Simulator-feedback formatting for LLM revision prompts (SPEC 6.3)."""

from __future__ import annotations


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
        f"wait_pick mean {_f(metrics, 'mean_waiting_pick')} "
        f"max {_f(metrics, 'max_waiting_pick')} | "
        f"wait_pack mean {_f(metrics, 'mean_waiting_pack')} "
        f"max {_f(metrics, 'max_waiting_pack')} | "
        f"worker_busy {_f(metrics, 'worker_busy_frac', 2)} "
        f"station_busy {_f(metrics, 'station_busy_frac', 2)} | "
        f"cycle mean {_f(metrics, 'mean_cycle_time')} "
        f"p90 {_f(metrics, 'p90_cycle_time')} | "
        f"batch {_f(metrics, 'mean_batch_orders')} "
        f"unfinished {_i(metrics, 'n_unfinished')} "
        f"errors {_i(metrics, 'policy_errors')}"
    )


def _reward_line(entry: dict) -> str:
    metrics = entry.get("metrics", {})
    return (
        f"- {entry.get('name', '?')}: "
        f"reward {float(entry.get('reward', 0.0)):.3f} | "
        f"weighted_on_time_rate {_f(metrics, 'weighted_on_time_rate', 3)} | "
        f"express_on_time_rate {_f(metrics, 'express_on_time_rate', 3)} | "
        f"standard_on_time_rate {_f(metrics, 'standard_on_time_rate', 3)} | "
        f"overtime_ratio {_f(metrics, 'overtime_ratio', 3)} | "
        f"violations {_i(metrics, 'violations')}"
    )


def _reasons(entry: dict) -> list:
    reasons = entry.get("violation_reasons", []) or []
    return [str(r) for r in reasons[:3]]


def format_feedback(eval_result: dict, show_reward: bool) -> str:
    """Format an ``evaluate_source`` result for the next LLM prompt (<=4000 chars).

    With ``show_reward=False`` no reward and no reward component appears: no
    reward, on-time rate/count, late count, overtime cost/ratio/minutes or
    violation count -- only diagnostics remain.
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
                metrics = entry.get("metrics", {})
                lines.append(f"  violations: {_i(metrics, 'violations')}; "
                             f"examples: {'; '.join(reasons)}")
            first_error = entry.get("metrics", {}).get("first_error")
            if first_error:
                lines.append(f"  first error: {str(first_error)[:200]}")
        lines.append(f"evaluation time: {wall_s:.1f} s for {episodes} episodes")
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
        lines.append(f"evaluation time: {wall_s:.1f} s for {episodes} episodes")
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
        return "mean cycle 0.0 min, mean waiting pick 0.0, unfinished 0"
    cycles = [float(p.get("metrics", {}).get("mean_cycle_time", 0.0))
              for p in per]
    waits = [float(p.get("metrics", {}).get("mean_waiting_pick", 0.0))
             for p in per]
    unfinished = sum(int(p.get("metrics", {}).get("n_unfinished", 0))
                     for p in per)
    mean_cycle = sum(cycles) / len(cycles)
    mean_wait = sum(waits) / len(waits)
    return (f"mean cycle {mean_cycle:.1f} min, "
            f"mean waiting pick {mean_wait:.1f}, unfinished {unfinished}")
