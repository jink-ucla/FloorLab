"""GOAL_AB1: the goals table and crew_patch."""

import pytest

from opsr.lab import goals
from opsr.lab.floor_config import preset_config


def test_table_shape():
    assert list(goals.GOALS) == ["everything", "walking", "labour",
                                 "turnaround", "cost", "crew"]
    assert [k for k, _ in goals.LEVERS] == [
        "storage", "cart", "walk", "zones", "release", "pickup", "crew"]
    for gid, row in goals.GOALS.items():
        assert row["id"] == gid
        for key in ("label", "detail", "metric", "metric_label", "unit"):
            assert isinstance(row[key], str) and row[key]
        assert row["levers"] and set(row["levers"]) <= set(goals.LEVER_IDS)
        assert set(row["guards"]) <= set(goals.GUARDS)
        assert row["metric"] not in row["guards"]
    ev = goals.GOALS["everything"]
    assert ev["levers"] == ("storage", "cart", "walk", "zones", "release",
                            "pickup")
    assert ev["guards"] == () and ev["metric"] == "picker_hours"
    assert goals.GOALS["walking"]["guards"] == (
        "late_orders", "lead_p90_min", "picker_hours")
    assert goals.GOALS["turnaround"]["picker_margin"] == 0.05
    assert "crew" in goals.GOALS["cost"]["levers"]
    assert goals.GOALS["crew"]["metric"] == "n_workers"


def test_locked_and_resolve():
    assert goals.locked_levers(("storage", "walk")) == (
        "cart", "zones", "release", "pickup", "crew")
    assert goals.resolve_levers("walking") == (
        "storage", "cart", "walk", "zones")
    assert goals.resolve_levers("walking", ["walk", "storage"]) == (
        "storage", "walk")
    assert goals.resolve_levers("everything", list(
        goals.GOALS["everything"]["levers"])) == goals.GOALS[
            "everything"]["levers"]
    for goal, lv in (("everything", ["walk"]), ("walking", ["release"]),
                     ("walking", []), ("nope", None)):
        with pytest.raises(ValueError):
            goals.resolve_levers(goal, lv)


def _names(patch):
    return [p["name"] for p in patch["people"]]


def test_crew_patch_keeps_temps_and_drops_from_the_end():
    cfg = preset_config("A")  # 3 pickers + temp Leo, 1 packer
    out = goals.crew_patch(cfg, {"pickers": 2, "packers": 1})
    assert _names(out) == ["Priya", "Tom", "Leo", "Ken"]
    cfg = preset_config("B")  # 6 pickers, 2 packers
    out = goals.crew_patch(cfg, {"pickers": 4, "packers": 1})
    assert _names(out) == ["Ana", "Ben", "Chloe", "Dev", "Gus"]
    out = goals.crew_patch(cfg, {"pickers": 6, "packers": 1})
    assert _names(out) == ["Ana", "Ben", "Chloe", "Dev", "Eli", "Fay", "Gus"]
    # The config itself is untouched.
    assert len(cfg["people"]) == 8


def test_crew_patch_bounds():
    cfg = preset_config("A")  # permanent: 3 pickers, 1 packer
    for crew in ({"pickers": 0, "packers": 1}, {"pickers": 4, "packers": 1},
                 {"pickers": 2, "packers": 2}, {"pickers": 3, "packers": 1},
                 {"pickers": 2.0, "packers": 1}, {"pickers": True,
                                                  "packers": 1},
                 {"pickers": 2}, {"pickers": 2, "packers": 1, "x": 1}, None):
        with pytest.raises(ValueError):
            goals.crew_patch(cfg, crew)
    cfg = preset_config("B")
    with pytest.raises(ValueError):  # packers 0
        goals.crew_patch(cfg, {"pickers": 2, "packers": 0})
    assert goals.crew_patch(cfg, {"pickers": 6, "packers": 1})
