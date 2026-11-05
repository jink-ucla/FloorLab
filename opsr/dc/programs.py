"""DC policy programs: FIFO_DC, WAVE_DC, TEMPLATE_DC (SPEC_DC 6).

Sandboxed exactly like v1 (via ``opsr.policy.sandbox``): each source must
pass ``validate_source`` and run under ``load_policy``. All three return a
list of assignment dicts per ``decide(obs)`` call and never raise.

Common safety pattern: only idle workers are assigned; pick batches use
only ``pickable`` orders within cart limits; pack uses only free, up
stations; replenish uses only slots below capacity with nothing running;
and slots committed earlier in the same call are fenced off so two
batches can never overdraw the same slot (the engine checks pickability
against stock already reserved by earlier assignments in the list).
"""

from __future__ import annotations

from opsr.envs import clip_to_bounds, params_within_bounds
from opsr.policy.programs import get_params, set_params, structure_signature

__all__ = [
    "FIFO_DC",
    "WAVE_DC",
    "TEMPLATE_DC",
    "PROGRAMS_DC",
    "PARAM_BOUNDS_DC",
    "get_params",
    "set_params",
    "clip_params",
    "params_in_bounds",
    "structure_signature",
]

PARAM_BOUNDS_DC = {
    "express_bonus": (0.0, 120.0, "float"),
    "batch_max_orders": (1, 8, "int"),
    "batch_window": (0.0, 240.0, "float"),
    "route_method_idx": (0, 4, "int"),
    "flex_pack_threshold": (0.0, 4.0, "float"),
    "replen_slack": (0.0, 15.0, "float"),
    "overtime_slack": (-600.0, 60.0, "float"),
    "prefer_fast_station": (0, 1, "bool"),
}


def clip_params(params: dict) -> dict:
    """Clip params to PARAM_BOUNDS_DC, coercing to the declared kind."""
    return clip_to_bounds(params, PARAM_BOUNDS_DC)


def params_in_bounds(params: dict) -> bool:
    """Check that params match PARAM_BOUNDS_DC keys and bounds."""
    return params_within_bounds(params, PARAM_BOUNDS_DC)


FIFO_DC = '''"""FIFO DC policy: pick by arrival, pack in queue order.

Pick workers take the earliest-arrived pickable order, one order per
tour, route s_shape. Pack-only workers pack the pack queue in order.
Flex workers clear waiting slots first, then pick, then pack.
Claimed orders, stations and slots are tracked so every emitted
assignment is feasible.
"""

def decide(obs):
    try:
        return fifo_shifts(obs)
    except Exception:
        return []


def slot_used(order, used_slot):
    for ln in order.get("lines", []):
        if ln.get("slot") in used_slot:
            return True
    return False


def mark_slots(order, used_slot):
    for ln in order.get("lines", []):
        used_slot.add(ln.get("slot"))


def first_pack(pack_queue, free_st, used_pack, used_st):
    station = None
    for s in free_st:
        if s.get("id") not in used_st:
            station = s
            break
    if station is None:
        return None
    for o in pack_queue:
        if o.get("id") not in used_pack:
            return (o, station)
    return None


def fifo_shifts(obs):
    cfg = obs.get("config", {})
    cart_u = cfg.get("cart_max_units", 40)
    methods = cfg.get("route_methods", [])
    route = "s_shape"
    if methods and route not in methods:
        route = methods[0]
    idle = sorted(
        [w for w in obs.get("workers", []) if w.get("state") == "idle"],
        key=lambda w: w.get("id", ""))
    ranked = sorted(
        [o for o in obs.get("orders", []) if o.get("pickable")],
        key=lambda o: (o.get("arrival", 0.0), o.get("id", 0)))
    free_st = sorted(
        [s for s in obs.get("stations", []) if s.get("up") and not s.get("busy")],
        key=lambda s: s.get("id", ""))
    repl = sorted(
        [r for r in obs.get("replenishment", [])
         if not r.get("in_progress") and r.get("stock", 0) < r.get("capacity", 30)],
        key=lambda r: (-r.get("orders_blocked", 0), r.get("stock", 0),
                       r.get("slot", "")))
    pack_queue = obs.get("pack_queue", [])
    used_order = set()
    used_pack = set()
    used_st = set()
    used_slot = set()
    actions = []
    for w in idle:
        wid = w.get("id")
        skills = w.get("skills", {})
        can_pick = skills.get("pick", 0) > 0
        can_pack = skills.get("pack", 0) > 0
        can_repl = skills.get("replenish", 0) > 0
        flex = can_pick and can_pack
        if flex and can_repl:
            choice = None
            for r in repl:
                if r.get("slot") not in used_slot:
                    choice = r
                    break
            if choice is not None:
                actions.append({"worker": wid, "task": "replenish",
                                "slot": choice.get("slot")})
                used_slot.add(choice.get("slot"))
                continue
        if can_pick and (flex or not can_pack):
            lead = None
            for o in ranked:
                if o.get("id") in used_order:
                    continue
                if o.get("units", 0) > cart_u:
                    continue
                if slot_used(o, used_slot):
                    continue
                lead = o
                break
            if lead is not None:
                actions.append({"worker": wid, "task": "pick",
                                "orders": [lead.get("id")], "route": route})
                used_order.add(lead.get("id"))
                mark_slots(lead, used_slot)
                continue
        if can_pack:
            got = first_pack(pack_queue, free_st, used_pack, used_st)
            if got is not None:
                order, station = got
                actions.append({"worker": wid, "task": "pack",
                                "order": order.get("id"),
                                "station": station.get("id")})
                used_pack.add(order.get("id"))
                used_st.add(station.get("id"))
    return actions
'''

WAVE_DC = '''"""WAVE DC policy: earliest promised truck first, batched tours.

Pickable orders rank by promised departure, then arrival, then id.
Each idle pick worker takes the first fitting lead plus later orders in
rank order while the cart allows, route s_shape. Pack workers take the
pack queue ranked the same way. Flex workers clear blocked slots first,
then balance pack against pick, then clear preventive slots.
"""

def decide(obs):
    try:
        return wave_shifts(obs)
    except Exception:
        return []


def due_key(order):
    promised = order.get("promised_departs")
    if promised is None:
        promised = 1000000000.0
    return (promised, order.get("arrival", 0.0), order.get("id", 0))


def slot_used(order, used_slot):
    for ln in order.get("lines", []):
        if ln.get("slot") in used_slot:
            return True
    return False


def mark_slots(order, used_slot):
    for ln in order.get("lines", []):
        used_slot.add(ln.get("slot"))


def wave_batch(lead, ranked, used_order, used_slot, max_o, max_u):
    batch = [lead]
    total = lead.get("units", 0)
    local = set()
    for ln in lead.get("lines", []):
        local.add(ln.get("slot"))
    for o in ranked:
        if len(batch) >= max_o:
            break
        if o.get("id") == lead.get("id") or o.get("id") in used_order:
            continue
        if total + o.get("units", 0) > max_u:
            continue
        if slot_used(o, used_slot) or slot_used(o, local):
            continue
        batch.append(o)
        total = total + o.get("units", 0)
        for ln in o.get("lines", []):
            local.add(ln.get("slot"))
    return batch


def wave_shifts(obs):
    cfg = obs.get("config", {})
    max_o = cfg.get("cart_max_orders", 8)
    max_u = cfg.get("cart_max_units", 40)
    methods = cfg.get("route_methods", [])
    route = "s_shape"
    if methods and route not in methods:
        route = methods[0]
    idle = sorted(
        [w for w in obs.get("workers", []) if w.get("state") == "idle"],
        key=lambda w: w.get("id", ""))
    ranked = sorted(
        [o for o in obs.get("orders", []) if o.get("pickable")], key=due_key)
    pack_ranked = sorted(
        list(obs.get("pack_queue", [])), key=due_key)
    free_st = sorted(
        [s for s in obs.get("stations", []) if s.get("up") and not s.get("busy")],
        key=lambda s: s.get("id", ""))
    repl = sorted(
        [r for r in obs.get("replenishment", [])
         if not r.get("in_progress") and r.get("stock", 0) < r.get("capacity", 30)],
        key=lambda r: (-r.get("orders_blocked", 0), r.get("stock", 0),
                       r.get("slot", "")))
    used_order = set()
    used_pack = set()
    used_st = set()
    used_slot = set()
    actions = []
    for w in idle:
        wid = w.get("id")
        skills = w.get("skills", {})
        can_pick = skills.get("pick", 0) > 0
        can_pack = skills.get("pack", 0) > 0
        can_repl = skills.get("replenish", 0) > 0
        flex = can_pick and can_pack
        if flex and can_repl:
            urgent = None
            for r in repl:
                if r.get("slot") in used_slot:
                    continue
                if r.get("orders_blocked", 0) > 0:
                    urgent = r
                    break
            if urgent is not None:
                actions.append({"worker": wid, "task": "replenish",
                                "slot": urgent.get("slot")})
                used_slot.add(urgent.get("slot"))
                continue
        pack_left = 0
        for o in pack_ranked:
            if o.get("id") not in used_pack:
                pack_left = pack_left + 1
        free_left = 0
        for s in free_st:
            if s.get("id") not in used_st:
                free_left = free_left + 1
        want_pack = can_pack and (not can_pick or pack_left >= free_left)
        if not flex:
            want_pack = can_pack and not can_pick
        done = False
        if want_pack and can_pack:
            station = None
            for s in free_st:
                if s.get("id") not in used_st:
                    station = s
                    break
            lead = None
            for o in pack_ranked:
                if o.get("id") not in used_pack:
                    lead = o
                    break
            if station is not None and lead is not None:
                actions.append({"worker": wid, "task": "pack",
                                "order": lead.get("id"),
                                "station": station.get("id")})
                used_pack.add(lead.get("id"))
                used_st.add(station.get("id"))
                done = True
        if not done and can_pick:
            lead = None
            for o in ranked:
                if o.get("id") in used_order:
                    continue
                if o.get("units", 0) > max_u:
                    continue
                if slot_used(o, used_slot):
                    continue
                lead = o
                break
            if lead is not None:
                batch = wave_batch(lead, ranked, used_order, used_slot,
                                   max_o, max_u)
                actions.append({"worker": wid, "task": "pick",
                                "orders": [b.get("id") for b in batch],
                                "route": route})
                for b in batch:
                    used_order.add(b.get("id"))
                    mark_slots(b, used_slot)
                done = True
        if not done and can_pack:
            station = None
            for s in free_st:
                if s.get("id") not in used_st:
                    station = s
                    break
            lead = None
            for o in pack_ranked:
                if o.get("id") not in used_pack:
                    lead = o
                    break
            if station is not None and lead is not None:
                actions.append({"worker": wid, "task": "pack",
                                "order": lead.get("id"),
                                "station": station.get("id")})
                used_pack.add(lead.get("id"))
                used_st.add(station.get("id"))
                done = True
        if not done and flex and can_repl:
            for r in repl:
                if r.get("slot") not in used_slot:
                    actions.append({"worker": wid, "task": "replenish",
                                    "slot": r.get("slot")})
                    used_slot.add(r.get("slot"))
                    break
    return actions
'''

TEMPLATE_DC = '''"""TEMPLATE_DC: tunable DC shift policy (LLM starting point).

Urgency is promised departure minus express_bonus for express orders.
Batches group urgent orders sharing aisles within batch_window of the
lead (cart caps apply), routed via route_method_idx into route_methods.
Flex packs when pack queue >= flex_pack_threshold x free stations,
replenishes low or blocked slots, and overtime_slack gates overtime work.
Greedy only, no lookahead: headroom stays for the LLM.
"""

PARAMS = {"express_bonus": 45.0, "batch_max_orders": 6, "batch_window": 60.0, "route_method_idx": 3, "flex_pack_threshold": 1.0, "replen_slack": 4.0, "overtime_slack": -600.0, "prefer_fast_station": True}

def decide(obs):
    try:
        return dc_shifts(obs)
    except Exception:
        return []

def urgency_of(order, bonus):
    promised = order.get("promised_departs")
    base = 1000000000.0 if promised is None else promised
    if order.get("service") == "express":
        base = base - bonus
    return (base, order.get("arrival", 0.0), order.get("id", 0))

def order_sets(order):
    # (slots, aisles) touched by one order; a single scan for speed.
    slots = set()
    aisles = set()
    for ln in order.get("lines", []):
        slots.add(ln.get("slot"))
        aisles.add(ln.get("aisle"))
    return (slots, aisles)

def build_batch(lead, ranked, used_order, fenced, bonus, max_o, max_u, window):
    # Candidates within the window, aisle overlap with the lead first.
    lead_u = urgency_of(lead, bonus)[0]
    lead_slots, lead_aisles = order_sets(lead)
    cands = []
    for o in ranked:
        u = urgency_of(o, bonus)[0]
        if o.get("id") == lead.get("id") or u - lead_u > window:
            continue
        slots, aisles = order_sets(o)
        flag = 0 if aisles & lead_aisles else 1
        cands.append((flag, o, slots))
    cands.sort(key=lambda t: t[0])
    batch = [lead]
    total = lead.get("units", 0)
    local = set(lead_slots)
    for flag, o, slots in cands:
        if len(batch) >= max_o:
            break
        if o.get("id") in used_order or total + o.get("units", 0) > max_u:
            continue
        if slots & fenced or slots & local:
            continue
        batch.append(o)
        total = total + o.get("units", 0)
        local.update(slots)
    return batch

def choose_route(methods, idx):
    pick = methods[0] if methods else "s_shape"
    return methods[idx] if methods and 0 <= idx < len(methods) else pick


def choose_station(free, prefer_fast):
    # Lowest id wins ties, so the slow branch keeps the first station.
    best = None
    for s in free:
        if best is None or (prefer_fast and s.get("speed", 0) > best.get("speed", 0)):
            best = s
    return best


def flex_wants_pack(pack_left, free_left, thr):
    return free_left > 0 and pack_left >= thr * free_left


def worth_starting(orders, time_now, shift_end, slack):
    # Overtime rule: before shift end everything is worth starting;
    # after, compare each order's slack (NEXT-day counts as -1).
    if time_now < shift_end:
        return True
    best = None
    for o in orders:
        promised = o.get("promised_departs")
        s = promised - time_now if promised is not None else -1.0
        best = s if best is None or s > best else best
    return best is not None and best >= slack

def dc_shifts(obs):
    cfg = obs.get("config", {})
    time_now = obs.get("time", 0.0)
    shift_end = obs.get("shift_end", 510.0)
    bonus = PARAMS.get("express_bonus", 45.0)
    max_o = PARAMS.get("batch_max_orders", 6)
    cap_o = cfg.get("cart_max_orders", 8)
    max_o = max(1, min(max_o, cap_o))
    max_u = cfg.get("cart_max_units", 40)
    window = PARAMS.get("batch_window", 60.0)
    route = choose_route(cfg.get("route_methods", []),
                         PARAMS.get("route_method_idx", 3))
    thr = PARAMS.get("flex_pack_threshold", 1.0)
    rslack = PARAMS.get("replen_slack", 4.0)
    oslack = PARAMS.get("overtime_slack", -600.0)
    fast = PARAMS.get("prefer_fast_station", True)
    idle = sorted([w for w in obs.get("workers", []) if w.get("state") == "idle"],
                  key=lambda w: w.get("id", ""))
    ranked = sorted([o for o in obs.get("orders", []) if o.get("pickable")],
                    key=lambda o: urgency_of(o, bonus))
    pack_ranked = sorted(list(obs.get("pack_queue", [])),
                         key=lambda o: urgency_of(o, bonus))
    free_all = sorted(
        [s for s in obs.get("stations", []) if s.get("up") and not s.get("busy")],
        key=lambda s: s.get("id", ""))
    repl_all = sorted(
        [r for r in obs.get("replenishment", [])
         if not r.get("in_progress") and r.get("stock", 0) < r.get("capacity", 30)
         and (r.get("orders_blocked", 0) > 0
              or r.get("stock", 0) < r.get("min", 8) + rslack)],
        key=lambda r: (-r.get("orders_blocked", 0), r.get("stock", 0),
                       r.get("slot", "")))
    over = time_now >= shift_end
    used_order, used_pack, used_st, used_slot = set(), set(), set(), set()
    actions = []
    for w in idle:
        wid = w.get("id")
        skills = w.get("skills", {})
        can_pick = skills.get("pick", 0) > 0
        can_pack = skills.get("pack", 0) > 0
        can_repl = skills.get("replenish", 0) > 0
        flex = can_pick and can_pack
        if flex and can_repl:
            for r in repl_all:
                if r.get("slot") in used_slot:
                    continue
                if not over or r.get("orders_blocked", 0) > 0:
                    urgent = r
                    break
            else:
                urgent = None
            if urgent is not None:
                actions.append({"worker": wid, "task": "replenish",
                                "slot": urgent.get("slot")})
                used_slot.add(urgent.get("slot"))
                continue
        pack_left = sum(1 for o in pack_ranked if o.get("id") not in used_pack)
        free_now = [s for s in free_all if s.get("id") not in used_st]
        if flex:
            want_pack = can_pack and flex_wants_pack(pack_left, len(free_now), thr)
        else:
            want_pack = can_pack and not can_pick
        if want_pack and free_now:
            if pack_one(pack_ranked, free_now, used_pack, used_st,
                        actions, wid, fast, time_now, shift_end, oslack):
                continue
        if can_pick:
            lead = None
            for o in ranked:
                if o.get("id") in used_order or o.get("units", 0) > max_u:
                    continue
                if order_sets(o)[0] & used_slot:
                    continue
                lead = o
                break
            if lead is not None:
                batch = build_batch(lead, ranked, used_order, used_slot,
                                    bonus, max_o, max_u, window)
                if worth_starting(batch, time_now, shift_end, oslack):
                    actions.append({"worker": wid, "task": "pick",
                                    "orders": [b.get("id") for b in batch],
                                    "route": route})
                    for b in batch:
                        used_order.add(b.get("id"))
                        used_slot.update(order_sets(b)[0])
                    continue
        if can_pack and free_now and not want_pack:
            pack_one(pack_ranked, free_now, used_pack, used_st,
                     actions, wid, fast, time_now, shift_end, oslack)
    return actions


def pack_one(pack_ranked, free_now, used_pack, used_st, actions, wid,
             fast, time_now, shift_end, oslack):
    # Pack allocation: most urgent open order onto the preferred station.
    open_st = [s for s in free_now if s.get("id") not in used_st]
    lead = next((o for o in pack_ranked if o.get("id") not in used_pack), None)
    station = choose_station(open_st, fast) if lead is not None else None
    if lead is None or station is None:
        return False
    if not worth_starting([lead], time_now, shift_end, oslack):
        return False
    actions.append({"worker": wid, "task": "pack", "order": lead.get("id"),
                    "station": station.get("id")})
    used_pack.add(lead.get("id"))
    used_st.add(station.get("id"))
    return True
'''


PROGRAMS_DC = {
    "fifo": FIFO_DC,
    "fifo_dc": FIFO_DC,
    "wave": WAVE_DC,
    "wave_dc": WAVE_DC,
    "edf": WAVE_DC,
    "template": TEMPLATE_DC,
    "template_dc": TEMPLATE_DC,
}

