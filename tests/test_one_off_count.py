"""one_off counts the rules a patch really changes (MONEY1)."""
import copy

import pytest

from opsr.lab import floor_config
from opsr.work import hooks


def _cfg():
    return floor_config.preset_config("A")


def _rule(method, params=None):
    return {"method": method, "params": dict(params or {}),
            "from": "muse", "confirmed": False}


def _count(cfg, patch):
    return hooks.one_off(cfg, patch)["changed_rules"]


_ALT = {"walk": ("s_shape", {}), "cart": ("k", {"k": 8}),
        "storage": ("abc", {"split": [30, 70]}),
        "zones": ("zones", {"k": 2, "split": "picks"}),
        "release": ("by_truck", {})}


def _patch_changing(cfg, names):
    """Patch holding only the named rules, each different from cfg."""
    rules = {}
    for name in names:
        method, params = _ALT[name]
        assert cfg["rules"][name]["method"] != method
        rules[name] = _rule(method, params)
    floor_config.apply_floor_patch(copy.deepcopy(cfg), {"rules": rules})
    return {"rules": rules}


@pytest.mark.parametrize("names", [["walk"], ["walk", "cart"],
                                   ["walk", "cart", "storage", "zones"]])
def test_counts_only_changed_rules(names):
    cfg = _cfg()
    patch = _patch_changing(cfg, names)
    assert _count(cfg, patch) == len(names)


def test_pickup_change_adds_one():
    cfg = _cfg()
    patch = _patch_changing(cfg, ["walk"])
    base = _count(cfg, patch)
    car = copy.deepcopy(cfg["carriers"])
    car[0]["pickup"] = "15:30"
    patch["carriers"] = car
    assert _count(cfg, patch) == base + 1
    assert _count(cfg, {"carriers": car}) == 1


def test_crew_only_patch_counts_no_rules():
    cfg = _cfg()
    people = copy.deepcopy(cfg["people"])
    people[0]["rate"] = 1.2
    patch = {"people": people}
    out = hooks.one_off(cfg, patch)
    assert out["changed_rules"] == 0
    assert out["items_moved"] == 0
    assert out["training_only"] is True


def test_unchanged_rule_in_patch_not_counted():
    cfg = _cfg()
    same = copy.deepcopy(cfg["rules"]["walk"])
    assert _count(cfg, {"rules": {"walk": same}}) == 0
    patch = _patch_changing(cfg, ["cart"])
    patch["rules"]["walk"] = copy.deepcopy(cfg["rules"]["walk"])
    assert _count(cfg, patch) == 1


def test_items_moved_unchanged_by_count_fix():
    pytest.importorskip("opsr.dc.floor")
    pytest.importorskip("opsr.dc.placement")
    cfg = _cfg()
    partial = {"rules": {"storage": {"method": "abc",
                                     "params": {"split": [30, 70]}}}}
    full = {"rules": copy.deepcopy(cfg["rules"])}
    full["rules"]["storage"] = {"method": "abc", "params": {"split": [30, 70]},
                                "from": "textbook", "confirmed": False}
    a = hooks.one_off(cfg, partial)
    b = hooks.one_off(cfg, full)
    assert a["items_moved"] == b["items_moved"] > 0
    assert a["changed_rules"] == b["changed_rules"] == 1
    assert hooks._items_moved(cfg, hooks._patched_config(cfg, partial)) \
        == a["items_moved"]
