"""Work-method rule vocabulary and validator (FloorLab v4, SPEC §1.4).

Standard library only.
"""

from __future__ import annotations

import copy
import hashlib
import json

DAY_TYPES = ("march", "november", "off_sick", "monday_backlog")

COMMON_WAY = {
    "schema": "floorlab-rules-1",
    "storage": {"method": "by_arrival", "params": {}, "from": "default",
                "confirmed": False},
    "cart": {"method": "one", "params": {}, "from": "default",
             "confirmed": False},
    "walk": {"method": "as_printed", "params": {"print_order": "item_code"},
             "from": "default", "confirmed": False},
    "zones": {"method": "free", "params": {}, "from": "default",
              "confirmed": False},
    "release": {"method": "on_arrival", "params": {}, "from": "default",
                "confirmed": False},
}

RULE_ORDER = ("storage", "cart", "walk", "zones", "release")

FROM_VALUES = ("default", "owner", "photo", "file", "muse", "textbook")

# VOCAB: §1.4 table as JSON. Each rule has a label and methods; each method
# has params (type/min/max/choices/default), practice name, short text and
# a proposable flag.
VOCAB = {
    "storage": {
        "label": "Where items live",
        "methods": {
            "by_arrival": {
                "params": {},
                "practice": "",
                "short": "Items go wherever there's room",
                "proposable": True,
            },
            "by_category": {
                "params": {},
                "practice": "family grouping",
                "short": "Items grouped by family",
                "proposable": True,
            },
            "popularity": {
                "params": {},
                "practice": "fast movers up front",
                "short": "Fast movers nearest PACK",
                "proposable": True,
            },
            "abc": {
                "params": {
                    "split": {
                        "type": "choice",
                        "choices": [[30, 70], [40, 60], [20, 30, 50]],
                        "default": [30, 70],
                    },
                },
                "practice": "ABC class-based storage",
                "short": "Best-sellers in the nearest bins",
                "proposable": True,
            },
            "top_n": {
                "params": {
                    "n": {"type": "int", "min": 10, "max": 1000,
                          "default": 100},
                },
                "practice": "top-N near PACK",
                "short": "Top {n} items nearest PACK",
                "proposable": True,
            },
        },
    },
    "cart": {
        "label": "Orders per cart",
        "methods": {
            "one": {
                "params": {},
                "practice": "single-order picking",
                "short": "One order per trip",
                "proposable": True,
            },
            "k": {
                "params": {
                    "k": {"type": "int", "min": 2, "max": 12,
                          "default": 8},
                },
                "practice": "batch picking",
                "short": "{k} orders per cart",
                "proposable": True,
            },
            "small_only": {
                "params": {
                    "k": {"type": "int", "min": 2, "max": 12,
                          "default": 4},
                    "max_lines": {"type": "int", "min": 1, "max": 20,
                                  "default": 4},
                },
                "practice": "batching small orders",
                "short": "Small orders share a cart",
                "proposable": True,
            },
        },
    },
    "walk": {
        "label": "Walking order",
        "methods": {
            "as_printed": {
                "params": {
                    "print_order": {
                        "type": "choice",
                        "choices": ["item_code", "address"],
                        "default": "item_code",
                    },
                },
                "practice": "",
                "short": "List in item-code order",
                "proposable": True,
            },
            "s_shape": {
                "params": {},
                "practice": "S-shape routing",
                "short": "Snake up and down the aisles",
                "proposable": True,
            },
            "largest_gap": {
                "params": {},
                "practice": "largest-gap routing",
                "short": "Skip the far ends of aisles",
                "proposable": True,
            },
            "combined": {
                "params": {},
                "practice": "combined routing",
                "short": "Best of snake and skip",
                "proposable": True,
            },
            "return": {
                "params": {},
                "practice": "return routing",
                "short": "In and out of each aisle",
                "proposable": False,
            },
        },
    },
    "zones": {
        "label": "Who works where",
        "methods": {
            "free": {
                "params": {},
                "practice": "",
                "short": "Anyone picks anywhere",
                "proposable": True,
            },
            "zones": {
                "params": {
                    "k": {"type": "int", "min": 2, "max": 4,
                          "default": 2},
                    "split": {
                        "type": "choice",
                        "choices": ["picks", "aisles"],
                        "default": "picks",
                    },
                },
                "practice": "zone picking, merging at packing",
                "short": "{k} zones, one picker each",
                "proposable": True,
            },
        },
    },
    "release": {
        "label": "When work is released",
        "methods": {
            "on_arrival": {
                "params": {},
                "practice": "first come, first served",
                "short": "Orders start as they arrive",
                "proposable": True,
            },
            "waves": {
                "params": {
                    "wave_min": {
                        "type": "choice",
                        "choices": [15, 20, 30, 45, 60, 90, 120],
                        "default": 60,
                    },
                },
                "practice": "wave picking",
                "short": "Orders released every {wave_min} min",
                "proposable": True,
            },
            "by_truck": {
                "params": {},
                "practice": "earliest truck first",
                "short": "Earliest truck's orders first",
                "proposable": True,
            },
        },
    },
}


class RuleError(ValueError):
    """Validation error carrying the dotted field path."""

    def __init__(self, field: str, message: str):
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


def default_rules(floor=None) -> dict:
    """Deep copy of COMMON_WAY."""
    return copy.deepcopy(COMMON_WAY)


def _fail(field: str, message: str):
    raise RuleError(field, message)


def _check_bool(value, field: str):
    if type(value) is not bool:
        _fail(field, "must be a bool")


def _norm_choice(value, spec: dict, field: str):
    choices = spec["choices"]
    for choice in choices:
        if isinstance(choice, list):
            if isinstance(value, list) and list(value) == list(choice):
                return list(choice)
        else:
            if value == choice and type(value) is type(choice):
                return value
    _fail(field, f"must be one of {choices!r}")


def _validate_params(rule: str, method: str, params, floor=None) -> dict:
    field_base = f"{rule}.params"
    if not isinstance(params, dict):
        _fail(field_base, "must be an object")
    try:
        pspec = VOCAB[rule]["methods"][method]["params"]
    except KeyError:
        _fail(f"{rule}.method", f"unknown method {method!r}")
    for key in params:
        if key not in pspec:
            _fail(f"{field_base}.{key}", f"unknown param {key!r}")
    out: dict = {}
    for key, spec in pspec.items():
        if key not in params:
            out[key] = copy.deepcopy(spec["default"])
            continue
        value = params[key]
        field = f"{field_base}.{key}"
        ptype = spec.get("type")
        if ptype == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                _fail(field, "must be an int")
            if value < spec["min"] or value > spec["max"]:
                _fail(field,
                      f"must be within {spec['min']}..{spec['max']}")
            out[key] = value
        elif ptype == "choice":
            out[key] = _norm_choice(value, spec, field)
        else:
            _fail(field, "unknown param type")
    return out


def validate_rules(rules, floor=None, *, proposal: bool = False) -> dict:
    """Validate a floorlab-rules-1 object; return a normalized deep copy."""
    if not isinstance(rules, dict):
        _fail("rules", "must be an object")
    allowed = {"schema"} | set(RULE_ORDER)
    for key in rules:
        if key not in allowed:
            _fail(key, f"unknown key {key!r}")
    if rules.get("schema") != "floorlab-rules-1":
        _fail("schema", "must be 'floorlab-rules-1'")
    for rule in RULE_ORDER:
        if rule not in rules:
            _fail(rule, "missing rule")
    out: dict = {"schema": "floorlab-rules-1"}
    for rule in RULE_ORDER:
        entry = rules[rule]
        if not isinstance(entry, dict):
            _fail(rule, "must be an object")
        for key in entry:
            if key not in ("method", "params", "from", "confirmed"):
                _fail(f"{rule}.{key}", f"unknown key {key!r}")
        for key in ("method", "params", "from", "confirmed"):
            if key not in entry:
                _fail(f"{rule}.{key}", "missing key")
        method = entry["method"]
        if rule not in VOCAB or method not in VOCAB[rule]["methods"]:
            _fail(f"{rule}.method", f"unknown method {method!r}")
        if proposal and rule == "walk" and method == "return":
            _fail("walk.method", "return is a contrast only, never proposed")
        params = _validate_params(rule, method, entry["params"])
        frm = entry["from"]
        if frm not in FROM_VALUES:
            _fail(f"{rule}.from", f"unknown source {frm!r}")
        _check_bool(entry["confirmed"], f"{rule}.confirmed")
        out[rule] = {"method": method, "params": params,
                     "from": frm, "confirmed": entry["confirmed"]}
    if floor is not None:
        _check_floor(out, floor)
    return out


def _pickers(floor) -> int | None:
    try:
        people = floor.get("people")
    except AttributeError:
        return None
    if not isinstance(people, list):
        return None
    return sum(1 for p in people
               if isinstance(p, dict) and p.get("role") == "picker")


def _order_slots(floor):
    try:
        carts = floor.get("carts")
    except AttributeError:
        return None
    if not isinstance(carts, dict):
        return None
    slots = carts.get("order_slots")
    if isinstance(slots, bool) or not isinstance(slots, int):
        return None
    return slots


def _catalog_families(floor):
    try:
        cat = floor.get("catalog")
    except AttributeError:
        return None
    if cat is None:
        return None
    if not isinstance(cat, dict):
        return None
    fams = cat.get("families")
    if not isinstance(fams, list):
        return None
    return fams


def _check_floor(rules: dict, floor) -> None:
    if not isinstance(floor, dict):
        return
    slots = _order_slots(floor)
    if slots is not None and rules["cart"]["method"] in ("k", "small_only"):
        k = rules["cart"]["params"].get("k")
        if isinstance(k, int) and k > slots:
            _fail("cart.params.k",
                  f"Carts hold {slots} orders, so a cart cannot take {k}.")
    if rules["zones"]["method"] == "zones":
        n_pick = _pickers(floor)
        if n_pick is not None:
            k = rules["zones"]["params"].get("k")
            if isinstance(k, int) and k > n_pick:
                _fail("zones.params.k",
                      f"Each picker keeps to one zone, so {n_pick} "
                      f"{'picker' if n_pick == 1 else 'pickers'} can cover "
                      f"at most {n_pick} {'zone' if n_pick == 1 else 'zones'}.")
    if rules["storage"]["method"] == "by_category":
        fams = _catalog_families(floor)
        if fams is not None and len(fams) < 3:
            _fail("storage.method",
                  "by_category needs a catalog with at least 3 families")


def apply_change(rules, change, *, floor=None, source: str = "muse") -> dict:
    """Return a copy of rules with one whole rule object replaced."""
    if not isinstance(change, dict):
        _fail("change", "must be an object")
    rule = change.get("rule")
    new = change.get("set")
    if rule not in RULE_ORDER:
        _fail("change.rule", f"unknown rule {rule!r}")
    if not isinstance(new, dict):
        _fail("change.set", "must be an object")
    method = new.get("method")
    params = new.get("params", {})
    if method is None:
        _fail(f"{rule}.method", "missing method")
    base = copy.deepcopy(rules)
    base[rule] = {"method": method, "params": copy.deepcopy(params),
                  "from": source, "confirmed": False}
    return validate_rules(base, floor=floor)


def changed_rules(base, new) -> list:
    """Rule names whose method or params differ (canonical order)."""
    out = []
    for rule in RULE_ORDER:
        try:
            b = base[rule]
            n = new[rule]
        except (KeyError, TypeError):
            out.append(rule)
            continue
        if b.get("method") != n.get("method"):
            out.append(rule)
        elif b.get("params", {}) != n.get("params", {}):
            out.append(rule)
    return out


def canonical_json(rules) -> str:
    """Canonical JSON string (sort_keys) for hashing."""
    return json.dumps(rules, sort_keys=True, separators=(",", ":"))


def rules_hash(rules) -> str:
    """First 16 hex chars of sha256 over canonical JSON."""
    return hashlib.sha256(canonical_json(rules).encode()).hexdigest()[:16]
