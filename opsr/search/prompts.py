"""System prompt, user-prompt builder and code extraction (SPEC 6.2)."""

from __future__ import annotations

import re

from opsr.sim import scenarios as _scenarios


def _fmt_float(value: object) -> str:
    """Format a float constant as stored (e.g. 3.0, 0.5)."""
    return str(float(value))


def _fmt_g(value: object) -> str:
    """Compact number formatting for counts/minutes (e.g. 480, 0.7)."""
    return f"{float(value):g}"


def _join_and(parts: list) -> str:
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return parts[0] + " and " + parts[1]
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _profile_segments() -> list:
    """Detect [(start, end, value)] of the demand profile multiplier.

    Probes ``opsr.sim.scenarios._profile`` across ``[0, arrival_end)`` so the
    prompt tracks calibration. Falls back to the SPEC values when probing
    fails.
    """
    try:
        prof = _scenarios._profile
        arrival_end = float(_scenarios.BASE["arrival_end"])
        n = int(arrival_end)
        if n <= 0:
            raise ValueError("bad arrival_end")
        values = [float(prof(t + 0.5)) for t in range(n)]
        segments: list = []
        start = 0
        current = values[0]
        for t in range(1, n):
            if values[t] != current:
                segments.append((float(start), float(t), current))
                start = t
                current = values[t]
        segments.append((float(start), arrival_end, current))
        return segments
    except Exception:
        return [(0.0, 120.0, 0.7), (120.0, 300.0, 1.2), (300.0, 450.0, 0.9)]


def _operation_paragraph() -> str:
    base = _scenarios.BASE
    travel = dict(base["travel"])
    sla = dict(base["sla"])
    weight = dict(base["weight"])
    zone_mix = dict(base["zone_mix"])
    shift_len = float(base["shift_len"])
    arrival_end = float(base["arrival_end"])
    horizon = float(base["horizon"])
    overtime = horizon - shift_len
    hours = shift_len / 60.0
    base_rate = float(base["base_rate"])
    express_share = float(base["express_share"])

    zone_ids = sorted(travel)
    n_zones = len(zone_ids)
    zone_word = "three" if n_zones == 3 else str(n_zones)
    zones_list = _join_and(zone_ids)
    travel_times = _join_and([_fmt_float(travel[z]) for z in zone_ids])

    segments = _profile_segments()
    profile_parts = [
        f"{_fmt_g(v)} on [{_fmt_g(s)}, {_fmt_g(e)})" for (s, e, v) in segments
    ]
    profile_text = _join_and(profile_parts)

    mix_text = " / ".join(f"{z} {zone_mix[z]:.2f}" for z in zone_ids)

    pct_express = _fmt_g(express_share * 100.0)
    pct_standard = _fmt_g((1.0 - express_share) * 100.0)
    sla_express = _fmt_g(sla["express"])
    sla_standard = _fmt_g(sla["standard"])
    weight_express = _fmt_float(weight["express"])
    weight_standard = _fmt_float(weight["standard"])

    workers = list(base["workers"])
    pickers = sorted([w for w in workers if w[2] == 0 and w[1] > 0],
                     key=lambda w: w[0])
    packers = sorted([w for w in workers if w[1] == 0 and w[2] > 0],
                     key=lambda w: w[0])
    flex = sorted([w for w in workers if w[1] > 0 and w[2] > 0],
                  key=lambda w: w[0])
    if pickers and packers and flex and len(pickers) + len(packers) + len(flex) == len(workers):
        def _range(ids: list) -> str:
            if len(ids) == 1:
                return ids[0]
            return f"{ids[0]}-{ids[-1]}"

        picker_ids = [w[0] for w in pickers]
        packer_ids = [w[0] for w in packers]
        flex_ids = [w[0] for w in flex]
        workforce_text = (
            f"The workforce has {len(workers)} workers: "
            f"{_range(picker_ids)} are pickers "
            f"(pick_speed {_fmt_float(pickers[0][1])}, pack_speed {_fmt_float(pickers[0][2])}), "
            f"{_range(packer_ids)} are packers "
            f"(pick_speed {_fmt_float(packers[0][1])}, pack_speed {_fmt_float(packers[0][2])}), "
            f"and {_range(flex_ids)} are flex workers "
            f"({_fmt_float(flex[0][1])}, {_fmt_float(flex[0][2])})."
        )
    else:  # pragma: no cover - fallback for unexpected calibrations
        workforce_text = (
            f"The workforce has {len(workers)} workers: "
            + ", ".join(f"{w} (pick_speed {_fmt_float(p)}, pack_speed {_fmt_float(q)})"
                        for (w, p, q) in sorted(workers)) + "."
        )

    stations = list(base["stations"])
    station_parts = [f"{sid} speed {_fmt_float(sp)}" for (sid, sp) in stations]
    stations_text = (f"There are {len(stations)} pack stations: "
                     + ", ".join(station_parts) + ".")

    constants_text = (
        f"Other constants: pick_per_item {_fmt_float(base['pick_per_item'])}, "
        f"pack_base {_fmt_float(base['pack_base'])}, "
        f"pack_per_item {_fmt_float(base['pack_per_item'])}, "
        f"switch_time {_fmt_float(base['switch_time'])}, "
        f"max_batch_orders {int(base['max_batch_orders'])}, "
        f"max_batch_items {int(base['max_batch_items'])}, "
        f"wage_per_hour {_fmt_float(base['wage_per_hour'])}, "
        f"overtime_mult {_fmt_float(base['overtime_mult'])}."
    )

    return (
        "1. The operation. "
        f"The shift runs from time 0 to shift_end = {_fmt_g(shift_len)} minutes "
        f"(an {_fmt_g(hours)}-hour shift starting 08:00). "
        f"Customer orders arrive during [0, {_fmt_g(arrival_end)}). "
        f"The episode runs until horizon = {_fmt_g(horizon)} "
        f"(a {_fmt_g(overtime)}-minute overtime window) or until every order is done, "
        "whichever comes first. Each order flows through the states waiting-pick "
        "-> picking -> waiting-pack -> packing -> done, or is left unfinished when the "
        f"episode ends. There are {zone_word} pick zones {zones_list} with travel times "
        f"per pick trip of {travel_times} minutes. "
        f"Demand averages base_rate {_fmt_float(base_rate)} orders per minute "
        f"with a daily profile multiplier of {profile_text}. "
        f"The zone mix is {mix_text}. "
        "Each order has 1 + min(7, Poisson(1.5)) items. "
        f"{pct_express}% of orders are express (SLA {sla_express} minutes) "
        f"and {pct_standard}% are standard (SLA {sla_standard} minutes); "
        "due = arrival + SLA. "
        f"Order weights are {weight_express} for express and {weight_standard} for standard. "
        "Hidden per-order difficulty factors pick_factor and pack_factor (lognormal, "
        "never shown to your policy) scale task durations. "
        f"{workforce_text} {stations_text} {constants_text}"
    )


_SYSTEM_HEADER = (
    "You are an expert warehouse operations researcher writing a shift-operating "
    "policy for a simulated order-fulfilment warehouse (\"Ops Rehearsal\"). "
    "The simulator, scenarios, feasibility checks and scoring are fixed: you revise "
    "only the policy program, and you must never try to change the simulator or game "
    "the scoring. Your policy runs blind: it sees only the current observation, "
    "never future arrivals, future disruptions, or hidden difficulty factors.\n\n"
)

_SYSTEM_REST = """2. Task mechanics (exact formulas). Pick: a worker takes a batch of 1 to max_batch_orders \
waiting-pick orders, all in the same zone, with total items at most max_batch_items. Duration = \
(travel[zone] + pick_per_item * sum over the batch of (n_items * pick_factor)) / pick_speed, plus \
switch_time if the worker's last_role == "pack". At the end every order in the batch becomes \
waiting-pack with picked_at set to that time. Pack: a worker packs one waiting-pack order at a \
station that is up and free. Duration = (pack_base + pack_per_item * n_items * pack_factor) / \
(station.speed * pack_speed), plus switch_time if the worker's last_role == "pick". At the end \
the order is done; it is on time iff completion <= due. last_role becomes the task's role when the \
task starts (initially None), so switching a worker between pick and pack costs switch_time each way.

3. Disruptions (never announced in advance). Your policy sees only the current observation, so be \
robust rather than clairvoyant: keep queues short before the surge windows, keep a pack station \
free when possible, and never assume a worker or station will still be there later. station_down: \
if the station is packing, that task aborts -- the order returns to waiting-pack (picked_at \
unchanged) and the worker becomes idle at that time; station_up restores the station. \
worker_leave: an idle worker becomes absent immediately; a busy worker finishes the current task \
then becomes absent. worker_return brings an absent worker back as present and idle. Absent \
workers do not appear in observations and cannot be assigned. Scenario families include demand \
surges, station failures or permanent removal, understaffing, mid-shift absences, express-heavy \
mixes and zone shifts. Events at the same time process in the order station_down, station_up, \
worker_leave, worker_return, task completions (in task-start order), arrivals (by id), tick.

4. Decision epochs and observation. After processing all events at time t (t < horizon) the engine \
calls decide(obs) once if at least one present worker is idle AND waiting-pick or waiting-pack is \
non-empty. A tick every 5 minutes (t = 5, 10, ...) re-asks the policy even when nothing else \
happened. The engine applies your assignments, schedules their completions, and continues; it uses \
no randomness. Each obs is a fresh plain-data dict (mutating it has no effect) with keys: time; \
shift_end (480.0); horizon (540.0); config (travel map, pick_per_item, pack_base, pack_per_item, \
switch_time, max_batch_orders, max_batch_items, sla map, wage_per_hour, overtime_mult); workers \
(present workers only, sorted by id; each with id, pick_speed, pack_speed, idle, role \
"pick"/"pack" or None when idle, last_role, busy_until); waiting_pick (sorted by (arrival, id); \
each with id, arrival, due, zone, n_items, priority, weight); waiting_pack (sorted by \
(picked_at, id); same fields plus picked_at); stations (id, speed, up, busy, busy_until); counts \
(arrived, done, on_time, late, picking, packing). pick_factor, pack_factor, future arrivals and \
future disruptions are hidden.

5. Actions and feasibility. decide returns a list (None means empty) of dicts: \
{"worker": "W01", "task": "pick", "orders": [17, 21]} or \
{"worker": "W05", "task": "pack", "order": 9, "station": "S2"}. Assignments are checked in list \
order against the state as updated by earlier assignments in the same list; workers without an \
assignment stay idle until the next epoch. Infeasible assignments are skipped, counted in \
violations, and logged (the first 20 reasons are kept), so every assignment you emit must be \
feasible: it must be a dict with a known task; the worker must be known, present and idle \
(including not already assigned earlier in the same list); pick needs pick_speed > 0, between 1 \
and max_batch_orders orders, every order currently in waiting-pick and not already taken in this \
list, all orders in one zone, and total items within the limit; pack needs pack_speed > 0, the \
order in waiting-pack and not already taken, and the station known, up and free. If decide raises, \
a policy_error is counted (the first message is kept, at most 500 chars) and the result is treated \
as empty; at 200 policy errors the episode stops early with the remaining orders unfinished. Track \
claimed orders and stations inside your own assignment list so you never double-book.

6. Costs and reward (frozen r1). regular_cost = total minutes workers are present during [0, 480) \
times wage_per_hour / 60. Per worker, overtime_minutes = max(0, end_of_last_task - 480), with task \
ends clamped to the episode end (0 if the worker has no task running after 480); overtime_minutes \
is the sum over workers. overtime_cost = overtime_minutes * wage_per_hour / 60 * overtime_mult; \
operating_cost = regular_cost + overtime_cost; overtime_ratio = overtime_cost / regular_cost. The \
score to maximise is reward = weighted_on_time_rate - 0.5 * overtime_ratio - 0.002 * \
min(violations, 50), where weighted_on_time_rate weights express orders 2.0 and standard orders \
1.0. Rates are over all orders of the class (1.0 if the class is empty); cycle times are \
completion - arrival over done orders. Candidates are selected on the mean reward over development \
scenarios only; held-out scenarios are used only for final reporting, so do not overfit to any \
single scenario -- prefer policies that stay good under surges, failures and absences.

7. Sandbox and determinism rules (your program must satisfy all of them). Source at most 40,000 \
characters and must parse; a top-level def decide(obs) with exactly one positional parameter; an \
optional top-level PARAMS dict literal with int/float/bool values plus helper functions or \
classes; module-level state is allowed (a fresh copy of your module is loaded for every episode). \
Imports are limited to math, heapq, collections, itertools, functools, statistics, bisect and \
operator. Never use the names eval, exec, compile, open, input, __import__, globals, locals, \
vars, getattr, setattr, delattr, breakpoint, exit, quit, help, memoryview, super, type or object; \
never access an attribute whose name starts with an underscore; never use a name starting with a \
double underscore. Only a small safe subset of builtins is available (basic types and functions \
such as abs, min, max, sum, len, sorted, range, enumerate and zip, plus standard exceptions; print \
is a no-op). Be fully deterministic: no randomness, no wall-clock time, no hash() and no \
set-iteration order dependence. Never crash: guard every access (empty queues, no free station, \
unknown ids, zero speeds, None roles), return [] when nothing feasible can be done, and keep \
working through the overtime window while orders remain.

8. How to write a good policy. Rank waiting orders by urgency (due minus now, with an express \
adjustment), batch same-zone picks to amortise travel without letting stragglers go late, send \
packs to the fastest free up station, use flex workers to balance the pack queue against pick \
pressure, and avoid starting hopeless tasks deep in overtime while never idling when feasible work \
exists. Small, legible changes beat rewrites: the starting template already runs cleanly.

9. Efficiency. Each episode holds about 1,000 orders and runs a few thousand \
decision epochs, with waiting queues that can exceed 200 orders. Your decide \
must be fast: aim for well under 5 ms per call. Sort or group each queue at \
most once per call (for example, build dicts by zone once and reuse them), \
and never loop over the whole queue inside another loop over the queue -- \
quadratic scans will blow the budget. An evaluation chunk that exceeds its \
time limit makes the whole candidate invalid, so keep every call cheap even \
on the largest queues.

10. Output format. Reply with at most 5 short bullets describing what you changed and why, then the \
complete program in a single ```python block. The block must contain the whole runnable program, \
not a diff and not an excerpt.\
"""

SYSTEM_PROMPT = _SYSTEM_HEADER + _operation_paragraph() + "\n\n" + _SYSTEM_REST


def build_user_prompt(*, parent_source: str, feedback: str | None = None,
                      history: list | None = None, param_only: bool = False,
                      param_bounds: dict | None = None) -> str:
    """Build the user message for one revision call.

    ``history`` is a list of entries with ``summary`` and ``headline`` keys
    (tuples ``(summary, headline)`` or plain strings are also accepted),
    oldest first. With ``param_only`` the model may change only the values
    inside PARAMS, within ``param_bounds``.
    """
    if param_only:
        parts = ["You are tuning numeric parameters of a warehouse operating "
                 "policy. Improve its development-scenario performance."]
    else:
        parts = ["You are improving a warehouse operating policy program. "
                 "Study the current program and its evaluation, then write a "
                 "better complete program."]
    parts.append("Current program:\n```python\n" + parent_source + "\n```")
    if feedback:
        parts.append("Evaluation of the current program on the development "
                     "scenarios:\n" + feedback)
    if history:
        lines = ["Previous attempts (oldest first):"]
        for i, entry in enumerate(history):
            if isinstance(entry, dict):
                summary = entry.get("summary", "")
                headline = entry.get("headline", "")
            elif isinstance(entry, (tuple, list)) and len(entry) == 2:
                summary, headline = entry[0], entry[1]
            else:
                summary, headline = str(entry), ""
            lines.append(f"Attempt {i + 1}: {headline}\n{summary}")
        parts.append("\n".join(lines))
    if param_only:
        if param_bounds:
            bounds_text = ", ".join(
                f"{name}: {low}..{high} ({kind})"
                for name, (low, high, kind) in sorted(param_bounds.items()))
        else:
            bounds_text = "the documented bounds"
        parts.append(
            "Instruction: change ONLY the values inside the PARAMS dict, each "
            f"within its bounds ({bounds_text}). Everything else must stay "
            "unchanged character for character: same structure, same helpers, "
            "same logic. Reply with at most 5 short bullets describing the "
            "parameter changes, then the complete program in a single "
            "```python block.")
    else:
        parts.append(
            "Instruction: improve the program so its mean development reward "
            "increases while keeping zero violations and zero policy errors. "
            "You may restructure the code freely within the sandbox rules. "
            "Reply with at most 5 short bullets describing the change, then "
            "the complete program in a single ```python block.")
    return "\n\n".join(parts)


_FENCE_RE = re.compile(r"```[ \t]*([A-Za-z0-9_+\-.]*)[ \t]*\r?\n?(.*?)```",
                       re.DOTALL)


def _qualifying_blocks(text: str) -> list:
    """All (start, body) pairs for ```python / ```py / plain ``` fences."""
    blocks = []
    for match in _FENCE_RE.finditer(text):
        lang = match.group(1).strip().lower()
        if lang in ("", "python", "py"):
            blocks.append((match.start(), match.group(2).strip()))
    return blocks


def extract_program(text: str) -> str | None:
    """Body of the last ```python / ```py / plain ``` block, else None."""
    blocks = _qualifying_blocks(text)
    if not blocks:
        return None
    return blocks[-1][1]


def extract_summary(text: str) -> str:
    """Text before the last code block, stripped, at most 400 chars."""
    blocks = _qualifying_blocks(text)
    if blocks:
        return text[:blocks[-1][0]].strip()[:400]
    return text.strip()[:400]
