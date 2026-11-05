"""GOAL_AB1: the goal-scoped improvement loop (stub screen/verify, stub Muse)."""

import copy
import hashlib
import json

import pytest

from opsr.lab import goals
from opsr.lab import improve as imp
from opsr.lab import improve_deps as dm
from opsr.lab import verify
from tests.improve_stubs import (StubDeps, StubMuse, base_rules, idea_node,
                                 make_calibration, make_config, reply_text)


def _p(name, role, only_on=None):
    return {"name": name, "role": role, "tenure_days": 100, "rate": 1.0,
            "temp": only_on is not None, "only_on": only_on}


PEOPLE = [_p("P1", "picker"), _p("P2", "picker"), _p("P3", "picker"),
          _p("Tmp", "picker", ["november"]), _p("K1", "packer"),
          _p("K2", "packer")]


def _config(people=None):
    cfg = make_config()
    cfg["people"] = copy.deepcopy(people if people is not None else PEOPLE)
    return cfg


class GoalDeps(StubDeps):
    """StubDeps that sees people, records goal kwargs and d_metric presets."""

    def __init__(self, *a, d_metric=None, **kw):
        super().__init__(*a, **kw)
        self.d_metric = dict(d_metric or {})
        self.screen_kwargs = []
        self.verified_ids = []

    def model_hash(self, config):
        if (config or {}).get("people", PEOPLE) != PEOPLE:
            canon = json.dumps({k: (config or {}).get(k) for k in
                                ("rules", "carriers", "people")},
                               sort_keys=True)
            return "hash-" + hashlib.sha256(canon.encode()).hexdigest()[:8]
        return super().model_hash(config)

    def screen_many(self, config, proposals, **kwargs):
        self.screen_kwargs.append(dict(kwargs))
        rows = super().screen_many(config, proposals, **kwargs)
        for row in rows:
            row["d_metric"] = self.d_metric.get(row["id"], -0.1)
        return rows

    def verify_many(self, config, proposals, calibration=None, **kwargs):
        self.verified_ids.extend(p.get("id") for p in proposals or [])
        return super().verify_many(config, proposals, calibration, **kwargs)


def _idea(rule, method, params=None, **extra):
    patch = {"rules": {rule: idea_node(rule, method, params)}}
    patch.update(extra)
    return {"lever": rule, "label": "%s %s" % (rule, method), "patch": patch,
            "explanation": "The crew keeps orders moving."}


def _raw(label, patch):
    return {"lever": "x", "label": label, "explanation": "x", "patch": patch}


def _run(ideas, goal, levers=None, deps=None, config=None):
    muse = StubMuse(rounds=[reply_text(ideas)])
    deps = deps or GoalDeps()
    deps.muse = muse
    result = imp.run_improvement(config or _config(),
                                 make_calibration(deps.base_hash),
                                 deps=deps, goal=goal, levers=levers)
    return result, deps, muse


def _first_round(result):
    return result["rounds"][0]["ideas"]


def test_off_goal_patch_is_rejected_and_never_prompted():
    ideas = [
        _idea("release", "by_truck"),
        _idea("storage", "abc", {"split": [30, 70]}),
        _raw("pickup", {"carriers": [{"name": "Truck", "pickup": "16:30"}]}),
        _raw("crew", {"crew": {"pickers": 2, "packers": 1}}),
    ]
    result, deps, muse = _run(ideas, "walking")
    got = _first_round(result)
    for k in (0, 2, 3):
        assert got[k]["status"] == "invalid"
        assert got[k]["reason"]["en"] == "not part of this goal"
    assert got[1]["status"] != "invalid"
    assert all("not part of this goal" not in p["user"] + p["system"]
               for p in muse.prompts)


def test_unchanged_whole_rule_objects_are_ignored():
    patch = {"rules": {"release": idea_node("release", "on_arrival"),
                       "storage": idea_node("storage", "abc",
                                            {"split": [30, 70]})}}
    result, _, _ = _run([_raw("s", patch)], "walking")
    assert _first_round(result)[0]["status"] != "invalid"


def test_everything_fails_crew_as_today():
    ideas = [_raw("crew", {"crew": {"pickers": 2, "packers": 1}}),
             _raw("crew2", {"rules": {"walk": idea_node("walk", "s_shape")},
                            "crew": {"pickers": 2, "packers": 1}})]
    result, _, _ = _run(ideas, "everything")
    got = _first_round(result)
    assert got[0]["reason"]["en"] == "invalid change"
    assert got[1]["reason"]["en"] == "not allowed"


def test_walking_prompt_lists_only_its_rules():
    system, user = imp._prompt_for(
        1, {"en": "diag"}, base_rules(), [], _config(), goal="walking",
        levers=("storage", "cart", "walk", "zones"))
    assert ("Goal: Shorter walks (how far your people move "
            "(movement radius)). Change only: Where items live, Orders per "
            "cart, Walking order, Who works where. Keep everything else "
            "exactly as it is.") in user
    assert "- storage.abc" in user and "- cart.k" in user
    assert "- release." not in user
    assert "pickup" not in user and "carriers" not in user
    assert "crew" not in user.lower()
    assert system.endswith("Patches hold whole rule objects only.")


def test_narrowed_levers_scope_the_prompt():
    _, user = imp._prompt_for(1, {"en": "d"}, base_rules(), [], _config(),
                              goal="walking", levers=("walk",))
    assert "Change only: Walking order." in user
    assert "- storage." not in user and "- walk." in user


def test_crew_prompt_lines():
    system, user = imp._prompt_for(
        1, {"en": "d"}, base_rules(), [], _config(), goal="crew",
        levers=goals.resolve_levers("crew"))
    assert system.endswith(
        "Patches hold whole rule objects and crew sizes only.")
    assert ('A crew change is {"crew": {"pickers": P, "packers": K}} next to '
            '"rules" in the patch: pickers 1..P, packers 1..K, fewer people '
            'in total.') in user
    assert ("Fewer people alone makes orders late; put a crew change in the "
            "same idea as a rule change that frees time.") in user
    assert ("Zones k must stay at most the number of pickers after the crew "
            "change.") in user
    assert "smaller crew lowers cost" not in user
    system, user = imp._prompt_for(
        1, {"en": "d"}, base_rules(), [], _config(), goal="cost",
        levers=goals.resolve_levers("cost"))
    assert system.endswith("Patches hold whole rule objects, carrier pickups "
                           "and crew sizes only.")
    assert ("On days without overtime or late orders only a smaller crew "
            "lowers cost per order.") in user
    assert "a pickup change is" in user


def test_crew_idea_becomes_people_patch():
    idea = _raw("smaller crew",
                {"rules": {"walk": idea_node("walk", "s_shape")},
                 "crew": {"pickers": 2, "packers": 1}})
    result, _, _ = _run([idea], "crew")
    got = _first_round(result)[0]
    assert got["status"] != "invalid", got["reason"]
    assert "crew" not in got["patch"]
    assert [p["name"] for p in got["patch"]["people"]] == [
        "P1", "P2", "Tmp", "K1"]
    assert set(got["patch"]) == {"rules", "people"}
    assert "smaller crew" in got["practice"]
    only = _raw("c", {"crew": {"pickers": 3, "packers": 1}})
    result, _, _ = _run([only], "crew")
    assert _first_round(result)[0]["status"] != "invalid"


def test_crew_bounds_and_change_cap():
    bad = [{"pickers": 4, "packers": 1}, {"pickers": 3, "packers": 2},
           {"pickers": 0, "packers": 1}, {"pickers": 3, "packers": 1.5}]
    result, _, _ = _run([_raw("c%d" % i, {"crew": crew})
                         for i, crew in enumerate(bad)], "crew")
    assert all(i["reason"]["en"] == "invalid change"
               for i in _first_round(result))
    four = {"rules": {
        "storage": idea_node("storage", "abc", {"split": [30, 70]}),
        "cart": idea_node("cart", "k", {"k": 4}),
        "walk": idea_node("walk", "s_shape"),
        "zones": idea_node("zones", "zones", {"k": 2, "split": "picks"})},
        "crew": {"pickers": 2, "packers": 1}}
    result, _, _ = _run([_raw("c", four)], "crew")
    assert _first_round(result)[0]["reason"]["en"] == "too many changes"


def test_crew_cut_below_zones_k_is_invalid_patch():
    zones3 = idea_node("zones", "zones", {"k": 3, "split": "picks"})
    zones2 = idea_node("zones", "zones", {"k": 2, "split": "picks"})
    crew = {"pickers": 2, "packers": 1}
    ideas = [_raw("bad", {"rules": {"zones": zones3}, "crew": crew}),
             _raw("good", {"rules": {"zones": zones2}, "crew": crew})]
    # Without the temp, the cut leaves exactly two pickers.
    people = [p for p in PEOPLE if p["name"] != "Tmp"]
    deps = GoalDeps()
    base_model_hash = deps.model_hash
    deps.model_hash = lambda c: (
        base_model_hash(dict(c, people=PEOPLE))
        if c.get("people") == people else base_model_hash(c))
    result, _, _ = _run(ideas, "crew", deps=deps, config=_config(people))
    got = _first_round(result)
    assert got[0]["status"] == "invalid"
    assert got[0]["reason"]["en"] == "invalid change"
    assert got[1]["status"] != "invalid", got[1]["reason"]


def test_ranking_follows_d_metric_and_textbook_is_null():
    ideas = [_idea("storage", "abc", {"split": [30, 70]}),
             _idea("cart", "k", {"k": 4}),
             _idea("walk", "largest_gap"),
             _idea("release", "by_truck")]
    screen = {"r1i1": {"d_ph_pct": -0.5}, "r1i2": {"d_ph_pct": -0.2},
              "r1i3": {"d_ph_pct": -0.1}, "r1i4": {"d_ph_pct": -0.1}}
    deps = GoalDeps(screen=screen, d_metric={
        "r1i1": -0.1, "r1i2": -0.2, "r1i3": -0.9, "r1i4": -0.3})
    result, deps, muse = _run(ideas, "labour", deps=deps)
    assert result["goal"] == "labour"
    assert result["levers"] == ["storage", "cart", "walk", "zones", "release"]
    assert [v["id"] for v in result["verified"]][:4] == [
        "r1i3", "r1i4", "r1i2", "r1i1"]
    assert result["recommendation"] == {"kind": "idea", "id": "r1i3"}
    assert result["textbook"] is None
    assert all(not str(pid).startswith("tb-") for pid in deps.verified_ids)
    assert result["verified"][0]["train"]["d_metric"] == -0.9
    assert all(k.get("goal") == "labour" for k in deps.screen_kwargs)
    assert all(k.get("goal") == "labour" for k in deps.verify_kwargs)
    assert "goal change -0.9" in muse.prompts[1]["user"]


def test_everything_is_exactly_today():
    ideas = [_idea("storage", "abc", {"split": [30, 70]}),
             _idea("cart", "k", {"k": 4}), _idea("walk", "s_shape"),
             _idea("release", "by_truck")]
    a, deps_a, muse_a = _run(ideas, "everything")
    muse_b = StubMuse(rounds=[reply_text(ideas)])
    deps_b = GoalDeps(muse=muse_b)
    b = imp.run_improvement(_config(), make_calibration(deps_b.base_hash),
                            deps=deps_b)
    assert [p["user"] for p in muse_a.prompts] == [
        p["user"] for p in muse_b.prompts]
    assert [p["system"] for p in muse_a.prompts] == [
        p["system"] for p in muse_b.prompts]
    assert a == b
    assert "goal" not in a
    assert "goal change" not in muse_a.prompts[1]["user"]
    assert all("goal" not in k
               for k in deps_a.screen_kwargs + deps_a.verify_kwargs)
    assert a["textbook"] is not None
    for train in [i["train"] for r in a["rounds"] for i in r["ideas"]]:
        assert "d_metric" not in train
    base = imp._prompt_for(2, {"en": "d"}, base_rules(), [], _config(),
                           tested=[{"muse_label": "x"}])
    assert imp._prompt_for(2, {"en": "d"}, base_rules(), [], _config(),
                           tested=[{"muse_label": "x"}], goal="everything",
                           levers=goals.resolve_levers("everything")) == base


def test_bad_goal_or_levers_raise():
    cfg, deps = _config(), GoalDeps()
    cal = make_calibration(deps.base_hash)
    for goal, levers in (("nope", None), ("everything", ["walk"]),
                         ("walking", ["crew"]), ("walking", [])):
        with pytest.raises(ValueError):
            imp.run_improvement(cfg, cal, deps=deps, goal=goal, levers=levers)


def _row(cur, new, **extra):
    return {"day": "march:1", "type": "march", "cur": cur, "new": new,
            "breaches": [], "win": True, **extra}


def test_goal_breaches_and_wins():
    cur = {"n_orders_due": 400, "late_orders": 5, "picker_hours": 20.0,
           "lead_p90_min": 60.0, "walking_km": 30.0, "n_workers": 4,
           "hours_per_100_orders": 5.0, "cost_per_order": 2.0}
    new = dict(cur, walking_km=20.0)
    assert verify._breaches(cur, new, "walking") == []
    assert verify._win(cur, new, [], "walking")
    assert not verify._win(cur, dict(cur, walking_km=29.8), [], "walking")
    assert verify._breaches(cur, dict(new, lead_p90_min=66.0),
                            "walking") == ["lead_p90_min"]
    assert verify._breaches(cur, dict(new, picker_hours=20.6),
                            "walking") == ["picker_hours"]
    # turnaround has a 5 percent picker-hours margin and no late guard.
    assert verify._breaches(cur, dict(cur, picker_hours=20.9, late_orders=99),
                            "turnaround") == []
    assert verify._win(cur, dict(cur, lead_p90_min=59.0), [], "turnaround")
    assert verify._win(cur, dict(cur, late_orders=3), [], "turnaround")
    assert not verify._win(cur, dict(cur, lead_p90_min=59.5), [],
                           "turnaround")
    assert verify._win(cur, dict(cur, n_workers=3), [], "crew")
    assert not verify._win(cur, dict(cur), [], "crew")
    assert verify._win(cur, dict(cur, cost_per_order=1.9), [], "cost")
    assert verify._breaches(cur, dict(cur, late_orders=50, lead_p90_min=999),
                            "cost") == ["late_orders"]
    assert verify._breaches(cur, dict(cur, late_orders=50)) == ["late_orders"]


def test_judge_goal_shapes():
    cur = {"n_orders_due": 400, "late_orders": 5, "picker_hours": 20.0,
           "lead_p90_min": 60.0, "walking_km": 30.0}
    new = dict(cur, walking_km=10.0)
    rows = [_row(cur, new, day="%s:%d" % (t, i), type=t)
            for t in verify.DAY_TYPES for i in range(5)]
    tb = [_row(cur, new)]
    walk = verify.judge(rows, tb, -3.0, textbook_ok=True, due=1600,
                        training_only=True, goal="walking")
    assert walk["tests"]["t3"]["result"] == "no_textbook"
    assert walk["tests"]["t4"] == {"passed": True, "net_hours": -3.0,
                                   "late_only": False, "skipped": True}
    assert walk["verified"] and walk["recommend"] == "proposal"
    lab = verify.judge(rows, tb, -3.0, textbook_ok=True, due=1600,
                       training_only=True, goal="labour")
    assert "skipped" not in lab["tests"]["t4"]
    assert lab["tests"]["t4"]["passed"] is False
    assert lab["tests"]["t3"]["result"] == "no_textbook"
    every = verify.judge(rows, tb, -3.0, textbook_ok=True, due=1600,
                         training_only=True)
    assert every["tests"]["t3"]["result"] != "no_textbook"
    assert "skipped" not in every["tests"]["t4"]
    # t2 in a goal run only looks at that goal's guards.
    bad = dict(new, picker_hours=40.0)
    rows2 = [_row(cur, bad, day="%s:%d" % (t, i), type=t)
             for t in verify.DAY_TYPES for i in range(5)]
    assert verify.judge(rows2, None, 1.0, textbook_ok=False, due=1600,
                        training_only=True, goal="labour")["tests"][
                            "t2"]["passed"]
    assert not verify.judge(rows2, None, 1.0, textbook_ok=False, due=1600,
                            training_only=True)["tests"]["t2"]["passed"]


def test_default_deps_pass_goal_through(monkeypatch):
    seen = {}

    def fake_screen(config, proposals, calibration, workers=None, **kw):
        seen["screen"] = kw
        return []

    def fake_verify(config, proposals, calibration, **kw):
        seen["verify"] = kw
        return {"results": []}

    monkeypatch.setattr(verify, "screen_many", fake_screen)
    monkeypatch.setattr(verify, "verify_many", fake_verify)
    deps = dm.resolve(None)
    deps.screen_many({}, [], {}, goal="walking")
    deps.verify_many({}, [], {}, goal="walking")
    assert seen == {"screen": {"goal": "walking"},
                    "verify": {"goal": "walking"}}
    seen.clear()
    deps.screen_many({}, [], {})
    assert seen["screen"] == {}
