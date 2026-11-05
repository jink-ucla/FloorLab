"""Work-method decide program (FloorLab v4, SPEC 4.13).

One rule set becomes one parametric ``decide(obs)`` program, so the
current way, Muse ideas and textbook rules all run on identical orders,
crew and timings.

``make_decide(rules, ctx)`` returns ``decide(obs)``. ``rules`` is a
validated ``floorlab-rules-1`` object (only cart/walk/zones/release are
read here; storage is applied at placement time). ``ctx`` carries the
scenario-dependent maps::

    {"zones_on": bool, "zone_of_worker": {wid: zone},
     "base_role": {wid: "pick"|"pack"|"flex"}, "tenure_days": {wid: int}}

The decide function never mutates obs, uses no randomness, breaks every
tie by id, and never catches exceptions (they surface as policy_errors).
"""

from __future__ import annotations

import math

_INF = float("inf")


def _tag(oid):
    """Tie-break key that orders ints numerically and never mixes types."""
    if isinstance(oid, bool):
        return (2, str(oid))
    if isinstance(oid, int):
        return (0, oid)
    return (1, str(oid))


def _promised_departs(order):
    pd = order.get("promised_departs")
    return float(pd) if pd is not None else _INF


def _load_close(order, trucks_by_id, cutoff):
    """Minutes from shift start after which the order's truck has closed.

    Matches the order's promised truck id first, then falls back to its
    promised departure minus the cutoff. Orders with no truck (NEXT)
    never close.
    """
    promised = order.get("promised")
    if isinstance(promised, str) and promised in trucks_by_id:
        return float(trucks_by_id[promised])
    pd = order.get("promised_departs")
    if pd is None:
        return _INF
    return float(pd) - float(cutoff)


def _parse_part(pid):
    """Split a zone part id ``"<oid>#z<k>"`` into ``(oid, zone)``."""
    if not isinstance(pid, str) or "#z" not in pid:
        return None
    head, tail = pid.rsplit("#z", 1)
    try:
        return int(head), int(tail)
    except ValueError:
        return None


def make_decide(rules, ctx):
    """Build the ``decide(obs)`` callable for one rule set."""
    release = rules.get("release", {})
    cart = rules.get("cart", {})
    walk = rules.get("walk", {})
    release_method = release.get("method", "on_arrival")
    wave_min = release.get("params", {}).get("wave_min", 60)
    try:
        wave_min = float(wave_min)
    except (TypeError, ValueError):
        wave_min = 60.0
    if not wave_min > 0:
        wave_min = 60.0
    cart_method = cart.get("method", "one")
    cart_k = cart.get("params", {}).get("k")
    max_lines = cart.get("params", {}).get("max_lines", 4)
    try:
        max_lines = int(max_lines)
    except (TypeError, ValueError):
        max_lines = 4
    route = "printed" if walk.get("method", "as_printed") == "as_printed" \
        else walk.get("method", "s_shape")
    zones_on = bool((ctx or {}).get("zones_on"))
    zone_of_worker = dict((ctx or {}).get("zone_of_worker") or {})
    base_role = dict((ctx or {}).get("base_role") or {})
    # Cross-call slot fence for zone epochs (v4 zone fix, legacy-safe:
    # only used when zones_on). The engine splits one epoch into several
    # decide calls (one per zone, then flex, then pack); used_slots alone
    # cannot fence across calls, so a flex part sharing a slot with a
    # dedicated part chosen earlier in the same epoch would pass pickability
    # at decide time and fail at execution ("unpickable order"). The epoch
    # set carries committed slots across calls at the same obs time.
    _epoch_t: list = [None]
    _epoch_slots: set = set()

    def _role(worker):
        wid = worker.get("id")
        if wid in base_role:
            return base_role[wid]
        skills = worker.get("skills", {}) or {}
        can_pick = skills.get("pick", 0) > 0
        can_pack = skills.get("pack", 0) > 0
        if can_pick and can_pack:
            return "flex"
        if can_pick:
            return "pick"
        if can_pack:
            return "pack"
        return None

    def decide(obs):
        t = float(obs.get("time", 0.0))
        shift_end = float(obs.get("shift_end", 510.0))
        cfg = obs.get("config", {}) or {}
        try:
            max_o = int(cfg.get("cart_max_orders", 8))
        except (TypeError, ValueError):
            max_o = 8
        try:
            max_u = float(cfg.get("cart_max_units", 40))
        except (TypeError, ValueError):
            max_u = 40.0
        try:
            cutoff = float(cfg.get("load_cutoff_min", 15.0))
        except (TypeError, ValueError):
            cutoff = 15.0
        trucks_by_id = {}
        for truck in obs.get("trucks", []) or []:
            if isinstance(truck, dict) and "id" in truck:
                trucks_by_id[truck["id"]] = float(truck.get("load_cutoff",
                                                             truck.get("departs", 0.0)))
        after_shift = t >= shift_end

        # -- released orders R -------------------------------------------
        if after_shift:
            released = [o for o in obs.get("orders", []) or []
                        if o.get("pickable")
                        and _load_close(o, trucks_by_id, cutoff) > t]
        elif release_method == "waves":
            gate = math.floor(t / wave_min) * wave_min
            released = [o for o in obs.get("orders", []) or []
                        if o.get("pickable")
                        and float(o.get("arrival", 0.0)) <= gate]
        else:
            released = [o for o in obs.get("orders", []) or []
                        if o.get("pickable")]
        if release_method == "by_truck":
            released = sorted(
                released,
                key=lambda o: (_promised_departs(o),
                               float(o.get("arrival", 0.0)), _tag(o.get("id"))))
        else:
            released = sorted(
                released,
                key=lambda o: (float(o.get("arrival", 0.0)), _tag(o.get("id"))))

        # -- packing ------------------------------------------------------
        queue = list(obs.get("pack_queue", []) or [])
        if after_shift:
            queue = [o for o in queue
                     if _load_close(o, trucks_by_id, cutoff) > t]
        if release_method == "by_truck":
            def _pack_key(o):
                picked = o.get("picked_at")
                return (_promised_departs(o),
                        float(picked) if picked is not None else _INF,
                        _tag(o.get("id")))
            queue = sorted(queue, key=_pack_key)
        else:
            def _pack_key_arrival(o):
                picked = o.get("picked_at")
                return (float(picked) if picked is not None else _INF,
                        _tag(o.get("id")))
            queue = sorted(queue, key=_pack_key_arrival)
        free_stations = sorted(
            [s.get("id") for s in obs.get("stations", []) or []
             if s.get("up") and not s.get("busy")])
        idle = sorted([w for w in obs.get("workers", []) or []
                       if w.get("state") == "idle"],
                      key=lambda w: w.get("id", ""))

        # -- zone mode ----------------------------------------------------
        zone_call = zones_on and any(isinstance(o.get("id"), str)
                                     for o in released)
        pick_allowed = (not zones_on) or zone_call

        actions = []
        claimed_orders: set = set()
        claimed_pack: set = set()
        claimed_stations: set = set()
        # Slots committed to an earlier batch in this same call are fenced
        # off: the engine checks pickability against stock already reserved
        # by earlier assignments in the list, so two batches must never
        # share a slot (same guard as TEMPLATE_DC; within one batch sharing
        # is fine because the engine reserves the tour total after checking
        # each order individually). In zone mode the fence also spans the
        # engine's several decide calls at the same epoch time (dedicated
        # zones first, then flex): used_slots starts from the epoch set.
        if zones_on:
            if _epoch_t[0] != t:
                _epoch_t[0] = t
                _epoch_slots.clear()
            used_slots: set = set(_epoch_slots)
        else:
            used_slots = set()
        queue_pos = 0

        def _next_pack():
            nonlocal queue_pos
            while queue_pos < len(queue):
                cand = queue[queue_pos]
                queue_pos += 1
                if cand.get("id") not in claimed_pack:
                    return cand
            return None

        for worker in idle:
            wid = worker.get("id")
            role = _role(worker)
            if role is None:
                continue
            if role == "pack" or (role == "flex" and queue_pos < len(queue)
                                  and len(claimed_stations) < len(free_stations)):
                order = _next_pack()
                if order is None:
                    if role == "pack":
                        continue
                else:
                    station = None
                    for sid in free_stations:
                        if sid not in claimed_stations:
                            station = sid
                            break
                    if station is None:
                        queue_pos -= 1
                        if role == "pack":
                            continue
                    else:
                        claimed_pack.add(order.get("id"))
                        claimed_stations.add(station)
                        actions.append({"worker": wid, "task": "pack",
                                        "order": order.get("id"),
                                        "station": station})
                        continue
            if role == "pack":
                continue
            # -- pick -----------------------------------------------------
            if not pick_allowed:
                continue
            eligible = [o for o in released
                        if o.get("id") not in claimed_orders]
            if zone_call:
                my_zone = zone_of_worker.get(wid)
                if my_zone is not None:
                    kept = []
                    for o in eligible:
                        parsed = _parse_part(o.get("id"))
                        if parsed is not None and parsed[1] == my_zone:
                            kept.append((o, parsed[1]))
                    eligible = [o for o, _ in kept]
                else:
                    kept = []
                    for o in eligible:
                        parsed = _parse_part(o.get("id"))
                        if parsed is not None:
                            kept.append((o, parsed[1]))
                    eligible = [o for o, _ in kept]
            elif zones_on:
                eligible = [o for o in eligible
                            if isinstance(o.get("id"), int)
                            and not isinstance(o.get("id"), bool)]
            if not eligible:
                continue
            # Lead: first eligible order (R order) that touches no slot
            # already committed to an earlier batch in this call. If every
            # eligible order shares a committed slot, this worker stays idle
            # this epoch; the next epoch sees refreshed pickability.
            def _slots(o):
                out = set()
                for ln in o.get("lines", []) or []:
                    if isinstance(ln, dict) and ln.get("slot") is not None:
                        out.add(ln.get("slot"))
                return out

            lead = None
            lead_idx = -1
            for i, o in enumerate(eligible):
                if _slots(o) & used_slots:
                    continue
                lead = o
                lead_idx = i
                break
            if lead is None:
                continue
            if cart_method == "one":
                limit = 1
            else:
                try:
                    want = int(cart_k)
                except (TypeError, ValueError):
                    want = max_o
                limit = max(1, min(want, max_o))
            # Zone-mode flex workers float across zones after the dedicated
            # calls, so they take single-part tours only: a multi-part flex
            # batch could re-touch a dedicated zone's slots in the same epoch.
            if zone_call and zones_on and zone_of_worker.get(wid) is None:
                limit = 1
            if zone_call:
                lead_parsed = _parse_part(lead.get("id"))
                lead_zone = lead_parsed[1] if lead_parsed else None
            else:
                lead_zone = None
            batch = [lead]
            total = float(lead.get("units", 0))
            lead_lines = len(lead.get("lines", []) or [])
            lead_ok = not (cart_method == "small_only"
                           and lead_lines > max_lines)
            if lead_ok and limit > 1:
                for cand in eligible[lead_idx + 1:]:
                    if len(batch) >= limit:
                        break
                    if _slots(cand) & used_slots:
                        continue
                    if zone_call:
                        parsed = _parse_part(cand.get("id"))
                        if parsed is None or parsed[1] != lead_zone:
                            continue
                    if (cart_method == "small_only"
                            and len(cand.get("lines", []) or []) > max_lines):
                        continue
                    if total + float(cand.get("units", 0)) > max_u:
                        continue
                    batch.append(cand)
                    total += float(cand.get("units", 0))
            for member in batch:
                claimed_orders.add(member.get("id"))
                used_slots.update(_slots(member))
                if zones_on:
                    _epoch_slots.update(_slots(member))
            actions.append({"worker": wid, "task": "pick",
                            "orders": [m.get("id") for m in batch],
                            "route": route})
        return actions

    return decide
