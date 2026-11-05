"""Run I4: Muse prompt limits, parsing, fallback sentences, funnel hours (mock only)."""
import json

from opsr.lab import improve as imp
from opsr.lab import muse as muse_mod
from opsr.lab import story_bundle as sb


def _cfg_c():
    from opsr.lab.floor_config import preset_config
    return preset_config("C")


def test_prompt_c_states_limits_and_no_digits_and_no_refs():
    cfg = _cfg_c()
    base = dict(cfg.get("rules", {}))
    system, user = imp._prompt_for(1, {"en": "Slow."}, base, [], cfg)
    blob = system + "\n" + user
    assert "at most 2" in blob
    assert "no digits" in blob
    low = blob.lower()
    for word in ("verified", "verify", "held-out", "heldout", "november:", "march:",
                 "fewer late orders", "no gain"):
        assert word not in low, word
    assert "by_category" in blob
    assert "Never repeat" in blob


def test_parse_fenced_and_leading_sentence():
    reply = muse_mod.MOCK_REPLIES["ideas"][0]
    assert len(imp._parse_ideas(reply)) == 4
    fenced = "```json\n" + reply + "\n```"
    assert len(imp._parse_ideas(fenced)) == 4
    with_sentence = "Here are four ideas:\n" + reply
    assert len(imp._parse_ideas(with_sentence)) == 4


def test_each_mock_reply_parses_to_four():
    for reply in muse_mod.MOCK_REPLIES["ideas"]:
        assert len(imp._parse_ideas(reply)) == 4


def test_digit_explanation_gets_code_sentence():
    from tests.improve_stubs import idea_node, base_rules, make_config
    base = base_rules()
    patch = {"rules": {"storage": idea_node("storage", "abc", {"split": [30, 70]})}}
    status, code, norm, changed = imp._validate_idea(
        patch, base_rules=base, base_hash="h", textbook_hash="t",
        seen_hashes=[], config=make_config(),
        deps=__import__("opsr.lab.improve_deps", fromlist=["resolve"]).resolve(None))
    assert status == "ok"
    fb = imp._fallback_explanation(changed, norm)
    assert fb["source"] == "template"
    assert "Muse" not in fb["en"]
    assert fb["en"] == "Best-sellers sit nearest packing, so most trips stay short."
    assert not any(ch.isdigit() for ch in fb["en"])
    # two changed rules join first two sentences
    patch2 = {"rules": {"storage": idea_node("storage", "abc", {"split": [30, 70]}),
                        "walk": idea_node("walk", "s_shape", {})}}
    status2, _, norm2, changed2 = imp._validate_idea(
        patch2, base_rules=base, base_hash="h", textbook_hash="t",
        seen_hashes=[], config=make_config(),
        deps=__import__("opsr.lab.improve_deps", fromlist=["resolve"]).resolve(None))
    assert status2 == "ok"
    fb2 = imp._fallback_explanation(changed2, norm2)
    assert "Best-sellers" in fb2["en"] and "set path" in fb2["en"]


def _money(pt, lo, hi):
    return {"hours_per_week": {"point": pt, "low": lo, "high": hi},
            "usd_per_year": {"point": 100.0, "low": 80.0, "high": 120.0},
            "not_priced": {}}


def test_two_verified_ideas_show_different_hours():
    from opsr.lab.floor_config import preset_config
    cfg = preset_config("B")
    for node in (cfg.get("rules") or {}).values():
        if isinstance(node, dict):
            node["confirmed"] = True
    rows = [{"day": "march:101", "type": "march",
             "cur": {"picker_hours": 14.0}, "new": {"picker_hours": 12.0},
             "win": True, "breaches": []}]
    from opsr.lab.verify import _grid_marks
    grid = _grid_marks(rows)
    ideas = [
        {"id": "r1i1", "round": 1, "practice": "A", "status": "verified",
         "reason": None, "explanation": {"en": "The crew walks less."},
         "patch": {}, "verify": {"verified": True, "rows": rows, "grid": grid,
                                 "money": _money(8.0, 7.0, 10.0),
                                 "tests": {"t4": {"late_only": False}}}},
        {"id": "r1i2", "round": 1, "practice": "B", "status": "verified",
         "reason": None, "explanation": {"en": "The crew walks less."},
         "patch": {}, "verify": {"verified": True, "rows": rows, "grid": grid,
                                 "money": _money(50.0, 46.0, 52.0),
                                 "tests": {"t4": {"late_only": False}}}},
    ]
    improve = {"status": "done", "rounds": [{"round": 1, "ideas": ideas}],
               "verified": [{"id": "r1i1"}, {"id": "r1i2"}],
               "options": [{"id": "r1i1", "kind": "idea"}, {"id": "r1i2", "kind": "idea"}],
               "recommendation": {"kind": "idea", "id": "r1i1"},
               "textbook": {}, "counts": {}}
    cal = {"level": "checked", "proposals_allowed": True, "model_hash": "x",
           "knob": {"shelf_s_per_line": 9.0, "walk_m_per_s": 1.0},
           "checked_metrics": []}
    cur = {"orders": [], "picks": [], "workers": []}
    doc = sb.assemble(cfg, cal, cur, cur, {}, improve=improve,
                      stage="improved", story_id="fixture",
                      title={"en": "T"},
                      site={"owner_name": "Sam", "wage_per_h": 22},
                      disclosure={"en": "d"})
    f = {i["id"]: i for i in doc["funnel"]["ideas"]}
    assert f["r1i1"]["hours_week"] != f["r1i2"]["hours_week"]
    assert f["r1i1"]["hours_week"] == "hours_week_r1i1"
    t1 = doc["numbers"][f["r1i1"]["hours_week"]]["text"]
    t2 = doc["numbers"][f["r1i2"]["hours_week"]]["text"]
    assert t1 != t2
