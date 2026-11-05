"""Muse improvement loop: gate, diagnosis, 3x4 ideas, screen, verify (4.15).

Muse proposes; the simulator decides. Never raises.
Standard library only; sibling modules are reached via improve_deps.
"""

from __future__ import annotations

import copy
import json
import math
import re
from types import SimpleNamespace

from opsr.lab import goals as _goals
from opsr.lab import improve_deps as _deps_mod

CREDITS = {
    "ABC class-based storage": "Petersen, Aase & Heiser 2004; Stroie 2014",
    "batching small orders": ("Bartholdi & Hackman; "
                              "De Koster, Van der Poort & Wolters 1999"),
    "largest-gap routing": "de Koster et al. 2007",
    "abc_slotting": "Petersen, Aase & Heiser 2004; Stroie 2014",
    "batch_small_orders": ("Bartholdi & Hackman; "
                           "De Koster, Van der Poort & Wolters 1999"),
    "largest_gap_route": "de Koster et al. 2007",
}

RULE_ORDER = ("storage", "cart", "walk", "zones", "release")

DEFAULT_ROUNDS = 3
MAX_ROUNDS = 20
ROUNDS_WORDS = "rounds: pick a whole number of rounds from 1 to 20"


def clean_rounds(value=None) -> int:
    """The number of rounds asked: a whole number 1..20 (3 when not given)."""
    if value is None:
        return DEFAULT_ROUNDS
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(ROUNDS_WORDS)
    if isinstance(value, float) and (value != value or not value.is_integer()):
        raise ValueError(ROUNDS_WORDS)
    n = int(value)
    if not 1 <= n <= MAX_ROUNDS:
        raise ValueError(ROUNDS_WORDS)
    return n


REASONS = {"invalid_patch": "invalid change",
           "forbidden_path": "not allowed",
           "too_many_changes": "too many changes",
           "duplicate": "already tested",
           "card_too_long": "rule too long",
           "off_goal": "not part of this goal"}


def late_margin(due) -> int:
    """Late-order margin: max(2, ceil(0.005 * due))."""
    try:
        n = float(due)
    except (TypeError, ValueError):
        n = 0.0
    if not math.isfinite(n) or n < 0:
        n = 0.0
    return max(2, int(math.ceil(0.005 * n)))


def _late_bucket(d_late, due) -> str:
    margin = late_margin(due)
    try:
        d = float(d_late)
    except (TypeError, ValueError):
        d = 0.0
    if d < -margin:
        return "fewer"
    if d > margin:
        return "more"
    return "equal"


def _run_mode(eff_mode: str | None) -> str:
    """The mode to record for a run. With no mode named, a run with a key set really went to Meta."""
    if eff_mode is None:
        from opsr.lab import muse as _muse
        if _muse._resolve_mode(None) == "live":
            return "live"
    return "mock" if eff_mode in (None, "mock") else eff_mode


def _code_text(raw: str, slots: dict | None = None) -> dict:
    slots = dict(slots or {})
    try:
        from opsr.lab import muse_text as _mt
        en = _mt.render(raw, slots)
    except Exception:
        en = raw
        for key, slot in slots.items():
            val = slot.get("v") if isinstance(slot, dict) else slot
            if isinstance(val, (list, tuple)) and len(val) == 2:
                rep = "%s-%s" % (val[0], val[1])
            else:
                rep = str(val)
            en = en.replace("{%s}" % key, rep)
    return {"en": en, "source": "code", "raw": raw}


def _muse_text(raw: str, slots: dict | None = None) -> dict:
    slots = dict(slots or {})
    try:
        from opsr.lab import muse_text as _mt
        return _mt.guard(raw or "", "explanation", set(slots), slots)
    except Exception:
        return {"en": raw or "The crew keeps orders moving across the floor.",
                "source": "muse", "raw": raw or ""}


def _fallback_explanation(changed: list, norm_patch: dict) -> dict:
    """Code sentence for the idea's changed rules (no numbers)."""
    sents: list[str] = []
    rules_patch = ((norm_patch or {}).get("rules") or {}) if isinstance(norm_patch, dict) else {}
    if "storage" in (changed or []):
        sents.append("Best-sellers sit nearest packing, so most trips stay short.")
    if "cart" in (changed or []):
        sents.append("One trip picks several orders, so pickers share the walk.")
    if "walk" in (changed or []):
        sents.append("Each trip follows a set path through the aisles, so pickers backtrack less.")
    if "zones" in (changed or []):
        sents.append("Each picker keeps to one part of the floor, and orders meet at packing.")
    if "release" in (changed or []):
        sents.append("Orders are released in time for their truck.")
    try:
        if isinstance(norm_patch, dict) and "carriers" in norm_patch and "release" not in (changed or []):
            sents.append("Orders are released in time for their truck.")
    except Exception:
        pass
    if isinstance(norm_patch, dict) and "people" in norm_patch:
        sents.append("A smaller crew covers the same work.")
    if not sents:
        return {"en": "The crew keeps orders moving across the floor.",
                "source": "template", "raw": ""}
    return {"en": " ".join(sents[:2]), "source": "template", "raw": ""}


def _vocab_practice(rule: str, method: str) -> str:
    try:
        from opsr.work.rules import VOCAB as _V
        return str(_V[rule]["methods"][method].get("practice", "") or "")
    except Exception:
        return ""


def _short_line(rule: str, method: str, params: dict) -> str:
    try:
        from opsr.work.rules import VOCAB as _V
        tpl = str(_V[rule]["methods"][method].get("short", ""))
        try:
            return tpl.format(**(params or {}))
        except (KeyError, IndexError):
            return tpl
    except Exception:
        return "%s %s" % (rule, method)


def derive_practice(base_rules: dict, patch: dict) -> dict:
    """Practice names and credit derived in code from the patch."""
    base = base_rules if isinstance(base_rules, dict) else {}
    rules_patch = (patch or {}).get("rules", {}) if isinstance(patch, dict) else {}
    practices: list[str] = []
    for rule in RULE_ORDER:
        if not isinstance(rules_patch, dict) or rule not in rules_patch:
            continue
        node = rules_patch[rule]
        if not isinstance(node, dict) or "method" not in node:
            continue
        try:
            if base.get(rule, {}).get("method") == node.get("method") and \
                    base.get(rule, {}).get("params", {}) == node.get("params", {}):
                continue
        except AttributeError:
            pass
        prac = _vocab_practice(rule, str(node.get("method")))
        if prac:
            practices.append(prac)
    pickup = False
    try:
        if isinstance(patch, dict) and "carriers" in patch:
            pickup = True
    except Exception:
        pickup = False
    if pickup:
        practices.append("later pickup")
    if isinstance(patch, dict) and "people" in patch:
        practices.append("smaller crew")
    seen: list[str] = []
    for prac in practices:
        if prac not in seen:
            seen.append(prac)
    if not seen:
        return {"practice": "", "practice_name": {"en": "", "source": "code",
                                                   "raw": ""}, "credit": None}
    name = " + ".join(seen)
    credit = CREDITS.get(seen[0]) if len(seen) == 1 else None
    return {"practice": name,
            "practice_name": _code_text("{p}", {"p": {"v": name,
                                                     "unit": "text"}})
            if False else {"en": name, "source": "code", "raw": name},
            "credit": credit}


def _patched_rules(base_rules: dict, patch: dict):
    merged = copy.deepcopy(base_rules) if isinstance(base_rules, dict) else {}
    rules_patch = (patch or {}).get("rules", {}) if isinstance(patch, dict) else {}
    if isinstance(rules_patch, dict):
        for rule, node in rules_patch.items():
            merged[rule] = copy.deepcopy(node)
    return merged


def _clock_min(value) -> int | None:
    if not isinstance(value, str) or ":" not in value:
        return None
    try:
        head, tail = value.split(":", 1)
        return int(head) * 60 + int(tail)
    except ValueError:
        return None


def _validate_idea(patch_raw, *, base_rules, base_hash, textbook_hash,
                   seen_hashes, config, deps, goal="everything",
                   levers=None) -> tuple:
    if not isinstance(patch_raw, dict):
        return ("invalid", "invalid_patch", {}, [])
    scoped = goal != "everything"
    allowed = set(levers or ()) if scoped else set()
    allowed_top = {"rules", "carriers"} | ({"crew"} if scoped else set())
    for key in patch_raw:
        if key not in allowed_top:
            return ("invalid", "forbidden_path", {}, [])
    if scoped and "crew" in patch_raw and "crew" not in allowed:
        return ("invalid", "off_goal", {}, [])
    rules_patch = patch_raw.get("rules", {})
    if "rules" in patch_raw and not isinstance(rules_patch, dict):
        return ("invalid", "invalid_patch", {}, [])
    for rule, node in (rules_patch or {}).items():
        if rule not in RULE_ORDER:
            return ("invalid", "forbidden_path", {}, [])
        if not isinstance(node, dict) or "method" not in node:
            return ("invalid", "invalid_patch", {}, [])
        if rule == "walk" and node.get("method") == "return":
            return ("invalid", "forbidden_path", {}, [])
    n_pickup = 0
    if "carriers" in patch_raw:
        new_cars = patch_raw.get("carriers")
        base_cars = (config or {}).get("carriers", []) if isinstance(config, dict) else []
        if not isinstance(new_cars, list) or not isinstance(base_cars, list):
            return ("invalid", "invalid_patch", {}, [])
        if len(new_cars) != len(base_cars):
            return ("invalid", "forbidden_path", {}, [])
        for idx, (before, after) in enumerate(zip(base_cars, new_cars)):
            before = before if isinstance(before, dict) else {}
            after = after if isinstance(after, dict) else {}
            for key in set(before) | set(after):
                if key != "pickup" and after.get(key) != before.get(key):
                    return ("invalid", "forbidden_path", {}, [])
            if after.get("pickup") != before.get("pickup"):
                n_pickup += 1
                old_min = _clock_min(before.get("pickup", ""))
                new_min = _clock_min(after.get("pickup", ""))
                if old_min is None or new_min is None:
                    return ("invalid", "invalid_patch", {}, [])
                if (new_min - old_min) not in (30, 60):
                    return ("invalid", "forbidden_path", {}, [])
    crew_people = None
    if "crew" in patch_raw:
        try:
            crew_people = _goals.crew_patch(config, patch_raw["crew"])["people"]
        except Exception:
            return ("invalid", "invalid_patch", {}, [])
    new_rules = _patched_rules(base_rules, patch_raw)
    try:
        from opsr.work.rules import changed_rules as _cr
        changed = _cr(base_rules, new_rules)
    except Exception:
        changed = [r for r in RULE_ORDER
                   if (rules_patch or {}).get(r) is not None]
    if scoped and (any(r not in allowed for r in changed)
                   or (n_pickup and "pickup" not in allowed)):
        return ("invalid", "off_goal", {}, changed)
    n_changes = len(changed) + (1 if crew_people is not None else 0)
    if n_changes > 4 or n_pickup > 1:
        return ("invalid", "too_many_changes", {}, changed)
    try:
        from opsr.work.rules import validate_rules as _vr
        full = {"schema": "floorlab-rules-1"}
        for rule in RULE_ORDER:
            node = new_rules.get(rule, {})
            if not isinstance(node, dict):
                return ("invalid", "invalid_patch", {}, changed)
            full[rule] = {"method": node.get("method"),
                          "params": node.get("params", {}),
                          "from": node.get("from", "muse"),
                          "confirmed": bool(node.get("confirmed", False))}
        floor = config
        if crew_people is not None:
            floor = dict(config)
            floor["people"] = crew_people
        _vr(full, floor=floor, proposal=True)
    except Exception:
        # Distinguish unknown method (invalid) from return (already handled).
        return ("invalid", "invalid_patch", {}, changed)
    norm_rules = {}
    for rule in RULE_ORDER:
        if rule in (rules_patch or {}):
            node = new_rules[rule]
            norm_rules[rule] = {"method": node.get("method"),
                               "params": node.get("params", {}),
                               "from": "muse", "confirmed": False}
    norm_patch = {"rules": norm_rules}
    if n_pickup:
        # only a carriers list with a real pickup-time change is kept
        norm_patch["carriers"] = copy.deepcopy(patch_raw["carriers"])
    if crew_people is not None:
        norm_patch["people"] = crew_people
    for rule in changed:
        try:
            node = norm_rules.get(rule, {})
            line = _short_line(rule, node.get("method"), node.get("params", {}))
        except Exception:
            line = rule
        if len(line) > 72:
            return ("invalid", "card_too_long", norm_patch, changed)
    try:
        patched_cfg = deps.apply_patch(config, norm_patch)
        digest = deps.model_hash(patched_cfg)
    except Exception:
        if crew_people is not None:
            return ("invalid", "invalid_patch", norm_patch, changed)
        digest = None
    if digest is not None and digest in ({base_hash, textbook_hash} | set(seen_hashes)):
        return ("invalid", "duplicate", norm_patch, changed)
    return ("ok", "", norm_patch, changed)


def _diagnose(stats: dict) -> tuple:
    stats = dict(stats or {})
    top20 = float(stats.get("top20_share", 0.0) or 0.0)
    top10 = float(stats.get("top10_share", 0.0) or 0.0)
    small = float(stats.get("small_share", 0.0) or 0.0)
    picks = float(stats.get("picks_per_aisle", 99.0) or 0.0)
    late = stats.get("late_orders", 0) or 0
    try:
        late_n = int(late)
    except (TypeError, ValueError):
        late_n = 0
    imb = float(stats.get("zone_imbalance", 1.0) or 1.0)
    km = float(stats.get("walking_km", 0.0) or 0.0)
    share = float(stats.get("walking_share", 0.0) or 0.0)
    metrics = {"top10_share": top10, "top20_share": top20,
               "median_lines": stats.get("median_lines", 0),
               "small_share": small, "picks_per_aisle": picks,
               "wait_share": stats.get("wait_share", 0.0),
               "zone_imbalance": imb, "walking_share": share,
               "late_orders": late_n, "walking_km": km}
    levers = []
    if top20 >= 0.5:
        levers.append({"lever": "abc or top_n",
                       "holds": True,
                       "text": _code_text(
                           "A few items drive most picks; slotting can cut walking.",
                           {})})
    if small >= 0.2:
        levers.append({"lever": "small_only",
                       "holds": True,
                       "text": _code_text(
                           "Small orders can share a cart on one trip.", {})})
    if picks < 4:
        levers.append({"lever": "largest_gap",
                       "holds": True,
                       "text": _code_text(
                           "Trips visit many aisles for few picks; routing can help.",
                           {})})
    if late_n > 0:
        levers.append({"lever": "by_truck",
                       "holds": True,
                       "text": _code_text(
                           "Late orders cluster before trucks; release order can help.",
                           {})})
    if imb > 1.3:
        levers.append({"lever": "zones changes",
                       "holds": True,
                       "text": _code_text(
                           "Zones differ in hours; splitting the floor can balance them.",
                           {})})
    raws = ["Your pickers walk {km} a day; walking is {share} of their time."]
    slots = {"km": {"v": round(float(km), 1), "unit": "km"},
             "share": {"v": float(share), "unit": "pct"}}
    text = _code_text(raws[0], slots)
    return metrics, levers, text


def _vocab_block(rules=RULE_ORDER) -> str:
    """Proposable rule methods with params and practice names, from VOCAB."""
    try:
        from opsr.work.rules import VOCAB as _V
    except Exception:
        return ""
    lines = []
    for rule in rules:
        try:
            methods = _V[rule]["methods"]
        except (KeyError, TypeError, AttributeError):
            continue
        if not isinstance(methods, dict):
            continue
        for method, spec in methods.items():
            if not isinstance(spec, dict) or not spec.get("proposable", False):
                continue
            params = spec.get("params", {}) or {}
            bits = []
            for pname, pspec in params.items():
                if not isinstance(pspec, dict):
                    continue
                ptype = pspec.get("type")
                default = pspec.get("default")
                if ptype == "int":
                    bits.append("%s: int %s..%s, default %s" % (
                        pname, pspec.get("min"), pspec.get("max"), default))
                elif ptype == "choice":
                    bits.append("%s: one of %s, default %s" % (
                        pname, pspec.get("choices"), default))
                else:
                    bits.append("%s: %s" % (pname, ptype))
            practice = spec.get("practice", "") or ""
            lines.append("- %s.%s(%s)%s" % (
                rule, method, "; ".join(bits),
                " -- %s" % practice if practice else ""))
    return "\n".join(lines)


def _tested_line(idea: dict) -> str:
    """One 'Label: rule=method(params)' line for the already-tested list."""
    label = str(idea.get("muse_label") or idea.get("lever") or "idea").strip() or "idea"
    patch = idea.get("patch") if isinstance(idea.get("patch"), dict) else {}
    bits = []
    rules_patch = patch.get("rules") if isinstance(patch.get("rules"), dict) else {}
    for rule in RULE_ORDER:
        node = rules_patch.get(rule)
        if not isinstance(node, dict):
            continue
        params = node.get("params") if isinstance(node.get("params"), dict) else {}
        extra = ",".join("%s=%s" % (k, json.dumps(params[k], sort_keys=True))
                         for k in sorted(params))
        bits.append("%s=%s%s" % (rule, node.get("method"),
                                 "(%s)" % extra if extra else ""))
    if isinstance(patch.get("carriers"), list):
        pickups = [str(c.get("pickup")) for c in patch["carriers"]
                   if isinstance(c, dict) and c.get("pickup")]
        if pickups:
            bits.append("pickup=%s" % "/".join(pickups))
    if isinstance(patch.get("people"), list):
        kept = [p for p in patch["people"]
                if isinstance(p, dict) and p.get("only_on") is None]
        bits.append("crew=%d pickers + %d packers" % (
            sum(1 for p in kept if p.get("role") == "picker"),
            sum(1 for p in kept if p.get("role") == "packer")))
    return "%s: %s" % (label, "; ".join(bits) if bits else "no usable settings")


def _scope_of(goal, levers):
    """(goal row, allowed lever ids) when the prompt is scoped, else None."""
    row = _goals.goal_def(goal)
    if row is None:
        return None
    allowed = tuple(levers) if levers is not None else tuple(
        k for k in _goals.LEVER_IDS if k in row["levers"])
    if goal == "everything" and allowed == tuple(
            k for k in _goals.LEVER_IDS if k in row["levers"]):
        return None
    return row, allowed


_RECENT_ROUNDS = 2      # rounds shown in full; older ones are summarised
_SUMMARY_ROWS = 5       # older rounds kept as their own line


def _round_of(item, default: int) -> int:
    try:
        return int(item.get("round", default))
    except (TypeError, ValueError, AttributeError):
        return default


def _group_line(label: str, items: list) -> str:
    """One line for the earlier ideas of one round (or a run of rounds)."""
    won = [i for i in items if i.get("screened") == "screened in"]
    levers = sorted({str(i.get("lever")) for i in items if i.get("lever")})
    tail = "levers tried: %s." % (", ".join(levers) if levers else "none")
    if not won:
        return "%s: none of %d ideas won on the trial days; %s" % (
            label, len(items), tail)

    def _saving(item):
        try:
            return float((item.get("train") or {}).get("d_ph_pct", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0
    best = min(won, key=_saving)
    train = best.get("train", {})
    return ("%s: %d of %d ideas won on the trial days; best was lever %s "
            "patch %s (wins %s/%s, picker-hours %s, late change %s); %s" % (
                label, len(won), len(items), best.get("lever"),
                json.dumps(best.get("patch", {}), sort_keys=True),
                train.get("wins"), train.get("n"), train.get("d_ph_pct"),
                train.get("d_late"), tail))


def _older_rounds_lines(older: list) -> list:
    """Short lines for rounds older than the ones shown in full."""
    by_round: dict = {}
    for item in older:
        by_round.setdefault(_round_of(item, 0), []).append(item)
    rounds_seen = sorted(by_round)
    lines = ["Earlier rounds, summarised (the same rule settings still "
             "count as a repeat):"]
    merged = rounds_seen[:-_SUMMARY_ROWS] if len(rounds_seen) > _SUMMARY_ROWS         else []
    if merged:
        items = [i for r in merged for i in by_round[r]]
        lines.append(_group_line("Rounds %d-%d" % (merged[0], merged[-1]),
                                 items))
    for r in rounds_seen[len(merged):]:
        lines.append(_group_line("Round %d" % r, by_round[r]))
    return lines


def _prompt_for(round_no: int, diagnosis_text: dict, base_rules: dict,
                history: list, config: dict | None = None,
                tested: list | None = None, goal: str = "everything",
                levers=None, n_rounds: int = DEFAULT_ROUNDS) -> tuple:
    scope = _scope_of(goal, levers)
    allowed = scope[1] if scope else None
    can_crew = bool(scope and "crew" in allowed)
    can_pickup = scope is None or "pickup" in allowed
    rule_levers = RULE_ORDER if scope is None else tuple(
        r for r in RULE_ORDER if r in allowed)
    held = ["whole rule objects"]
    if can_pickup:
        held.append("carrier pickups")
    if can_crew:
        held.append("crew sizes")
    system = ("You propose warehouse changes as JSON. "
              "Reply with an object holding an ideas list of four items, "
              "each with lever, label, patch and explanation. "
              "Patches hold %s only." % (
                  " and ".join([", ".join(held[:-1]), held[-1]])
                  if len(held) > 2 else " and ".join(held)))
    shape = ("Patch shape: {\"rules\": {\"<rule>\": {\"method\": \"<method>\", "
             "\"params\": {...}}}} with whole rule objects only, "
             "at most 4 rule objects per idea")
    if can_pickup:
        shape += ("; a pickup change is "
                  "{\"carriers\": [the same carrier list with one \"pickup\" "
                  "30 or 60 min later]} with at most one pickup change per idea.")
    else:
        shape += "."
    parts = ["Current rules: %s" % json.dumps(base_rules, sort_keys=True),
             "Diagnosis: %s" % diagnosis_text.get("en", "")]
    if scope:
        parts.append("Goal: %s (%s). Change only: %s. Keep everything else "
                     "exactly as it is." % (
                         scope[0]["label"], scope[0]["detail"],
                         ", ".join(_goals.lever_labels(allowed))))
    parts += ["Proposable methods (rule.method(params), practice name):",
              _vocab_block(rule_levers),
              ("Write each explanation in at most 25 plain words with no digits, "
               "no number words and no % or $ signs; "
               "the simulator writes every number."),
              shape,
              ("Reply with one JSON object {\"ideas\": [...]} and nothing else: "
               "no code fence, no text before or after."),
              "Never repeat an earlier idea's patch."]
    if can_crew:
        parts.append("A crew change is {\"crew\": {\"pickers\": P, \"packers\": K}} "
                     "next to \"rules\" in the patch: pickers 1..P, packers 1..K, "
                     "fewer people in total.")
        parts.append("A crew change counts as one of the four changes, so an idea "
                     "with a crew change holds at most three rule objects.")
        _b = _goals.crew_bounds(config)
        if _b["pickers"] and _b["packers"]:
            parts.append("Floor limits: crew at most %d pickers and %d packers "
                         "(permanent people)." % (_b["pickers"], _b["packers"]))
        parts.append("Fewer people alone makes orders late; put a crew change "
                     "in the same idea as a rule change that frees time.")
        parts.append("Zones k must stay at most the number of pickers after "
                     "the crew change.")
        if goal == "cost":
            parts.append("On days without overtime or late orders only a "
                         "smaller crew lowers cost per order.")
    if n_rounds >= 2 and round_no == n_rounds:
        parts.append("Combine screened-in levers into single ideas "
                     "with up to four rule objects per idea.")
    try:
        from opsr.work.rules import _order_slots as _slots_of
        _slots = _slots_of(config if isinstance(config, dict) else {})
    except Exception:
        _slots = None
        try:
            _carts = (config or {}).get("carts") or {}
            _slots = _carts.get("order_slots") if isinstance(_carts, dict) else None
        except Exception:
            _slots = None
    if isinstance(_slots, int) and _slots >= 1:
        parts.append("Floor limits: cart batch size k at most %d (the carts' order slots)." % int(_slots))
    try:
        from opsr.work.rules import _pickers as _pickers_of
        _n_pick = _pickers_of(config if isinstance(config, dict) else {})
    except Exception:
        _n_pick = None
    if _n_pick is None:
        try:
            _n_pick = sum(1 for p in ((config or {}).get("people") or [])
                          if isinstance(p, dict) and p.get("role") == "picker")
        except Exception:
            _n_pick = None
    if isinstance(_n_pick, int) and _n_pick >= 1:
        parts.append("Floor limits: zones k at most %d (the number of pickers)." % int(_n_pick))
    try:
        from opsr.work.rules import _catalog_families as _fams_of
        _fams = _fams_of(config if isinstance(config, dict) else {})
    except Exception:
        _fams = None
    if isinstance(_fams, list) and len(_fams) < 3:
        parts.append("Floor limits: do not propose storage by_category (fewer than 3 families).")
    recent_from = round_no - _RECENT_ROUNDS
    older = [i for i in history if _round_of(i, recent_from) < recent_from]
    if older:
        parts += _older_rounds_lines(older)
    for item in history:
        if _round_of(item, recent_from) < recent_from:
            continue
        train = item.get("train", {})
        line = ("Earlier idea lever %s patch %s: %s, wins %s/%s, "
                "picker-hours %s, late change %s, p90 change %s" % (
                    item.get("lever"), json.dumps(item.get("patch", {}),
                                                  sort_keys=True),
                    item.get("screened", "screened out"),
                    train.get("wins"), train.get("n"),
                    train.get("d_ph_pct"), train.get("d_late"),
                    train.get("d_p90")))
        if goal != "everything":
            line += ", goal change %s" % (train.get("d_metric", 0.0),)
        parts.append(line + ".")
    if round_no >= 2 and tested:
        parts.append("Already tested, do not propose these again "
                     "(the same rule settings count as a repeat):")
        for earlier in tested:
            if _round_of(earlier, recent_from) < recent_from:
                continue
            if earlier.get("status") == "invalid":
                outcome = "not valid"
            elif earlier.get("_screened_in"):
                outcome = "won on the trial days"
            else:
                outcome = "lost on the trial days"
            parts.append("- %s (%s)" % (_tested_line(earlier), outcome))
        parts.append("Propose four new ideas: change a setting of an idea that "
                     "won on the trial days (for example a different batch size "
                     "or ABC split), or combine levers that won.")
    user = "\n".join(parts)
    return system, user


_SCAN_BUDGET = 1000000


def _balanced_block(text: str, start: int, budget=None) -> str | None:
    """Balanced {...} or [...] block starting at ``start`` (None if none).

    ``budget`` is an optional one-item list of characters the caller may still
    scan; it runs down as characters are read and the scan gives up at zero.
    """
    if start < 0 or start >= len(text) or text[start] not in ("{", "["):
        return None
    pairs = {"{": "}", "[": "]"}
    stack: list[str] = []
    in_str = False
    esc = False
    quote = ""
    for pos in range(start, len(text)):
        if budget is not None:
            budget[0] -= 1
            if budget[0] < 0:
                return None
        ch = text[pos]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                in_str = False
            continue
        if ch in ("\"", "'"):
            in_str = True
            quote = ch
        elif ch in pairs:
            stack.append(pairs[ch])
        elif ch in ("}", "]"):
            if not stack or stack[-1] != ch:
                return None
            stack.pop()
            if not stack:
                return text[start:pos + 1]
    return None


def _ideas_of(obj) -> list | None:
    """The ideas list of a parsed reply: a non-empty list of dicts, else None."""
    items = obj.get("ideas") if isinstance(obj, dict) else obj
    if isinstance(items, list) and items and all(isinstance(i, dict) for i in items):
        return items
    return None


def _empty_ideas(obj) -> bool:
    """True for a reply that is validly an empty ideas list."""
    return isinstance(obj, dict) and obj.get("ideas") == []


def _ideas_like(items) -> bool:
    """True when every item looks like an idea (has a patch or a lever)."""
    return all("patch" in i or "lever" in i for i in items)


def _fence_inside(raw: str) -> str | None:
    """Inside of the one code fence that wraps the whole reply (else None).

    Only a language tag on the opening fence line is dropped; a ``{`` or ``[``
    line is JSON and stays.
    """
    if len(raw) < 6 or not raw.startswith("```") or not raw.endswith("```"):
        return None
    inner = raw[3:-3]
    first, newline, rest = inner.partition("\n")
    if newline and re.fullmatch(r"[ \t]*[A-Za-z][\w.+-]*[ \t]*\r?", first):
        inner = rest
    else:
        tag = re.match(r"[ \t]*[A-Za-z][\w.+-]*(?=[ \t{\[])", inner)
        if tag:
            inner = inner[tag.end():]
    return inner.strip()


def _region(text: str) -> str:
    """The text from its first { or [ to its last } or ] ("" if none)."""
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    end = max(text.rfind("}"), text.rfind("]"))
    if not starts or end < min(starts):
        return ""
    return text[min(starts):end + 1]


def _next_open(text: str, start: int) -> int:
    """Index of the next { or [ at or after ``start`` (-1 if none)."""
    found = [i for i in (text.find("{", start), text.find("[", start)) if i >= 0]
    return min(found) if found else -1


def _reply_result(obj) -> tuple:
    """(ideas, status) of a reply that is valid JSON as a whole.

    ``{"ideas": [...]}`` (also empty) and a non-empty bare list of dicts are
    clean, a bare ``[]`` is clean with no ideas; any other JSON is unreadable
    (the ideas of other keys are never taken).
    """
    if isinstance(obj, dict):
        items = obj.get("ideas")
        if isinstance(items, list) and all(isinstance(i, dict) for i in items):
            return items, "clean"
        return [], "unreadable"
    if isinstance(obj, list):
        if not obj:
            return [], "clean"
        if all(isinstance(i, dict) for i in obj):
            return obj, "clean"
    return [], "unreadable"


def _whole_result(text: str):
    """(ideas, status) when the whole text, its wrapping fence or its {..}/[..]
    region is JSON (the first of these that is), else None."""
    raw = text.strip()
    tried = []
    for cand in (raw, _fence_inside(raw), _region(raw)):
        if not cand or cand in tried:
            continue
        tried.append(cand)
        try:
            obj = json.loads(cand)
        except (TypeError, ValueError, RecursionError):
            continue
        return _reply_result(obj)
    return None


def _clean_ideas(text: str, budget=None):
    """(ideas, saw_empty) from the balanced blocks of the text that are valid JSON.

    The last block holding ideas wins (a later document is the one the writer
    meant); ``saw_empty`` is True when a block was validly ``{"ideas": []}``.
    """
    docs, _loose, saw_empty = _salvage_parts(text.strip(), budget)
    return (docs[-1][2] if docs else None), saw_empty


def _closer_positions(text: str, limit: int) -> list:
    """Indexes of } or ] before ``limit`` that sit outside JSON strings."""
    out = []
    in_str = False
    esc = False
    for pos in range(min(limit, len(text))):
        ch = text[pos]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == "\"":
                in_str = False
        elif ch == "\"":
            in_str = True
        elif ch in ("}", "]"):
            out.append(pos)
    return out


_IDEA_KEYS = frozenset(("lever", "label", "patch", "explanation", "crew"))
_PATCH_KEYS = frozenset(("rules", "carriers", "crew") + RULE_ORDER)
_NODE_KEYS = frozenset(("method", "params", "from", "confirmed"))


def _counting_pairs(sink):
    """object_pairs_hook that keeps the last value of a repeated key (as the
    default does) and adds each repeat to ``sink[0]``."""
    def hook(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                sink[0] += 1
            out[key] = value
        return out
    return hook


def _load_counting(text: str):
    """(obj, repeated keys) of JSON text; (None, 0) when it is not JSON."""
    sink = [0]
    try:
        return json.loads(text, object_pairs_hook=_counting_pairs(sink)), sink[0]
    except (TypeError, ValueError, RecursionError):
        return None, 0


_CREW_KEYS = frozenset(("pickers", "packers"))
_MISPLACED = (_PATCH_KEYS | _NODE_KEYS | _CREW_KEYS) - _IDEA_KEYS
# every key some level of an idea reads; one of these at a level that does not
# read it has moved (a stray bracket), any other odd key is just an extra
_VOCAB = _PATCH_KEYS | _NODE_KEYS | _CREW_KEYS


def _odd(key, moved) -> bool:
    return not moved or key in _VOCAB


def _node_anomalies(node, moved=False) -> int:
    """Keys of a rule node that the validator never reads (or a non-node)."""
    if not isinstance(node, dict):
        return 1
    return sum(1 for key in node if key not in _NODE_KEYS and _odd(key, moved))


def _patch_anomalies(patch, moved=False) -> int:
    """Keys of a patch, its rules and their nodes that nothing reads.

    With ``moved`` only a key some level reads (a rule, a method, params,
    crew ...) sitting at a level that does not read it counts.
    """
    if not isinstance(patch, dict):
        return 1
    count = sum(1 for key in patch
                if key not in _PATCH_KEYS and _odd(key, moved))
    if isinstance(patch.get("crew"), dict):
        count += sum(1 for key in patch["crew"]
                     if key not in _CREW_KEYS and _odd(key, moved))
    flat = [rule for rule in RULE_ORDER if rule in patch]
    if flat and set(patch) - set(RULE_ORDER):
        # rule nodes straight under "patch" are only read when nothing else is
        count += len(flat)
    else:
        count += sum(_node_anomalies(patch[rule], moved) for rule in flat)
    if "rules" in patch:
        rules = patch["rules"]
        if not isinstance(rules, dict):
            count += 1
        else:
            count += sum(1 for key in rules
                         if key not in RULE_ORDER and _odd(key, moved))
            count += sum(_node_anomalies(node, moved)
                         for key, node in rules.items() if key in RULE_ORDER)
    return count


def _idea_anomalies(idea, strict=True, moved=False) -> int:
    """Anomalies of one idea: odd keys on the idea, its patch and rule nodes.

    With ``strict`` False only a key that belongs a level down (a rule, a
    method, params ...) counts on the idea itself; an unknown extra key is
    harmless there, while a moved-up rule node shows a stray bracket. With
    ``moved`` only keys that are at a level that does not read them count.
    """
    count = sum(1 for key in idea if key not in _IDEA_KEYS
                and (strict or key in _MISPLACED) and _odd(key, moved))
    if "patch" in idea:
        count += _patch_anomalies(idea["patch"], moved)
    return count


def _anomalies(items) -> int:
    return sum(_idea_anomalies(idea) for idea in items)


def _patch_ok(patch) -> bool:
    return _patch_anomalies(patch) == 0


def _ideas_well_formed(items) -> bool:
    return _anomalies(items) == 0


_REPAIR_STARTS = 4
_MAX_DELETIONS = 8
_CLOSERS_PER_STEP = 13
_REPAIR_TRIALS = 600
_REPAIR_DEEP = 6000
_REPAIR_CHARS = 12000000
_BARE_LIST = re.compile(r'\[\s*\{\s*"(?:lever|label)"')


def _repair_starts(text: str) -> list:
    """Where a repair may start: the first opener, each list (up to the cap)
    whose first item opens with {"lever" or {"label" and is not the value of a
    key, then each {"ideas": opener."""
    first = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not first:
        return []
    starts = [min(first)]
    for bare in _BARE_LIST.finditer(text):
        if len(starts) >= _REPAIR_STARTS:
            break
        # a list that is the value of a key belongs to the object holding it
        if re.search(r'"\s*:\s*$', text[max(0, bare.start() - 40):bare.start()]):
            continue
        if bare.start() not in starts:
            starts.append(bare.start())
    for match in re.finditer(r'\{\s*"ideas"\s*:', text):
        if len(starts) >= _REPAIR_STARTS:
            break
        if match.start() not in starts:
            starts.append(match.start())
    return sorted(starts)


def _decode_prefix(body: str, hook=None):
    """(obj, end) of the JSON value at the start of ``body``; the rest is text
    after the reply (prose, a closing fence) unless it starts with a closer."""
    obj, end = json.JSONDecoder(object_pairs_hook=hook).raw_decode(body)
    if body[end:].lstrip()[:1] in ("}", "]", ",", ":"):
        raise json.JSONDecodeError("Extra data", body, end)
    return obj, end


def _nearest_closers(body: str, closers: list, limit: int, gone) -> list:
    """Closers at or before ``limit`` that are still there, nearest first, one
    per run of the same closer (deleting any of them gives the same text)."""
    from bisect import bisect_right
    out = []
    hi = bisect_right(closers, limit)
    for idx in range(hi - 1, -1, -1):
        at = closers[idx]
        if at in gone:
            continue
        nxt = at + 1
        if (nxt <= limit and nxt not in gone and body[nxt:nxt + 1] == body[at]
                and idx + 1 < len(closers) and closers[idx + 1] == nxt):
            continue
        out.append(at)
        if len(out) >= _CLOSERS_PER_STEP:
            break
    return out


def _repair_search(body: str, err: int, left: list, info=None):
    """Best (key, ideas) over the ways to delete stray closers from ``body``.

    ``err`` is where the parse of ``body`` fails; ``left`` is the shared
    [trials, characters] budget. Each step deletes one closer at or before
    the current error position (nearest first); a deletion that moves the
    error past that position is followed up, one that finishes the parse is
    scored: fewest anomalies, then the fewest keys moved to a level that does
    not read them (an odd key the original had is not a moved one), then most
    ideas, then the nearest deletions (no preference for where a crew sits).
    ``info``, when given, receives "end" (where the best parse ends in
    ``body``) and, when no finished parse holds ideas, "other" (where the
    nearest finished JSON ends) and "empty" (True if it is an empty ideas list).
    """
    closers = _closer_positions(body, len(body))
    seen = set()
    best = [None]

    def cut(gone):
        text = body
        for at in reversed(gone):
            text = text[:at] + text[at + 1:]
        return text

    def source_end(now, end):
        for at in now:
            if at <= end:
                end += 1
        return end

    def walk(gone, pos, ranks):
        if len(gone) >= _MAX_DELETIONS:
            return
        for rank, at in enumerate(_nearest_closers(body, closers, pos, gone)):
            if left[0] <= 0 or left[1] <= 0:
                return
            now = tuple(sorted(gone + (at,)))
            if now in seen:
                continue
            seen.add(now)
            text = cut(now)
            left[0] -= 1
            left[1] -= len(text)
            try:
                _decode_prefix(text)
            except json.JSONDecodeError as exc:
                where = exc.pos
                for old in now:
                    if old <= where:
                        where += 1
                if where > pos:
                    walk(now, where, ranks + (rank,))
                continue
            except (ValueError, RecursionError):
                continue
            sink = [0]
            try:
                obj, end = _decode_prefix(text, _counting_pairs(sink))
            except (ValueError, RecursionError):
                continue
            found = _ideas_of(obj)
            if found is None:
                if (info is not None and "other" not in info
                        and isinstance(obj, (dict, list))):
                    info["other"] = source_end(now, end)
                    info["empty"] = _empty_ideas(obj)
                continue
            key = (_anomalies(found) + sink[0],
                   sum(_idea_anomalies(i, moved=True) for i in found),
                   -len(found), ranks + (rank,))
            if best[0] is None or key < best[0][0]:
                best[0] = (key, found)
                if info is not None:
                    info["end"] = source_end(now, end)

    walk((), err, ())
    return best[0]


def _repair_docs(text: str) -> list:
    """The documents that repair finds, in text order.

    One dict per start (see ``_repair_starts``) whose text is not JSON yet but
    becomes JSON after deleting up to 8 stray closing brackets: "start"/"end"
    (where the document sits in the stripped text), "ideas" (None when the
    repaired JSON holds no ideas list, [] when it is an empty one),
    "anomalies" (keys nothing reads, repeated keys) and "moved" (keys at a
    level that does not read them). Each deletion is one of the closers at or
    before the parse error (13 at most, nearest first); when it lets the
    parse get further the next stray is looked for the same way. Parses that
    finish are judged against each other: fewest anomalies, then the fewest
    moved keys, then most ideas, then the nearest deletions. A search that runs out of its first 600
    trials with anomalies left is run again with 6000.
    """
    raw = text.strip()
    chars = [_REPAIR_CHARS]
    docs = []
    for start in _repair_starts(raw):
        if any(doc["start"] <= start < doc["end"] for doc in docs):
            continue
        body = raw[start:]
        try:
            _decode_prefix(body)
            continue
        except json.JSONDecodeError as err:
            pos = err.pos
        except (ValueError, RecursionError):
            continue
        if chars[0] <= 0:
            break
        best = None
        info = {}
        for trials in (_REPAIR_TRIALS, _REPAIR_DEEP):
            left = [trials, chars[0]]
            info = {}
            best = _repair_search(body, pos, left, info)
            chars[0] = left[1]
            if (best is not None and best[0][0] == 0) or left[0] > 0 < left[1]:
                break
        if best is not None:
            ideas = best[1]
            docs.append({"start": start, "end": start + info["end"],
                         "ideas": ideas, "anomalies": best[0][0],
                         "moved": best[0][1]})
        elif "other" in info:
            docs.append({"start": start, "end": start + info["other"],
                         "ideas": [] if info["empty"] else None,
                         "anomalies": 0, "moved": 0})
    return docs


def _repair_best(text: str):
    """(ideas, anomalies) of the last repaired document that holds ideas
    (None if there is none); see ``_repair_docs``."""
    for doc in reversed(_repair_docs(text)):
        if doc["ideas"]:
            return doc["ideas"], doc["anomalies"]
    return None


def _repair_ideas(text: str) -> list | None:
    """The ideas of ``_repair_best`` (None if the repair fails)."""
    best = _repair_best(text)
    return best[0] if best else None


def _unique(items: list) -> list:
    """The items without later repeats of an equal item."""
    out = []
    seen = set()
    for item in items:
        try:
            key = json.dumps(item, sort_keys=True)
        except (TypeError, ValueError, RecursionError):
            key = None
        if key is None:
            if item in out:
                continue
        elif key in seen:
            continue
        else:
            seen.add(key)
        out.append(item)
    return out


def _salvage_parts(text: str, budget=None):
    """(docs, loose, saw_empty) of the complete blocks of the text.

    ``docs`` are (start, end, ideas) of the outermost blocks that are valid
    JSON holding ideas; ``loose`` are (start, end, idea) of complete idea
    blocks outside them that have no anomalies at idea, patch and rule-node
    level (nor repeated keys); ``saw_empty`` is True when a block was validly
    ``{"ideas": []}``.
    """
    if budget is None:
        budget = [_SCAN_BUDGET]
    loose = []
    docs = []
    saw_empty = False
    pos = _next_open(text, 0)
    while 0 <= pos < len(text) and budget[0] > 0:
        block = _balanced_block(text, pos, budget)
        step = 1
        if block:
            obj, repeats = _load_counting(block)
            found = _ideas_of(obj)
            if found is not None and _ideas_like(found):
                docs.append((pos, pos + len(block), found))
                step = len(block)
            elif (isinstance(obj, dict) and "patch" in obj and not repeats
                  and _idea_anomalies(obj, strict=False) == 0):
                loose.append((pos, pos + len(block), obj))
                step = len(block)
            else:
                saw_empty = saw_empty or _empty_ideas(obj)
        pos = _next_open(text, pos + step)
    return docs, loose, saw_empty


def _salvage_ideas(text: str, budget=None) -> list:
    """The ideas of the last complete document in the text; without one, every
    complete {...} block that is an idea with no anomalies at idea, patch and
    rule-node level. Never two equal ideas."""
    docs, loose, _empty = _salvage_parts(text, budget)
    return _unique(docs[-1][2] if docs else [idea for _s, _e, idea in loose])


def _parse_ideas_info(text: str) -> tuple:
    """(ideas, status): empty, clean, repaired, salvaged or unreadable.

    Valid JSON as a whole is final. Otherwise the documents of the reply are
    the valid blocks holding ideas and the repaired ones (stray closers
    deleted); one that sits inside another is dropped, and the last one wins
    (a draft is followed by the writer's revised version). A repaired
    document whose ideas have a key at a level that does not read it is not
    trusted: only its ideas without such keys and the clean idea blocks inside
    it are kept. Without any document the clean idea blocks of the last part
    of the reply are salvaged.
    """
    if not isinstance(text, str) or not text.strip():
        return [], "empty"
    try:
        whole = _whole_result(text)
        if whole is not None:
            return whole
        raw = text.strip()
        docs, loose, saw_empty = _salvage_parts(raw, [_SCAN_BUDGET])
        reps = _repair_docs(raw)
        cands = []
        for start, end, ideas in docs:
            if not any(r["start"] <= start and end <= r["end"] for r in reps):
                cands.append((start, end, ideas, None))
        for rep in reps:
            if not any(s <= rep["start"] and rep["end"] <= e
                       for s, e, _i, _r in cands):
                cands.append((rep["start"], rep["end"], rep["ideas"], rep))
        for start, end, ideas, rep in sorted(cands, key=lambda c: -c[0]):
            if rep is None:
                return ideas, "salvaged"
            if ideas is None:
                return [], "unreadable"
            if not ideas:
                return [], "clean"
            inside = _unique([idea for s, e, idea in loose
                              if start <= s and e <= end])
            if rep["moved"] == 0:
                if rep["anomalies"] and len(inside) >= len(ideas):
                    # as many clean blocks as ideas, and nothing odd in them
                    return inside, "salvaged"
                return ideas, "repaired"
            kept = [i for i in ideas if _idea_anomalies(i, moved=True) == 0]
            kept = _unique(kept + inside)
            if kept:
                return kept, "salvaged"
        if loose:
            # the parts of the reply: where a document may start (not as the
            # value of a key)
            begins = [b for b in _repair_starts(raw) if not re.search(
                r'"\s*:\s*$', raw[max(0, b - 40):b])]
            for begin in reversed(begins):
                part = [idea for s, _e, idea in loose if s >= begin]
                if part:
                    return _unique(part), "salvaged"
        if saw_empty:
            return [], "clean"
    except RecursionError:
        pass
    return [], "unreadable"


def _parse_ideas(text: str) -> list:
    return _parse_ideas_info(text)[0]


def _lift_crew(raw, allow_crew=True):
    """Move an idea-level crew into the patch when the patch has none.

    Muse is never asked for a crew change outside crew-capable goals, so an
    idea-level crew is read as a crew change like one written inside the patch
    and the validator decides (tested for crew goals, refused otherwise);
    ``allow_crew`` is kept for old callers and no longer matters.
    A flat patch (rule keys directly under "patch") is wrapped under "rules"
    first, so the crew does not hide its rules from the patch normaliser; this
    holds for a crew written inside the flat patch too, so both places give the
    same status.
    """
    if not (isinstance(raw, dict) and isinstance(raw.get("patch"), dict)):
        return raw
    lift = isinstance(raw.get("crew"), dict) and "crew" not in raw["patch"]
    inside = ("crew" in raw["patch"] and "carriers" not in raw["patch"])
    wrap = ("rules" not in raw["patch"]
            and any(key in RULE_ORDER for key in raw["patch"]))
    if not (lift or (inside and wrap)):
        return raw
    patch = dict(raw["patch"])
    if wrap:
        flat = {k: patch.pop(k) for k in list(patch) if k in RULE_ORDER}
        patch["rules"] = flat
    out = dict(raw)
    if lift:
        patch["crew"] = out.pop("crew")
    out["patch"] = patch
    return out


def _try_json(text: str):
    try:
        return json.loads(text or "")
    except (TypeError, ValueError, RecursionError):
        return None


def _norm_idea_patch(raw, crew=False) -> dict | None:
    if not isinstance(raw, dict):
        return None
    if "rules" in raw or "carriers" in raw or (crew and "crew" in raw):
        return raw
    if any(key in RULE_ORDER for key in raw):
        return {"rules": {k: v for k, v in raw.items() if k in RULE_ORDER}}
    return None


def _result_line(practice_name: str, train: dict, verify: dict | None,
                 config, stats: dict, derived: dict) -> dict:
    wage = None
    try:
        wage = (config or {}).get("money", {}).get("wage_per_hour")
    except AttributeError:
        wage = None
    days_per_week = 5
    try:
        days_per_week = int((config or {}).get("money", {}).get("days_per_week", 5))
    except (TypeError, ValueError, AttributeError):
        days_per_week = 5
    n_train = int(train.get("n", 8) or 8)
    base_ph = float((stats or {}).get("picker_hours_per_day", 20.0) or 20.0)
    d_ph = float(train.get("d_ph_pct", 0.0) or 0.0)
    saved_day = -d_ph * base_ph
    saved_week = saved_day * days_per_week
    lo = max(0, int(math.floor(saved_week * 0.8)))
    hi = max(0, int(math.ceil(saved_week * 1.2)))
    if hi < lo:
        hi = lo
    d_late = train.get("d_late", 0)
    try:
        late_week = int(round(-float(d_late) / max(1, n_train) * days_per_week))
    except (TypeError, ValueError):
        late_week = 0
    one_off = (verify or {}).get("one_off") if isinstance(verify, dict) else None
    if one_off is None:
        one_off = derived.get("one_off") if isinstance(derived, dict) else None
    late_only = bool(isinstance(one_off, dict) and one_off.get("training_only")
                     and abs(saved_week) < 0.5)
    changed = derived.get("changed", []) if isinstance(derived, dict) else []
    synthetic = bool((stats or {}).get("synthetic_demand", False))
    no_times = bool((stats or {}).get("no_times", False))
    if late_only:
        items = 0
        try:
            items = int((one_off or {}).get("items_moved", 0))
        except (TypeError, ValueError):
            items = 0
        hours_once = max(1, int(math.ceil(items / 60.0))) if items else 1
        raw = ("Costs about {one_off_h} h once; "
               "{late_week} fewer late orders a week (not priced).")
        slots = {"one_off_h": {"v": hours_once, "unit": "h"},
                 "late_week": {"v": late_week, "unit": "late_delta"}}
        text = _code_text(raw, slots)
    else:
        raw = "{practice_name}: saves {picker_h_week}; late orders {late_week} a week."
        slots = {"practice_name": {"v": practice_name or "This change",
                                   "unit": "text"},
                 "picker_h_week": {"v": [lo, hi], "unit": "h_week"},
                 "late_week": {"v": late_week, "unit": "late_delta"}}
        text = _code_text(raw, slots)
        if wage is not None:
            try:
                worth = int(round((lo + hi) / 2.0 * float(wage)))
                wraw = "Worth {worth_week} a week at your wage."
                wslots = {"worth_week": {"v": worth, "unit": "money"}}
                extra = _code_text(wraw, wslots)
                text = {"en": text["en"] + " " + extra["en"],
                        "source": "code",
                        "raw": raw + " " + wraw}
            except (TypeError, ValueError):
                pass
    caveats = []
    if any(c == "storage" for c in changed) and synthetic:
        caveats.append("Depends on your guess about best-sellers. "
                       "An order file would check it.")
    if any(c == "release" for c in changed) and no_times:
        caveats.append("Needs order times.")
    if caveats:
        text = {"en": text["en"] + " " + " ".join(caveats),
                "source": "code", "raw": text.get("raw", "")}
    return text


def _blocked_result(gate, why_en: str) -> dict:
    gate = dict(gate or {})
    return {"status": "blocked",
            "gate": gate,
            "why": {"en": why_en, "source": "code", "raw": why_en},
            "diagnosis": {"metrics": {}, "levers": [], "text": {
                "en": "", "source": "code", "raw": ""}},
            "textbook": None, "rounds": [], "verified": [], "options": [],
            "recommendation": None, "rounds_asked": DEFAULT_ROUNDS,
            "rounds_run": 0, "stopped": None,
            "counts": {"proposed": 0, "valid": 0, "screened": 0, "verified": 0},
            "muse": {"calls": 0, "usd": 0.0, "cache_hits": 0, "mode": "mock",
                     "note": why_en},
            "header": {"en": "", "source": "code", "raw": ""},
            "footer": {"en": "", "source": "code", "raw": ""}}


# --- the live chart: one model for every live message and the result (LIVE1 M1) ---------------------------------
_CHART_AXES = {
    "everything": ("Picker-hours saved a week", "h", 1, "h a week"),
    "walking": ("Walking saved a day", "km", 2, "km a day"),
    "labour": ("Picker-hours saved per 100 orders", "h", 2, "h per 100 orders"),
    "turnaround": ("Minutes sooner for 90% of orders", "min", 0, "min sooner"),
    "cost": ("Cost saved per order", "money", 2, "an order"),
    "crew": ("People fewer on shift", "count", 0, "fewer on shift"),
}
_ID_SLOT = re.compile(r"^r(\d+)i(\d+)$")


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _med(values):
    nums = sorted(n for n in (_num(v) for v in values or []) if n is not None)
    if not nums:
        return None
    mid = len(nums) // 2
    return nums[mid] if len(nums) % 2 else (nums[mid - 1] + nums[mid]) / 2.0


def _slot_of(idea_id):
    hit = _ID_SLOT.match(str(idea_id or ""))
    if not hit:
        return None
    return (int(hit.group(1)) - 1) * 4 + int(hit.group(2)) - 1


def _idea_name(idea):
    pn = idea.get("practice_name")
    return str((pn.get("en") if isinstance(pn, dict) else "") or idea.get("muse_label")
               or idea.get("lever") or "")


def _chart_axis(goal, config):
    label, unit, digits, suffix = _CHART_AXES.get(goal, _CHART_AXES["everything"])
    cur = "$"
    try:
        c = ((config or {}).get("money") or {}).get("currency")
        if isinstance(c, str) and c.strip():
            cur = c.strip()
    except AttributeError:
        pass
    return {"label": label, "unit": unit, "digits": digits, "suffix": suffix, "currency": cur}


def _base_label(goal, value, currency):
    if goal == "everything":
        return "Your way today: %.1f picker-hours a week" % value
    if goal == "walking":
        return "Your way today: %.2f km a day" % value
    if goal == "labour":
        return "Your way today: %.2f h per 100 orders" % value
    if goal == "turnaround":
        return "Your way today: 90%% of orders ready within %.0f min" % value
    if goal == "cost":
        return "Your way today: %s%.2f an order" % (currency, value)
    people = ("%d" % round(value)) if abs(value - round(value)) < 0.05 else ("%.1f" % value)
    return "Your way today: %s people on shift" % people


def _base_from_rows(goal, config, rows):
    """The owner's way today on the 20 test days, in the same measure as the dots."""
    rows = [r for r in (rows or []) if isinstance(r, dict) and isinstance(r.get("cur"), dict)]
    if not rows:
        return None
    if goal == "everything":
        from opsr.lab.money import weekly_hours as _wh
        by_type: dict = {}
        for r in rows:
            ph = _num(r["cur"].get("picker_hours"))
            if ph is not None:
                by_type.setdefault(str(r.get("type", "")), []).append(ph)
        money = (config or {}).get("money") or {}
        value = _wh(by_type, {"days_per_week": int(money.get("days_per_week", 5)),
                              "day_mix": dict(money.get("day_mix") or {})})["point"]
    else:
        value = _med([r["cur"].get(_goals.GOALS[goal]["metric"]) for r in rows])
    return value, len(rows)


def _base_from_stats(goal, config, stats):
    """The owner's way today on the trial days (only two goals have it)."""
    if goal == "everything":
        ph = _num((stats or {}).get("picker_hours_per_day"))
        dpw = _num(((config or {}).get("money") or {}).get("days_per_week"))
        return None if ph is None else ph * (dpw if dpw is not None else 5.0)
    if goal == "walking":
        return _num((stats or {}).get("walking_km"))
    return None


def _idea_value(goal, verify):
    """What a passed idea saves, in the chart's measure: (value, low, high)."""
    if goal == "everything":
        hw = ((verify.get("money") or {}).get("hours_per_week") or {}) if isinstance(verify, dict) else {}
        point = _num(hw.get("point"))
        return (point if point is not None else 0.0, _num(hw.get("low")), _num(hw.get("high")))
    metric = _goals.GOALS[goal]["metric"]
    rows = [r for r in ((verify or {}).get("rows") or []) if isinstance(r, dict)]
    cur = _med([(r.get("cur") or {}).get(metric) for r in rows])
    new = _med([(r.get("new") or {}).get(metric) for r in rows])
    if cur is None or new is None:
        return 0.0, None, None
    return cur - new, None, None


def _chart_model(*, goal, config, stats, sets, rounds, n_rounds, hold, textbook, run, stop):
    """The one chart model. Built fresh from scalars: never holds an idea dict or a verify blob."""
    axis = _chart_axis(goal, config)
    train = len((sets or {}).get("train") or []) or 8
    test = len((sets or {}).get("verify") or []) or 20
    ideas = [i for rnd in rounds for i in (rnd.get("ideas") or [])]
    found = hold.get("base")
    if found is None:
        rows = None
        tv = (textbook or {}).get("verify") if isinstance(textbook, dict) else None
        if isinstance(tv, dict) and tv.get("rows"):
            rows = tv.get("rows")
        else:
            for i in ideas:
                v = i.get("verify")
                if isinstance(v, dict) and v.get("rows"):
                    rows = v.get("rows")
                    break
        if rows:
            found = _base_from_rows(goal, config, rows)
            if found is not None and found[0] is not None:
                hold["base"] = found
            else:
                found = None
    base = None
    if found is not None:
        value, days = found
    else:
        value, days = _base_from_stats(goal, config, stats), train
    if value is not None and value > 0:
        base = {"value": value, "unit": axis["unit"], "days": days,
                "label": _base_label(goal, value, axis["currency"])}
    points: list = []
    best = None
    for i in ideas:
        slot = _slot_of(i.get("id"))
        if slot is None or slot >= 4 * n_rounds:
            continue
        pt = {"id": str(i.get("id")), "round": slot // 4 + 1, "slot": slot,
              "state": i.get("_state") or "trial", "name": _idea_name(i), "why": i.get("_why")}
        val = i.get("_value")
        if pt["state"] == "passed" and val:
            pt["value"] = val[0]
            if val[1] is not None:
                pt["lo"], pt["hi"] = val[1], val[2]
            if best is None or val[0] > best["value"]:
                best = {"id": pt["id"], "value": val[0], "name": pt["name"]}
        points.append(pt)
    return {"axis": axis, "base": base, "slots": 4 * n_rounds, "rounds_asked": n_rounds,
            "rounds_run": len(rounds), "days": {"trial": train, "test": test},
            "points": points, "best": best, "chosen": None, "chosen_note": None,
            "run": run, "stop": stop}


def _change_of(deps, base_rules, patch):
    """Up to two lines of what an idea changes, then 'and N more'."""
    lines: list = []
    try:
        for c in deps.change_lines(base_rules, _patched_rules(base_rules, patch)) or []:
            label = str(c.get("label") or c.get("rule") or "").strip()
            frm = str(c.get("from_short") or c.get("from_text") or "").strip()
            to = str(c.get("to_short") or c.get("to_text") or "").strip()
            if label and (frm or to):
                lines.append("%s: %s → %s" % (label, frm, to))
            elif label:
                lines.append(label)
    except Exception:
        pass
    if isinstance(patch.get("carriers"), list):
        pickups = [str(c.get("pickup")) for c in patch["carriers"]
                   if isinstance(c, dict) and c.get("pickup")]
        if pickups:
            lines.append("Pickup time: %s" % " / ".join(pickups))
    if isinstance(patch.get("people"), list):
        kept = [p for p in patch["people"] if isinstance(p, dict) and p.get("only_on") is None]
        lines.append("Crew: %d pickers + %d packers" % (
            sum(1 for p in kept if p.get("role") == "picker"),
            sum(1 for p in kept if p.get("role") == "packer")))
    out = lines[:2]
    if len(lines) > 2:
        out.append("and %d more" % (len(lines) - 2))
    return out


def _live_counts(rounds):
    ideas = [i for rnd in rounds for i in (rnd.get("ideas") or [])]
    states = [i.get("_state") for i in ideas]
    return {"ideas": len(ideas), "refused": states.count("refused"), "lost": states.count("lost"),
            "passed": states.count("passed"), "failed": states.count("failed"),
            "not_tested": states.count("not_tested"), "testing": states.count("testing")}


def _round_summary(round_no: int, n_rounds: int, ideas: list, failed: bool = False) -> dict:
    """What the owner may read while later rounds still run. "new" counts the ideas that can be tested (repeats and
    refused ideas are not new); "failed" says Meta Muse sent no answer this round (a failed call or the budget)."""
    won = [i for i in ideas if i.get("_screened_in")]
    best = ""
    if won:
        def _saving(item):
            try:
                return float((item.get("train") or {}).get("d_ph_pct", 0.0) or 0.0)
            except (TypeError, ValueError):
                return 0.0
        top = min(won, key=_saving)
        best = str((top.get("practice_name") or {}).get("en", "")
                   or top.get("muse_label") or top.get("lever") or "")
    return {"round": round_no, "of": n_rounds, "ideas": len(ideas),
            "new": sum(1 for i in ideas if i.get("status") != "invalid"),
            "failed": bool(failed), "won": len(won), "best": best}


def _stop_of(kind: str, last_new_round: int) -> dict:
    """The plain reason the loop stopped before the last round."""
    if kind == "nothing_new":
        text = ("Meta Muse had nothing new after round %d, so it stopped there."
                % last_new_round if last_new_round else
                "Meta Muse had nothing new to try, so it stopped there.")
    elif kind == "budget":
        text = ("The Meta Muse budget ran out after round %d, so it stopped "
                "there." % last_new_round if last_new_round else
                "The Meta Muse budget ran out, so it stopped there.")
    else:
        text = ("Meta Muse could not be reached after round %d, so it stopped "
                "there." % last_new_round if last_new_round else
                "Meta Muse could not be reached, so it stopped there.")
    return {"kind": kind, "after_round": int(last_new_round),
            "text": {"en": text, "source": "code", "raw": text}}


def run_improvement(config, calibration, *, session="anon", mode=None,
                    client=None, deps=None, progress_cb=None,
                    goal="everything", levers=None, rounds=DEFAULT_ROUNDS,
                    round_cb=None, live_cb=None) -> dict:
    """Run the gated Muse loop; never raises (errors become blocked/error).

    A bad ``goal``, ``levers`` or ``rounds`` (a whole number 1..20) is a
    caller bug and raises ValueError first. ``round_cb(summary)`` hears one
    short summary of every finished round. ``live_cb(message)`` hears a fresh small
    dict ({phase, now, chart, counts, muse}) at each step; it never changes a result.
    """
    n_rounds = clean_rounds(rounds)
    allowed_levers = _goals.resolve_levers(goal, levers)
    scoped = goal != "everything"
    gkw = {"goal": goal} if scoped else {}
    deps = _deps_mod.resolve(deps)
    try:
        _deps_mod.clear_loop_cache()
    except Exception:
        pass
    config = copy.deepcopy(config) if isinstance(config, dict) else {}

    def _progress(note: str):
        try:
            if progress_cb is not None:
                progress_cb(note)
        except Exception:
            pass

    _ctx = {"stats": {}, "sets": {}, "textbook": None, "rounds": [], "hold": {}}

    def _emit(phase, now=None, run="running", stop=None):
        if live_cb is None:
            return
        try:
            chart = _chart_model(goal=goal, config=config, stats=_ctx["stats"], sets=_ctx["sets"],
                                 rounds=_ctx["rounds"], n_rounds=n_rounds, hold=_ctx["hold"],
                                 textbook=_ctx["textbook"], run=run, stop=stop)
            live_cb({"phase": phase, "now": now, "chart": chart,
                     "counts": _live_counts(_ctx["rounds"]),
                     "muse": "off" if mode == "off" else "on"})
        except Exception:
            pass

    try:
        gate = deps.check_gate(config, calibration)
    except Exception as exc:
        level = getattr(exc, "level", None) or "failed"
        message = getattr(exc, "message", None) or str(exc)[:200] or level
        return _blocked_result({"level": level, "proposals_allowed": False},
                               str(message))
    gate = dict(gate or {})
    level = gate.get("level", "not_checked")
    accepted = gate.get("accepted_unchecked") is True
    if not accepted and (not gate.get("proposals_allowed", False) or
                         level not in ("checked", "partly_checked")):
        return _blocked_result(gate, "Calibration gate is %s." % level)
    try:
        current_hash = deps.model_hash(config)
    except Exception:
        current_hash = None
    if gate.get("model_hash") not in (None, current_hash):
        return _blocked_result(gate, "The floor changed since the check.")
    partly = (level == "partly_checked")

    try:
        sets = deps.day_sets(config) or {}
    except Exception:
        sets = {}
    train_refs = sets.get("train", []) if isinstance(sets, dict) else []
    _ctx["sets"] = sets if isinstance(sets, dict) else {}
    _emit("diagnose")
    try:
        try:
            stats = deps.train_stats(config, calibration) or {}
        except TypeError:
            stats = deps.train_stats(config) or {}
    except Exception:
        stats = {}
    stats = dict(stats)
    _ctx["stats"] = stats
    metrics, diag_levers, diag_text = _diagnose(stats)
    _progress("diagnosed")
    try:
        due = deps.train_due(config)
    except Exception:
        due = 400
    base_rules = copy.deepcopy((config or {}).get("rules", {}))
    _emit("textbook")
    try:
        textbook = deps.best_textbook(config, calibration)
    except Exception:
        textbook = None
    _ctx["textbook"] = textbook
    textbook_hash = None
    if isinstance(textbook, dict) and isinstance(textbook.get("patch"), dict):
        try:
            textbook_hash = deps.model_hash(
                deps.apply_patch(config, textbook["patch"]))
        except Exception:
            textbook_hash = "textbook"

    eff_mode = mode
    if eff_mode is None and client is not None:
        eff_mode = "mock"
    muse_calls = 0
    muse_usd = 0.0
    muse_failed = 0
    rounds_failed = 0
    ask_status = "clean"
    ask_error = False
    ask_error_text = ""
    history: list = []
    rounds: list = []
    _ctx["rounds"] = rounds
    stale_streak = 0
    failed_streak = 0
    last_new_round = 0
    stopped = None
    seen_hashes: list = []
    n_proposed = 0
    n_valid = 0
    sim_error = False
    off = (eff_mode == "off")
    for round_no in range(1, n_rounds + 1):
        if off:
            rounds.append({"round": round_no, "ideas": []})
            continue
        _progress("round %d of %d" % (round_no, n_rounds))
        _emit("propose")
        tested = [i for rnd in rounds for i in rnd.get("ideas", [])]
        system, user = _prompt_for(round_no, diag_text, base_rules, history, config,
                                   tested=tested, n_rounds=n_rounds, **(
                                       {"goal": goal, "levers": allowed_levers}
                                       if scoped else {}))

        def _ask(user_text):
            nonlocal muse_calls, muse_usd, muse_failed, ask_status, ask_error
            nonlocal ask_error_text
            try:
                reply = deps.call_muse("ideas", system, user_text, session=session,
                                       config_hash=str(current_hash or ""),
                                       mode=eff_mode, client=client)
            except Exception:
                reply = SimpleNamespace(text="", error="muse failed")
            muse_calls += 1
            try:
                muse_usd += float(getattr(reply, "usd", 0.0) or 0.0)
            except (TypeError, ValueError):
                pass
            ask_error = bool(getattr(reply, "error", None))
            ask_error_text = str(getattr(reply, "error", "") or "")
            if ask_error:
                muse_failed += 1
            found, ask_status = _parse_ideas_info(getattr(reply, "text", "") or "")
            return found

        def _make_idea(raw, iid, round_no=round_no):
            nonlocal n_valid
            raw = _lift_crew(raw, scoped and "crew" in allowed_levers)
            lever = str((raw or {}).get("lever", "")) if isinstance(raw, dict) else ""
            label = str((raw or {}).get("label", "")) if isinstance(raw, dict) else ""
            explanation_raw = (raw or {}).get("explanation", "") if isinstance(raw, dict) else ""
            patch_raw = _norm_idea_patch((raw or {}).get("patch"), crew=scoped) \
                if isinstance(raw, dict) else None
            repeats_earlier = False
            if patch_raw is None:
                status, code = "invalid", "invalid_patch"
                norm_patch, changed = {}, []
            else:
                status, code, norm_patch, changed = _validate_idea(
                    patch_raw, base_rules=base_rules, base_hash=current_hash,
                    textbook_hash=textbook_hash, seen_hashes=seen_hashes,
                    config=config, deps=deps,
                    **({"goal": goal, "levers": allowed_levers}
                       if scoped else {}))
                if code == "duplicate":
                    # Only a repeat of an earlier idea earns a re-ask; the
                    # floor's own rules and the textbook way are not ideas.
                    try:
                        repeats_earlier = deps.model_hash(
                            deps.apply_patch(config, norm_patch)) in seen_hashes
                    except Exception:
                        repeats_earlier = False
            derived = derive_practice(base_rules, norm_patch) if status == "ok" else \
                {"practice": "", "practice_name": {"en": "", "source": "code",
                                                   "raw": ""}, "credit": None}
            if status == "ok":
                n_valid += 1
                try:
                    seen_hashes.append(deps.model_hash(
                        deps.apply_patch(config, norm_patch)))
                except Exception:
                    pass
                try:
                    cost = deps.one_off(config, norm_patch)
                except Exception:
                    cost = {"items_moved": 0, "changed_rules": len(changed),
                            "training_only": True}
            else:
                cost = {"items_moved": 0, "changed_rules": 0,
                        "training_only": True}
            if isinstance(explanation_raw, str) and explanation_raw:
                explanation = _muse_text(explanation_raw, {})
                if explanation.get("source") == "template":
                    explanation = _fallback_explanation(changed, norm_patch)
            else:
                explanation = _fallback_explanation(changed, norm_patch)
            if explanation.get("source") == "template":
                pass
            elif _muse_text(explanation_raw or "", {}).get("source") == "template" \
                    and (explanation_raw or ""):
                explanation = {"en": ("Muse's explanation: %s" % explanation["en"]),
                               "source": "template",
                               "raw": "Muse's explanation: %s" % explanation.get("raw", "")}
            else:
                if (explanation_raw or ""):
                    explanation = {"en": ("Muse's explanation: %s" % explanation["en"]),
                                   "source": explanation.get("source", "muse"),
                                   "raw": ("Muse's explanation: %s" % explanation.get("raw", ""))}
            if status == "ok":
                status_out, reason = "screened_out", None
            else:
                status_out = "invalid"
                reason = {"en": REASONS[code], "source": "code", "raw": REASONS[code]}
            idea = {"id": iid, "round": round_no, "lever": lever or "idea",
                    "practice": derived.get("practice", ""),
                    "practice_name": derived.get("practice_name") or
                    {"en": "", "source": "code", "raw": ""},
                    "credit": derived.get("credit"),
                    "muse_label": label, "patch": norm_patch,
                    "status": status_out, "reason": reason,
                    "explanation": explanation,
                    "train": {"wins": 0, "n": len(train_refs) or 8,
                              "d_late": 0, "d_ph_pct": 0.0, "d_p90": 0.0,
                              **({"d_metric": 0.0} if scoped else {})},
                    "verify": None, "one_off": cost, "result_line": None,
                    "partly_checked": bool(partly)}
            idea["_state"] = "trial" if status == "ok" else "refused"
            idea["_why"] = None if status == "ok" else REASONS[code]
            return idea, ("repeat" if repeats_earlier else code)

        raw_ideas = _ask(user)
        round_failed = bool(ask_error)
        if ask_error:
            rounds_failed += 1
        if ask_status in ("repaired", "salvaged", "unreadable") and len(raw_ideas) < 4:
            second = _ask("%s\nYour last reply was not valid JSON. Reply with one "
                          "JSON object {\"ideas\": [...]} holding four ideas and "
                          "nothing else." % user)
            if len(second) > len(raw_ideas):
                raw_ideas = second
        ideas: list = []
        codes: list = []
        for idx, raw in enumerate(raw_ideas[:4]):
            n_proposed += 1
            idea, code = _make_idea(raw, "r%di%d" % (round_no, idx + 1))
            ideas.append(idea)
            codes.append(code)
        dup_slots = [k for k, c in enumerate(codes) if c == "repeat"]
        if dup_slots:
            names = ", ".join(str(ideas[k].get("muse_label") or ideas[k].get("lever")
                                  or "idea") for k in dup_slots)
            again = _ask("%s\nYour last reply repeated: %s. "
                         "Replace them with new ideas." % (user, names))
            fresh = iter(again[:4])
            for k in dup_slots:
                raw = next(fresh, None)
                if raw is None:
                    break
                replacement, code = _make_idea(raw, ideas[k]["id"])
                if code == "":  # valid; an invalid reply keeps the old slot
                    n_proposed += 1
                    ideas[k] = replacement
        # Pad short Muse replies up to four recorded ideas is not required;
        # only Muse-supplied ideas count toward the 12.
        rounds.append({"round": round_no, "ideas": ideas})
        _progress("round %d ideas" % round_no)
        # A round of only repeats (or no ideas) has nothing new in it.
        has_new = any(i.get("status") != "invalid" for i in ideas)
        if has_new:
            stale_streak = 0
            last_new_round = round_no
        elif not round_failed and (not ideas or "repeat" in codes):
            stale_streak += 1
        else:
            stale_streak = 0
        failed_streak = failed_streak + 1 if round_failed else 0
        # Screen this round now so the next round's prompt sees the results.
        for idea in ideas:
            if idea.get("status") == "invalid":
                history.append({"lever": idea.get("lever"), "patch": {},
                                "screened": "screened out",
                                "train": {"wins": 0, "n": 1, "d_late": 0,
                                          "d_ph_pct": 0.0, "d_p90": 0.0},
                                "round": round_no})
        ok_ideas = [idea for idea in ideas if idea.get("status") != "invalid"]
        if ok_ideas:
            _emit("trial", now={"names": [_idea_name(i) for i in ok_ideas]})
            proposals = [{"id": idea["id"], "patch": idea["patch"],
                          "origin": "muse"} for idea in ok_ideas]
            try:
                rows = deps.screen_many(config, proposals,
                                        calibration=calibration, **gkw) or []
            except Exception:
                rows = []
            by_id = {r.get("id"): r for r in rows if isinstance(r, dict)}
            for idea in ok_ideas:
                row = by_id.get(idea["id"], {})
                train = {"wins": row.get("wins", 0), "n": row.get("n", 8),
                         "d_late": row.get("d_late", 0),
                         "d_ph_pct": row.get("d_ph_pct", 0.0),
                         "d_p90": row.get("d_p90", 0.0)}
                if scoped:
                    train["d_metric"] = row.get("d_metric", 0.0)
                idea["train"] = train
                keep = False
                try:
                    keep = float(train.get("wins", 0)) / max(1, int(train.get("n", 8))) >= 0.6
                except (TypeError, ValueError, ZeroDivisionError):
                    keep = False
                if keep:
                    idea["status"] = "screened_out"  # pending verify; fixed below
                    idea["_screened_in"] = True
                else:
                    idea["status"] = "screened_out"
                    idea["_screened_in"] = False
                    if row.get("error"):
                        sim_error = True
                        idea["reason"] = {"en": "not tested",
                                          "source": "code", "raw": "not tested"}
                        idea["_state"] = "not_tested"
                        idea["_why"] = "not tested"
                    else:
                        idea["reason"] = {"en": "lost on trial days",
                                          "source": "code",
                                          "raw": "lost on trial days"}
                        idea["_state"] = "lost"
                if keep:
                    idea["_state"] = "waiting"
                history.append({"lever": idea.get("lever"), "patch": idea.get("patch"),
                                "screened": "screened in" if keep else "screened out",
                                "train": dict(train), "round": round_no})
        for idea in ok_ideas:
            if not idea.get("_screened_in"):
                continue
            idea["_state"] = "testing"
            _emit("test", now={"id": idea["id"], "name": _idea_name(idea),
                               "change": _change_of(deps, base_rules, idea.get("patch") or {})})
            proposals_r = [{"id": idea["id"], "patch": idea["patch"], "origin": "muse"}]
            try:
                results = deps.verify_many(config, proposals_r, calibration,
                                           **gkw) or []
            except Exception:
                results = []
            if not results:
                sim_error = True
            by_v = {v.get("id"): v for v in results if isinstance(v, dict)}
            verify = by_v.get(idea["id"])
            idea["verify"] = verify
            if isinstance(verify, dict) and verify.get("verified"):
                idea["status"] = "verified"
                idea["reason"] = None
                try:
                    idea["_value"] = _idea_value(goal, verify)
                except Exception:
                    idea["_value"] = (0.0, None, None)
                idea["_state"] = "passed"
            else:
                idea["status"] = "screened_out"
                if isinstance(verify, dict) and verify.get("error"):
                    sim_error = True
                if idea.get("reason") is None:
                    if sim_error or not isinstance(verify, dict):
                        idea["reason"] = {"en": "not tested",
                                          "source": "code",
                                          "raw": "not tested"}
                        idea["_state"] = "not_tested"
                        idea["_why"] = "not tested"
                    else:
                        why = str(verify.get("reason") or "").strip()
                        if not 1 <= len(why.split()) <= 3:
                            why = "did not pass"
                        idea["status"] = "rejected"
                        idea["reason"] = {"en": why, "source": "code", "raw": why}
                        idea["_state"] = "failed"
                        idea["_why"] = why
        if round_cb is not None:
            try:
                round_cb(_round_summary(round_no, n_rounds, ideas, failed=round_failed))
            except Exception:
                pass
        if round_no < n_rounds:
            if stale_streak >= 2 and round_no >= DEFAULT_ROUNDS:
                stopped = _stop_of("nothing_new", last_new_round)
                break
            if failed_streak >= DEFAULT_ROUNDS:
                stopped = _stop_of(
                    "budget" if ask_error_text == "budget spent" else "failed",
                    last_new_round)
                break
    # The last rounds all failed (a spent budget, a Muse error): say why. Only for
    # asks of more than 3 rounds, so a 3-round bundle stays as it was.
    if (stopped is None and not off and failed_streak >= 1
            and n_rounds > DEFAULT_ROUNDS):
        stopped = _stop_of(
            "budget" if ask_error_text == "budget spent" else "failed",
            last_new_round)
    _progress("checking")
    _emit("checking")
    all_ideas = [idea for rnd in rounds for idea in rnd.get("ideas", [])]
    n_screened = sum(1 for i in all_ideas if i.get("_screened_in"))
    # Textbook verification.
    textbook_verify = None
    if scoped:
        # A goal run uses the textbook way only to spot duplicates.
        textbook = None
    if isinstance(textbook, dict) and isinstance(textbook.get("patch"), dict):
        try:
            res = deps.verify_many(config, [textbook], calibration) or []
            textbook_verify = res[0] if res else None
        except Exception:
            textbook_verify = None
    textbook_entry = None
    if isinstance(textbook, dict):
        textbook_entry = {"id": textbook.get("id", "tb-base"),
                          "practice": textbook.get("practice", "textbook rule"),
                          "patch": textbook.get("patch", {}),
                          "verify": textbook_verify}
    # Ranking on training results only.
    verified = [i for i in all_ideas if i.get("status") == "verified"]

    def _rank_key(idea):
        train = idea.get("train", {})
        bucket = _late_bucket(train.get("d_late", 0), due)
        order = {"fewer": 0, "equal": 1, "more": 2}[bucket]
        try:
            saving = float(train.get("d_ph_pct", 0.0) or 0.0)
        except (TypeError, ValueError):
            saving = 0.0
        if scoped:
            try:
                return (float(train.get("d_metric", 0.0) or 0.0), order, saving)
            except (TypeError, ValueError):
                return (0.0, order, saving)
        return (order, saving)

    verified.sort(key=_rank_key)
    recommendation = None
    if verified:
        top = verified[0]
        t3 = (top.get("verify", {}) or {}).get("tests", {}).get("t3", {})
        if isinstance(t3, dict) and t3.get("result") == "tie" and \
                isinstance(textbook_verify, dict) and textbook_verify.get("verified"):
            recommendation = {"kind": "textbook",
                              "id": textbook_entry["id"] if textbook_entry else "tb-base"}
        else:
            recommendation = {"kind": "idea", "id": top["id"]}
    # Sensitivity call for the recommended idea only.
    if recommendation and recommendation.get("kind") == "idea":
        try:
            deps.verify_many(config, [], calibration,
                             sensitivity_for=recommendation["id"], **gkw)
        except TypeError:
            try:
                deps.verify_many(config, [], calibration, **gkw)
            except Exception:
                pass
        except Exception:
            pass
    options = []
    for idea in verified:
        options.append({"id": idea["id"], "kind": "idea"})
    if recommendation and recommendation.get("kind") == "textbook":
        options.append({"id": recommendation["id"], "kind": "textbook"})
    elif isinstance(textbook_verify, dict) and textbook_verify.get("verified"):
        # Textbook is an option only when its own verdict passed and it is
        # recommended (tie) or nothing verified.
        if not verified:
            options.append({"id": textbook_entry["id"], "kind": "textbook"})
            recommendation = {"kind": "textbook", "id": textbook_entry["id"]}
    if not verified and not (isinstance(textbook_verify, dict)
                             and textbook_verify.get("verified")
                             and recommendation):
        if not verified:
            recommendation = None
    # Result lines.
    for idea in verified:
        derived = {"changed": [], "one_off": idea.get("one_off")}
        try:
            from opsr.work.rules import changed_rules as _cr2
            new_rules = _patched_rules(base_rules, idea.get("patch", {}))
            derived["changed"] = _cr2(base_rules, new_rules)
        except Exception:
            derived["changed"] = []
        idea["result_line"] = _result_line(idea.get("practice", ""),
                                           idea.get("train", {}),
                                           idea.get("verify", {}),
                                           config, stats, derived)
    evaluated = muse_calls if not off else 0
    muse_failed_all = (rounds_failed >= len(rounds)) if not off else True
    if off or (muse_calls and muse_failed_all and not ok_ideas):
        note = "Muse is off" if off else "Muse failed"
        header = _code_text("No Muse ideas this time ({note}). "
                            "Textbook rules, checked by the simulator."
                            if not scoped else
                            "No Muse ideas this time ({note}).",
                            {"note": {"v": note, "unit": "text"}})
        muse_note = note
    elif muse_failed_all and not verified and textbook_entry is not None:
        note = "Muse failed"
        header = _code_text("No Muse ideas this time ({note}). "
                            "Textbook rules, checked by the simulator.",
                            {"note": {"v": note, "unit": "text"}})
        muse_note = note
    elif evaluated > 0:
        header = _code_text("Muse proposed; the simulator verified.", {})
        muse_note = ""
    else:
        header = _code_text("No Muse ideas this time ({note}). "
                            "Textbook rules, checked by the simulator.",
                            {"note": {"v": "no ideas", "unit": "text"}})
        muse_note = "no ideas"
    if not verified:
        testable = [i for i in all_ideas if i.get("status") != "invalid"]
        if testable and all(isinstance(i.get("reason"), dict) and
                            i["reason"].get("en") == "not tested"
                            for i in testable):
            footer = _code_text("The simulator could not test the ideas "
                                "this time. Your current way stays.", {})
        else:
            footer = _code_text("No change passed the checks on your test days. "
                                "Your current way stays.", {})
    else:
        footer = _code_text("Checked {proposed} ideas on trial days; "
                            "{passed} passed the checks.",
                            {"proposed": {"v": n_proposed, "unit": "count"},
                             "passed": {"v": len(verified), "unit": "count"}})
    counts = {"proposed": n_proposed,
              "valid": sum(1 for i in all_ideas if i.get("status") != "invalid"),
              "screened": n_screened, "verified": len(verified)}
    result = {"status": "done", "gate": gate, "why": None,
              "diagnosis": {"metrics": metrics,
                            "levers": [{"lever": lv["lever"], "holds": True,
                                        "text": lv["text"]} for lv in diag_levers],
                            "text": diag_text},
              "textbook": textbook_entry,
              "rounds": [{**rnd, "ideas": [
                  {k: v for k, v in idea.items() if not k.startswith("_")}
                  for idea in rnd.get("ideas", [])]} for rnd in rounds],
              "verified": [{k: v for k, v in idea.items()
                            if not k.startswith("_")} for idea in verified],
              "options": options, "recommendation": recommendation,
              "rounds_asked": n_rounds,
              "rounds_run": 0 if off else len(rounds),
              "stopped": stopped,
              "counts": counts,
              "muse": {"calls": muse_calls if not off else 0,
                       "usd": round(muse_usd, 4),
                       "cache_hits": 0,
                       "mode": _run_mode(eff_mode),
                       "note": muse_note},
              "header": header, "footer": footer}
    if scoped:
        result["goal"] = goal
        result["levers"] = list(allowed_levers)
    try:
        result["chart"] = _chart_model(
            goal=goal, config=config, stats=stats, sets=_ctx["sets"], rounds=rounds,
            n_rounds=n_rounds, hold=_ctx["hold"], textbook=_ctx["textbook"],
            run="stopped" if stopped else "done",
            stop=((stopped.get("text") or {}).get("en") if isinstance(stopped, dict) else None))
    except Exception:
        pass
    return result


def plan_sections(option, result, config, *, payload_cur=None,
                  payload_new=None) -> list:
    """Code-only go-live plan sections for one option."""
    base_rules = (config or {}).get("rules", {}) if isinstance(config, dict) else {}
    patch = (option or {}).get("patch", {}) if isinstance(option, dict) else {}
    new_rules = _patched_rules(base_rules, patch if isinstance(patch, dict) else {})
    try:
        deps = _deps_mod.resolve(None)
        changes = deps.change_lines(base_rules, new_rules)
    except Exception:
        changes = []
    change = [{"id": "change", "title": "Change",
               "lines": ["%s: %s" % (c.get("label", c.get("rule", "")),
                                     c.get("to_text", "")) for c in changes]}]
    why_lines = []
    try:
        expl = ((option or {}).get("explanation", {}) or {}).get("en", "")
        if expl:
            why_lines.append(expl)
    except AttributeError:
        pass
    try:
        for sent in ((option or {}).get("verify", {}) or {}).get("sentences", []) or []:
            if isinstance(sent, dict) and sent.get("en"):
                why_lines.append(sent["en"])
            elif isinstance(sent, str):
                why_lines.append(sent)
    except AttributeError:
        pass
    if not why_lines:
        why_lines = ["The simulator checked this change on held-out days."]
    items_moved = 0
    try:
        items_moved = int((((option or {}).get("one_off", {}) or {}).get(
            "items_moved", 0)) or 0)
    except (TypeError, ValueError):
        items_moved = 0
    start = []
    if items_moved > 0:
        hours = max(1, int(math.ceil(items_moved / 60.0)))
        start.append("Saturday: move %d items (about %d hours)"
                     % (items_moved, hours))
    changed_names = []
    try:
        from opsr.work.rules import changed_rules as _cr3
        changed_names = _cr3(base_rules, new_rules)
    except Exception:
        changed_names = []
    if "walk" in changed_names:
        try:
            method = new_rules.get("walk", {}).get("method", "")
        except AttributeError:
            method = ""
        if method in ("largest_gap", "combined"):
            start.append("needs lists sorted per trip by software; "
                         "the snake route is the paper version")
        else:
            start.append("Print lists in shelf order")
    if not start:
        start = ["Keep the current routine on day one."]
    finish_cur, finish_new, trips_cur, trips_new = ("-", "-", "-", "-")
    try:
        across = ((option or {}).get("verify", {}) or {}).get("across", {}) or {}
        if isinstance(across, dict) and across:
            finish_cur = str(across.get("finish_cur", finish_cur))
            finish_new = str(across.get("finish_new", finish_new))
            trips_cur = str(across.get("trips_cur", trips_cur))
            trips_new = str(across.get("trips_new", trips_new))
    except AttributeError:
        pass
    check = ["In two weeks: picking done by about %s (now %s); "
             "about %s trips a day (now %s)." % (
                 finish_new, finish_cur, trips_new, trips_cur)]
    return [{"id": "change", "title": "Change", "lines": change[0]["lines"]},
            {"id": "why", "title": "Why", "lines": why_lines},
            {"id": "start", "title": "Start", "lines": start},
            {"id": "check", "title": "Check", "lines": check}]
