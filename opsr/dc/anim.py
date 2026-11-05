"""Animation payloads for the DC top-down floor engine (SPEC_DC.md 4.3 and 7).

Turns one ``opsr-dc-trace-1`` trace into compact, JSON-safe data from which
the order / worker / equipment state at any time ``t`` is derivable. Times
are simulated minutes; indices refer to the ``workers`` / ``stations`` /
``trucks`` / ``layout.slots`` lists of the same payload.

Per-order lifecycle (``olife`` row ``[pk0, pk1, pa0, pa1, staged, truck,
tdeparts, ontime]``, ``-1`` = never)::

    arrival -> waiting -> picking -> pack queue -> packing -> transit
        -> staged -> shipped on a truck (or still staged / in queue).

Known approximations (trace meta carries no cost config, per-line units or
backlog arrival times): backlog arrivals are stamped at t = 0; per-minute
``cost`` accrues regular wages linearly over [0, 480], overtime linearly
over [510, end_time] and penalties at the truck departure (or horizon) that
causes them, scaled so the horizon total matches the trace metrics exactly.
"""

from __future__ import annotations

from typing import Any


def _r3(x: Any) -> float:
    """Round a timestamp to 3 decimals (JSON-safe float)."""
    return round(float(x), 3)


def _r2(x: Any) -> float:
    """Round a coordinate to 2 decimals (JSON-safe float)."""
    return round(float(x), 2)


def _worker_kind(skills: dict[str, Any]) -> str:
    """Skill type used for colouring: picker / packer / flex."""
    try:
        pk = float(skills.get("pick", 0.0))
    except (TypeError, ValueError):
        pk = 0.0
    try:
        qa = float(skills.get("pack", 0.0))
    except (TypeError, ValueError):
        qa = 0.0
    if pk > 0 and not (qa > 0):
        return "picker"
    if qa > 0 and not (pk > 0):
        return "packer"
    return "flex"


def _layout_geometry(layout_name: str) -> dict[str, Any]:
    """Full drawing geometry for a layout (slots, stations, docks, ...).

    Accepts a preset name or a FloorLab ``"custom:"`` layout string (which
    :func:`opsr.dc.layout.build_layout` parses). The returned ``"name"`` is
    the requested string so custom payloads round-trip (for presets it is
    identical to the preset name).
    """
    from opsr.dc.layout import build_layout

    lay = build_layout(layout_name)
    slots = [
        [s.id, int(s.aisle), int(s.block), _r2(s.x), _r2(s.y)]
        for s in lay.slots
    ]
    return {
        "name": str(layout_name),
        "n_aisles": int(lay.n_aisles),
        "n_blocks": int(lay.n_blocks),
        "narrow": bool(lay.narrow),
        "flow": str(lay.flow),
        "aisle_x": [_r2(x) for x in lay.aisle_x],
        "cross_y": [_r2(y) for y in lay.cross_y],
        "width": _r2(lay.width),
        "depth": _r2(lay.depth),
        "slots": slots,
        "depot": [_r2(v) for v in lay.depot],
        "pack_drop": [_r2(v) for v in lay.pack_drop],
        "reserve": [_r2(v) for v in lay.reserve],
        "stations": [[sid, _r2(x), _r2(y)] for sid, x, y in lay.stations],
        "docks": [[did, _r2(x), _r2(y)] for did, x, y in lay.docks],
        "receiving": [_r2(v) for v in lay.receiving],
        "break_room": [_r2(v) for v in lay.break_room],
    }


def build_dc_payload(
    trace: dict[str, Any], label: str, source: str | None = None
) -> dict[str, Any]:
    """Build the animation payload for one DC trace.

    Args:
        trace: an ``opsr-dc-trace-1`` trace dict (SPEC_DC.md 4.3).
        label: display label for this floor (e.g. a policy name).
        source: optional program text, embedded for the diff view.
    """
    meta = dict(trace.get("meta", {}))
    shift_end = float(meta.get("shift_end", 510.0))
    horizon = int(float(meta.get("horizon", 570.0)))
    end_time = _r3(meta.get("end_time", horizon))
    layout_meta = dict(meta.get("layout", {}) or {})
    layout_name = str(layout_meta.get("name", "classic_1block_U"))
    geom = _layout_geometry(layout_name)
    slot_idx = {row[0]: i for i, row in enumerate(geom["slots"])}

    workers_meta = list(meta.get("workers", []))
    worker_ids = [str(w["id"]) for w in workers_meta if "id" in w]
    widx = {w: i for i, w in enumerate(worker_ids)}
    workers = [
        {
            "id": wid,
            "skills": {k: float(v) for k, v in (w.get("skills", {}) or {}).items()},
            "speed": float(w.get("speed", 1.0)),
            "kind": _worker_kind(w.get("skills", {}) or {}),
        }
        for wid, w in zip(worker_ids, workers_meta)
    ]
    worker_speed = [float(w.get("speed", 1.0)) for w in workers_meta]

    stations_meta = list(meta.get("stations", []))
    station_ids = [str(s["id"]) for s in stations_meta if "id" in s]
    sidx = {s: i for i, s in enumerate(station_ids)}

    trucks_meta = list(meta.get("trucks", []))
    trucks = [
        {
            "id": str(d.get("id", f"T{k + 1}")),
            "departs": _r3(d.get("departs", 0.0)),
            "cutoff": _r3(float(d.get("departs", 0.0)) - 15.0),
        }
        for k, d in enumerate(trucks_meta)
    ]
    truck_idx = {t["id"]: i for i, t in enumerate(trucks)}
    truck_departs = {t["id"]: float(t["departs"]) for t in trucks}

    events = sorted(list(trace.get("events", [])), key=lambda e: float(e.get("t", 0.0)))

    # -- sweep -------------------------------------------------------------
    orders: dict[int, list] = {}  # oid -> [arrival, express, promised, units]
    life: dict[int, list] = {}  # oid -> [pk0,pk1,pa0,pa1,staged,truck,tdep,ontime]
    picks: list = []
    pick_lines: list = []
    packs: list = []
    replen: list = []
    breaks: list = []
    equip: dict[str, list] = {}
    stockouts: list = []
    trucks_out: list = []
    open_pick: dict[str, list] = {}  # worker -> list of open pick tour dicts
    open_pack: dict[tuple, list] = {}  # (worker, order) -> [start, station]
    open_replen: dict[str, list] = {}  # worker -> [start, slot]
    open_down: dict[str, float] = {}

    def _life(oid: int) -> list:
        return life.setdefault(oid, [-1.0] * 5 + [-1, -1.0, 0])

    for e in events:
        typ = e.get("type")
        t = _r3(e.get("t", 0.0))
        if typ == "arrive":
            oid = int(e.get("order"))
            orders[oid] = [
                t,
                1 if str(e.get("service", "")) == "express" else 0,
                truck_idx.get(str(e.get("promised", "NEXT")), -1),
                0,
            ]
            _life(oid)
        elif typ == "pick_start":
            w = str(e.get("worker", ""))
            oids = [int(o) for o in (e.get("orders") or [])]
            path = [[_r3(p[0]), _r2(p[1]), _r2(p[2])] for p in (e.get("path") or [])]
            tour = {"w": w, "start": t, "orders": oids, "path": path,
                    "route": str(e.get("route", "s_shape"))}
            open_pick.setdefault(w, []).append(tour)
            for oid in oids:
                _life(oid)
        elif typ == "pick_end":
            w = str(e.get("worker", ""))
            oids = [int(o) for o in (e.get("orders") or [])]
            tour = None
            for cand in open_pick.get(w, []):
                if cand["orders"] == oids:
                    tour = cand
                    break
            if tour is None and open_pick.get(w):
                tour = open_pick[w][0]
            if tour is None:
                continue
            open_pick[w].remove(tour)
            path = list(tour["path"])
            if not path or abs(path[-1][0] - t) > 1e-6:
                try:
                    lx, ly = path[-1][1], path[-1][2]
                except IndexError:
                    lx, ly = geom["pack_drop"]
                path.append([t, lx, ly])
            picks.append([widx.get(w, -1), tour["start"], t,
                          oids, path, tour["route"]])
            for oid in oids:
                lf = _life(oid)
                lf[0], lf[1] = tour["start"], t
        elif typ == "pick_line":
            sid = str(e.get("slot", ""))
            if sid in slot_idx:
                pick_lines.append([t, widx.get(str(e.get("worker", "")), -1),
                                   slot_idx[sid], int(e.get("qty", 1))])
        elif typ == "pack_start":
            key = (str(e.get("worker", "")), int(e.get("order")))
            open_pack[key] = [t, str(e.get("station", ""))]
        elif typ == "pack_end":
            key = (str(e.get("worker", "")), int(e.get("order")))
            start, st = open_pack.pop(key, (t, str(e.get("station", ""))))
            oid = int(e.get("order"))
            packs.append([widx.get(key[0], -1), _r3(start), t,
                          sidx.get(st, -1), oid, 1])
            lf = _life(oid)
            lf[2], lf[3] = _r3(start), t
        elif typ == "pack_abort":
            key = (str(e.get("worker", "")), int(e.get("order")))
            start, st = open_pack.pop(key, (t, str(e.get("station", ""))))
            packs.append([widx.get(key[0], -1), _r3(start), t,
                          sidx.get(st, -1), int(e.get("order")), -1])
        elif typ == "staged":
            lf = _life(int(e.get("order")))
            lf[4] = t
        elif typ == "truck_depart":
            tid = str(e.get("truck", ""))
            ti = truck_idx.get(tid, -1)
            dep = _r3(e.get("t", truck_departs.get(tid, 0.0)))
            shipped = [int(o) for o in (e.get("orders") or [])]
            late_n = int(e.get("late", 0))
            missed = int(e.get("missed", 0))
            next_n = sum(1 for o in shipped if orders.get(o, [0, 0, -1])[2] < 0)
            for o in shipped:
                lf = _life(o)
                lf[5], lf[6] = ti, float(dep)
            trucks_out.append([ti, dep, len(shipped), late_n, next_n, missed])
        elif typ == "replen_start":
            w = str(e.get("worker", ""))
            sid = str(e.get("slot", ""))
            path = [[_r3(p[0]), _r2(p[1]), _r2(p[2])] for p in (e.get("path") or [])]
            open_replen[w] = [t, sid, path]
        elif typ == "replen_end":
            w = str(e.get("worker", ""))
            start, sid, path = open_replen.pop(w, (t, str(e.get("slot", "")), []))
            si = slot_idx.get(sid, -1)
            replen.append([widx.get(w, -1), _r3(start), t, si,
                           _retime_replen(path, _r3(start), t, geom, si,
                                          worker_speed[widx[w]] if w in widx else 1.0)])
        elif typ == "break_start":
            breaks.append([widx.get(str(e.get("worker", "")), -1), t,
                           _r3(e.get("end", t))])
        elif typ == "equipment_down":
            open_down[str(e.get("equipment", ""))] = t
        elif typ == "equipment_up":
            eq = str(e.get("equipment", ""))
            t0 = open_down.pop(eq, t)
            equip.setdefault(eq, []).append([t0, t])
        elif typ == "stockout":
            sid = str(e.get("slot", ""))
            if sid in slot_idx:
                stockouts.append([t, slot_idx[sid]])

    for eq, t0 in open_down.items():
        equip.setdefault(eq, []).append([t0, end_time])
    for eq in (station_ids + ["C1"]):
        equip.setdefault(eq, [])

    # Tours still open at the horizon (worker busy at end): close at end_time.
    for w, tours in open_pick.items():
        for tour in tours:
            path = list(tour["path"])
            try:
                lx, ly = path[-1][1], path[-1][2]
            except IndexError:
                lx, ly = geom["depot"]
            if not path or abs(path[-1][0] - end_time) > 1e-6:
                path.append([end_time, lx, ly])
            picks.append([widx.get(w, -1), tour["start"], end_time,
                          tour["orders"], path, tour["route"]])
            for oid in tour["orders"]:
                lf = _life(oid)
                lf[0], lf[1] = tour["start"], end_time
    for w, (start, sid, path) in open_replen.items():
        si = slot_idx.get(sid, -1)
        replen.append([widx.get(w, -1), _r3(start), end_time, si,
                       _retime_replen(path, _r3(start), end_time, geom, si,
                                      worker_speed[widx[w]] if w in widx else 1.0)])
    for key, (start, _st) in open_pack.items():
        packs.append([widx.get(key[0], -1), _r3(start), end_time,
                      sidx.get(_st, -1), key[1], -1])

    picks.sort(key=lambda p: (p[1], p[0]))
    pick_lines.sort(key=lambda p: p[0])
    packs.sort(key=lambda p: (p[1], p[0]))
    replen.sort(key=lambda p: (p[1], p[0]))
    breaks.sort(key=lambda p: (p[1], p[0]))

    # Late flags + on-time flags from promised departures.
    for oid, lf in life.items():
        if lf[5] >= 0:
            prom = orders.get(oid, [0, 0, -1])[2]
            if prom < 0:
                lf[7] = 1
            else:
                lf[7] = 1 if float(lf[6]) <= trucks[prom]["departs"] + 1e-9 else 0

    # Empty-slot red intervals: dark from stockout until the next refill.
    refill_by_slot: dict[int, list] = {}
    for r in replen:
        refill_by_slot.setdefault(r[3], []).append(r[2])
    for v in refill_by_slot.values():
        v.sort()
    slot_dark = []
    for t, si in stockouts:
        t1 = -1.0
        for rt in refill_by_slot.get(si, []):
            if rt >= t - 1e-9:
                t1 = rt
                break
        slot_dark.append([si, t, t1])
    slot_dark.sort(key=lambda d: d[1])

    order_ids = sorted(orders)
    oid_to_row = {oid: i for i, oid in enumerate(order_ids)}
    orders_arr = [
        [oid, orders[oid][0], orders[oid][1], orders[oid][2], orders[oid][3]]
        for oid in order_ids
    ]
    olife = [life[oid] for oid in order_ids]
    picks_idx = [
        [p[0], p[1], p[2], [oid_to_row[o] for o in p[3]], p[4], p[5]]
        for p in picks
    ]
    packs_idx = [
        [p[0], p[1], p[2], p[3], oid_to_row[p[4]], p[5]]
        for p in packs if p[4] in oid_to_row
    ]

    series = _build_series(order_ids, orders, life, trucks, trucks_out,
                           dict(trace.get("metrics", {}) or {}),
                           horizon, end_time, shift_end)

    metrics = dict(trace.get("metrics", {}) or {})
    payload = {
        "kind": "opsr-dc-anim-1",
        "label": str(label),
        "scenario": str(meta.get("scenario", "?")),
        "family": str(meta.get("family", "")),
        "seed": int(meta.get("seed", 0)),
        "policy": str(meta.get("policy", "")),
        "shift_end": shift_end,
        "horizon": horizon,
        "end_time": end_time,
        "layout": geom,
        "workers": workers,
        "stations": [{"id": sid} for sid in station_ids],
        "trucks": trucks,
        "orders": orders_arr,
        "olife": olife,
        "picks": picks_idx,
        "pick_lines": pick_lines,
        "packs": packs_idx,
        "replen": replen,
        "breaks": breaks,
        "equip": equip,
        "slot_dark": slot_dark,
        "trucks_out": trucks_out,
        "series": series,
        "metrics": metrics,
        "reward": float(trace.get("reward", 0.0)),
        "source": source,
    }
    _v2m = meta.get("v2")
    if trace.get("schema") == "opsr-dc-trace-2" or isinstance(_v2m, dict):
        _anim2_postpass(trace, meta, payload, geom, slot_idx, widx,
                        oid_to_row, order_ids, layout_name)
    return payload


ANIM2_KEYS = {
    "top": ["v2", "clock0", "floor", "items", "bin_skus", "bin_picks",
            "order_ext", "order_truck", "order_items", "zones"],
    "layout": ["bins", "bins_per_bay", "depot_side", "shelf_depth_m",
               "staging", "door"],
    "worker": ["name", "role", "tenure_days", "novice", "rate", "home"],
    "truck": ["carrier", "dock", "order_cutoff"],
    "pick_lines": 9,
    "breaks": 4,
}


def _anim2_postpass(trace: dict[str, Any], meta: dict, p: dict,
                    geom: dict, slot_idx: dict, widx: dict,
                    oid_to_row: dict, order_ids: list,
                    layout_name: str) -> None:
    """Gated anim-2 post-pass: trace-2 gives opsr-dc-anim-2 (§1.8).

    Only runs for trace-2 (schema opsr-dc-trace-2 or meta v2 dict). The
    anim-1 payload above is built unchanged first, so trace-1 output is
    byte-identical.
    """
    V2 = meta.get("v2")
    V2 = dict(V2) if isinstance(V2, dict) else {}
    clock0 = float(meta.get("clock0", V2.get("clock0", 0.0)))
    p["kind"] = "opsr-dc-anim-2"
    p["v2"] = True
    p["clock0"] = _r3(clock0)
    # -- floor echo ------------------------------------------------------
    _fl = dict(V2.get("floor") or {})
    _hmin = dict(V2.get("handling") or {})
    _hsec: dict[str, Any] = {}
    for _k, _v in _hmin.items():
        try:
            _f = float(_v)
        except (TypeError, ValueError):
            continue
        if _k == "walk_m_per_min":
            _hsec["walk_m_per_s"] = _f / 60.0
        elif _k == "search_share":
            _hsec["search_share"] = _f
        elif _k.endswith("_min"):
            _hsec[_k[:-4] + "_s"] = _f * 60.0
    p["floor"] = {
        "preset": _fl.get("preset"),
        "money": _fl.get("money"),
        "carts": _fl.get("carts"),
        "day": dict(V2.get("day") or {}),
        "absent": list(V2.get("absent") or []),
        "storage": dict(V2.get("storage") or {}),
        "handling": _hsec,
        "shift": _fl.get("shift"),
    }
    # -- layout extras ---------------------------------------------------
    try:
        from opsr.dc.layout import build_layout as _bl
        _lay = _bl(layout_name)
        _bins = list(_lay.bins)
        _spec = getattr(_lay, "spec", None)
        _staging = [[int(d), _r2(x), _r2(y)] for d, x, y in list(_lay.staging)]
        _door = [_r2(v) for v in list(_lay.door)]
        _bins_per_bay = int(getattr(_spec, "bins_per_bay", 0)) if _spec is not None else 0
        _depot_side = str(getattr(_spec, "depot", "left")) if _spec is not None else "left"
        _shelf = float(getattr(_spec, "shelf_depth_m", 0.0)) if _spec is not None else 0.0
        _slot_of = {b.id: str(getattr(b, "slot", "")) for b in _bins}
        _k_of = {b.id: int(getattr(b, "k", 0)) for b in _bins}
    except Exception:
        _bins, _staging, _door = [], [], []
        _bins_per_bay, _depot_side, _shelf = 0, "left", 0.0
        _slot_of, _k_of = {}, {}
    _bin_ids = [b.id if hasattr(b, "id") else str(b) for b in _bins]
    _bin_idx = {bid: i for i, bid in enumerate(_bin_ids)}
    geom["bins"] = [[bid, slot_idx.get(_slot_of.get(bid, ""), -1),
                     _k_of.get(bid, 0)] for bid in _bin_ids]
    geom["bins_per_bay"] = _bins_per_bay
    geom["depot_side"] = _depot_side
    geom["shelf_depth_m"] = _shelf
    geom["staging"] = _staging
    geom["door"] = _door
    # The wall the unloading door is on, for floors that place it or have it on the back wall (flow I);
    # other floors keep today's payload (no shipped story uses flow I).
    if _door and (getattr(_spec, "in_at", None) is not None or str(getattr(_spec, "flow", "U")) == "I"):
        geom["door_wall"] = "back" if _door[1] > _lay.cross_y[0] + 1e-6 else "front"
    # -- items -----------------------------------------------------------
    _vitems = list(V2.get("items") or [])
    p["items"] = [[str(it.get("code", f"SKU{int(it.get('sku', i)):05d}")),
                   str(it.get("name", "")), str(it.get("category", "")),
                   int(it.get("rank", i))]
                  for i, it in enumerate(_vitems) if isinstance(it, dict)]
    _sku_item: dict[int, int] = {}
    for _i, _it in enumerate(_vitems):
        if isinstance(_it, dict) and "sku" in _it:
            try:
                _sku_item[int(_it["sku"])] = _i
            except (TypeError, ValueError):
                pass
    _vbin = dict(V2.get("bins") or {})
    p["bin_skus"] = [[_sku_item[s] for s in (list(_vbin.get(bid, [])) or [])
                      if int(s) in _sku_item] for bid in _bin_ids]
    _bin_picks = [0] * len(_bin_ids)
    # -- re-scan trace events --------------------------------------------
    _evs = sorted(list(trace.get("events", [])), key=lambda e: float(e.get("t", 0.0)))
    _units: dict[int, float] = {}
    _pl: list = []
    _br: list = []
    _by_order: dict[int, list] = {}
    for _e in _evs:
        _typ = _e.get("type")
        if _typ == "arrive":
            try:
                _units[int(_e.get("order"))] = int(_e.get("units", 0))
            except (TypeError, ValueError):
                pass
        elif _typ == "pick_line":
            _t = _r3(_e.get("t", 0.0))
            _wi = widx.get(str(_e.get("worker", "")), -1)
            try:
                _sku = int(_e.get("sku", -1))
            except (TypeError, ValueError):
                _sku = -1
            try:
                _qty = int(_e.get("qty", 1))
            except (TypeError, ValueError):
                _qty = 1
            _bin = str(_e.get("bin", _e.get("slot", "")))
            _bi = _bin_idx.get(_bin, -1)
            _si = slot_idx.get(_slot_of.get(_bin, _e.get("slot", "")), -1)
            if _si < 0:
                _si = slot_idx.get(str(_e.get("slot", "")), -1)
            try:
                _oid = int(_e.get("order", -1))
            except (TypeError, ValueError):
                _oid = -1
            _orow = oid_to_row.get(_oid, -1)
            _ii = _sku_item.get(_sku, -1)
            try:
                _sr = _r3(_e.get("search", 0.0))
            except (TypeError, ValueError):
                _sr = 0.0
            try:
                _pk = _r3(_e.get("pick", 0.0))
            except (TypeError, ValueError):
                _pk = 0.0
            _pl.append([_t, _wi, _si, _qty, _orow, _ii, _bi, _sr, _pk])
            if 0 <= _bi < len(_bin_picks):
                _bin_picks[_bi] += 1
            if _orow >= 0:
                _by_order.setdefault(_orow, []).append([_ii, _qty, _bi])
        elif _typ == "break_start":
            _wi = widx.get(str(_e.get("worker", "")), -1)
            _t = _r3(_e.get("t", 0.0))
            _end = _r3(_e.get("end", _e.get("t", 0.0)))
            _kind = str(_e.get("kind", "") or "")
            if _kind not in ("break", "meal"):
                _kind = "meal" if _e.get("paid") is False else "break"
            _br.append([_wi, _t, _end, _kind])
    _pl.sort(key=lambda r: r[0])
    _br.sort(key=lambda r: (r[1], r[0]))
    p["pick_lines"] = _pl
    p["breaks"] = _br
    p["bin_picks"] = _bin_picks
    # -- orders: real units + ext/truck/items -----------------------------
    for _row in p.get("orders", []):
        try:
            _row[4] = _units.get(int(_row[0]), 0)
        except (TypeError, ValueError, IndexError):
            pass
    p["order_ext"] = list(V2.get("order_ext") or [])
    p["order_truck"] = [int(v) for v in (list(V2.get("order_truck") or []))]
    p["order_items"] = [_by_order.get(_i, []) for _i in range(len(order_ids))]
    # -- workers ----------------------------------------------------------
    _people = {str(_pp.get("id")): _pp for _pp in (V2.get("people") or [])
               if isinstance(_pp, dict) and "id" in _pp}
    _stations = list(geom.get("stations", []) or [])
    _depot = list(geom.get("depot", [0.0, 0.0]))
    _pack_n = 0
    for _w in p.get("workers", []):
        _pp = dict(_people.get(str(_w.get("id", "")), {}) or {})
        _role = str(_pp.get("role", _w.get("kind", "picker")))
        _w["name"] = _pp.get("name", _w.get("id"))
        _w["role"] = _role
        try:
            _w["tenure_days"] = int(_pp.get("tenure_days", 60))
        except (TypeError, ValueError):
            _w["tenure_days"] = 60
        _w["novice"] = bool(_pp.get("novice", False))
        try:
            _w["rate"] = float(_pp.get("rate", 1.0))
        except (TypeError, ValueError):
            _w["rate"] = 1.0
        if _role == "packer" and _stations:
            _st = _stations[_pack_n % len(_stations)]
            _w["home"] = [_r2(_st[1]), _r2(_st[2])]
            _pack_n += 1
        else:
            _w["home"] = [_r2(_depot[0]), _r2(_depot[1])]
    # -- trucks: carrier/dock/cutoffs from meta ---------------------------
    _vt = {}
    for _t in (V2.get("trucks") or []):
        if isinstance(_t, dict) and "id" in _t:
            _vt[str(_t["id"])] = _t
    for _k, _t in enumerate(p.get("trucks", [])):
        _m = dict(_vt.get(str(_t.get("id", f"T{_k + 1}")), {}) or {})
        try:
            _dep = float(_t.get("departs", _m.get("departs", 0.0)))
        except (TypeError, ValueError):
            _dep = 0.0
        try:
            _cut = float(_m.get("load_close", _dep - 10.0))
        except (TypeError, ValueError):
            _cut = _dep - 10.0
        _t["departs"] = _r3(_dep)
        _t["cutoff"] = _r3(_cut)
        _t["carrier"] = str(_m.get("carrier", ""))
        try:
            _t["dock"] = int(_m.get("dock", 0))
        except (TypeError, ValueError):
            _t["dock"] = 0
        try:
            _t["order_cutoff"] = _r3(_m.get("order_cutoff", _cut))
        except (TypeError, ValueError):
            _t["order_cutoff"] = _r3(_cut)
    # -- zones --------------------------------------------------------------
    _z = meta.get("zones")
    if isinstance(_z, dict) and _z:
        _bounds = list(_z.get("bounds", []) or [])
        _wz = dict(_z.get("worker_zone", {}) or {})
        p["zones"] = {"bounds": _bounds,
                      "names": [f"Z{i + 1}" for i in range(len(_bounds) + 1)],
                      "worker_zone": _wz}
    else:
        p["zones"] = None


def _retime_replen(path: list, start: float, end: float, geom: dict,
                   slot_i: int, speed: float) -> list:
    """Replace the engine's straight-line replen path with a network route.

    The engine emits ``reserve -> slot -> reserve`` as three straight points
    (cutting through racks). Re-derive waypoints with the layout router and
    time-parameterise them: walk out, handle (2 min dwell) at the slot, walk
    back. Falls back to the raw path when the slot is unknown.
    """
    try:
        from opsr.dc.layout import build_layout

        if slot_i is None or slot_i < 0:
            return [[_r3(p[0]), _r2(p[1]), _r2(p[2])] for p in path]
        lay = build_layout(geom["name"])
        slot = lay.slots[slot_i]
        res = tuple(lay.reserve)
        route = lay.route([(slot.x, slot.y)], res, res, "nn2opt")
        # Waypoints of the full reserve -> slot -> reserve walk.
        wps: list = [[_r2(res[0]), _r2(res[1])]]
        for l in route.legs:
            if abs(l.x1 - wps[-1][0]) > 1e-9 or abs(l.y1 - wps[-1][1]) > 1e-9:
                wps.append([_r2(l.x1), _r2(l.y1)])
        if abs(wps[-1][0] - _r2(res[0])) > 1e-9 or abs(wps[-1][1] - _r2(res[1])) > 1e-9:
            wps.append([_r2(res[0]), _r2(res[1])])
        # Walk leg lengths; the slot visit is the waypoint nearest the slot.
        seg_len = [abs(wps[i + 1][0] - wps[i][0]) + abs(wps[i + 1][1] - wps[i][1])
                   for i in range(len(wps) - 1)]
        best, bd = 0, float("inf")
        for i, wp in enumerate(wps):
            d = abs(wp[0] - slot.x) + abs(wp[1] - slot.y)
            if d < bd:
                best, bd = i, d
        v = 60.0 * max(speed, 1e-6)
        total = max(end - start, 1e-6)
        walk = sum(seg_len) / v
        dwell = 2.0
        scale = total / (walk + dwell) if walk + dwell > 0 else 1.0
        timed: list = []
        cum = 0.0
        for i, wp in enumerate(wps):
            if i > 0:
                cum += seg_len[i - 1] / v
            extra = dwell * scale if i >= best else 0.0
            timed.append([_r3(start + cum * scale + extra), wp[0], wp[1]])
        timed[-1][0] = _r3(end)
        return timed
    except Exception:
        return [[_r3(p[0]), _r2(p[1]), _r2(p[2])] for p in path]


def _build_series(order_ids: list[int], orders: dict[int, list],
                  life: dict[int, list], trucks: list[dict],
                  trucks_out: list, trace_metrics: dict,
                  horizon: int, end_time: float,
                  shift_end: float) -> dict[str, Any]:
    """Per-minute series of waiting / pack queue / staged / shipped / cost."""
    n = len(order_ids)
    arr = [float(orders[oid][0]) for oid in order_ids]
    svc = [int(orders[oid][1]) for oid in order_ids]
    pk0 = [float(life[oid][0]) for oid in order_ids]
    pa1 = [float(life[oid][3]) for oid in order_ids]
    stg = [float(life[oid][4]) for oid in order_ids]
    trk = [int(life[oid][5]) for oid in order_ids]
    tdep = [float(life[oid][6]) for oid in order_ids]
    ont = [int(life[oid][7]) for oid in order_ids]
    prom = [int(orders[oid][2]) for oid in order_ids]

    # Per-order penalty timing: late penalty at the truck that ships the
    # order late; unshipped penalty at the horizon (standard $4/$12 late,
    # $10/$30 unshipped — the trace defaults; scaled to metrics below).
    pen_at: dict[int, float] = {}
    for i, oid in enumerate(order_ids):
        if trk[i] < 0 or tdep[i] < 0:
            if prom[i] >= 0:
                m = min(horizon, int(end_time))
                pen_at[m] = pen_at.get(m, 0.0) + (30.0 if svc[i] else 10.0)
        elif not ont[i] and prom[i] >= 0:
            m = min(horizon, int(tdep[i]))
            pen_at[m] = pen_at.get(m, 0.0) + (12.0 if svc[i] else 4.0)
    raw_pen = sum(pen_at.values())
    target_pen = float(trace_metrics.get("penalty_cost", raw_pen))
    scale = (target_pen / raw_pen) if raw_pen > 0 else 0.0

    reg = float(trace_metrics.get("regular_cost", 0.0))
    otc = float(trace_metrics.get("overtime_cost", 0.0))

    waiting: list[int] = []
    packq: list[int] = []
    staged: list[int] = []
    on_time: list[int] = []
    late: list[int] = []
    next_day: list[int] = []
    cost: list[float] = []
    acc_pen = 0.0
    for m in range(horizon + 1):
        t = float(m)
        w = q = s = on = la = nx = 0
        for i in range(n):
            if arr[i] > t:
                continue
            if pk0[i] < 0 or pk0[i] > t:
                w += 1
                continue
            if trk[i] >= 0 and tdep[i] <= t:
                if prom[i] < 0:
                    nx += 1
                elif ont[i]:
                    on += 1
                else:
                    la += 1
                continue
            if stg[i] >= 0 and stg[i] <= t:
                s += 1
                continue
            q += 1
        acc_pen += pen_at.get(m, 0.0) * scale
        c = reg * min(t, 480.0) / 480.0
        if t > shift_end and end_time > shift_end:
            c += otc * (min(t, end_time) - shift_end) / (end_time - shift_end)
        c += acc_pen
        waiting.append(w)
        packq.append(q)
        staged.append(s)
        on_time.append(on)
        late.append(la)
        next_day.append(nx)
        cost.append(round(c, 2))
    return {"step": 1, "waiting": waiting, "packq": packq, "staged": staged,
            "on_time": on_time, "late": late, "next_day": next_day,
            "cost": cost}


def simulate_dc_payload(
    program_source: str, spec: Any, label: str
) -> dict[str, Any]:
    """Simulate one DC policy program and return its animation payload.

    Args:
        program_source: policy program text (runs in the sandbox).
        spec: a ``DCScenarioSpec``, a ``"family:seed@layout"`` string, or a
            ``DCScenarioSpec.to_dict()`` dict.
        label: display label for the payload.
    """
    from opsr.policy.sandbox import load_policy
    from opsr.dc import engine, scenarios

    if isinstance(spec, str):
        sc_spec = scenarios.parse_dc_spec(spec)
    elif isinstance(spec, dict):
        sc_spec = scenarios.DCScenarioSpec.from_dict(spec)
    else:
        sc_spec = spec
    scenario = scenarios.make_dc_scenario(sc_spec)
    decide = load_policy(program_source)
    result = engine.simulate_dc(scenario, decide, record_trace=True,
                                policy_label=label)
    trace = result.get("trace")
    if trace is None:
        raise RuntimeError("simulation produced no trace")
    return build_dc_payload(trace, label, source=program_source)


def try_dc_programs() -> dict[str, str]:
    """Return WAVE_DC / TEMPLATE_DC sources if ``opsr.dc.programs`` exists."""
    try:
        from opsr.dc import programs as _p  # type: ignore
    except Exception:
        return {}
    out: dict[str, str] = {}
    for name in ("WAVE_DC", "TEMPLATE_DC"):
        src = getattr(_p, name, None)
        if isinstance(src, str) and src.strip():
            out[name] = src
    return out
