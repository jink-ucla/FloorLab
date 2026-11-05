"""v4 batch hooks: textbook candidates and one-off cost (SPEC §4.6)."""

from __future__ import annotations

import copy


def _changed_len(base_rules, new_rules) -> int:
    from opsr.work.rules import changed_rules

    try:
        return len(changed_rules(base_rules, new_rules))
    except Exception:
        return 0


def _carriers_changed(cfg, patch) -> bool:
    try:
        before = cfg.get("carriers", [])
        after = patch.get("carriers", None)
    except AttributeError:
        return False
    if after is None:
        # Patch may carry full rules only; check embedded carriers patch.
        return False
    if not isinstance(before, list) or not isinstance(after, list):
        return False
    n = min(len(before), len(after))
    for i in range(n):
        b = before[i] if isinstance(before[i], dict) else {}
        a = after[i] if isinstance(after[i], dict) else {}
        if b.get("pickup") != a.get("pickup"):
            return True
    return False


def _patched_config(cfg: dict, patch: dict) -> dict:
    try:
        from opsr.lab.floor_config import apply_floor_patch  # type: ignore
        return apply_floor_patch(copy.deepcopy(cfg), patch)
    except Exception:
        out = copy.deepcopy(cfg)
        for key, value in patch.items():
            out[key] = copy.deepcopy(value)
        return out


def _items_moved(cfg: dict, patched: dict) -> int:
    try:
        from opsr.dc import floor as floor_mod  # type: ignore
        from opsr.dc import placement as placement_mod  # type: ignore
    except Exception:
        # Fallback when E1a modules are missing: storage change => 1.
        try:
            b = (cfg.get("rules", {}) or {}).get("storage", {})
            a = (patched.get("rules", {}) or {}).get("storage", {})
            if b.get("method") != a.get("method"):
                return 1
            if b.get("params", {}) != a.get("params", {}):
                return 1
        except Exception:
            pass
        return 0
    try:
        before = floor_mod.compile_placement(cfg)
        after = floor_mod.compile_placement(patched)
        before_place = before[0] if isinstance(before, tuple) else before
        after_place = after[0] if isinstance(after, tuple) else after
        catalog = None
        if isinstance(before, tuple) and len(before) > 1:
            catalog = before[1]
        try:
            result = placement_mod.moves(before_place, after_place,
                                         catalog)
        except TypeError:
            result = placement_mod.moves(before_place, after_place)
        if isinstance(result, dict):
            if "n_moves" in result:
                return int(result["n_moves"])
            if "items_moved" in result:
                return int(result["items_moved"])
            if "moves" in result:
                return int(len(result["moves"]))
        return int(result)
    except Exception:
        return 0


def one_off(cfg: dict, patch: dict) -> dict:
    """One-off cost of a patch: items moved, rules changed, training flag."""
    patched = _patched_config(cfg, patch)
    items_moved = _items_moved(cfg, patched)
    # Compare full rule sets: patch["rules"] holds only the rules the idea
    # changes, so counting against it would call every other rule changed.
    base_rules = (cfg.get("rules", {}) or {})
    new_rules = dict(base_rules)  # keeps untouched rules if the merge fell back
    new_rules.update(patched.get("rules", {}) or {})
    n_changed = _changed_len(base_rules, new_rules)
    extra = 1 if _carriers_changed(cfg, patch) else 0
    # Also catch carriers changed via full patched config.
    if extra == 0:
        try:
            b_car = cfg.get("carriers", [])
            a_car = patched.get("carriers", [])
            if isinstance(b_car, list) and isinstance(a_car, list):
                for b, a in zip(b_car, a_car):
                    bb = b if isinstance(b, dict) else {}
                    aa = a if isinstance(a, dict) else {}
                    if bb.get("pickup") != aa.get("pickup"):
                        extra = 1
                        break
        except Exception:
            pass
    changed = int(n_changed + extra)
    return {"items_moved": int(items_moved), "changed_rules": changed,
            "training_only": bool(items_moved == 0)}


def textbook_candidates(cfg: dict) -> list:
    """Wrap each textbook ruleset as a Proposal with its one_off."""
    from opsr.work.textbook import textbook_rulesets

    base_rules = (cfg.get("rules", {}) or {})
    if not base_rules:
        from opsr.work.rules import default_rules
        base_rules = default_rules()
    out = []
    for entry in textbook_rulesets(base_rules, floor=cfg):
        rules = entry["rules"]
        patch = {"rules": copy.deepcopy(rules)}
        cost = one_off(cfg, patch)
        out.append({"id": entry["id"], "title": entry["name"],
                    "patch": patch, "origin": "textbook",
                    "practice": entry["name"], "one_off": cost})
    return out
