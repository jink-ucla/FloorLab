"""AN2 batch/calibration/verification/money tests (SPEC 4.11)."""
import time

import pytest

from opsr.lab import batch as B
from opsr.lab import calibrate as CB
from opsr.lab import money as MO
from opsr.lab import verify as V
from opsr.lab.score import day_score

TINY_OVERRIDES = {"daily_volume": 300, "n_sku": 400, "absence_p": 0.0}
SAT_OVERRIDES = {"daily_volume": 900, "n_sku": 400, "absence_p": 0.0}
SMALL_GRID = (15, 30, 45)


def _tiny_config(policy="fifo", seed=31, overrides=None):
    from opsr.lab import config as C
    cfg = C.default_floor_config()
    cfg["layout"].update({"n_aisles": 6, "bays_per_side": 10, "n_blocks": 1,
                          "depot": "center", "n_pack_stations": 2,
                          "n_docks": 2, "narrow": False, "flow": "U"})
    cfg["crew"] = {"pickers": 3, "packers": 1, "flex": 0}
    cfg["day"] = {"family": "normal", "seed": seed, "demand": 1.0}
    cfg["policy"] = policy
    cfg["_overrides"] = dict(overrides if overrides is not None else TINY_OVERRIDES)
    return cfg


def _scores_at(config, refs, knob):
    jobs = [{"config": config, "day": r, "knob": dict(knob)} for r in refs]
    res = B.run_many(jobs, workers=0)
    return [r["score"] for r in res]


def _mkrow(day, dtype, cur_late, new_late, cur_ph, new_ph, win=None,
           breaches=None, due=50, p90=10.0):
    cur = {"n_orders_due": due, "late_orders": cur_late,
           "picker_hours": cur_ph, "lead_p90_min": p90}
    new = {"n_orders_due": due, "late_orders": new_late,
           "picker_hours": new_ph, "lead_p90_min": p90}
    if win is None:
        win = (new_late < cur_late) or (new_late == cur_late and new_ph < cur_ph)
    if breaches is None:
        breaches = []
    return {"day": day, "type": dtype, "cur": cur, "new": new, "win": bool(win),
            "breaches": list(breaches)}


def _full_wins(late=2, ph=5.0, due=50):
    rows = []
    for dtype in ("march", "november", "off_sick", "monday_backlog"):
        for i in range(5):
            rows.append(_mkrow("%s:%d" % (dtype, 101 + i), dtype, late, late,
                               ph, ph - 0.1, win=True, due=due))
    return rows


# 1. run_day ---------------------------------------------------------------
def test_run_day_deterministic_and_fast():
    B.clear_cache()
    cfg = _tiny_config()
    a = B.run_day(cfg, "march:1", {"shelf_s_per_line": 9.0})
    b = B.run_day(cfg, "march:1", {"shelf_s_per_line": 9.0})
    assert a["score"] == b["score"]
    B.clear_cache()
    B.run_day(cfg, "march:1", {"shelf_s_per_line": 9.0})
    t0 = time.perf_counter()
    B.run_day(cfg, "march:1", {"shelf_s_per_line": 9.0})
    assert (time.perf_counter() - t0) <= 0.25
    seq = B.run_many([{"config": cfg, "day": "march:1"},
                      {"config": cfg, "day": "march:2"}], workers=0)
    par = B.run_many([{"config": cfg, "day": "march:1"},
                      {"config": cfg, "day": "march:2"}], workers=2)
    assert [r["score"] for r in seq] == [r["score"] for r in par]


def test_run_day_knob_mapping():
    B.clear_cache()
    cfg = _tiny_config()
    payload = B.legacy_runner(cfg, "march:1", {"shelf_s_per_line": 30.0})
    assert payload["timing"]["pick_line_min"] == pytest.approx(0.5)
    payload2 = B.legacy_runner(cfg, "march:1", {"walk_m_per_s": 1.3})
    assert payload2["timing"]["walk_m_per_min"] == pytest.approx(78.0)


# 2. saturated round trip --------------------------------------------------
def test_saturated_round_trip():
    B.clear_cache()
    cfg = _tiny_config(overrides=SAT_OVERRIDES)
    refs = ["march:31", "march:32"]
    knob30 = {"shelf_s_per_line": 30.0}
    scores = _scores_at(cfg, refs, knob30)
    model = CB.model_numbers(scores, 5, "08:00")
    answers = {"period": "march",
               "capacity": {"metric": "orders_per_day",
                            "value": model["orders_per_day"], "kind": "exact"},
               "misses_per_week": {"value": model["misses_per_week"],
                                   "kind": "exact"},
               "overtime_h_per_week": {"value": "x", "kind": "unknown"},
               "finish_time": {"value": "x", "kind": "unknown"}}
    cal = CB.calibrate(cfg, answers, days=refs, grid=SMALL_GRID, refine=0)
    assert cal["knob"]["shelf_s_per_line"] == pytest.approx(30.0)
    assert cal["level"] == "checked"
    assert cal["interval"]["lo"] <= 30.0 <= cal["interval"]["hi"]


# 3. binding and levels ----------------------------------------------------
def test_binding_not_checked_tiny():
    B.clear_cache()
    cfg = _tiny_config()
    refs = ["march:31", "march:32"]
    scores = _scores_at(cfg, refs, {"shelf_s_per_line": 30.0})
    model = CB.model_numbers(scores, 5, "08:00")
    answers = {"period": "march",
               "capacity": {"metric": "orders_per_day",
                            "value": model["orders_per_day"], "kind": "exact"},
               "misses_per_week": {"value": "x", "kind": "unknown"},
               "overtime_h_per_week": {"value": "x", "kind": "unknown"},
               "finish_time": {"value": "x", "kind": "unknown"}}
    cal = CB.calibrate(cfg, answers, days=refs, grid=SMALL_GRID, refine=0)
    assert cal["level"] == "not_checked"
    assert "fit any picking speed" in cal["sentences"][0]["text"]


def test_binding_partly_checked_saturated():
    B.clear_cache()
    cfg = _tiny_config(overrides=SAT_OVERRIDES)
    refs = ["march:31", "march:32"]
    scores = _scores_at(cfg, refs, {"shelf_s_per_line": 30.0})
    model = CB.model_numbers(scores, 5, "08:00")
    answers = {"period": "march",
               "capacity": {"metric": "orders_per_day",
                            "value": model["orders_per_day"], "kind": "exact"},
               "misses_per_week": {"value": "x", "kind": "unknown"},
               "overtime_h_per_week": {"value": "x", "kind": "unknown"},
               "finish_time": {"value": "x", "kind": "unknown"}}
    cal = CB.calibrate(cfg, answers, days=refs, grid=SMALL_GRID, refine=0)
    assert cal["level"] == "partly_checked"


def test_failed_misses_and_unknown():
    B.clear_cache()
    cfg = _tiny_config()
    refs = ["march:31", "march:32"]
    answers = {"period": "march",
               "capacity": {"metric": "orders_per_day", "value": 1,
                            "kind": "unknown"},
               "misses_per_week": {"value": 50, "kind": "exact"},
               "overtime_h_per_week": {"value": "x", "kind": "unknown"},
               "finish_time": {"value": "x", "kind": "unknown"}}
    cal = CB.calibrate(cfg, answers, days=refs, grid=SMALL_GRID, refine=0)
    assert cal["level"] == "failed"
    assert "gate_failed_misses" in cal["sentences"][0]["id"]
    # the owner reads plain words: what they said, what the simulated weeks do, and why a re-check fails again
    text = cal["sentences"][0]["text"]
    assert text.startswith("You said about 50 missed orders a week; the simulated weeks miss about ")
    assert "Checking again with the same numbers fails the same way." in text
    assert "alibration" not in text and "misses_per_week" not in text
    answers2 = {"period": "march",
                "capacity": {"metric": "orders_per_day", "value": 1,
                             "kind": "unknown"},
                "misses_per_week": {"value": 1, "kind": "unknown"},
                "overtime_h_per_week": {"value": 1, "kind": "unknown"},
                "finish_time": {"value": "x", "kind": "unknown"}}
    cal2 = CB.calibrate(cfg, answers2, days=refs, grid=SMALL_GRID, refine=0)
    assert cal2["level"] == "not_checked"


def test_failed_sentence_says_what_was_said_what_the_day_does_and_why_it_fails_again():
    cap = CB._fail_sentence({"id": "capacity", "owner": 2, "model": 53.2, "metric": "orders_per_day",
                             "pass_set": []}, "no_speed", {"orders": {"source": "synthetic", "per_day": 68}})
    assert cap == ("You said about 2 orders a day; the simulated standard day of 68 orders gets out about 53. "
                   "No picking speed we tried brings them together. Checking again with the same numbers fails the "
                   "same way. Pick a fix below.")
    fin = CB._fail_sentence({"id": "finish_time", "owner": "16:30", "model": "14:45", "pass_set": [8.0]},
                            "stopwatch", {})
    assert fin.startswith("You said picking finishes about 4:30 pm; the simulated day finishes about 2:45 pm. "
                          "At the shelf time from your stopwatch they do not match.")
    own = CB._fail_sentence({"id": "capacity", "owner": 400, "model": 120, "pass_set": []}, "no_speed",
                            {"orders": {"source": "csv", "per_day": 68}})
    assert own.startswith("You said about 400 orders a day; the simulated day gets out about 120.")
    over = CB._fail_sentence({"id": "overtime_h_per_week", "owner": 6, "model": 0.4, "pass_set": []}, "no_speed", {})
    assert over.startswith("You said about 6 overtime hours a week; the simulated weeks need about 0.4.")
    apart = CB._fail_sentence(None, "apart", {})
    assert apart.startswith("Your numbers each fit a different picking speed, so they cannot all hold at once.")
    for s in (cap, fin, own, over, apart):
        assert "alibration" not in s and "measured" not in s and "_" not in s


def test_a_stopwatch_the_model_cannot_follow_sets_no_speed_and_checks_nothing():
    cfg = {"handling": {"pick_unit_s": 3}, "orders": {"units_per_line": 5.5}}
    short = {"measured_s_per_pick": 10.0, "n_picks": 20, "shelf_s_per_line": 2.0, "units_per_line": 5.5}
    assert CB._stopwatch_floored(short, cfg) is True
    assert CB._stopwatch_floored(dict(short, measured_s_per_pick=24.5, shelf_s_per_line=8.0), cfg) is False
    # a pick time always wins over an old flag: an order file may have changed the units a line since
    assert CB._stopwatch_floored(dict(short, units_per_line=1.5, floored=True), cfg) is False
    # rebuilt from a check's knob (no pick time): the flag, else the floor itself
    assert CB._stopwatch_floored({"shelf_s_per_line": 2.0}, cfg) is True
    assert CB._stopwatch_floored({"shelf_s_per_line": 8.0}, cfg) is False
    assert CB._stopwatch_floored({"shelf_s_per_line": 2.0, "floored": False}, cfg) is False
    text = CB._stopwatch_short_text(short, cfg)
    assert text == ("Your stopwatch time, about 10 s a pick, is shorter than a pick of 5.5 units a line takes in the "
                    "model (about 18.5 s: 3 s for each unit and at least 2 s at the shelf), so the model cannot use it "
                    "and nothing was checked.")


def test_a_short_stopwatch_alone_is_not_a_check_and_with_a_number_only_the_number_counts():
    B.clear_cache()
    cfg = _tiny_config()
    refs = ["march:31", "march:32"]
    blank = {"period": "march", "capacity": {"metric": "orders_per_day", "value": None, "kind": "unknown"},
             "misses_per_week": {"value": None, "kind": "unknown"},
             "overtime_h_per_week": {"value": None, "kind": "unknown"},
             "finish_time": {"value": None, "kind": "unknown"}}
    short = {"measured_s_per_pick": 3.0, "n_picks": 20, "shelf_s_per_line": 2.0, "units_per_line": 5.5}
    alone = CB.calibrate(cfg, blank, short, days=refs, grid=SMALL_GRID, refine=0)
    assert alone["level"] == "not_checked" and alone["proposals_allowed"] is False
    assert alone["sentences"][0]["id"] == "gate_stopwatch_short" and alone["knob"]["source"] != "stopwatch"
    good = dict(short, measured_s_per_pick=40.0, shelf_s_per_line=23.5)
    assert CB.calibrate(cfg, blank, good, days=refs, grid=SMALL_GRID, refine=0)["level"] == "partly_checked"


def test_an_orders_a_day_number_outside_the_simulated_day_gets_its_own_plain_sentence():
    grid = {15.0: {"orders_per_day": 31.0}, 30.0: {"orders_per_day": 44.0}, 45.0: {"orders_per_day": 53.0}}
    num = lambda own, ps=(): {"id": "capacity", "owner": own, "metric": "orders_per_day", "pass_set": list(ps)}
    assert CB._capacity_kind(num(2), grid) == "small" and CB._capacity_kind(num(400), grid) == "day"
    assert CB._capacity_kind(num(40), grid) is None and CB._capacity_kind(num(2, [15.0]), grid) is None
    small = CB._capacity_sentence(num(2), "small", grid, {})
    assert small == ("You said about 2 orders a day; the simulated day gets out at least 31 even at the slowest "
                     "picking speed we tried, so a number this small cannot be checked on this floor. Set it aside to "
                     "check with your other numbers, or change it if it was a typo.")
    day = CB._capacity_sentence(num(400), "day", grid, {"orders": {"source": "synthetic", "per_day": 68}})
    assert day.startswith("You said about 400 orders a day; the simulated day has about 68 orders, so it gets out at "
                          "most 53 even at the fastest picking speed we tried. Use your number of orders")
    own_file = CB._capacity_sentence(num(400), "day", grid, {"orders": {"source": "csv"}})
    assert own_file.endswith("Change the number if it was a typo.")


def test_a_not_checked_sentence_never_asks_again_for_a_number_already_given():
    fin = CB._not_checked_text([{"id": "finish_time"}])
    assert fin.startswith("Your finish time fits any picking speed") and "orders you get out on a usual day" in fin
    assert "when picking usually finishes" not in fin
    both = CB._not_checked_text([{"id": "capacity"}, {"id": "finish_time"}])
    assert "Time 20 picks" in both and "when picking usually finishes" not in both
    assert CB._not_checked_text([{"id": "capacity"}]) == CB._NOT_CHECKED_MSG


# 4. synthetic judge -------------------------------------------------------
def test_judge_loses_in_march():
    rows = []
    for dtype in ("march", "november", "off_sick", "monday_backlog"):
        wins = 3 if dtype == "march" else 5
        for i in range(5):
            rows.append(_mkrow("%s:%d" % (dtype, 101 + i), dtype, 2, 2, 5.0,
                               4.9, win=(i < wins)))
    v = V.judge(rows, None, 10.0, textbook_ok=False, due=1000,
                training_only=True)
    assert v["reason"] == "loses in March"
    assert not v["verified"]


def test_judge_more_picker_hours():
    rows = []
    for dtype in ("march", "november", "off_sick", "monday_backlog"):
        for i in range(5):
            rows.append(_mkrow("%s:%d" % (dtype, 101 + i), dtype, 2, 2, 5.0,
                               5.0 * 1.0201, win=True, due=50))
    v = V.judge(rows, None, 10.0, textbook_ok=False, due=1000,
                training_only=True)
    assert v["reason"] == "more picker hours"


def test_judge_tie_recommends_textbook():
    rows = _full_wins()
    tb = _full_wins()
    v = V.judge(rows, tb, 10.0, textbook_ok=True, due=1000,
                training_only=True)
    assert v["tests"]["t3"]["result"] == "tie"
    assert v["recommend"] == "textbook"


def test_judge_no_textbook_recommends_proposal():
    rows = _full_wins()
    v = V.judge(rows, None, 10.0, textbook_ok=False, due=1000,
                training_only=True)
    assert v["tests"]["t3"]["result"] == "no_textbook"
    assert v["recommend"] == "proposal"


def test_judge_doesnt_pay_back():
    rows = _full_wins()
    v = V.judge(rows, None, -5.0, textbook_ok=False, due=1000,
                training_only=True)
    assert v["reason"] == "doesn't pay back"


def test_judge_late_only_verified():
    rows = []
    # late -10 over 20 days, flat picker-hours.
    for dtype in ("march", "november", "off_sick", "monday_backlog"):
        for i in range(5):
            nl = 1 if (dtype == "march" and i < 2) else 2
            # total cur=40, new=30 -> -10
            cur = 2
            new = cur - (0.5 if True else 0)
            rows.append(_mkrow("%s:%d" % (dtype, 101 + i), dtype, cur, cur,
                               5.0, 5.0, win=True, due=50))
    # Adjust to get exactly -10 with due 1000.
    rows2 = []
    cur_tot = 0
    for idx, r in enumerate(rows):
        drop = 1 if idx < 10 else 0
        r["new"]["late_orders"] = r["cur"]["late_orders"] - drop
        cur_tot += r["cur"]["late_orders"]
        rows2.append(r)
    v = V.judge(rows2, None, -5.0, textbook_ok=False, due=1000,
                training_only=True)
    assert v["verified"] and v["tests"]["t4"]["late_only"]
    # -5 with due 1000 counts as equal (not fewer).
    rows3 = []
    for idx, r in enumerate(_full_wins()):
        r["new"]["late_orders"] = r["cur"]["late_orders"] - (1 if idx < 5 else 0)
        rows3.append(r)
    v3 = V.judge(rows3, None, -5.0, textbook_ok=False, due=1000,
                 training_only=True)
    assert v3["reason"] == "doesn't pay back"


# 5. gate ------------------------------------------------------------------
def test_gate_closed():
    B.clear_cache()
    cfg = _tiny_config()
    cal = {"level": "not_checked", "proposals_allowed": False,
           "knob": {"shelf_s_per_line": 9.0}, "model_hash": "x"}
    with pytest.raises(V.GateClosed):
        V.verify_many(cfg, [{"id": "a", "patch": {}}], cal)
    cal2 = {"level": "checked", "proposals_allowed": True,
            "knob": {"shelf_s_per_line": 9.0}, "model_hash": "mismatch"}
    with pytest.raises(V.GateClosed):
        V.verify_many(cfg, [{"id": "a", "patch": {}}], cal2)


# 6. tiny patch ------------------------------------------------------------
def test_tiny_patch_not_verified():
    B.clear_cache()
    cfg = _tiny_config()
    cal = CB.calibrate(cfg, {"period": "march",
                             "capacity": {"metric": "x", "value": 1,
                                          "kind": "unknown"},
                             "misses_per_week": {"value": 1, "kind": "unknown"},
                             "overtime_h_per_week": {"value": 1,
                                                     "kind": "unknown"},
                             "finish_time": {"value": "x", "kind": "unknown"}},
                       stopwatch={"measured_s_per_pick": 25.5, "n_picks": 20,
                                  "shelf_s_per_line": 9.0},
                       days=["march:31", "march:32"], grid=SMALL_GRID,
                       refine=0)
    assert cal["level"] in ("checked", "partly_checked")
    out = V.verify_many(cfg, [{"id": "same", "patch": {}}], cal)
    res = out["results"][0]
    assert not res["verified"]
    assert res["reason"] == "loses in March"
    assert all(g["mark"] == "fail" for g in res["grid"])


# 7. money -----------------------------------------------------------------
def test_money_weekly():
    save = {"march": [1, 2, 3, 4, 5], "november": [2] * 5,
            "off_sick": [0] * 5, "monday_backlog": [1] * 5}
    cal = {"days_per_week": 5, "day_mix": {"march": 0.67, "november": 0.08,
                                           "off_sick": 0.05,
                                           "monday_backlog": 0.2}}
    hw = MO.weekly_hours(save, cal)
    assert hw["point"] == pytest.approx(11.85)
    assert hw["low"] == pytest.approx(8.5)
    assert hw["high"] == pytest.approx(15.2)
    m = MO.money(hw, wage=20.0)
    assert m["usd_per_week"]["point"] == pytest.approx(237.0)
    m2 = MO.money(hw, wage=None)
    assert m2["usd_per_week"] is None and m2["usd_per_year"] is None
    assert MO.one_off_hours(40, 4, 1) == pytest.approx(6.0)


# 8. best_textbook ---------------------------------------------------------
def test_best_textbook_cheaper_first(monkeypatch):
    B.clear_cache()
    cfg = _tiny_config()

    def _stub(jobs, workers=0, keep_payload=False, progress_cb=None):
        out = []
        for j in jobs:
            out.append({"key": "k", "day": j["day"],
                        "score": {"late_orders": 1, "picker_hours": 5.0,
                                  "lead_p90_min": 10.0, "n_orders_due": 10},
                        "payload": None, "error": None, "ms": 0.0})
        return out

    monkeypatch.setattr(B, "run_many", _stub)
    cal = {"level": "checked", "proposals_allowed": True,
           "knob": {"shelf_s_per_line": 9.0},
           "model_hash": V._model_hash_of(cfg),
           "interval": {"lo": 4.0, "hi": 60.0}}
    monkeypatch.setattr(V, "day_sets", lambda c: {
        "calibration": {}, "training": ["march:1", "march:2"],
        "held_out": ["march:101"], "held_out_kind": "generated",
        "n_late_days": None})
    cands = [{"id": "pricey", "patch": {"policy": "template"},
              "one_off": {"items_moved": 100, "changed_rules": 2,
                          "training_only": False}},
             {"id": "cheap", "patch": {},
              "one_off": {"items_moved": 0, "changed_rules": 0,
                          "training_only": True}}]
    best = V.best_textbook(cfg, cal, candidates=cands, workers=0)
    assert best["id"] == "cheap"


# 9. sensitivity -----------------------------------------------------------
def test_sensitivity_bounded():
    B.clear_cache()
    cfg = _tiny_config()
    cal = CB.calibrate(cfg, {"period": "march",
                             "capacity": {"metric": "x", "value": 1,
                                          "kind": "unknown"},
                             "misses_per_week": {"value": 1, "kind": "unknown"},
                             "overtime_h_per_week": {"value": 1,
                                                     "kind": "unknown"},
                             "finish_time": {"value": "x", "kind": "unknown"}},
                       stopwatch={"measured_s_per_pick": 25.5, "n_picks": 20,
                                  "shelf_s_per_line": 9.0},
                       days=["march:31", "march:32"], grid=SMALL_GRID,
                       refine=0)
    out = V.verify_many(cfg, [{"id": "tpl", "patch": {"policy": "template"}}],
                        cal, sensitivity_for="tpl")
    res = out["results"][0]
    base_point = float(res["money"]["hours_per_week"]["point"])
    sens = res["sensitivity"]
    if sens is None:
        direct = V._sensitivity(cfg, {"policy": "template"}, cal,
                                out["base"]["days"],
                                {"days_per_week": 5,
                                 "day_mix": {"march": 0.67, "november": 0.08,
                                             "off_sick": 0.05,
                                             "monday_backlog": 0.2}},
                                None, 50)
        assert float(direct["hours_per_week"]["point"]) <= base_point + 1e-9
    else:
        assert float(sens["hours_per_week"]["point"]) <= base_point + 1e-9
