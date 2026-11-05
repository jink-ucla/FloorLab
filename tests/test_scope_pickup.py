"""AUD1: a carriers list is a pickup change only when a pickup time really differs."""
import copy

from opsr.lab import goals as goals_mod
from opsr.lab import improve as imp
from opsr.lab import story_bundle as sb
from tests.improve_stubs import idea_node


def _cfg():
    from opsr.lab.floor_config import preset_config
    return preset_config("C")


def _check(patch, goal):
    cfg = _cfg()
    deps = __import__("opsr.lab.improve_deps", fromlist=["resolve"]).resolve(None)
    levers = goals_mod.goal_def(goal)["levers"]
    return imp._validate_idea(
        patch, base_rules=cfg["rules"], base_hash="h", textbook_hash="t",
        seen_hashes=[], config=cfg, deps=deps, goal=goal, levers=levers), cfg


def _storage():
    return idea_node("storage", "abc", {"split": [30, 70]})


def _later(cfg, minutes=60):
    cars = copy.deepcopy(cfg["carriers"])
    h, m = cars[0]["pickup"].split(":")
    tot = int(h) * 60 + int(m) + minutes
    cars[0]["pickup"] = "%02d:%02d" % (tot // 60, tot % 60)
    return cars


def test_walking_unchanged_carriers_is_dropped():
    cfg = _cfg()
    patch = {"rules": {"storage": _storage()}, "carriers": copy.deepcopy(cfg["carriers"])}
    (status, code, norm, changed), _ = _check(patch, "walking")
    assert (status, code) == ("ok", "")
    assert "carriers" not in norm
    assert changed == ["storage"]
    prac = imp.derive_practice(cfg["rules"], norm)
    assert "pickup" not in prac["practice_name"]["en"].lower()
    rows = sb._changes_of(cfg, norm, {"rows": []})[0]
    assert [r["rule"] for r in rows] == ["storage"]
    assert not any("pickup" in str(r).lower() for r in rows)


def test_walking_real_pickup_change_is_refused():
    cfg = _cfg()
    patch = {"rules": {"storage": _storage()}, "carriers": _later(cfg)}
    (status, code, _norm, _changed), _ = _check(patch, "walking")
    assert (status, code) == ("invalid", "off_goal")


def test_turnaround_real_pickup_change_is_one_pickup_row():
    cfg = _cfg()
    patch = {"rules": {"release": idea_node("release", "by_truck", {})},
             "carriers": _later(cfg)}
    (status, code, norm, _changed), _ = _check(patch, "turnaround")
    assert (status, code) == ("ok", ""), (status, code)
    assert "carriers" in norm
    rows = sb._changes_of(cfg, norm, {"rows": []})[0]
    pick = [r for r in rows if r["kind"] == "pickup"]
    assert len(pick) == 1 and pick[0]["rule"] == "pickup"
    assert pick[0]["from_short"]["en"] != pick[0]["to_short"]["en"]
    assert [r["rule"] for r in rows if r["rule"] == "release"] == ["release"]


def test_missing_pickup_key_is_not_silently_ignored():
    cfg = _cfg()
    cars = copy.deepcopy(cfg["carriers"])
    del cars[0]["cutoff"]
    patch = {"rules": {"storage": _storage()}, "carriers": cars}
    (status, code, _n, _c), _ = _check(patch, "everything")
    assert (status, code) == ("invalid", "forbidden_path")
