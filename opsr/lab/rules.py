"""FloorLab rule cards (SPEC_FLOORLAB.md section 4).

Every bullet is a plain-word statement of what the policy program actually
does (checked against its source); ``measured`` adds behaviour measured
from an animation payload when one is given.
"""

from __future__ import annotations

import re


def _params_of(source: str) -> dict:
    """Top-level PARAMS literal of a program source ({} when absent)."""
    match = re.search(r"PARAMS\s*=\s*\{([^}]*)\}", source, flags=re.DOTALL)
    if not match:
        return {}
    params: dict = {}
    for key, raw in re.findall(r"['\"]([^'\"]+)['\"]\s*:\s*([^,}]+)",
                               match.group(1)):
        raw = raw.strip()
        try:
            params[key] = {"True": True, "False": False, "None": None}[raw]
        except KeyError:
            try:
                params[key] = int(raw)
            except ValueError:
                try:
                    params[key] = float(raw)
                except ValueError:
                    params[key] = raw.strip("'\"")
    return params


def _route_name(source: str, params: dict) -> str:
    """Route method the program selects by default (from code facts)."""
    methods = ("s_shape", "return", "largest_gap", "combined", "nn2opt")
    idx = params.get("route_method_idx", 0)
    if ("route_method_idx" in params and isinstance(idx, int)
            and 0 <= idx < len(methods)):
        return methods[idx]
    if '"s_shape"' in source or "'s_shape'" in source:
        return "s_shape"
    return "its configured route"


def rule_card(policy_id: str, payload: dict | None = None) -> dict:
    """Title, summary and 3-5 true bullets for a policy, plus measured data."""
    from opsr.lab import config as lab_config

    key = (policy_id or "").strip().lower()
    lab_config.validate_policy_id(policy_id)
    source, label = lab_config.resolve_policy(policy_id)
    params = _params_of(source)
    if key == "fifo":
        card = _fifo_card()
    elif key == "wave":
        card = _wave_card()
    elif key == "template":
        card = _template_card(params)
    elif key == "ai":
        card = _ai_card(params, source)
    else:
        card = _ai_gen_card(policy_id, params, source)
    measured = None
    if payload is not None:
        from opsr.lab import analysis as lab_analysis

        data = lab_analysis.measure(payload)
        exp, std = data["express_mean_ship"], data["standard_mean_ship"]
        measured = {
            "orders_per_trip": round(data["orders_per_trip"], 2),
            "route_share": {k: round(v, 3)
                            for k, v in data["route_share"].items()},
            "metres_per_line": round(data["metres_per_line"], 1),
            "express_mean_ship": (None if exp is None else round(exp, 1)),
            "standard_mean_ship": (None if std is None else round(std, 1)),
            "express_on_time_rate": data["express_on_time_rate"],
            "standard_on_time_rate": data["standard_on_time_rate"],
        }
    return {"policy": key, "title": card[0], "summary": card[1],
            "bullets": card[2], "measured": measured, "params": params,
            "label": label}


def _fifo_card() -> tuple:
    return (
        "Simple rule (FIFO)",
        "Picks the longest-waiting order first, one order per trip.",
        [
            "Picks next: the earliest-arrived order that is pickable "
            "(nothing urgent jumps the queue).",
            "Takes exactly one order per trip (never batches), walking the "
            "S-shaped route through the aisles.",
            "Packing: workers who can only pack take the pack queue in order "
            "at the first free packing station.",
            "Flex workers first replenish the slot blocking the most orders, "
            "then pick one order, then help pack.",
        ],
    )


def _wave_card() -> tuple:
    return (
        "Wave rule",
        "Works the earliest truck first, filling each cart before leaving.",
        [
            "Picks next: most urgent first - earliest promised truck, then "
            "earliest arrival.",
            "Fills every tour up to the cart limit (orders and units) with "
            "the next most urgent orders, walking the S-shaped route.",
            "Packing takes the pack queue in the same urgency order at the "
            "first free station.",
            "Flex workers first replenish slots that block waiting orders, "
            "move to packing when the pack queue backs up, and otherwise "
            "pick or clear preventive replenishments.",
        ],
    )


def _template_card(params: dict) -> tuple:
    bonus = params.get("express_bonus", 45.0)
    batch = params.get("batch_max_orders", 6)
    window = params.get("batch_window", 60.0)
    thr = params.get("flex_pack_threshold", 1.0)
    return (
        "Standard rule (template)",
        "Scores every order by urgency, then batches neighbours together.",
        [
            f"Picks next: lowest urgency score first - promised truck time "
            f"minus {bonus:g} minutes bonus for express orders.",
            f"Takes up to {batch:g} orders whose urgency is within "
            f"{window:g} minutes of the lead, preferring orders that share "
            f"the lead's aisles (cart caps still apply).",
            "Walks the combined route (S-shaped where it pays, return trips "
            "where it does not).",
            f"Flex workers pack when the pack queue reaches {thr:g} times "
            f"the free stations, replenish blocked or low slots, prefer the "
            f"fastest free station, and start almost anything before the "
            f"shift ends.",
        ],
    )


def _ai_card(params: dict, source: str) -> tuple:
    bonus = params.get("express_bonus", 5.0)
    batch = params.get("batch_max_orders", 12)
    window = params.get("batch_window", 75.0)
    cutoff = params.get("pack_cutoff", 55.0)
    route = _route_name(source, params)
    bullets = [
        f"Picks next: lowest urgency first (promised truck minus "
        f"{bonus:g} minutes for express), breaking ties by smallest unit "
        f"count, then earliest arrival.",
        f"Builds tours of up to {batch:g} orders within {window:g} minutes "
        f"of the lead, preferring orders that share aisle areas and "
        f"steering away from crowded aisles.",
        f"Walks the {route} route.",
        f"Packing rushes next-truck orders due within {cutoff:g} minutes of "
        f"the load cutoff, otherwise packs in urgency order at the fastest "
        f"free station; flex workers first replenish critically blocked "
        f"slots unless cutoff packs are waiting.",
    ]
    if "promised_departs') is None" in source or "promised_departs\") is None" in source:
        bullets.append("After the shift ends it leaves next-day orders alone "
                       "and stops when the queues are empty.")
    return ("AI rules (best evolved program)",
            "The search winner: urgency plus short jobs, full carts, and a "
            "last-minute packing rush before each truck.", bullets[:5])


def _ai_gen_card(policy_id: str, params: dict, source: str) -> tuple:
    gen = policy_id.strip().lower().split(":")[1]
    bullets: list[str] = []
    if "urgency" in source and "express" in source:
        bonus = params.get("express_bonus")
        extra = f" minus {bonus:g} minutes for express" if bonus else ""
        bullets.append("Picks next: lowest urgency first (promised truck time"
                       f"{extra}), then earliest arrival.")
    elif "promised_departs" in source:
        bullets.append("Picks next: earliest promised truck first, then "
                       "earliest arrival.")
    else:
        bullets.append("Picks next: earliest-arrived pickable order first.")
    if "build_batch" in source or "batch" in source:
        batch = params.get("batch_max_orders", params.get("batch_orders"))
        window = params.get("batch_window")
        batch_txt = f"up to {batch:g} orders" if batch else "several orders"
        window_txt = (f" within {window:g} minutes of the lead"
                      if window else "")
        aisle = ("preferring orders that share aisles" if "aisle" in source
                 else "in urgency order")
        bullets.append(f"Batches {batch_txt}{window_txt}, {aisle} "
                       f"(cart caps still apply).")
    else:
        bullets.append("Takes one order per trip (no batching).")
    bullets.append(f"Walks the {_route_name(source, params)} route.")
    if "pack_cutoff" in source or "urg_ids" in source:
        bullets.append("Packing rushes next-truck orders just before the "
                       "load cutoff, otherwise packs in urgency order.")
    elif "pack_queue" in source:
        bullets.append("Packing takes the pack queue in urgency order at a "
                       "free station.")
    if "replenish" in source:
        if "orders_blocked" in source:
            bullets.append("Flex workers first replenish slots that block "
                           "waiting orders, then pick or pack.")
        else:
            bullets.append("Flex workers help with replenishment, picking "
                           "and packing as needed.")
    title = f"AI generation {gen}"
    if params.get("express_bonus", None) == 45.0 and "TEMPLATE_DC" in source:
        summary = ("Generation 0: the hand-written Standard rule the AI "
                   "started from.")
    else:
        summary = (f"Generation {gen} of the AI search "
                   f"(PARAMS {params or 'default'}).")
    return (title, summary, bullets[:5])
