"""Crew presence: present workers keep W-order ids; absent list is empty."""
from __future__ import annotations

from opsr.lab.floor_config import preset_config, simulate_day
from opsr.lab.score import day_score

KNOB = {"shelf_s_per_line": 8.0, "walk_m_per_s": 1.0}


def _names(payload):
    return [(w.get("name"), w.get("role")) for w in payload.get("workers", [])]


def test_march_real_day_has_ken_no_leo():
    cfg = preset_config("A")
    p = simulate_day(cfg, "march:2011-03-02", KNOB)
    names = [n for n, _ in _names(p)]
    assert names == ["Priya", "Tom", "Jade", "Ken"]
    assert "Leo" not in names
    assert int(p["metrics"].get("n_on_time", 0)) > 0


def test_off_sick_real_day_loses_priya():
    cfg = preset_config("A")
    p = simulate_day(cfg, "off_sick:2011-03-01", KNOB)
    names = [n for n, _ in _names(p)]
    assert names == ["Tom", "Jade", "Ken"]


def test_november_has_leo_and_ken():
    cfg = preset_config("A")
    p = simulate_day(cfg, "november:2011-11-09", KNOB)
    names = [n for n, _ in _names(p)]
    assert "Leo" in names and "Ken" in names
    assert names == ["Priya", "Tom", "Jade", "Leo", "Ken"]


def test_sick_index_wraps():
    cfg = preset_config("A")
    march = simulate_day(cfg, "march:5", KNOB)
    sick = simulate_day(cfg, "off_sick:5", KNOB)
    n_march = sum(1 for _, r in _names(march) if r == "picker")
    n_sick = sum(1 for _, r in _names(sick) if r == "picker")
    assert n_sick == n_march - 1


def test_day_score_n_pickers_matches_present():
    cfg = preset_config("A")
    for ref in ("march:2011-03-02", "off_sick:2011-03-01", "november:2011-11-09",
                "march:5", "off_sick:5", "monday_backlog:5"):
        p = simulate_day(cfg, ref, KNOB)
        present = sum(1 for _, r in _names(p) if r == "picker")
        assert day_score(p)["n_pickers"] == present


def test_no_day_idle_pack_while_due():
    cfg = preset_config("A")
    refs = ["march:2011-03-02", "march:2011-03-04", "november:2011-11-09",
            "off_sick:2011-03-01", "monday_backlog:2011-02-07",
            "march:5", "november:5", "off_sick:5", "monday_backlog:5"]
    for ref in refs:
        p = simulate_day(cfg, ref, KNOB)
        due = int(p["metrics"].get("n_orders_due", 0))
        if due > 0:
            assert float(p["metrics"].get("util_pack", 0)) != 0, ref
