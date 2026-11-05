"""Tests for the wired improvement-loop defaults (run I2e, real AN2 sims).

Preset C with tiny day sets; mock Muse replies come from MOCK_REPLIES.
Standard library only; no API key is needed.
"""

import json
from types import SimpleNamespace

from opsr.lab import improve as imp
from opsr.lab import improve_deps as deps_mod
from opsr.lab import verify


def _confirmed(config):
    out = dict(config)
    rules = {name: (dict(node) if isinstance(node, dict) else node)
             for name, node in out["rules"].items()}
    for node in rules.values():
        if isinstance(node, dict):
            node["confirmed"] = True
    out["rules"] = rules
    return out


def _config():
    from opsr.lab.floor_config import model_hash, preset_config
    cfg = _confirmed(preset_config("C"))
    assert model_hash(cfg)
    return cfg


def _calibration(cfg):
    from opsr.lab.floor_config import model_hash
    return {"level": "checked", "proposals_allowed": True,
            "model_hash": model_hash(cfg),
            "knob": {"shelf_s_per_line": 9.0, "walk_m_per_s": 1.0}}


def _ideas_reply():
    expert = "The crew keeps orders moving."
    ideas = [
        {"lever": "slotting", "label": "slotting",
         "patch": {"rules": {"storage": {"method": "abc",
                                         "params": {"split": [30, 70]}}}},
         "explanation": expert},
        {"lever": "batching", "label": "batching",
         "patch": {"rules": {"cart": {"method": "k",
                                      "params": {"k": 2}}}},
         "explanation": expert},
        {"lever": "routing", "label": "routing",
         "patch": {"rules": {"walk": {"method": "s_shape",
                                      "params": {}}}},
         "explanation": expert},
        {"lever": "trucks", "label": "trucks",
         "patch": {"rules": {"release": {"method": "by_truck",
                                         "params": {}}}},
         "explanation": expert},
    ]
    return json.dumps({"ideas": ideas})


def _small_days(monkeypatch):
    monkeypatch.setitem(verify.DEFAULT_SIZES, "n_cal", 1)
    monkeypatch.setitem(verify.DEFAULT_SIZES, "n_train", 1)
    monkeypatch.setitem(verify.DEFAULT_SIZES, "n_held", 1)


def test_full_loop_preset_c(monkeypatch, capsys):
    """Real screening + verification on preset C with 1 day per type."""
    from opsr.lab import muse as muse_mod
    _small_days(monkeypatch)
    monkeypatch.setitem(muse_mod.MOCK_REPLIES, "ideas", [_ideas_reply()])
    deps_mod.clear_loop_cache()
    cfg = _config()
    cal = _calibration(cfg)
    gate = deps_mod.resolve(None).check_gate(cfg, cal)
    assert isinstance(gate, dict) and gate["proposals_allowed"] is True
    result = imp.run_improvement(cfg, cal, mode="mock")
    assert result["status"] == "done", result.get("why")
    assert result["counts"]["proposed"] == 12
    ideas = [i for r in result["rounds"] for i in r["ideas"]]
    expected = sum(1 for i in ideas
                   if i["status"] != "invalid" and
                   float(i["train"].get("wins", 0)) /
                   max(1, int(i["train"].get("n", 0) or 0)) >= 0.6)
    assert result["counts"]["screened"] == expected
    held = verify.day_sets(cfg)["held_out"]
    for opt in result["verified"]:
        rows = (opt.get("verify") or {}).get("rows", [])
        assert len(rows) == len(held) and len(rows) > 0
        assert (opt.get("verify") or {}).get("money"), opt["id"]
    stats = deps_mod.resolve(None).train_stats(cfg, cal)
    assert 0.0 <= stats["walking_share"] <= 1.0
    assert stats["median_lines"] > 0
    print("\ncounts=%s" % (result["counts"],))
    for opt in result["verified"]:
        money = (opt.get("verify") or {}).get("money", {}) or {}
        hpw = (money.get("hours_per_week", {}) or {}).get("point")
        print("verified id=%s practice=%s hours_per_week=%s"
              % (opt["id"], opt.get("practice"), hpw))
    with capsys.disabled():
        pass


def test_stub_override_still_wins():
    """An injected screen_many stub overrides the wired default."""
    marker = [{"id": "x", "train": {"late_orders": 0, "picker_hours": 0.0,
                                    "lead_p90_median": 0.0},
               "wins": 1, "n": 1, "d_late": 0, "d_ph_pct": 0.0,
               "d_p90": 0.0, "error": None}]
    deps = deps_mod.resolve(SimpleNamespace(
        screen_many=lambda config, proposals, calibration=None, **kw: marker))
    assert deps.screen_many({}, [], {}) == marker


def test_unwired_stubs_claim_nothing(monkeypatch):
    """ImportError fallbacks never report a win or a verification."""
    import sys
    import opsr.lab
    monkeypatch.setitem(sys.modules, "opsr.lab.verify", None)
    monkeypatch.delattr(opsr.lab, "verify", raising=False)
    deps_mod.clear_loop_cache()
    deps = deps_mod.resolve(None)
    cfg = {"schema": "floorlab-config-2", "rules": {}, "day": {},
           "orders": {}}
    cal = {"level": "checked", "proposals_allowed": True}
    rows = deps.screen_many(cfg, [{"id": "a", "patch": {}}], cal)
    assert rows and all(r["wins"] == 0 and r["error"] == "not wired"
                        for r in rows)
    vrows = deps.verify_many(cfg, [{"id": "a", "patch": {}}], cal)
    assert vrows and all(v["verified"] is False and
                         v["error"] == "not wired" for v in vrows)
