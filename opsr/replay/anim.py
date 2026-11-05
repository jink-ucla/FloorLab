"""Animation payloads for the OpsFloor engine (UI_SPEC section 2).

Turns one ``opsr-trace-1`` trace (SPEC 3.13) into compact, JSON-safe data
from which the order state at any time ``t`` is derivable. Times are
simulated minutes rounded to 3 decimals; indices refer to the ``workers``,
``stations`` and ``zones`` lists of the same payload.
"""

from __future__ import annotations

from typing import Any


def _r3(x: Any) -> float:
    """Round a timestamp to 3 decimals (JSON-safe float)."""
    return round(float(x), 3)


def _worker_kind(pick_speed: float, pack_speed: float) -> str:
    """Skill type used for colouring: picker / packer / flex."""
    try:
        ps = float(pick_speed)
    except (TypeError, ValueError):
        ps = 0.0
    try:
        qs = float(pack_speed)
    except (TypeError, ValueError):
        qs = 0.0
    if ps > 0 and not (qs > 0):
        return "picker"
    if qs > 0 and not (ps > 0):
        return "packer"
    return "flex"


def build_payload(trace: dict[str, Any], label: str, source: str | None = None) -> dict[str, Any]:
    """Build the animation payload for one trace.

    Args:
        trace: an ``opsr-trace-1`` trace dict (SPEC 3.13).
        label: display label for this floor (e.g. a policy name).
        source: optional program text, embedded for the diff view.

    Returns:
        A JSON-safe dict following UI_SPEC section 2. An aborted pack ends
        at the abort time with outcome -1; the order is packed again later
        by another ``packs`` entry.
    """
    meta = dict(trace.get("meta", {}))
    shift_end = float(meta.get("shift_end", 480.0))
    horizon = int(float(meta.get("horizon", 540.0)))
    end_time = _r3(meta.get("end_time", horizon))
    zones = [str(z) for z in meta.get("zones", ["A", "B", "C"])]
    zone_idx = {z: i for i, z in enumerate(zones)}

    workers_meta = list(meta.get("workers", []))
    stations_meta = list(meta.get("stations", []))
    worker_ids = sorted(str(w["id"]) for w in workers_meta if "id" in w)
    station_ids = sorted(str(s["id"]) for s in stations_meta if "id" in s)
    # Fall back to ids seen in events when meta is sparse.
    events = list(trace.get("events", []))
    if not worker_ids:
        seen: list[str] = []
        for e in events:
            w = e.get("worker")
            if isinstance(w, str) and w not in seen:
                seen.append(w)
        worker_ids = sorted(seen)
    if not station_ids:
        seen_s: list[str] = []
        for e in events:
            s = e.get("station")
            if isinstance(s, str) and s not in seen_s:
                seen_s.append(s)
        station_ids = sorted(seen_s)
    widx = {w: i for i, w in enumerate(worker_ids)}
    sidx = {s: i for i, s in enumerate(station_ids)}

    speed_of: dict[str, tuple[float, float]] = {}
    for w in workers_meta:
        try:
            speed_of[w["id"]] = (float(w.get("pick_speed", 0.0)), float(w.get("pack_speed", 0.0)))
        except (TypeError, ValueError):
            speed_of[w["id"]] = (0.0, 0.0)
    station_speed: dict[str, float] = {}
    for s in stations_meta:
        try:
            station_speed[s["id"]] = float(s.get("speed", 1.0))
        except (TypeError, ValueError):
            station_speed[s["id"]] = 1.0

    workers = [
        {
            "id": wid,
            "pick_speed": speed_of.get(wid, (0.0, 0.0))[0],
            "pack_speed": speed_of.get(wid, (0.0, 0.0))[1],
            "kind": _worker_kind(*speed_of.get(wid, (0.0, 0.0))),
        }
        for wid in worker_ids
    ]
    stations = [{"id": sid, "speed": station_speed.get(sid, 1.0)} for sid in station_ids]

    # Chronological sweep (stable for ties).
    order_seq = sorted(enumerate(events), key=lambda p: (float(p[1].get("t", 0.0)), p[0]))
    ordered = [e for _, e in order_seq]

    orders_by_id: dict[int, list] = {}
    picks: list = []
    packs: list = []
    pending_pack: dict[tuple[str, int], tuple[float, int, int]] = {}
    disruptions: list = []

    for e in ordered:
        typ = e.get("type")
        t = _r3(e.get("t", 0.0))
        if typ == "arrive":
            oid = int(e.get("order"))
            zone = str(e.get("zone", zones[0] if zones else "A"))
            orders_by_id[oid] = [
                oid,
                t,
                _r3(e.get("due", 0.0)),
                zone_idx.get(zone, 0),
                1 if str(e.get("priority", "")) == "express" else 0,
                int(e.get("n_items", 1)),
            ]
        elif typ == "pick_start":
            w = str(e.get("worker", ""))
            zone = str(e.get("zone", zones[0] if zones else "A"))
            oids = [int(o) for o in (e.get("orders") or [])]
            picks.append([widx.get(w, -1), t, _r3(e.get("end", t)), zone_idx.get(zone, 0), oids])
        elif typ == "pack_start":
            w = str(e.get("worker", ""))
            oid = int(e.get("order"))
            st = str(e.get("station", ""))
            pending_pack[(w, oid)] = (t, sidx.get(st, -1), widx.get(w, -1))
        elif typ == "pack_end":
            w = str(e.get("worker", ""))
            oid = int(e.get("order"))
            st = str(e.get("station", ""))
            key = (w, oid)
            start, sti, wi = pending_pack.pop(key, (t, sidx.get(st, -1), widx.get(w, -1)))
            packs.append([wi, start, t, sti, oid, 1 if e.get("on_time") else 0])
        elif typ == "pack_abort":
            w = str(e.get("worker", ""))
            oid = int(e.get("order"))
            st = str(e.get("station", ""))
            key = (w, oid)
            start, sti, wi = pending_pack.pop(key, (t, sidx.get(st, -1), widx.get(w, -1)))
            packs.append([wi, start, t, sti, oid, -1])
        elif typ in ("station_down", "station_up", "worker_leave", "worker_return"):
            target = e.get("station", e.get("worker"))
            if typ.startswith("station"):
                ti = sidx.get(str(target), -1)
            else:
                ti = widx.get(str(target), -1)
            disruptions.append([t, str(typ), ti])

    # A pack with no pack_end/pack_abort was still running at the episode
    # end and never resolved: drop it so that outcome counts match the
    # trace metrics exactly (#{outcome 1} == n_on_time, #{outcome 0} ==
    # n_late, #{outcome -1} == number of pack_abort events). Picks keep
    # their scheduled end so busy-at-the-end workers still render.

    picks.sort(key=lambda p: (p[1], p[0]))
    packs.sort(key=lambda p: (p[1], p[0]))

    orders = [orders_by_id[oid] for oid in sorted(orders_by_id)]

    series = _build_series(ordered, horizon)

    metrics_src = dict(trace.get("metrics", {}) or {})
    metrics = {
        k: metrics_src.get(k)
        for k in (
            "weighted_on_time_rate",
            "on_time_rate",
            "n_done",
            "n_late",
            "n_unfinished",
            "overtime_ratio",
            "operating_cost",
        )
    }

    return {
        "label": str(label),
        "scenario": str(meta.get("scenario", "?")),
        "policy": str(meta.get("policy", "")),
        "shift_end": shift_end,
        "horizon": horizon,
        "end_time": end_time,
        "zones": zones,
        "workers": workers,
        "stations": stations,
        "orders": orders,
        "picks": picks,
        "packs": packs,
        "disruptions": disruptions,
        "series": series,
        "metrics": metrics,
        "reward": float(trace.get("reward", 0.0)),
        "source": source,
    }


def _build_series(events: list[dict[str, Any]], horizon: int) -> dict[str, Any]:
    """Per-minute ``waiting`` / ``on_time`` / ``late`` series, 0..horizon.

    Event times are rounded to 3 decimals first, exactly like the payload
    intervals, so the series agrees with the engine's order-state
    derivation at every integer minute.
    """
    stamped = sorted(enumerate(events), key=lambda p: (round(float(p[1].get("t", 0.0)), 3), p[0]))
    times = [round(float(e.get("t", 0.0)), 3) for _, e in stamped]
    ordered = [e for _, e in stamped]
    state: dict[int, str] = {}
    done = 0
    on_time = 0
    late = 0
    waiting: list[int] = []
    on_times: list[int] = []
    lates: list[int] = []
    idx = 0
    n = len(ordered)
    for m in range(horizon + 1):
        while idx < n and times[idx] <= m + 1e-9:
            e = ordered[idx]
            typ = e.get("type")
            if typ == "arrive":
                state[int(e.get("order"))] = "wait_pick"
            elif typ == "pick_start":
                for oid in e.get("orders", []):
                    state[int(oid)] = "picking"
            elif typ == "pick_end":
                for oid in e.get("orders", []):
                    if state.get(int(oid)) == "picking":
                        state[int(oid)] = "wait_pack"
            elif typ == "pack_start":
                state[int(e.get("order"))] = "packing"
            elif typ == "pack_end":
                state[int(e.get("order"))] = "done"
                done += 1
                if e.get("on_time"):
                    on_time += 1
                else:
                    late += 1
            elif typ == "pack_abort":
                state[int(e.get("order"))] = "wait_pack"
            idx += 1
        w = sum(1 for s in state.values() if s in ("wait_pick", "wait_pack"))
        waiting.append(w)
        on_times.append(on_time)
        lates.append(late)
    return {"step": 1, "waiting": waiting, "on_time": on_times, "late": lates}


def simulate_payload(program_source: str, spec: Any, label: str) -> dict[str, Any]:
    """Simulate one policy program and return its animation payload.

    Args:
        program_source: policy program text (runs in the sandbox).
        spec: a ``ScenarioSpec``, a ``"family:seed"`` string, or a
            ``ScenarioSpec.to_dict()`` dict.
        label: display label for the payload.
    """
    from opsr.policy.sandbox import load_policy
    from opsr.sim import engine, scenarios

    if isinstance(spec, str):
        sc_spec = scenarios.parse_spec(spec)
    elif isinstance(spec, dict):
        sc_spec = scenarios.ScenarioSpec.from_dict(spec)
    else:
        sc_spec = spec
    scenario = scenarios.make_scenario(sc_spec)
    decide = load_policy(program_source)
    result = engine.simulate(scenario, decide, record_trace=True, policy_label=label)
    trace = result.get("trace")
    if trace is None:
        raise RuntimeError("simulation produced no trace")
    return build_payload(trace, label, source=program_source)
