"""Stubs for the MS1 improvement-loop tests (mock Muse + fake AN2/W1).

Standard library only. Never touches the network.
"""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace


def base_rules():
    """Common-way rules."""
    return {
        "schema": "floorlab-rules-1",
        "storage": {"method": "by_arrival", "params": {}, "from": "default",
                    "confirmed": False},
        "cart": {"method": "one", "params": {}, "from": "default",
                 "confirmed": False},
        "walk": {"method": "as_printed",
                 "params": {"print_order": "item_code"},
                 "from": "default", "confirmed": False},
        "zones": {"method": "free", "params": {}, "from": "default",
                  "confirmed": False},
        "release": {"method": "on_arrival", "params": {}, "from": "default",
                    "confirmed": False},
    }


def make_config():
    """Minimal floor config for the loop."""
    return {
        "schema": "floorlab-config-2",
        "rules": base_rules(),
        "carriers": [{"name": "Truck", "pickup": "16:00"}],
        "money": {"wage_per_hour": 20, "days_per_week": 5},
        "day": {"ref": "march:1"},
    }


def make_calibration(model_hash="base-hash"):
    """Gate calibration at checked level."""
    return {"level": "checked", "proposals_allowed": True,
            "model_hash": model_hash}


def idea_node(rule, method, params=None):
    """One whole rule object for an idea patch."""
    return {"method": method, "params": dict(params or {}),
            "from": "muse", "confirmed": False}


def reply_text(ideas):
    """Encode a Muse ideas reply."""
    return json.dumps({"ideas": ideas})


class StubMuse:
    """Canned ideas replies (3 rounds x 4 ideas); records prompts."""

    def __init__(self, rounds=None, error=False):
        self.rounds = list(rounds) if rounds is not None else []
        self.error = error
        self.prompts = []
        self.calls = 0

    def __call__(self, role, system, user, *, session="anon",
                 config_hash="", mode=None, client=None):
        self.calls += 1
        self.prompts.append({"role": role, "system": system, "user": user})
        if self.error:
            return SimpleNamespace(text="", role=role, mode="mock",
                                   cached=False, usd=0.0,
                                   error="muse failed", note="", key="")
        idx = min(self.calls - 1, len(self.rounds) - 1) \
            if self.rounds else 0
        text = self.rounds[idx] if self.rounds else reply_text([])
        return SimpleNamespace(text=text, role=role, mode="mock",
                               cached=False, usd=0.0, error=None,
                               note="", key="")


class StubDeps:
    """Fake AN2/W1/E1a/M1a surface with counters."""

    def __init__(self, muse=None, *, gate="checked", model_hash="base-hash",
                 train=None, screen=None, verify=None, textbook_pass=True,
                 textbook_id="tb-s-shape", due=400):
        self.muse = muse or StubMuse()
        self.gate_level = gate
        self.base_hash = model_hash
        self.train = dict(train or {})
        self.screen = dict(screen or {})
        self.verify_map = dict(verify or {})
        self.textbook_pass = textbook_pass
        self.textbook_id = textbook_id
        self.due = due
        self.screen_calls = 0
        self.verify_calls = 0
        self.verify_kwargs = []
        self.day_sets_calls = 0
        self.fail_verify = False

    # -- gate / days -----------------------------------------------------
    def check_gate(self, config, calibration):
        if self.gate_level in ("not_checked", "failed"):
            exc = Exception("gate closed: %s" % self.gate_level)
            exc.level = self.gate_level  # type: ignore[attr-defined]
            exc.message = str(exc)  # type: ignore[attr-defined]
            raise exc
        cal = calibration if isinstance(calibration, dict) else {}
        if cal.get("model_hash", self.base_hash) != self.base_hash:
            exc = Exception("floor changed since the check")
            exc.level = self.gate_level  # type: ignore[attr-defined]
            exc.message = str(exc)  # type: ignore[attr-defined]
            raise exc
        return {"level": self.gate_level, "proposals_allowed": True,
                "model_hash": self.base_hash}

    def day_sets(self, config):
        self.day_sets_calls += 1
        return {"train": ["march:%d" % i for i in range(1, 9)],
                "verify": ["november:%d" % i for i in range(1, 21)]}

    def train_stats(self, config):
        stats = {"top20_share": 0.6, "top10_share": 0.4,
                 "median_lines": 2.0, "small_share": 0.5,
                 "picks_per_aisle": 2.0, "wait_share": 0.1,
                 "zone_imbalance": 1.5, "walking_share": 0.5,
                 "late_orders": 5, "walking_km": 8.0,
                 "picker_hours_per_day": 20.0,
                 "synthetic_demand": False, "no_times": False}
        stats.update(self.train)
        return stats

    def train_due(self, config):
        return self.due

    # -- muse ------------------------------------------------------------
    def call_muse(self, role, system, user, *, session="anon",
                  config_hash="", mode=None, client=None):
        if mode == "off":
            return SimpleNamespace(text="", role=role, mode="mock",
                                   cached=False, usd=0.0,
                                   error="muse off", note="", key="")
        return self.muse(role, system, user, session=session,
                         config_hash=config_hash, mode=mode, client=client)

    # -- hashing / patches -----------------------------------------------
    def model_hash(self, config):
        rules = (config or {}).get("rules", {}) if isinstance(config, dict) else {}
        cars = (config or {}).get("carriers", []) if isinstance(config, dict) else []
        canon = json.dumps({"rules": rules, "carriers": cars}, sort_keys=True)
        import hashlib
        short = hashlib.sha256(canon.encode()).hexdigest()[:8]
        base_canon = json.dumps({"rules": base_rules(),
                                 "carriers": [{"name": "Truck",
                                               "pickup": "16:00"}]},
                                sort_keys=True)
        if canon == base_canon:
            return self.base_hash
        return "hash-%s" % short

    def apply_patch(self, config, patch):
        out = copy.deepcopy(config)
        for key, value in (patch or {}).items():
            if key == "rules":
                sub = dict(out.get("rules", {}))
                for rk, rv in (value or {}).items():
                    sub[rk] = copy.deepcopy(rv)
                out["rules"] = sub
            else:
                out[key] = copy.deepcopy(value)
        return out

    def one_off(self, config, patch):
        return {"items_moved": 0, "changed_rules": 1, "training_only": True}

    def change_lines(self, base, new):
        out = []
        for rule in ("storage", "cart", "walk", "zones", "release"):
            before = (base or {}).get(rule, {})
            after = (new or {}).get(rule, {})
            if before.get("method") != after.get("method") or \
                    before.get("params", {}) != after.get("params", {}):
                out.append({"rule": rule, "label": rule,
                            "from_text": str(before.get("method")),
                            "to_text": str(after.get("method")),
                            "from_short": str(before.get("method")),
                            "to_short": str(after.get("method")),
                            "practice": ""})
        return out

    # -- screen / verify ---------------------------------------------------
    def screen_many(self, config, proposals, **kwargs):
        self.screen_calls += 1
        rows = []
        for prop in proposals or []:
            pid = prop.get("id")
            preset = self.screen.get(pid, {})
            rows.append({"id": pid,
                         "train": {"late_orders": 0, "picker_hours": 0.0,
                                   "lead_p90_median": 0.0},
                         "wins": preset.get("wins", 5),
                         "n": preset.get("n", 8),
                         "d_late": preset.get("d_late", -3),
                         "d_ph_pct": preset.get("d_ph_pct", -0.1),
                         "d_p90": preset.get("d_p90", -2.0),
                         "error": None})
        return rows

    def _verify_for(self, pid, preset):
        return {"id": pid, "level": "checked",
                "verified": preset.get("verified", True),
                "recommend": "proposal", "reason": "fewer late orders",
                "tests": preset.get("tests", {
                    "t1": {"passed": True},
                    "t2": {"passed": True, "breaches": []},
                    "t3": {"result": preset.get("t3", "beats"),
                           "d_late": -3, "d_ph_pct": -0.1},
                    "t4": {"passed": True}}),
                "rows": [], "grid": [],
                "across": {"late_orders": {"cur": 10, "new": 7, "delta": -3}},
                "money": {"hours_per_week": {"point": 5, "low": 4, "high": 6}},
                "sensitivity": None, "sentences": [], "error": None}

    def verify_many(self, config, proposals, calibration=None, **kwargs):
        self.verify_calls += 1
        self.verify_kwargs.append(dict(kwargs))
        if self.fail_verify:
            raise RuntimeError("verify down")
        out = []
        for prop in proposals or []:
            pid = prop.get("id")
            if pid == self.textbook_id or str(pid).startswith("tb-"):
                out.append(self._verify_for(
                    pid, {"verified": self.textbook_pass,
                          "t3": "beats"}))
                continue
            out.append(self._verify_for(pid, self.verify_map.get(pid, {})))
        return out

    def best_textbook(self, config, calibration=None):
        patch = {"rules": dict(base_rules())}
        patch["rules"]["walk"] = idea_node("walk", "s_shape", {})
        return {"id": self.textbook_id, "title": "textbook rule",
                "patch": patch, "origin": "textbook",
                "practice": "textbook rule",
                "one_off": {"items_moved": 0, "changed_rules": 1,
                            "training_only": True}}
