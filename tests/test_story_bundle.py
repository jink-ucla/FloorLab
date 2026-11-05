"""MS2 story-bundle tests (SPEC 4.17)."""
import json
from pathlib import Path
from opsr.studio.story_schema import validate_story
from opsr.lab import story_bundle as sb


def _cfg_b():
    from opsr.lab.floor_config import preset_config
    cfg = preset_config("B")
    cfg["orders"]["per_day"] = 60
    for node in (cfg.get("rules") or {}).values():
        if isinstance(node, dict):
            node["confirmed"] = True
    return cfg


def _cal():
    return {"level": "checked", "proposals_allowed": True, "model_hash": "x",
            "knob": {"shelf_s_per_line": 9.0, "walk_m_per_s": 1.0},
            "numbers": [{"id": "capacity", "metric": "orders_per_day",
                         "owner": 60, "kind": "rough", "model": 60,
                         "tol": 15.0, "binding": True, "passed": True,
                         "pass_set": [9.0]}],
            "checked_metrics": ["capacity"]}


def _rows3():
    rows = [
        {"day": "march:101", "type": "march",
         "cur": {"picker_hours": 14.0, "late_orders": 4, "lead_p90_min": 50.0,
                 "walking_km": 7.0, "trips": 40, "on_truck": 56,
                 "n_orders_due": 60, "walking_share": 0.5},
         "new": {"picker_hours": 12.0, "late_orders": 3, "lead_p90_min": 45.0,
                 "walking_km": 6.0, "trips": 38, "on_truck": 57,
                 "n_orders_due": 60, "walking_share": 0.48},
         "win": True, "breaches": []},
        {"day": "march:102", "type": "march",
         "cur": {"picker_hours": 16.0, "late_orders": 2, "lead_p90_min": 60.0,
                 "walking_km": 8.0, "trips": 42, "on_truck": 58,
                 "n_orders_due": 60, "walking_share": 0.52},
         "new": {"picker_hours": 15.0, "late_orders": 2, "lead_p90_min": 55.0,
                 "walking_km": 7.5, "trips": 41, "on_truck": 58,
                 "n_orders_due": 60, "walking_share": 0.51},
         "win": True, "breaches": []},
        {"day": "november:101", "type": "november",
         "cur": {"picker_hours": 15.0, "late_orders": 6, "lead_p90_min": 55.0,
                 "walking_km": 7.5, "trips": 44, "on_truck": 54,
                 "n_orders_due": 60, "walking_share": 0.49},
         "new": {"picker_hours": 15.5, "late_orders": 6, "lead_p90_min": 57.0,
                 "walking_km": 7.6, "trips": 44, "on_truck": 54,
                 "n_orders_due": 60, "walking_share": 0.5},
         "win": False, "breaches": []},
    ]
    return rows


def _money_full():
    return {"hours_per_week": {"point": 5.0, "low": 4.0, "high": 6.0},
            "usd_per_year": {"point": 5500.0, "low": 4400.0, "high": 6600.0},
            "one_off_hours": 2.0, "one_off_usd": 44.0,
            "net_year_one_hours": {"point": 248.0, "low": 198.0, "high": 298.0},
            "net_year_one_usd": {"point": 5456.0, "low": 4356.0, "high": 6556.0},
            "payback_weeks": {"point": 0.4, "low": 0.33, "high": 0.5},
            "not_priced": {"late_orders_avoided_per_week": 1.5,
                           "overtime_h_avoided_per_week": 0.0}}


def _ideas12(rows=None):
    from opsr.lab.verify import _grid_marks
    rows = list(rows) if rows is not None else _rows3()
    grid = _grid_marks(rows)
    ideas = [{"id": "r1i1", "round": 1, "practice": "Batch small orders",
              "status": "verified", "reason": None,
              "explanation": {"en": "The crew walks less with no downside."},
              "patch": {"rules": {"walk": {"method": "s_shape", "params": {},
                                           "from": "muse", "confirmed": False}}},
              "verify": {"verified": True, "rows": rows, "grid": grid,
                         "money": _money_full(),
                         "tests": {"t4": {"late_only": False}}}}]
    ids = ["r1i2", "r1i3", "r1i4", "r2i1", "r2i2", "r2i3", "r2i4",
           "r3i1", "r3i2", "r3i3", "r3i4"]
    rnd = [1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3]
    for i, rid in enumerate(ids):
        ideas.append({"id": rid, "round": rnd[i], "practice": "Idea",
                      "status": "screened_out", "reason": {"en": "no trial gain"},
                      "explanation": {"en": "The crew keeps its rhythm."},
                      "patch": {}, "verify": {}})
    return ideas


def _improve12(rows=None):
    ideas = _ideas12(rows)
    return {"status": "done", "gate": "checked",
            "rounds": [{"round": 1, "ideas": ideas[0:4]},
                       {"round": 2, "ideas": ideas[4:8]},
                       {"round": 3, "ideas": ideas[8:12]}],
            "verified": [{"id": "r1i1"}], "options": [{"id": "r1i1", "kind": "idea"}],
            "recommendation": {"kind": "idea", "id": "r1i1"},
            "textbook": {}, "counts": {}}


def test_assemble_both_stages():
    cfg = _cfg_b()
    cur = {"orders": [], "picks": [], "workers": []}
    doc = sb.assemble(cfg, _cal(), cur, None, {}, stage="current",
                      story_id="fixture", title={"en": "T"},
                      site={"owner_name": "Sam", "wage_per_h": 22},
                      disclosure={"en": "d"})
    assert validate_story(doc) == []
    for key in ("cutoff_clock", "walking_share", "walk_mps", "s_per_pick",
                "one_order_m", "late_orders_today", "km_today",
                "left_behind_cur", "walk_h_cur", "trips_cur",
                "n_pickers", "n_orders_today", "wage"):
        assert doc["numbers"][key]["text"]
    doc2 = sb.assemble(cfg, _cal(), cur, cur, {}, improve=_improve12(),
                       stage="improved", story_id="fixture",
                       title={"en": "T"},
                       site={"owner_name": "Sam", "wage_per_h": 22},
                       disclosure={"en": "d"})
    assert validate_story(doc2) == []
    assert doc2["stage"] == "improved"
    assert doc2["recommended"] == "r1i1"


def test_option_numbers_money_worth():
    cfg = _cfg_b()
    cur = {"orders": [], "picks": [], "workers": []}
    improve = _improve12()
    doc = sb.assemble(cfg, _cal(), cur, cur, {}, improve=improve,
                      stage="improved", story_id="fixture",
                      title={"en": "T"},
                      site={"owner_name": "Sam", "wage_per_h": 22},
                      disclosure={"en": "d"})
    assert validate_story(doc) == []
    assert doc["recommended"] == "r1i1"
    opt = next(o for o in doc["options"] if o["id"] == "r1i1")
    for key in ("hours_week", "money_year", "money_one_off", "one_off_h",
                "money_net", "payback", "days_won", "days_tested", "late_week"):
        assert key in opt["numbers"]
    blob = json.dumps(doc)
    assert "worth" in blob
    assert "save $" not in blob


def test_results_from_verify_rows():
    cfg = _cfg_b()
    cur = {"orders": [], "picks": [], "workers": []}
    doc = sb.assemble(cfg, _cal(), cur, cur, {}, improve=_improve12(),
                      stage="improved", story_id="fixture",
                      title={"en": "T"},
                      site={"owner_name": "Sam", "wage_per_h": 22},
                      disclosure={"en": "d"})
    assert validate_story(doc) == []
    rows = doc["results"]["rows"]
    by_way = {r["way"]: r for r in rows}
    # picker_hours: cur values 14,16,15 -> median 15 lo 14 hi 16.
    assert by_way["current"]["picker_hours_day"] == {"median": 15.0, "lo": 14.0, "hi": 16.0}
    # new values 12,15,15.5 -> median 15 lo 12 hi 15.5.
    assert by_way["proposal"]["picker_hours_day"] == {"median": 15.0, "lo": 12.0, "hi": 15.5}
    # late_orders cur 4,2,6 -> median 4 lo 2 hi 6.
    assert by_way["current"]["late_orders_day"] == {"median": 4, "lo": 2, "hi": 6}
    assert doc["results"]["days"] == 3
    # verdict days_won from rows with win true.
    assert doc["verdict"]["days_won"] == 2
    assert doc["verdict"]["days_tested"] == 3
    opt = next(o for o in doc["options"] if o["id"] == "r1i1")
    assert opt["numbers"]["days_won"]["value"] == 2
    assert opt["numbers"]["days_tested"]["value"] == 3
    assert doc["numbers"]["days_won"]["value"] == 2
    assert doc["numbers"]["days_tested"]["value"] == 3
    # option money from verify money.
    assert opt["numbers"]["hours_week"]["value"] == 5.0
    assert opt["numbers"]["hours_week"]["lo"] == 4.0
    assert opt["numbers"]["one_off_h"]["value"] == 2.0
    assert opt["numbers"]["late_week"]["value"] == 1.5
    # day types: march has 2 rows; grid sums / 2.
    dts = {d["id"]: d for d in doc["day_types"]}
    assert len(doc["day_types"]) == 4
    assert dts["march"]["days"] == 2
    assert dts["november"]["days"] == 1


def test_no_recommendation_is_current():
    cfg = _cfg_b()
    cur = {"orders": [], "picks": [], "workers": []}
    ideas = _ideas12()
    for idea in ideas:
        idea["status"] = "screened_out"
        idea["reason"] = {"en": "no trial gain"}
        idea["verify"] = {}
    improve = {"status": "done", "gate": "checked",
               "rounds": [{"round": 1, "ideas": ideas[0:4]},
                          {"round": 2, "ideas": ideas[4:8]},
                          {"round": 3, "ideas": ideas[8:12]}],
               "verified": [], "options": [],
               "recommendation": None, "textbook": {}, "counts": {}}
    doc = sb.assemble(cfg, _cal(), cur, None, {}, improve=improve,
                      stage="improved", story_id="fixture",
                      title={"en": "T"},
                      site={"owner_name": "Sam", "wage_per_h": 22},
                      disclosure={"en": "d"})
    assert doc["stage"] == "current"
    assert doc["recommended"] is None
    assert doc["results"] is None
    assert doc["day_types"] is None
    assert doc["verdict"]["days_won"] == 0
    assert validate_story(doc) == []


def test_identical_days_lo_hi_equal_value():
    cfg = _cfg_b()
    cur = {"orders": [], "picks": [], "workers": []}
    base = {"picker_hours": 14.0, "late_orders": 2, "lead_p90_min": 50.0,
            "walking_km": 7.0, "trips": 40, "on_truck": 56,
            "n_orders_due": 60, "walking_share": 0.5}
    rows = [{"day": "march:10%d" % i, "type": "march",
             "cur": dict(base), "new": dict(base),
             "win": False, "breaches": []} for i in range(3)]
    doc = sb.assemble(cfg, _cal(), cur, cur, {}, improve=_improve12(rows),
                      stage="improved", story_id="fixture",
                      title={"en": "T"},
                      site={"owner_name": "Sam", "wage_per_h": 22},
                      disclosure={"en": "d"})
    assert validate_story(doc) == []
    for row in doc["results"]["rows"]:
        for key in ("picker_hours_day", "late_orders_day", "lead_p90_min", "km_day"):
            assert row[key]["lo"] == row[key]["hi"] == row[key]["median"]


def test_follow_from_nested_views():
    cfg = _cfg_b()
    cfg["shift"] = {"start": "08:00"}
    cur = {"orders": [], "picks": [], "workers": []}
    views = {"names": ["Ann", "Bob"],
             "end_min": 90.0,
             "day": {"ref": "march:101"},
             "views": {"follow": {"worker": 1, "worker_new": 0, "n_items": 7,
                                  "t0": 10.0, "t1": 22.0, "rate": 30,
                                  "t0_new": 11.0, "t1_new": 20.0,
                                  "rate_new": 60, "k_new": 2}}}
    doc = sb.assemble(cfg, _cal(), cur, None, views, stage="current",
                      story_id="fixture", title={"en": "T"},
                      site={"owner_name": "Sam", "wage_per_h": 22},
                      disclosure={"en": "d"})
    assert validate_story(doc) == []
    assert doc["follow"]["worker"] == "1"
    assert doc["follow"]["name"] == "Bob"
    assert doc["follow"]["n_items"] == 7
    assert doc["follow"]["t0_min"] == 490.0
    assert doc["follow"]["t1_min"] == 502.0
    assert doc["follow"]["t0_new_min"] == 491.0
    assert doc["follow"]["t1_new_min"] == 500.0
    assert doc["follow"]["k_new"] == 2
    assert doc["day"]["end_min"] == 570


def test_job_story_mock_B(tmp_path):
    import opsr.lab.verify as vv
    old = dict(vv.DEFAULT_SIZES)
    vv.DEFAULT_SIZES.update({"n_train": 1, "n_held": 1})
    try:
        cfg = _cfg_b()
        answers = {"period": "march",
                   "capacity": {"metric": "orders_per_day", "value": 60, "kind": "rough"},
                   "misses_per_week": {"value": None, "kind": "unknown"},
                   "overtime_h_per_week": {"value": None, "kind": "unknown"},
                   "finish_time": {"value": None, "kind": "unknown"}}
        args = {"config": cfg, "answers": answers, "improve": True,
                "mode": "mock", "session": "t1", "story_id": "own-12345678",
                "title": {"en": "T"}, "site": {"owner_name": "Sam", "wage_per_h": 22},
                "disclosure": {"en": "d"}}
        class Ctx:
            def progress(self, p, stage=""): pass
            def partial(self, o): pass
        prep = sb.prepare_story(args, Ctx())
        res = sb.job_story(prep, Ctx(), out_dir=tmp_path)
        assert str(res["path"]).startswith(str(tmp_path))
        doc = json.loads(Path(res["path"]).read_text(encoding="utf-8"))
        errs = validate_story(doc)
        assert errs == [], errs[:3]
        assert doc["day"]["type"] == "march"
        assert doc["day"]["ref"].startswith("march:")
    finally:
        vv.DEFAULT_SIZES.update(old)


def test_job_story_ignores_args_out_dir(tmp_path):
    import opsr.lab.verify as vv
    old = dict(vv.DEFAULT_SIZES)
    vv.DEFAULT_SIZES.update({"n_train": 1, "n_held": 1})
    try:
        cfg = _cfg_b()
        answers = {"period": "march",
                   "capacity": {"metric": "orders_per_day", "value": 60, "kind": "rough"},
                   "misses_per_week": {"value": None, "kind": "unknown"},
                   "overtime_h_per_week": {"value": None, "kind": "unknown"},
                   "finish_time": {"value": None, "kind": "unknown"}}
        args = {"config": cfg, "answers": answers, "improve": False,
                "mode": "mock", "session": "t1", "story_id": "own-abcdef12",
                "title": {"en": "T"}, "site": {"owner_name": "Sam", "wage_per_h": 22},
                "disclosure": {"en": "d"}, "out_dir": str(tmp_path / "wrong")}
        class Ctx:
            def progress(self, p, stage=""): pass
            def partial(self, o): pass
        prep = sb.prepare_story(args, Ctx())
        res = sb.job_story(prep, Ctx(), out_dir=tmp_path / "right")
        assert str(res["path"]).startswith(str(tmp_path / "right"))
        assert not (tmp_path / "wrong").exists()
    finally:
        vv.DEFAULT_SIZES.update(old)


def test_a_standard_day_is_sized_to_a_small_floor():
    """With no order file, a floor too small for the sample shop's products gets a generated day that fits."""
    from opsr.lab import intake
    from opsr.lab.story_bundle import _fit_standard_day
    small = intake.answers_to_patch({"n_aisles": 4, "bays_per_side": 8}, None)["config"]
    fitted, line = _fit_standard_day(small)
    assert fitted["orders"]["source"] == "synthetic" and fitted["orders"]["n_sku"] == 1305
    assert fitted["orders"]["per_day"] == small["orders"]["per_day"]
    assert line and "room for 1,536 products" in line and "3,826" in line and "1,305" in line
    big = intake.answers_to_patch({"n_aisles": 10, "bays_per_side": 16}, None)["config"]
    assert _fit_standard_day(big) == (big, None), "a floor that holds the catalogue keeps the sample shop's real days"
    own = dict(small, orders=dict(small["orders"], source="csv", csv_id="owner-file"))
    assert _fit_standard_day(own)[1] is None, "an owner's own order file is never changed"
