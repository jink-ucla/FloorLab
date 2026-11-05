"""DC discrete-event engine (SPEC_DC 4). Heap keyed by (time, rank, seq)."""
from __future__ import annotations

import heapq
import traceback
from collections import deque

from opsr.dc.scenarios import (assign_zone_pickers, is_dedicated_picker,
                               is_flex_picker, zone_of_aisle)
from opsr.dc.scoring import build_dc_metrics, compute_dc_reward

SHIFT_END = 510.0
HORIZON = 570.0
_RANK = {"equip_down": 0, "equip_up": 1, "break_start": 2, "break_end": 3,
         "task": 4, "arrival": 5, "truck": 6, "tick": 7}


def _clock(t: float) -> str:
    m = int(6 * 60 + t)
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


def _clock_at(t: float, clock0: float) -> str:
    """Clock string for v2 floors (clock0 = minutes after midnight at t=0)."""
    m = int(clock0 + t)
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


def _v2_shelf_min(shelf_line_min: float, pick_unit_min: float,
                  search_share: float, qty: int, tenure_days,
                  novice: bool, k: int, rate: float) -> tuple:
    """Shelf time per line in minutes (v4 brief, gated to v2).

    search0 = shelf_line*search_share; pick = shelf_line*(1-search_share)
    + pick_unit*qty (pick locked across ways); tm is the tenure multiplier
    (1.289 on day 1, 1.0 from day 60); crowd is the bin-crowding term
    (linear ramp, doubled for novices). Returns (total, search, pick)
    where total = search/rate + pick/rate.
    """
    import math as _m

    try:
        tenure = float(tenure_days)
    except (TypeError, ValueError):
        tenure = 60.0
    tenure = min(max(tenure, 1.0), 60.0)
    tm = 0.958 ** (_m.log2(tenure) - _m.log2(60.0))
    try:
        kk = int(k)
    except (TypeError, ValueError):
        kk = 1
    kk = max(kk, 1)
    crowd = 0.16 * (min(kk, 4) - 1) / 3.0 * (2.0 if novice else 1.0)
    search0 = float(shelf_line_min) * float(search_share)
    pick = float(shelf_line_min) * (1.0 - float(search_share)) \
        + float(pick_unit_min) * int(qty)
    search = search0 * tm + (search0 + pick) * crowd
    try:
        r = float(rate)
    except (TypeError, ValueError):
        r = 1.0
    if r <= 0:
        r = 1.0
    return (search / r + pick / r, search / r, pick / r)


def _v2_print_order_key(rank, code_of, sku: int, slot: str) -> tuple:
    """Sort key for route 'printed' (rank, then sku, then slot)."""
    if rank is None:
        return (str(code_of(sku)), sku, str(slot))
    try:
        return (int(rank.get(sku, 1 << 30)), int(sku), str(slot))
    except (TypeError, ValueError, AttributeError):
        return (1 << 30, int(sku), str(slot))


def _layout_api():
    from opsr.dc import layout as L  # type: ignore

    return L


def simulate_dc(scenario, decide, *, record_trace: bool = False,
                policy_label: str = "") -> dict:
    eff = dict(scenario.config.get("eff", {}))
    WALK = float(eff.get("walk_m_per_min", 60.0))
    PL, PU = float(eff.get("pick_line_min", 0.15)), float(eff.get("pick_unit_min", 0.05))
    SETUP, DROP = float(eff.get("tour_setup_min", 0.5)), float(eff.get("drop_min", 0.5))
    CART_O, CART_U = int(eff.get("cart_max_orders", 8)), int(eff.get("cart_max_units", 40))
    PB, PNL, PNU = (float(eff.get("pack_base_min", 0.6)), float(eff.get("pack_line_min", 0.12)),
                    float(eff.get("pack_unit_min", 0.04)))
    CONVEY = float(eff.get("conveyor_min", 2.0))
    REPL_H = float(eff.get("replen_handle_min", 2.0))
    WAGE, OT = float(eff.get("wage_per_hour", 22.0)), float(eff.get("overtime_mult", 1.5))
    CUTOFF = float(eff.get("load_cutoff_min", 15.0))
    PEN_L = dict(eff.get("penalty_late", {"standard": 4.0, "express": 12.0}))
    PEN_U = dict(eff.get("penalty_unshipped", {"standard": 10.0, "express": 30.0}))
    # FloorLab v2 (gated): shift/break/people/carrier context from config["v2"].
    _cfg = scenario.config if isinstance(getattr(scenario, "config", None), dict) else {}
    V2 = _cfg.get("v2") if isinstance(_cfg.get("v2"), dict) else None
    IS_V2 = V2 is not None
    if IS_V2:
        SH_END = float(V2.get("shift_end", SHIFT_END))
        HOR = float(V2.get("horizon", HORIZON))
        CLOCK0 = float(V2.get("clock0", 360.0))
        PAID_MIN = float(V2.get("paid_min", 480.0))
        STAGGER = float(V2.get("stagger", 15.0))
        V2_BREAKS = [list(b) for b in (V2.get("breaks") or [])]
        SORT_M = float(eff.get("sort_min_per_order", 1.0 / 3.0))
        SEARCH_SHARE = float(eff.get("search_share", 0.6))
        ORDER_TRUCK = list(V2.get("order_truck") or [])
        V2_PEOPLE = {str(p.get("id")): p for p in (V2.get("people") or [])
                     if isinstance(p, dict) and "id" in p}
        V2_BINS = dict(V2.get("bins") or {})
        V2_ITEMS = list(V2.get("items") or [])
        V2_DAY = dict(V2.get("day") or {})
        _code_of = {int(it.get("sku", i)): str(it.get("code", f"SKU{int(it.get('sku', i)):05d}"))
                    for i, it in enumerate(V2_ITEMS) if isinstance(it, dict)}
        PRINT_RANK = scenario.config.get("print_rank")
        if PRINT_RANK is not None:
            PRINT_RANK = {int(k): int(v) for k, v in dict(PRINT_RANK).items()}
    else:
        SH_END, HOR, CLOCK0 = SHIFT_END, HORIZON, 360.0
        PAID_MIN, STAGGER, V2_BREAKS = 480.0, 15.0, []
        SORT_M, SEARCH_SHARE = 0.0, 0.0
        ORDER_TRUCK, V2_PEOPLE, V2_BINS, V2_ITEMS, V2_DAY = [], {}, {}, [], {}
        _code_of, PRINT_RANK = {}, None
    LOAD_CUT = 10.0 if IS_V2 else CUTOFF
    try:
        L = _layout_api()
        lay = L.build_layout(scenario.layout)
        ROUTE_METHODS = list(L.ROUTE_METHODS_V2) if IS_V2 else list(L.ROUTE_METHODS)
    except Exception:
        lay, ROUTE_METHODS = None, (["s_shape", "return", "largest_gap", "combined",
                                     "nn2opt", "printed"] if IS_V2 else
                                    ["s_shape", "return", "largest_gap", "combined", "nn2opt"])
        raise
    depot, pack_drop, reserve = tuple(lay.depot), tuple(lay.pack_drop), tuple(lay.reserve)
    narrow = bool(lay.narrow)
    st_speed = {s[0]: float(s[1]) for s in ([(k, v) for k, v in eff.get("station_speeds", {}).items()])}
    # FloorLab picker zones (LAB-ZONES): sorted aisle boundaries from the
    # scenario override "zones". Absent/empty = today's engine, unchanged.
    zone_bounds = list(eff.get("zones", None) or [])
    zones_on = bool(zone_bounds)
    n_zones = len(zone_bounds) + 1

    orders_by_id = {o.id: o for o in scenario.orders}
    absent = set(scenario.absent)
    # Precomputed static order data (obs shares these read-only parts).
    order_need: dict[int, dict] = {}
    order_key: dict[int, tuple] = {}
    order_static: dict[int, dict] = {}
    for _o in scenario.orders:
        _need: dict[str, int] = {}
        _lns = []
        for _ln in _o.lines:
            _need[_ln.slot] = _need.get(_ln.slot, 0) + _ln.qty
            _lns.append({"sku": _ln.sku, "slot": _ln.slot, "aisle": _ln.aisle,
                         "block": _ln.block, "x": _ln.x, "y": _ln.y, "qty": _ln.qty})
        order_need[_o.id] = _need
        _pd = _o.promised_departs if _o.promised_departs is not None else 1e18
        order_key[_o.id] = (_pd, _o.arrival, _o.id)
        order_static[_o.id] = {"id": _o.id, "arrival": _o.arrival, "service": _o.service,
                               "promised": _o.promised, "promised_departs": _o.promised_departs,
                               "units": _o.units, "lines": _lns}
    wspec = {w.id: w for w in scenario.workers if w.id not in absent}
    wids = sorted(wspec)
    # Zone staffing: present dedicated pickers split by roster order (the
    # first zones get the remainder); flex workers float across zones.
    worker_zone: dict = {}
    flex_ids: set = set()
    if zones_on:
        _ded_ids = [w.id for w in scenario.workers
                    if w.id not in absent and is_dedicated_picker(w.skills)]
        for _z, _ids in assign_zone_pickers(_ded_ids, n_zones).items():
            for _wid in _ids:
                worker_zone[_wid] = _z
        flex_ids = {w.id for w in scenario.workers
                    if w.id not in absent and is_flex_picker(w.skills)}
    trucks = sorted(scenario.trucks, key=lambda d: d["departs"])
    slot_info = dict(scenario.slots)
    stock = dict(scenario.stock_init)
    reserved: dict[str, int] = {s: 0 for s in stock}
    # Zone parts: each order's lines grouped by the zone of their aisle. A
    # part is picked by one tour; the parent order joins the pack queue only
    # when every part has reached the pack drop (consolidation).
    part_info: dict = {}  # (oid, zone) -> {"lines", "units", "need"}
    parent_zones: dict = {}  # oid -> sorted [zone]
    part_status: dict = {}  # (oid, zone) -> waiting|picking|picked|future
    waiting_parts: set = set()
    if zones_on:
        for _o in scenario.orders:
            _groups: dict = {}
            for _ln in _o.lines:
                _z = zone_of_aisle(zone_bounds, _ln.aisle)
                _groups.setdefault(_z, []).append(_ln)
            parent_zones[_o.id] = sorted(_groups)
            for _z, _lns in _groups.items():
                _pneed: dict[str, int] = {}
                for _ln in _lns:
                    _pneed[_ln.slot] = _pneed.get(_ln.slot, 0) + _ln.qty
                part_info[(_o.id, _z)] = {
                    "lines": list(_lns),
                    "units": sum(int(_ln.qty) for _ln in _lns),
                    "need": _pneed}
                if _o.arrival <= 0:
                    part_status[(_o.id, _z)] = "waiting"
                    waiting_parts.add((_o.id, _z))
                else:
                    part_status[(_o.id, _z)] = "future"

    # state
    w_idle = {w: True for w in wids}
    w_state = {w: "idle" for w in wids}  # idle|busy|break
    w_task = {w: None for w in wids}
    w_busy_until: dict = {w: None for w in wids}
    w_break_until: dict = {w: None for w in wids}
    w_token = {w: 0 for w in wids}
    w_last_end: dict = {w: None for w in wids}
    w_breaks: dict = {w: [] for w in wids}  # list of (start, length)
    w_break_paid: dict = {w: [] for w in wids}  # parallel paid flags (v2)
    w_next_brk = {w: 0 for w in wids}
    w_deferred: dict = {w: None for w in wids}  # length of deferred break
    for w in wids:
        g = wspec[w].break_group
        if IS_V2 and V2_BREAKS:
            w_breaks[w] = [(float(b[0]) + STAGGER * g, float(b[1])) for b in V2_BREAKS]
            w_break_paid[w] = [bool(b[2]) if len(b) > 2 else True for b in V2_BREAKS]
        else:
            w_breaks[w] = [(120.0 + 15 * g, 15.0), (240.0 + 15 * g, 30.0), (390.0 + 15 * g, 15.0)]
    s_up = {s: True for s in st_speed}
    s_busy = {s: False for s in st_speed}
    s_cur: dict = {s: None for s in st_speed}
    conv_up = True
    conv_down_until: float | None = None

    o_state: dict[int, str] = {}
    for o in scenario.orders:
        o_state[o.id] = "waiting" if o.arrival <= 0 else "future"
    waiting: set[int] = {o.id for o in scenario.orders if o.arrival <= 0}
    wait_sorted: list[int] = sorted(waiting, key=lambda i: order_key[i])
    arrived = len(waiting)
    # pickability cache: refreshed whenever stock/reserved change (else constant)
    pick_ok: dict[int, bool] = {}
    n_unpickable = 0
    blocked_by_slot: dict[str, int] = {}
    below_min: set[str] = set()

    def _track_stock(sid: str) -> None:
        if stock.get(sid, 0) < scenario.slot_min:
            below_min.add(sid)
        else:
            below_min.discard(sid)

    def _eval_pickable(oid: int) -> bool:
        for s, q in order_need[oid].items():
            if stock.get(s, 0) - reserved.get(s, 0) < q:
                return False
        return True

    def _bad_slots(oid: int) -> list:
        return [s for s, q in order_need[oid].items()
                if stock.get(s, 0) - reserved.get(s, 0) < q]

    def _zone_parent_pick(oid: int) -> tuple:
        """(pickable, bad_slots) for a waiting parent from its waiting parts."""
        zones_w = [z for z in parent_zones.get(oid, [])
                   if part_status.get((oid, z)) == "waiting"]
        if not zones_w:
            return True, set()
        bad: set = set()
        for z in zones_w:
            need = part_info[(oid, z)]["need"]
            slot_bad = [s for s, q in need.items()
                        if stock.get(s, 0) - reserved.get(s, 0) < q]
            if not slot_bad:
                return True, set()
            bad.update(slot_bad)
        return False, bad

    def _part_pickable(oid: int, z: int) -> bool:
        for s, q in part_info[(oid, z)]["need"].items():
            if stock.get(s, 0) - reserved.get(s, 0) < q:
                return False
        return True

    def refresh_pickability() -> None:
        nonlocal n_unpickable
        n_unpickable = 0
        blocked_by_slot.clear()
        pick_ok.clear()
        if zones_on:
            # Parent-level view: a parent is pickable when any waiting part
            # is fully in stock (parts never share slots across zones).
            for oid in waiting:
                ok, bad = _zone_parent_pick(oid)
                pick_ok[oid] = ok
                if not ok:
                    n_unpickable += 1
                    for s in bad:
                        blocked_by_slot[s] = blocked_by_slot.get(s, 0) + 1
            return
        for oid in waiting:
            bad = _bad_slots(oid)
            ok = not bad
            pick_ok[oid] = ok
            if not ok:
                n_unpickable += 1
                for s in bad:
                    blocked_by_slot[s] = blocked_by_slot.get(s, 0) + 1

    def add_waiting(oid: int) -> None:
        import bisect as _bi
        waiting.add(oid)
        _k = order_key[oid]
        lo, hi = 0, len(wait_sorted)
        while lo < hi:
            mid = (lo + hi) // 2
            if order_key[wait_sorted[mid]] < _k:
                lo = mid + 1
            else:
                hi = mid
        wait_sorted.insert(lo, oid)
        if zones_on:
            for z in parent_zones.get(oid, []):
                part_status[(oid, z)] = "waiting"
                waiting_parts.add((oid, z))
            ok, bad = _zone_parent_pick(oid)
            pick_ok[oid] = ok
            if not ok:
                for s in bad:
                    blocked_by_slot[s] = blocked_by_slot.get(s, 0) + 1
                _inc_unpickable(1)
            return
        bad = _bad_slots(oid)
        pick_ok[oid] = not bad
        if bad:
            for s in bad:
                blocked_by_slot[s] = blocked_by_slot.get(s, 0) + 1
            _inc_unpickable(1)

    def _inc_unpickable(d: int) -> None:
        nonlocal n_unpickable
        n_unpickable += d

    def take_waiting(oid: int) -> None:
        if oid in waiting:
            waiting.discard(oid)
            try:
                wait_sorted.remove(oid)
            except ValueError:
                pass
            if not pick_ok.pop(oid, True):
                _inc_unpickable(-1)
                for s in _bad_slots(oid):
                    # slots changed since? use current bad list (approx. symmetric)
                    if blocked_by_slot.get(s, 0) > 0:
                        blocked_by_slot[s] -= 1
                        if blocked_by_slot[s] <= 0:
                            blocked_by_slot.pop(s, None)

    refresh_pickability()
    for _sid in slot_info:
        _track_stock(_sid)
    pack_queue: list[int] = []  # order ids (picked, awaiting pack)
    picked_at: dict[int, float] = {}
    transit: list[dict] = []  # {order, ready}
    staged: dict[int, float] = {}  # oid -> staged_at
    shipped: dict[int, dict] = {}  # oid -> {truck, departs, on_time}
    replen_busy: dict[str, str] = {}  # slot -> worker

    tours: dict = {}  # wid -> tour dict
    seg_members: dict[tuple, set] = {}
    seg_queue: dict[tuple, deque] = {}

    # metrics accumulators
    lines_picked = 0
    pick_busy = 0.0
    walk_min = 0.0
    tour_min = 0.0
    tour_lengths: list[float] = []
    congest = 0.0
    stockout_min = 0.0
    replen_count = 0
    pick_skill_busy = 0.0
    pack_skill_busy = 0.0
    pick_present = sum(1 for w in wids if wspec[w].skills.get("pick", 0) > 0) * 480.0
    pack_present = sum(1 for w in wids if wspec[w].skills.get("pack", 0) > 0) * 480.0
    pick_present = max(pick_present, 1.0)
    pack_present = max(pack_present, 1.0)

    violations = 0
    violation_reasons: list[str] = []
    policy_errors = 0
    first_error = None
    evs: list[dict] = []
    n_viol_trace = 0
    n_err_trace = 0

    def emit(e: dict) -> None:
        if record_trace:
            evs.append(e)

    def dist(a, b) -> float:
        try:
            return float(lay.distance(tuple(a), tuple(b)))
        except Exception:
            return abs(a[0] - b[0]) + abs(a[1] - b[1])

    def is_pickable(oid: int) -> bool:
        return _eval_pickable(oid)

    def replen_needed() -> list[dict]:
        # candidate slots only (below min or blocking); no full-slot scan
        out = []
        cap = scenario.slot_capacity
        m = scenario.slot_min
        for sid in set(blocked_by_slot) | below_min:
            info = slot_info.get(sid)
            if info is None:
                continue
            out.append({"slot": sid, "sku": info["sku"], "stock": stock.get(sid, 0),
                        "reserved": reserved.get(sid, 0), "capacity": cap,
                        "min": m, "x": info["x"], "y": info["y"],
                        "aisle": info["aisle"], "block": info["block"],
                        "orders_blocked": blocked_by_slot.get(sid, 0),
                        "in_progress": sid in replen_busy})
        return out

    def has_replen_needed() -> bool:
        return bool(below_min) or bool(blocked_by_slot)

    heap: list[tuple] = []
    seq = 0

    def push(t: float, kind: str, payload: dict) -> None:
        nonlocal seq
        heapq.heappush(heap, (float(t), _RANK.get(kind, 4), seq, kind, payload))
        seq += 1

    for o in scenario.orders:
        if o.arrival > 0:
            push(o.arrival, "arrival", {"order": o.id})
        elif record_trace:
            pass
    for (eq, a, b) in scenario.equipment_downs:
        if b <= 0 or a >= HOR:
            continue
        push(max(0.0, a), "equip_down", {"equip": eq})
        if b < HOR + 1e-9:
            push(b, "equip_up", {"equip": eq})
    for w in wids:
        for (s, ln) in w_breaks[w]:
            push(s, "break_start", {"worker": w, "length": ln})
    push(0.0, "tick", {})
    for d in trucks:
        push(d["departs"], "truck", {"truck": d["id"]})
    tt = 5.0
    while tt < HOR - 1e-12:
        push(tt, "tick", {})
        tt += 5.0
    heapq.heapify(heap)
    if record_trace:
        for oid in sorted(waiting):
            o = orders_by_id[oid]
            _aev0: dict = {"t": 0.0, "type": "arrive", "order": oid, "service": o.service,
                           "promised": o.promised}
            if IS_V2:
                _aev0["units"] = o.units
                _aev0["lines"] = len(o.lines)
            emit(_aev0)

    def build_obs(t: float) -> dict:
        wl = []
        for w in wids:
            wl.append({"id": w, "skills": dict(wspec[w].skills), "speed": wspec[w].speed,
                       "state": w_state[w], "task": w_task[w],
                       "busy_until": w_busy_until[w], "break_until": w_break_until[w],
                       "next_break_at": (w_breaks[w][w_next_brk[w]][0]
                                         if w_next_brk[w] < len(w_breaks[w]) else None)})
        ol = []
        for oid in wait_sorted:
            st = order_static[oid]
            ol.append({"id": oid, "arrival": st["arrival"], "service": st["service"],
                       "promised": st["promised"], "promised_departs": st["promised_departs"],
                       "pickable": pick_ok.get(oid, True), "units": st["units"],
                       "lines": st["lines"]})
        pq = []
        for oid in list(pack_queue):
            o = orders_by_id[oid]
            pq.append({"id": o.id, "service": o.service, "promised": o.promised,
                       "promised_departs": o.promised_departs, "lines": len(o.lines),
                       "units": o.units, "picked_at": picked_at.get(oid)})
        stl = [{"id": s, "speed": st_speed[s], "up": s_up[s], "busy": s_busy[s],
                "busy_until": (s_cur[s] or {}).get("end")} for s in sorted(st_speed)]
        occ = {f"{a}:{b}": len(v) for (a, b), v in seg_members.items() if v}
        n_staged = len(staged)
        return {"time": t, "clock": _clock_at(t, CLOCK0), "shift_end": SH_END, "horizon": HOR,
                "config": {"walk_m_per_min": WALK, "pick_line_min": PL, "pick_unit_min": PU,
                           "tour_setup_min": SETUP, "drop_min": DROP,
                           "cart_max_orders": CART_O, "cart_max_units": CART_U,
                           "route_methods": list(ROUTE_METHODS),
                           "penalty": {"late": dict(PEN_L), "unshipped": dict(PEN_U)},
                           "wage_per_hour": WAGE, "overtime_mult": OT,
                           "load_cutoff_min": LOAD_CUT},
                "layout": {"name": scenario.layout, "n_aisles": lay.n_aisles,
                           "n_blocks": lay.n_blocks, "narrow": narrow,
                           "aisle_x": list(lay.aisle_x), "cross_y": list(lay.cross_y),
                           "depot": list(depot), "pack_drop": list(pack_drop),
                           "reserve": list(reserve)},
                "trucks": [{"id": d["id"], "departs": d["departs"],
                            "load_cutoff": d["departs"] - LOAD_CUT,
                            "departed": d["departs"] <= t} for d in trucks],
                "workers": wl, "orders": ol, "pack_queue": pq, "stations": stl,
                "conveyor": {"up": conv_up, "down_until": conv_down_until},
                "replenishment": replen_needed(), "aisle_occupancy": occ,
                "counts": {"arrived": arrived, "picked": len(picked_at),
                           "packed": len(shipped) + len(staged) + len(transit),
                           "staged": n_staged,
                           "shipped_on_time": sum(1 for s in shipped.values() if s["on_time"]),
                           "shipped_late": sum(1 for s in shipped.values() if not s["on_time"]),
                           "waiting": len(waiting)},
                **({"v2": True, "day": dict(V2_DAY)} if IS_V2 else {})}

    def fail(reason: str, worker) -> None:
        nonlocal violations, n_viol_trace
        violations += 1
        if len(violation_reasons) < 20:
            violation_reasons.append(reason)
        if record_trace and n_viol_trace < 200:
            evs.append({"t": cur[0], "type": "violation", "worker": worker, "reason": reason})
            n_viol_trace += 1

    # --- picker zones: policy wrapper -------------------------------------
    def _part_id(oid: int, z: int) -> str:
        return f"{oid}#z{z}"

    def _parse_part_id(pid) -> tuple | None:
        if not isinstance(pid, str) or "#z" not in pid:
            return None
        head, tail = pid.rsplit("#z", 1)
        try:
            return int(head), int(tail)
        except ValueError:
            return None

    def _part_order_dict(oid: int, z: int) -> dict:
        st = order_static[oid]
        info = part_info[(oid, z)]
        return {"id": _part_id(oid, z), "arrival": st["arrival"],
                "service": st["service"], "promised": st["promised"],
                "promised_departs": st["promised_departs"], "pickable": True,
                "units": info["units"],
                "lines": [{"sku": ln.sku, "slot": ln.slot, "aisle": ln.aisle,
                           "block": ln.block, "x": ln.x, "y": ln.y,
                           "qty": ln.qty} for ln in info["lines"]]}

    def _zone_pickable_parts(zone: int | None, claimed: set) -> list:
        out = []
        for (oid, z) in waiting_parts:
            if (zone is not None and z != zone) or (oid, z) in claimed:
                continue
            if part_status.get((oid, z)) == "waiting" and _part_pickable(oid, z):
                out.append((oid, z))
        out.sort(key=lambda p: order_key[p[0]])
        return out

    def _restricted_obs(obs: dict, worker_ids: set, parts: list) -> dict:
        sub = dict(obs)
        sub["workers"] = [w for w in obs["workers"] if w["id"] in worker_ids]
        sub["orders"] = [_part_order_dict(oid, z) for (oid, z) in parts]
        sub["pack_queue"] = []
        sub["replenishment"] = []
        counts = dict(obs.get("counts", {}))
        counts["waiting"] = len(parts)
        sub["counts"] = counts
        return sub

    def _take_zone_pick(entry, zone, allowed: set, claimed_w: set,
                        claimed_p: set):
        """Validate one wrapper pick entry; claim and translate, or None.

        Drops (silently: policies are zone-unaware) anything infeasible or
        zone-breaking: non-pick tasks, unknown/busy workers, unknown or
        already-claimed parts, multi-zone tours, wrong-zone pickers, cart
        or route violations. Returned dicts carry engine-native ``_parts``.
        """
        if not isinstance(entry, dict) or entry.get("task") != "pick":
            return None
        wid = entry.get("worker")
        if wid in claimed_w or wid not in allowed:
            return None
        if w_state.get(wid) != "idle":
            return None
        if wspec[wid].skills.get("pick", 0) <= 0:
            return None
        olist = entry.get("orders")
        if not isinstance(olist, list) or not 1 <= len(olist) <= CART_O:
            return None
        route_m = entry.get("route", "s_shape")
        if route_m not in ROUTE_METHODS:
            return None
        parts = []
        for pid in olist:
            parsed = _parse_part_id(pid)
            if parsed is None or parsed in claimed_p:
                return None
            oid, zp = parsed
            if part_status.get((oid, zp)) != "waiting":
                return None
            if (oid, zp) not in waiting_parts or not _part_pickable(oid, zp):
                return None
            parts.append(parsed)
        zones_seen = {zp for _, zp in parts}
        if len(zones_seen) != 1:
            return None  # every tour carries one zone's parts only
        zz = next(iter(zones_seen))
        if zone is not None and zz != zone:
            return None
        if wid not in flex_ids and worker_zone.get(wid) != zz:
            return None  # dedicated pickers never leave their zone
        if sum(part_info[p]["units"] for p in parts) > CART_U and (not IS_V2 or len(parts) > 1):
            return None
        claimed_w.add(wid)
        for p in parts:
            claimed_p.add(p)
        return {"worker": wid, "task": "pick", "route": route_m,
                "_parts": parts,
                "orders": sorted({oid for oid, _ in parts})}

    def _zone_decide(base_decide, obs: dict) -> list:
        """Call an unchanged policy once per zone, plus float and pack calls.

        Per-zone call: observation restricted to that zone's dedicated
        pickers (all states, as usual) with that zone's waiting, pickable
        parts presented as orders (same dict shape, string part ids); only
        pick assignments are kept. Floating call: idle flex workers with
        all unclaimed parts (flex may pick any zone, still one zone per
        tour). Full-observation call: only pack and replenish assignments
        are kept. Assignments are merged in call order; worker, part,
        station, order and slot claims are fenced across calls so the merge
        never double-books.
        """
        def _as_list(res):
            if res is None:
                return []
            return res if isinstance(res, list) else []

        merged: list = []
        claimed_w: set = set()
        claimed_p: set = set()
        claimed_pack: set = set()
        claimed_st: set = set()
        claimed_slots: set = set()
        for z in range(n_zones):
            zw = {w["id"] for w in obs["workers"]
                  if worker_zone.get(w["id"]) == z and w["state"] == "idle"}
            zw -= claimed_w
            if not zw:
                continue
            parts = _zone_pickable_parts(z, claimed_p)
            if not parts:
                continue
            for entry in _as_list(base_decide(_restricted_obs(obs, zw, parts))):
                got = _take_zone_pick(entry, z, zw, claimed_w, claimed_p)
                if got is not None:
                    merged.append(got)
        flex_idle = {w["id"] for w in obs["workers"]
                     if w["id"] in flex_ids and w["state"] == "idle"}
        flex_idle -= claimed_w
        if flex_idle:
            parts = _zone_pickable_parts(None, claimed_p)
            if parts:
                sub = _restricted_obs(obs, flex_idle, parts)
                for entry in _as_list(base_decide(sub)):
                    got = _take_zone_pick(entry, None, flex_idle,
                                          claimed_w, claimed_p)
                    if got is not None:
                        merged.append(got)
        for entry in _as_list(base_decide(obs)):
            if not isinstance(entry, dict):
                continue
            task = entry.get("task")
            wid = entry.get("worker")
            if wid in claimed_w:
                continue
            if not isinstance(wid, str) or wid not in wspec:
                continue
            if w_state.get(wid) != "idle":
                continue
            if task == "pack":
                oid2, sid = entry.get("order"), entry.get("station")
                if oid2 in claimed_pack or sid in claimed_st:
                    continue
                claimed_pack.add(oid2)
                claimed_st.add(sid)
                claimed_w.add(wid)
                merged.append({"worker": wid, "task": "pack",
                               "order": oid2, "station": sid})
            elif task == "replenish":
                sid = entry.get("slot")
                if sid in claimed_slots:
                    continue
                claimed_slots.add(sid)
                claimed_w.add(wid)
                merged.append({"worker": wid, "task": "replenish",
                               "slot": sid})
        return merged

    def _exec_zone_pick(entry: dict, t: float, taken_parts: set) -> None:
        """Execute a wrapper pick entry (zone-pure tour over parts)."""
        wid = entry.get("worker")
        parts = entry.get("_parts")
        route_m = entry.get("route", "s_shape")
        if not isinstance(wid, str) or wid not in wspec:
            fail(f"unknown worker {wid!r}", None)
            return
        if w_state.get(wid) != "idle":
            fail(f"busy worker {wid}", wid)
            return
        if wspec[wid].skills.get("pick", 0) <= 0:
            fail(f"missing skill pick {wid}", wid)
            return
        if (not isinstance(parts, list) or not parts
                or not isinstance(route_m, str)
                or route_m not in ROUTE_METHODS):
            fail(f"unpickable order by {wid}", wid)
            return
        if not 1 <= len(parts) <= CART_O:
            fail(f"too many orders/units by {wid}", wid)
            return
        clean = []
        for p in parts:
            if (not isinstance(p, tuple) or len(p) != 2 or p in taken_parts
                    or part_status.get(p) != "waiting"
                    or p not in waiting_parts):
                fail(f"unpickable order by {wid}", wid)
                return
            clean.append(p)
        if len({z for _, z in clean}) != 1:
            fail(f"cross-zone tour by {wid}", wid)
            return
        zz = clean[0][1]
        if wid not in flex_ids and worker_zone.get(wid) != zz:
            fail(f"cross-zone tour by {wid}", wid)
            return
        if any(not _part_pickable(oid, z) for oid, z in clean):
            fail(f"unpickable order by {wid}", wid)
            return
        if sum(part_info[p]["units"] for p in clean) > CART_U and (not IS_V2 or len(clean) > 1):
            fail(f"too many orders/units by {wid}", wid)
            return
        need: dict[str, int] = {}
        pts: list = []
        flat: list = []
        zlord: list = []
        for oid, z in sorted(clean):
            for ln in part_info[(oid, z)]["lines"]:
                need[ln.slot] = need.get(ln.slot, 0) + ln.qty
                pts.append((ln.x, ln.y))
                flat.append(ln)
                zlord.append(oid)
        if IS_V2 and route_m == "printed":
            _ord = sorted(range(len(flat)), key=lambda i: _v2_print_order_key(
                PRINT_RANK, _code_of.get, flat[i].sku, flat[i].slot))
            flat = [flat[i] for i in _ord]
            pts = [pts[i] for i in _ord]
            zlord = [zlord[i] for i in _ord]
        for s, q in need.items():
            reserved[s] = reserved.get(s, 0) + q
        try:
            route = lay.route(pts, depot, pack_drop, route_m)
        except Exception:
            for s, q in need.items():
                reserved[s] = reserved.get(s, 0) - q
            fail(f"unknown route {route_m!r}", wid)
            return
        parents = sorted({oid for oid, _ in clean})
        for p in clean:
            part_status[p] = "picking"
            waiting_parts.discard(p)
            taken_parts.add(p)
        for oid in parents:
            if not any(part_status.get((oid, z)) == "waiting"
                       for z in parent_zones.get(oid, [])):
                take_waiting(oid)
                o_state[oid] = "picking"
        refresh_pickability()
        w_state[wid] = "busy"
        w_idle[wid] = False
        w_task[wid] = "pick"
        w_token[wid] += 1
        tours[wid] = {"orders": parents, "parts": list(clean), "route": route,
                      "idx": 0, "cur_seg": None, "start": t, "walk": 0.0,
                      "wait": 0.0, "need": need, "points_lines": flat,
                      "line_orders": list(zlord),
                      "v2p": dict(V2_PEOPLE.get(wid, {})) if IS_V2 else {},
                      "pick_events": [], "token": w_token[wid],
                      "path": ([[t, depot[0], depot[1]],
                                [t + SETUP, depot[0], depot[1]]]
                               if (IS_V2 and record_trace) else
                               [[t, depot[0], depot[1]]]), "slow": 1.0,
                      "wait_start": None}
        w_busy_until[wid] = None
        emit({"t": t, "type": "pick_start", "worker": wid,
              "orders": list(parents), "route": route_m,
              "path": tours[wid]["path"]})
        w_token[wid] += 1
        tours[wid]["token"] = w_token[wid]
        push(t + SETUP, "task", {"kind": "leg_go", "worker": wid,
                                 "token": tours[wid]["token"]})

    # --- tour helpers ---
    def seg_of(leg) -> tuple | None:
        a, b = getattr(leg, "aisle", None), getattr(leg, "block", None)
        return (a, b) if a is not None else None

    def release_seg(wid: str, seg) -> None:
        if seg is None:
            return
        m = seg_members.get(seg)
        if m and wid in m:
            m.discard(wid)
        q = seg_queue.get(seg)
        if q:
            while q:
                nxt = q[0]
                if nxt not in tours or w_state.get(nxt) not in ("busy", "idle"):
                    q.popleft()
                    continue
                break
            if q:
                nxt = q.popleft()
                if nxt in tours:
                    tours[nxt].pop("waiting_seg", None)
                    _ws = tours[nxt].pop("wait_start", None)
                    if _ws is not None:
                        tours[nxt]["wait"] += max(0.0, cur[0] - _ws)
                        try:
                            _qx, _qy = tours[nxt]["path"][-1][1], tours[nxt]["path"][-1][2]
                        except Exception:
                            _qx, _qy = depot[0], depot[1]
                        tours[nxt]["path"].append([cur[0], _qx, _qy])
                    schedule_leg(nxt, cur[0])

    def schedule_leg(wid: str, t: float) -> None:
        tour = tours.get(wid)
        if tour is None or tour.get("done"):
            return
        legs = tour["route"].legs
        i = tour["idx"]
        if i >= len(legs):
            finish_tour(wid, t)
            return
        leg = legs[i]
        seg = seg_of(leg)
        if seg is not None and seg != tour["cur_seg"]:
            members = seg_members.setdefault(seg, set())
            others = len([m for m in members if m != wid])
            if narrow and others > 0:
                seg_queue.setdefault(seg, deque()).append(wid)
                tour["waiting_seg"] = seg
                if tour.get("wait_start") is None:
                    tour["wait_start"] = t
                    try:
                        _px, _py = tour["path"][-1][1], tour["path"][-1][2]
                    except Exception:
                        _px, _py = depot[0], depot[1]
                    tour["path"].append([t, _px, _py])
                return
            tour["waiting_seg"] = None
            tour["slow"] = (1.0 + 0.15 * others) if not narrow else 1.0
            members.add(wid)
            tour["cur_seg"] = seg
        else:
            tour["slow"] = 1.0
        dur = float(leg.length) * tour["slow"] / (WALK * wspec[wid].speed)
        tour["leg_dur"] = dur
        w_token[wid] += 1
        tour["token"] = w_token[wid]
        push(t + dur, "task", {"kind": "leg", "worker": wid, "token": tour["token"]})

    def finish_tour(wid: str, t: float) -> None:
        nonlocal lines_picked, pick_busy, walk_min, tour_min, congest, pick_skill_busy
        tour = tours.pop(wid, None)
        if tour is None:
            return
        if tour["cur_seg"] is not None:
            release_seg(wid, tour["cur_seg"])
        dur = t - tour["start"]
        pick_busy += dur
        pick_skill_busy += dur
        walk_min += tour["walk"]
        tour_min += dur
        tour_lengths.append(float(tour["route"].length))
        congest += tour["wait"]
        if zones_on and "parts" in tour:
            # Zone parts land at the pack drop; the parent order becomes
            # packable only once every part has arrived (consolidation).
            for (oid, z) in tour["parts"]:
                part_status[(oid, z)] = "picked"
            for oid in tour["orders"]:
                if all(part_status.get((oid, z)) == "picked"
                       for z in parent_zones.get(oid, [])):
                    o_state[oid] = "packqueue"
                    picked_at[oid] = t
                    pack_queue.append(oid)
                    lines_picked += len(orders_by_id[oid].lines)
        else:
            for oid in tour["orders"]:
                o_state[oid] = "packqueue"
                picked_at[oid] = t
                pack_queue.append(oid)
                lines_picked += len(orders_by_id[oid].lines)
        for s, q in tour["need"].items():
            reserved[s] = reserved.get(s, 0) - q
            stock[s] = stock.get(s, 0) - q
            if stock[s] < 0:
                stock[s] = 0
            _track_stock(s)
            if stock[s] <= 0 and any(
                    o_state.get(oid) == "waiting"
                    and any(ln.slot == s for ln in orders_by_id[oid].lines)
                    for oid in waiting):
                emit({"t": t, "type": "stockout", "slot": s})
        refresh_pickability()
        for ln in tour["pick_events"]:
            if IS_V2 and len(ln) > 4:
                emit({"t": ln[0], "type": "pick_line", "worker": wid, "slot": ln[1],
                      "sku": ln[2], "qty": ln[3], "order": ln[4], "bin": ln[5],
                      "code": ln[6], "search": ln[7], "pick": ln[8]})
            else:
                emit({"t": ln[0], "type": "pick_line", "worker": wid, "slot": ln[1],
                      "sku": ln[2], "qty": ln[3]})
        emit({"t": t, "type": "pick_end", "worker": wid, "orders": list(tour["orders"])})
        w_idle[wid] = True
        w_state[wid] = "idle"
        w_task[wid] = None
        w_busy_until[wid] = None
        w_last_end[wid] = t
        if record_trace:
            tour["path"].append([t, pack_drop[0], pack_drop[1]])
        if w_deferred[wid] is not None:
            ln = w_deferred[wid]
            w_deferred[wid] = None
            start_break(wid, t, ln)

    def start_break(wid: str, t: float, length: float) -> None:
        w_state[wid] = "break"
        w_idle[wid] = False
        w_break_until[wid] = t + length
        w_busy_until[wid] = t + length
        _ev: dict = {"t": t, "type": "break_start", "worker": wid, "end": t + length}
        if IS_V2:
            _paid = True
            try:
                _bi = w_next_brk.get(wid, 0)
                _paid = bool(w_break_paid.get(wid, [])[_bi - 1])
            except (IndexError, TypeError):
                _paid = True
            _ev["paid"] = _paid
            _ev["kind"] = "meal" if not _paid else "break"
        emit(_ev)
        push(t + length, "break_end", {"worker": wid})

    cur = [0.0]
    end_time = HOR
    import math as _m
    snap_hist: list[tuple] = []

    while heap:
        t = heap[0][0]
        if t > HOR + 1e-12:
            break
        # time integration for stockout blocking (pickability constant between events)
        dt = t - cur[0]
        if dt > 0:
            stockout_min += n_unpickable * dt
            cur[0] = t
        batch = []
        while heap and abs(heap[0][0] - t) < 1e-12:
            batch.append(heapq.heappop(heap))
        for (_tt, _rk, _sq, kind, payload) in batch:
            if kind == "arrival":
                oid = payload["order"]
                if o_state.get(oid) == "future":
                    o_state[oid] = "waiting"
                    add_waiting(oid)
                    arrived += 1
                    o = orders_by_id[oid]
                    _aev: dict = {"t": t, "type": "arrive", "order": oid, "service": o.service,
                                  "promised": o.promised}
                    if IS_V2:
                        _aev["units"] = o.units
                        _aev["lines"] = len(o.lines)
                    emit(_aev)
            elif kind == "equip_down":
                eq = payload["equip"]
                if eq == "C1":
                    conv_up = False
                    conv_down_until = None
                    emit({"t": t, "type": "equipment_down", "equipment": eq})
                elif eq in s_up:
                    s_up[eq] = False
                    emit({"t": t, "type": "equipment_down", "equipment": eq})
                    if s_busy[eq] and s_cur[eq] is not None:
                        wid2 = s_cur[eq]["worker"]
                        oid2 = s_cur[eq]["order"]
                        s_busy[eq] = False
                        s_cur[eq] = None
                        o_state[oid2] = "packqueue"
                        if oid2 not in pack_queue:
                            pack_queue.insert(0, oid2)
                        w_idle[wid2] = True
                        w_state[wid2] = "idle"
                        w_task[wid2] = None
                        w_busy_until[wid2] = None
                        w_last_end[wid2] = t
                        emit({"t": t, "type": "pack_abort", "worker": wid2,
                              "order": oid2, "station": eq})
                        if w_deferred[wid2] is not None:
                            ln = w_deferred[wid2]
                            w_deferred[wid2] = None
                            start_break(wid2, t, ln)
            elif kind == "equip_up":
                eq = payload["equip"]
                if eq == "C1":
                    conv_up = True
                    conv_down_until = None
                    emit({"t": t, "type": "equipment_up", "equipment": eq})
                    for tr in list(transit):
                        if tr["ready"] <= t + 1e-12:
                            transit.remove(tr)
                            staged[tr["order"]] = t
                            o_state[tr["order"]] = "staged"
                            emit({"t": t, "type": "staged", "order": tr["order"]})
                elif eq in s_up:
                    s_up[eq] = True
                    emit({"t": t, "type": "equipment_up", "equipment": eq})
            elif kind == "break_start":
                wid2, ln = payload["worker"], payload["length"]
                if wid2 not in wspec:
                    continue
                if w_next_brk[wid2] >= len(w_breaks[wid2]):
                    continue
                w_next_brk[wid2] += 1
                if w_state[wid2] == "busy":
                    w_deferred[wid2] = ln
                elif w_state[wid2] == "idle":
                    start_break(wid2, t, ln)
                else:
                    w_deferred[wid2] = ln
            elif kind == "break_end":
                wid2 = payload["worker"]
                if w_state.get(wid2) == "break":
                    w_state[wid2] = "idle"
                    w_idle[wid2] = True
                    w_task[wid2] = None
                    w_busy_until[wid2] = None
                    w_break_until[wid2] = None
                    emit({"t": t, "type": "break_end", "worker": wid2})
            elif kind == "task":
                sub = payload.get("kind")
                if sub == "leg":
                    wid2, tok = payload["worker"], payload["token"]
                    tour = tours.get(wid2)
                    if tour is None or tour.get("token") != tok:
                        continue
                    if w_state.get(wid2) == "break":
                        continue
                    legs = tour["route"].legs
                    i = tour["idx"]
                    leg = legs[i]
                    seg = seg_of(leg)
                    # membership was recorded at schedule (entry) time; nothing to add here.
                    tour["walk"] += tour.get("leg_dur", 0.0)
                    tour["path"].append([t, leg.x1, leg.y1])
                    pk = getattr(leg, "pick", None)
                    tt2 = t
                    if pk is not None:
                        line = tour["points_lines"][pk]
                        if IS_V2:
                            _vp = tour.get("v2p") or {}
                            _skus = V2_BINS.get(line.slot, [line.sku])
                            _tot, _srch, _pck = _v2_shelf_min(
                                PL, PU, SEARCH_SHARE, line.qty,
                                _vp.get("tenure_days", 60),
                                _vp.get("novice", False),
                                len(_skus) if _skus else 1,
                                _vp.get("rate", 1.0))
                            pd = _tot
                            tour["pick_time"] = tour.get("pick_time", 0.0) + pd
                            _lord = tour.get("line_orders") or []
                            _oid = _lord[pk] if pk < len(_lord) else -1
                            tour["pick_events"].append(
                                (t + pd, line.slot, line.sku, line.qty, _oid,
                                 line.slot, _code_of.get(line.sku, f"SKU{line.sku:05d}"),
                                 _srch, _pck))
                        else:
                            pd = PL + PU * line.qty
                            tour["pick_time"] = tour.get("pick_time", 0.0) + pd
                            tour["pick_events"].append((t + pd, line.slot, line.sku, line.qty))
                        tt2 = t + pd
                        tour["path"].append([tt2, leg.x1, leg.y1])
                    # release previous seg if next leg leaves it
                    nxt_seg = seg_of(legs[i + 1]) if i + 1 < len(legs) else None
                    if seg is not None and nxt_seg != seg:
                        old = seg
                        tour["cur_seg"] = None
                        m = seg_members.get(old)
                        if m and wid2 in m:
                            m.discard(wid2)
                        q = seg_queue.get(old)
                        if q and q:
                            cand = q.popleft()
                            if cand in tours:
                                tours[cand].pop("waiting_seg", None)
                                # narrow wait ends now: repeated point + accounting
                                _ws = tours[cand].pop("wait_start", None)
                                if _ws is not None:
                                    tours[cand]["wait"] += max(0.0, tt2 - _ws)
                                    try:
                                        _qx, _qy = tours[cand]["path"][-1][1], tours[cand]["path"][-1][2]
                                    except Exception:
                                        _qx, _qy = depot[0], depot[1]
                                    tours[cand]["path"].append([tt2, _qx, _qy])
                                schedule_leg(cand, tt2)
                                # waiting time added at waiter side below
                        # fix: exited
                    tour["idx"] = i + 1
                    if i + 1 >= len(legs):
                        # add drop (+v2 sort) then finish
                        _nords = len(tour.get("orders", []))
                        _sort = (SORT_M * _nords if (IS_V2 and _nords >= 2) else 0.0)
                        tfin = tt2 + DROP + _sort
                        tour["wait_end_fix"] = tfin
                        # emulate drop as immediate (no event) but keep busy until tfin
                        w_busy_until[wid2] = tfin
                        # schedule finish as task event
                        w_token[wid2] += 1
                        tour["token"] = w_token[wid2]
                        tour["drop"] = DROP + _sort
                        tour["sort"] = _sort
                        tour["finish_at"] = tfin
                        if record_trace:
                            tour["path"].append([tfin, pack_drop[0], pack_drop[1]])
                        push(tfin, "task", {"kind": "tour_fin", "worker": wid2,
                                            "token": tour["token"]})
                    else:
                        # small pick dwell before next leg
                        if tt2 > t:
                            w_token[wid2] += 1
                            tour["token"] = w_token[wid2]
                            tour["dwell_until"] = tt2
                            push(tt2, "task", {"kind": "leg_go", "worker": wid2,
                                               "token": tour["token"]})
                        else:
                            schedule_leg(wid2, t)
                elif sub == "leg_go":
                    wid2, tok = payload["worker"], payload["token"]
                    tour = tours.get(wid2)
                    if tour is None or tour.get("token") != tok:
                        continue
                    schedule_leg(wid2, t)
                elif sub == "tour_fin":
                    wid2, tok = payload["worker"], payload["token"]
                    tour = tours.get(wid2)
                    if tour is None or tour.get("token") != tok:
                        continue
                    finish_tour(wid2, t)
                elif sub == "pack_end":
                    wid2, tok = payload["worker"], payload["token"]
                    if w_token.get(wid2) != tok:
                        continue
                    sid, oid2 = payload["station"], payload["order"]
                    if o_state.get(oid2) != "packing":
                        continue
                    s_busy[sid] = False
                    s_cur[sid] = None
                    w_idle[wid2] = True
                    w_state[wid2] = "idle"
                    w_task[wid2] = None
                    w_busy_until[wid2] = None
                    w_last_end[wid2] = t
                    pack_skill_busy += payload.get("dur", 0.0)
                    o_state[oid2] = "transit"
                    transit.append({"order": oid2, "ready": t + CONVEY})
                    push(t + CONVEY, "task", {"kind": "convey", "order": oid2})
                    emit({"t": t, "type": "pack_end", "worker": wid2, "order": oid2,
                          "station": sid})
                    if w_deferred[wid2] is not None:
                        ln = w_deferred[wid2]
                        w_deferred[wid2] = None
                        start_break(wid2, t, ln)
                elif sub == "convey":
                    oid2 = payload["order"]
                    tr = next((x for x in transit if x["order"] == oid2), None)
                    if tr is None:
                        continue
                    if not conv_up:
                        continue  # stays until equip_up flushes
                    if tr["ready"] > t + 1e-12:
                        push(tr["ready"], "task", {"kind": "convey", "order": oid2})
                        continue
                    transit.remove(tr)
                    staged[oid2] = t
                    o_state[oid2] = "staged"
                    emit({"t": t, "type": "staged", "order": oid2})
                elif sub == "replen_end":
                    wid2, tok = payload["worker"], payload["token"]
                    if w_token.get(wid2) != tok:
                        continue
                    sid = payload["slot"]
                    stock[sid] = scenario.slot_capacity
                    _track_stock(sid)
                    replen_busy.pop(sid, None)
                    refresh_pickability()
                    w_idle[wid2] = True
                    w_state[wid2] = "idle"
                    w_task[wid2] = None
                    w_busy_until[wid2] = None
                    w_last_end[wid2] = t
                    emit({"t": t, "type": "replen_end", "worker": wid2, "slot": sid})
                    if w_deferred[wid2] is not None:
                        ln = w_deferred[wid2]
                        w_deferred[wid2] = None
                        start_break(wid2, t, ln)
            elif kind == "truck":
                tid = payload["truck"]
                dep = next(d["departs"] for d in trucks if d["id"] == tid)
                cut = dep - LOAD_CUT
                if IS_V2:
                    _ti = next((k for k, d in enumerate(trucks) if d["id"] == tid), -1)
                    due_ids = [oid for oid, st in staged.items()
                               if st <= cut + 1e-12
                               and 0 <= oid < len(ORDER_TRUCK)
                               and int(ORDER_TRUCK[oid]) == _ti]
                else:
                    due_ids = [oid for oid, st in staged.items() if st <= cut + 1e-12]
                late_n = 0
                shipped_ids = []
                for oid2 in sorted(due_ids):
                    o = orders_by_id[oid2]
                    staged.pop(oid2)
                    o_state[oid2] = "shipped"
                    on = True if o.promised_departs is None else (dep <= o.promised_departs + 1e-12)
                    if o.promised == "NEXT":
                        on = True
                    shipped[oid2] = {"truck": tid, "departs": dep, "on_time": on}
                    shipped_ids.append(oid2)
                    if not on and o.promised != "NEXT":
                        late_n += 1
                emit({"t": t, "type": "truck_depart", "truck": tid, "orders": shipped_ids,
                      "late": late_n, "missed": len(staged)})
            elif kind == "tick":
                pass
        if record_trace:
            snap_hist.append((t, len(waiting)))
        if policy_errors >= 200:
            end_time = t
            break
        if t >= HOR - 1e-12:
            end_time = HOR
            break
        # decision epoch?
        idle_any = any(w_state[w] == "idle" for w in wids)
        if idle_any and t < HOR - 1e-12:
            has_pick = len(waiting) > n_unpickable
            has_pack = len(pack_queue) > 0
            has_repl = has_replen_needed()
            if has_pick or has_pack or has_repl:
                obs = build_obs(t)
                try:
                    res = (_zone_decide(decide, obs) if zones_on
                           else decide(obs))
                except Exception as exc:  # noqa: BLE001
                    policy_errors += 1
                    tb = traceback.format_exc().strip().splitlines()
                    last = tb[-1] if tb else ""
                    msg = f"{type(exc).__name__}: {exc} | {last}"[:500]
                    if first_error is None:
                        first_error = msg
                    if record_trace and n_err_trace < 5:
                        evs.append({"t": t, "type": "policy_error", "message": msg})
                        n_err_trace += 1
                    if policy_errors >= 200:
                        end_time = t
                        break
                    continue
                if res is None:
                    res = []
                if not isinstance(res, list):
                    res = []
                taken_picking: set[int] = set()
                taken_packing: set[int] = set()
                taken_st: set[str] = set()
                taken_parts: set = set()
                for entry in res:
                    if not isinstance(entry, dict):
                        fail("not a dict", None)
                        continue
                    wid2, task = entry.get("worker"), entry.get("task")
                    if task not in ("pick", "pack", "replenish"):
                        fail(f"unknown task {task!r}", wid2 if isinstance(wid2, str) else None)
                        continue
                    if not isinstance(wid2, str) or wid2 not in wspec:
                        fail(f"unknown worker {wid2!r}", None)
                        continue
                    if w_state.get(wid2) != "idle":
                        fail(f"busy worker {wid2}", wid2)
                        continue
                    sk = wspec[wid2].skills
                    if task == "pick":
                        if zones_on:
                            _exec_zone_pick(entry, t, taken_parts)
                            continue
                        if sk.get("pick", 0) <= 0:
                            fail(f"missing skill pick {wid2}", wid2)
                            continue
                        olist = entry.get("orders")
                        route_m = entry.get("route", "s_shape")
                        if route_m not in ROUTE_METHODS:
                            fail(f"unknown route {route_m!r}", wid2)
                            continue
                        if (not isinstance(olist, list) or not (1 <= len(olist) <= CART_O)):
                            fail(f"too many orders/units by {wid2}", wid2)
                            continue
                        ok = all(isinstance(x, int) and x in waiting and x not in taken_picking
                                 for x in olist)
                        if not ok:
                            fail(f"unpickable order by {wid2}", wid2)
                            continue
                        tot_u = sum(orders_by_id[x].units for x in olist)
                        if tot_u > CART_U and not (IS_V2 and len(olist) == 1):
                            fail(f"too many orders/units by {wid2}", wid2)
                            continue
                        if any(not is_pickable(x) for x in olist):
                            fail(f"unpickable order by {wid2}", wid2)
                            continue
                        # reserve + route
                        need: dict[str, int] = {}
                        pts = []
                        flat = []
                        lord = []
                        for x in olist:
                            for ln in orders_by_id[x].lines:
                                need[ln.slot] = need.get(ln.slot, 0) + ln.qty
                                pts.append((ln.x, ln.y))
                                flat.append(ln)
                                lord.append(x)
                        if IS_V2 and route_m == "printed":
                            _ord = sorted(range(len(flat)), key=lambda i: _v2_print_order_key(
                                PRINT_RANK, _code_of.get,
                                flat[i].sku, flat[i].slot))
                            flat = [flat[i] for i in _ord]
                            pts = [pts[i] for i in _ord]
                            lord = [lord[i] for i in _ord]
                        for s, q in need.items():
                            reserved[s] = reserved.get(s, 0) + q
                        try:
                            route = lay.route(pts, depot, pack_drop, route_m)
                        except Exception:
                            for s, q in need.items():
                                reserved[s] = reserved.get(s, 0) - q
                            fail(f"unknown route {route_m!r}", wid2)
                            continue
                        for x in olist:
                            take_waiting(x)
                            taken_picking.add(x)
                            o_state[x] = "picking"
                        refresh_pickability()
                        w_state[wid2] = "busy"
                        w_idle[wid2] = False
                        w_task[wid2] = "pick"
                        w_token[wid2] += 1
                        _v2p = dict(V2_PEOPLE.get(wid2, {})) if IS_V2 else {}
                        _path0 = [[t, depot[0], depot[1]]]
                        if IS_V2 and record_trace:
                            _path0.append([t + SETUP, depot[0], depot[1]])
                        tours[wid2] = {"orders": list(olist), "route": route, "idx": 0,
                                       "cur_seg": None, "start": t, "walk": 0.0, "wait": 0.0,
                                       "need": need, "points_lines": flat,
                                       "line_orders": list(lord), "v2p": _v2p,
                                       "pick_events": [], "token": w_token[wid2],
                                       "path": _path0, "slow": 1.0,
                                       "wait_start": None}
                        # setup time: busy until at least t+SETUP; legs start after setup
                        w_busy_until[wid2] = None
                        emit({"t": t, "type": "pick_start", "worker": wid2,
                              "orders": list(olist), "route": route_m,
                              "path": tours[wid2]["path"]})
                        w_token[wid2] += 1
                        tours[wid2]["token"] = w_token[wid2]
                        push(t + SETUP, "task", {"kind": "leg_go", "worker": wid2,
                                                 "token": tours[wid2]["token"]})
                    elif task == "pack":
                        if sk.get("pack", 0) <= 0:
                            fail(f"missing skill pack {wid2}", wid2)
                            continue
                        oid2, sid = entry.get("order"), entry.get("station")
                        if oid2 not in pack_queue or oid2 in taken_packing:
                            fail(f"order not in pack queue by {wid2}", wid2)
                            continue
                        if sid not in st_speed or not s_up[sid] or s_busy[sid] or sid in taken_st:
                            fail(f"down station {sid}", wid2)
                            continue
                        o = orders_by_id[oid2]
                        dur = (PB + PNL * len(o.lines) + PNU * o.units) / (
                            st_speed[sid] * sk.get("pack", 1.0))
                        pack_queue.remove(oid2)
                        taken_packing.add(oid2)
                        taken_st.add(sid)
                        o_state[oid2] = "packing"
                        w_state[wid2] = "busy"
                        w_idle[wid2] = False
                        w_task[wid2] = "pack"
                        w_busy_until[wid2] = t + dur
                        s_busy[sid] = True
                        s_cur[sid] = {"worker": wid2, "order": oid2, "end": t + dur}
                        w_token[wid2] += 1
                        emit({"t": t, "type": "pack_start", "worker": wid2, "order": oid2,
                              "station": sid, "end": t + dur})
                        push(t + dur, "task", {"kind": "pack_end", "worker": wid2,
                                               "station": sid, "order": oid2,
                                               "token": w_token[wid2], "dur": dur})
                    else:
                        if sk.get("replenish", 0) <= 0:
                            fail(f"missing skill replenish {wid2}", wid2)
                            continue
                        sid = entry.get("slot")
                        if sid not in slot_info:
                            fail(f"unknown slot {sid}", wid2)
                            continue
                        if stock.get(sid, 0) >= scenario.slot_capacity or sid in replen_busy:
                            fail(f"replenish full {sid}", wid2)
                            continue
                        info = slot_info[sid]
                        d = dist(reserve, (info["x"], info["y"])) + dist(
                            (info["x"], info["y"]), reserve)
                        dur = d / (WALK * wspec[wid2].speed) + REPL_H
                        replen_busy[sid] = wid2
                        replen_count += 1
                        w_state[wid2] = "busy"
                        w_idle[wid2] = False
                        w_task[wid2] = "replenish"
                        w_busy_until[wid2] = t + dur
                        w_token[wid2] += 1
                        emit({"t": t, "type": "replen_start", "worker": wid2, "slot": sid,
                              "path": [[t, reserve[0], reserve[1]],
                                       [t + dur / 2, info["x"], info["y"]],
                                       [t + dur, reserve[0], reserve[1]]]})
                        push(t + dur, "task", {"kind": "replen_end", "worker": wid2,
                                               "slot": sid, "token": w_token[wid2]})
    # horizon: finish integration
    if cur[0] < HOR and end_time >= HOR:
        stockout_min += n_unpickable * (HOR - cur[0])
        cur[0] = HOR
        end_time = HOR

    due = [o for o in scenario.orders if o.promised != "NEXT"]
    unsh = {o.id for o in due if o.id not in shipped}
    pen = 0.0
    for oid, s in shipped.items():
        o = orders_by_id[oid]
        if o.promised == "NEXT":
            continue
        if not s["on_time"]:
            pen += PEN_L.get(o.service, 4.0)
    for oid in unsh:
        pen += PEN_U.get(orders_by_id[oid].service, 10.0)
    n_next = sum(1 for oid in shipped if orders_by_id[oid].promised == "NEXT")
    present_ids = list(wids)
    regular = len(present_ids) * ((PAID_MIN if IS_V2 else 480.0) / 60.0) * WAGE
    ot_min = 0.0
    for w in present_ids:
        le = w_last_end.get(w)
        if le is None:
            continue
        ot_min += max(0.0, min(le, end_time) - SH_END)
    ot_cost = ot_min * WAGE / 60.0 * OT
    # down minutes within [0, end]
    s_down = 0.0
    for (eq, a, b) in scenario.equipment_downs:
        if eq == "C1":
            continue
        s_down += max(0.0, min(b, end_time) - max(a, 0.0))
    c_down = 0.0
    for (eq, a, b) in scenario.equipment_downs:
        if eq != "C1":
            continue
        c_down += max(0.0, min(b, end_time) - max(a, 0.0))
    metrics = build_dc_metrics(
        orders_due=due, shipped={k: {"on_time": v["on_time"]} for k, v in shipped.items()},
        unshipped_due=unsh, next_day_shipped=n_next, lines_picked=lines_picked,
        pick_busy_min=max(pick_busy, 1e-9), walk_min=walk_min, tour_min=max(tour_min, 1e-9),
        tour_lengths=tour_lengths, congestion_wait_min=congest,
        stockout_blocked_order_min=stockout_min, replenishments=replen_count,
        regular_cost=regular, overtime_cost=ot_cost, penalty_cost=pen,
        pick_busy_by_skill=pick_skill_busy, pick_present_min=pick_present,
        pack_busy_min=pack_skill_busy, pack_present_min=pack_present,
        station_down_min=s_down, conveyor_down_min=c_down, violations=violations,
        policy_errors=policy_errors, first_error=first_error,
        penalty_late=PEN_L, penalty_unshipped=PEN_U)
    metrics["overtime_hours"] = ot_min / 60.0
    metrics["overtime_minutes"] = ot_min
    reward = compute_dc_reward(metrics)
    trace = None
    if record_trace:
        for wid2, tour in list(tours.items()):
            tour["path"].append([end_time, tour["path"][-1][1], tour["path"][-1][2]])
        meta_slots = [{"id": sid, "x": v["x"], "y": v["y"]} for sid, v in slot_info.items()]
        snaps = []
        kk = 5.0
        while kk < end_time - 1e-12:
            snaps.append({"t": kk, "waiting": len(waiting), "staged": len(staged),
                          "stockouts": sum(1 for s in stock if stock[s] <= 0),
                          "cost": regular})
            kk += 5.0
        snaps.append({"t": float(end_time), "waiting": len(waiting), "staged": len(staged),
                      "stockouts": sum(1 for s in stock if stock[s] <= 0), "cost": regular})
        trace = {"schema": ("opsr-dc-trace-2" if IS_V2 else "opsr-dc-trace-1"),
                 "meta": {"scenario": scenario.name, "family": scenario.family,
                          "seed": scenario.seed, "policy": policy_label,
                          "shift_end": SH_END, "horizon": HOR, "end_time": end_time,
                          **({"v2": dict(V2), "clock0": CLOCK0} if IS_V2 else {}),
                          "layout": {"name": scenario.layout, "narrow": narrow,
                                     "slots": meta_slots},
                          "zones": ({"bounds": list(zone_bounds),
                                     "worker_zone": {w: worker_zone[w]
                                                     for w in wids
                                                     if w in worker_zone}}
                                    if zones_on else None),
                          "workers": [{"id": w, "skills": dict(wspec[w].skills),
                                       "speed": wspec[w].speed} for w in wids],
                          "stations": [{"id": s, "speed": st_speed[s]} for s in st_speed],
                          "trucks": trucks},
                 "events": sorted(evs, key=lambda e: e["t"]),
                 "snapshots": snaps, "metrics": dict(metrics), "reward": reward}
    return {"metrics": metrics, "reward": reward,
            "violation_reasons": list(violation_reasons), "trace": trace}
