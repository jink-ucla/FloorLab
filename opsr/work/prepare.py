"""Prepare a work-method run (FloorLab v4, SPEC 4.13).

``prepare_run(scenario, rules, cfg=None)`` validates the rules, copies
the scenario with zone boundaries and a print rank applied, and builds
the ``decide`` program plus its ``ctx`` and a ``run_info`` card.

Fairness: workers, absences, trucks, order ids, arrivals, SKUs and
quantities stay identical; only ``eff["zones"]`` and
``config["print_rank"]`` change. The input scenario is never mutated.
"""

from __future__ import annotations

import copy
import dataclasses

from opsr.work.program import make_decide


def _present_workers(scenario):
    absent = set(scenario.absent or [])
    return [w for w in scenario.workers if w.id not in absent]


def _is_picker(worker):
    try:
        skills = worker.skills or {}
    except AttributeError:
        skills = {}
    return float(skills.get("pick", 0) or 0) > 0


def _is_dedicated_picker(worker):
    try:
        skills = worker.skills or {}
    except AttributeError:
        skills = {}
    return (float(skills.get("pick", 0) or 0) > 0
            and float(skills.get("pack", 0) or 0) <= 0)


def _aisle_of_bin(layout, bin_id):
    for b in layout.bins:
        if b.id == bin_id:
            return int(b.aisle)
    return None


def _picks_bounds(n_aisles, k_prime, bins_map, layout):
    """Boundaries from expected pick share per aisle (no day data).

    Each placed SKU counts one line of expectation; the boundary ``j``
    is the first aisle whose cumulative share reaches ``j / k'``.
    """
    counts = [0] * n_aisles
    total = 0
    for bin_id, skus in (bins_map or {}).items():
        aisle = _aisle_of_bin(layout, bin_id)
        if aisle is None or not 0 <= aisle < n_aisles:
            continue
        n = len(skus or [])
        counts[aisle] += n
        total += n
    if total <= 0:
        return None
    bounds = []
    cum = 0
    j = 1
    for aisle in range(n_aisles):
        cum += counts[aisle]
        while j < k_prime and cum / total >= j / k_prime:
            if 1 <= aisle < n_aisles and aisle not in bounds:
                bounds.append(int(aisle))
            j += 1
    return sorted(set(bounds))


def _print_rank(layout, v2, print_order):
    """Map sku -> print rank, or None when it cannot be built."""
    if not isinstance(v2, dict):
        return None
    sku_bin = v2.get("sku_bin") or []
    items = v2.get("items") or []
    if not sku_bin or not items:
        return None
    code_of = {}
    for it in items:
        if isinstance(it, dict) and "sku" in it:
            try:
                code_of[int(it["sku"])] = str(it.get("code", ""))
            except (TypeError, ValueError):
                continue
    skus = list(range(len(sku_bin)))
    if print_order == "address":
        index_of = {}
        for i, b in enumerate(layout.bins):
            index_of[b.id] = i
        big = len(index_of) + 1
        skus.sort(key=lambda s: (index_of.get(sku_bin[s], big), s))
    else:
        skus.sort(key=lambda s: (code_of.get(s, ""), s))
    return {int(s): int(rank) for rank, s in enumerate(skus)}


def prepare_run(scenario, rules, cfg=None):
    """Validate rules and build the run triple for one scenario."""
    from opsr.work.rules import rules_hash, validate_rules

    validated = validate_rules(rules)
    new_config = copy.deepcopy(scenario.config)
    new_scenario = dataclasses.replace(scenario, config=new_config)
    eff = new_config.get("eff")
    if not isinstance(eff, dict):
        eff = {}
        new_config["eff"] = eff

    from opsr.dc.layout import build_layout
    from opsr.dc.scenarios import (assign_zone_pickers, equal_zones,
                                   normalize_zones, zone_ranges)

    layout = build_layout(scenario.layout)
    n_aisles = int(layout.n_aisles)
    present = _present_workers(scenario)
    pickers = [w for w in present if _is_picker(w)]
    dedicated = [w.id for w in scenario.workers
                 if w.id not in set(scenario.absent or [])
                 and _is_dedicated_picker(w)]
    if not dedicated:
        dedicated = [w.id for w in pickers]

    zones_rule = validated.get("zones", {})
    bounds = None
    if zones_rule.get("method") == "zones":
        want_k = zones_rule.get("params", {}).get("k", 2)
        try:
            want_k = int(want_k)
        except (TypeError, ValueError):
            want_k = 2
        k_prime = min(int(want_k), len(pickers))
        if k_prime >= 2:
            split = zones_rule.get("params", {}).get("split", "picks")
            if split == "aisles":
                bounds = list(equal_zones(n_aisles, k_prime))
            else:
                v2 = new_config.get("v2")
                bins_map = (v2.get("bins") if isinstance(v2, dict) else None) or {}
                bounds = _picks_bounds(n_aisles, k_prime, bins_map, layout)
                if not bounds:
                    bounds = list(equal_zones(n_aisles, k_prime))
            try:
                bounds = normalize_zones(bounds, n_aisles)
            except ValueError:
                bounds = list(equal_zones(n_aisles, k_prime))
                try:
                    bounds = normalize_zones(bounds, n_aisles)
                except ValueError:
                    bounds = None
        else:
            bounds = None
    if bounds:
        eff["zones"] = list(bounds)
    else:
        eff.pop("zones", None)
        bounds = None
    zones_on = bool(bounds)
    n_zones = len(bounds) + 1 if bounds else 1

    walk = validated.get("walk", {})
    print_order = None
    if walk.get("method") == "as_printed":
        print_order = walk.get("params", {}).get("print_order", "item_code")
        new_config["print_rank"] = _print_rank(layout, new_config.get("v2"),
                                               print_order)
    else:
        new_config["print_rank"] = None

    zone_map = assign_zone_pickers(dedicated, n_zones) if zones_on else {}
    zone_of_worker = {}
    if zones_on:
        for zone, ids in zone_map.items():
            for wid in ids:
                zone_of_worker[wid] = int(zone)
    base_role = {}
    tenure_days = {}
    v2_people = {}
    v2 = new_config.get("v2")
    if isinstance(v2, dict):
        for person in v2.get("people", []) or []:
            if isinstance(person, dict) and "id" in person:
                v2_people[person["id"]] = person
    for w in present:
        try:
            skills = w.skills or {}
        except AttributeError:
            skills = {}
        can_pick = float(skills.get("pick", 0) or 0) > 0
        can_pack = float(skills.get("pack", 0) or 0) > 0
        if can_pick and can_pack:
            base_role[w.id] = "flex"
        elif can_pick:
            base_role[w.id] = "pick"
        elif can_pack:
            base_role[w.id] = "pack"
        person = v2_people.get(w.id, {})
        try:
            tenure_days[w.id] = int(person.get("tenure_days", 0))
        except (TypeError, ValueError):
            tenure_days[w.id] = 0
    ctx = {"zones_on": zones_on, "zone_of_worker": zone_of_worker,
           "base_role": base_role, "tenure_days": tenure_days}
    decide = make_decide(validated, ctx)

    zones_info = None
    if zones_on:
        names = []
        for zone, (lo, hi) in enumerate(zone_ranges(bounds, n_aisles)):
            names.append(f"Zone {zone + 1}: aisles {lo + 1}-{hi + 1}")
        zones_info = {"bounds": list(bounds), "names": names,
                      "worker_zone": dict(zone_of_worker)}
    run_info = {"rules_hash": rules_hash(validated),
                "storage": validated.get("storage", {}).get("method"),
                "walk": walk.get("method"),
                "print_order": print_order,
                "zones": zones_info}
    return {"scenario": new_scenario, "decide": decide,
            "rules": validated, "run_info": run_info}
