"""Compile a FloorConfig v2 into a DCScenario (SPEC_FLOORLAB_V4 1.7)."""

from __future__ import annotations

import copy
from typing import Any


def _clock(s: str) -> float:
    h, m = str(s).split(":")
    return int(h) * 60 + int(m)


def _parse_day_ref(ref: str) -> dict:
    try:
        from opsr.dc.demand import parse_day_ref as _p  # type: ignore
        return _p(ref)
    except Exception:
        if ":" not in ref:
            raise ValueError(f"day.ref: bad DayRef {ref!r}")
        typ, tail = ref.split(":", 1)
        if typ not in ("march", "november", "off_sick", "monday_backlog"):
            raise ValueError(f"day.ref: unknown day type {typ!r}")
        if not tail:
            raise ValueError(f"day.ref: bad DayRef {ref!r}")
        import re as _re
        if _re.fullmatch(r"\d{4}-\d{2}-\d{2}", tail):
            return {"type": typ, "seed": None, "date": tail}
        try:
            seed = int(tail)
        except ValueError:
            raise ValueError(f"day.ref: bad DayRef {ref!r}")
        if seed < 0:
            raise ValueError(f"day.ref: bad DayRef {ref!r}")
        return {"type": typ, "seed": seed, "date": None}


def compile_placement(cfg: dict, catalog: dict | None = None):
    """Return (placement, catalog, layout) for a FloorConfig."""
    from opsr.dc.layout import build_layout
    from opsr.dc.placement import place

    if catalog is None:
        try:
            from opsr.dc.demand import get_catalog as _gc  # type: ignore
            catalog = _gc(cfg["orders"])
        except Exception as exc:
            raise ImportError(f"catalog not built yet: {exc}") from exc
    layout = build_layout(_layout_name_for_cfg(cfg))
    rules = cfg.get("rules", {})
    storage = rules.get("storage", {"method": "by_arrival", "params": {}})
    placement = place(catalog, list(layout.bins), str(storage.get("method", "by_arrival")),
                      dict(storage.get("params", {})), layout=layout,
                      skus_per_bin=int(cfg.get("storage", {}).get("skus_per_bin", 2)))
    return placement, catalog, layout


def _layout_name_for_cfg(cfg: dict) -> str:
    try:
        from opsr.lab.floor_config import floor_to_spec as _fts  # type: ignore
        return str(_fts(cfg)["layout"])
    except Exception:
        pass
    from opsr.dc.layout import FLOOR_LAYOUTS, custom_layout_name_v2

    lay = cfg.get("layout", {})
    for name, spec in FLOOR_LAYOUTS.items():
        if all(getattr(spec, k, None) == lay.get(k, getattr(spec, k, None))
               for k in ("n_aisles", "bays_per_side", "n_blocks", "bay_width",
                         "aisle_pitch", "cross_aisle_width", "narrow", "flow",
                         "depot", "n_pack_stations", "n_docks", "bins_per_bay",
                         "shelf_depth_m", "staging_lanes", "station_place")):
            return name
    return custom_layout_name_v2(dict(lay))


def make_floor_scenario(spec, day: dict | None = None,
                        catalog: dict | None = None):
    """Build a DCScenario from a spec whose overrides carry ``floor``."""
    from opsr.dc.layout import build_layout
    from opsr.dc.placement import place
    from opsr.dc.scenarios import DCOrder, DCOrderLine, DCScenario, DCWorker
    from opsr.dc.scenarios import DC_BASE

    cfg = copy.deepcopy(dict(spec.overrides or {})["floor"])
    layout = build_layout(spec.layout)
    if catalog is None:
        try:
            from opsr.dc.demand import get_catalog as _gc  # type: ignore
            catalog = _gc(cfg["orders"])
        except Exception as exc:
            raise ImportError(f"catalog not built yet: {exc}") from exc
    if day is None:
        try:
            from opsr.dc.demand import build_day as _bd  # type: ignore
            n_pick = sum(1 for p in cfg.get("people", []) if p.get("role") == "picker")
            day = _bd(cfg["orders"], cfg["shift"], cfg["carriers"],
                      cfg["day"]["ref"], n_pick)
        except ImportError:
            raise
        except Exception as exc:
            raise ImportError(f"day not built yet: {exc}") from exc
    parsed = _parse_day_ref(str(cfg["day"]["ref"]))
    day_type = parsed["type"]
    # Placement.
    rules = cfg.get("rules", {})
    storage = rules.get("storage", {"method": "by_arrival", "params": {}})
    placement = place(catalog, list(layout.bins), str(storage.get("method", "by_arrival")),
                      dict(storage.get("params", {})), layout=layout,
                      skus_per_bin=int(cfg.get("storage", {}).get("skus_per_bin", 2)))
    sku_bin = list(placement["sku_bin"])
    bin_by_id = {b.id: b for b in layout.bins}
    slot_by_id = {s.id: s for s in layout.slots}
    # People and absence.
    people = list(cfg.get("people", []))
    absent_names = set(day.get("absent", []) or []) | set(cfg.get("day", {}).get("absent", []) or [])
    present_idx: list[int] = []
    for i, p in enumerate(people):
        only = p.get("only_on", None)
        if p.get("name") in absent_names:
            continue
        if only is not None and day_type not in list(only):
            continue
        present_idx.append(i)
    # picker_out effect counts remaining pickers in list order.
    effects = (day.get("effects", {}) or {})
    out = effects.get("picker_out_index", None)
    if out is not None:
        pickers = [i for i in present_idx if people[i].get("role") == "picker"]
        if pickers:
            try:
                drop = pickers[int(out) % len(pickers)]
                present_idx = [i for i in present_idx if i != drop]
            except (ValueError, TypeError):
                pass
    workers: list[DCWorker] = []
    id_of: dict[int, str] = {}
    for k, i in enumerate(present_idx):
        p = people[i]
        wid = f"W{k + 1:02d}"
        id_of[i] = wid
        role = p.get("role", "picker")
        skills = {"pick": 1.0, "pack": 0.0, "replenish": 0.0} if role == "picker" \
            else {"pick": 0.0, "pack": 1.0, "replenish": 0.0}
        workers.append(DCWorker(id=wid, skills=skills, speed=1.0, break_group=k % 2))
    absent = []
    # Orders.
    orders = []
    for o in day.get("orders", []):
        lines = []
        units = 0
        for sku, qty in o.get("lines", []):
            sku = int(sku)
            baddr = sku_bin[sku]
            b = bin_by_id[baddr]
            slot = slot_by_id.get(b.slot)
            aisle = b.aisle
            block = slot.block if slot is not None else 0
            lines.append(DCOrderLine(sku=sku, slot=baddr, aisle=aisle, block=block,
                                     x=float(b.x), y=float(b.y), qty=int(qty)))
            units += int(qty)
        orders.append(DCOrder(id=int(o.get("id")), arrival=float(o.get("arrival_min", 0.0)),
                              service="standard", promised=str(o.get("promised", "NEXT")),
                              promised_departs=(None if o.get("promised_departs_min") is None
                                                else float(o["promised_departs_min"])),
                              lines=tuple(lines), units=int(o.get("units", units))))
    orders.sort(key=lambda o: (o.arrival, o.id))
    fresh = []
    for nid, o in enumerate(orders):
        fresh.append(DCOrder(id=nid, arrival=o.arrival, service=o.service,
                             promised=o.promised, promised_departs=o.promised_departs,
                             lines=o.lines, units=o.units))
    orders = fresh
    # Trucks sorted by pickup.
    clock0 = _clock(cfg["shift"]["start"])
    shift_len = _clock(cfg["shift"]["end"]) - clock0
    horizon = shift_len + int(cfg["shift"].get("overtime_min", 60))
    carriers = sorted(list(cfg.get("carriers", [])),
                      key=lambda c: _clock(str(c.get("pickup"))))
    trucks = []
    meta_trucks = []
    n_docks = int(cfg["layout"].get("n_docks", 1))
    for i, c in enumerate(carriers):
        pickup = _clock(str(c["pickup"]))
        cutoff_s = str(c.get("cutoff"))
        departs = pickup - clock0
        arr = c.get("arrive", None)
        arrives = (pickup - 30 - clock0) if arr is None else (_clock(str(arr)) - clock0)
        dock = i % max(1, n_docks)
        trucks.append({"id": f"T{i + 1}", "departs": float(departs)})
        meta_trucks.append({"id": f"T{i + 1}", "carrier": str(c.get("name")),
                            "arrives": float(arrives), "departs": float(departs),
                            "load_close": float(departs - 10),
                            "order_cutoff": float(_clock(cutoff_s) - clock0),
                            "dock": int(dock)})
    # eff.
    h = cfg.get("handling", {})
    eff = copy.deepcopy(DC_BASE)
    eff["walk_m_per_min"] = 60.0 * float(h.get("walk_m_per_s", 1.0))
    eff["pick_line_min"] = float(h.get("shelf_line_s", 9)) / 60.0
    eff["pick_unit_min"] = float(h.get("pick_unit_s", 3)) / 60.0
    eff["tour_setup_min"] = float(h.get("setup_s", 30)) / 60.0
    eff["drop_min"] = float(h.get("drop_s", 30)) / 60.0
    eff["sort_min_per_order"] = float(h.get("sort_s_per_order", 20)) / 60.0
    eff["pack_base_min"] = float(h.get("pack_base_s", 36)) / 60.0
    eff["pack_line_min"] = float(h.get("pack_line_s", 7.2)) / 60.0
    eff["pack_unit_min"] = float(h.get("pack_unit_s", 2.4)) / 60.0
    eff["conveyor_min"] = float(h.get("to_staging_s", 60)) / 60.0
    eff["search_share"] = float(h.get("search_share", 0.6))
    eff["cart_max_orders"] = int(cfg.get("carts", {}).get("order_slots", 8))
    eff["cart_max_units"] = int(cfg.get("carts", {}).get("unit_capacity", 240))
    eff["load_cutoff_min"] = 10.0
    eff["station_speeds"] = {f"P{k + 1}": 1.0 for k in range(int(cfg["layout"].get("n_pack_stations", 1)))}
    eff["truck_departs"] = [float(t["departs"]) for t in trucks]
    eff["truck_ids"] = [str(t["id"]) for t in trucks]
    eff["absence_p"] = 0
    eff["shift_end"] = float(shift_len)
    eff["horizon"] = float(horizon)
    # Slots keyed by bin id.
    slots = {}
    sku_to_slot = {}
    for b in layout.bins:
        slot = slot_by_id.get(b.slot)
        slots[b.id] = {"sku": None, "x": float(b.x), "y": float(b.y),
                       "aisle": int(b.aisle),
                       "block": int(slot.block if slot is not None else 0)}
    for sku, baddr in enumerate(sku_bin):
        sku_to_slot[sku] = baddr
        if slots[baddr]["sku"] is None:
            slots[baddr]["sku"] = sku
    stock_init = {b.id: 10 ** 6 for b in layout.bins}
    # v2 meta.
    try:
        from opsr.lab.floor_config import floor_hash as _fh, model_hash as _mh  # type: ignore
        _fh_v, _mh_v = _fh(cfg), _mh(cfg)
    except Exception:
        _fh_v, _mh_v = "", ""
    breaks = []
    for br in cfg.get("shift", {}).get("breaks", []):
        breaks.append([int(_clock(str(br.get("at"))) - clock0), int(br.get("min")),
                       bool(br.get("paid", True))])
    items = []
    cat_items = {int(it.get("sku", i)): it for i, it in enumerate(catalog.get("items", []))}
    for sku in range(len(sku_bin)):
        it = cat_items.get(sku, {})
        items.append({"sku": sku, "code": str(it.get("code", f"SKU{sku:05d}")),
                      "name": str(it.get("name", f"Item {sku}")),
                      "category": str(it.get("family", "OTHER")), "rank": sku})
    bins_map = {}
    for baddr, lst in placement.get("bin_skus", {}).items():
        bins_map[baddr] = [int(s) for s in lst]
    order_ext = [str(o.get("ext_id", o.get("id"))) for o in day.get("orders", [])]
    carrier_of = {str(c.get("name")): i for i, c in enumerate(carriers)}
    order_truck = []
    for o in day.get("orders", []):
        order_truck.append(int(carrier_of.get(str(o.get("carrier", "")), -1)))
    handling_min = {"walk_m_per_min": eff["walk_m_per_min"],
                    "pick_line_min": eff["pick_line_min"],
                    "pick_unit_min": eff["pick_unit_min"],
                    "tour_setup_min": eff["tour_setup_min"],
                    "drop_min": eff["drop_min"],
                    "sort_min_per_order": eff.get("sort_min_per_order"),
                    "pack_base_min": eff["pack_base_min"],
                    "pack_line_min": eff["pack_line_min"],
                    "pack_unit_min": eff["pack_unit_min"],
                    "conveyor_min": eff["conveyor_min"],
                    "search_share": eff["search_share"]}
    v2meta = {
        "clock0": clock0, "shift_end": float(shift_len), "horizon": float(horizon),
        "paid_min": float(shift_len - sum(br["min"] for br in cfg.get("shift", {}).get("breaks", []) if not br.get("paid", True))),
        "day": {"ref": str(cfg["day"]["ref"]), "type": day_type,
                "seed": parsed.get("seed"), "date": parsed.get("date"),
                "effects": dict(day.get("effects", {}) or {})},
        "breaks": breaks, "stagger": int(cfg.get("shift", {}).get("break_stagger_min", 15)),
        "people": [{"id": f"W{k + 1:02d}", "name": people[i].get("name"), "role": people[i].get("role"),
                    "tenure_days": people[i].get("tenure_days"),
                    "novice": bool(people[i].get("temp", False) or int(people[i].get("tenure_days", 0)) < 60),
                    "temp": bool(people[i].get("temp", False)),
                    "rate": float(people[i].get("rate", 1.0))} for k, i in enumerate(present_idx)],
        "absent": list(absent),
        "trucks": meta_trucks,
        "items": items,
        "bins": bins_map, "sku_bin": list(sku_bin),
        "order_ext": order_ext, "order_truck": order_truck,
        "handling": handling_min,
        "storage": {"method": str(storage.get("method", "by_arrival")),
                    "bins": len(list(layout.bins)), "skus": len(sku_bin),
                    "skus_per_bin_max": int(cfg.get("storage", {}).get("skus_per_bin", 2)),
                    "doubled_bins": int(placement["stats"]["crowded_bins"]),
                    "lines_weighted_dist_m": float(placement["stats"]["lines_weighted_dist_m"])},
        "floor": {"preset": cfg.get("preset"), "money": cfg.get("money"),
                  "carts": cfg.get("carts"), "shift": cfg.get("shift"),
                  "floor_hash": _fh_v, "model_hash": _mh_v},
    }
    config = {"eff": eff, "v2": v2meta, "demand_multiplier": 1.0, "spike": None}
    scen = DCScenario(name=spec.name, family="floor", seed=int(getattr(spec, "seed", 0) or 0),
                      layout=spec.layout, config=config, workers=workers,
                      absent=list(absent), orders=orders, trucks=trucks,
                      slots=slots, sku_to_slot=dict(sku_to_slot),
                      stock_init=dict(stock_init), slot_capacity=10 ** 6,
                      slot_min=0, equipment_downs=[])
    return scen
