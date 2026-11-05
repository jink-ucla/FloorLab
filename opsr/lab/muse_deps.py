"""Lazy dependencies for Muse intake backends (FloorLab v4, M1b).

Every attribute is imported lazily so missing runs' modules do not
break intake. ``DEFAULT`` is the production mapping.
"""

from __future__ import annotations


class _Deps:
    """Dependency bundle; each method imports its target on first use."""

    def default_config(self) -> dict:
        """Preset A config (fresh normalized copy)."""
        from opsr.lab.floor_config import preset_config
        return preset_config("A")

    def preset(self, pid: str) -> dict:
        """Preset config for family pid."""
        from opsr.lab.floor_config import preset_config
        return preset_config(pid)

    def bounds(self) -> dict:
        """Owner-facing bounds table."""
        from opsr.lab.floor_config import floor_bounds
        return floor_bounds()

    def validate(self, cfg: dict) -> dict:
        """Validate a FloorConfig; return normalized copy."""
        from opsr.lab.floor_config import validate_floor_config
        return validate_floor_config(cfg)

    def apply_patch(self, cfg: dict, patch: dict) -> dict:
        """Merge a patch onto a config, then validate."""
        from opsr.lab.floor_config import apply_floor_patch
        return apply_floor_patch(cfg, patch)

    def config_hash(self, cfg: dict) -> str:
        """sha256 hex of the canonical config."""
        from opsr.lab.floor_config import floor_hash
        return floor_hash(cfg)

    def common_way(self) -> dict:
        """Deep copy of COMMON_WAY rules."""
        from opsr.work.rules import default_rules
        return default_rules()

    def rule_lines(self, rules: dict, floor: dict | None = None) -> list:
        """Plain-word rule lines for a rules object."""
        from opsr.work.cards import rule_lines
        if floor is None:
            return rule_lines(rules)
        return rule_lines(rules, floor=floor)

    def geometry(self, cfg: dict) -> dict:
        """Drawing geometry for a floor."""
        from opsr.lab.floor_config import floor_geometry
        return floor_geometry(cfg)

    def guess_mapping(self, columns: list) -> dict:
        """Heuristic column mapping."""
        from opsr.dc.orders_csv import guess_mapping  # type: ignore
        return guess_mapping(columns)


DEFAULT = _Deps()
