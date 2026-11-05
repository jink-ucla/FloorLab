"""GOAL_AB2: goal and goal_summary in the story bundle (stub improve results)."""

import copy

import pytest

from opsr.lab import goals
from opsr.lab import story_bundle as sb
from opsr.studio.story_schema import validate_story
from tests.test_story_bundle import _cal, _cfg_b, _ideas12, _money_full


def _row(day, dtype, cur, new, win=True):
    base = {"picker_hours": 14.0, "late_orders": 3, "lead_p90_min": 50.0,
            "walking_km": 30.0, "trips": 40, "on_truck": 56,
            "n_orders_due": 60, "walking_share": 0.5, "n_workers": 8,
            "cost_per_order": 5.0, "hours_per_100_orders": 25.0}
    return {"day": day, "type": dtype, "cur": {**base, **cur},
            "new": {**base, **new}, "win": win, "breaches": []}


def _rows(new, win=True, cur=None):
    out = []
    for dtype in ("march", "november", "off_sick", "monday_backlog"):
        for i in range(5):
            out.append(_row("%s:%d" % (dtype, 101 + i), dtype, cur or {},
                            new, win))
    return out


def _improve(rows, patch=None, breaches=None, extra=None):
    from opsr.lab.verify import _grid_marks
    patch = patch or {"rules": {"walk": {"method": "s_shape", "params": {},
                                         "from": "muse", "confirmed": False}}}
    ideas = _ideas12(rows)
    ideas[0]["patch"] = patch
    ideas[0]["verify"] = {"verified": True, "rows": rows,
                          "grid": _grid_marks(rows), "money": _money_full(),
                          "tests": {"t2": {"passed": not breaches,
                                           "breaches": breaches or []},
                                    "t4": {"late_only": False}}}
    out = {"status": "done", "gate": "checked",
           "rounds": [{"round": 1, "ideas": ideas[0:4]},
                      {"round": 2, "ideas": ideas[4:8]},
                      {"round": 3, "ideas": ideas[8:12]}],
           "verified": [{"id": "r1i1"}],
           "options": [{"id": "r1i1", "kind": "idea"}],
           "recommendation": {"kind": "idea", "id": "r1i1"},
           "textbook": {}, "counts": {}}
    out.update(extra or {})
    return out


def _doc(improve, goal, sid="A", levers=None, cfg=None, **kw):
    cfg = cfg or _cfg_b()
    cur = {"orders": [], "picks": [], "workers": []}
    return sb.assemble(cfg, _cal(), cur, cur, {}, improve=improve,
                       stage="improved", story_id=sid, title={"en": "T"},
                       site={"owner_name": "Sam", "wage_per_h": 22},
                       disclosure={"en": "d"}, goal=goal, levers=levers, **kw)


def test_walking_goal_and_summary():
    rows = _rows({"walking_km": 8.3})
    doc = _doc(_improve(rows), "walking", sid="A-walking",
               why="Items move closer.", source="muse")
    assert validate_story(doc) == []
    g = doc["goal"]
    assert g["id"] == "walking" and g["label"] == "Shorter walks"
    assert g["metric"] == "walking_km" and g["unit"] == "km"
    assert g["metric_label"] == "Walked a day"
    assert [x["id"] for x in g["levers"]] == ["storage", "cart", "walk",
                                              "zones"]
    assert [x["id"] for x in g["locked"]] == ["release", "pickup", "crew"]
    assert g["why"] == "Items move closer." and g["source"] == "muse"
    assert g["money_applies"] is False
    s = doc["goal_summary"]
    assert s["before"] == {"median": 30.0, "lo": 30.0, "hi": 30.0}
    assert s["after"] == {"median": 8.3, "lo": 8.3, "hi": 8.3}
    assert s["change_pct"] == -72.3
    assert (s["better_days"], s["days"]) == (20, 20)
    assert s["paid_hours_week"] is None
    assert s["claim"] == ("Walked a day: 30.0 -> 8.3 km (−72%), better "
                          "on 20 of 20 test days; no worse on late orders, "
                          "turnaround or picker-hours.")
    assert [g_["label"] for g_ in s["guards"]] == [
        "Late orders a day", "90% of orders ready within",
        "Picker-hours a day"]
    assert all(g_["ok"] for g_ in s["guards"])
    assert s["guards"][0]["before"] == "3" == s["guards"][0]["after"]


def test_claim_says_no_worse_only_for_guards_that_did_not_rise():
    rows = _rows({"walking_km": 20.0, "picker_hours": 14.2})
    s = _doc(_improve(rows), "walking", sid="A-walking")["goal_summary"]
    assert s["claim"].endswith("; no worse on late orders or turnaround.")
    ph = [g for g in s["guards"] if g["label"] == "Picker-hours a day"][0]
    assert ph["before"] == "14.0" and ph["after"] == "14.2" and ph["ok"]


def test_guard_ok_false_on_a_t2_breach():
    rows = _rows({"walking_km": 20.0})
    imp = _improve(rows, breaches=[{"day": None, "breach": "late_orders"}])
    s = _doc(imp, "walking", sid="A-walking")["goal_summary"]
    ok = {g["label"]: g["ok"] for g in s["guards"]}
    assert ok == {"Late orders a day": False,
                  "90% of orders ready within": True,
                  "Picker-hours a day": True}


def test_better_days_counts_row_wins():
    rows = _rows({"walking_km": 20.0})
    for r in rows[:5]:
        r["win"] = False
    s = _doc(_improve(rows), "walking", sid="A-walking")["goal_summary"]
    assert (s["better_days"], s["days"]) == (15, 20)
    assert "better on 15 of 20 test days" in s["claim"]


def test_everything_uses_picker_hours_headline():
    rows = _rows({"picker_hours": 12.0})
    doc = _doc(_improve(rows), "everything")
    assert validate_story(doc) == []
    g, s = doc["goal"], doc["goal_summary"]
    assert g["id"] == "everything" and g["money_applies"] is True
    assert g["source"] == "chosen"
    assert g["why"] == goals.detail_sentence("everything")
    assert [x["id"] for x in g["locked"]] == ["crew"]
    assert s["metric_label"] == "Picker-hours a day"
    assert s["claim"].startswith("Picker-hours a day: 14.0 -> 12.0 h")
    assert [x["label"] for x in s["guards"]] == [
        "Late orders a day", "90% of orders ready within"]


def test_labour_money_applies_and_crew_paid_hours():
    rows = _rows({"hours_per_100_orders": 20.0})
    assert _doc(_improve(rows), "labour")["goal"]["money_applies"] is True
    rows = _rows({"n_workers": 6})
    cfg = _cfg_b()
    doc = _doc(_improve(rows), "crew", cfg=cfg)
    s = doc["goal_summary"]
    assert s["unit"] == "count" and s["paid_hours_week"] is not None
    # 2 fewer people, B's paid shift is 8.5 h less a 30 min unpaid break.
    mix = sum(cfg["money"]["day_mix"].values())
    assert abs(mix - 1.0) < 1e-9
    days = cfg["money"].get("days_per_week", 5)
    assert s["paid_hours_week"] == round(2 * 8.0 * days, 1)
    assert "8 -> 6" in s["claim"] and "−25%" in s["claim"]
    assert validate_story(doc) == []
    cost = _doc(_improve(_rows({"cost_per_order": 4.0, "n_workers": 7})),
                "cost")
    assert cost["goal_summary"]["paid_hours_week"] is not None
    assert cost["goal_summary"]["claim"].startswith(
        "Cost per order: $5 -> $4 (")


def test_no_recommendation_gives_null_summary():
    improve = {"status": "done", "gate": "checked", "rounds": [],
               "verified": [], "options": [], "recommendation": None,
               "textbook": {}, "counts": {}}
    cur = {"orders": [], "picks": [], "workers": []}
    doc = sb.assemble(_cfg_b(), _cal(), cur, None, {}, improve=improve,
                      stage="improved", story_id="A-walking",
                      title={"en": "T"}, disclosure={"en": "d"},
                      goal="walking")
    assert doc["goal"]["id"] == "walking" and doc["goal_summary"] is None
    assert validate_story(doc) == []


def test_crew_change_row():
    cfg = _cfg_b()
    patch = goals.crew_patch(cfg, {"pickers": 4, "packers": 2})
    patch["rules"] = {"walk": {"method": "s_shape", "params": {},
                               "from": "muse", "confirmed": False}}
    changes, _moves, _ = sb._changes_of(cfg, patch, {"rows": []})
    kinds = [c["kind"] for c in changes]
    assert kinds == ["routing", "crew"]
    row = changes[-1]
    assert row["rule"] == "crew" and row["truck"] is None
    assert row["text"] == {"en": "Crew size: 6 pickers + 2 packers -> "
                                 "4 pickers + 2 packers"}
    assert row["from_short"] == {"en": "6 pickers + 2 packers"}
    assert row["to_short"] == {"en": "4 pickers + 2 packers"}
    assert row["practice"] == {"en": "smaller crew"}
    assert row["effort_h"] == 0.0 and row["note"] is None
    # pickup rows come after the crew row.
    patch["carriers"] = [{"name": "Truck", "pickup": "17:00"}]
    kinds = [c["kind"] for c in sb._changes_of(cfg, patch, {})[0]]
    assert kinds == ["routing", "crew", "pickup"]
    # no crew row when the head count is unchanged
    same = {"people": copy.deepcopy(cfg["people"])}
    assert sb._changes_of(cfg, same, {})[0] == []


def test_crew_change_row_in_a_valid_bundle():
    cfg = _cfg_b()
    patch = goals.crew_patch(cfg, {"pickers": 5, "packers": 2})
    rows = _rows({"n_workers": 7})
    doc = _doc(_improve(rows, patch=patch), "crew", cfg=cfg)
    assert validate_story(doc) == []
    opt = doc["options"][0]
    assert [c["kind"] for c in opt["changes"]] == ["crew"]


@pytest.mark.parametrize("sid", ["A-walking", "D-crew", "C-labour"])
def test_variant_ids_validate_and_get_gallery_disclosure(sid):
    cur = {"orders": [], "picks": [], "workers": []}
    doc = sb.assemble(_cfg_b(), _cal(), cur, None, {}, stage="current",
                      story_id=sid, title={"en": "T"}, goal="everything")
    assert doc["story_id"] == sid
    assert doc["disclosure"] == {"en": "Example floor."}
    assert validate_story(doc) == []
    doc["disclosure"] = None
    assert any("null disclosure" in e for e in validate_story(doc))


def test_variant_id_reconstruction_source():
    cur = {"orders": [], "picks": [], "workers": []}
    for sid, want in (("A-walking", "reconstruction"), ("A", "reconstruction")):
        doc = sb.assemble(_cfg_b(), _cal(), cur, None, {}, stage="current",
                          story_id=sid, title={"en": "T"})
        if "owner_orders" in doc["numbers"]:
            assert doc["numbers"]["owner_orders"]["source"] in (
                want, "owner")


@pytest.mark.parametrize("sid", ["own-12345678", "fixture", "fixture_live",
                                 "B", "own-abcdef01"])
def test_other_ids_still_validate(sid):
    cur = {"orders": [], "picks": [], "workers": []}
    doc = sb.assemble(_cfg_b(), _cal(), cur, None, {}, stage="current",
                      story_id=sid, title={"en": "T"},
                      disclosure={"en": "d"})
    assert validate_story(doc) == []


def test_bad_ids_are_rejected():
    cur = {"orders": [], "picks": [], "workers": []}
    doc = sb.assemble(_cfg_b(), _cal(), cur, None, {}, stage="current",
                      story_id="A", title={"en": "T"}, disclosure={"en": "d"})
    for bad in ("a-walking", "AB", "A-", "A-Walk", "own-xyz", "A-walking-x"):
        doc["story_id"] = bad
        assert any("unknown story id" in e for e in validate_story(doc)), bad
        assert not sb._STORY_ID_RE.match(bad), bad
    for good in ("A", "A-walking", "own-0123abcd", "fixture"):
        assert sb._STORY_ID_RE.match(good), good


def test_bundles_without_the_new_fields_validate():
    cur = {"orders": [], "picks": [], "workers": []}
    doc = sb.assemble(_cfg_b(), _cal(), cur, cur, {}, improve=_improve(
        _rows({"walking_km": 20.0})), stage="improved", story_id="fixture",
        title={"en": "T"}, disclosure={"en": "d"})
    assert "goal" not in doc and "goal_summary" not in doc
    assert validate_story(doc) == []


def test_schema_checks_the_shape_of_the_new_fields():
    doc = _doc(_improve(_rows({"walking_km": 20.0})), "walking",
               sid="A-walking")
    assert validate_story(doc) == []
    bad = copy.deepcopy(doc)
    bad["goal"]["id"] = "teleport"
    assert any("goal id" in e for e in validate_story(bad))
    bad = copy.deepcopy(doc)
    bad["goal"]["levers"] = ["storage"]
    assert any("goal.levers" in e for e in validate_story(bad))
    bad = copy.deepcopy(doc)
    del bad["goal"]["money_applies"]
    assert any("money_applies" in e for e in validate_story(bad))
    bad = copy.deepcopy(doc)
    del bad["goal_summary"]["claim"]
    assert any("goal_summary missing key: claim" in e
               for e in validate_story(bad))
    bad = copy.deepcopy(doc)
    bad["goal_summary"] = None
    assert validate_story(bad) == []
    bad["goal_summary"] = "x"
    assert any("goal_summary" in e for e in validate_story(bad))


def test_top_keys_do_not_list_the_new_fields():
    from opsr.studio.story_schema import TOP_KEYS
    assert "goal" not in TOP_KEYS and "goal_summary" not in TOP_KEYS


def test_prepare_story_validates_goal_and_levers():
    cfg = _cfg_b()
    answers = {"period": "march",
               "capacity": {"metric": "orders_per_day", "value": 60,
                            "kind": "rough"}}
    args = {"config": cfg, "answers": answers, "improve": False}

    def prep(**extra):
        return sb.prepare_story({**args, **extra}, None)

    assert prep()["goal"] == "everything"
    assert prep(goal="walking", levers=["walk"])["goal"] == "walking"
    for bad in ({"goal": "teleport"}, {"goal": "walking", "levers": []},
                {"goal": "walking", "levers": ["crew"]},
                {"goal": "everything", "levers": ["walk"]}):
        with pytest.raises(ValueError):
            prep(**bad)
