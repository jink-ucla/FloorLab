"""Pre-shift rehearsal for the distribution centre (SPEC_DC section 10).

Runs stochastic replications of one day in parallel worker processes,
summarises P10/P50/P90 service and cost numbers, per-truck risk,
bottlenecks, a staffing grid over picker/packer headcount (temps at speed
0.85 above the base roster, headcount below it taken off the roster with
``roster_remove`` so every cell keeps random absences; regular wages
included in cost), a cheapest-that-meets-target
staffing recommendation, plain-language recommendations computed from the
numbers, plus a self-contained HTML report page.

Uses ``evaluate_source`` with env ``"dc"`` when the DC environment is
registered; otherwise it falls back
to a local process pool driving ``simulate_dc`` directly.
"""

from __future__ import annotations

import argparse
import bisect
import concurrent.futures
import copy
import json
import math
import os
import re
from datetime import datetime, timezone

BASE_PICKERS = 10
BASE_PACKERS = 4
TEMP_SPEED = 0.85
WAGE_PER_HOUR = 22.0

PICK_IDS = [f"W{i:02d}" for i in range(1, 11)]
PACK_IDS = [f"W{i:02d}" for i in range(11, 15)]

SUMMARY_KEYS = (
    "on_time_rate",
    "n_unshipped",
    "overtime_hours",
    "cost_per_order",
    "lines_per_picker_hour",
)

FALLBACK_DC_SOURCE = '''"""Fallback WAVE-like DC policy (used when opsr.dc.programs is absent).

Pack in queue order, pick earliest-promised first in cart-limit batches,
flex workers replenish blocked slots. Keeps PARAMS so search clients can
perturb it.
"""

PARAMS = {"batch_orders": 8}


def decide(obs):
    limit = PARAMS["batch_orders"]
    if limit < 1:
        limit = 1
    if limit > 8:
        limit = 8
    actions = []
    claimed = set()
    idle = sorted(
        [w for w in obs["workers"] if w["state"] == "idle"],
        key=lambda w: w["id"],
    )
    queue = list(obs["pack_queue"])
    free = sorted(
        [s["id"] for s in obs["stations"] if s["up"] and not s["busy"]]
    )
    qi = 0
    for w in idle:
        if w["skills"].get("pack", 0) <= 0:
            continue
        if qi >= len(queue) or not free:
            break
        actions.append(
            {
                "worker": w["id"],
                "task": "pack",
                "order": queue[qi]["id"],
                "station": free[0],
            }
        )
        claimed.add(w["id"])
        qi = qi + 1
        free = free[1:]
    waiting = sorted(
        [o for o in obs["orders"] if o["pickable"]],
        key=lambda o: (
            o["promised_departs"]
            if o["promised_departs"] is not None
            else 1000000000.0,
            o["arrival"],
            o["id"],
        ),
    )
    used = set()
    for w in idle:
        if w["id"] in claimed:
            continue
        if w["skills"].get("pick", 0) <= 0:
            continue
        batch = []
        units = 0
        for o in waiting:
            if o["id"] in used:
                continue
            if len(batch) >= limit:
                break
            if units + o["units"] > 40:
                continue
            batch.append(o["id"])
            used.add(o["id"])
            units = units + o["units"]
        if batch:
            actions.append(
                {
                    "worker": w["id"],
                    "task": "pick",
                    "orders": batch,
                    "route": "s_shape",
                }
            )
            claimed.add(w["id"])
    cand = sorted(
        [
            r
            for r in obs["replenishment"]
            if not r["in_progress"] and r["stock"] < r["capacity"]
        ],
        key=lambda r: (-r["orders_blocked"], r["slot"]),
    )
    ci = 0
    for w in idle:
        if w["id"] in claimed:
            continue
        if w["skills"].get("replenish", 0) <= 0:
            continue
        if ci >= len(cand):
            break
        actions.append(
            {"worker": w["id"], "task": "replenish", "slot": cand[ci]["slot"]}
        )
        claimed.add(w["id"])
        ci = ci + 1
    return actions
'''

DC_PARAM_BOUNDS_FALLBACK = {"batch_orders": (1, 8, "int")}


def default_policy_source(name: str = "template") -> str:
    """Return a DC policy source by nickname.

    Prefers ``opsr.dc.programs`` (TEMPLATE_DC / WAVE_DC / FIFO_DC) when that
    module exists; otherwise returns the built-in fallback WAVE-like policy.
    """
    key = (name or "template").strip().lower()
    try:
        import opsr.dc.programs as programs  # type: ignore
    except ImportError:
        programs = None
    if programs is not None:
        table = {
            "template": getattr(programs, "TEMPLATE_DC", None),
            "wave": getattr(programs, "WAVE_DC", None),
            "fifo": getattr(programs, "FIFO_DC", None),
            "template_dc": getattr(programs, "TEMPLATE_DC", None),
            "wave_dc": getattr(programs, "WAVE_DC", None),
            "fifo_dc": getattr(programs, "FIFO_DC", None),
        }
        source = table.get(key)
        if isinstance(source, str) and source.strip():
            return source
        template = getattr(programs, "TEMPLATE_DC", None)
        if isinstance(template, str) and template.strip():
            return template
    return FALLBACK_DC_SOURCE


def resolve_policy_source(ref: str) -> tuple[str, str]:
    """Resolve ``--policy`` to (label, source).

    ``ref`` is a nickname (template/wave/fifo...), a path to a .py file, or
    "-" meaning the fallback source.
    """
    if ref == "-" or ref == "":
        return "fallback_dc", FALLBACK_DC_SOURCE
    if os.path.isfile(ref):
        with open(ref, encoding="utf-8") as handle:
            return os.path.basename(ref), handle.read()
    return ref, default_policy_source(ref)


# --------------------------------------------------------------------------
# small maths / parsing helpers
# --------------------------------------------------------------------------

def percentile(xs: list[float], pct: float) -> float:
    """Linear-interpolation percentile (pct in 0..100); deterministic."""
    if not xs:
        return 0.0
    ordered = sorted(float(x) for x in xs)
    if len(ordered) == 1:
        return ordered[0]
    rank = (float(pct) / 100.0) * (len(ordered) - 1)
    low = int(math.floor(rank))
    high = int(math.ceil(rank))
    if low == high:
        return ordered[low]
    frac = rank - low
    return ordered[low] * (1.0 - frac) + ordered[high] * frac


def summarise(xs: list[float]) -> dict:
    """P10/P50/P90 + mean summary of a sample."""
    vals = [float(x) for x in xs]
    if not vals:
        return {"n": 0, "p10": 0.0, "p50": 0.0, "p90": 0.0, "mean": 0.0}
    return {
        "n": len(vals),
        "p10": percentile(vals, 10),
        "p50": percentile(vals, 50),
        "p90": percentile(vals, 90),
        "mean": sum(vals) / len(vals),
    }


def fmt_clock(t: float) -> str:
    """Minutes since 06:00 as HH:MM."""
    total = int(round(6 * 60 + float(t)))
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


def normalise_spec(spec) -> dict:
    """Accept a DCScenarioSpec, dict or 'family:seed[@layout][+]' string."""
    if isinstance(spec, dict):
        return copy.deepcopy(spec)
    if isinstance(spec, str):
        from opsr.dc.scenarios import parse_dc_spec

        return parse_dc_spec(spec).to_dict()
    if hasattr(spec, "to_dict"):
        return spec.to_dict()
    raise TypeError(f"cannot use spec of type {type(spec).__name__}")


def parse_staffing(value) -> dict | None:
    """Parse staffing grid: dict or 'pickers=8-12,packers=3-5' string."""
    if value is None:
        return None
    if isinstance(value, dict):
        out: dict[str, tuple[int, int]] = {}
        for role in ("pickers", "packers"):
            if role in value and value[role] is not None:
                low, high = value[role]
                out[role] = (int(low), int(high))
        return out or None
    text = str(value).strip()
    if not text:
        return None
    out = {}
    for part in re.split(r"[,;]", text):
        part = part.strip()
        if not part or "=" not in part:
            continue
        role, span = part.split("=", 1)
        role = role.strip().lower()
        span = span.strip().replace(":", "-")
        if role not in ("pickers", "packers") or "-" not in span:
            continue
        low_s, high_s = span.split("-", 1)
        try:
            out[role] = (int(low_s), int(high_s))
        except ValueError:
            continue
    return out or None


def staffing_cells(staffing: dict | None) -> list[dict]:
    """Expand a staffing range dict into cell dicts (pickers/packers)."""
    if not staffing:
        return []
    picks = staffing.get("pickers", (BASE_PICKERS, BASE_PICKERS))
    packs = staffing.get("packers", (BASE_PACKERS, BASE_PACKERS))
    cells = []
    for low, high in (picks, packs):
        if high < low:
            raise ValueError("staffing range high < low")
    for p in range(int(picks[0]), int(picks[1]) + 1):
        for q in range(int(packs[0]), int(packs[1]) + 1):
            cells.append({"pickers": p, "packers": q})
    return cells


def staffing_overrides(base_overrides: dict, cell: dict) -> dict:
    """Build scenario overrides for one staffing cell.

    Extra pickers/packers arrive as temps (speed 0.85); missing headcount is
    taken off the roster with ``roster_remove`` from the end of each roster
    block, so every cell keeps the daily random absences. Flex stays at 4.
    A base ``absent`` list is kept unchanged (exact what-if absences).
    """
    over = copy.deepcopy(dict(base_overrides or {}))
    extra = list(over.get("extra_workers", []) or [])
    remove = list(over.get("roster_remove", []) or [])
    want_p = int(cell.get("pickers", BASE_PICKERS))
    want_q = int(cell.get("packers", BASE_PACKERS))
    if want_p < BASE_PICKERS:
        remove.extend(PICK_IDS[want_p:BASE_PICKERS])
    elif want_p > BASE_PICKERS:
        for _ in range(want_p - BASE_PICKERS):
            extra.append(
                {
                    "skills": {"pick": 1.0, "pack": 0.0, "replenish": 0.0},
                    "speed": TEMP_SPEED,
                }
            )
    if want_q < BASE_PACKERS:
        remove.extend(PACK_IDS[want_q:BASE_PACKERS])
    elif want_q > BASE_PACKERS:
        for _ in range(want_q - BASE_PACKERS):
            extra.append(
                {
                    "skills": {"pick": 0.0, "pack": 1.0, "replenish": 0.0},
                    "speed": TEMP_SPEED,
                }
            )
    if extra:
        over["extra_workers"] = extra
    elif "extra_workers" in over:
        over.pop("extra_workers", None)
    if remove:
        over["roster_remove"] = sorted(set(remove))
    else:
        over.pop("roster_remove", None)
    return over


def rep_seeds(spec_dict: dict, n_reps: int) -> list[int]:
    """Replication seeds derived deterministically from the base spec.

    Rep ``i`` uses ``base_seed * 1000 + i``: disjoint across base specs and
    reproducible, so the same (spec, n_reps) always yields the same futures
    (each rep is a different stochastic draw of the same family/layout,
    """
    base_seed = int(spec_dict.get("seed", 0))
    return [base_seed * 1000 + i for i in range(int(n_reps))]


def _rep_spec_dicts(spec_dict: dict, n_reps: int) -> list[dict]:
    """Replication spec dicts: same family/layout/overrides, derived seeds."""
    out = []
    for seed in rep_seeds(spec_dict, n_reps):
        rep = copy.deepcopy(spec_dict)
        rep["seed"] = seed
        out.append(rep)
    return out


def _dc_env_available() -> bool:
    try:
        from opsr.envs import get_env

        get_env("dc")
        return True
    except Exception:
        return False


def _sim_one(job: tuple) -> dict:
    """Simulate one replication (module level so process pools can use it)."""
    source, spec_dict, want_detail, label = job
    from opsr.dc.engine import simulate_dc
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
    from opsr.policy.sandbox import load_policy

    spec = DCScenarioSpec.from_dict(dict(spec_dict))
    scenario = make_dc_scenario(spec)
    decide = load_policy(source)
    out = simulate_dc(scenario, decide, record_trace=bool(want_detail),
                      policy_label=label or "")
    entry: dict = {
        "name": scenario.name,
        "spec": dict(spec_dict),
        "reward": float(out.get("reward", 0.0)),
        "metrics": dict(out.get("metrics", {})),
        "violation_reasons": list(out.get("violation_reasons", [])),
    }
    if want_detail:
        entry["detail"] = trace_detail(
            out.get("trace") or {}, layout_name=scenario.layout)
    return entry


def evaluate_cells(
    source: str,
    spec_dicts: list[dict],
    *,
    procs: int = 4,
    want_detail: bool = True,
    label: str = "",
) -> list[dict]:
    """Evaluate one policy source on replication specs, in parallel.

    Reuses ``evaluate_source`` with env ``"dc"`` when the DC environment is
    registered; otherwise runs the same sandboxed simulations in a local
    process pool (procs > 1) or sequentially (procs <= 1).
    """
    if _dc_env_available():
        from opsr.search.evaluate import evaluate_source

        res = evaluate_source(
            source, spec_dicts, procs=procs, timeout_s=600.0,
            record_trace=want_detail, label=label, env="dc")
        if not res.get("ok"):
            raise RuntimeError(f"dc evaluation failed: {res.get('error')}")
        entries = []
        for item in res.get("per_scenario", []):
            entry = {
                "name": item.get("name", ""),
                "spec": dict(item.get("spec", {})),
                "reward": float(item.get("reward", 0.0)),
                "metrics": dict(item.get("metrics", {})),
                "violation_reasons": list(
                    item.get("violation_reasons", [])),
            }
            if want_detail:
                layout_name = str(
                    dict(item.get("spec", {})).get("layout",
                                                   "classic_1block_U"))
                entry["detail"] = trace_detail(
                    item.get("trace") or {}, layout_name=layout_name)
            entries.append(entry)
        return entries
    jobs = [(source, spec, want_detail, label) for spec in spec_dicts]
    if int(procs) <= 1:
        return [_sim_one(job) for job in jobs]
    with concurrent.futures.ProcessPoolExecutor(
            max_workers=int(procs)) as pool:
        return list(pool.map(_sim_one, jobs))


# --------------------------------------------------------------------------
# trace detail: per-truck risk, pack-queue timeline, congestion, stock-outs
# --------------------------------------------------------------------------

def _segment_of(x: float, y: float, aisle_x: list[float],
                cross_y: list[float]) -> str:
    aisle = None
    for i, ax in enumerate(aisle_x):
        if abs(float(x) - float(ax)) < 1e-6:
            aisle = i
            break
    if aisle is not None:
        for b in range(len(cross_y) - 1):
            if cross_y[b] + 1e-9 < float(y) < cross_y[b + 1] - 1e-9:
                return f"A{aisle:02d}:B{b}"
    return "cross"


def _is_pick_dwell(t0: float, t1: float, done_ts: list[float]) -> bool:
    """True if a stationary path dwell [t0, t1] is pick handling, not waiting.

    Pick handling appears in tour paths as a stationary dwell ending at the
    worker's ``pick_line`` completion time. A genuine (narrow-layout)
    congestion wait starts when a leg finishes, possibly exactly at a pick
    completion, so the lower bound is exclusive: only a completion strictly
    inside (t0, t1] marks the dwell as a pick.
    """
    i = bisect.bisect_right(done_ts, t0 + 1e-6)
    return i < len(done_ts) and done_ts[i] <= t1 + 1e-6


def trace_detail(trace: dict, layout_name: str = "classic_1block_U") -> dict:
    """Compact per-replication detail extracted from a dc trace."""
    events = list((trace or {}).get("events", []) or [])
    meta = (trace or {}).get("meta", {}) or {}
    try:
        end_time = float(meta.get("end_time", meta.get("horizon", 570.0)))
    except (TypeError, ValueError):
        end_time = 570.0
    pick_ts: dict[str, list[float]] = {}
    for event in events:
        if event.get("type") == "pick_line":
            try:
                pick_ts.setdefault(str(event.get("worker", "")), []).append(
                    float(event.get("t", 0.0)))
            except (TypeError, ValueError):
                continue
    for ts in pick_ts.values():
        ts.sort()
    trucks: dict[str, dict] = {}
    pack_q = 0
    timeline: list[tuple[float, int]] = [(0.0, 0)]
    peak = 0
    peak_t = 0.0
    congestion: dict[str, float] = {}
    stockouts: dict[str, int] = {}
    aisle_x: list[float] | None = None
    cross_y: list[float] | None = None
    pack_drop: tuple[float, float] | None = None
    try:
        from opsr.dc.layout import build_layout

        lay = build_layout(layout_name)
        aisle_x = list(lay.aisle_x)
        cross_y = list(lay.cross_y)
        pack_drop = (float(lay.pack_drop[0]), float(lay.pack_drop[1]))
    except Exception:
        aisle_x, cross_y, pack_drop = None, None, None
    for event in sorted(events, key=lambda e: float(e.get("t", 0.0))):
        kind = event.get("type")
        t = float(event.get("t", 0.0))
        if kind == "truck_depart":
            trucks[str(event.get("truck"))] = {
                "late": int(event.get("late", 0) or 0),
                "missed": int(event.get("missed", 0) or 0),
                "shipped": len(event.get("orders", []) or []),
            }
        elif kind == "pick_end":
            pack_q += len(event.get("orders", []) or [])
            timeline.append((t, pack_q))
            if pack_q > peak:
                peak, peak_t = pack_q, t
        elif kind == "pack_start":
            pack_q = max(0, pack_q - 1)
            timeline.append((t, pack_q))
        elif kind == "pack_abort":
            pack_q += 1
            timeline.append((t, pack_q))
            if pack_q > peak:
                peak, peak_t = pack_q, t
        elif kind == "stockout":
            slot = str(event.get("slot", "?"))
            stockouts[slot] = stockouts.get(slot, 0) + 1
        elif kind == "pick_start" and aisle_x is not None:
            worker = str(event.get("worker", ""))
            done_ts = pick_ts.get(worker, [])
            path = event.get("path") or []
            if path:
                try:
                    last_t = float(path[-1][0])
                except (TypeError, ValueError, IndexError):
                    last_t = -1.0
                if last_t >= end_time - 1e-6:
                    # Tour still running at the horizon: the engine appends an
                    # artificial tail point at end_time, never emits its
                    # pick_line events, and counts none of its waiting in
                    # congestion_wait_min, so skip the whole path.
                    continue
            prev = None
            first = True
            for point in path:
                try:
                    pt, px, py = float(point[0]), float(point[1]), float(
                        point[2])
                except (TypeError, ValueError, IndexError):
                    prev = None
                    continue
                is_first_pair = first
                if prev is not None:
                    first = False
                    dt = pt - prev[0]
                    # Same-position dwells are tour setup (the stationary
                    # first pair: the path always starts at the depot and
                    # legs begin after the setup time), pick handling
                    # (excluded via pick_line times), drop handling at
                    # pack_drop, or narrow-layout congestion waits. Only
                    # entry waits count as congestion. (A dwell at the depot
                    # past the first pair is a genuine wait and is kept.)
                    at_drop = (pack_drop is not None
                               and abs(px - pack_drop[0]) < 1e-9
                               and abs(py - pack_drop[1]) < 1e-9)
                    if (dt > 1e-6 and abs(px - prev[1]) < 1e-9
                            and abs(py - prev[2]) < 1e-9 and not is_first_pair
                            and not at_drop
                            and not _is_pick_dwell(prev[0], pt, done_ts)):
                        seg = _segment_of(px, py, aisle_x, cross_y or [])
                        congestion[seg] = congestion.get(seg, 0.0) + dt
                prev = (pt, px, py)
    bins: list[int] = []
    edges = [float(v) for v in range(0, 571, 30)]
    level = 0
    idx = 0
    ordered = sorted(timeline, key=lambda p: p[0])
    for b in range(len(edges) - 1):
        while idx < len(ordered) and ordered[idx][0] < edges[b]:
            level = ordered[idx][1]
            idx += 1
        peak_bin = level
        scan = idx
        while scan < len(ordered) and ordered[scan][0] < edges[b + 1]:
            peak_bin = max(peak_bin, ordered[scan][1])
            scan += 1
        bins.append(int(peak_bin))
    return {
        "trucks": trucks,
        "pack_queue_peak": int(peak),
        "pack_queue_peak_t": float(peak_t),
        "queue_bins": bins,
        "queue_bin_edges": edges,
        "congestion_by_segment": {k: float(v)
                                  for k, v in congestion.items()},
        "stockout_counts": dict(stockouts),
    }


def _overtime_hours(metrics: dict) -> float:
    if metrics.get("overtime_hours") is not None:
        return float(metrics["overtime_hours"])
    return float(metrics.get("overtime_minutes", 0.0) or 0.0) / 60.0


def _unshipped_rate(metrics: dict) -> float:
    due = float(metrics.get("n_orders_due", 0) or 0)
    if due <= 0:
        return 0.0
    return float(metrics.get("n_unshipped", 0) or 0) / due


def summarise_entries(entries: list[dict]) -> dict:
    """P10/P50/P90 summaries plus per-truck risk and bottlenecks."""
    summary = {}
    for key in SUMMARY_KEYS:
        if key == "overtime_hours":
            vals = [_overtime_hours(e["metrics"]) for e in entries]
        else:
            vals = [float(e["metrics"].get(key, 0.0) or 0.0)
                    for e in entries]
        summary[key] = summarise(vals)
    summary["unshipped_rate"] = summarise(
        [_unshipped_rate(e["metrics"]) for e in entries])
    truck_ids: list[str] = []
    for entry in entries:
        for tid in (entry.get("detail") or {}).get("trucks", {}):
            if tid not in truck_ids:
                truck_ids.append(tid)
    truck_ids.sort()
    trucks = {}
    for tid in truck_ids:
        late_missed = [
            float((entry.get("detail") or {}).get("trucks", {}).get(
                tid, {}).get("late", 0))
            + float((entry.get("detail") or {}).get("trucks", {}).get(
                tid, {}).get("missed", 0))
            for entry in entries
        ]
        shipped = [
            float((entry.get("detail") or {}).get("trucks", {}).get(
                tid, {}).get("shipped", 0))
            for entry in entries
        ]
        trucks[tid] = {
            "late_missed": summarise(late_missed),
            "shipped_mean": (sum(shipped) / len(shipped)) if shipped else 0.0,
        }
    utils = {
        "pick": summarise([float(e["metrics"].get("util_pick", 0.0) or 0.0)
                           for e in entries]),
        "pack": summarise([float(e["metrics"].get("util_pack", 0.0) or 0.0)
                           for e in entries]),
    }
    peaks = [float((e.get("detail") or {}).get("pack_queue_peak", 0))
             for e in entries]
    peak_ts = [float((e.get("detail") or {}).get("pack_queue_peak_t", 0.0))
               for e in entries]
    congestion_total: dict[str, float] = {}
    stockout_total: dict[str, int] = {}
    bin_series = []
    for entry in entries:
        detail = entry.get("detail") or {}
        for seg, val in (detail.get("congestion_by_segment") or {}).items():
            congestion_total[seg] = congestion_total.get(seg, 0.0) + float(
                val)
        for slot, val in (detail.get("stockout_counts") or {}).items():
            stockout_total[slot] = stockout_total.get(slot, 0) + int(val)
        bins = detail.get("queue_bins") or []
        if bins:
            bin_series.append([float(v) for v in bins])
    queue_by_tod = []
    edges: list[float] = []
    if entries and (entries[0].get("detail") or {}).get("queue_bins"):
        edges = list(
            (entries[0].get("detail") or {}).get("queue_bin_edges", []))
        n_bins = len(bin_series[0]) if bin_series else 0
        for b in range(n_bins):
            col = [series[b] for series in bin_series if b < len(series)]
            queue_by_tod.append({
                "bin_start": edges[b] if b < len(edges) else b * 30.0,
                "bin_end": edges[b + 1] if b + 1 < len(edges) else b * 30.0,
                "clock": fmt_clock(edges[b] if b < len(edges) else b * 30.0),
                "p50_peak": percentile(col, 50) if col else 0.0,
                "p90_peak": percentile(col, 90) if col else 0.0,
            })
    top_congestion = sorted(congestion_total.items(), key=lambda kv: -kv[1])[
        :5]
    top_stockouts = sorted(stockout_total.items(), key=lambda kv: -kv[1])[:5]
    bottlenecks = {
        "utilisation": utils,
        "pack_queue_peak": summarise(peaks),
        "pack_queue_peak_t_p50": percentile(peak_ts, 50) if peak_ts else 0.0,
        "pack_queue_peak_clock_p50": fmt_clock(
            percentile(peak_ts, 50) if peak_ts else 0.0),
        "congestion_total_min": sum(congestion_total.values()),
        "congestion_top_segments": [
            {"segment": seg, "wait_min": val}
            for seg, val in top_congestion
        ],
        "stockout_blocked_order_min": summarise(
            [float(e["metrics"].get("stockout_blocked_order_min", 0.0)
                   or 0.0) for e in entries]),
        "stockout_top_slots": [
            {"slot": slot, "events": count}
            for slot, count in top_stockouts
        ],
    }
    return {
        "n": len(entries),
        "summary": summary,
        "rep_on_time_rate": [float(e["metrics"].get("on_time_rate", 0.0)
                                   or 0.0) for e in entries],
        "trucks": trucks,
        "bottlenecks": bottlenecks,
        "queue_by_tod": queue_by_tod,
    }


TARGET_ON_TIME_P10 = 0.98
TARGET_UNSHIPPED_P90 = 0.005

TARGET_LABEL = ("on-time >= 98 % on 90 % of days (P10 on-time >= 98 %)"
                " with P90 unshipped rate <= 0.5 %")


def _cell_gate_values(cell: dict) -> tuple[float, float, float]:
    """Return (P10 on-time, P90 unshipped rate, P50 cost) for one grid cell.

    Raises ValueError with the cell identity when a percentile is missing.
    """
    label = f"{cell.get('pickers', '?')}x{cell.get('packers', '?')}"
    try:
        summary = cell["summary"]
        p10_on = summary["on_time_rate"]["p10"]
    except (KeyError, TypeError) as exc:
        raise ValueError(
            f"staffing cell {label} is missing summary['on_time_rate']['p10']; "
            "re-run the rehearsal so per-cell summaries store P10 on-time"
        ) from exc
    try:
        p90_un = summary["unshipped_rate"]["p90"]
    except (KeyError, TypeError) as exc:
        raise ValueError(
            f"staffing cell {label} is missing "
            "summary['unshipped_rate']['p90']"
        ) from exc
    try:
        p50_cost = summary["cost_per_order"]["p50"]
    except (KeyError, TypeError) as exc:
        raise ValueError(
            f"staffing cell {label} is missing "
            "summary['cost_per_order']['p50']"
        ) from exc
    return float(p10_on), float(p90_un), float(p50_cost)


def pick_recommended_cell(cells: list[dict]) -> tuple[dict, bool]:
    """Cheapest cell meeting on-time >= 98 % on 90 % of days and low misses.

    The gate is P10 on-time rate >= 98 % (on-time is at least 98 % on 90 %
    of days; P10 is the bad tail for a higher-is-better metric) AND P90
    unshipped rate <= 0.5 % (higher-is-worse, so P90 is already the bad
    tail there). ``cells`` are staffing result dicts with ``summary``
    percentiles. Returns (cell, meets_target); when nothing meets the
    target the best available (highest P10 on-time, then cheapest P50
    cost) is returned with meets_target False.
    """
    eligible = [
        c for c in cells
        if _cell_gate_values(c)[0] >= TARGET_ON_TIME_P10
        and _cell_gate_values(c)[1] <= TARGET_UNSHIPPED_P90
    ]
    if eligible:
        best = min(eligible, key=lambda c: _cell_gate_values(c)[2])
        return best, True
    ordered = sorted(
        cells,
        key=lambda c: (-_cell_gate_values(c)[0], _cell_gate_values(c)[2]))
    return ordered[0], False


# --------------------------------------------------------------------------
# rehearse
# --------------------------------------------------------------------------

def build_recommendations(base: dict, grid: list[dict],
                          recommended: dict | None,
                          meets: bool) -> list[str]:
    """Plain-language recommendations computed from the numbers only."""
    out: list[str] = []
    bsum = base["summary"]
    if recommended is not None and grid:
        rsum = recommended["summary"]
        cell = f"{recommended['pickers']} pickers x {recommended['packers']} packers"
        r_p10 = float(rsum["on_time_rate"]["p10"])
        b_p10 = float(bsum["on_time_rate"]["p10"])
        r_un = float(rsum["unshipped_rate"]["p90"])
        b_un = float(bsum["unshipped_rate"]["p90"])
        if meets:
            out.append(
                f"Staffing: choose {cell} (cheapest meeting {TARGET_LABEL}): "
                f"P10 on-time "
                f"{100 * r_p10:.1f}% vs base "
                f"{100 * b_p10:.1f}%, P90 unshipped rate "
                f"{100 * r_un:.2f}% vs base "
                f"{100 * b_un:.2f}%, P50 cost/order "
                f"${rsum['cost_per_order']['p50']:.2f} vs base "
                f"${bsum['cost_per_order']['p50']:.2f}.")
        else:
            out.append(
                f"Staffing: no combination meets {TARGET_LABEL}; "
                f"best available (flagged) is {cell}: "
                f"P10 on-time {100 * r_p10:.1f}%, "
                f"P90 unshipped rate {100 * r_un:.2f}%, P50 "
                f"cost/order ${rsum['cost_per_order']['p50']:.2f}.")
    else:
        out.append(
            f"Base staffing: P50 on-time {100 * bsum['on_time_rate']['p50']:.1f}% "
            f"(P10 {100 * bsum['on_time_rate']['p10']:.1f}%), P50 unshipped "
            f"{bsum['n_unshipped']['p50']:.1f}, P50 cost/order "
            f"${bsum['cost_per_order']['p50']:.2f}.")
    bott = base["bottlenecks"]
    pack_u = bott["utilisation"]["pack"]["p50"]
    pick_u = bott["utilisation"]["pick"]["p50"]
    if pack_u > 0.80:
        out.append(
            f"Pack is the bottleneck (pack utilisation P50 {100 * pack_u:.0f}%, "
            f"queue peaks at {bott['pack_queue_peak_clock_p50']} with P50 peak "
            f"{bott['pack_queue_peak']['p50']:.0f} orders): consider adding a "
            f"packer or moving a flex worker to pack before the peak.")
    if pick_u > 0.85:
        out.append(
            f"Pick utilisation is high (P50 {100 * pick_u:.0f}%): consider "
            f"adding a picker or starting the next wave earlier.")
    if bott["congestion_total_min"] > 30.0:
        top = bott["congestion_top_segments"]
        seg_txt = top[0]["segment"] if top else "n/a"
        where = ("at cross-aisle segment entries" if seg_txt == "cross"
                 else f"in segment {seg_txt}")
        out.append(
            f"Aisle congestion costs {bott['congestion_total_min']:.0f} min of "
            f"waiting across {base['n']} replications, concentrated {where}: "
            f"consider staggering wave releases into that area.")
    stock_p50 = bott["stockout_blocked_order_min"]["p50"]
    if stock_p50 > 500.0:
        out.append(
            f"Stock-outs block {stock_p50:.0f} order-minutes (P50): raise the "
            f"replenishment trigger or add flex replenishment cover.")
    truck_lines = []
    for tid, info in sorted(base.get("trucks", {}).items()):
        p90 = info["late_missed"]["p90"]
        if p90 >= 5.0:
            truck_lines.append(
                f"{tid} carries P90 {p90:.0f} late-or-missed orders")
    if truck_lines:
        out.append("SLA risk by truck: " + "; ".join(truck_lines) + ".")
    return out


def rehearse(spec, policy_source: str, n_reps: int = 20,
             staffing=None, *, procs: int = 4,
             label: str = "") -> dict:
    """Rehearse one day: stochastic replications plus staffing grid.

    ``spec`` is a DCScenarioSpec, spec dict or ``'family:seed[@layout]'``
    string; replication seeds are derived deterministically from it.
    ``staffing`` is None, a ``{'pickers': (lo, hi), 'packers': (lo, hi)}``
    dict or a ``'pickers=8-12,packers=3-5'`` string. Headcount above the base
    roster arrives as temps; headcount below it is taken off the roster with
    ``roster_remove``, so every cell keeps the daily random absences.
    Regular wages of extra
    staff are part of ``total_cost``/``cost_per_order``, so the staffing
    trade-off is real.
    """
    spec_dict = normalise_spec(spec)
    rep_dicts = _rep_spec_dicts(spec_dict, n_reps)
    base_entries = evaluate_cells(policy_source, rep_dicts, procs=procs,
                                  want_detail=True, label=label)
    base = summarise_entries(base_entries)
    grid_spec = parse_staffing(staffing)
    grid: list[dict] = []
    for cell in staffing_cells(grid_spec):
        over = staffing_overrides(spec_dict.get("overrides", {}), cell)
        cell_dicts = []
        for rep in rep_dicts:
            rep_cell = copy.deepcopy(rep)
            rep_cell["overrides"] = over
            cell_dicts.append(rep_cell)
        cell_entries = evaluate_cells(policy_source, cell_dicts,
                                      procs=procs, want_detail=True,
                                      label=label)
        cell_summary = summarise_entries(cell_entries)
        grid.append({
            "pickers": cell["pickers"],
            "packers": cell["packers"],
            "summary": cell_summary["summary"],
            "trucks": cell_summary["trucks"],
            "bottlenecks": cell_summary["bottlenecks"],
        })
    recommended = None
    meets = False
    if grid:
        recommended, meets = pick_recommended_cell(grid)
    recommendations = build_recommendations(base, grid, recommended, meets)
    return {
        "spec": spec_dict,
        "policy_label": label or "dc_policy",
        "n_reps": int(n_reps),
        "rep_seeds": rep_seeds(spec_dict, n_reps),
        "staffing_request": grid_spec,
        "base": base,
        "staffing_grid": grid,
        "recommendation": ({
            "pickers": recommended["pickers"],
            "packers": recommended["packers"],
            "meets_target": meets,
        } if recommended is not None else None),
        "recommendations": recommendations,
    }


def report_name(report: dict) -> str:
    """File stem for a report, e.g. normal_101_classic_1block_U_r20."""
    spec = report.get("spec", {})
    raw = f"{spec.get('family', 'day')}_{spec.get('seed', 0)}_" \
        f"{spec.get('layout', 'layout')}_r{report.get('n_reps', 0)}"
    stem = re.sub(r"[^A-Za-z0-9]+", "_", raw).strip("_")
    return stem or "rehearsal"


# --------------------------------------------------------------------------
# HTML report (self-contained: tables + inline SVG, no external URLs)
# --------------------------------------------------------------------------

def _svg_bars(values: list[float], labels: list[str], width: int = 560,
              height: int = 150, color: str = "#2a7fbf",
              marker: float | None = None, marker_label: str = "",
              unit: str = "", tick_step: int = 1, xlabel: str = "") -> str:
    """Vertical bar chart with x tick labels, a y-max label and a marker line."""
    top = max(values + ([marker] if marker is not None else [])) or 1.0
    n = max(len(values), 1)
    bw = width / n
    parts = [f'<svg width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" role="img">']
    parts.append(f'<text x="4" y="12" font-size="10" fill="#555">'
                 f'max {top:.1f}{unit}</text>')
    for i, val in enumerate(values):
        frac = val / top if top > 0 else 0.0
        h = max(2.0, frac * (height - 44))
        x = i * bw + 1
        y = height - 34 - h
        parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw - 2:.1f}" '
            f'height="{h:.1f}" fill="{color}"><title>{labels[i]}: '
            f'{val:.2f}{unit}</title></rect>')
        if i % max(int(tick_step), 1) == 0:
            parts.append(
                f'<text x="{x + (bw - 2) / 2:.1f}" y="{height - 22:.1f}" '
                f'font-size="9" fill="#555" text-anchor="middle">'
                f'{labels[i]}</text>')
    if marker is not None and top > 0:
        y = height - 34 - (marker / top) * (height - 44)
        parts.append(
            f'<line x1="0" y1="{y:.1f}" x2="{width}" y2="{y:.1f}" '
            f'stroke="#c0392b" stroke-width="1.5" stroke-dasharray="4 3"/>')
        if marker_label:
            parts.append(
                f'<text x="{width - 4:.1f}" y="{y - 4:.1f}" font-size="10" '
                f'fill="#c0392b" text-anchor="end">{marker_label}</text>')
    parts.append(
        f'<line x1="0" y1="{height - 34}" x2="{width}" y2="{height - 34}" '
        f'stroke="#333"/>')
    if xlabel:
        parts.append(
            f'<text x="{width - 4:.1f}" y="{height - 8:.1f}" font-size="10" '
            f'fill="#555" text-anchor="end">{xlabel}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _svg_scatter(points: list[tuple[float, float, str, bool]],
                 width: int = 560, height: int = 220,
                 hline: float | None = None) -> str:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    x0, x1 = (min(xs), max(xs)) if xs else (0.0, 1.0)
    y0, y1 = (min(ys), max(ys)) if ys else (0.0, 1.0)
    if hline is not None:
        y0 = min(y0, hline)
        y1 = max(y1, hline)
    if x1 - x0 < 1e-9:
        x0, x1 = x0 - 0.5, x1 + 0.5
    if y1 - y0 < 1e-9:
        y0, y1 = y0 - 0.01, y1 + 0.01
    pad = 34

    def px(x: float) -> float:
        return pad + (x - x0) / (x1 - x0) * (width - 2 * pad)

    def py(y: float) -> float:
        return (height - pad) - (y - y0) / (y1 - y0) * (height - 2 * pad)

    parts = [f'<svg width="{width}" height="{height}" '
             f'viewBox="0 0 {width} {height}" role="img">']
    parts.append(f'<line x1="{pad}" y1="{pad - 8}" x2="{pad}" y2="{height - pad}"'
                 f' stroke="#333"/>')
    parts.append(f'<line x1="{pad}" y1="{height - pad}" x2="{width - 8}" '
                 f'y2="{height - pad}" stroke="#333"/>')
    if hline is not None:
        parts.append(
            f'<line x1="{pad}" y1="{py(hline):.1f}" x2="{width - 8}" '
            f'y2="{py(hline):.1f}" stroke="#c0392b" stroke-width="1.2" '
            f'stroke-dasharray="5 3"><title>98% target</title></line>')
    for x, y, name, hot in points:
        fill = "#c0392b" if hot else "#2a7fbf"
        rad = 6 if hot else 4
        parts.append(
            f'<circle cx="{px(x):.1f}" cy="{py(y):.1f}" r="{rad}" '
            f'fill="{fill}"><title>{name}: ${x:.2f}/order, '
            f'{100 * y:.1f}%</title></circle>')
        parts.append(
            f'<text x="{px(x) + 7:.1f}" y="{py(y) + 3:.1f}" font-size="9" '
            f'fill="#222">{name}</text>')
    parts.append(f'<text x="{width - 8}" y="{height - 8}" font-size="10" '
                 f'text-anchor="end">P50 cost/order ($)</text>')
    parts.append(f'<text x="8" y="{pad - 12}" font-size="10">P10 on-time</text>')
    parts.append("</svg>")
    return "".join(parts)


def _summary_table(summary: dict) -> str:
    rows = []
    # (label, scale, prefix, suffix, decimals)
    labels = {
        "on_time_rate": ("On-time rate", 100.0, "", "%", 1),
        "n_unshipped": ("Unshipped (due today)", 1.0, "", "", 1),
        "overtime_hours": ("Overtime hours", 1.0, "", " h", 2),
        "cost_per_order": ("Total cost / order", 1.0, "$", "", 2),
        "lines_per_picker_hour": ("Lines / picker hour", 1.0, "", "", 1),
    }
    for key, (name, scale, pre, suf, nd) in labels.items():
        info = summary.get(key, {})
        rows.append(
            "<tr><td>{}</td><td>{}{:.{nd}f}{}</td><td>{}{:.{nd}f}{}</td>"
            "<td>{}{:.{nd}f}{}</td><td>{}{:.{nd}f}{}</td></tr>".format(
                name, pre, scale * info.get("p10", 0.0), suf,
                pre, scale * info.get("p50", 0.0), suf,
                pre, scale * info.get("p90", 0.0), suf,
                pre, scale * info.get("mean", 0.0), suf, nd=nd))
    return ("<table><tr><th>Metric</th><th>P10</th><th>P50</th><th>P90</th>"
            "<th>Mean</th></tr>" + "".join(rows) + "</table>")


def render_html(report: dict) -> str:
    """Render a self-contained HTML page for a rehearsal report."""
    stem = report_name(report)
    spec = report.get("spec", {})
    base = report.get("base", {})
    grid = report.get("staffing_grid", [])
    rec = report.get("recommendation")
    css = ("body{font-family:sans-serif;max-width:1000px;margin:24px auto;"
           "padding:0 16px;color:#222}table{border-collapse:collapse;"
           "margin:12px 0}th,td{border:1px solid #bbb;padding:4px 10px;"
           "text-align:right}th{background:#eee}td:first-child,th:first-child"
           "{text-align:left}.rec{background:#f4f8ff;border-left:4px solid "
           "#2a7fbf;padding:8px 12px;margin:8px 0}h1,h2{color:#123}")
    parts = [f"<!DOCTYPE html><html><head><meta charset='utf-8'>"
             f"<title>Rehearsal {stem}</title><style>{css}</style></head>"
             f"<body><h1>Shift rehearsal: {stem}</h1>"]
    parts.append(
        f"<p>Spec <b>{spec.get('family', '?')}:{spec.get('seed', '?')}@"
        f"{spec.get('layout', '?')}</b>, policy "
        f"<b>{report.get('policy_label', '?')}</b>, "
        f"{report.get('n_reps', 0)} replications.</p>")
    parts.append("<h2>Service and cost (base staffing)</h2>")
    parts.append(_summary_table(base.get("summary", {})))
    on_vals = [100.0 * float(v)
               for v in base.get("rep_on_time_rate", [])]
    if on_vals:
        parts.append("<h3>On-time distribution across replications</h3>")
        parts.append(_svg_bars(
            on_vals, [f"rep {i}" for i in range(len(on_vals))],
            marker=100.0 * base["summary"]["on_time_rate"]["p50"],
            marker_label=(f"P50 "
                          f"{100.0 * base['summary']['on_time_rate']['p50']:.1f}%"),
            unit="%", xlabel="replication"))
    parts.append("<h2>SLA risk by truck (late or missed)</h2>")
    rows = []
    for tid, info in sorted(base.get("trucks", {}).items()):
        late = info.get("late_missed", {})
        rows.append(
            f"<tr><td>{tid}</td><td>{late.get('mean', 0.0):.1f}</td>"
            f"<td>{late.get('p90', 0.0):.1f}</td>"
            f"<td>{info.get('shipped_mean', 0.0):.0f}</td></tr>")
    parts.append("<table><tr><th>Truck</th><th>Mean late/missed</th>"
                 "<th>P90 late/missed</th><th>Mean shipped</th></tr>"
                 + "".join(rows) + "</table>")
    bott = base.get("bottlenecks", {})
    parts.append("<h2>Bottlenecks</h2>")
    parts.append(
        f"<p>Pick utilisation P50 {100 * bott.get('utilisation', {}).get('pick', {}).get('p50', 0.0):.0f}%, "
        f"pack utilisation P50 {100 * bott.get('utilisation', {}).get('pack', {}).get('p50', 0.0):.0f}%; "
        f"pack-queue peak P50 {bott.get('pack_queue_peak', {}).get('p50', 0.0):.0f} orders at "
        f"{bott.get('pack_queue_peak_clock_p50', '?')}; congestion total "
        f"{bott.get('congestion_total_min', 0.0):.1f} min; stock-out blocked "
        f"(P50) {bott.get('stockout_blocked_order_min', {}).get('p50', 0.0):.0f} order-min.</p>")
    tod = base.get("queue_by_tod", [])
    if tod:
        parts.append("<h3>Pack queue by time of day (P50 peak per 30-min bin)</h3>")
        parts.append(_svg_bars(
            [float(b.get("p50_peak", 0.0)) for b in tod],
            [str(b.get("clock", "")) for b in tod], color="#3aa655",
            tick_step=3, xlabel="time of day", unit=" orders"))
    if grid:
        parts.append("<h2>Staffing grid</h2>")
        grows = []
        for cell in grid:
            ssum = cell["summary"]
            hot = (rec is not None and cell["pickers"] == rec["pickers"]
                   and cell["packers"] == rec["packers"])
            grows.append(
                f"<tr><td>{cell['pickers']} x {cell['packers']}</td>"
                f"<td>{100 * _cell_gate_values(cell)[0]:.1f}%</td>"
                f"<td>{100 * _cell_gate_values(cell)[1]:.2f}%</td>"
                f"<td>${ssum['cost_per_order']['p50']:.2f}</td>"
                f"<td>{'recommended' if hot else ''}</td></tr>")
        parts.append("<table><tr><th>Pickers x packers</th><th>P10 on-time</th>"
                     "<th>P90 unshipped rate</th><th>P50 cost/order</th><th></th></tr>"
                     + "".join(grows) + "</table>")
        pts = [(_cell_gate_values(c)[2],
                _cell_gate_values(c)[0],
                f"{c['pickers']}x{c['packers']}",
                rec is not None and c["pickers"] == rec["pickers"]
                and c["packers"] == rec["packers"]) for c in grid]
        parts.append("<h3>Cost vs staffing frontier</h3>")
        parts.append(_svg_scatter(pts, hline=0.98))
    parts.append("<h2>Recommendations</h2>")
    for line in report.get("recommendations", []):
        parts.append(f"<div class='rec'>{line}</div>")
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    parts.append(
        f"<hr><p><small>Generated {generated}; "
        f"{report.get('n_reps', 0)} stochastic replications per staffing "
        f"cell; regular wages of extra staff are included in total cost, "
        f"headcount below the base roster is taken off the roster "
        f"(roster_remove) so every cell keeps random absences, "
        f"so staffing trade-offs are real. Staffing target: on-time "
        f"&gt;= 98 % on 90 % of days (P10 on-time &gt;= 98 %) "
        f"with P90 unshipped rate &lt;= 0.5 %.</small></p>")
    parts.append("</body></html>")
    return "".join(parts)


def save_report(report: dict, out_dir: str) -> dict[str, str]:
    """Write <name>.json and <name>.html; return paths."""
    os.makedirs(out_dir, exist_ok=True)
    stem = report_name(report)
    json_path = os.path.join(out_dir, stem + ".json")
    html_path = os.path.join(out_dir, stem + ".html")
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    with open(html_path, "w", encoding="utf-8") as handle:
        handle.write(render_html(report))
    return {"json": json_path, "html": html_path}


def rerank_saved_report(json_path: str) -> dict:
    """Recompute a saved report's recommendation without re-simulating.

    Loads the report JSON at ``json_path``, re-runs
    :func:`pick_recommended_cell` and :func:`build_recommendations` on the
    stored ``base`` and ``staffing_grid`` summaries, then rewrites both the
    ``.json`` and the sibling ``.html`` file. Returns the updated report.

    Raises ValueError when a grid cell lacks
    ``summary['on_time_rate']['p10']`` (or the other gated percentiles).
    """
    with open(json_path, encoding="utf-8") as handle:
        report = json.load(handle)
    base = report.get("base") or {}
    grid = list(report.get("staffing_grid") or [])
    for cell in grid:
        _cell_gate_values(cell)
    recommended = None
    meets = False
    if grid:
        recommended, meets = pick_recommended_cell(grid)
    report["recommendation"] = (
        {
            "pickers": recommended["pickers"],
            "packers": recommended["packers"],
            "meets_target": meets,
        }
        if recommended is not None
        else None
    )
    report["recommendations"] = build_recommendations(
        base, grid, recommended, meets)
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, sort_keys=True)
    if str(json_path).lower().endswith(".json"):
        html_path = str(json_path)[:-len(".json")] + ".html"
    else:
        html_path = str(json_path) + ".html"
    with open(html_path, "w", encoding="utf-8") as handle:
        handle.write(render_html(report))
    return report


def main(argv: list[str] | None = None) -> int:
    """CLI: python -m opsr.dc.rehearsal --spec ... --policy ... --out DIR."""
    parser = argparse.ArgumentParser(description="DC pre-shift rehearsal")
    parser.add_argument("--spec", required=True,
                        help="family:seed[@layout], e.g. normal:101")
    parser.add_argument("--policy", default="template",
                        help="policy nickname or path to a .py file")
    parser.add_argument("--reps", type=int, default=20)
    parser.add_argument("--staffing", default="",
                        help="'pickers=8-12,packers=3-5' (empty = base only; "
                        "below-base headcount uses roster_remove so random "
                        "absences still apply)")
    parser.add_argument("--out", default="results/rehearsal")
    parser.add_argument("--procs", type=int, default=4)
    parser.add_argument("--label", default="")
    args = parser.parse_args(argv)
    label, source = resolve_policy_source(args.policy)
    report = rehearse(args.spec, source, n_reps=args.reps,
                      staffing=args.staffing or None, procs=args.procs,
                      label=args.label or label)
    paths = save_report(report, args.out)
    print(f"wrote {paths['json']}")
    print(f"wrote {paths['html']}")
    rec = report.get("recommendation")
    if rec is not None:
        print(f"recommendation: {rec['pickers']} pickers x "
              f"{rec['packers']} packers "
              f"(meets_target={rec['meets_target']})")
    for line in report.get("recommendations", []):
        print(f"- {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
