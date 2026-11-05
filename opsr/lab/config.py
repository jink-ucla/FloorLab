"""FloorConfig: the one JSON object the FloorLab UI edits (SPEC_FLOORLAB 2).

Validates a config, translates it to a ``DCScenarioSpec`` dict via
:func:`to_spec`, and resolves policy ids (``fifo``/``wave``/``template``/
``ai``/``ai_gen:<k>``) to program sources.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
AI_DIR = ROOT / "results" / "dc_main" / "llm_iterative" / "seed1"
AI_BEST_PATH = AI_DIR / "best_program.py"
AI_CANDIDATES_PATH = AI_DIR / "candidates.jsonl"

LAYOUT_BOUNDS = {
    "n_aisles": (4, 40),
    "bays_per_side": (8, 60),
    "n_blocks": (1, 3),
    "depot": ("left", "center"),
    "n_pack_stations": (1, 8),
    "n_docks": (1, 6),
}
CREW_BOUNDS = {"pickers": (0, 30), "packers": (0, 12), "flex": (0, 8)}
DEMAND_BOUNDS = (0.5, 2.0)
POLICY_IDS = ("fifo", "wave", "template", "ai")

BASE_PICKERS = 10
BASE_PACKERS = 4
BASE_FLEX = 4
PICK_IDS = [f"W{i:02d}" for i in range(1, 11)]
PACK_IDS = [f"W{i:02d}" for i in range(11, 15)]
FLEX_IDS = [f"W{i:02d}" for i in range(15, 19)]
TEMP_SPEED = 0.85

_CANDIDATES_CACHE: list[dict] | None = None


def _classic_defaults() -> dict:
    """Full LayoutSpec field values of the calibrated DC preset."""
    from opsr.dc.layout import LAYOUTS

    spec = LAYOUTS["classic_1block_U"]
    return {
        "n_aisles": spec.n_aisles,
        "bays_per_side": spec.bays_per_side,
        "n_blocks": spec.n_blocks,
        "bay_width": spec.bay_width,
        "aisle_pitch": spec.aisle_pitch,
        "cross_aisle_width": spec.cross_aisle_width,
        "narrow": spec.narrow,
        "flow": spec.flow,
        "depot": spec.depot,
        "n_pack_stations": spec.n_pack_stations,
        "n_docks": spec.n_docks,
    }


def default_floor_config() -> dict:
    """Default FloorConfig (the calibrated DC, Standard rule, normal day)."""
    from opsr.dc.layout import LAYOUTS

    spec = LAYOUTS["classic_1block_U"]
    return {
        "layout": {
            "n_aisles": spec.n_aisles,
            "bays_per_side": spec.bays_per_side,
            "n_blocks": spec.n_blocks,
            "depot": spec.depot,
            "n_pack_stations": spec.n_pack_stations,
            "n_docks": spec.n_docks,
            "narrow": spec.narrow,
            "flow": spec.flow,
        },
        "best_seller_frac": None,
        "zones": None,
        "crew": {"pickers": BASE_PICKERS, "packers": BASE_PACKERS,
                 "flex": BASE_FLEX},
        "day": {"family": "normal", "seed": 101, "demand": 1.0},
        "policy": "template",
        "policy_params": {},
    }


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_layout(layout: dict) -> dict:
    """Validate the layout sub-object; return normalised full spec fields."""
    if not isinstance(layout, dict):
        raise ValueError("layout must be an object")
    from opsr.dc.layout import CUSTOM_FIELDS

    unknown = sorted(k for k in layout if k not in CUSTOM_FIELDS)
    if unknown:
        raise ValueError(f"unknown layout fields: {unknown}")
    fields = _classic_defaults()
    fields.update({k: layout[k] for k in layout if k in CUSTOM_FIELDS})
    for key in ("n_aisles", "bays_per_side", "n_blocks", "n_pack_stations",
                "n_docks"):
        value = fields[key]
        if not _is_int(value):
            raise ValueError(f"layout.{key} must be an integer")
        low, high = LAYOUT_BOUNDS[key]
        if not low <= value <= high:
            raise ValueError(
                f"layout.{key} must be within {low}..{high} (got {value})")
    if fields["depot"] not in LAYOUT_BOUNDS["depot"]:
        raise ValueError(
            f"layout.depot must be one of left|center "
            f"(got {fields['depot']!r})")
    if fields["flow"] not in ("U", "I"):
        raise ValueError(f"layout.flow must be U|I (got {fields['flow']!r})")
    if not isinstance(fields["narrow"], bool):
        raise ValueError("layout.narrow must be true or false")
    for key in ("bay_width", "aisle_pitch", "cross_aisle_width"):
        value = fields[key]
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not 0.2 <= float(value) <= 10.0):
            raise ValueError(f"layout.{key} must be a number within "
                             f"0.2..10.0 (got {value!r})")
    return fields


def preset_name_for(fields: dict) -> str | None:
    """Preset name when fields equal a preset, else None (cache stays valid)."""
    from opsr.dc.layout import CUSTOM_FIELDS, LAYOUTS

    for name, spec in LAYOUTS.items():
        if all(getattr(spec, key) == fields[key] for key in CUSTOM_FIELDS):
            return name
    return None


def layout_name_for(fields: dict) -> str:
    """Preset name when preset-equal, else ``"custom:"`` + canonical JSON."""
    from opsr.dc.layout import custom_layout_name

    preset = preset_name_for(fields)
    if preset is not None:
        return preset
    return custom_layout_name(fields)


def validate_config(config: dict) -> dict:
    """Validate a FloorConfig; return a normalised deep copy."""
    if not isinstance(config, dict):
        raise ValueError("FloorConfig must be a JSON object")
    unknown = sorted(k for k in config
                     if k not in ("layout", "best_seller_frac", "zones",
                                  "crew", "day", "policy", "policy_params")
                     and not k.startswith("_"))
    if unknown:
        raise ValueError(f"unknown FloorConfig fields: {unknown}")
    if "layout" not in config:
        raise ValueError("FloorConfig needs a 'layout' object")
    fields = validate_layout(config["layout"])
    out = copy.deepcopy(default_floor_config())
    merged_layout = dict(out["layout"])
    from opsr.dc.layout import CUSTOM_FIELDS as _CUSTOM_FIELDS

    for key, value in config["layout"].items():
        if key in _CUSTOM_FIELDS:
            merged_layout[key] = value
    out["layout"] = merged_layout

    frac = config.get("best_seller_frac", None)
    if frac is not None:
        if isinstance(frac, bool) or not isinstance(frac, (int, float)):
            raise ValueError("best_seller_frac must be a number or null")
        if not 0.0 <= float(frac) <= 1.0:
            raise ValueError(
                f"best_seller_frac must be within 0..1 (got {frac})")
        out["best_seller_frac"] = float(frac)
    else:
        out["best_seller_frac"] = None

    zones = config.get("zones", None)
    if zones is not None:
        if (not isinstance(zones, list) or not zones
                or not all(_is_int(z) for z in zones)):
            raise ValueError("zones must be null or a non-empty list of "
                             "aisle indices")
        if sorted(zones) != list(zones) or len(set(zones)) != len(zones):
            raise ValueError("zones must be sorted aisle indices "
                             "without duplicates")
        n_aisles = int(fields["n_aisles"])
        for zone in zones:
            if not 1 <= zone < n_aisles:
                raise ValueError(
                    f"zone boundaries must satisfy 1 <= z < n_aisles "
                    f"({n_aisles}); got {zone}")
        out["zones"] = list(zones)
    else:
        out["zones"] = None

    crew = config.get("crew", {})
    if not isinstance(crew, dict):
        raise ValueError("crew must be an object")
    for role in ("pickers", "packers", "flex"):
        if role not in crew:
            raise ValueError(f"crew needs '{role}'")
        value = crew[role]
        if not _is_int(value):
            raise ValueError(f"crew.{role} must be an integer")
        low, high = CREW_BOUNDS[role]
        if not low <= value <= high:
            raise ValueError(
                f"crew.{role} must be within {low}..{high} (got {value})")
    out["crew"] = {role: crew[role] for role in ("pickers", "packers", "flex")}

    day = config.get("day", {})
    if not isinstance(day, dict):
        raise ValueError("day must be an object")
    from opsr.dc.scenarios import DC_FAMILIES

    family = day.get("family", "normal")
    if family not in DC_FAMILIES:
        raise ValueError(f"unknown day.family: {family!r}")
    seed = day.get("seed", 101)
    if not _is_int(seed) or not 0 <= seed <= 99999:
        raise ValueError("day.seed must be an integer 0..99999")
    demand = day.get("demand", 1.0)
    if isinstance(demand, bool) or not isinstance(demand, (int, float)):
        raise ValueError("day.demand must be a number")
    low, high = DEMAND_BOUNDS
    if not low <= float(demand) <= high:
        raise ValueError(
            f"day.demand must be within {low}..{high} (got {demand})")
    out["day"] = {"family": family, "seed": seed, "demand": float(demand)}

    policy = config.get("policy", "template")
    validate_policy_id(policy)
    out["policy"] = policy

    params = config.get("policy_params", {})
    if not isinstance(params, dict):
        raise ValueError("policy_params must be an object")
    from opsr.dc.programs import PARAM_BOUNDS_DC

    for key, value in params.items():
        if key not in PARAM_BOUNDS_DC:
            raise ValueError(f"unknown policy param: {key!r}")
        low, high, kind = PARAM_BOUNDS_DC[key]
        if kind == "int" and not _is_int(value):
            raise ValueError(f"policy_params.{key} must be an integer")
        if kind == "bool" and not isinstance(value, bool):
            raise ValueError(f"policy_params.{key} must be true or false")
        if kind == "float" and (
                isinstance(value, bool) or not isinstance(value, (int, float))):
            raise ValueError(f"policy_params.{key} must be a number")
        if kind != "bool" and not low <= float(value) <= high:
            raise ValueError(f"policy_params.{key} must be within "
                             f"{low}..{high} (got {value})")
    out["policy_params"] = dict(params)
    return out


def validate_policy_id(policy: str) -> str:
    """Check a policy id; return its generation number or '' (ValueError)."""
    if not isinstance(policy, str) or not policy:
        raise ValueError(f"unknown policy: {policy!r}")
    key = policy.strip().lower()
    if key in POLICY_IDS:
        return ""
    if key.startswith("ai_gen:"):
        tail = key[len("ai_gen:"):]
        if tail.isdigit() and int(tail) >= 0:
            return tail
        raise ValueError(
            f"unknown policy {policy!r}; use ai_gen:<generation number>")
    raise ValueError(
        f"unknown policy {policy!r}; use fifo|wave|template|ai|ai_gen:<k>")


def crew_overrides(crew: dict) -> dict:
    """Scenario overrides for a crew dict (Shift Stress Test semantics).

    Headcount below the base roster leaves via ``roster_remove`` (from the end
    of each roster block); headcount above arrives as temps at speed 0.85.
    Flex below 4 leaves from W18 downwards; flex above 4 arrives as flex
    temps (pick 0.9, pack 0.9, replenish 1.0).
    """
    from opsr.dc.rehearsal import staffing_overrides

    over = staffing_overrides(
        {}, {"pickers": int(crew["pickers"]), "packers": int(crew["packers"])})
    remove = list(over.get("roster_remove", []) or [])
    extra = list(over.get("extra_workers", []) or [])
    want_flex = int(crew["flex"])
    if want_flex < BASE_FLEX:
        remove.extend(FLEX_IDS[want_flex:BASE_FLEX])
    elif want_flex > BASE_FLEX:
        for _ in range(want_flex - BASE_FLEX):
            extra.append({
                "skills": {"pick": 0.9, "pack": 0.9, "replenish": 1.0},
                "speed": TEMP_SPEED,
            })
    if extra:
        over["extra_workers"] = extra
    elif "extra_workers" in over:
        over.pop("extra_workers", None)
    if remove:
        over["roster_remove"] = sorted(set(remove))
    else:
        over.pop("roster_remove", None)
    return over


def to_spec(config: dict) -> dict:
    """Translate a FloorConfig into a ``DCScenarioSpec`` dict (only path in)."""
    norm = validate_config(config)
    fields = validate_layout(norm["layout"])
    layout = layout_name_for(fields)
    day = norm["day"]
    overrides: dict = {}
    if day["demand"] != 1.0:
        overrides["demand_multiplier"] = float(day["demand"])
    if norm["best_seller_frac"] is not None:
        overrides["best_seller_frac"] = float(norm["best_seller_frac"])
    overrides.update(crew_overrides(norm["crew"]))
    # Picker zones travel as the scenario override "zones" (LAB-ZONES).
    if norm["zones"] is not None:
        overrides["zones"] = list(norm["zones"])
    return {"family": day["family"], "seed": int(day["seed"]),
            "layout": layout, "overrides": overrides}


def config_hash(config: dict) -> str:
    """Stable hash of a FloorConfig (result cache key)."""
    norm = validate_config(config)
    norm.pop("_fields", None)
    return hashlib.sha256(
        json.dumps(norm, sort_keys=True).encode("utf-8")).hexdigest()


def apply_patch(config: dict, patch: dict) -> dict:
    """Deep-merge a FloorConfig patch onto a config (validated)."""
    if not isinstance(patch, dict):
        raise ValueError("patch must be an object")
    merged = copy.deepcopy(config)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = copy.deepcopy(value)
    return validate_config(merged)


def ai_candidates() -> list[dict]:
    """All rows of the AI search candidates.jsonl (cached; [] if missing)."""
    global _CANDIDATES_CACHE
    if _CANDIDATES_CACHE is not None:
        return [dict(row) for row in _CANDIDATES_CACHE]
    rows: list[dict] = []
    try:
        text = AI_CANDIDATES_PATH.read_text(encoding="utf-8")
    except OSError:
        _CANDIDATES_CACHE = []
        return []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and isinstance(rec.get("source"), str):
            rows.append(rec)
    _CANDIDATES_CACHE = rows
    return [dict(row) for row in rows]


def policy_labels() -> list[dict]:
    """Policy list with labels for the presets route (generations incl.)."""
    policies = [
        {"id": "fifo", "label": "Simple rule (FIFO)"},
        {"id": "wave", "label": "Wave rule"},
        {"id": "template", "label": "Standard rule (template)"},
        {"id": "ai", "label": "AI rules (best evolved program)"},
    ]
    for row in sorted(ai_candidates(), key=lambda r: int(r.get("idx", 0))):
        idx = int(row.get("idx", 0))
        policies.append({"id": f"ai_gen:{idx}",
                         "label": f"AI generation {idx}"})
    return policies


def resolve_policy(policy: str, params_override: dict | None = None
                   ) -> tuple[str, str]:
    """Return (source, label) for a FloorLab policy id.

    ``ai`` is results/dc_main/llm_iterative/seed1/best_program.py;
    ``ai_gen:<k>`` is the ``source`` field of candidates.jsonl row ``idx==k``
    (generation 0 is the hand-written Standard rule the AI started from).
    ``params_override`` replaces the top-level PARAMS literal when the
    program exposes one.
    """
    key = (policy or "").strip().lower()
    if key in ("fifo", "wave", "template"):
        from opsr.dc.programs import PROGRAMS_DC

        table = {"fifo": ("FIFO_DC", "Simple rule (FIFO)"),
                 "wave": ("WAVE_DC", "Wave rule"),
                 "template": ("TEMPLATE_DC", "Standard rule (template)")}
        const, label = table[key]
        for want in (const, const.lower(), key):
            src = PROGRAMS_DC.get(want)
            if isinstance(src, str) and src.strip():
                return _with_params(src, params_override), label
        raise ValueError(f"unknown policy: {policy!r}")
    if key == "ai":
        try:
            src = AI_BEST_PATH.read_text(encoding="utf-8")
        except OSError:
            raise ValueError("AI rules are unavailable "
                             "(best_program.py not found)")
        if not src.strip():
            raise ValueError("AI rules are unavailable (empty program)")
        return _with_params(src, params_override), "AI rules (best evolved)"
    if key.startswith("ai_gen:"):
        tail = validate_policy_id(key)
        want = int(tail)
        for row in ai_candidates():
            try:
                idx = int(row.get("idx", -1))
            except (TypeError, ValueError):
                continue
            if idx == want:
                return (_with_params(str(row["source"]), params_override),
                        f"AI generation {want}")
        raise ValueError(f"unknown AI generation: {want} "
                         f"(candidates.jsonl has no idx {want})")
    validate_policy_id(policy)
    raise ValueError(f"unknown policy: {policy!r}")


def _with_params(source: str, params: dict | None) -> str:
    """Return source with its top-level PARAMS literal replaced (or as-is)."""
    if not params:
        return source
    import re

    literal = ("PARAMS = {"
               + ", ".join(f"{k!r}: {v!r}" for k, v in params.items()) + "}")
    new_source, n = re.subn(r"PARAMS\s*=\s*\{[^}]*\}", literal, source,
                            count=1, flags=re.DOTALL)
    if n:
        return new_source
    return literal + "\n" + source


def bounds() -> dict:
    """Bounds and choices for the presets route."""
    from opsr.dc.scenarios import DC_FAMILIES

    return {
        "layout": {
            "n_aisles": list(LAYOUT_BOUNDS["n_aisles"]),
            "bays_per_side": list(LAYOUT_BOUNDS["bays_per_side"]),
            "n_blocks": list(LAYOUT_BOUNDS["n_blocks"]),
            "depot": list(LAYOUT_BOUNDS["depot"]),
            "n_pack_stations": list(LAYOUT_BOUNDS["n_pack_stations"]),
            "n_docks": list(LAYOUT_BOUNDS["n_docks"]),
            "flow": ["U", "I"],
            "narrow": [False, True],
        },
        "crew": {role: list(span) for role, span in CREW_BOUNDS.items()},
        "demand": list(DEMAND_BOUNDS),
        "families": sorted(DC_FAMILIES),
        "seed": [0, 99999],
    }
