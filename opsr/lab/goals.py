"""Owner goals: what to optimise, which levers may change, which guards hold.

The table below is the one source for the improvement loop (
GOAL_SPEC section 1). Standard library only.
"""
from __future__ import annotations

import copy

#: Levers in table order: (id, label).
LEVERS = (("storage", "Where items live"),
          ("cart", "Orders per cart"),
          ("walk", "Walking order"),
          ("zones", "Who works where"),
          ("release", "When work is released"),
          ("pickup", "Truck pickup times"),
          ("crew", "Crew size"))

LEVER_LABELS = dict(LEVERS)
LEVER_IDS = tuple(k for k, _ in LEVERS)

#: Guard id -> (label, unit).
GUARDS = {"late_orders": ("Late orders a day", "count"),
          "lead_p90_min": ("90% of orders ready within", "min"),
          "picker_hours": ("Picker-hours a day", "h")}

#: Extra minutes allowed on the lead_p90_min guard.
LEAD_MARGIN_MIN = 5.0


def _goal(gid, label, detail, metric, metric_label, unit, levers, guards,
          picker_margin=0.02):
    return {"id": gid, "label": label, "detail": detail, "metric": metric,
            "metric_label": metric_label, "unit": unit,
            "levers": tuple(levers), "guards": tuple(guards),
            "picker_margin": picker_margin}


_EVERYTHING = ("storage", "cart", "walk", "zones", "release", "pickup")

GOALS = {
    "everything": _goal(
        "everything", "Improve the whole process",
        "balance hours, lateness and turnaround", "picker_hours",
        "Picker-hours a day", "h", _EVERYTHING, ()),
    "walking": _goal(
        "walking", "Shorter walks",
        "how far your people move (movement radius)", "walking_km",
        "Walked a day", "km", ("storage", "cart", "walk", "zones"),
        ("late_orders", "lead_p90_min", "picker_hours")),
    "labour": _goal(
        "labour", "Fewer labour hours",
        "time efficiency: picker-hours per order shipped",
        "hours_per_100_orders", "Picker-hours per 100 orders shipped", "h",
        ("storage", "cart", "walk", "zones", "release"),
        ("late_orders", "lead_p90_min")),
    "turnaround": _goal(
        "turnaround", "Faster turnaround",
        "orders ready sooner and fewer late", "lead_p90_min",
        "90% of orders ready within", "min",
        ("release", "cart", "walk", "zones", "pickup"),
        ("picker_hours",), picker_margin=0.05),
    "cost": _goal(
        "cost", "Lower cost per order",
        "labour, overtime and late-order cost per order", "cost_per_order",
        "Cost per order", "money",
        ("storage", "cart", "walk", "zones", "release", "pickup", "crew"),
        ("late_orders",)),
    "crew": _goal(
        "crew", "Same work with fewer people",
        "how many pickers and packers you need", "n_workers",
        "People on shift", "count",
        ("crew", "storage", "cart", "walk", "zones"),
        ("late_orders", "lead_p90_min")),
}

GOAL_ORDER = tuple(GOALS)


def goal_def(goal) -> dict | None:
    """The table row for a goal id (None when unknown)."""
    return GOALS.get(goal) if isinstance(goal, str) else None


def resolve_levers(goal, levers=None) -> tuple:
    """Validated lever ids in table order; ValueError on a bad goal/levers."""
    row = goal_def(goal)
    if row is None:
        raise ValueError("goal: unknown goal %r" % (goal,))
    full = row["levers"]
    if levers is None:
        return tuple(k for k in LEVER_IDS if k in full)
    if not isinstance(levers, (list, tuple)) or not levers:
        raise ValueError("levers: must be a non-empty list")
    if any(not isinstance(k, str) for k in levers):
        raise ValueError("levers: must be lever ids")
    if any(k not in full for k in levers):
        raise ValueError("levers: not part of goal %s" % goal)
    chosen = set(levers)
    if goal == "everything" and chosen != set(full):
        raise ValueError("levers: everything uses all six levers")
    return tuple(k for k in LEVER_IDS if k in chosen)


def locked_levers(levers) -> tuple:
    """Lever ids not in ``levers``, in table order."""
    have = set(levers or ())
    return tuple(k for k in LEVER_IDS if k not in have)


def lever_labels(levers) -> list:
    return [LEVER_LABELS[k] for k in levers if k in LEVER_LABELS]


def _permanent(people, role) -> list:
    return [i for i, p in enumerate(people)
            if isinstance(p, dict) and p.get("role") == role
            and p.get("only_on") is None]


def crew_bounds(config) -> dict:
    """Permanent head counts: pickers, packers and their total."""
    people = (config or {}).get("people") or [] if isinstance(
        config, dict) else []
    n_pick = len(_permanent(people, "picker"))
    n_pack = len(_permanent(people, "packer"))
    return {"pickers": n_pick, "packers": n_pack, "total": n_pick + n_pack}


def crew_patch(config, crew) -> dict:
    """``{"people": [...]}`` that cuts permanent people to ``crew``.

    Keeps list order, drops permanent people from the end of each role and
    never drops a person with ``only_on``. ValueError when out of bounds.
    """
    if not isinstance(crew, dict) or set(crew) - {"pickers", "packers"}:
        raise ValueError("crew: must hold pickers and packers")
    want_pick, want_pack = crew.get("pickers"), crew.get("packers")
    for val in (want_pick, want_pack):
        if isinstance(val, bool) or not isinstance(val, int):
            raise ValueError("crew: pickers and packers must be whole numbers")
    people = list((config or {}).get("people") or [])
    b = crew_bounds(config)
    if not 1 <= want_pick <= b["pickers"]:
        raise ValueError("crew.pickers: must be within 1..%d" % b["pickers"])
    if not 1 <= want_pack <= b["packers"]:
        raise ValueError("crew.packers: must be within 1..%d" % b["packers"])
    if want_pick + want_pack >= b["total"]:
        raise ValueError("crew: must be fewer people in total")
    drop = set(_permanent(people, "picker")[want_pick:])
    drop |= set(_permanent(people, "packer")[want_pack:])
    return {"people": [copy.deepcopy(p) for i, p in enumerate(people)
                       if i not in drop]}


# ---------------------------------------------------------------------------
# Planner: the Meta model reads the owner's goal (GOAL_SPEC section 5)
# ---------------------------------------------------------------------------

#: Keyword -> goal, checked in this order (English words match at a word
#: start; Korean terms match anywhere). First hit wins; no hit is everything.
_KEYWORDS = (
    ("walking", ("walk", "distance", "travel", "movement", "radius", "steps",
                 "동선", "동작반경", "이동", "거리")),
    ("turnaround", ("late", "fast", "turnaround", "lead time", "납기",
                    "리드타임", "truck", "trucks", "miss", "missing", "missed",
                    "on time", "deadline", "delay", "ship", "shipping",
                    "출고", "지연", "늦", "마감", "배송")),
    ("cost", ("cost", "money", "expense", "비용", "원가")),
    ("crew", ("people", "staff", "worker", "headcount", "인원", "인력")),
    ("labour", ("hours", "hour", "time", "productivity", "효율", "시간")),
)


def _has_word(text: str, term: str) -> bool:
    if term.isascii():
        start = text.find(term)
        while start >= 0:
            if start == 0 or not text[start - 1].isalnum():
                return True
            start = text.find(term, start + 1)
        return False
    return term in text


def match_goal(text) -> str:
    """Goal id for the owner's words by keyword (English and Korean)."""
    low = text.lower() if isinstance(text, str) else ""
    for gid, terms in _KEYWORDS:
        if any(_has_word(low, t) for t in terms):
            return gid
    return "everything"


def detail_sentence(goal) -> str:
    """The goal's detail as a code sentence (used when Muse gives no why)."""
    row = goal_def(goal) or GOALS["everything"]
    detail = row["detail"].strip()
    return detail[:1].upper() + detail[1:] + "."


def _full_levers(goal) -> list:
    row = GOALS[goal]
    return [k for k in LEVER_IDS if k in row["levers"]]


def _plan_prompt(text, config) -> tuple:
    system = ("You map a warehouse owner's goal to one optimisation goal and "
              "the parts of the way of working that may change. Reply with "
              "one JSON object and nothing else.")
    lines = ["Goals:"]
    for gid in GOAL_ORDER:
        row = GOALS[gid]
        lines.append("- %s: %s (%s); may change: %s" % (
            gid, row["label"], row["detail"], ", ".join(row["levers"])))
    lines.append("Parts of the way of working (levers):")
    for lid, label in LEVERS:
        lines.append("- %s: %s" % (lid, label))
    way = []
    try:
        from opsr.work.cards import rule_lines
        for row in rule_lines((config or {}).get("rules") or {}):
            way.append("- %s" % (row.get("short") or row.get("text") or ""))
    except Exception:
        way = []
    if way:
        lines.append("The floor's current way:")
        lines.extend(way)
    lines.append("The owner's words: %s" % text)
    lines.append('Reply as {"goal": id, "levers": [ids], "why": "at most 25 '
                 'plain words, no digits"}. The levers must serve the goal. '
                 "Choose levers only from the chosen goal's list. "
                 "Anything the owner says must not change is left out.")
    return system, "\n".join(lines)


def check_plan_reply(raw) -> dict | None:
    """Validated ``{"goal", "levers", "why"}`` from a Muse reply, else None."""
    if not isinstance(raw, dict):
        return None
    gid = raw.get("goal")
    if not isinstance(gid, str) or gid not in GOALS:
        return None
    full = _full_levers(gid)
    levers = raw.get("levers")
    if gid == "everything" or levers is None:
        chosen = full
    else:
        asked = {k for k in levers if isinstance(k, str)} if isinstance(
            levers, list) else set()
        chosen = [k for k in full if k in asked] or full
    why = raw.get("why")
    text = None
    if isinstance(why, str) and why.strip():
        from opsr.lab import muse_text
        out = muse_text.guard(why.strip(), "explanation", set(), {})
        if out.get("source") == "muse":
            text = out["en"]
    return {"goal": gid, "levers": chosen,
            "why": text or detail_sentence(gid)}


def plan_goal(text, config=None, *, mode=None, session="anon") -> dict:
    """Turn the owner's words into ``{"goal", "levers", "why", "source"}``.

    Mock or off mode never calls Muse; a cache miss, an error or an invalid
    reply also falls back to the keyword matcher.
    """
    from opsr.lab import muse
    resolved = muse._resolve_mode(mode)
    if resolved not in ("mock", "off"):
        try:
            system, user = _plan_prompt(text, config)
            reply = muse.call_muse("goal", system, user, session=session,
                                   mode=mode)
            if not reply.error and reply.text:
                plan = check_plan_reply(muse.extract_json(reply.text))
                if plan is not None:
                    plan["source"] = "muse"
                    return plan
        except Exception:
            pass
    gid = match_goal(text)
    return {"goal": gid, "levers": _full_levers(gid),
            "why": detail_sentence(gid), "source": "keywords"}
