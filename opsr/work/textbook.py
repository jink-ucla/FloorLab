"""Textbook rulesets (FloorLab v4, SPEC §4.6)."""

from __future__ import annotations

import copy


def _order_slots(floor) -> int:
    if isinstance(floor, dict):
        carts = floor.get("carts")
        if isinstance(carts, dict):
            slots = carts.get("order_slots")
            if isinstance(slots, int) and not isinstance(slots, bool):
                return slots
    return 8


def textbook_rulesets(base_rules, floor=None) -> list:
    """Build the 8 textbook sets in fixed order (deduped when slots == 1)."""
    slots = _order_slots(floor)
    cart_k = slots
    small_k = min(4, slots)
    combos = []
    for storage in ("base", "abc"):
        for cart in ("batch", "small"):
            for walk, release in (("largest_gap", "on_arrival"),
                                  ("s_shape", "by_truck")):
                combos.append((storage, cart, walk, release))
    out = []
    seen = set()
    for storage, cart, walk, release in combos:
        rules = copy.deepcopy(base_rules)
        # Storage.
        if storage == "abc":
            rules["storage"] = {"method": "abc",
                                "params": {"split": [30, 70]},
                                "from": "textbook", "confirmed": False}
        # Cart.
        if slots == 1:
            rules["cart"] = {"method": "one", "params": {},
                             "from": "textbook", "confirmed": False}
            cart_tag = "one"
        elif cart == "batch":
            rules["cart"] = {"method": "k", "params": {"k": cart_k},
                             "from": "textbook", "confirmed": False}
            cart_tag = "batch"
        else:
            rules["cart"] = {"method": "small_only",
                             "params": {"k": small_k, "max_lines": 4},
                             "from": "textbook", "confirmed": False}
            cart_tag = "small"
        # Walk + release (paired).
        rules["walk"] = {"method": walk,
                         "params": ({} if walk != "as_printed"
                                    else {"print_order": "item_code"}),
                         "from": "textbook", "confirmed": False}
        rules["release"] = {
            "method": release,
            "params": ({} if release != "waves" else {"wave_min": 60}),
            "from": "textbook", "confirmed": False}
        # Zones stay free.
        rules["zones"] = {"method": "free", "params": {},
                          "from": rules.get("zones", {}).get("from", "default"),
                          "confirmed": False}
        release_tag = ("arrival" if release == "on_arrival"
                       else "truck" if release == "by_truck" else release)
        rid = f"tb-{storage}-{cart_tag}-{walk}-{release_tag}"
        key = (rules["storage"]["method"],
               str(sorted(rules["storage"]["params"].items())),
               rules["cart"]["method"],
               str(sorted(rules["cart"]["params"].items())),
               rules["walk"]["method"], rules["release"]["method"])
        if key in seen:
            continue
        seen.add(key)
        name = (f"{storage} storage, {cart_tag} cart, "
                f"{walk} walk, {release_tag} release")
        out.append({"id": rid, "name": name, "rules": rules})
    return out
