"""Discrete-event simulator (SPEC 3.1, 3.3-3.8, 3.12-3.13)."""
from __future__ import annotations

import heapq
import traceback
from .scoring import build_metrics, compute_reward


_RANK = {
    "station_down": 0,
    "station_up": 1,
    "worker_leave": 2,
    "worker_return": 3,
    "task": 4,
    "arrival": 5,
    "tick": 6,
}


def _obs_config(config: dict) -> dict:
    return {
        "travel": dict(config["travel"]),
        "pick_per_item": config["pick_per_item"],
        "pack_base": config["pack_base"],
        "pack_per_item": config["pack_per_item"],
        "switch_time": config["switch_time"],
        "max_batch_orders": config["max_batch_orders"],
        "max_batch_items": config["max_batch_items"],
        "sla": dict(config["sla"]),
        "wage_per_hour": config["wage_per_hour"],
        "overtime_mult": config["overtime_mult"],
    }


def simulate(scenario, decide, *, record_trace: bool = False, policy_label: str = "") -> dict:
    cfg = scenario.config
    travel = dict(cfg["travel"])
    pick_per_item = float(cfg["pick_per_item"])
    pack_base = float(cfg["pack_base"])
    pack_per_item = float(cfg["pack_per_item"])
    switch_time = float(cfg["switch_time"])
    max_batch_orders = int(cfg["max_batch_orders"])
    max_batch_items = int(cfg["max_batch_items"])
    wage = float(cfg["wage_per_hour"])
    ot_mult = float(cfg["overtime_mult"])
    shift_len = float(cfg.get("shift_len", 480.0))
    horizon = float(cfg.get("horizon", 540.0))

    orders_by_id = {o.id: o for o in scenario.orders}
    n_orders = len(scenario.orders)

    # Worker state.
    w_spec = {w.id: w for w in scenario.workers}
    s_spec = {s.id: s for s in scenario.stations}
    # Cached sorted ids and observation config template (specs are fixed,
    # so sorting / rebuilding them every decision epoch is wasted work).
    w_ids_sorted = sorted(w_spec.keys())
    s_ids_sorted = sorted(s_spec.keys())
    obs_config_template = _obs_config(cfg)
    w_present: dict[str, bool] = {wid: True for wid in w_spec}
    w_idle: dict[str, bool] = {wid: True for wid in w_spec}
    w_role: dict[str, str | None] = {wid: None for wid in w_spec}
    w_last: dict[str, str | None] = {wid: None for wid in w_spec}
    w_busy_until: dict[str, float | None] = {wid: None for wid in w_spec}
    w_token: dict[str, int | None] = {wid: None for wid in w_spec}
    w_cur: dict[str, dict | None] = {wid: None for wid in w_spec}
    w_pending_leave: dict[str, bool] = {wid: False for wid in w_spec}
    w_last_end: dict[str, float | None] = {wid: None for wid in w_spec}

    s_up: dict[str, bool] = {sid: True for sid in s_spec}
    s_busy: dict[str, bool] = {sid: False for sid in s_spec}
    s_busy_until: dict[str, float | None] = {sid: None for sid in s_spec}
    s_token: dict[str, int | None] = {sid: None for sid in s_spec}
    s_cur: dict[str, dict | None] = {sid: None for sid in s_spec}

    state: dict[int, str] = {o.id: "future" for o in scenario.orders}
    picked_at: dict[int, float] = {}
    done: dict[int, float] = {}
    done_on_time: dict[int, bool] = {}

    waiting_pick: set[int] = set()
    waiting_pack: set[int] = set()
    picking: set[int] = set()
    packing: set[int] = set()

    arrived = 0
    n_done = 0
    n_on_time = 0
    n_late = 0

    violations = 0
    violation_reasons: list[str] = []
    policy_errors = 0
    first_error = None

    events: list[dict] = [] if record_trace else []  # always collect minimal? only if needed
    # To keep fast when not recording, guard appends with record_trace flag.
    trace_viol_count = 0
    trace_err_count = 0

    def emit(ev: dict) -> None:
        if record_trace:
            events.append(ev)

    # Heap.
    heap: list[tuple] = []
    for o in scenario.orders:
        heap.append((float(o.arrival), _RANK["arrival"], int(o.id), "arrival", {"order": o.id}))
    for i, d in enumerate(scenario.disruptions):
        heap.append((float(d.time), _RANK[d.kind], i, d.kind, {"target": d.target}))
    t_tick = 5.0
    while t_tick < horizon - 1e-12:
        heap.append((float(t_tick), _RANK["tick"], 0, "tick", {}))
        t_tick += 5.0
    heapq.heapify(heap)

    start_counter = 0
    # Time-integration accumulators.
    cur = 0.0
    area_pick = 0.0
    area_pack = 0.0
    max_pick = 0
    max_pack = 0
    w_present_in_shift = {wid: 0.0 for wid in w_spec}
    w_busy_in_shift = {wid: 0.0 for wid in w_spec}
    s_up_in_shift = {sid: 0.0 for sid in s_spec}
    s_busy_in_shift = {sid: 0.0 for sid in s_spec}
    n_batches = 0
    batch_sizes: list[int] = []

    # History for snapshots: list of (time, counts-dict).
    history: list[tuple[float, dict]] = []

    def current_counts() -> dict:
        idle_n = sum(1 for wid in w_spec if w_present.get(wid) and w_idle.get(wid))
        absent_n = sum(1 for wid in w_spec if not w_present.get(wid))
        down_n = sum(1 for sid in s_spec if not s_up.get(sid))
        by_zone = {"A": 0, "B": 0, "C": 0}
        for oid in waiting_pick:
            z = orders_by_id[oid].zone
            by_zone[z] = by_zone.get(z, 0) + 1
        return {
            "waiting_pick": len(waiting_pick),
            "waiting_pick_by_zone": by_zone,
            "waiting_pack": len(waiting_pack),
            "picking": len(picking),
            "packing": len(packing),
            "done": n_done,
            "on_time": n_on_time,
            "late": n_late,
            "idle_workers": idle_n,
            "absent_workers": absent_n,
            "stations_down": down_n,
        }

    def advance(to: float) -> None:
        nonlocal cur, area_pick, area_pack
        if to < cur:
            return
        dt = to - cur
        if dt > 0:
            area_pick += len(waiting_pick) * dt
            area_pack += len(waiting_pack) * dt
            # busy/present within shift overlap
            lo = cur
            hi = to
            ov_lo = max(lo, 0.0)
            ov_hi = min(hi, shift_len)
            ov = max(0.0, ov_hi - ov_lo)
            if ov > 0:
                for wid in w_spec:
                    if w_present[wid]:
                        w_present_in_shift[wid] += ov
                    if w_present[wid] and not w_idle[wid]:
                        w_busy_in_shift[wid] += ov
                for sid in s_spec:
                    if s_up[sid]:
                        s_up_in_shift[sid] += ov
                    if s_busy[sid]:
                        s_busy_in_shift[sid] += ov
            cur = to

    def build_obs(t: float) -> dict:
        wlist = []
        for wid in w_ids_sorted:
            if not w_present[wid]:
                continue
            idle = w_idle[wid]
            wlist.append(
                {
                    "id": wid,
                    "pick_speed": w_spec[wid].pick_speed,
                    "pack_speed": w_spec[wid].pack_speed,
                    "idle": bool(idle),
                    "role": None if idle else w_role[wid],
                    "last_role": w_last[wid],
                    "busy_until": None if idle else w_busy_until[wid],
                }
            )
        wpick = sorted(waiting_pick, key=lambda i: (orders_by_id[i].arrival, i))
        wplist = []
        for oid in wpick:
            o = orders_by_id[oid]
            wplist.append(
                {
                    "id": o.id,
                    "arrival": o.arrival,
                    "due": o.due,
                    "zone": o.zone,
                    "n_items": o.n_items,
                    "priority": o.priority,
                    "weight": o.weight,
                }
            )
        wpack_ids = sorted(waiting_pack, key=lambda i: (picked_at[i], i))
        wpacklist = []
        for oid in wpack_ids:
            o = orders_by_id[oid]
            wpacklist.append(
                {
                    "id": o.id,
                    "arrival": o.arrival,
                    "due": o.due,
                    "zone": o.zone,
                    "n_items": o.n_items,
                    "priority": o.priority,
                    "weight": o.weight,
                    "picked_at": picked_at[oid],
                }
            )
        slist = []
        for sid in s_ids_sorted:
            slist.append(
                {
                    "id": sid,
                    "speed": s_spec[sid].speed,
                    "up": bool(s_up[sid]),
                    "busy": bool(s_busy[sid]),
                    "busy_until": s_busy_until[sid] if s_busy[sid] else None,
                }
            )
        return {
            "time": t,
            "shift_end": shift_len,
            "horizon": horizon,
            "config": {
                "travel": dict(obs_config_template["travel"]),
                "pick_per_item": obs_config_template["pick_per_item"],
                "pack_base": obs_config_template["pack_base"],
                "pack_per_item": obs_config_template["pack_per_item"],
                "switch_time": obs_config_template["switch_time"],
                "max_batch_orders": obs_config_template["max_batch_orders"],
                "max_batch_items": obs_config_template["max_batch_items"],
                "sla": dict(obs_config_template["sla"]),
                "wage_per_hour": obs_config_template["wage_per_hour"],
                "overtime_mult": obs_config_template["overtime_mult"],
            },
            "workers": wlist,
            "waiting_pick": wplist,
            "waiting_pack": wpacklist,
            "stations": slist,
            "counts": {
                "arrived": arrived,
                "done": n_done,
                "on_time": n_on_time,
                "late": n_late,
                "picking": len(picking),
                "packing": len(packing),
            },
        }

    def fail_assignment(reason: str, worker) -> None:
        nonlocal violations
        violations += 1
        if len(violation_reasons) < 20:
            violation_reasons.append(reason)
        nonlocal trace_viol_count
        if record_trace and trace_viol_count < 200:
            events.append({"t": cur, "type": "violation", "worker": worker, "reason": reason})
            trace_viol_count += 1

    end_time = horizon
    stopped_early = False

    while heap:
        t = heap[0][0]
        if t > horizon + 1e-12:
            break
        if t > horizon:
            t = horizon
        # Advance time, emitting nothing yet.
        advance(t)
        # Pop all at time t.
        batch = []
        while heap and abs(heap[0][0] - t) < 1e-12:
            batch.append(heapq.heappop(heap))
        # Already in (rank, seq) order because heap pops in order.
        for (_tt, _rk, _sq, kind, payload) in batch:
            if kind == "arrival":
                oid = payload["order"]
                if state.get(oid) == "future":
                    state[oid] = "waiting_pick"
                    waiting_pick.add(oid)
                    arrived += 1
                    o = orders_by_id[oid]
                    if record_trace:
                        events.append(
                            {
                                "t": t,
                                "type": "arrive",
                                "order": oid,
                                "zone": o.zone,
                                "priority": o.priority,
                                "due": o.due,
                                "n_items": o.n_items,
                            }
                        )
            elif kind == "station_down":
                sid = payload["target"]
                if sid not in s_spec:
                    continue
                s_up[sid] = False
                if record_trace:
                    events.append({"t": t, "type": "station_down", "station": sid})
                if s_busy[sid]:
                    cur_task = s_cur[sid]
                    if cur_task is not None:
                        wid = cur_task["worker"]
                        oid = cur_task["order"]
                        # Abort pack.
                        s_busy[sid] = False
                        s_busy_until[sid] = None
                        s_cur[sid] = None
                        s_token[sid] = None
                        if packing.__contains__(oid):
                            packing.discard(oid)
                        state[oid] = "waiting_pack"
                        waiting_pack.add(oid)
                        # Worker idle at t.
                        w_idle[wid] = True
                        w_role[wid] = None
                        w_busy_until[wid] = None
                        w_token[wid] = None
                        w_cur[wid] = None
                        w_last_end[wid] = t
                        if record_trace:
                            events.append(
                                {
                                    "t": t,
                                    "type": "pack_abort",
                                    "worker": wid,
                                    "order": oid,
                                    "station": sid,
                                }
                            )
                        if w_pending_leave[wid]:
                            w_pending_leave[wid] = False
                            w_present[wid] = False
                            w_idle[wid] = False
                            if record_trace:
                                events.append({"t": t, "type": "worker_leave", "worker": wid})
            elif kind == "station_up":
                sid = payload["target"]
                if sid not in s_spec:
                    continue
                s_up[sid] = True
                if record_trace:
                    events.append({"t": t, "type": "station_up", "station": sid})
            elif kind == "worker_leave":
                wid = payload["target"]
                if wid not in w_spec:
                    continue
                if not w_present[wid]:
                    continue
                if not w_idle[wid]:
                    w_pending_leave[wid] = True
                else:
                    w_present[wid] = False
                    w_idle[wid] = False
                    if record_trace:
                        events.append({"t": t, "type": "worker_leave", "worker": wid})
            elif kind == "worker_return":
                wid = payload["target"]
                if wid not in w_spec:
                    continue
                if w_present[wid]:
                    continue
                w_present[wid] = True
                w_idle[wid] = True
                w_role[wid] = None
                w_busy_until[wid] = None
                if record_trace:
                    events.append({"t": t, "type": "worker_return", "worker": wid})
            elif kind == "pick_end":
                wid = payload["worker"]
                token = payload["token"]
                if w_token.get(wid) != token or w_idle.get(wid):
                    continue
                oids = payload["orders"]
                for oid in oids:
                    if oid in picking:
                        picking.discard(oid)
                    state[oid] = "waiting_pack"
                    picked_at[oid] = t
                    waiting_pack.add(oid)
                w_idle[wid] = True
                w_role[wid] = None
                w_busy_until[wid] = None
                w_token[wid] = None
                w_cur[wid] = None
                w_last_end[wid] = t
                if record_trace:
                    events.append({"t": t, "type": "pick_end", "worker": wid, "orders": list(oids)})
                if w_pending_leave[wid]:
                    w_pending_leave[wid] = False
                    w_present[wid] = False
                    w_idle[wid] = False
                    if record_trace:
                        events.append({"t": t, "type": "worker_leave", "worker": wid})
            elif kind == "pack_end":
                wid = payload["worker"]
                sid = payload["station"]
                token = payload["token"]
                if w_token.get(wid) != token or w_idle.get(wid):
                    continue
                oid = payload["order"]
                # If station was aborted, token mismatches already handled; double-check.
                if state.get(oid) != "packing":
                    # Stale event (aborted); skip.
                    continue
                if oid in packing:
                    packing.discard(oid)
                state[oid] = "done"
                done[oid] = t
                ot = t <= orders_by_id[oid].due
                done_on_time[oid] = ot
                n_done += 1
                if ot:
                    n_on_time += 1
                else:
                    n_late += 1
                w_idle[wid] = True
                w_role[wid] = None
                w_busy_until[wid] = None
                w_token[wid] = None
                w_cur[wid] = None
                w_last_end[wid] = t
                if s_cur.get(sid) is not None and s_cur[sid].get("token") == token:
                    s_busy[sid] = False
                    s_busy_until[sid] = None
                    s_cur[sid] = None
                    s_token[sid] = None
                if record_trace:
                    events.append(
                        {
                            "t": t,
                            "type": "pack_end",
                            "worker": wid,
                            "order": oid,
                            "station": sid,
                            "on_time": bool(ot),
                        }
                    )
                if w_pending_leave[wid]:
                    w_pending_leave[wid] = False
                    w_present[wid] = False
                    w_idle[wid] = False
                    if record_trace:
                        events.append({"t": t, "type": "worker_leave", "worker": wid})
            elif kind == "tick":
                pass
        # Update maxima after events (before decisions).
        if len(waiting_pick) > max_pick:
            max_pick = len(waiting_pick)
        if len(waiting_pack) > max_pack:
            max_pack = len(waiting_pack)
        # Termination checks.
        if n_done >= n_orders and n_orders > 0:
            end_time = t
            if record_trace:
                history.append((t, current_counts()))
            break
        if n_orders == 0:
            end_time = t if heap else t
            if record_trace:
                history.append((t, current_counts()))
            break
        if policy_errors >= 200:
            end_time = t
            stopped_early = True
            if record_trace:
                history.append((t, current_counts()))
            break
        if t >= horizon - 1e-12:
            end_time = horizon
            if record_trace:
                history.append((t, current_counts()))
            break
        # Decision epoch?
        has_idle = any(w_present[wid] and w_idle[wid] for wid in w_spec)
        if has_idle and (waiting_pick or waiting_pack):
            obs = build_obs(t)
            try:
                res = decide(obs)
            except Exception as exc:  # noqa: BLE001
                policy_errors += 1
                tb_last = traceback.format_exc().strip().splitlines()
                last_line = tb_last[-1] if tb_last else ""
                msg = f"{type(exc).__name__}: {exc} | {last_line}"
                msg = msg[:500]
                if first_error is None:
                    first_error = msg
                nonlocal_trace = True
                if record_trace and trace_err_count < 5:
                    events.append({"t": t, "type": "policy_error", "message": msg})
                    trace_err_count += 1
                if policy_errors >= 200:
                    end_time = t
                    stopped_early = True
                    if record_trace:
                        history.append((t, current_counts()))
                    break
                if record_trace:
                    history.append((t, current_counts()))
                continue
            if res is None:
                res = []
            if not isinstance(res, list):
                res = []
            taken_pick: set[int] = set()
            taken_pack: set[int] = set()
            taken_stations: set[str] = set()
            for entry in res:
                if not isinstance(entry, dict):
                    fail_assignment("not a dict", None)
                    continue
                wid = entry.get("worker")
                task = entry.get("task")
                if task not in ("pick", "pack"):
                    fail_assignment(f"unknown task {task!r}", wid if isinstance(wid, str) else None)
                    continue
                if not isinstance(wid, str) or wid not in w_spec:
                    fail_assignment(f"unknown worker {wid!r}", None)
                    continue
                if not w_present[wid] or not w_idle[wid]:
                    fail_assignment(f"busy or absent worker {wid}", wid)
                    continue
                if task == "pick":
                    if w_spec[wid].pick_speed == 0:
                        fail_assignment(f"pick by pick-only? worker {wid} cannot pick", wid)
                        continue
                    olist = entry.get("orders")
                    if (
                        not isinstance(olist, list)
                        or len(olist) == 0
                        or len(olist) > max_batch_orders
                    ):
                        fail_assignment(f"bad batch size by {wid}", wid)
                        continue
                    ok = True
                    for oid in olist:
                        if not isinstance(oid, int) or isinstance(oid, bool):
                            ok = False
                            break
                        if oid not in waiting_pick or oid in taken_pick:
                            ok = False
                            break
                    if not ok:
                        fail_assignment(f"order not waiting-pick for {wid}", wid)
                        continue
                    zones = {orders_by_id[oid].zone for oid in olist}
                    if len(zones) != 1:
                        fail_assignment(f"mixed zones by {wid}", wid)
                        continue
                    total_items = sum(orders_by_id[oid].n_items for oid in olist)
                    if total_items > max_batch_items:
                        fail_assignment(f"too many items by {wid}", wid)
                        continue
                    zone = next(iter(zones))
                    prev = w_last[wid]
                    denom = w_spec[wid].pick_speed
                    total = sum(
                        orders_by_id[oid].n_items * orders_by_id[oid].pick_factor for oid in olist
                    )
                    dur = (travel[zone] + pick_per_item * total) / denom
                    if prev == "pack":
                        dur += switch_time
                    end = t + dur
                    # Apply.
                    for oid in olist:
                        waiting_pick.discard(oid)
                        taken_pick.add(oid)
                        picking.add(oid)
                        state[oid] = "picking"
                    w_idle[wid] = False
                    w_role[wid] = "pick"
                    w_busy_until[wid] = end
                    w_last[wid] = "pick"
                    tok = start_counter
                    start_counter += 1
                    w_token[wid] = tok
                    w_cur[wid] = {"role": "pick", "orders": list(olist), "end": end}
                    w_last_end[wid] = end
                    n_batches += 1
                    batch_sizes.append(len(olist))
                    heapq.heappush(
                        heap, (end, _RANK["task"], tok, "pick_end", {"worker": wid, "orders": list(olist), "token": tok})
                    )
                    if record_trace:
                        events.append(
                            {"t": t, "type": "pick_start", "worker": wid, "orders": list(olist), "zone": zone, "end": end}
                        )
                else:  # pack
                    if w_spec[wid].pack_speed == 0:
                        fail_assignment(f"pack by pick-only worker {wid}", wid)
                        continue
                    oid = entry.get("order")
                    sid = entry.get("station")
                    if not isinstance(oid, int) or isinstance(oid, bool):
                        fail_assignment(f"order not waiting-pack for {wid}", wid)
                        continue
                    if oid not in waiting_pack or oid in taken_pack:
                        fail_assignment(f"order not waiting-pack for {wid}", wid)
                        continue
                    if not isinstance(sid, str) or sid not in s_spec:
                        fail_assignment(f"unknown station {sid!r}", wid)
                        continue
                    if not s_up[sid] or s_busy[sid] or sid in taken_stations:
                        fail_assignment(f"down or busy station {sid}", wid)
                        continue
                    prev = w_last[wid]
                    o = orders_by_id[oid]
                    denom = s_spec[sid].speed * w_spec[wid].pack_speed
                    dur = (pack_base + pack_per_item * o.n_items * o.pack_factor) / denom
                    if prev == "pick":
                        dur += switch_time
                    end = t + dur
                    waiting_pack.discard(oid)
                    taken_pack.add(oid)
                    taken_stations.add(sid)
                    packing.add(oid)
                    state[oid] = "packing"
                    w_idle[wid] = False
                    w_role[wid] = "pack"
                    w_busy_until[wid] = end
                    w_last[wid] = "pack"
                    s_busy[sid] = True
                    s_busy_until[sid] = end
                    tok = start_counter
                    start_counter += 1
                    w_token[wid] = tok
                    s_token[sid] = tok
                    w_cur[wid] = {"role": "pack", "order": oid, "station": sid, "end": end}
                    s_cur[sid] = {"worker": wid, "order": oid, "token": tok}
                    w_last_end[wid] = end
                    heapq.heappush(
                        heap,
                        (end, _RANK["task"], tok, "pack_end", {"worker": wid, "order": oid, "station": sid, "token": tok}),
                    )
                    if record_trace:
                        events.append(
                            {"t": t, "type": "pack_start", "worker": wid, "order": oid, "station": sid, "end": end}
                        )
        # Record history after decisions at t (only needed for trace snapshots).
        if record_trace:
            history.append((t, current_counts()))
    else:
        # Heap exhausted.
        pass

    # If loop ended without setting end_time beyond cur, clamp.
    if not stopped_early and not (n_done >= n_orders and n_orders > 0):
        # Advance to horizon if needed.
        if cur < horizon:
            advance(horizon)
        end_time = horizon
    else:
        # Ensure cur == end_time for area consistency.
        if cur < end_time:
            advance(end_time)
    if n_orders == 0:
        end_time = cur if cur <= horizon else horizon

    # If the episode ended before the shift end, presence/up time for the
    # rest of the shift still counts for regular_cost and busy fractions.
    # Queues are frozen at end_time, so only presence/up accumulates.
    if end_time < shift_len:
        rem = [d for d in scenario.disruptions if float(d.time) > end_time + 1e-12 and float(d.time) < shift_len - 1e-12]
        rem.sort(key=lambda d: (float(d.time), _RANK.get(d.kind, 9), d.target))
        pcur = end_time
        for d in rem:
            dt = float(d.time) - pcur
            if dt > 0:
                for wid in w_spec:
                    if w_present[wid]:
                        w_present_in_shift[wid] += dt
                for sid in s_spec:
                    if s_up[sid]:
                        s_up_in_shift[sid] += dt
                pcur = float(d.time)
            if d.target in w_spec or d.target in s_spec:
                if d.kind == "station_down" and d.target in s_spec:
                    s_up[d.target] = False
                elif d.kind == "station_up" and d.target in s_spec:
                    s_up[d.target] = True
                elif d.kind == "worker_leave" and d.target in w_spec:
                    w_present[d.target] = False
                elif d.kind == "worker_return" and d.target in w_spec:
                    w_present[d.target] = True
        tail = shift_len - pcur
        if tail > 0:
            for wid in w_spec:
                if w_present[wid]:
                    w_present_in_shift[wid] += tail
            for sid in s_spec:
                if s_up[sid]:
                    s_up_in_shift[sid] += tail

    # Costs.
    regular_cost = sum(w_present_in_shift.values()) * wage / 60.0
    overtime_minutes = 0.0
    for wid in w_spec:
        le = w_last_end.get(wid)
        if le is None:
            continue
        clamped = min(le, end_time)
        # Had task running after shift_len?
        if clamped > shift_len and end_time > shift_len:
            # Check the worker actually had a task overlapping shift end:
            # last end after shift implies overlap (start < end). If worker never
            # busy after shift but last end before shift, clamped <= shift.
            overtime_minutes += max(0.0, clamped - shift_len)
    overtime_cost = overtime_minutes * wage / 60.0 * ot_mult
    operating_cost = regular_cost + overtime_cost
    overtime_ratio = (overtime_cost / regular_cost) if regular_cost > 0 else 0.0

    tot_busy = sum(w_busy_in_shift.values())
    tot_pres = sum(w_present_in_shift.values())
    worker_busy_frac = (tot_busy / tot_pres) if tot_pres > 0 else 0.0
    tot_sbusy = sum(s_busy_in_shift.values())
    tot_sup = sum(s_up_in_shift.values())
    station_busy_frac = (tot_sbusy / tot_sup) if tot_sup > 0 else 0.0

    mean_waiting_pick = (area_pick / end_time) if end_time > 0 else 0.0
    mean_waiting_pack = (area_pack / end_time) if end_time > 0 else 0.0
    mean_batch = (sum(batch_sizes) / len(batch_sizes)) if batch_sizes else 0.0

    metrics = build_metrics(
        orders=list(scenario.orders),
        done=dict(done),
        violations=violations,
        policy_errors=policy_errors,
        first_error=first_error,
        regular_cost=regular_cost,
        overtime_minutes=overtime_minutes,
        overtime_cost=overtime_cost,
        operating_cost=operating_cost,
        overtime_ratio=overtime_ratio,
        worker_busy_frac=worker_busy_frac,
        station_busy_frac=station_busy_frac,
        mean_waiting_pick=mean_waiting_pick,
        mean_waiting_pack=mean_waiting_pack,
        max_waiting_pick=max_pick,
        max_waiting_pack=max_pack,
        n_batches=n_batches,
        mean_batch_orders=mean_batch,
    )
    reward = compute_reward(metrics)

    trace = None
    if record_trace:
        # Order events chronologically (they already are, but sort stable for safety).
        events.sort(key=lambda e: e["t"])
        # Snapshots every 5 min + end.
        snap_times: list[float] = []
        k = 1
        while k * 5.0 < end_time - 1e-12:
            snap_times.append(float(k * 5.0))
            k += 1
        snap_times.append(float(end_time))
        snapshots = []
        # history is in time order; for each snap find latest entry <= snap.
        hi = 0
        best = history[0][1] if history else current_counts()
        # history times sorted.
        htimes = [h[0] for h in history]
        for st in snap_times:
            # advance best pointer
            while hi < len(history) and history[hi][0] <= st + 1e-12:
                best = history[hi][1]
                hi += 1
            # Need latest <= st; if hi overshoots (history time > st), step back.
            # Recompute simply:
            chosen = None
            for ht, hc in history:
                if ht <= st + 1e-12:
                    chosen = hc
                else:
                    break
            if chosen is None:
                chosen = best
            snapshots.append(
                {
                    "t": st,
                    "waiting_pick": chosen["waiting_pick"],
                    "waiting_pick_by_zone": dict(chosen["waiting_pick_by_zone"]),
                    "waiting_pack": chosen["waiting_pack"],
                    "picking": chosen["picking"],
                    "packing": chosen["packing"],
                    "done": chosen["done"],
                    "on_time": chosen["on_time"],
                    "late": chosen["late"],
                    "idle_workers": chosen["idle_workers"],
                    "absent_workers": chosen["absent_workers"],
                    "stations_down": chosen["stations_down"],
                }
            )
        trace = {
            "schema": "opsr-trace-1",
            "meta": {
                "scenario": scenario.name,
                "family": scenario.family,
                "seed": scenario.seed,
                "policy": policy_label,
                "shift_end": shift_len,
                "horizon": horizon,
                "end_time": end_time,
                "zones": ["A", "B", "C"],
                "workers": [
                    {"id": w.id, "pick_speed": w.pick_speed, "pack_speed": w.pack_speed}
                    for w in sorted(scenario.workers, key=lambda w: w.id)
                ],
                "stations": [
                    {"id": s.id, "speed": s.speed}
                    for s in sorted(scenario.stations, key=lambda s: s.id)
                ],
            },
            "events": events,
            "snapshots": snapshots,
            "metrics": dict(metrics),
            "reward": float(reward),
        }
    return {
        "metrics": metrics,
        "reward": float(reward),
        "violation_reasons": list(violation_reasons),
        "trace": trace,
    }
