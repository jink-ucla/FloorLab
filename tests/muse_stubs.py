"""Stubs for Muse intake deps (M1b tests). Standard library only."""

from __future__ import annotations

import copy
import hashlib
import json


def _base_cfg():
    from opsr.lab.floor_config import preset_config
    return preset_config("A")


class StubDeps:
    """Lightweight stand-in for muse_deps.DEFAULT."""

    def __init__(self):
        self.calls = []

    def default_config(self):
        return _base_cfg()

    def preset(self, pid):
        from opsr.lab.floor_config import preset_config
        return preset_config(pid)

    def bounds(self):
        from opsr.lab.floor_config import floor_bounds
        return floor_bounds()

    def validate(self, cfg):
        from opsr.lab.floor_config import validate_floor_config
        return validate_floor_config(cfg)

    def apply_patch(self, cfg, patch):
        from opsr.lab.floor_config import apply_floor_patch
        return apply_floor_patch(cfg, patch)

    def config_hash(self, cfg):
        return hashlib.sha256(json.dumps(
            cfg, sort_keys=True).encode()).hexdigest()

    def common_way(self):
        try:
            from opsr.work.rules import default_rules
            return default_rules()
        except ImportError:
            return {"storage": {"method": "by_arrival", "params": {},
                                "from": "default", "confirmed": False}}

    def rule_lines(self, rules, floor=None):
        try:
            from opsr.work.cards import rule_lines
            if floor is None:
                return rule_lines(rules)
            return rule_lines(rules, floor=floor)
        except Exception:
            return [{"rule": r, "text": "%s line" % r}
                    for r in ("storage", "cart", "walk", "zones", "release")]

    def geometry(self, cfg):
        try:
            from opsr.lab.floor_config import floor_geometry
            return floor_geometry(cfg)
        except Exception:
            return {"stub": True}

    def guess_mapping(self, columns):
        norm = {}
        for col in columns:
            name = col.get("name") if isinstance(col, dict) else str(col)
            key = "".join(c for c in str(name).lower() if c.isalnum())
            norm[key] = name
        table = {"order_id": ["invoice", "order"], "time": ["invoicedate"],
                 "sku": ["stockcode", "sku"], "qty": ["quantity", "qty"],
                 "description": ["description"],
                 "customer": ["customerid", "customer"]}
        out = {}
        for target, keys in table.items():
            for k in keys:
                if k in norm:
                    out[target] = norm[k]
                    break
        return out


STUB = StubDeps()
