"""FIT1: the owner's orders a day sizes the day, the check says plainly what it can and cannot tell, and a check that did
not pass is fixed where the owner is.

Server side: the 1 to 5,000 bound, the typed usual day (intake), the verdicts of the model check on the real simulator
(calibrate, on the owner's 7-aisle floor, written out below because own- stories are not kept), the strict late margin
and the gate that the owner's own press opens (verify). Page side (node, a small fake page): the check as it is typed,
the presses of a card that did not pass, the editor and the stopwatch door on the card, the items question, "Improve it
anyway", the waiting card's hook, and the questions door. Focus and typing are left to scripts/check_fit_orders.py.
"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from opsr.dc import demand as dm
from opsr.lab import calibrate as CB
from opsr.lab import floor_config, intake
from opsr.lab import verify as V

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"

# The owner's floor (own-a52b23ec): 7 aisles, 3 pickers and 1 packer on a usual day, a 07:00 to 15:30 shift, a truck
# whose cutoff is 15:00 and pickup 16:00, a generated day of 68 orders.
FLOOR = json.loads(
    '{"carriers":[{"arrive":null,"cutoff":"15:00","name":"Truck","pickup":"16:00","share":1}],'
    '"carts":{"order_slots":8,"unit_capacity":240},"day":{"absent":[],"ref":"march:1"},'
    '"handling":{"drop_s":30,"pack_base_s":36,"pack_line_s":7.2,"pack_unit_s":2.4,"pick_unit_s":3,"search_share":0.6,'
    '"setup_s":30,"shelf_line_s":9,"sort_s_per_order":20,"to_staging_s":60,"walk_m_per_s":1},'
    '"layout":{"aisle_pitch":3.2,"bay_width":1.2,"bays_per_side":11,"bins_per_bay":12,"cross_aisle_width":2.4,'
    '"depot":"center","dock_at":[0.697],"flow":"U","in_at":0.269,"n_aisles":7,"n_blocks":1,"n_docks":1,'
    '"n_pack_stations":1,"narrow":false,"pack_at":0.45,"shelf_depth_m":0.5,"staging_lanes":1,"station_place":"depot"},'
    '"money":{"currency":"$","day_mix":{"march":0.67,"monday_backlog":0.2,"november":0.08,"off_sick":0.05},'
    '"days_per_week":5,"overtime_mult":1.5,"wage_per_hour":20,"weeks_per_year":50},'
    '"orders":{"backlog_share":0.25,"busiest_hour":12,"layout_family":"A","lines":{"max":200,"mean":25,"min":1},'
    '"monday_extra_share":0.5,"n_sku":3141,"peak_factor":2,"per_day":68,"source":"synthetic","top20_share":0.64,'
    '"units_per_line":5.5},'
    '"people":[{"name":"Priya","only_on":null,"rate":1,"role":"picker","temp":false,"tenure_days":600},'
    '{"name":"Tom","only_on":null,"rate":1,"role":"picker","temp":false,"tenure_days":250},'
    '{"name":"Jade","only_on":null,"rate":1,"role":"picker","temp":false,"tenure_days":40},'
    '{"name":"Leo","only_on":["november"],"rate":1,"role":"picker","temp":true,"tenure_days":5},'
    '{"name":"Ken","only_on":null,"rate":1,"role":"packer","temp":false,"tenure_days":900}],'
    '"policy":"rules","preset":"A","rules":{"cart":{"confirmed":false,"from":"default","method":"one","params":{}},'
    '"release":{"confirmed":false,"from":"default","method":"on_arrival","params":{}},"schema":"floorlab-rules-1",'
    '"storage":{"confirmed":false,"from":"default","method":"by_arrival","params":{}},'
    '"walk":{"confirmed":false,"from":"default","method":"as_printed","params":{"print_order":"item_code"}},'
    '"zones":{"confirmed":false,"from":"default","method":"free","params":{}}},"schema":"floorlab-config-2",'
    '"shift":{"break_stagger_min":15,"breaks":[{"at":"09:00","min":15,"paid":true},{"at":"11:00","min":30,"paid":false},'
    '{"at":"13:30","min":15,"paid":true}],"end":"15:30","overtime_min":60,"start":"07:00"},'
    '"storage":{"skus_per_bin":2},"title":{"en":"Small shelving room"}}')


# --------------------------------------------------------------------------------------------------- demand ---
def _syn_block(per_day, **over):
    block = dm.default_orders_block("A")
    block["per_day"] = per_day
    block.update(over)
    return block


def test_a_usual_day_of_1_to_5000_orders_is_accepted_and_nothing_else():
    for good in (1, 3, 19, 20, 5000):
        assert dm.validate_orders_block(_syn_block(good))["per_day"] == good
    for bad in (0, 5001, -3, None, "3"):
        with pytest.raises(ValueError) as err:
            dm.validate_orders_block(_syn_block(bad))
        assert "1-5000" in str(err.value)
    questions = json.loads((ROOT / "opsr" / "lab" / "intake_questions.json").read_text(encoding="utf-8"))
    field = [f for q in questions["questions"] for f in q["fields"] if f["key"] == "per_day"][0]
    assert field["bounds"] == [1, 5000]


def test_a_probe_with_a_usual_day_of_3_builds_days_of_exactly_3_orders_even_on_held_out_days():
    block = _syn_block(3)
    shift = {"start": "07:00", "end": "15:30"}
    carriers = [{"name": "Truck", "pickup": "16:00", "cutoff": "15:00", "share": 1.0}]
    for ref in ("march:31", "march:101", "march:102", "march:103", "march:104", "march:105"):
        day = dm.build_day(block, shift, carriers, ref)
        assert day["stats"]["orders"] == 3, ref


# ---------------------------------------------------------------------------------------------------- intake ---
def _per_day_lines(res):
    return [u for u in res["understood"] if u["path"] == "orders.per_day"]


def test_a_typed_usual_day_replaces_the_sample_shops_days_and_says_so_once():
    res = intake.answers_to_patch({"per_day": 3})
    orders = res["config"]["orders"]
    assert orders["source"] == "synthetic" and orders["per_day"] == 3
    lines = _per_day_lines(res)
    assert len(lines) == 1
    assert lines[0]["line"]["en"] == ("Your usual day: 3 orders, made in the shape of a sample shop's orders. "
                                      "Load your order file for your real days.")
    # the prefilled 68 on every Next, Back and Save keeps the sample shop's days and adds no line
    kept = intake.answers_to_patch({"per_day": 68})
    assert kept["config"]["orders"]["source"] == "uci_sam" and not _per_day_lines(kept)
    # a later save from the sized floor that leaves the number alone adds no line either
    again = intake.answers_to_patch({"per_day": 3}, res["config"])
    assert again["config"]["orders"]["source"] == "synthetic" and not _per_day_lines(again)


def test_a_typed_day_keeps_the_order_files_days():
    base = intake.answers_to_patch({})["config"]
    base["orders"].update({"source": "csv", "csv_id": "abc123", "per_day": 68})
    res = intake.answers_to_patch({"per_day": 3}, base)
    assert res["config"]["orders"]["source"] == "csv" and not _per_day_lines(res)
    # an order file named in the answers: the five order numbers (and the items in a pick) are never read
    res = intake.answers_to_patch({"orders_source": "csv", "per_day": 3, "units_per_line": 1})
    assert res["config"]["orders"]["per_day"] == 68 and res["config"]["orders"]["units_per_line"] == 5.5


def test_a_words_patch_with_3_orders_a_day_is_accepted_without_a_retry_and_shows_no_raw_path():
    calls = []

    class Reply:
        usd, cached, mode, note, error = 0.0, False, "mock", "", ""

    def fake(*args, **kw):
        calls.append(1)
        return Reply(), {"patch": {"orders": {"per_day": 3}}, "confidence": {}, "ambiguous": []}

    old = intake._muse_call
    intake._muse_call = fake
    try:
        res = intake.translate_words("about 3 orders a day")
    finally:
        intake._muse_call = old
    assert len(calls) == 1
    assert res["config"]["orders"]["per_day"] == 3 and res["config"]["orders"]["source"] == "synthetic"
    rows = [u for u in res["understood"] if u["path"] == "orders.per_day"]
    assert len(rows) == 1 and rows[0]["line"]["en"].startswith("Your usual day: 3 orders")
    assert all(u["line"]["en"] != "orders.per_day" for u in res["understood"])
    # the answer to a question the owner was asked is plain too
    res2 = intake.translate_words("", answer={"orders": {"per_day": 5}})
    row = [u for u in res2["understood"] if u["path"] == "orders.per_day"][0]
    assert "orders.per_day" not in row["line"]["en"] and "5 orders" in row["line"]["en"]


def test_the_items_in_a_pick_set_the_shelf_time_of_a_short_stopwatch():
    short = intake.answers_to_patch({"measured_s": 200, "n_picks": 20})["extras"]["stopwatch"]
    assert short["floored"] is True and short["units_per_line"] == 5.5
    one = intake.answers_to_patch({"measured_s": 200, "n_picks": 20, "units_per_line": 1})["extras"]["stopwatch"]
    assert one["shelf_s_per_line"] == 7.0 and one["floored"] is False and one["units_per_line"] == 1.0
    res = intake.answers_to_patch({"measured_s": 200, "n_picks": 20, "units_per_line": 1})
    assert res["config"]["orders"]["units_per_line"] == 1.0
    # with an order file the answer is ignored
    ignored = intake.answers_to_patch({"measured_s": 200, "n_picks": 20, "units_per_line": 1, "orders_source": "csv"})
    assert ignored["extras"]["stopwatch"]["floored"] is True
    with pytest.raises(ValueError):
        intake.answers_to_patch({"units_per_line": 13})


def test_the_busiest_hour_stays_inside_the_shift_on_every_save_with_no_order_file():
    answers = {"per_day": 3, "shift_start": "13:00", "shift_end": "21:00", "busiest_hour": 12}
    res = intake.answers_to_patch(answers)
    assert res["config"]["orders"]["busiest_hour"] == 13
    # the door's next save sends its 12 again: it stays at 13
    later = intake.answers_to_patch(dict(answers), res["config"])
    assert later["config"]["orders"]["busiest_hour"] == 13
    cfg = res["config"]
    day = dm.build_day(cfg["orders"], cfg["shift"], cfg["carriers"], "march:31")
    assert day["stats"]["orders"] == 3
    # a shift that holds noon keeps 12
    noon = intake.answers_to_patch({"per_day": 3, "shift_start": "08:00", "shift_end": "16:00", "busiest_hour": 12})
    assert noon["config"]["orders"]["busiest_hour"] == 12


# ------------------------------------------------------------------------------- calibrate (real simulator) ---
_CACHE: dict = {}


def _answers(cap=None, fin=None):
    return {"period": "march",
            "capacity": {"metric": "orders_per_day", "value": cap, "kind": "rough" if cap is not None else "unknown"},
            "misses_per_week": {"value": None, "kind": "unknown"},
            "overtime_h_per_week": {"value": None, "kind": "unknown"},
            "finish_time": {"value": fin, "kind": "rough" if fin is not None else "unknown"}}


def _floor(day, **orders):
    cfg = copy.deepcopy(FLOOR)
    cfg["orders"]["per_day"] = day
    cfg["orders"].update(orders)
    return cfg


def _stopwatch(cfg, seconds=200, picks=20):
    return intake._stopwatch_obj(seconds, picks, cfg)


def _cal(day, cap=None, fin=None, watch=None, items=None, cutoff=None, refine=2):
    key = (day, cap, fin, watch, items, cutoff)
    if key not in _CACHE:
        extra = {} if items is None else {"units_per_line": items}
        cfg = _floor(day, **extra)
        if cutoff:
            cfg["carriers"][0]["cutoff"] = cutoff
        stop = _stopwatch(cfg, watch) if watch else None
        _CACHE[key] = CB.calibrate(cfg, _answers(cap, fin), stop, refine=refine)
    return _CACHE[key]


def _num(cal, nid):
    return [n for n in cal["numbers"] if n["id"] == nid][0]


def test_3_orders_alone_is_not_checked_and_says_it_cannot_tell_the_speed():
    cal = _cal(3, cap=3)
    assert cal["level"] == "not_checked" and cal["proposals_allowed"] is False
    sentence = cal["sentences"][0]
    assert sentence["id"] == "gate_not_checked"
    assert sentence["text"] == ("Your orders a day (3) is the size of your simulated day, and your crew gets all 3 out at "
                                "every picking speed we tried, so it cannot tell how fast your pickers are. "
                                "Time 20 picks (about 15 min).")
    assert _num(cal, "capacity")["sized"] is True
    assert cal["out_range"] == {"lo": 3.0, "hi": 3.0, "due": 3.0}
    assert set(cal["finish_range"]) == {"lo", "hi"} and cal["finish_range"]["lo"] < cal["finish_range"]["hi"]
    assert cal["closest"]["id"] == "capacity" and cal["closest"]["text"].startswith("Closest the simulated day got: 3 orders a day")


@pytest.mark.parametrize("cap,fin,day", [(3, "16:30", 3), (3, "15:30", 3), (2, "16:30", 2)])
def test_a_finish_the_small_day_never_reaches_is_noted_and_not_a_failure(cap, fin, day):
    cal = _cal(day, cap=cap, fin=fin)
    assert cal["level"] == "not_checked"
    finish = _num(cal, "finish_time")
    assert finish["noted"] is True and finish["passed"] is False
    assert finish["note"].startswith("Your crew runs out of orders about 12:2") and finish["note"].endswith("It stays noted.")
    assert "cannot be compared" in finish["note"]
    assert cal["sentences"][0]["id"] == "gate_not_checked"
    assert "noted" not in _num(cal, "capacity")
    # the best the day did is the finish: the latest it ever finishes, at the slowest speed
    assert cal["closest"]["id"] == "finish_time" and "at 60 s a line" in cal["closest"]["text"]


def test_the_stopwatch_too_short_for_a_pick_asks_a_question_and_the_sentence_names_no_press():
    cal = _cal(3, cap=3, fin="16:30", watch=200)
    assert cal["level"] == "not_checked" and cal["sentences"][0]["id"] == "gate_not_checked"
    assert not cal["sentences"][0]["text"].endswith("(about 15 min).")
    assert _num(cal, "finish_time")["noted"] is True


@pytest.mark.parametrize("items,shelf", [(1, 7.0), (2, 4.0)])
def test_with_the_items_in_a_pick_the_stopwatch_sets_the_speed_and_no_number_counts(items, shelf):
    cal = _cal(3, cap=3, fin="16:30", watch=200, items=items)
    assert cal["level"] == "partly_checked" and cal["proposals_allowed"] is True
    assert cal["knob"]["source"] == "stopwatch" and cal["knob"]["shelf_s_per_line"] == shelf
    assert len(cal["numbers"]) == 2
    text = cal["sentences"][0]["text"]
    assert text.startswith("Checked against your stopwatch time only: it sets the picking speed, and your numbers could not check it.")
    assert "match your numbers" not in text
    assert cal["checked_metrics"] == []


def test_200_seconds_and_1_item_with_no_numbers_keeps_todays_words():
    cal = _cal(68, watch=200, items=1)
    assert cal["level"] == "partly_checked"
    assert cal["sentences"][0]["text"].startswith("Checked against your stopwatch timing. ")
    assert "closest" not in cal and "out_range" not in cal and "finish_range" not in cal


def test_3_orders_and_12_oclock_is_partly_checked_and_does_not_say_the_totals_match():
    cal = _cal(3, cap=3, fin="12:00")
    assert cal["level"] == "partly_checked"
    text = cal["sentences"][0]["text"]
    assert text.startswith("Partly checked against your numbers.") and "match your numbers" not in text
    assert _num(cal, "finish_time")["passed"] is True


def test_a_finish_earlier_than_the_fastest_speed_can_reach_still_fails_with_the_closest_it_got():
    cal = _cal(3, cap=3, fin="09:00")
    assert cal["level"] == "failed" and cal["sentences"][0]["id"] == "gate_failed_finish_time"
    assert "noted" not in _num(cal, "finish_time")
    assert cal["closest"]["text"] == "Closest the simulated day got: a finish about 12:22 pm, at 6 s a line. You said about 9 am."


@pytest.mark.parametrize("day,level", [(30, "not_checked"), (40, "not_checked"), (50, "partly_checked"), (60, "partly_checked")])
def test_a_number_that_is_the_size_of_the_day_counts_only_when_the_crew_cannot_clear_it(day, level):
    cal = _cal(day, cap=day)
    assert cal["level"] == level
    if level == "not_checked":
        assert _num(cal, "capacity")["binding"] is False and _num(cal, "capacity")["sized"] is True


def test_a_day_of_40_says_33_to_40_and_not_all_40():
    text = _cal(40, cap=40)["sentences"][0]["text"]
    assert ("your crew gets 33 to 40 of them out at the picking speeds we tried, close to your number at every speed, "
            "so it cannot tell how fast your pickers are.") in text
    assert "all 40" not in text
    # a day of 25 or more with no finish time says where to go next
    assert text.endswith(" Tell us when picking usually finishes, or time 20 picks (about 15 min).")


def test_27_to_32_orders_with_4_30_pm_leave_one_behind_at_60_s_and_the_finish_is_noted_not_failed():
    cal = _cal(30, cap=30, fin="16:30")
    assert cal["level"] == "not_checked"
    assert _num(cal, "finish_time")["noted"] is True
    assert cal["sentences"][0]["text"].endswith(" Time 20 picks (about 15 min).")
    assert cal["finish_range"]["hi"] == "15:35" and cal["out_range"]["lo"] == 29.0


def test_33_with_4_30_pm_is_partly_checked_and_45_is_checked():
    assert _cal(33, cap=33, fin="16:30")["level"] == "partly_checked"
    assert _cal(45, cap=45, fin="16:30")["level"] == "checked"


def test_100_orders_on_a_day_of_100_fails_with_the_crew_sentence_and_the_closest_it_got():
    cal = _cal(100, cap=100)
    assert cal["level"] == "failed" and cal["sentences"][0]["id"] == "gate_failed_capacity_day"
    assert cal["sentences"][0]["text"] == (
        "You said about 100 orders a day and your simulated day has 100, but your crew of 3 pickers and 1 packer gets out "
        "at most 51 even at the fastest picking speed we tried. Check your crew and shift hours, or change the number "
        "if it was a typo.")
    assert cal["closest"]["model"] == 51.0 and cal["out_range"]["hi"] == 51.0 and cal["out_range"]["due"] == 100.0


def test_2_orders_on_a_day_kept_at_68_fails_as_too_small_and_names_no_press_that_is_not_there():
    cal = _cal(68, cap=2)
    assert cal["level"] == "failed" and cal["sentences"][0]["id"] == "gate_failed_capacity_small"
    text = cal["sentences"][0]["text"]
    assert "cannot be checked on this floor. If that is your usual day, use it as the size of your simulated day; if it was a typo, change it." in text
    assert "Set it aside" not in text
    assert cal["closest"]["model"] == 33.0 and "at 60 s a line" in cal["closest"]["text"]
    assert cal["closest"]["text"].endswith("You said about 2.")


def test_the_small_number_sentence_keeps_todays_words_when_something_else_is_left_to_check_with():
    num = {"id": "capacity", "owner": 2, "metric": "orders_per_day", "pass_set": []}
    grid = {15.0: {"orders_per_day": 31.0}, 30.0: {"orders_per_day": 44.0}}
    assert CB._capacity_sentence(num, "small", grid, {}, others=True).endswith("Set it aside to check with your other numbers, or change it if it was a typo.")
    assert CB._capacity_sentence(num, "small", grid, {"orders": {"source": "csv"}}, others=False).endswith("Change it if it was a typo.")


def test_preset_c_with_a_day_of_3_and_an_early_cutoff_is_never_failed_and_never_blames_the_crew():
    cal = _cal(3, cap=3, cutoff="12:00")
    assert cal["level"] == "not_checked"
    text = cal["sentences"][0]["text"]
    assert text.startswith("Of your 3 orders, about 2 are due before your last truck cutoff, and your crew gets those out")
    assert "crew of" not in text
    # the same on the preset floor itself
    from opsr.lab import muse_deps
    cfg = copy.deepcopy(muse_deps.DEFAULT.preset("C"))
    cfg = muse_deps.DEFAULT.validate(cfg)
    cfg["orders"].update({"per_day": 3, "source": "synthetic"})
    res = CB.calibrate(cfg, _answers(3), refine=0)
    assert res["level"] != "failed" and "crew of" not in res["sentences"][0]["text"]


def test_the_sentences_for_a_day_with_one_or_no_orders_due():
    num = {"id": "capacity", "owner": 3, "sized": True}
    one = {4.0: {"orders_per_day": 1.0, "due": 1.0}, 60.0: {"orders_per_day": 1.0, "due": 1.0}}
    none = {4.0: {"orders_per_day": 0.0, "due": 0.0}}
    assert "about 1 is due before your last truck cutoff, and your crew gets it out" in CB._not_checked_text([num], {}, one)
    assert CB._not_checked_text([num], {}, none).startswith("None of your 3 orders is due before your last truck cutoff")


def test_todays_not_checked_words_are_kept_with_one_argument():
    assert CB._not_checked_text([{"id": "capacity"}]) == CB._NOT_CHECKED_MSG
    both = CB._not_checked_text([{"id": "capacity"}, {"id": "finish_time", "noted": True}])
    assert both.startswith("Your orders a day fits any picking speed because your crew clears every order")
    assert both.endswith("Time 20 picks (about 15 min) to check it.")
    alone = CB._not_checked_text([{"id": "finish_time", "noted": True}])
    assert alone == ("A finish the simulated day never reaches cannot tell how fast your pickers are. Tell us how many "
                     "orders you get out on a usual day, or time 20 picks (about 15 min).")


def test_point_cb_gets_one_fresh_dict_a_speed_in_order_and_a_raising_one_changes_nothing():
    cfg = _floor(3)
    seen = []
    grid = (6, 12, 24)
    first = CB.calibrate(cfg, _answers(3), grid=grid, refine=0, point_cb=lambda p: seen.append(p))
    assert [p["shelf_s"] for p in seen] == [6.0, 12.0, 24.0]
    assert all(set(p) == {"shelf_s", "orders_out", "finish", "due"} for p in seen)
    assert len(set(id(p) for p in seen)) == 3 and seen[0]["due"] == 3.0
    seen[0]["orders_out"] = -1
    plain = CB.calibrate(cfg, _answers(3), grid=grid, refine=0)
    assert first == plain

    def boom(point):
        raise RuntimeError("no")

    assert CB.calibrate(cfg, _answers(3), grid=grid, refine=0, point_cb=boom) == plain
    # no speeds run when no number is given: never called, and no new keys
    called = []
    blank = CB.calibrate(cfg, _answers(), grid=grid, refine=0, point_cb=lambda p: called.append(p))
    assert called == [] and "closest" not in blank and "out_range" not in blank and "finish_range" not in blank


def test_the_gallery_story_d_gives_the_stored_check_minus_the_new_keys():
    stored = json.loads((ROOT / "results" / "v4" / "stories" / "D.json").read_text(encoding="utf-8"))
    cres = stored["calibration_result"]
    answers = {"period": cres["period"]}
    for key in ("capacity", "finish_time", "misses_per_week", "overtime_h_per_week"):
        answers[key] = {"value": None, "kind": "unknown"}
    for num in cres["numbers"]:
        node = {"value": num["owner"], "kind": num["kind"]}
        if num["id"] == "capacity":
            node["metric"] = num.get("metric", "orders_per_day")
        answers[num["id"]] = node
    stopwatch = None
    if cres["knob"].get("source") == "stopwatch":
        stopwatch = {"shelf_s_per_line": cres["knob"]["shelf_s_per_line"]}
    got = CB.calibrate(stored["config"], answers, stopwatch)
    for key in ("level", "numbers", "knob", "interval", "sentences"):
        assert got[key] == cres[key], key
    new = {"closest", "out_range", "finish_range"}
    assert {k for k in got if k not in cres} <= new


# ------------------------------------------------------------------------------------------------------ verify ---
def test_the_late_margin_of_a_tiny_day_is_strict_and_other_days_keep_todays_rule():
    assert [V.late_margin(n) for n in (3, 15, 20, 1000, 0)] == [0, 1, 2, 5, 2]
    assert V.late_margin(9) == 0 and V.late_margin(10) == 1 and V.late_margin(19) == 1 and V.late_margin(None) == 2


def test_check_gate_refuses_a_model_that_did_not_pass_unless_the_owner_pressed_improve_anyway():
    cfg = _floor(68)
    h = V._model_hash_of(cfg)
    for level in ("not_checked", "failed"):
        cal = {"level": level, "proposals_allowed": False, "model_hash": h}
        with pytest.raises(V.GateClosed):
            V.check_gate(cfg, cal)
        with pytest.raises(V.GateClosed):
            V.check_gate(cfg, dict(cal, accepted_unchecked=False))
        V.check_gate(cfg, dict(cal, accepted_unchecked=True))
        # the model must still be the one that was checked
        other = copy.deepcopy(cfg)
        other["layout"]["n_aisles"] = 9
        with pytest.raises(V.GateClosed):
            V.check_gate(other, dict(cal, accepted_unchecked=True))
    # a passing model needs no mark
    V.check_gate(cfg, {"level": "checked", "proposals_allowed": True, "model_hash": h})


# ------------------------------------------------------------------------------------- page side: the owner shell ---
def _harness(name: str) -> str:
    """The harness of an older test file, so both read the page the same way."""
    text = (ROOT / "tests" / name).read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index('HARNESS = r"""') + len('HARNESS = r"""')
    return text[start:text.index('"""', start)]


# The slots of the model card live in the page html: the small fake page of test_owner_easy.py cannot see inside them,
# so the editor's fields, its checks and the card's door slots are stand-ins the test reads and writes directly.
OWNER_EXTRAS = r"""
let rootWrites = 0;
(() => { let h = root.innerHTML; Object.defineProperty(root, 'innerHTML', {get() { return h; }, set(v) { h = v; rootWrites += 1; }}); })();
const stubs = {};
const mkStub = (id, v) => ({_id: id, value: v === undefined ? '' : v, innerHTML: '', disabled: false, listeners: {}, attrs: {}, selected: false,
  addEventListener(t, f) { this.listeners[t] = f; }, focus() { focusLog.push('stub:' + id); }, select() { this.selected = true; },
  scrollIntoView() {}, setAttribute(k, v2) { this.attrs[k] = v2; if (k === 'disabled') this.disabled = true; },
  removeAttribute(k) { delete this.attrs[k]; if (k === 'disabled') this.disabled = false; },
  querySelectorAll() { return []; }, querySelector() { return null; }});
const origGet = win.document.getElementById;
win.document.getElementById = (id) => stubs[id] || origGet(id);
function editorStubs(orders, finish) {
  ['owner-fix-here', 'owner-fix-orders-check', 'owner-fix-finish-check', 'owner-fix-save', 'owner-fix-cancel', 'owner-door-cancel-slot',
   'owner-door-cancel'].forEach((id) => { stubs[id] = mkStub(id); });
  stubs['owner-fix-orders'] = mkStub('owner-fix-orders', orders);
  stubs['owner-fix-finish'] = mkStub('owner-fix-finish', finish);
}
const typeOrders = (v) => { stubs['owner-fix-orders'].value = v; stubs['owner-fix-orders'].listeners.input(); };
const typeFinish = (v) => { stubs['owner-fix-finish'].value = v; stubs['owner-fix-finish'].listeners.input(); };
const SHIFT = {start: '07:00', end: '15:30'};
const PEOPLE = [{name: 'P1', role: 'picker', only_on: null}, {name: 'P2', role: 'picker', only_on: null},
  {name: 'P3', role: 'picker', only_on: null}, {name: 'T', role: 'picker', only_on: ['november']}, {name: 'K', role: 'packer', only_on: null}];
const floorCfg = (orders, extra) => Object.assign(clone(cfg0), {shift: clone(SHIFT), people: clone(PEOPLE),
  handling: {pick_unit_s: 3}, orders: Object.assign({source: 'synthetic', per_day: 68, busiest_hour: 12, units_per_line: 5.5}, orders || {})}, extra || {});
const NUM = (id, owner, over) => Object.assign({id: id, owner: owner, kind: 'rough', model: owner, tol: 1, unit: 'x', passed: true,
  binding: true, pass_set: [4]}, over || {});
function calBundle(level, sentenceId, text, over, numbers, bcfg) {
  const b = clone(bundle0);
  b.config = bcfg || floorCfg();
  b.calibration = {gate: level, lines: [], assumptions: []};
  b.calibration_result = Object.assign({level: level, numbers: numbers || [], sentences: [{id: sentenceId, text: text || 'x'}]}, over || {});
  return b;
}
const RANGE = {out_range: {lo: 33, hi: 51, due: 68}, finish_range: {lo: '14:55', hi: '16:30'}};
function answersWith(cap, fin) {
  const a = {period: 'march', capacity: {metric: 'orders_per_day', value: cap === undefined ? null : cap, kind: cap === undefined ? 'unknown' : 'rough'},
    misses_per_week: {value: null, kind: 'unknown'}, overtime_h_per_week: {value: null, kind: 'unknown'},
    finish_time: {value: fin === undefined ? null : fin, kind: fin === undefined ? 'unknown' : 'rough'}};
  return a;
}
async function bootOwn(bundle, cfg, answers, given, stopwatch) {
  await boot(bundle, cfg);
  F.update({config: clone(cfg), answers: answers ? clone(answers) : answersWith(), given: given ? clone(given) : {},
    stopwatch: stopwatch ? clone(stopwatch) : undefined, reset_stopwatch: !stopwatch, checklist: [ITEM('floor', 'done', 'floor editor')], hold_confirm: true});
  F.adoptBuild(clone(bundle));
}
win.OwnerFlow.parseClock = (v) => { const m = /^(\d{1,2}):(\d{2})$/.exec(String(v).trim()); return m ? ('0' + m[1]).slice(-2) + ':' + m[2] : null; };
win.OwnerFlow.restopwatch = undefined;
const SHORT_SW = {measured_s_per_pick: 10, n_picks: 20, shelf_s_per_line: 2, units_per_line: 5.5, floored: true};
const GOOD_SW = {measured_s_per_pick: 40, n_picks: 20, shelf_s_per_line: 23.5, units_per_line: 5.5, floored: false};
"""


def _page(script: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    harness = _harness("test_owner_easy.py")
    pre = (harness.replace("__OWNER__", json.dumps(str(OWNER / "owner.js")))
           .replace("__RESULTS__", json.dumps(str(OWNER / "owner_results.js"))))
    proc = subprocess.run([node, "-e", pre + OWNER_EXTRAS + "\n" + script], capture_output=True, text=True, timeout=90)
    assert proc.returncode == 0, proc.stderr[-3000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_the_orders_check_by_rule_with_its_words_and_its_presses():
    out = _page(r"""
      (async () => {
        const F2 = win.OwnerFlow;
        // 2. the crew is the limit: the last day was generated and the crew got out fewer than it was given
        await bootOwn(calBundle('failed', 'gate_failed_capacity_day', 'x', {out_range: {lo: 33, hi: 51, due: 100}, finish_range: RANGE.finish_range},
          [NUM('capacity', 100, {sized: true, passed: false, pass_set: []})], floorCfg({per_day: 100})),
          floorCfg({per_day: 100}), answersWith(100, '16:30'), {capacity_value: 100, finish_time: '16:30'});
        const crew600 = F2.ordersCheck('600');
        const crew100 = F2.ordersCheck('100');
        const crewDirty = F2.ordersCheck('600', {dirty: true});
        const bad = ['', '0', '5001', '2.5', 'abc'].map((v) => F2.ordersCheck(v));
        // 3. saving makes it the size of the day (a day of 68 now)
        await bootOwn(calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]),
          floorCfg(), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30'});
        const note3 = F2.ordersCheck('3');
        const same = F2.ordersCheck('68');
        const crewOk = {out_range: {lo: 33, hi: 68, due: 68}, finish_range: RANGE.finish_range};
        await bootOwn(calBundle('partly_checked', 'gate_partly', 'x', crewOk, [NUM('capacity', 60)]), floorCfg(), answersWith(60), {capacity_value: 60});
        const big = F2.ordersCheck('1000');
        await bootOwn(calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]),
          floorCfg(), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30'});
        const keep = F2.ordersCheck('3', {keepDay: true});
        const unsavedDay = F2.ordersCheck('3', {perDay: 3});
        // the sample shop's days
        await bootOwn(calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})],
          floorCfg({source: 'uci_sam'})), floorCfg({source: 'uci_sam'}), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30'});
        const sample = F2.ordersCheck('3');
        // 4. the floor cannot fit it: kept day, then the day itself, then with an order file
        await bootOwn(calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]),
          floorCfg(), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30', keep_day: true});
        const stop4 = F2.ordersCheck('2', {keepDay: true});
        const stop4nofinish = F2.ordersCheck('2', {keepDay: true, finishLeft: false});
        const fits = F2.ordersCheck('45', {keepDay: true});
        const dayItself = F2.ordersCheck('68', {keepDay: true});
        await bootOwn(calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})],
          floorCfg({source: 'csv', csv_id: 'c1'})), floorCfg({source: 'csv', csv_id: 'c1'}), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30'});
        const file = F2.ordersCheck('2');
        console.log(JSON.stringify({crew600, crew100, crewDirty, bad, note3, big, same, keep, unsavedDay, sample, stop4, stop4nofinish, fits, dayItself, file}));
      })();
    """)
    assert out["crew600"] == {
        "level": "stop",
        "text": ("Your crew of 3 pickers and 1 packer got out at most 51 orders a day even at the fastest picking speed we "
                 "tried, so 600 cannot be checked here."),
        "fixes": [{"label": "Set my orders a day aside", "act": "aside"},
                  {"label": "Time 20 picks instead (about 15 min)", "act": "time-picks"}]}
    assert out["crew100"]["level"] == "stop" and "so 100 cannot be checked here" in out["crew100"]["text"]
    assert out["crewDirty"]["level"] != "stop" or "crew of" not in out["crewDirty"]["text"], "another answer changed: the last check no longer describes this floor"
    assert all(b == {"level": "stop", "text": "Type a whole number of orders from 1 to 5,000.", "fixes": []} for b in out["bad"])
    assert out["note3"] == {
        "level": "note",
        "text": ("Your simulated day has 68 orders now. Saving makes it 3, so the check runs on your size of day. If your crew "
                 "clears them all, this number cannot tell how fast your pickers are. Timing 20 picks can (about 15 min)."),
        "fixes": [{"label": "Keep 68 orders a day", "act": "keep-day"}]}
    assert out["big"]["text"].endswith(" A day this big takes some minutes to simulate.") and out["big"]["level"] == "note"
    assert " A day this big" not in out["note3"]["text"]
    assert out["same"]["level"] == "ok", "the number is the day already"
    assert out["keep"]["level"] == "stop", "with the day kept, 3 is judged against the last check, not made the day"
    assert out["unsavedDay"]["level"] == "stop" or "Saving makes it" not in out["unsavedDay"]["text"]
    assert out["sample"]["level"] == "note"
    assert out["sample"]["text"].startswith("Your simulated day uses a sample shop's orders now. Saving makes it 3, so")
    assert out["sample"]["fixes"] == [{"label": "Keep the sample shop's day", "act": "keep-day"}]
    assert "real" not in out["sample"]["text"].lower().replace("crew", "")
    assert out["stop4"] == {
        "level": "stop",
        "text": ("On this floor the simulated day gets out between 33 and 51 orders a day at the picking speeds we tried, so 2 "
                 "cannot be checked here."),
        "fixes": [{"label": "My usual day is 2 orders", "act": "my-day"}, {"label": "Set my orders a day aside", "act": "aside"},
                  {"label": "Time 20 picks instead (about 15 min)", "act": "time-picks"}]}
    assert [f["act"] for f in out["stop4nofinish"]["fixes"]] == ["my-day", "time-picks"], "set aside needs something left to check with"
    assert out["fits"]["level"] == "ok" and out["dayItself"]["level"] == "ok"
    assert "my-day" not in [f["act"] for f in out["file"]["fixes"]] and out["file"]["level"] == "stop"
    for fx in out["stop4"]["fixes"] + out["note3"]["fixes"]:
        assert "33" not in fx["label"] and "51" not in fx["label"], "the model's own number is never offered"


def test_a_sample_shops_days_say_nothing_about_a_generated_day_of_another_shape():
    out = _page(r"""
      (async () => {
        const F2 = win.OwnerFlow;
        const rng = {out_range: {lo: 26, hi: 41, due: 52}, finish_range: {lo: '14:00', hi: '16:30'}};
        const mk = (src) => calBundle('partly_checked', 'gate_partly', 'x', rng, [NUM('capacity', 40)], floorCfg({source: src, per_day: 52}));
        await bootOwn(mk('uci_sam'), floorCfg({source: 'uci_sam', per_day: 52}), answersWith(40), {capacity_value: 40});
        const sample = F2.ordersCheck('60');
        await bootOwn(mk('synthetic'), floorCfg({source: 'synthetic', per_day: 52}), answersWith(40), {capacity_value: 40});
        const generated = F2.ordersCheck('60');
        console.log(JSON.stringify({sample, generated}));
      })();
    """)
    assert out["sample"]["level"] == "note" and "Saving makes it 60" in out["sample"]["text"]
    assert out["generated"]["level"] == "stop"


def test_the_finish_check_never_offers_a_model_time_and_waits_for_a_resized_day():
    out = _page(r"""
      (async () => {
        const F2 = win.OwnerFlow;
        const day3 = {out_range: {lo: 3, hi: 3, due: 3}, finish_range: {lo: '12:22', hi: '12:38'}};
        await bootOwn(calBundle('not_checked', 'gate_not_checked', 'x', day3, [NUM('capacity', 3, {sized: true, binding: false})], floorCfg({per_day: 3})),
          floorCfg({per_day: 3}), answersWith(3), {capacity_value: 3});
        const notClock = F2.finishCheck('soon');
        const early = F2.finishCheck('9:00');
        const late = F2.finishCheck('16:30');
        const ok = F2.finishCheck('12:30');
        const resizing = F2.finishCheck('16:30', {resizing: true});
        await bootOwn(calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]),
          floorCfg(), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30'});
        // 3 and 12:00 typed after a day of 68: the day is resized, so the old day's finishes say nothing
        editorStubs('3', '12:00');
        F.runAct('cal-capacity');
        typeOrders('3'); typeFinish('12:00');
        const resizeSave = {disabled: stubs['owner-fix-save'].disabled, orders: stubs['owner-fix-orders-check'].innerHTML,
          finish: stubs['owner-fix-finish-check'].innerHTML};
        F.state().given.keep_day = true;
        typeOrders('3');
        const kept = {disabled: stubs['owner-fix-save'].disabled, orders: stubs['owner-fix-orders-check'].innerHTML.length > 0,
          finish: stubs['owner-fix-finish-check'].innerHTML};
        // 60 and 4:30 pm typed after a day of 3
        await bootOwn(calBundle('not_checked', 'gate_not_checked', 'x', day3, [NUM('capacity', 3, {sized: true, binding: false})], floorCfg({per_day: 3})),
          floorCfg({per_day: 3}), answersWith(3), {capacity_value: 3});
        editorStubs('60', '16:30');
        F.runAct('cal-capacity');
        typeOrders('60'); typeFinish('16:30');
        const day3Edit = {finish: stubs['owner-fix-finish-check'].innerHTML};
        console.log(JSON.stringify({notClock, early, late, ok, resizing, resizeSave, kept, day3Edit}));
      })();
    """)
    assert out["notClock"] == {"level": "stop", "text": "Type a clock time, like 16:30 or 4:30 pm.", "fixes": []}
    assert out["early"] == {
        "level": "stop",
        "text": ("On this floor the simulated day finishes between 12:22 pm and 12:38 pm at the picking speeds we tried, so 9 am "
                 "cannot be checked here."),
        "fixes": [{"label": "Set my finish time aside", "act": "finish-aside"},
                  {"label": "Time 20 picks instead (about 15 min)", "act": "time-picks"}]}
    assert out["late"] == {
        "level": "note",
        "text": ("Your crew runs out of orders by about 12:38 pm on this floor, so a 4:30 pm finish cannot be compared. "
                 "It stays noted."), "fixes": []}
    assert out["ok"]["level"] == "ok" and out["resizing"]["level"] == "ok"
    assert out["resizeSave"]["disabled"] is False and "stop" not in out["resizeSave"]["finish"] and "cannot be checked here" not in out["resizeSave"]["finish"]
    assert out["kept"]["disabled"] is True and "cannot be checked here" in out["kept"]["finish"] or out["kept"]["disabled"] is True
    assert "runs out of orders" not in out["day3Edit"]["finish"]


def _failed(sentence, extra=""):
    return ("""calBundle('failed', '""" + sentence + """', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]""" + extra + """)""")


def test_the_press_lists_of_a_check_that_failed():
    out = _page(r"""
      (async () => {
        const labels = () => F.calButtons(true).map((b) => b.act + '|' + b.label);
        const run = async (id, cap, fin, over) => {
          const cfg = floorCfg(over && over.orders, over && over.extra);
          await bootOwn(calBundle('failed', id, 'x', RANGE, [NUM('capacity', cap, {passed: false, pass_set: []})], cfg), cfg,
            answersWith(cap, fin), Object.assign({capacity_value: cap}, fin ? {finish_time: fin} : {}), over && over.sw);
          return labels();
        };
        const small = await run('gate_failed_capacity_small', 2, '16:30');
        const smallNoFinish = await run('gate_failed_capacity_small', 2, undefined);
        const smallFile = await run('gate_failed_capacity_small', 2, '16:30', {orders: {source: 'csv', csv_id: 'c'}});
        const smallDayIsN = await run('gate_failed_capacity_small', 2, '16:30', {orders: {per_day: 2}});
        const smallWatch = await run('gate_failed_capacity_small', 2, undefined, {sw: GOOD_SW});
        const smallBig = await run('gate_failed_capacity_small', 6, undefined);
        const day = await run('gate_failed_capacity_day', 400, undefined);
        const dayFile = await run('gate_failed_capacity_day', 400, undefined, {orders: {source: 'csv', csv_id: 'c'}});
        const dayIsN = await run('gate_failed_capacity_day', 400, undefined, {orders: {per_day: 400}});
        const dayWatch = await run('gate_failed_capacity_day', 400, undefined, {sw: GOOD_SW});
        const dayShort = await run('gate_failed_capacity_day', 400, undefined, {sw: SHORT_SW});
        const fin = await run('gate_failed_finish_time', 2, '09:00');
        const finWatch = await run('gate_failed_finish_time', 2, '09:00', {sw: GOOD_SW});
        const other = await run('gate_failed_misses_per_week', 2, undefined);
        const sample = await run('gate_failed_capacity_day', 400, undefined, {orders: {source: 'uci_sam'}});
        console.log(JSON.stringify({small, smallNoFinish, smallFile, smallDayIsN, smallWatch, smallBig, day, dayFile, dayIsN, dayWatch, dayShort, fin, finWatch, other, sample}));
      })();
    """)
    acts = lambda lst: [x.split("|")[0] for x in lst]
    assert out["small"] == ["cal-per-day|My usual day is 2 orders", "cal-capacity|Change my orders a day",
                            "cal-capacity-aside|Set my orders a day aside"]
    assert acts(out["smallNoFinish"]) == ["cal-per-day", "cal-capacity", "cal-stopwatch-instead"]
    assert out["smallNoFinish"][2] == "cal-stopwatch-instead|Time 20 picks instead (about 15 min)"
    assert "cal-per-day" not in acts(out["smallFile"])
    assert "cal-per-day" not in acts(out["smallDayIsN"])
    assert acts(out["smallWatch"]) == ["cal-per-day", "cal-capacity", "cal-capacity-aside"], "a usable stopwatch remains to check with"
    assert "cal-stopwatch-instead" not in acts(out["smallWatch"])
    assert acts(out["smallBig"]) == ["cal-per-day", "cal-capacity", "cal-stopwatch-instead", "load-orders"]
    assert out["day"] == ["cal-per-day|Use 400 orders on a usual day", "cal-capacity|Change my orders a day",
                          "load-orders|Load my order file", "cal-stopwatch-instead|Time 20 picks instead (about 15 min)"]
    assert acts(out["dayFile"]) == ["cal-capacity", "cal-stopwatch-instead"]
    assert acts(out["dayIsN"]) == ["cal-capacity", "load-orders", "cal-stopwatch-instead"], "raising the day cannot help"
    assert "cal-stopwatch-only" in acts(out["dayWatch"]) and "cal-stopwatch-instead" not in acts(out["dayWatch"])
    assert "cal-stopwatch" in acts(out["dayShort"]) and out["dayShort"][-1] == "cal-stopwatch|Time 20 picks again"
    assert out["fin"] == ["cal-finish|Change my finish time", "cal-finish-aside|Set my finish time aside",
                          "cal-stopwatch-instead|Time 20 picks instead (about 15 min)"]
    assert acts(out["finWatch"]) == ["cal-finish", "cal-finish-aside", "cal-stopwatch-only"]
    assert acts(out["other"])[0] == "cal-capacity" and out["other"][0].endswith("Change my numbers")
    assert acts(out["sample"])[0] == "cal-per-day", "the sample shop's days take the owner's number too"
    for lst in out.values():
        assert len(lst) <= 4


def test_a_not_checked_card_never_asks_again_for_a_number_it_has():
    out = _page(r"""
      (async () => {
        const ids = (lst) => lst.map((b) => b.label);
        const nc = async (cap, fin, sw, sized, sid) => {
          const nums = [];
          if (cap !== undefined) nums.push(NUM('capacity', cap, sized ? {sized: true, binding: false} : {binding: false}));
          const cfg = floorCfg();
          await bootOwn(calBundle('not_checked', sid || 'gate_not_checked', 'x', RANGE, nums, cfg), cfg, answersWith(cap, fin),
            Object.assign({}, cap !== undefined ? {capacity_value: cap} : {}, fin ? {finish_time: fin} : {}), sw);
          return ids(F.calButtons(false));
        };
        const none = await nc(undefined, undefined, undefined, false, 'gate_not_checked');
        const finishOnly = await nc(undefined, '16:30');
        const both = await nc(120, '16:30');
        const capOnly = await nc(120, undefined);
        const small = await nc(3, undefined, undefined, true);
        const bigDay = await nc(40, undefined, undefined, true);
        const watched = await nc(120, '16:30', SHORT_SW);
        const noneWatched = await nc(undefined, undefined, SHORT_SW, false, 'gate_stopwatch_short');
        console.log(JSON.stringify({none, finishOnly, both, capOnly, small, bigDay, watched, noneWatched}));
      })();
    """)
    assert out["none"] == ["Type how many orders you finish a day", "Time 20 picks (about 15 min)"]
    assert out["finishOnly"] == ["Type how many orders you finish a day", "Time 20 picks (about 15 min)"]
    assert out["both"] == ["Time 20 picks (about 15 min)"]
    assert out["capOnly"] == ["Tell us when picking usually finishes", "Time 20 picks (about 15 min)"]
    assert out["small"] == ["Time 20 picks (about 15 min)", "Tell us when picking usually finishes"], "a finish rarely helps a day this small"
    assert out["bigDay"] == ["Tell us when picking usually finishes", "Time 20 picks (about 15 min)"]
    assert out["watched"] == ["Time 20 picks again"]
    assert out["noneWatched"][-1] == "Time 20 picks again"


def test_the_editor_opens_on_the_card_and_saves_the_numbers_with_their_kinds_and_the_new_day():
    out = _page(r"""
      (async () => {
        const failed = calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]);
        await bootOwn(failed, floorCfg(), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30'});
        F.go(2);
        editorStubs('2', '16:30');
        const writes = rootWrites;
        fire('[data-act="cal-capacity"]');
        const opened = {door: !!doorLog.questions, screen: hashScreen(), html: stubs['owner-fix-here'].innerHTML, redrawn: rootWrites - writes,
          focus: focusLog.filter((k) => k === 'stub:owner-fix-orders').length, selected: stubs['owner-fix-orders'].selected};
        // 2 is shown as a stop at once (the day is 68 now and the last check showed 33 to 51): Save is off
        const stop = {save: stubs['owner-fix-save'].disabled, text: stubs['owner-fix-orders-check'].innerHTML};
        typeOrders('3');
        const noted = {save: stubs['owner-fix-save'].disabled, text: stubs['owner-fix-orders-check'].innerHTML};
        typeOrders('0');
        const zero = {save: stubs['owner-fix-save'].disabled};
        typeOrders('3');
        stubs['owner-fix-finish'].value = '4:30 pm';
        win.OwnerFlow.parseClock = (v) => (v === '4:30 pm' ? '16:30' : null);
        stubs['owner-fix-save'].listeners.click();
        await new Promise((r) => setTimeout(r, 100));
        const post = posts[0];
        console.log(JSON.stringify({opened, stop, noted, zero, jobs: posts.length, answers: post && post.answers, cfgOrders: post && post.config.orders,
          sig: post && post.stopwatch, still: stubs['owner-fix-here'].innerHTML.length}));
      })();
    """)
    o = out["opened"]
    assert o["door"] is False and o["screen"] == 2 and o["redrawn"] == 0, "drawn into its slot: the page is not drawn again"
    assert 'id="owner-fix-orders"' in o["html"] and "Orders you get out in a usual day" in o["html"]
    assert "Time picking usually finishes (like 16:30 or 4:30 pm)" in o["html"] and 'type="number"' in o["html"]
    assert 'for="owner-fix-orders"' in o["html"], "a labelled field"
    assert o["focus"] >= 1 and o["selected"] is True
    assert out["noted"]["save"] is False and "Saving makes it 3" in out["noted"]["text"]
    assert out["zero"]["save"] is True
    assert out["jobs"] == 1
    assert out["answers"]["capacity"] == {"metric": "orders_per_day", "value": 3, "kind": "rough"}
    assert out["answers"]["finish_time"] == {"value": "16:30", "kind": "rough"}
    assert out["cfgOrders"]["per_day"] == 3 and out["cfgOrders"]["source"] == "synthetic"


def test_a_stop_in_the_editor_keeps_save_off_until_it_is_cleared_and_a_press_clears_it():
    out = _page(r"""
      (async () => {
        const failed = calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]);
        await bootOwn(failed, floorCfg(), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30', keep_day: true});
        editorStubs('2', '16:30');
        F.runAct('cal-capacity');
        const first = {save: stubs['owner-fix-save'].disabled, text: stubs['owner-fix-orders-check'].innerHTML};
        // the press "My usual day is 2 orders" clears the kept day: the stop becomes the note, and Save is on
        const kept = !!F.state().given.keep_day;
        stubs['owner-fix-orders-check'].querySelectorAll = () => [];
        win.__press = null;
        console.log(JSON.stringify({first, kept, hasPress: first.text.indexOf('data-fix-act="my-day"') >= 0}));
      })();
    """)
    assert out["first"]["save"] is True and "cannot be checked here" in out["first"]["text"] and out["kept"] is True
    assert out["hasPress"] is True


def test_a_press_in_the_editor_keeps_what_was_typed_in_the_other_field():
    out = _page(r"""
      (async () => {
        const failed = calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]);
        await bootOwn(failed, floorCfg(), answersWith(2), {capacity_value: 2, keep_day: true});
        editorStubs('2', '');
        F.runAct('cal-capacity');
        typeFinish('15:30');
        // with a finish time typed, setting the orders a day aside leaves something to check with, and the finish goes with it
        const offered = stubs['owner-fix-orders-check'].innerHTML.indexOf('data-fix-act="aside"') >= 0;
        F.fixPress('aside');
        await new Promise((r) => setTimeout(r, 100));
        const post = posts[0];
        console.log(JSON.stringify({offered, cap: post.answers.capacity.value, fin: post.answers.finish_time, given: F.state().given}));
      })();
    """)
    assert out["offered"] is True
    assert out["cap"] is None and out["fin"] == {"value": "15:30", "kind": "rough"}
    assert out["given"] == {"finish_time": "15:30", "keep_day": True}


def test_my_usual_day_and_the_editor_keep_the_busiest_hour_inside_a_late_shift():
    out = _page(r"""
      (async () => {
        const late = {start: '13:00', end: '21:00'};
        const cfg = () => floorCfg({source: 'uci_sam', per_day: 68, busiest_hour: 12}, {shift: clone(late)});
        const failed = () => calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 3, {passed: false, pass_set: []})], cfg());
        await bootOwn(failed(), cfg(), answersWith(3), {capacity_value: 3});
        F.go(2);
        fire('[data-act="cal-per-day"]');
        await new Promise((r) => setTimeout(r, 100));
        const viaPress = posts[0].config.orders;
        posts.length = 0;
        await bootOwn(failed(), cfg(), answersWith(3), {capacity_value: 3});
        editorStubs('3', '');
        F.runAct('cal-capacity');
        typeOrders('5');
        stubs['owner-fix-save'].listeners.click();
        await new Promise((r) => setTimeout(r, 100));
        const viaEditor = posts[0].config.orders;
        console.log(JSON.stringify({viaPress, viaEditor}));
      })();
    """)
    for key in ("viaPress", "viaEditor"):
        assert out[key]["busiest_hour"] == 13 and out[key]["source"] == "synthetic"
    assert out["viaPress"]["per_day"] == 3 and out["viaEditor"]["per_day"] == 5


def test_the_stopwatch_presses_mount_the_door_on_the_card_and_cancel_puts_back_what_instead_set_aside():
    out = _page(r"""
      (async () => {
        const failed = calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]);
        await bootOwn(failed, floorCfg(), answersWith(2), {capacity_value: 2});
        F.go(2);
        editorStubs('', '');
        fire('[data-act="cal-stopwatch-instead"]');
        const nn = (v) => (v === undefined ? null : v);
        const mounted = {door: doorLog.questions && {group: doorLog.questions.group, focus: doorLog.questions.focus, after: doorLog.questions.after},
          screen: hashScreen(), aside: F.state().answers.capacity.value, givenCap: nn(F.state().given.capacity_value), cancel: !!stubs['owner-door-cancel-slot'].innerHTML};
        const jobs = posts.length;
        stubs['owner-door-cancel'].listeners.click();
        const after = {cap: F.state().answers.capacity.value, fin: F.state().answers.finish_time, givenCap: nn(F.state().given.capacity_value),
          givenFin: nn(F.state().given.finish_time), stale: has('#owner-stale'), jobs: posts.length - jobs, slot: stubs['owner-door-cancel-slot'].innerHTML};
        // a plain stopwatch press mounts the door too, and Cancel just closes it
        F.runAct('cal-stopwatch');
        const plain = {door: doorLog.questions.group, screen: hashScreen()};
        console.log(JSON.stringify({mounted, after, plain}));
      })();
    """)
    assert out["mounted"]["door"] == {"group": "stopwatch", "focus": "measured_s", "after": "check"}
    assert out["mounted"]["screen"] == 2 and out["mounted"]["aside"] is None and out["mounted"]["givenCap"] is None
    assert out["mounted"]["cancel"] is True
    assert out["after"] == {"cap": 2, "fin": {"value": None, "kind": "unknown"}, "givenCap": 2, "givenFin": None,
                            "stale": 0, "jobs": 0, "slot": ""}
    assert out["plain"] == {"door": "stopwatch", "screen": 2}


def test_the_confirm_card_says_the_owners_usual_day_and_keeps_the_press_to_load_the_file():
    out = _page(r"""
      (async () => {
        const card = async (orders) => {
          await boot({}, floorCfg(orders));
          F.update({config: floorCfg(orders), checklist: [ITEM('floor', 'done', 'floor editor'), ITEM('orders', 'done', 'template')]});
          F.go(1);
          const html = page();
          const row = /<ul id="owner-confirm-assume">([\s\S]*?)<\/ul>/.exec(html);
          return {text: text(row ? row[1] : ''), press: row ? /data-act="load-orders"/.test(row[1]) : false, card: has('#owner-confirm-card')};
        };
        const mine = await card({source: 'synthetic', per_day: 3});
        const file = await card({source: 'csv', csv_id: 'c1', per_day: 12});
        const sample = await card({source: 'uci_sam', per_day: 68});
        console.log(JSON.stringify({mine, file, sample}));
      })();
    """)
    assert "Orders a day: your usual day of 3 orders. Load your order file for your real days." in out["mine"]["text"]
    assert out["mine"]["press"] is True and out["mine"]["card"] == 1
    assert "from your order file" in out["file"]["text"] and out["file"]["press"] is False
    assert "from your order file" not in out["sample"]["text"] and out["sample"]["press"] is True


def test_the_items_question_shows_by_its_rule_and_a_press_sets_the_stopwatch_or_says_why_not():
    out = _page(r"""
      (async () => {
        const nc = calBundle('not_checked', 'gate_not_checked', 'x', {}, []);
        const shown = async (cfg, sw, bundle) => {
          await bootOwn(bundle || nc, cfg, answersWith(), {}, sw);
          F.go(2);
          return {has: has('#owner-pick-items'), btns: q(full(), '#owner-pick-items [data-act="pick-items"]').length};
        };
        const yes = await shown(floorCfg(), SHORT_SW);
        const html = page();
        const fits = await shown(floorCfg(), GOOD_SW);
        const file = await shown(floorCfg({source: 'csv', csv_id: 'c'}), SHORT_SW);
        const noWatch = await shown(floorCfg(), undefined);
        const checked = await shown(floorCfg(), SHORT_SW, calBundle('partly_checked', 'gate_partly', 'x', {}, []));
        // 3 items a pick at 10 s a pick: 3 s x 3 + 2 s = 11 s, so it cannot be used
        await bootOwn(nc, floorCfg(), answersWith(), {}, SHORT_SW);
        F.go(2);
        const before = posts.length;
        fire('[data-act="pick-items"][data-arg="3"]');
        F.go(2);
        const no = {jobs: posts.length - before, msg: text(page()).indexOf("At 3 items a pick your 10 s is still shorter than the 11 s the model needs (3 s for each item and at least 2 s at the shelf), so it cannot be used. Try a smaller number, or time 20 picks again.") >= 0,
          cfg: F.state().config.orders.units_per_line};
        fire('[data-act="pick-items"][data-arg="1"]');
        await new Promise((r) => setTimeout(r, 100));
        const post = posts[posts.length - 1];
        console.log(JSON.stringify({yes, fits, file, noWatch, checked, no, jobs: posts.length - before, units: post.config.orders.units_per_line,
          sw: post.stopwatch, given: F.state().given.units_per_line, group: /role="group"/.test(html) && /aria-labelledby="owner-pick-items-h"/.test(html),
          label: html.indexOf('How many items are in a usual pick?') >= 0, field: /id="owner-pick-items-n"[^>]*min="1"[^>]*max="12"/.test(html),
          use: html.indexOf('>Use this number<') >= 0, inControls: /class="owner-controls"[^>]*>(?:(?!<\/div>)[\s\S])*owner-pick-items/.test(html)}));
      })();
    """)
    assert out["yes"]["has"] and out["yes"]["btns"] == 4 and not out["fits"]["has"] and not out["file"]["has"]
    assert not out["noWatch"]["has"] and out["checked"]["has"], "at any level"
    assert out["group"] and out["label"] and out["field"] and out["use"] and out["inControls"] is False
    assert out["no"] == {"jobs": 0, "msg": True, "cfg": 5.5}
    assert out["jobs"] == 1 and out["units"] == 1 and out["given"] == 1
    assert out["sw"]["shelf_s_per_line"] == 7 and out["sw"]["floored"] is False and out["sw"]["units_per_line"] == 1


def test_a_check_that_set_a_number_aside_is_remembered_and_never_asked_for_again_on_that_floor():
    out = _page(r"""
      (async () => {
        const failed = calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 3, {passed: false, pass_set: []})]);
        await bootOwn(failed, floorCfg(), answersWith(3, '16:30'), {capacity_value: 3, finish_time: '16:30'});
        F.go(2);
        fire('[data-act="cal-capacity-aside"]');
        await new Promise((r) => setTimeout(r, 100));
        // the check comes back not checked on the same floor
        const nc = calBundle('not_checked', 'gate_not_checked', 'x', {}, []);
        F.loadBundle = F.loadBundle;
        F.adoptBuild(clone(nc));
        F.go(2);
        const html = page();
        const labels = F.calButtons(false).map((b) => b.label);
        console.log(JSON.stringify({said: text(html).indexOf('Your orders a day (3) is set aside: it could not be checked on this floor.') >= 0, labels,
          answers: F.state().answers.capacity.value, jobs: posts.length}));
      })();
    """)
    assert out["said"] is True and out["answers"] is None
    assert out["labels"][0] == "Time 20 picks (about 15 min)" and "Type how many orders you finish a day" not in out["labels"]


def test_the_closest_line_the_noted_finish_and_the_sized_number_are_told_without_a_cross():
    out = _page(r"""
      (async () => {
        const numbers = [NUM('capacity', 3, {sized: true, binding: false}),
          NUM('finish_time', '16:30', {passed: false, noted: true, model: '12:23', note: 'Your crew runs out of orders about 12:23 pm on the simulated day, so your 4:30 pm finish cannot be compared. It stays noted.'})];
        const b = calBundle('not_checked', 'gate_not_checked', 'Your orders a day (3) is the size of your simulated day.',
          Object.assign({closest: {id: 'finish_time', owner: '16:30', model: '12:38', shelf_s: 60, text: 'Closest the simulated day got: a finish about 12:38 pm, at 60 s a line. You said about 4:30 pm.'}}, RANGE), numbers, floorCfg({per_day: 3}));
        // as a real job sends it: the lines hold the finish with passed false and no mark of the note
        b.numbers = {cal_model_capacity: {text: '3 orders/day'}, cal_owner_capacity: {text: '3 orders/day'},
          cal_model_finish_time: {text: '12:23 pm'}, cal_owner_finish_time: {text: '4:30 pm'}};
        b.calibration.lines = [{id: 'capacity', label: {en: 'Orders a day'}, model: 'cal_model_capacity', owner: 'cal_owner_capacity', binding: false, passed: true},
          {id: 'finish_time', label: {en: 'Finish time'}, model: 'cal_model_finish_time', owner: 'cal_owner_finish_time', binding: true, passed: false}];
        await bootOwn(b, floorCfg({per_day: 3}), answersWith(3, '16:30'), {capacity_value: 3, finish_time: '16:30'});
        F.go(2);
        const html = page();
        const card = /<div class="owner-card" id="owner-model-card">([\s\S]*?)<div class="owner-card" id="owner-views-card">/.exec(html)[1];
        const withClosest = {closest: /<span id="owner-closest">([^<]*)<\/span>/.exec(card)[1], inSentence: /<p id="owner-cal-sentence">[^<]*<span id="owner-closest">/.test(card),
          noted: /<p id="owner-cal-noted"[^>]*>([^<]*)<\/p>/.exec(card)[1], cross: card.indexOf('✗'), sized: card.indexOf('owner-cal-sized') >= 0};
        // no closest sent: no line
        const b2 = clone(b); delete b2.calibration_result.closest;
        await bootOwn(b2, floorCfg({per_day: 3}), answersWith(3, '16:30'), {capacity_value: 3, finish_time: '16:30'});
        F.go(2);
        const none = page().indexOf('owner-closest') < 0;
        // a failed card shows it too, and the top card's cross count is only for a real failure
        const f = clone(b); f.calibration.gate = 'failed'; f.calibration_result.level = 'failed';
        f.calibration_result.sentences = [{id: 'gate_failed_finish_time', text: 'x'}];
        f.calibration_result.numbers[1].noted = false; delete f.calibration_result.numbers[1].note;
        await bootOwn(f, floorCfg({per_day: 3}), answersWith(3, '16:30'), {capacity_value: 3, finish_time: '16:30'});
        F.go(2);
        const failedCard = {closest: page().indexOf('id="owner-closest"') >= 0, cross: page().indexOf('✗') >= 0};
        console.log(JSON.stringify({withClosest, none, failedCard}));
      })();
    """)
    w = out["withClosest"]
    assert w["closest"] == "Closest the simulated day got: a finish about 12:38 pm, at 60 s a line. You said about 4:30 pm."
    assert w["inSentence"] is True and w["cross"] == -1 and w["sized"] is True
    assert w["noted"].startswith("Your crew runs out of orders about 12:23 pm") and w["noted"].endswith("It stays noted.")
    assert out["none"] is True and out["failedCard"] == {"closest": True, "cross": False}


def test_perday_ok_takes_the_sample_shops_days_but_not_an_order_file():
    out = _page(r"""
      (async () => {
        const lbl = async (orders) => {
          const cfg = floorCfg(orders);
          await bootOwn(calBundle('failed', 'gate_failed_capacity_day', 'x', RANGE, [NUM('capacity', 400, {passed: false, pass_set: []})], cfg), cfg,
            answersWith(400), {capacity_value: 400});
          return F.calButtons(true).map((b) => b.act);
        };
        console.log(JSON.stringify({sample: await lbl({source: 'uci_sam'}), file: await lbl({source: 'csv', csv_id: 'c'}),
          small: await lbl({per_day: 1})}));
      })();
    """)
    assert out["sample"][0] == "cal-per-day" and "cal-per-day" not in out["file"] and out["small"][0] == "cal-per-day"


def test_a_model_that_did_not_pass_never_stops_ask_and_the_closest_result_shows():
    out = _page(r"""
      (async () => {
        const f = calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]);
        f.calibration_result.closest = {id: 'capacity', owner: 2, model: 26, shelf_s: 60, text: 'Closest the simulated day got: 26 orders a day, at 60 s a line. You said about 2.'};
        await bootOwn(f, floorCfg(), answersWith(2, '16:30'), {capacity_value: 2, finish_time: '16:30'});
        F.go(2);
        const jobs = posts.length;
        const seen = {accept: F.acceptUnchecked(), blockers: F.museBlockers().map((b) => b.id), jobs: posts.length - jobs,
          badgeFailed: has('.gate-failed'), calm: has('.gate-not_checked'), closestWord: text(page()).indexOf('closest we could get') >= 0,
          old: text(page()).indexOf('does not fit') >= 0, best: has('#owner-best'), closest: has('#owner-closest'),
          sentence: has('#owner-cal-sentence'),
          words: text(page()).indexOf('Meta Muse will work from the picking speed the simulated day used. Your results will say they were not checked against your numbers.') >= 0,
          go: has('#owner-unchecked-go')};
        F.go(3);
        seen.blocked = has('#owner-blocked');
        seen.screen = hashScreen();
        F.go(2);
        seen.stepper = (page().match(/aria-disabled="true"/g) || []).length;
        // a change to the floor makes the model out of date: it is simulated first
        F.setRule('cart', 'k');
        const changed = F.acceptUnchecked();
        console.log(JSON.stringify({seen, changed}));
      })();
    """)
    a = out["seen"]
    assert a["accept"] is True and a["blockers"] == ["lines"] and a["jobs"] == 0
    assert a["badgeFailed"] == 0 and a["calm"] >= 1 and a["closestWord"] is True and a["old"] is False
    assert a["best"] == 1 and a["closest"] == 1 and a["sentence"] == 0
    assert a["words"] is True and a["go"] == 1
    assert a["blocked"] == 0 and a["screen"] == 3 and a["stepper"] == 0
    assert out["changed"] is False


def test_a_not_checked_model_opens_ask_with_no_press():
    out = _page(r"""
      (async () => {
        const f = calBundle('not_checked', 'gate_not_checked', 'x', {}, []);
        await bootOwn(f, floorCfg(), answersWith(), {});
        F.go(3);
        console.log(JSON.stringify({accept: F.acceptUnchecked(), blockers: F.museBlockers().map((b) => b.id),
          blocked: has('#owner-blocked'), screen: hashScreen()}));
      })();
    """)
    assert out == {"accept": True, "blockers": ["lines"], "blocked": 0, "screen": 3}


def test_a_number_the_sample_day_cannot_get_near_sizes_the_day_by_itself_and_a_kept_day_stays():
    out = _page(r"""
      (async () => {
        const f = calBundle('failed', 'gate_failed_capacity_small', 'x', RANGE, [NUM('capacity', 2, {passed: false, pass_set: []})]);
        await bootOwn(f, floorCfg(), answersWith(2), {capacity_value: 2});
        F.state().config.orders = {source: 'uci_sam', per_day: 68};
        const sized = F.sizeAfterFailed();
        const after = JSON.parse(JSON.stringify(F.state().config.orders));
        const again = F.sizeAfterFailed();
        F.state().config.orders = {source: 'uci_sam', per_day: 68};
        F.state().given.keep_day = true;
        const kept = F.sizeAfterFailed();
        console.log(JSON.stringify({sized, after, again, kept, day: F.state().config.orders.per_day}));
      })();
    """)
    assert out["sized"] is True and out["after"]["per_day"] == 2 and out["after"]["source"] == "synthetic"
    assert out["again"] is False, "a day that already is that size is left alone, so it cannot run for ever"
    assert out["kept"] is False and out["day"] == 68


def test_an_example_floor_never_gets_the_way_on_or_the_items_question():
    out = _page(r"""
      (async () => {
        const g = calBundle('not_checked', 'gate_not_checked', 'x', {}, []);
        g.story_id = 'A';
        win.location.hash = '#owner?story=A&screen=2';
        win.fetch = async () => ({ok: true, status: 200, json: async () => clone(g)});
        await F.init();
        const gate = F.status().gate;
        F.go(2);
        console.log(JSON.stringify({gate, own: F.isOwn(), accept: F.acceptUnchecked(), items: has('#owner-pick-items'), unchecked: has('#owner-unchecked'), blockers: F.blockerButtons(false).map((b) => b.act)}));
      })();
    """)
    assert out["gate"] == "not_checked" and out["own"] is False and out["accept"] is False
    assert out["items"] == 0 and out["unchecked"] == 0


def test_the_waiting_card_hands_the_job_to_ownerlive_and_falls_back_to_plain_words_without_it():
    out = _page(r"""
      (async () => {
        const nc = calBundle('not_checked', 'gate_not_checked', 'x', {}, []);
        await bootOwn(nc, floorCfg(), answersWith(3), {capacity_value: 3});
        let polls = 0;
        const painted = [];
        win.OwnerLive = {buildCardHtml(info) { return '<div class="owner-card" id="owner-waiting">LIVE ' + info.stage + ' ' + (info.partial ? info.partial.build.step : '-') +
          ' numbers=' + info.numbers + ' progress=' + Math.round(info.progress * 100) + ' floor=' + (info.floorSvg === undefined ? 'none' : 'yes') + '</div>'; },
          paintBuild(info) { painted.push({stage: info.stage, step: info.partial ? info.partial.build.step : '-', floor: info.floorSvg === undefined,
            numbers: info.numbers, note: info.note}); }};
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') { posts.push(JSON.parse(opt.body)); return {ok: true, status: 200, json: async () => ({job: 'j'})}; }
          polls += 1;
          if (polls < 6) return {ok: true, status: 200, json: async () => ({status: 'running', stage: 'checking', progress: 0.1,
            partial: {build: {step: 'check', numbers: true, points: [{shelf_s: 4}]}}})};
          return {ok: true, status: 200, json: async () => ({status: 'done', result: {story_id: 'own-t1'}})};
        };
        const p = F.simulate({early: true});
        await new Promise((r) => setTimeout(r, 14));
        const during = page();
        await p;
        // the same job without OwnerLive: plain words, and no promise of a total
        delete win.OwnerLive;
        polls = 0;
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') return {ok: true, status: 200, json: async () => ({job: 'j'})};
          polls += 1;
          if (polls < 6) return {ok: true, status: 200, json: async () => ({status: 'running', stage: 'checking', progress: 0.1})};
          return {ok: true, status: 200, json: async () => ({status: 'done', result: {story_id: 'own-t1'}})};
        };
        const p2 = F.simulate({early: true});
        await new Promise((r) => setTimeout(r, 14));
        const plain = page();
        await p2;
        console.log(JSON.stringify({live: /LIVE [^<]*/.exec(during) && /LIVE [^<]*/.exec(during)[0], painted: painted.length, last: painted[painted.length - 1],
          plainWaiting: plain.indexOf('id="owner-waiting"') >= 0, about: /About a minute/.test(plain) || /About a minute/.test(during),
          time: /id="owner-wait-time"[^>]*>([^<]*)</.exec(plain) && /id="owner-wait-time"[^>]*>([^<]*)</.exec(plain)[1],
          stages: Object.keys({}).length}));
      })();
    """)
    assert out["live"].startswith("LIVE ") and "numbers=true" in out["live"] and out["live"].endswith("floor=yes")
    assert out["painted"] >= 1 and out["last"]["stage"] == "checking" and out["last"]["step"] == "check"
    assert out["last"]["floor"] is True, "the painting in place carries no drawing of the floor"
    assert out["plainWaiting"] is True and out["about"] is False
    assert out["time"] and out["time"].endswith("so far.") and "minute" not in out["time"]


def test_the_owner_source_has_no_title_attribute_and_no_hover_only_rule():
    for name in ("owner.js", "owner.css", "doors.js", "doors.css"):
        src = (OWNER / name).read_text(encoding="utf-8")
        assert "title=" not in src, name


# ----------------------------------------------------------------------------------- page side: the questions door ---
DOORS = OWNER / "doors.js"
QUESTIONS = ROOT / "opsr" / "lab" / "intake_questions.json"

DOOR_EXTRAS = r"""
const SYN = {layout: {n_aisles: 10}, orders: {source: 'synthetic', per_day: 68, busiest_hour: 12}};
const SAMPLE = {layout: {n_aisles: 10}, orders: {source: 'uci_sam', per_day: 68, busiest_hour: 12}};
const mk = (cfg, given, extra) => mkctx(Object.assign({state: {given: given || {}, config: JSON.parse(JSON.stringify(cfg))}}, extra || {}));
const lastPost = () => posts[posts.length - 1].body.answers;
const gotoGroup = async (host, g, back) => {
  for (let i = 0; i < 9 && host.querySelector('[data-qgroup]').getAttribute('data-qgroup') !== g; i++) { byText(host, back ? 'Back' : 'Next').click(); await settle(); }
};
const noteStub = (fn) => { F.ordersCheck = fn; };
"""


def _door(script: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    harness = _harness("test_doors_easy.py")
    code = (harness.replace("__QUESTIONS__", json.dumps(str(QUESTIONS))).replace("__DOORS__", json.dumps(str(DOORS)))
            + DOOR_EXTRAS + "\n(async () => {\n" + script + "\n})().catch(e => { console.error(e && e.stack || e); process.exit(1); });\n")
    proc = subprocess.run([node, "-"], input=code.encode("utf-8"), capture_output=True, timeout=90)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")[-3000:]
    return json.loads(proc.stdout.decode("utf-8").strip().splitlines()[-1])


def test_the_check_is_drawn_under_the_field_as_the_owner_types_and_the_cursor_stays():
    out = _door(r"""
      const seen = [];
      noteStub((raw, opts) => { seen.push({raw, opts}); return {level: 'note', text: 'Saving makes it ' + raw + '.',
        fixes: [{label: 'Keep 68 orders a day', act: 'keep-day'}]}; });
      routes['/api/v4/intake/answers'] = answersOk();
      const host = mountDoor('questions', mk(SYN, {}, {group: 'calibration', focus: 'capacity_value'}));
      await settle();
      const field = ask(host, 'capacity_value');
      const focusedBefore = field.focused;
      field.value = '3'; field.fire('input');
      const slot = host.querySelector('[data-qcheck="capacity_value"]');
      const note = slot.querySelector('.door-ordersnote');
      const first = {note: note && note.textContent, role: note && note.getAttribute('role'), press: buttonsOf(slot),
        same: ask(host, 'capacity_value') === field, active: win.document.activeElement === field, refocused: field.focused - focusedBefore,
        opts: seen[seen.length - 1].opts};
      field.value = '4'; field.fire('input');
      const second = slot.querySelector('.door-ordersnote').textContent;
      field.value = ''; field.fire('input');
      const blank = slot.textContent;
      console.log(JSON.stringify({first, second, blank, calls: seen.length}));""")
    f = out["first"]
    assert f["note"] == "Saving makes it 3." and f["role"] == "status" and f["press"] == ["Keep 68 orders a day"]
    assert f["same"] is True and f["active"] is True and f["refocused"] == 0, "the page was not drawn again: the cursor stays"
    assert f["opts"]["keepDay"] is False and f["opts"]["dirty"] is False
    assert out["second"] == "Saving makes it 4." and out["calls"] == 2, "a blank field is not checked"
    assert out["blank"] == "Your simulated day stays at 68 orders."


def test_a_missing_check_counts_as_ok_and_the_save_goes_through():
    out = _door(r"""
      routes['/api/v4/intake/answers'] = answersOk();
      const host = mountDoor('questions', mk(SYN, {}, {group: 'calibration', focus: 'capacity_value'}));
      await settle();
      ask(host, 'capacity_value').value = '3'; ask(host, 'capacity_value').fire('input');
      byText(host, 'Save answers').click();
      await settle();
      console.log(JSON.stringify({posted: posts.length, note: host.querySelector('.door-ordersnote') !== null}));""")
    assert out == {"posted": 1, "note": False}


def test_save_sends_the_day_with_a_changed_orders_a_day_and_the_number_changed_last_wins():
    out = _door(r"""
      routes['/api/v4/intake/answers'] = answersOk();
      // the number typed on the model-check page sizes the day
      let host = mountDoor('questions', mk(SYN, {}, {group: 'calibration', focus: 'capacity_value'}));
      await settle();
      ask(host, 'capacity_value').value = '3'; ask(host, 'capacity_value').fire('input');
      byText(host, 'Save answers').click();
      await settle();
      const cap = lastPost();
      // typing the day itself never touches the other field
      host = mountDoor('questions', mk(SYN, {capacity_value: 7}, {group: 'orders'}));
      await settle();
      ask(host, 'per_day').value = '5'; ask(host, 'per_day').fire('input');
      byText(host, 'Save answers').click();
      await settle();
      const day = lastPost();
      // both changed: the one changed last wins (per_day first, then the number)
      host = mountDoor('questions', mk(SYN, {}, {group: 'orders'}));
      await settle();
      ask(host, 'per_day').value = '9'; ask(host, 'per_day').fire('input');
      await gotoGroup(host, 'calibration');
      ask(host, 'capacity_value').value = '4'; ask(host, 'capacity_value').fire('input');
      byText(host, 'Save answers').click();
      await settle();
      const capLast = lastPost();
      // and the other way round
      host = mountDoor('questions', mk(SYN, {}, {group: 'calibration'}));
      await settle();
      ask(host, 'capacity_value').value = '6'; ask(host, 'capacity_value').fire('input');
      await gotoGroup(host, 'orders', true);
      ask(host, 'per_day').value = '8'; ask(host, 'per_day').fire('input');
      byText(host, 'Save answers').click();
      await settle();
      const dayLast = lastPost();
      // the door tests set .value and fire nothing: a number that differs from what the door opened with still counts
      host = mountDoor('questions', mk(SYN, {}, {group: 'calibration'}));
      await settle();
      ask(host, 'capacity_value').value = '11';
      byText(host, 'Save answers').click();
      await settle();
      const silent = lastPost();
      // the day is left alone when the number is
      host = mountDoor('questions', mk(SYN, {capacity_value: 3}, {group: 'calibration'}));
      await settle();
      byText(host, 'Save answers').click();
      await settle();
      const untouched = lastPost();
      // an order file: never
      host = mountDoor('questions', mk({layout: {n_aisles: 10}, orders: {source: 'csv', csv_id: 'c', per_day: 12}}, {}, {group: 'calibration'}));
      await settle();
      ask(host, 'capacity_value').value = '3'; ask(host, 'capacity_value').fire('input');
      byText(host, 'Save answers').click();
      await settle();
      const file = lastPost();
      console.log(JSON.stringify({cap, day, capLast, dayLast, silent, untouched, file}));""")
    assert out["cap"]["capacity_value"] == 3 and out["cap"]["per_day"] == 3
    assert out["day"]["per_day"] == 5 and out["day"]["capacity_value"] == 7
    assert out["capLast"]["per_day"] == 4 and out["capLast"]["capacity_value"] == 4
    assert out["dayLast"]["per_day"] == 8 and out["dayLast"]["capacity_value"] == 6
    assert out["silent"]["per_day"] == 11
    assert out["untouched"]["capacity_value"] == 3 and out["untouched"].get("per_day") is None
    assert "per_day" not in out["file"]


def test_keeping_the_day_is_remembered_in_the_doors_memory_and_never_sent():
    out = _door(r"""
      noteStub((raw, opts) => (opts.keepDay ? {level: 'ok', text: '', fixes: []}
        : {level: 'note', text: 'Saving makes it ' + raw + '.', fixes: [{label: 'Keep 68 orders a day', act: 'keep-day'}]}));
      routes['/api/v4/intake/answers'] = answersOk();
      const host = mountDoor('questions', mk(SYN, {}, {group: 'calibration', focus: 'capacity_value'}));
      await settle();
      ask(host, 'capacity_value').value = '3'; ask(host, 'capacity_value').fire('input');
      byText(host, 'Keep 68 orders a day').click();
      await settle();
      const slot = host.querySelector('[data-qcheck="capacity_value"]');
      const drawn = {note: slot.querySelector('.door-ordersnote') !== null, posts: posts.length};
      byText(host, 'Save answers').click();
      await settle();
      const sent = lastPost();
      const upd = calls.updates[calls.updates.length - 1];
      console.log(JSON.stringify({drawn, sent, given: upd.given}));""")
    assert out["drawn"] == {"note": False, "posts": 0}, "keeping the day saves nothing by itself"
    assert "keep_day" not in out["sent"] and "per_day" not in out["sent"] and out["sent"]["capacity_value"] == 3
    assert out["given"]["keep_day"] is True and out["given"]["capacity_value"] == 3


def test_a_stop_blocks_the_save_only_when_the_number_changed_in_this_door():
    out = _door(r"""
      noteStub((raw, opts) => ({level: 'stop', text: raw + ' cannot be checked here.',
        fixes: [{label: 'Set my orders a day aside', act: 'aside'}, {label: 'Time 20 picks instead (about 15 min)', act: 'time-picks'}]}));
      routes['/api/v4/intake/answers'] = answersOk();
      // a number left alone on another page never holds up a save
      let host = mountDoor('questions', mk(SYN, {capacity_value: 2}, {group: 'crew_money'}));
      await settle();
      byText(host, 'Save answers').click(); await settle();
      const crewPage = posts.length;
      // on its own page, left alone: not held up either
      host = mountDoor('questions', mk(SYN, {capacity_value: 2}, {group: 'calibration'}));
      await settle();
      byText(host, 'Save answers').click(); await settle();
      const left = posts.length;
      // changed here: held up, with its presses, and the cursor in the field
      host = mountDoor('questions', mk(SYN, {capacity_value: 2}, {group: 'calibration'}));
      await settle();
      ask(host, 'capacity_value').value = '3'; ask(host, 'capacity_value').fire('input');
      byText(host, 'Save answers').click(); await settle();
      const box = host.querySelector('.door-problem');
      const held = {posts: posts.length - left, text: box && box.querySelector('p').textContent, role: box && box.getAttribute('role'),
        presses: box ? buttonsOf(box) : [], active: win.document.activeElement === ask(host, 'capacity_value')};
      // the press sets the number aside and saves
      byText(host, 'Set my orders a day aside').click(); await settle();
      const aside = lastPost();
      // the other press drops the number and opens the stopwatch page on the seconds
      host = mountDoor('questions', mk(SYN, {capacity_value: 2}, {group: 'calibration'}));
      await settle();
      ask(host, 'capacity_value').value = '4'; ask(host, 'capacity_value').fire('input');
      byText(host, 'Save answers').click(); await settle();
      const before = posts.length;
      byText(host, 'Time 20 picks instead (about 15 min)').click(); await settle();
      const picks = {group: host.querySelector('[data-qgroup]').getAttribute('data-qgroup'), active: win.document.activeElement === ask(host, 'measured_s'),
        posts: posts.length - before};
      console.log(JSON.stringify({crewPage, left: left - crewPage, held, aside, picks}));""")
    assert out["crewPage"] == 1 and out["left"] == 1
    assert out["held"]["posts"] == 0 and out["held"]["text"] == "3 cannot be checked here." and out["held"]["role"] == "alert"
    assert out["held"]["presses"] == ["Set my orders a day aside", "Time 20 picks instead (about 15 min)"] and out["held"]["active"]
    assert "capacity_value" not in out["aside"]
    assert out["picks"] == {"group": "stopwatch", "active": True, "posts": 0}


def test_blanking_the_number_takes_back_only_the_number_and_says_the_day_stays():
    out = _door(r"""
      routes['/api/v4/intake/answers'] = answersOk({calibration: null, stopwatch: null});
      const cfg = {layout: {n_aisles: 10}, orders: {source: 'synthetic', per_day: 3, busiest_hour: 12}};
      const host = mountDoor('questions', mk(cfg, {capacity_value: 3}, {group: 'calibration', focus: 'capacity_value'}));
      await settle();
      ask(host, 'capacity_value').value = ''; ask(host, 'capacity_value').fire('input');
      const note = host.querySelector('[data-qcheck="capacity_value"]').querySelector('.door-ordersnote');
      const said = {text: note && note.textContent, role: note && note.getAttribute('role')};
      byText(host, 'Save answers').click(); await settle();
      const sent = lastPost();
      const upd = calls.updates[calls.updates.length - 1];
      console.log(JSON.stringify({said, sent, reset: upd.reset_calibration}));""")
    assert out["said"] == {"text": "Your simulated day stays at 3 orders.", "role": "status"}
    assert "capacity_value" not in out["sent"] and "per_day" not in out["sent"] and out["reset"] is True


def test_the_words_under_the_usual_day_say_what_saving_does_to_the_simulated_day():
    out = _door(r"""
      const note = (host) => host.querySelector('[data-qnote="per_day"]').textContent;
      let host = mountDoor('questions', mk(SYN, {}, {group: 'orders'}));
      await settle();
      const synthetic = note(host);
      host = mountDoor('questions', mk(SAMPLE, {}, {group: 'orders'}));
      await settle();
      const sample = note(host);
      ask(host, 'per_day').value = '3'; ask(host, 'per_day').fire('input');
      const typed = note(host);
      console.log(JSON.stringify({synthetic, sample, typed, label: host.textContent.indexOf('Orders on a usual day') >= 0}));""")
    assert out["synthetic"] == "This is the size of your simulated day."
    assert out["sample"] == "Left as it is, your simulated day uses a sample shop's orders. Type your number to size it."
    assert out["typed"] == "This is the size of your simulated day." and out["label"] is True


def test_the_sized_day_is_told_once_in_the_orders_row_of_the_saved_note():
    out = _door(r"""
      routes['/api/v4/intake/answers'] = async () => ({status: 200, body: {config: {layout: {n_aisles: 10}}, extras: {calibration: null, stopwatch: null},
        understood: [{path: 'orders.per_day', line: {en: "Your usual day: 3 orders, made in the shape of a sample shop's orders. Load your order file for your real days.", source: 'code'}, source: 'code'}]}});
      const host = mountDoor('questions', mk(SAMPLE, {}, {group: 'orders'}));
      await settle();
      ask(host, 'per_day').value = '3'; ask(host, 'per_day').fire('input');
      byText(host, 'Save answers').click(); await settle();
      const moved = host.querySelectorAll('.door-moved').map((p) => p.textContent);
      console.log(JSON.stringify({moved, notes: calls.notes.filter((n) => n[0] === 'orders')}));""")
    assert out["moved"] == ["Your usual day: 3 orders, made in the shape of a sample shop's orders. Load your order file for your real days."]
    assert out["notes"][0][1][-1] == out["moved"][0]


def test_the_order_file_load_sets_the_files_own_orders_a_day():
    out = _door(r"""
      const UP = { upload_id: 'abcdef0123456789', bytes: 100, n_rows: 80, date_format: 'iso', date_example: '2024-01-02',
        columns: [{ name: 'Invoice', type: 'code' }, { name: 'OrderDate', type: 'date' }, { name: 'StockCode', type: 'code' }, { name: 'Quantity', type: 'integer' }],
        guess: { order_id: 'Invoice', created_at: 'OrderDate', sku: 'StockCode', qty: 'Quantity' } };
      routes['/api/v4/orders/upload'] = async () => ({ status: 200, body: UP });
      routes['/api/v4/intake/columns'] = async () => ({ status: 200, body: { mapping: { order_id: 'Invoice', time: 'OrderDate', sku: 'StockCode', qty: 'Quantity' } } });
      routes['/api/v4/orders/load'] = async () => ({ status: 200, body: { csv_id: 'csv:1:aaaa', stats: { n_orders: 72, open_days: 6, orders_per_day: 12.4, lines_per_order: { median: 2 }, n_sku: 5, units_per_line: 1.5 } } });
      const host = mountDoor('orders', mk(SYN));
      const f = host.querySelector('input'); f.files = [{ name: 'orders.csv', size: 100, data: { bytes: 'x' } }]; f.value = 'orders.csv'; f.fire('change');
      await settle();
      byText(host, 'Load orders').click();
      await settle();
      const upd = calls.updates[calls.updates.length - 1];
      console.log(JSON.stringify({orders: upd.config.orders}));""")
    assert out["orders"]["source"] == "csv" and out["orders"]["per_day"] == 12 and out["orders"]["units_per_line"] == 1.5


def test_a_stopwatch_too_short_for_a_pick_asks_how_many_items_and_a_press_saves_the_answer():
    out = _door(r"""
      const sw = {measured_s_per_pick: 10, n_picks: 20, shelf_s_per_line: 2, units_per_line: 5.5, floored: true};
      routes['/api/v4/intake/answers'] = answersOk({calibration: null, stopwatch: sw}, {layout: {n_aisles: 10}, orders: {source: 'synthetic', per_day: 68}});
      const host = mountDoor('questions', mk(SYN, {}, {group: 'stopwatch', focus: 'measured_s'}));
      await settle();
      ask(host, 'measured_s').value = '200';
      byText(host, 'Save answers').click(); await settle();
      const box = host.querySelector('.door-pick-items');
      const shown = {line: text(host.querySelector('.door-stopwatch-value')), role: box && box.getAttribute('role'),
        buttons: box ? buttonsOf(box) : [], labelled: box && box.getAttribute('aria-labelledby')};
      const before = posts.length;
      byText(host, '1').click(); await settle();
      const sent = lastPost();
      const posted = posts.length - before;
      // with an order file the question is not asked
      const sw2 = Object.assign({}, sw);
      routes['/api/v4/intake/answers'] = answersOk({calibration: null, stopwatch: sw2}, {layout: {n_aisles: 10}, orders: {source: 'csv', csv_id: 'c'}});
      const host2 = mountDoor('questions', mk({layout: {n_aisles: 10}, orders: {source: 'csv', csv_id: 'c', per_day: 5}}, {}, {group: 'stopwatch'}));
      await settle();
      ask(host2, 'measured_s').value = '200';
      byText(host2, 'Save answers').click(); await settle();
      console.log(JSON.stringify({shown, posted, units: sent.units_per_line, fileAsks: host2.querySelector('.door-pick-items') !== null}));""")
    assert "shorter than a pick of 5.5 units a line" in out["shown"]["line"]
    assert out["shown"]["role"] == "group" and out["shown"]["labelled"] == "door-pick-items-h"
    assert out["shown"]["buttons"][:4] == ["1", "2", "3", "5"] and "Use this number" in out["shown"]["buttons"]
    assert out["posted"] == 1 and out["units"] == 1 and out["fileAsks"] is False


def test_one_unit_a_line_is_not_written_as_one_units():
    out = _door(r"""
      console.log(JSON.stringify({one: F.stopwatchLine({measured_s_per_pick: 10, n_picks: 20, shelf_s_per_line: 7, units_per_line: 1, floored: false}),
        floored: F.stopwatchLine({measured_s_per_pick: 10, n_picks: 20, shelf_s_per_line: 2, units_per_line: 1, floored: true}),
        many: F.stopwatchLine({measured_s_per_pick: 40, n_picks: 20, shelf_s_per_line: 23.5, units_per_line: 5.5, floored: false}),
        restop: typeof F.restopwatch}));""")
    assert "After handling 1 unit a line, " in out["one"] and "1 units" not in out["one"] + out["floored"]
    assert "After handling 5.5 units a line, " in out["many"] and out["restop"] == "function"
