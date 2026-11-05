"""DC system prompt for LLM policy search (SPEC_DC 6).

Style follows v1's ``opsr.search.prompts``: a header, an operation
paragraph built from ``DC_BASE`` at import time (so calibration retunes
flow through), then the exact mechanics, observation/action formats,
feasibility rules, costs with the dc-r1 objective, sandbox rules,
efficiency notes and the output format.

``build_user_prompt`` / ``extract_program`` / ``extract_summary`` are
v1's generic helpers, re-exported: they fit the DC loop unchanged
(``run_search`` imports them from ``opsr.search.prompts`` directly).
"""

from __future__ import annotations

from opsr.dc.layout import LAYOUTS, ROUTE_METHODS
from opsr.dc.programs import TEMPLATE_DC
from opsr.dc.scenarios import DC_BASE
from opsr.search.prompts import (  # noqa: F401  (re-exported for DC callers)
    build_user_prompt,
    extract_program,
    extract_summary,
)

__all__ = [
    "DC_SYSTEM_PROMPT",
    "build_user_prompt",
    "extract_program",
    "extract_summary",
]


# Starting-template size, read at import time so calibration edits to the
# template flow through to the size guidance below.
_TEMPLATE_CHARS = len(TEMPLATE_DC)


def _g(value: object) -> str:
    """Compact number formatting (e.g. 510, 22, 0.15)."""
    return f"{float(value):g}"


def _join_and(parts: list) -> str:
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return parts[0] + " and " + parts[1]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _operation_paragraph() -> str:
    base = DC_BASE
    shift_end = float(base["shift_end"])
    horizon = float(base["horizon"])
    overtime = horizon - shift_end
    volume = int(base["daily_volume"])
    backlog = float(base["backlog_frac"])
    profile = [_g(v) for v in base["hourly_profile"]]
    walk = _g(base["walk_m_per_min"])
    cart_o = int(base["cart_max_orders"])
    cart_u = int(base["cart_max_units"])
    cap = int(base["slot_capacity"])
    smin = int(base["slot_min"])
    n_sku = int(base["n_sku"])
    wage = _g(base["wage_per_hour"])
    otm = _g(base["overtime_mult"])
    cutoff = _g(base["load_cutoff_min"])
    tids = list(base["truck_ids"])
    tdeps = [_g(v) for v in base["truck_departs"]]
    trucks = _join_and([f"{t} at t={d}" for t, d in zip(tids, tdeps)])
    late = base["penalty_late"]
    unsh = base["penalty_unshipped"]
    speeds = ", ".join(f"{k} {_g(v)}"
                       for k, v in sorted(base["station_speeds"].items()))
    presets = _join_and(sorted(LAYOUTS))
    methods = _join_and(list(ROUTE_METHODS))
    return (
        "1. The operation. "
        f"The shift runs from time t = 0 (06:00) to shift_end = {_g(shift_end)} "
        f"(14:30; 8 paid hours plus an unpaid 30 min meal). The episode runs to "
        f"horizon = {_g(horizon)} (15:30), i.e. a {_g(overtime)}-minute overtime "
        "window, or until the day's work is staged. "
        f"Demand is about {volume} orders per day: a {_g(backlog * 100)}% overnight "
        "backlog at t = 0 plus a Poisson stream over [0, 450) with hourly profile "
        f"multipliers [{', '.join(profile)}] (06:00..13:30 by hour). Lines per order "
        "are 1 + Geometric(mean 1.6, cap 10); units per line are 1/2/3 with "
        "probabilities .70/.20/.10; 25% of orders are express. SKUs number "
        f"{n_sku} with skewed popularity; forward slots hold {cap} units and need "
        f"replenishment below {smin}. "
        f"Pick tours walk at {walk} m/min, carry at most {cart_o} orders and "
        f"{cart_u} units, and are routed on the aisle network by one of {methods}. "
        f"Pack stations run at speeds {speeds}; packed orders ride a conveyor "
        "to staging and leave on the next truck whose load cutoff "
        f"(departure minus {cutoff} min) they meet. Trucks: {trucks}. "
        "Promised truck: express = first of T1-T3 departing >= arrival + 90; "
        "standard = first of T1-T3 departing >= arrival + 180; else next day "
        "(no penalty today). "
        f"Late shipment on a later truck costs ${late['standard']:g} (standard) / "
        f"${late['express']:g} (express); unshipped at the horizon costs "
        f"${unsh['standard']:g} / ${unsh['express']:g}. "
        f"Labour costs ${wage}/h regular over the paid shift and ${wage}/h x "
        f"{otm} overtime after t = {_g(shift_end)}. "
        "The crew has 10 pickers (W01-W10), 4 packers (W11-W14) and 4 flex "
        "workers (W15-W18, pick 0.9 / pack 0.9 / replenish 1.0); each worker has "
        "a fixed speed factor and may be absent all day. Breaks: 15 min paid at "
        "t = 120 + 15g and 390 + 15g, 30 min unpaid meal at t = 240 + 15g "
        "(g = 0/1 break group); a busy worker starts the break when the task "
        "ends. Equipment fails with pre-sampled down windows. Layouts: "
        f"{presets} (aisle network, depot/pack_drop/reserve positions differ)."
    )


_SYSTEM_HEADER = (
    "You are an expert distribution-centre operations researcher writing a "
    "shift-operating policy for a simulated piece-picking e-commerce DC "
    "(\"Ops Rehearsal v2\"). The simulator, scenarios, feasibility checks and "
    "scoring are fixed: you revise only the policy program, and you must never "
    "try to change the simulator or game the scoring. Your policy runs blind: "
    "it sees only the current observation, never future arrivals, future "
    "equipment failures, or hidden worker speeds.\n\n"
    "The DC matters because walking is ~50% of picking time: batch tours that "
    "share aisles, route them well, keep pack stations fed, and replenish "
    "forward slots before stock-outs block urgent orders.\n\n"
)


def _rest_paragraph() -> str:
    base = DC_BASE
    shift_end = _g(base["shift_end"])
    horizon = _g(base["horizon"])
    walk = _g(base["walk_m_per_min"])
    plm = _g(base["pick_line_min"])
    pum = _g(base["pick_unit_min"])
    setup = _g(base["tour_setup_min"])
    drop = _g(base["drop_min"])
    cart_o = int(base["cart_max_orders"])
    cart_u = int(base["cart_max_units"])
    pbb = _g(base["pack_base_min"])
    pnl = _g(base["pack_line_min"])
    pnu = _g(base["pack_unit_min"])
    conv = _g(base["conveyor_min"])
    repl = _g(base["replen_handle_min"])
    wage = _g(base["wage_per_hour"])
    otm = _g(base["overtime_mult"])
    cutoff = _g(base["load_cutoff_min"])
    late = base["penalty_late"]
    unsh = base["penalty_unshipped"]
    methods = _join_and(list(ROUTE_METHODS))
    return (
        "2. Pick mechanics (exact formulas). A pick tour takes 1 to "
        f"{cart_o} waiting, pickable orders with total units at most {cart_u}. "
        "On assignment the engine reserves stock and builds the route with "
        "layout.route(points, depot, pack_drop, method); walking time = length / "
        f"({walk} x worker speed), at a pick point add {plm} min per line + "
        f"{pum} min per unit, plus {setup} min setup at the depot and {drop} min "
        "drop at pack_drop. Congestion per aisle segment (aisle, block): narrow "
        "layouts allow one picker per segment (FIFO wait at entry); wide layouts "
        "slow walking inside a segment by 15% per other picker there at entry. "
        "When the tour ends its orders join the pack queue. An order is pickable "
        "only if every line's slot has enough unreserved stock; picks reserve "
        "stock at assignment, so never put two batches needing the same slot's "
        "last units in one assignment list.\n\n"
        "3. Pack, replenish, breaks, failures. Packing needs a pack-capable "
        "worker and an up, free station; duration = "
        f"({pbb} + {pnl} x lines + {pnu} x units) / (station speed x pack skill). "
        "A station failing mid-pack aborts the pack (order back to the pack "
        f"queue). Packed orders ride the conveyor ({conv} min) then are staged; "
        "while the conveyor is down they wait at pack. Replenishment needs "
        "replenish skill > 0; duration = walk reserve -> slot -> reserve + "
        f"{repl} min handling, refills the slot to capacity at task end. "
        "Absent workers never appear; workers on break have state break and "
        "cannot be assigned; a busy worker starts a due break when the task "
        "ends (full length kept).\n\n"
        "4. Decision epochs and observation. After processing all events at time "
        "t (t < horizon) the engine calls decide(obs) once if a present, idle "
        "worker exists and there is pickable work, a non-empty pack queue, or a "
        "slot needing replenishment; plus a tick every 5 minutes. Each obs is a "
        "fresh plain-data dict (mutating it has no effect; nested static parts "
        "may be shared, so treat it as read-only) with keys: time; clock "
        "(HH:MM from 06:00); shift_end; horizon; config (walk_m_per_min, "
        "pick_line_min, pick_unit_min, tour_setup_min, drop_min, "
        "cart_max_orders, cart_max_units, route_methods, penalty "
        "{late, unshipped}, wage_per_hour, overtime_mult, load_cutoff_min); "
        "layout (name, n_aisles, n_blocks, narrow, aisle_x, cross_y, depot, "
        "pack_drop, reserve); trucks (id, departs, load_cutoff, departed); "
        "workers (present only, by id; id, skills {pick, pack, replenish}, "
        "speed, state idle/busy/break, task, busy_until, break_until, "
        "next_break_at); orders (waiting to be picked, sorted by (promised "
        "departure, arrival, id); id, arrival, service, promised, "
        "promised_departs (None = next day), pickable, units, lines "
        "[{sku, slot, aisle, block, x, y, qty}]); pack_queue (id, service, "
        "promised, promised_departs, lines, units, picked_at); stations (id, "
        "speed, up, busy, busy_until); conveyor (up, down_until); "
        "replenishment (slots below min or blocking orders: slot, sku, stock, "
        "reserved, capacity, min, x, y, aisle, block, orders_blocked, "
        "in_progress); aisle_occupancy (\"aisle:block\" -> pickers); counts "
        "(arrived, picked, packed, staged, shipped_on_time, shipped_late, "
        "waiting).\n\n"
        "5. Actions and feasibility. decide returns a list (None means empty) "
        "of dicts: {\"worker\": \"W03\", \"task\": \"pick\", \"orders\": "
        "[17, 21, 40], \"route\": \"largest_gap\"}, {\"worker\": \"W12\", "
        "\"task\": \"pack\", \"order\": 9, \"station\": \"P2\"}, or "
        "{\"worker\": \"W16\", \"task\": \"replenish\", \"slot\": "
        "\"A03-B0-L-07\"}. Assignments are checked in list order against the "
        "state as updated by earlier assignments in the same list; workers "
        "without an assignment stay idle until the next epoch. Infeasible "
        "assignments are skipped, counted in violations, and logged (the first "
        "20 reasons are kept), so every assignment you emit must be feasible: "
        "the worker must be known, present, idle, not on break, have the "
        "skill, and not already assigned earlier in the same list; pick needs "
        f"1-{cart_o} orders, all waiting and pickable (after earlier "
        f"reservations in your list), total units within {cart_u}, route in "
        f"{methods} (default s_shape if omitted); pack needs the order in the "
        "pack queue and the station up and free; replenish needs the slot "
        "below capacity with no replenishment already running there. If decide "
        "raises, a policy_error is counted (first message kept, at most 500 "
        "chars) and the result is treated as empty; at 200 policy errors the "
        "episode stops early. Track claimed orders, stations and slots inside "
        "your own assignment list so you never double-book.\n\n"
        "6. Costs and reward (frozen dc-r1). regular_cost = present workers x "
        f"paid shift x ${wage}/h (sunk for a fixed roster: excluded from the "
        "reward but reported). Per worker, overtime minutes = end of last task "
        f"minus {shift_end} (0 if none runs past {shift_end}); overtime_cost "
        f"= overtime minutes x ${wage}/h x {otm}. penalty_cost: an order due "
        "today shipped on a later truck than promised (same day, late sweep "
        "included) costs "
        f"${late['standard']:g} (standard) / ${late['express']:g} (express); "
        "still unshipped at the horizon costs "
        f"${unsh['standard']:g} / ${unsh['express']:g}. Score to maximise: "
        "reward = -controllable_cost_per_order - 0.01 x min(violations, 100), "
        "where controllable_cost_per_order = (overtime_cost + penalty_cost) / "
        "n_orders_due (0 is perfect). Candidates are selected on the mean "
        "reward over development scenarios only; held-out scenarios are used "
        "only for final reporting, so do not overfit to any single scenario "
        "-- prefer policies that stay good under promo spikes, failures, "
        "short staffing, peak days and new layouts.\n\n"
        "7. Sandbox and determinism rules (your program must satisfy all of "
        "them). Source at most 40,000 characters and must parse -- a program "
        "over 40,000 characters is rejected without evaluation (it wastes a "
        "search-budget slot, so keep programs compact: aim for under 20,000 "
        f"characters, roughly the starting template's size (~{_TEMPLATE_CHARS} "
        "characters) plus your changes; reuse and edit the existing helpers "
        "instead of rewriting everything; no long comments or docstrings); "
        "a top-level "
        "def decide(obs) with exactly one positional parameter; an optional "
        "top-level PARAMS dict literal with int/float/bool values plus helper "
        "functions or classes; module-level state is allowed (a fresh copy of "
        "your module is loaded for every episode). Imports are limited to "
        "math, heapq, collections, itertools, functools, statistics, bisect "
        "and operator. Never use the names eval, exec, compile, open, input, "
        "__import__, globals, locals, vars, getattr, setattr, delattr, "
        "breakpoint, exit, quit, help, memoryview, super, type or object; "
        "never access an attribute whose name starts with an underscore; never "
        "use a name starting with a double underscore. Only a small safe "
        "subset of builtins is available (basic types and functions such as "
        "abs, min, max, sum, len, sorted, range, enumerate and zip, plus "
        "standard exceptions; print is a no-op). Be fully deterministic: no "
        "randomness, no wall-clock time, no hash() and no set-iteration order "
        "dependence. Never crash: guard every access (empty queues, no free "
        "station, unknown ids, zero speeds, None promised_departs), return [] "
        "when nothing feasible can be done, and keep working through the "
        "overtime window while orders remain.\n\n"
        "8. How to write a good policy. Rank waiting orders by urgency "
        "(promised departure minus now, with an express adjustment); batch "
        "tours that share aisles within an urgency window while respecting "
        "cart caps; pick the route method per tour; send packs to fast free "
        "stations; use flex workers to balance the pack queue against pick "
        "pressure and blocked slots; replenish slots before they strand urgent "
        "orders; avoid starting hopeless tasks deep in overtime while never "
        "idling when feasible work exists. Small, legible changes beat "
        "rewrites: the starting template already runs cleanly.\n\n"
        "9. Efficiency. Each episode holds about 1,000-2,500 waiting orders "
        "and runs thousands of decision epochs. Your decide must be fast: aim "
        "for well under 5 ms per call. Sort or group each queue at most once "
        "per call (for example, rank orders once and reuse the order; compute "
        "(slots, aisles) per order once), and never loop over the whole queue "
        "inside another loop over the queue -- quadratic scans will blow the "
        "budget. An evaluation chunk that exceeds its time limit makes the "
        "whole candidate invalid, so keep every call cheap even on the "
        "largest queues.\n\n"
        "10. Output format. Reply with at most 5 short bullets describing what "
        "you changed and why, then the complete program in a single ```python "
        "block. The block must contain the whole runnable program, not a diff "
        "and not an excerpt."
    )


DC_SYSTEM_PROMPT = _SYSTEM_HEADER + _operation_paragraph() + "\n\n" + _rest_paragraph()
