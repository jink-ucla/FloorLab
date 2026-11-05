"""OWN2: the owner path works with clicks only (pure Python, mock mode)."""
import io
import json
import re
from pathlib import Path

import pytest

from opsr.lab import calibrate as CB
from opsr.lab import intake
from opsr.lab import batch as B
from opsr.studio import v4_routes

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"


@pytest.fixture(autouse=True)
def _mock_muse(monkeypatch):
    """Muse replies come from MOCK_REPLIES whatever the caller's environment."""
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    monkeypatch.delenv("MODEL_API_KEY", raising=False)


class _Headers(dict):
    def get(self, key, default=None):
        for stored, value in self.items():
            if stored.lower() == key.lower():
                return value
        return default


class _Handler:
    def __init__(self, path, method="GET", payload=None):
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        self.path = path
        self.method = method
        self.headers = _Headers({"Content-Length": str(len(body))} if body else {})
        self.rfile = io.BytesIO(body)
        self.sent = None

    def _send_json(self, obj, status=200):
        self.sent = (status, obj)


def _post(path, payload):
    handler = _Handler(path, "POST", payload)
    v4_routes.dispatch(handler, "POST", path)
    return handler.sent


def _default_answers():
    """What owner.js sends when no model-check number was given."""
    unknown = {"value": None, "kind": "unknown"}
    return {"period": "march",
            "capacity": {"metric": "orders_per_day", "value": None,
                         "kind": "unknown"},
            "misses_per_week": dict(unknown),
            "overtime_h_per_week": dict(unknown), "finish_time": dict(unknown)}


# 1. the questions door works as the first door ----------------------------
def test_empty_base_starts_from_default_config():
    result = intake.answers_to_patch({"n_aisles": 12}, {})
    assert result["ok"] and result["config"]["layout"]["n_aisles"] == 12
    status, body = _post("/api/v4/intake/answers",
                         {"answers": {"n_pickers": 4}, "base": {}})
    assert status == 200, body
    assert any(p["role"] == "picker" for p in body["config"]["people"])
    assert body["checklist"][0]["item"] == "floor"


# 2. blank number answers are not given ------------------------------------
@pytest.mark.parametrize("blank", ["", "   ", None])
def test_blank_numbers_are_unknown(blank):
    result = intake.answers_to_patch(
        {"capacity_value": blank, "finish_time": blank, "n_aisles": 10}, {})
    assert result["extras"]["calibration"] is None
    done = {c["item"]: c["status"] for c in result["checklist"]}
    assert done["calibration"] == "todo"


def test_half_blank_calibration_marks_the_blank_one_unknown():
    result = intake.answers_to_patch(
        {"capacity_value": 110, "finish_time": " "}, {})
    cal = result["extras"]["calibration"]
    assert cal["capacity"] == {"metric": "orders_per_day", "value": 110,
                               "kind": "rough"}
    assert cal["finish_time"] == {"value": None, "kind": "unknown"}


# 3. a stopwatch never lowers the level ------------------------------------
def _tiny_config():
    from opsr.lab import config as C
    cfg = C.default_floor_config()
    cfg["layout"].update({"n_aisles": 6, "bays_per_side": 10, "n_blocks": 1,
                          "depot": "center", "n_pack_stations": 2,
                          "n_docks": 2, "narrow": False, "flow": "U"})
    cfg["crew"] = {"pickers": 3, "packers": 1, "flex": 0}
    cfg["day"] = {"family": "normal", "seed": 31, "demand": 1.0}
    cfg["policy"] = "fifo"
    cfg["_overrides"] = {"daily_volume": 300, "n_sku": 400, "absence_p": 0.0}
    return cfg


def test_stopwatch_with_numbers_that_fit_any_speed_is_partly_checked():
    B.clear_cache()
    cfg = _tiny_config()
    refs = ["march:31", "march:32"]
    grid = (15, 30, 45)
    jobs = [{"config": cfg, "day": r, "knob": {"shelf_s_per_line": 30.0}}
            for r in refs]
    scores = [r["score"] for r in B.run_many(jobs, workers=0)]
    model = CB.model_numbers(scores, 5, "08:00")
    answers = _default_answers()
    answers["capacity"] = {"metric": "orders_per_day",
                           "value": model["orders_per_day"], "kind": "exact"}
    without = CB.calibrate(cfg, answers, days=refs, grid=grid, refine=0)
    assert without["level"] == "not_checked"
    stopwatch = {"measured_s_per_pick": 30.0, "n_picks": 20,
                 "shelf_s_per_line": 30.0}
    with_watch = CB.calibrate(cfg, answers, stopwatch, days=refs, grid=grid,
                              refine=0)
    assert with_watch["level"] == "partly_checked"
    assert with_watch["proposals_allowed"] is True
    # A stopwatch alone is unchanged.
    alone = CB.calibrate(cfg, _default_answers(), stopwatch, days=refs,
                         grid=grid, refine=0)
    assert alone["level"] == "partly_checked"


def test_stopwatch_with_a_failing_number_still_fails():
    B.clear_cache()
    cfg = _tiny_config()
    refs = ["march:31", "march:32"]
    answers = _default_answers()
    answers["misses_per_week"] = {"value": 50, "kind": "exact"}
    stopwatch = {"measured_s_per_pick": 30.0, "n_picks": 20,
                 "shelf_s_per_line": 30.0}
    cal = CB.calibrate(cfg, answers, stopwatch, days=refs, grid=(15, 30, 45),
                       refine=0)
    assert cal["level"] == "failed"


# 4. a questions-door save feeds the build ---------------------------------
def test_questions_save_then_story_job_is_accepted(monkeypatch):
    status, saved = _post("/api/v4/intake/answers",
                          {"answers": {"n_aisles": 10, "bays_per_side": 16,
                                       "n_pickers": 3, "capacity_value": "",
                                       "finish_time": ""},
                           "base": {}})
    assert status == 200, saved
    # owner.js keeps extras.calibration when it is there, and the unknown
    # defaults when it is not (blank numbers were not sent at all).
    answers = saved["extras"]["calibration"] or _default_answers()
    assert answers["capacity"]["kind"] == "unknown"
    seen = {}

    def fake_start(kind, args):
        prepared = v4_routes._import_ref(
            v4_routes.JOB_KINDS[kind][0])(args, None)
        seen["prepared"] = prepared
        return "story-test"

    monkeypatch.setattr(v4_routes, "start_job", fake_start)
    status, body = _post("/api/v4/jobs/story",
                         {"config": saved["config"], "answers": answers,
                          "stopwatch": saved["extras"]["stopwatch"],
                          "intake": {"method": "preset"}, "improve": False})
    assert status == 200 and body == {"job": "story-test"}, body
    assert seen["prepared"]["answers"]["period"] == "march"


def test_story_job_without_answers_is_still_refused_in_plain_words(monkeypatch):
    status, saved = _post("/api/v4/intake/answers", {"answers": {}, "base": {}})
    assert status == 200
    status, body = _post("/api/v4/jobs/story",
                         {"config": saved["config"], "answers": {},
                          "improve": False})
    assert status == 400 and "day type" in body["error"]


# 5. the page code speaks the server's ids ---------------------------------
def test_owner_js_uses_server_checklist_ids_and_words():
    js = (OWNER / "owner.js").read_text(encoding="utf-8")
    ids = '["floor", "orders", "items", "current_way", "crew_money", "trucks", "calibration"]'
    assert ids in js
    assert tuple(json.loads(ids)) == intake.CHECKLIST_ITEMS
    for word in ("partly checked", "not checked", "owner-build-error",
                 "owner-cal-sentence", "extras"):
        assert word in js, word
    assert "/* stay on screen 1 */" not in js


def test_mock_words_reply_carries_a_patch():
    result = intake.translate_words("four orders to a cart", None, {})
    assert result["understood"], "the words door must understand something"
    assert result["config"]["rules"]["cart"]["method"] == "k"


# 6. doors add to the owner's floor; they never reset it -------------------
def test_words_rule_survives_a_later_questions_save():
    words = intake.translate_words("four orders to a cart", None, {})
    assert words["config"]["rules"]["cart"]["method"] == "k"
    saved = intake.answers_to_patch({"n_aisles": 12}, words["config"])
    assert saved["config"]["layout"]["n_aisles"] == 12
    assert saved["config"]["rules"]["cart"] == words["config"]["rules"]["cart"]
    # A fresh start (no base) still takes the common way for unstated rules.
    fresh = intake.answers_to_patch({"n_aisles": 12}, None)
    assert fresh["config"]["rules"]["cart"]["method"] == "one"


def test_words_door_keeps_the_owners_floor_when_given_a_base():
    saved = intake.answers_to_patch({"n_aisles": 12, "n_pickers": 5}, {})
    words = intake.translate_words("four orders to a cart", None,
                                   saved["config"])
    assert words["config"]["layout"]["n_aisles"] == 12
    assert sum(1 for p in words["config"]["people"]
               if p["role"] == "picker") == 5


def test_current_way_is_done_only_when_the_owner_said_something():
    floor_only = intake.answers_to_patch({"n_aisles": 12}, {})
    done = {c["item"]: c["status"] for c in floor_only["checklist"]}
    assert done["floor"] == "done"
    assert done["current_way"] == "todo" and done["items"] == "todo"
    said = intake.answers_to_patch({"cart_method": "k", "cart_k": 4}, {})
    done = {c["item"]: c["status"] for c in said["checklist"]}
    assert done["current_way"] == "done"
    store = intake.answers_to_patch({"storage": "abc"}, {})
    done = {c["item"]: c["status"] for c in store["checklist"]}
    assert done["items"] == "done" and done["current_way"] == "todo"
    words_only_layout = intake.translate_words("x", None, {})
    assert {c["item"]: c["status"]
            for c in words_only_layout["checklist"]}["current_way"] == "done"


# 7. the page code: reopen shows what was saved, numbers can be taken back --
def test_owner_js_and_doors_js_keep_the_owner_floor_and_numbers():
    owner = (OWNER / "owner.js").read_text(encoding="utf-8")
    doors = (OWNER / "doors.js").read_text(encoding="utf-8")
    assert "reset_calibration" in owner and "reset_calibration" in doors
    assert "reset_stopwatch" in owner and "reset_stopwatch" in doors
    assert "ctx.state.given" in doors
    assert doors.count("base: baseOf(ctx)") >= 4
    assert "if (needBuild()) return" in owner
    assert "cres.numbers" in owner


# ---------------------------------------------------------------------------
# OWN3: the owner path keeps what the owner said and never calibrates on a
# wrong number.
# ---------------------------------------------------------------------------
def _all_confirmed(config):
    cfg = json.loads(json.dumps(config))
    for rule in cfg["rules"].values():
        if isinstance(rule, dict):
            rule["confirmed"] = True
    return cfg


def _flags(config):
    return {k: v["confirmed"] for k, v in config["rules"].items()
            if isinstance(v, dict) and "confirmed" in v}


RULE_ANSWERS = {"n_aisles": 12, "storage": "abc", "cart_method": "k",
                "cart_k": 4, "print_order": "item_code",
                "zones_method": "free", "release": "on_arrival"}


# 1. a door save keeps the ticks of every rule that did not change --------
def test_resave_keeps_every_tick_and_a_changed_rule_loses_its_own():
    first = intake.answers_to_patch(RULE_ANSWERS, {})
    ticked = _all_confirmed(first["config"])
    assert set(_flags(ticked).values()) == {True}
    again = intake.answers_to_patch(RULE_ANSWERS, ticked)
    assert _flags(again["config"]) == _flags(ticked)
    assert again["config"]["rules"] == ticked["rules"]
    changed = intake.answers_to_patch(dict(RULE_ANSWERS, cart_k=6), ticked)
    flags = _flags(changed["config"])
    assert flags["cart"] is False
    assert all(v for k, v in flags.items() if k != "cart"), flags
    assert changed["config"]["rules"]["cart"]["params"]["k"] == 6


def test_resave_through_the_route_and_the_words_door_keep_ticks():
    first = intake.answers_to_patch(RULE_ANSWERS, {})
    ticked = _all_confirmed(first["config"])
    status, body = _post("/api/v4/intake/answers",
                         {"answers": RULE_ANSWERS, "base": ticked})
    assert status == 200, body
    assert set(_flags(body["config"]).values()) == {True}
    words = intake.translate_words("four orders to a cart", None, ticked)
    assert words["config"]["rules"]["cart"]["params"]["k"] == 4
    assert set(_flags(words["config"]).values()) == {True}


# 2. the stopwatch uses the owner's units per line -----------------------
def test_stopwatch_uses_the_config_units_per_line():
    base = intake.answers_to_patch({"n_aisles": 12}, {})["config"]
    default = intake.answers_to_patch(
        {"measured_s": 300, "n_picks": 20}, base)["extras"]["stopwatch"]
    assert default["shelf_s_per_line"] == 2.0     # 15 - 3 * 5.5 is below the floor
    order_file = json.loads(json.dumps(base))
    order_file["orders"]["units_per_line"] = 2.5
    sw = intake.answers_to_patch(
        {"measured_s": 300, "n_picks": 20}, order_file)["extras"]["stopwatch"]
    assert sw["shelf_s_per_line"] == pytest.approx(15.0 - 3.0 * 2.5, abs=0.01)
    assert sw["units_per_line"] == 2.5
    assert intake._stopwatch_obj(300, 20, order_file)["shelf_s_per_line"] == \
        sw["shelf_s_per_line"]
    # No units in the config: the default floor's 5.5 stays the fallback.
    assert intake._stopwatch_obj(900, 20, {})["shelf_s_per_line"] == \
        pytest.approx(45.0 - 3.0 * 5.5, abs=0.01)


def test_order_file_door_stores_the_files_units_per_line():
    doors = (OWNER / "doors.js").read_text(encoding="utf-8")
    assert "cfg.orders.units_per_line = " in doors
    assert "stats.units_per_line" in doors
    assert "the shelf time it will use is about" in doors


# 3. impossible stopwatch times are refused at save ----------------------
@pytest.mark.parametrize("total,picks", [(-200, 20), (0, 20), (100000, 20),
                                          (20, 20), (12020, 20), (300, 0),
                                          (300, 500)])
def test_impossible_stopwatch_is_refused_and_saves_nothing(total, picks):
    with pytest.raises(ValueError):
        intake.answers_to_patch({"measured_s": total, "n_picks": picks}, {})
    status, body = _post("/api/v4/intake/answers",
                         {"answers": {"measured_s": total, "n_picks": picks},
                          "base": {}})
    assert status == 400, body
    assert "stopwatch" in body["error"].lower() or "picks" in body["error"].lower()


@pytest.mark.parametrize("total", [40, 300, 12000])
def test_sane_stopwatch_times_are_accepted(total):
    sw = intake.answers_to_patch(
        {"measured_s": total, "n_picks": 20}, {})["extras"]["stopwatch"]
    assert sw["measured_s_per_pick"] == pytest.approx(total / 20.0)
    assert sw["shelf_s_per_line"] >= 2.0


# 6. "Where items live" needs the storage question ------------------------
def test_items_is_done_only_when_storage_was_answered():
    for answers in ({"n_sku": 500}, {"per_day": 100, "n_sku": 900},
                    {"n_aisles": 12}):
        done = {c["item"]: c["status"]
                for c in intake.answers_to_patch(answers, {})["checklist"]}
        assert done["items"] == "todo", answers
    done = {c["item"]: c["status"] for c in intake.answers_to_patch(
        {"n_sku": 500, "storage": "abc"}, {})["checklist"]}
    assert done["items"] == "done" and done["orders"] == "done"
    assert intake.ITEM_PATHS["items"] == ("rules.storage",)
    owner = (OWNER / "owner.js").read_text(encoding="utf-8")
    ids = '["floor", "orders", "items", "current_way", "crew_money", "trucks", "calibration"]'
    assert ids in owner and tuple(json.loads(ids)) == intake.CHECKLIST_ITEMS


# 7. the checklist takes the door's latest word ---------------------------
def _run_owner_js(script):
    """Load owner.js in node with a bare window, then run script."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = ("const vm = require('vm'); const fs = require('fs');\n"
            "const win = {}; win.window = win;\n"
            "vm.runInNewContext(fs.readFileSync(%s, 'utf8'), win);\n"
            "const F = win.OwnerFlow;\n%s\n"
            % (json.dumps(str(OWNER / "owner.js")), script))
    proc = subprocess.run([node, "-e", code], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_checklist_goes_back_to_todo_and_keeps_its_source_label():
    out = _run_owner_js("""
      const item = (i, s, by) => ({item: i, status: s, by: by, group: i});
      F.update({method: 'template', checklist: [item('calibration', 'done', 'template'),
        item('floor', 'done', 'template'), item('orders', 'todo', '')]});
      F.update({checklist: [item('orders', 'done', 'order file')]});
      const first = JSON.parse(JSON.stringify(F.state().checklist));
      // The owner blanks the only model-check number; a questions save says so.
      F.update({method: 'template', checklist: [item('calibration', 'todo', ''),
        item('floor', 'done', 'template'), item('orders', 'done', 'template')]});
      const second = JSON.parse(JSON.stringify(F.state().checklist));
      // A photo result cannot take a questions-door item back.
      F.update({method: 'photo', checklist: [item('floor', 'todo', '')]});
      const third = JSON.parse(JSON.stringify(F.state().checklist));
      console.log(JSON.stringify({first: first, second: second, third: third}));
    """)

    def row(rows, name):
        return [r for r in rows if r["item"] == name][0]
    assert row(out["first"], "calibration")["status"] == "done"
    assert row(out["second"], "calibration")["status"] == "todo"
    orders = row(out["second"], "orders")
    assert orders["status"] == "done" and orders["by"] == "order file"
    assert row(out["second"], "floor")["by"] == "template"
    assert row(out["third"], "floor")["status"] == "done"


# 8. calibrate(refine >= 2) never looks up an off-grid knob ---------------
def _curves(g):
    g = float(g)
    return {"on_truck": min(200.0, 2400.0 / g), "n_pickers": 4,
            "lines_per_paid_hour": 3600.0 / g,
            "late_orders": 0.0 if g < 30 else (g - 30) / 5.0,
            "overtime_hours": 0.3, "finish_min": 400.0 + 5.0 * g,
            "lines_per_busy_hour": 70, "walking_share": 0.5}


@pytest.fixture
def synthetic(monkeypatch):
    def fake_run_many(jobs, workers=0, keep_payload=False, **kw):
        return [{"score": _curves(j["knob"]["shelf_s_per_line"]),
                 "payload": {"timing": {"walk_m_per_min": 60.0}}}
                for j in jobs]
    monkeypatch.setattr(B, "run_many", fake_run_many)
    return {"shift": {"start": "08:00", "end": "16:00"},
            "money": {"days_per_week": 5}}


def _node(value, kind="rough"):
    return {"value": value, "kind": kind if value is not None else "unknown"}


def _answers(cap=None, mis=None, ovt=None, fin=None):
    return {"period": "march",
            "capacity": dict(_node(cap), metric="orders_per_day"),
            "misses_per_week": _node(mis), "overtime_h_per_week": _node(ovt),
            "finish_time": _node(fin)}


@pytest.mark.parametrize("nums", [dict(cap=120), dict(cap=200),
                                  dict(cap=120, mis=10),
                                  dict(cap=120, fin="15:00"),
                                  dict(fin="18:00"), dict(mis=0)])
@pytest.mark.parametrize("refine", [2, 3])
def test_refine_rounds_do_not_look_up_an_off_grid_knob(synthetic, nums,
                                                       refine):
    answers = _answers(**nums)
    rough = CB.calibrate(synthetic, answers, days=["march:31"], refine=0)
    refined = CB.calibrate(synthetic, answers, days=["march:31"],
                           refine=refine)
    assert refined["level"] == rough["level"]
    assert refined["knob"]["shelf_s_per_line"] > 0


def test_refine_zero_and_on_grid_cases_keep_their_knob(synthetic):
    for nums in (dict(cap=120), dict(cap=120, mis=10)):
        zero = CB.calibrate(synthetic, _answers(**nums), days=["march:31"],
                            refine=0)
        assert zero["knob"]["shelf_s_per_line"] in CB.GRID
    # No numbers at all: the default knob, no refine.
    none = CB.calibrate(synthetic, _answers(), days=["march:31"], refine=2)
    assert none["knob"]["shelf_s_per_line"] == 9.0
    assert none["level"] == "not_checked"


# 9. blank numbers are never "given" inside calibrate ---------------------
@pytest.mark.parametrize("kind", ["rough", "exact", "unknown"])
@pytest.mark.parametrize("blank", ["", "   ", "\t", None])
def test_given_entries_skip_blank_values(kind, blank):
    answers = {"capacity": {"metric": "orders_per_day", "value": blank,
                            "kind": kind},
               "misses_per_week": {"value": blank, "kind": kind},
               "overtime_h_per_week": {"value": blank, "kind": kind},
               "finish_time": {"value": blank, "kind": kind}}
    assert CB._given_entries(answers) == []


def test_given_entries_keep_real_values_and_zero():
    got = CB._given_entries({
        "capacity": {"metric": "orders_per_day", "value": 120,
                     "kind": "rough"},
        "misses_per_week": {"value": 0, "kind": "exact"},
        "finish_time": {"value": "16:30", "kind": "rough"},
        "overtime_h_per_week": {"value": " ", "kind": "rough"}})
    assert [e["id"] for e in got] == ["capacity", "misses_per_week",
                                      "finish_time"]


def test_calibrate_with_blank_answers_is_not_checked(synthetic):
    answers = _answers()
    answers["capacity"] = {"metric": "orders_per_day", "value": "  ",
                           "kind": "rough"}
    answers["finish_time"] = {"value": "", "kind": "exact"}
    cal = CB.calibrate(synthetic, answers, days=["march:31"], refine=0)
    assert cal["level"] == "not_checked" and cal["numbers"] == []


def test_order_file_label_wins_after_a_questions_save():
    out = _run_owner_js("""
      const item = (i, s, by) => ({item: i, status: s, by: by, group: i});
      F.update({method: 'template', checklist: [item('orders', 'done', 'template')]});
      F.update({checklist: [item('orders', 'done', 'order file')]});
      console.log(JSON.stringify(F.state().checklist));
    """)
    assert out[0]["by"] == "order file"


# ---------------------------------------------------------------------------
# INT1: one Model check card, honest labels, door notices.
# ---------------------------------------------------------------------------
def test_stopwatch_only_sentence_does_not_claim_numbers_match(synthetic):
    cal = CB.calibrate(synthetic, _answers(), stopwatch={"shelf_s_per_line": 9.0},
                       days=["march:31"], refine=0)
    assert cal["level"] == "partly_checked"
    sent = cal["sentences"][0]
    assert sent["id"] == "gate_partly"
    assert sent["text"].startswith("Checked against your stopwatch timing. ")
    assert "match your numbers" not in sent["text"]


def test_other_calibration_sentences_keep_their_text(synthetic):
    both = CB.calibrate(synthetic, _answers(cap=120, mis=10),
                        stopwatch={"shelf_s_per_line": 9.0}, days=["march:31"], refine=0)
    if both["level"] == "checked":
        assert both["sentences"][0]["text"] == "Checked against your numbers. " + CB._NOTE_TAIL
    one = CB.calibrate(synthetic, _answers(cap=120), days=["march:31"], refine=0)
    assert one["level"] == "partly_checked"
    assert one["sentences"][0]["text"] == "Partly checked against your numbers. " + CB._NOTE_TAIL
    none = CB.calibrate(synthetic, _answers(), days=["march:31"], refine=0)
    assert none["sentences"][0]["id"] == "gate_not_checked"
    assert CB._NOTE_TAIL == ("Checked: the day's totals match your numbers. Assumed: how time "
                             "splits between walking and shelf work (1.0 m/s, your aisle lengths).")


def test_model_check_card_uses_the_bundle_lines_only():
    js = (OWNER / "owner.js").read_text(encoding="utf-8")
    assert "fmtNum" not in js
    assert "haveOwnerLines" in js and "numText(b, ln.owner)" in js
    assert "cres.numbers" in js  # older bundles only
    assert "(1/h)" not in js and "money per hour" not in js
    assert "an hour" in js


def test_stale_lock_ignores_what_the_build_does_not_use():
    out = _run_owner_js("""
      const cfg = {schema: 'floorlab-config-2', title: 'A', preset: 'A', money: {wage_per_hour: 20},
        day: {ref: 'march:1'}, layout: {n_aisles: 10},
        rules: {cart: {method: 'one', from: 'default', confirmed: false}}};
      const sig = () => F.sigs();
      F.update({config: JSON.parse(JSON.stringify(cfg))});
      const first = sig();
      const c2 = JSON.parse(JSON.stringify(cfg)); c2.layout.n_aisles = 12;
      F.update({config: c2});
      const changed = sig();
      F.update({config: JSON.parse(JSON.stringify(cfg))});
      const back = sig();
      const c3 = JSON.parse(JSON.stringify(cfg));
      c3.money.wage_per_hour = 25; c3.title = 'B'; c3.rules.cart.from = 'owner'; c3.rules.cart.confirmed = true;
      F.update({config: c3});
      const unused = sig();
      F.update({config: JSON.parse(JSON.stringify(cfg)), answers: {period: 'march',
        capacity: {metric: 'orders_per_day', value: 90, kind: 'rough'}}});
      const answered = sig();
      console.log(JSON.stringify({first, changed, back, unused, answered}));
    """)
    assert out["changed"]["model"] != out["first"]["model"]
    assert out["back"]["model"] == out["first"]["model"]
    assert out["unused"]["model"] == out["first"]["model"]
    assert out["unused"]["full"] != out["first"]["full"]  # the Build button still sees the change
    assert out["answered"]["model"] != out["first"]["model"]


def test_start_job_keeps_polling_while_the_job_runs():
    out = _run_owner_js("""
      win.setTimeout = (f) => setImmediate(f);
      let polls = 0;
      win.fetch = async (url, opt) => {
        if (opt && opt.method === 'POST') return {ok: true, status: 200, json: async () => ({job: 'story-1'})};
        polls += 1;
        if (polls < 1500) return {ok: true, status: 200, json: async () => ({status: 'running', progress: 0.4, stage: 'show day'})};
        return {ok: true, status: 200, json: async () => ({status: 'done', result: {current_way: {}, polls: polls}})};
      };
      const stages = [];
      F.startJob({config: {x: 1}, answers: {period: 'march'}}, {onStage: (t) => stages.push(t)}).then((r) => {
        console.log(JSON.stringify({polls: r.polls, stage: stages[0]}));
      });
    """)
    assert out["polls"] == 1500
    assert out["stage"].startswith("Still working") and "typical day" in out["stage"]


def _one_sentence(text):
    """True for exactly one sentence: it ends with a full stop and has no other sentence end."""
    return (text.endswith(".") and len(re.findall(r"[.!?](?:\s|$)", text)) == 1
            and text[0].isupper())


@pytest.mark.parametrize("mode,words,raw", [
    ("404", "no longer has this job", "no longer has this job"),
    ("fail", "lost contact with the studio", "lost contact with the studio"),
    ("error", "", "KeyError: 'n_aisles'"),
    ("post409", "Confirm each line", "Confirm each line of your current way first"),
    ("post500", "", "KeyError"),
    ("postdown", "reach the studio", "Failed to fetch"),
    ("nostory", "could not be opened", "story not built: 404")])
def test_start_job_ends_with_one_plain_sentence(mode, words, raw):
    out = _run_owner_js("""
      win.setTimeout = (f) => setImmediate(f);
      const mode = %s;
      let polls = 0;
      win.fetch = async (url, opt) => {
        if (opt && opt.method === 'POST') {
          if (mode === 'post409') return {ok: false, status: 409, json: async () => ({error: 'gate closed', message: 'Confirm each line of your current way first'})};
          if (mode === 'post500') return {ok: false, status: 500, json: async () => ({error: 'KeyError'})};
          if (mode === 'postdown') throw new TypeError('Failed to fetch');
          return {ok: true, status: 200, json: async () => ({job: 'story-1'})};
        }
        if (String(url).indexOf('/api/v4/stories/') >= 0) return {ok: false, status: 404, json: async () => ({})};
        polls += 1;
        if (mode === 'nostory') return {ok: true, status: 200, json: async () => ({status: 'done', result: {story_id: 'own-x'}})};
        if (mode === '404') return polls < 3 ? {ok: true, status: 200, json: async () => ({status: 'running'})} : {ok: false, status: 404, json: async () => ({})};
        if (mode === 'fail') { if (polls %% 2) throw new TypeError('Failed to fetch'); return {ok: false, status: 500, json: async () => ({})}; }
        return {ok: true, status: 200, json: async () => ({status: 'error', error: "KeyError: 'n_aisles'"})};
      };
      F.startJob({config: {x: 1}, answers: {period: 'march'}}).then(
        () => console.log(JSON.stringify({msg: 'finished'})),
        (e) => console.log(JSON.stringify({msg: e.message, raw: e.raw})));
    """ % json.dumps(mode))
    assert out["msg"] != "finished"
    assert _one_sentence(out["msg"]), out["msg"]
    assert words in out["msg"]
    assert raw in out["raw"]
    if mode in ("error", "post500"):
        assert "KeyError" not in out["msg"] and "n_aisles" not in out["msg"], out["msg"]


def test_the_endings_and_the_finish_time_refusal_are_one_sentence_each():
    out = _run_owner_js("""
      const vm2 = require('vm');
      vm2.runInNewContext(fs.readFileSync(%s, 'utf8'), win);
      console.log(JSON.stringify({bad: win.OwnerFlow.finishProblem({finish_time: 'abc'}),
        ok: win.OwnerFlow.finishProblem({finish_time: '4:30 pm'})}));
    """ % json.dumps(str(OWNER / "doors.js")))
    assert out["ok"] == "" and _one_sentence(out["bad"]), out["bad"]
    owner = (OWNER / "owner.js").read_text(encoding="utf-8")
    for name in ("JOB_LOST", "JOB_UNKNOWN", "JOB_FAILED"):
        text = re.search(r"var %s = \"([^\"]+)\"" % name, owner).group(1)
        assert _one_sentence(text), (name, text)
    # The Build and Re-check paths hand the raw text to their own mapping.
    assert owner.count("e.raw || e.message") >= 4


def test_clock_times_are_read_or_refused():
    out = _run_owner_js("""
      const vm2 = require('vm');
      vm2.runInNewContext(fs.readFileSync(%s, 'utf8'), win);
      const c = win.OwnerFlow.parseClock;
      console.log(JSON.stringify(['16:30', '4:30 pm', '4 pm', '12 am', '9:05', 'abc', '25:00', '13 pm', '', '16:75'].map(c)));
    """ % json.dumps(str(OWNER / "doors.js")))
    assert out == ["16:30", "16:30", "16:00", "00:00", "09:05", None, None, None, None, None]


def test_doors_speak_plainly_and_show_the_load_warning():
    doors = (OWNER / "doors.js").read_text(encoding="utf-8")
    assert "Seconds for the whole timing" in doors and "Picks timed" in doors
    assert "res2.body.warning" in doors and "door-warning" in doors
    assert "n_late" in doors and "held_out_kind" in doors
    assert "Test days come from the later part of your file" in doors  # only as the fallback fact
    assert 'sub.textContent = "CSV up to 25 MB. Test days' not in doors
    assert "Loading orders." in doors and 'loadState.textContent = ""' in doors


# --- INT2: screen 2 inputs do what they say, plain labels, plain endings --------------------------
_FLOW_JS = """
const vm2 = require('vm');
vm2.runInNewContext(fs.readFileSync(%s, 'utf8'), win);
win.location = {hash: '#owner?story=own-t1&screen=2'};
win.addEventListener = () => {};
win.URLSearchParams = URLSearchParams;
win.setTimeout = (f) => setImmediate(f);
const kid = () => ({innerHTML: '', textContent: '', querySelector: () => null, querySelectorAll: () => [], appendChild() {}, addEventListener() {}});
const screenEl = kid();
const root = {innerHTML: '', querySelector: (s) => (s === '#owner-screen' ? screenEl : null), querySelectorAll: () => []};
win.document = {getElementById: (id) => (id === 'owner-root' ? root : null)};
const clone = (o) => JSON.parse(JSON.stringify(o));
const page = () => root.innerHTML + screenEl.innerHTML;
const cfg0 = {schema: 'floorlab-config-2', title: 'A', preset: 'A', day: {ref: 'march:1'}, layout: {n_aisles: 10},
  money: {wage_per_hour: 20, days_per_week: 5, day_mix: {march: 1}},
  rules: {cart: {method: 'one', params: {}, from: 'default', confirmed: false},
          walk: {method: 's_shape', params: {}, from: 'owner', confirmed: true}}};
const line = (id, opts) => ({id: id, label: {en: id}, text: {en: 'Text of ' + id}, badge: {en: 'you said'},
  value: opts[0], confirmed: false, options: opts.map((v) => ({value: v, text: {en: 'Pick ' + v}}))});
const bundle0 = {story_id: 'own-t1', config: clone(cfg0), calibration: {gate: 'checked', lines: [], assumptions: []},
  calibration_result: {level: 'checked', numbers: []}, site: {currency: '$'},
  numbers: {wage: {text: '$20.00', value: 20, unit: 'money'}},
  current_way: {lines: [line('cart', ['one', 'k']), line('walk', ['s_shape'])], info: [],
    money: [{id: 'wage', label: {en: 'Wage'}, unit: 'money', value: 20}]}};
async function boot(over) {
  const b = Object.assign(clone(bundle0), over || {});
  win.fetch = async () => ({ok: true, status: 200, json: async () => clone(b)});
  await F.init();
  F.update({config: clone(cfg0)});
  F.adoptBuild(clone(b));
  return b;
}
const open3 = () => /data-screen="3" aria-disabled="false"/.test(root.innerHTML);
"""


def _flow(script):
    pre = _FLOW_JS % json.dumps(str(OWNER / "doors.js"))
    return _run_owner_js(pre + script)


def test_screen_two_inputs_do_what_they_say():
    out = _flow("""
      (async () => {
        await boot();
        const first = {html: page(), open: open3()};
        // A wage typed in a door: steps 3 to 5 stay open, putting it back leaves nothing behind.
        const c2 = clone(cfg0); c2.money.wage_per_hour = 25;
        F.update({config: c2});
        const wage = {open: open3(), banner: page().indexOf('owner-money-stale') >= 0};
        F.update({config: clone(cfg0)});
        const back = {open: open3(), banner: page().indexOf('owner-money-stale') >= 0};
        // A rule picked on screen 2 is a real model change: it reaches the config and locks 3 to 5.
        F.setRule('cart', 'k');
        const cart = clone(F.state().config.rules.cart);
        const locked = {open: open3(), stale: page().indexOf('id="owner-stale"') >= 0,
          out: page().indexOf('out of date') >= 0, recheck: page().indexOf('owner-recheck') >= 0,
          sig: F.sigs().model};
        F.setRule('cart', 'one');
        const putback = {open: open3(), cart: clone(F.state().config.rules.cart), stale: page().indexOf('id="owner-stale"') >= 0};
        // A floor change in a door locks the same way, and putting it back unlocks.
        const c3 = clone(cfg0); c3.layout.n_aisles = 12;
        F.update({config: c3});
        const aisles = open3();
        F.update({config: clone(cfg0)});
        const aislesBack = open3();
        console.log(JSON.stringify({first, wage, back, cart, locked, putback, aisles, aislesBack}));
      })();
    """)
    html = out["first"]["html"]
    assert out["first"]["open"] is True
    assert "data-money" not in html and "<input data-money" not in html
    assert 'id="owner-money-change"' in html and ">Change<" in html
    assert html.count("owner-money-change") == 1
    # One option is plain text; two or more options are a select.
    assert html.count("<select data-rule=") == 1 and 'data-rule="cart"' in html
    assert "Text of walk" in html
    assert out["wage"] == {"open": True, "banner": True}
    assert out["back"] == {"open": True, "banner": False}
    assert out["cart"] == {"method": "k", "params": {}, "from": "owner", "confirmed": False}
    assert out["locked"]["open"] is False and out["locked"]["stale"] and out["locked"]["out"]
    assert out["locked"]["recheck"]
    assert out["putback"]["open"] is True and not out["putback"]["stale"]
    assert out["putback"]["cart"] == {"method": "one", "params": {}, "from": "default", "confirmed": False}
    assert out["aisles"] is False and out["aislesBack"] is True


def test_rebuild_uses_the_value_the_owner_picked():
    out = _flow("""
      (async () => {
        await boot();
        F.setRule('cart', 'k');
        let sent = null;
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') { sent = JSON.parse(opt.body); return {ok: true, status: 200, json: async () => ({job: 'j'})}; }
          return {ok: true, status: 200, json: async () => ({status: 'done', result: {current_way: {}, schema: 1}})};
        };
        await F.startJob({config: F.state().config, answers: F.state().answers});
        console.log(JSON.stringify({method: sent.config.rules.cart.method}));
      })();
    """)
    assert out["method"] == "k"


def test_money_only_change_says_so_on_every_owner_screen():
    out = _flow("""
      (async () => {
        await boot();
        const seen = {};
        const c2 = clone(cfg0); c2.money.days_per_week = 6; c2.money.day_mix = {march: 0.5, november: 0.5};
        F.update({config: c2});
        for (const n of [1, 2, 3, 4, 5]) {
          win.location.hash = '#owner?story=own-t1&screen=' + n;
          F.go(n);
          seen[n] = {banner: root.innerHTML.indexOf('id="owner-money-stale"') >= 0, button: root.innerHTML.indexOf('owner-money-to-step1') >= 0,
            blocked: root.innerHTML.indexOf('owner-blocked') >= 0};
        }
        const text = root.innerHTML;
        // A model change as well: the lock wording wins, the money line is not added.
        const c3 = clone(c2); c3.layout.n_aisles = 12;
        F.update({config: c3});
        win.location.hash = '#owner?story=own-t1&screen=3'; F.go(3);
        const both = {banner: root.innerHTML.indexOf('id="owner-money-stale"') >= 0, blocked: root.innerHTML.indexOf('owner-blocked') >= 0};
        console.log(JSON.stringify({seen, text, both}));
      })();
    """)
    for n in ("2", "3", "4", "5"):
        assert out["seen"][n]["banner"] and out["seen"][n]["button"], n
        assert not out["seen"][n]["blocked"], n  # steps 3 to 5 stay open
    assert not out["seen"]["1"]["banner"]
    assert "money lines use the old numbers until you press Simulate my floor again" in out["text"]
    assert out["both"] == {"banner": False, "blocked": True}


def test_unpriced_wage_and_empty_check_lines_are_not_shown_as_numbers():
    out = _flow("""
      (async () => {
        const b = clone(bundle0);
        b.numbers = {wage: {text: 'not priced', value: null, unit: 'money'}, cap_model: {text: '68', value: 68}};
        b.current_way.money = [{id: 'wage', label: {en: 'Wage'}, unit: 'money', value: 0}];
        b.calibration.lines = [
          {id: 'capacity', label: {en: 'Orders a day'}, model: 'nope_model', owner: 'nope_owner', passed: true, binding: true},
          {id: 'finish', label: {en: 'Finish time'}, model: 'cap_model', owner: 'nope_owner', passed: true, binding: true}];
        await boot(b);
        console.log(JSON.stringify({html: page()}));
      })();
    """)
    html = out["html"]
    assert "not priced" in html and "$0" not in html and "not priced an hour" not in html
    assert "Orders a day" not in html  # model and owner both missing: no line
    assert "Model: 68" in html and "Finish time" in html


def test_model_check_card_shows_the_stopwatch_the_build_used():
    out = _flow("""
      (async () => {
        await boot();
        const sw = {measured_s_per_pick: 36, n_picks: 20, units_per_line: 2, shelf_s_per_line: 30};
        F.update({stopwatch: sw});
        F.adoptBuild(clone(bundle0)); F.go(2);
        const used = page();
        const line = F.stopwatchLine(sw);
        F.update({stopwatch: Object.assign({}, sw, {measured_s_per_pick: 50, shelf_s_per_line: 44})});
        const stale = page();
        F.update({stopwatch: sw});
        const back = page();
        console.log(JSON.stringify({used, line, stale, back}));
      })();
    """)
    assert out["line"] in out["used"] or out["line"].replace("&", "&amp;") in out["used"]
    assert "Stopwatch: about" not in out["stale"] and "owner-stopwatch-line" not in out["stale"]
    assert "owner-stopwatch-line" in out["back"]
    assert "seconds_per_line" not in (OWNER / "owner.js").read_text(encoding="utf-8")


def test_a_failed_build_keeps_its_mapping_from_the_raw_text():
    out = _flow("""
      (async () => {
        await boot();
        win.location.hash = '#owner?story=own-t1&screen=1'; F.go(1);
        F.update({checklist: [{item: 'floor', status: 'done', by: 'template', group: 'floor'},
                              {item: 'orders', status: 'done', by: 'template', group: 'orders'}]});
        const c2 = clone(cfg0); c2.layout.n_aisles = 12;
        F.update({config: c2});
        let click = null;
        screenEl.querySelector = (s) => (s === '#owner-build' ? {disabled: false, addEventListener: (ev, fn) => { click = fn; }} : null);
        F.go(1);
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') return {ok: true, status: 200, json: async () => ({job: 'j'})};
          return {ok: true, status: 200, json: async () => ({status: 'error', error: 'no show day could be simulated'})};
        };
        await click();
        console.log(JSON.stringify({html: page()}));
      })();
    """)
    html = out["html"]
    assert "We could not run a normal day on your floor" in html  # the build mapping still works
    # One plain sentence on screen; the raw text is only in a data attribute, never printed.
    assert 'data-raw="no show day could be simulated"' in html
    assert "owner-build-raw" not in html and "(no show day" not in html
    assert "Your answers are kept" not in html and "when you have fixed it" not in html


def test_a_job_run_with_the_new_money_ends_the_old_numbers_banner():
    out = _flow("""
      (async () => {
        await boot();
        const c2 = clone(cfg0); c2.money.wage_per_hour = 30;
        F.update({config: c2});
        win.location.hash = '#owner?story=own-t1&screen=2'; F.go(2);
        const before = root.innerHTML.indexOf('id="owner-money-stale"') >= 0;
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') return {ok: true, status: 200, json: async () => ({job: 'j'})};
          return {ok: true, status: 200, json: async () => ({status: 'done', result: {current_way: {}, schema: 1}})};
        };
        await F.startJob({config: F.state().config, answers: F.state().answers});
        F.go(2);
        const after = root.innerHTML.indexOf('id="owner-money-stale"') >= 0;
        console.log(JSON.stringify({before, after}));
      })();
    """)
    assert out == {"before": True, "after": False}


def test_every_questions_door_label_is_plain():
    questions = json.loads((ROOT / "opsr" / "lab" / "intake_questions.json").read_text(encoding="utf-8"))
    fields = [f for q in questions["questions"] + questions["stopwatch"] for f in q["fields"]]
    out = _run_owner_js("""
      const vm2 = require('vm');
      win.OwnerFlow = {};
      vm2.runInNewContext(fs.readFileSync(%s, 'utf8'), win);
      const L = win.OwnerFlow.questionLabels;
      const fields = %s;
      const rows = fields.map((f) => ({key: f.key, unit: f.unit || '', kind: f.kind, label: L.field(f),
        options: (f.options || (f.kind === 'yesno' ? ['yes', 'no'] : [])).map((o) => [o, L.option(f.kind === 'yesno' ? 'follow_list' : f.key, o)]),
        known: Object.prototype.hasOwnProperty.call(L.maps.fields, f.key),
        knownOptions: (f.options || []).every((o) => L.maps.options[f.key] && L.maps.options[f.key][o] !== undefined)}));
      const groups = ['floor', 'orders', 'items', 'current_way', 'crew_money', 'trucks', 'calibration', 'stopwatch'].map((g) => [g, L.group(g)]);
      console.log(JSON.stringify({rows, groups}));
    """ % (json.dumps(str(OWNER / "doors.js")), json.dumps(fields)))
    assert len(out["rows"]) == len(fields) >= 30
    for row in out["rows"]:
        label = row["label"]
        assert row["known"] and row["knownOptions"], row["key"]
        assert not re.search(r"%s" % re.escape(row["key"]), label) and "_" not in label, label
        for raw in ("(count)", "(money)", "(clock)", "(estimate)", "(number)", "(time)"):
            assert raw not in label, label
        if row["unit"] == "money":
            assert "$" in label, label
        if row["unit"] == "clock":
            assert "like " in label, label  # how to type it
        for value, shown in row["options"]:
            assert shown and shown != value and "_" not in shown, (row["key"], value, shown)
    groups = dict(map(tuple, out["groups"]))
    assert groups["calibration"] == "Model check numbers"
    assert all("_" not in v and v != k for k, v in groups.items())


# --- LAY1: a video-player style timeline under every owner-screen stage -------------------------
_STAGE_JS_HEAD = r"""
const vm = require('vm'); const fs = require('fs');
const win = {}; win.window = win;
win.requestAnimationFrame = () => {}; win.setTimeout = () => 0;
win.document = {createElement: () => ({appendChild() {}, className: '', textContent: ''})};
vm.runInNewContext(fs.readFileSync(__STAGE__, 'utf8'), win);
const OS = win.OwnerStage;
function fakeHost() {
  const els = {}; const on = {};
  const stub = (sel) => els[sel] = els[sel] || {textContent: '', disabled: false, style: {}, attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k] === undefined ? null : this.attrs[k]; },
    classList: {add() {}, remove() {}}, addEventListener(ev, cb) { on[sel + ':' + ev] = cb; },
    getBoundingClientRect: () => ({left: 100, width: 1000}), setPointerCapture() {}};
  const host = {innerHTML: '', querySelector: (sel) => stub(sel), querySelectorAll: () => []};
  // the speed slider: a range over the stop index (an input event follows each move)
  const slide = (rate) => { els['[data-bar="speed"]'].value = String(OS.SPEEDS.indexOf(rate)); on['[data-bar="speed"]:input'](); };
  return {host, els, on, slide};
}
function fakeStage(over) {
  const calls = []; let t = 0; let playing = false; let speed = 30; const subs = {}; let ready = null;
  const st = Object.assign({available: true,
    timeline: () => ({end: 570, clock0: 480, trucks: [{at: 120, label: 'DHL 10:00 am'}, {at: 420, label: 'UPS 3:00 pm'}]}),
    seekMin: (m) => { t = m; calls.push(['seek', m]); }, play: (r) => { if (r) speed = r; playing = true; calls.push(['play', r]); },
    pause: () => { playing = false; calls.push(['pause']); }, isPlaying: () => playing, time: () => t, speed: () => speed,
    setSpeed: (r) => { speed = r; calls.push(['speed', r]); }, skipToEnd: () => { t = 570; calls.push(['skip']); },
    on: (ev, cb) => { (subs[ev] = subs[ev] || []).push(cb); }, whenReady: (cb) => { ready = cb; }}, over || {});
  return {st, calls, fire: (ev, v) => (subs[ev] || []).forEach((cb) => cb(v)), ready: () => ready && ready()};
}
"""


def _run_stage_js(script):
    """Load stage.js in node with a bare window and a fake bar host, then run script."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = _STAGE_JS_HEAD.replace("__STAGE__", json.dumps(str(OWNER / "stage.js"))) + script
    proc = subprocess.run([node, "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_stage_bar_is_a_player_with_a_draggable_clocked_timeline():
    out = _run_stage_js("""
      const f = fakeHost(); const s = fakeStage();
      OS.bar(f.host, s.st, {ids: {play: 'p', skip: 'k'}, width: 900});
      const html = f.host.innerHTML;
      const before = {text: f.els['[data-bar="play"]'].textContent, off: f.els['[data-bar="play"]'].disabled};
      s.ready();
      const after = {text: f.els['[data-bar="play"]'].textContent, off: f.els['[data-bar="play"]'].disabled};
      f.on['[data-bar="track"]:pointerdown']({clientX: 600, pointerId: 1});
      f.on['[data-bar="track"]:pointermove']({clientX: 340, pointerId: 1});
      f.on['[data-bar="track"]:pointerup']({});
      f.on['[data-bar="track"]:pointermove']({clientX: 900, pointerId: 1});
      const seeks = s.calls.filter((c) => c[0] === 'seek').map((c) => c[1]);
      const clock = f.els['[data-bar="clock"]'].textContent;
      console.log(JSON.stringify({html, before, after, seeks, clock, calls: s.calls}));
    """)
    html = out["html"]
    assert out["before"] == {"text": "Loading…", "off": True}, "Play says Loading until the stage is ready"
    assert out["after"] == {"text": "Play", "off": False}
    # one labelled slider replaces the speed buttons
    assert 'type="range"' in html and 'aria-label="Playback speed"' in html and 'max="19"' in html
    assert 'data-bar="speed"' in html and "data-speed" not in html and "owner-bar-speed " not in html
    assert "Skip to end of day" in html
    assert 'id="p"' in html and 'id="k"' in html
    assert "DHL 10:00 am" in html and "UPS 3:00 pm" in html, "truck departures are marked"
    assert "8 am" in html and "12 pm" in html, "clock labels"
    assert html.count("owner-bar-truck") >= 2
    # a click at half the bar is half the day; a drag to 24 percent of the bar follows it; after release nothing moves
    assert [round(x, 1) for x in out["seeks"]] == [285, 136.8], out["seeks"]
    assert out["clock"] == "10:16 am"


def test_stage_bar_play_always_starts_and_speeds_and_skip_work():
    out = _run_stage_js("""
      const f = fakeHost(); const s = fakeStage();
      OS.bar(f.host, s.st, {});
      s.ready();
      const play = f.on['[data-bar="play"]:click'];
      const chip = (n) => f.slide(n);
      s.st.seekMin(570);
      s.calls.length = 0;
      play();
      const restarted = {calls: s.calls.slice(), text: f.els['[data-bar="play"]'].textContent, playing: s.st.isPlaying()};
      s.calls.length = 0;
      chip(900);
      const whilePlaying = s.calls.slice();
      play();
      const paused = {text: f.els['[data-bar="play"]'].textContent, playing: s.st.isPlaying()};
      s.calls.length = 0;
      chip(1800);
      const whilePaused = s.calls.slice();
      s.calls.length = 0;
      f.on['[data-bar="skip"]:click']();
      const skipped = {calls: s.calls.slice(), time: s.st.time(), playing: s.st.isPlaying()};
      s.fire('end', 570);
      console.log(JSON.stringify({restarted, whilePlaying, paused, whilePaused, skipped, speed: s.st.speed()}));
    """)
    assert out["restarted"]["calls"][0] == ["seek", 0] and out["restarted"]["calls"][1][0] == "play"
    assert out["restarted"]["text"] == "Pause" and out["restarted"]["playing"] is True
    assert out["whilePlaying"] == [["play", 900]], "a playing day keeps playing at the new speed"
    assert out["paused"] == {"text": "Play", "playing": False}
    assert out["whilePaused"] == [["speed", 1800]]
    assert out["skipped"]["calls"][0] == ["skip"] and out["skipped"]["time"] == 570
    assert out["skipped"]["playing"] is False


def test_stage_bar_never_starts_before_ready_and_says_so_without_a_renderer():
    out = _run_stage_js("""
      const f = fakeHost(); const s = fakeStage();
      OS.bar(f.host, s.st, {});
      f.on['[data-bar="play"]:click']();
      const early = s.calls.slice();
      const g = fakeHost(); const n = fakeStage({available: false});
      OS.bar(g.host, n.st, {});
      const nothing = {text: g.els['[data-bar="play"]'].textContent, off: g.els['[data-bar="play"]'].disabled};
      const el = {innerHTML: '', clientWidth: 900, appendChild() {}};
      const stage = OS.create(el, {runs: {current: {}}}, {});
      console.log(JSON.stringify({early, nothing, available: stage.available, tl: stage.timeline(),
        marks: OS.hourMarks({end: 570, clock0: 480}, 900).map((m) => m.label),
        narrow: OS.hourMarks({end: 570, clock0: 480}, 400).map((m) => m.label),
        speeds: OS.SPEEDS, clock: [OS.fmtClock(480), OS.fmtClock(1050), OS.fmtClock(0)]}));
    """)
    assert out["early"] == []
    assert out["nothing"] == {"text": "Not available", "off": True}
    assert out["available"] is False and out["tl"]["end"] > 0
    assert out["marks"][0] == "8 am" and out["marks"][-1] == "5 pm" and len(out["marks"]) == 10
    assert out["narrow"] == ["8 am", "10 am", "12 pm", "2 pm", "4 pm"]
    assert out["speeds"] == [1, 2, 3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 450, 600, 900, 1200, 1800]
    assert out["clock"] == ["8:00 am", "5:30 pm", "12:00 am"]


def test_stage_timeline_marks_truck_departures_from_the_run():
    out = _run_stage_js("""
      const run = {clock0: 420, trucks: [{carrier: 'DHL', departs: 180}, {id: 'T2', departs: 9999}, {carrier: 'UPS', departs: 500}]};
      console.log(JSON.stringify(OS.timelineOf(run, 570)));
    """)
    assert out["clock0"] == 420 and out["end"] == 570
    assert [t["at"] for t in out["trucks"]] == [180, 500], "a departure after the day ends is not marked"
    assert out["trucks"][0]["label"] == "DHL 10:00 am"


def test_stage_speed_slider_has_plain_words_and_follows_scripted_speeds():
    out = _run_stage_js("""
      const labels = [1, 2, 30, 60, 300, 1800].map(OS.speedLabel);
      const idx = [1, 400, 1800, 5000, 0].map(OS.speedIndex);
      const f = fakeHost(); const s = fakeStage();
      OS.bar(f.host, s.st, {});
      s.ready();
      const sl = f.els['[data-bar="speed"]'];
      const start = {value: sl.value, text: sl.attrs['aria-valuetext'], label: f.els['[data-bar="speedlabel"]'].textContent};
      s.st.setSpeed(400); s.fire('speed', 400);
      const scripted = {value: sl.value, text: sl.attrs['aria-valuetext'], label: f.els['[data-bar="speedlabel"]'].textContent};
      f.slide(1800);
      const dragged = {value: sl.value, text: sl.attrs['aria-valuetext'], speed: s.st.speed()};
      console.log(JSON.stringify({labels, idx, start, scripted, dragged}));
    """)
    assert out["labels"] == ["x1 · real time", "x2 · 1 minute in 30 s", "x30 · 1 minute in 2 s", "x60 · 1 hour in 60 s",
                             "x300 · 1 hour in 12 s", "x1800 · 1 hour in 2 s"]
    assert out["idx"] == [0, 15, 19, 19, 0], "the nearest stop on the log scale, never outside x1 to x1800"
    assert out["start"] == {"value": "8", "text": "x30 · 1 minute in 2 s", "label": "x30 · 1 minute in 2 s"}
    # a script's x400 sits the knob on the nearest stop (x450) and the label still tells the real speed
    assert out["scripted"]["value"] == "15" and out["scripted"]["text"] == "x400 · 1 hour in 9 s"
    assert out["dragged"] == {"value": "19", "text": "x1800 · 1 hour in 2 s", "speed": 1800}


def test_screens_two_and_four_use_the_one_stage_bar():
    owner = (OWNER / "owner.js").read_text(encoding="utf-8")
    results = (OWNER / "owner_results.js").read_text(encoding="utf-8")
    stage = (OWNER / "stage.js").read_text(encoding="utf-8")
    assert "mountBar(barHost" in owner and 'id="owner-bar-host"' in owner
    assert "mountBar(barEl" in results and "owner-new-bar" in results
    # the old pause / x30 / x1800 / x3600 buttons are gone
    assert 'id="owner-play">Pause' not in owner and 'data-speed="3600"' not in owner
    assert "new-pause" not in results and "data-newspeed" not in results
    for marker in ("Loading…", "pointerdown", "pointermove", "SPEEDS = [1, 2, 3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 450, 600, 900, 1200, 1800]",
                   "Skip to end of day", "owner-bar-truck", "owner-bar-tick"):
        assert marker in stage, marker
    # the bar only uses the stage's own controller calls
    for call in ("ctl.seek(", "ctl.play(", "ctl.pause("):
        assert call in stage, call


# --- FLOW1: the confirmation card, step 2 as the original view, Make it better ---------------------
_FLOW1_JS = """
vm2.runInNewContext(fs.readFileSync(%s, 'utf8'), win);
const hooks = {};
const fake = (key) => ({disabled: false, getAttribute: () => null, setAttribute() {}, focus() {}, scrollIntoView() {},
  addEventListener: (ev, fn) => { hooks[key] = fn; }});
const HOOKED = ['#owner-confirm-yes', '#owner-confirm-no', '#owner-build', '#owner-simulate', '#owner-try-again',
  '#owner-to-step1', '#owner-better-go'];
screenEl.querySelector = (s) => (HOOKED.indexOf(s) >= 0 ? fake(s) : null);
const goalHooks = {};
screenEl.querySelectorAll = (s) => (s === '[data-better-goal]'
  ? ['everything', 'walking', 'labour', 'turnaround', 'cost', 'crew'].map((id) => ({getAttribute: () => id,
      addEventListener: (ev, fn) => { goalHooks[id] = fn; }})) : []);
const ITEM = (i, s, by) => ({item: i, status: s, by: by, group: i});
const cfgFloor = (aisles) => { const c = clone(cfg0); c.layout.n_aisles = aisles; c.orders = {per_day: 68}; return c; };
const editorSave = (aisles) => ({config: cfgFloor(aisles), method: 'floor editor',
  checklist: [ITEM('floor', 'done', 'floor editor'), ITEM('orders', 'todo', ''), ITEM('calibration', 'todo', '')]});
const stopwatchSave = () => ({config: clone(F.state().config), method: 'template',
  stopwatch: {measured_s_per_pick: 30, n_picks: 20, units_per_line: 2, shelf_s_per_line: 25},
  checklist: [ITEM('floor', 'todo', ''), ITEM('orders', 'todo', ''), ITEM('calibration', 'done', 'template')]});
const jobFetch = (result) => async (url, opt) => {
  if (opt && opt.method === 'POST') return {ok: true, status: 200, json: async () => ({job: 'j'})};
  return {ok: true, status: 200, json: async () => ({status: 'done', result: result})};
};
const ownBundle = (extra) => Object.assign(clone(bundle0), {schema: 1}, extra || {});
const storyFetch = async (url, opt) => {
  if (String(url).indexOf('/api/v4/stories/') >= 0) return {ok: true, status: 200, json: async () => Object.assign(clone(bundle0), {story_id: 'own-x'})};
  if (opt && opt.method === 'POST') return {ok: true, status: 200, json: async () => ({job: 'j'})};
  return {ok: true, status: 200, json: async () => ({status: 'done', result: {story_id: 'own-x'}})};
};
"""


def _flow1(script):
    return _flow(_FLOW1_JS % json.dumps(str(OWNER / "owner_results.js")) + script)


def test_the_card_asks_is_this_your_floor_after_a_floor_is_saved():
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        const before = page();
        F.update(editorSave(14));
        const card = screenEl.innerHTML;
        hooks['#owner-confirm-no']();
        const closed = screenEl.innerHTML;
        F.update(stopwatchSave());
        const afterWatch = screenEl.innerHTML;
        F.update(editorSave(16));
        const again = screenEl.innerHTML;
        hooks['#owner-confirm-no']();
        F.update(editorSave(16));
        const sameAgain = screenEl.innerHTML;
        console.log(JSON.stringify({before, card, closed, afterWatch, again, sameAgain, hasNo: !!hooks['#owner-confirm-yes']}));
      })();
    """)
    assert 'id="owner-confirm-card"' not in out["before"]
    card = out["card"]
    assert card.index('id="owner-confirm-card"') < card.index("About 20-50 minutes")  # the card is at the top of step 1
    for words in ("What we will assume", "Simulate a day on it", "Keep editing", "Your floor is saved",
                  "a standard day of about 68 orders", "Load your order file for your real days",
                  'id="owner-confirm-summary" role="status"', 'tabindex="-1"'):
        assert words in card, words
    assert ">standard<" in card and "template" not in card.lower()
    assert 'id="owner-confirm-card"' not in out["closed"]  # Not yet closes the card; the door stays open
    assert 'id="owner-door-host"' in out["closed"]
    assert 'id="owner-confirm-card"' not in out["afterWatch"]  # a stopwatch save is not a new floor
    assert 'id="owner-confirm-card"' in out["again"]  # a changed floor asks again
    # the same answers sent again (nothing changed) do not bring the card back: the editor's Use this floor
    # simulates by itself, and a door that repeats unchanged answers is not a new floor
    assert 'id="owner-confirm-card"' not in out["sameAgain"]


def test_yes_starts_the_simulation_and_goes_to_step_two_at_once():
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        F.update(editorSave(14));
        let fetched = null;
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') { fetched = JSON.parse(opt.body); return {ok: true, status: 200, json: async () => ({job: 'j'})}; }
          return {ok: true, status: 200, json: async () => ({status: 'done', result: ownBundle()})};
        };
        const p = hooks['#owner-confirm-yes']();
        const atOnce = {hash: win.location.hash, html: page(), status: F.status().screen};
        await p;
        console.log(JSON.stringify({atOnce, aisles: fetched.config.layout.n_aisles, hash: win.location.hash, html: page()}));
      })();
    """)
    assert "screen=2" in out["atOnce"]["hash"] and out["atOnce"]["status"] == 2
    assert "Simulating a day on your floor" in out["atOnce"]["html"]
    assert 'id="owner-wait-bar"' in out["atOnce"]["html"] and 'role="status"' in out["atOnce"]["html"]
    assert "Make it better" not in out["atOnce"]["html"]
    assert out["aisles"] == 14
    assert "Simulating a day on your floor" not in out["html"] and "Watch your day" in out["html"]


def test_the_build_button_needs_the_floor_only_and_says_the_standard_day():
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        const none = screenEl.innerHTML;
        F.update({config: cfgFloor(12), method: 'floor editor', hold_confirm: true,
          checklist: [ITEM('floor', 'done', 'floor editor'), ITEM('orders', 'todo', '')]});
        const floorOnly = screenEl.innerHTML;
        F.update({checklist: [ITEM('orders', 'done', 'order file')]});
        const withOrders = screenEl.innerHTML;
        console.log(JSON.stringify({none, floorOnly, withOrders}));
      })();
    """)
    # no floor yet: the button is a live "Set up my floor" (the door opens on a standard floor), not a dead Simulate
    assert 'id="owner-setup-floor"' in out["none"] and ">Set up my floor<" in out["none"]
    assert ">Use a photo or sketch instead<" in out["none"] and 'id="owner-build"' not in out["none"]
    assert "Tell us your floor first." not in out["none"] and "your orders" not in out["none"]
    assert 'id="owner-build">Simulate my floor<' in out["floorOnly"]
    assert "No order file yet: we will use a standard day of about 68 orders." in out["floorOnly"]
    assert 'id="owner-confirm-card"' not in out["floorOnly"]  # the photo door holds the card
    assert 'id="owner-build">Simulate my floor<' in out["withOrders"]
    assert "No order file yet" not in out["withOrders"]


def test_an_editor_floor_stays_done_after_a_stopwatch_save():
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        F.update(editorSave(14));
        F.update(stopwatchSave());
        const rows = {};
        F.state().checklist.forEach((c) => { rows[c.item] = c.status + ' ' + c.by; });
        console.log(JSON.stringify({rows, html: screenEl.innerHTML}));
      })();
    """)
    assert out["rows"]["floor"] == "done floor editor"
    assert out["rows"]["calibration"] == "done template"
    assert re.search(r'data-check-group="floor">Floor[^<]*done[^<]*floor editor</button>', out["html"])  # the checklist says "done, floor editor"
    assert 'id="owner-build">Simulate my floor<' in out["html"]
    assert "Tell us your floor" not in out["html"]


def test_the_photo_door_reaches_the_card_only_after_that_is_my_floor():
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        const body = Object.assign(editorSave(14), {method: 'photo', hold_confirm: true});
        F.update(body);
        const read = screenEl.innerHTML;
        F.update(Object.assign(editorSave(14), {hold_confirm: true}));
        F.confirmFloor();
        console.log(JSON.stringify({read, confirmed: screenEl.innerHTML}));
      })();
    """)
    assert 'id="owner-confirm-card"' not in out["read"]
    assert 'id="owner-confirm-card"' in out["confirmed"]  # the card still exists for doors with no drawing
    doors = (OWNER / "doors.js").read_text(encoding="utf-8")
    # the photo door shows the reading in its editor: no "is this right?" rows and no That's my floor; the editor's
    # Use this floor saves and simulates
    assert "hold_confirm: true" in doors and "ctx.confirmFloor()" not in doors
    assert "That's my floor" not in doors and "data-circle-answer" not in doors and "door-photo-next" in doors


def test_step_two_shows_the_day_first_then_make_it_better_then_the_current_way():
    out = _flow1("""
      (async () => {
        await boot();
        F.go(2);
        console.log(JSON.stringify({html: screenEl.innerHTML, steps: root.innerHTML}));
      })();
    """)
    html = out["html"]
    order = [html.index(w) for w in ("Watch your day", "Make it better", 'id="owner-current-card"',
                                     'id="owner-model-card"', "Look at the day another way")]
    assert order == sorted(order), order
    assert "Want to make it better? Pick what to improve:" in html
    assert 'id="owner-better-prompt" role="status"></p>' in html  # empty until the day ends
    assert "2 Your floor today" in out["steps"] and "Your current way</button>" not in out["steps"]
    js = (OWNER / "owner.js").read_text(encoding="utf-8")
    assert js.count("Want to make it better? Pick what to improve \\u2193") == 1
    assert "S.dayEnded = true;\n        showDayEndPrompt();" in js.replace("\r\n", "\n")


def test_make_it_better_says_what_to_do_first_when_muse_cannot_be_asked():
    out = _flow1("""
      (async () => {
        await boot({calibration: {gate: 'not_checked', lines: [], assumptions: []}});
        F.go(2);
        const notChecked = screenEl.innerHTML;
        const bundle = clone(F.bundle());
        bundle.current_way.lines.forEach((ln) => { ln.confirmed = true; });
        bundle.config.rules.cart.confirmed = true;
        F.state().config.rules.cart.confirmed = true;
        F.adoptBuild(Object.assign(bundle, {calibration: {gate: 'checked', lines: [], assumptions: []}}));
        F.go(2);
        const ready = screenEl.innerHTML;
        await boot();
        F.go(2);
        console.log(JSON.stringify({notChecked, ready}));
      })();
    """)
    nc = out["notChecked"]
    assert "One step before Meta Muse can start:" in nc
    assert "Confirm the 2 lines of how you work today, just below" in nc
    for label in ("Improve the whole process", "Shorter walks", "Fewer labour hours", "Faster turnaround",
                  "Lower cost per order", "Same work with fewer people"):
        assert 'data-better-goal=' in nc and label in nc, label
    assert nc.count("data-better-goal=") == 6
    assert "One step before Meta Muse can start:" not in out["ready"]
    assert "Add one number you know" not in out["ready"]


def test_a_goal_picked_on_step_two_is_chosen_on_step_three():
    out = _flow1("""
      (async () => {
        await boot();
        F.go(2);
        goalHooks['walking']();
        const blocked = {hash: win.location.hash, goal: win.OwnerResults.goal(), html: screenEl.innerHTML};
        // everything is confirmed and the model is checked: the same click goes on to step 3
        const bundle = clone(F.bundle());
        bundle.current_way.lines.forEach((ln) => { ln.confirmed = true; });
        F.adoptBuild(bundle);
        F.go(2);
        goalHooks['turnaround']();
        const ready = {hash: win.location.hash, goal: win.OwnerResults.goal()};
        // step 3 keeps the picked goal even for a story whose own goal is "everything"
        const b3 = Object.assign(clone(bundle0), {diagnosis: {en: 'x'}, goal: {id: 'everything'}, story_id: 'own-new'});
        try { win.OwnerResults.renderScreen3(kid(), {bundle: b3}, b3); } catch (e) { /* the card text is not under test */ }
        console.log(JSON.stringify({blocked, ready, kept: win.OwnerResults.goal(), goals: win.OwnerResults.goals().map((g) => g.id)}));
      })();
    """)
    assert out["blocked"]["goal"] == "walking" and "screen=3" not in out["blocked"]["hash"]
    assert "You picked: Shorter walks." in out["blocked"]["html"]
    assert out["ready"]["goal"] == "turnaround" and "screen=3" in out["ready"]["hash"]
    assert out["kept"] == "turnaround"
    assert out["goals"] == ["everything", "walking", "labour", "turnaround", "cost", "crew"]


def test_step_two_empty_states_and_a_failed_simulation():
    out = _flow1("""
      (async () => {
        win.location.hash = '#owner?story=A&screen=2';
        win.fetch = async () => ({ok: true, status: 200, json: async () => Object.assign(clone(bundle0), {story_id: 'A'})});
        await F.init();
        F.update({config: {}});
        F.go(2);
        const noFloor = screenEl.innerHTML;
        F.update(Object.assign(editorSave(12), {hold_confirm: true}));
        F.go(2);
        const saved = screenEl.innerHTML;
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') return {ok: true, status: 200, json: async () => ({job: 'j'})};
          return {ok: true, status: 200, json: async () => ({status: 'error', error: 'no show day could be simulated'})};
        };
        await hooks['#owner-simulate']();
        const failed = screenEl.innerHTML;
        win.fetch = storyFetch;
        await hooks['#owner-try-again']();
        console.log(JSON.stringify({noFloor, saved, failed, after: screenEl.innerHTML}));
      })();
    """)
    assert "Describe your floor on step 1 first: a photo, Edit your floor or the questions." in out["noFloor"]
    assert "your order file" not in out["noFloor"]
    for words in (">Edit your floor<", ">Use a photo or sketch<", ">Answer the floor questions<"):
        assert words in out["noFloor"], words
    assert ">Go to step 1<" in out["noFloor"] and "We have not built your floor yet" not in out["noFloor"]
    assert "Your floor is saved. Simulate a day on it now." in out["saved"]
    assert "No order file yet: we will use a standard day of about 68 orders." in out["saved"]
    assert 'id="owner-simulate">Simulate my floor<' in out["saved"]
    assert "We could not run a normal day on your floor" in out["failed"] and ">Try again<" in out["failed"]
    assert 'role="alert"' in out["failed"]
    assert "Watch your day" in out["after"] and "Try again" not in out["after"]


def test_new_cards_use_plain_words_and_no_hover_content():
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        F.update(editorSave(14));
        const card = screenEl.innerHTML;
        win.fetch = async () => new Promise(() => {});
        hooks['#owner-confirm-yes']();
        const waiting = screenEl.innerHTML;
        F.go(2);
        console.log(JSON.stringify({card, waiting}));
      })();
    """)
    for html in out.values():
        text = re.sub(r"<[^>]*>", " ", html).lower()
        for word in ("template", "bundle", "job", "calibration"):
            assert not re.search(r"\b%s\b" % word, text), (word, text[:200])
        assert "title=" not in html
    assert ":hover" not in (OWNER / "owner.css").read_text(encoding="utf-8")


def test_an_example_story_opened_after_a_pick_starts_on_its_own_goal():
    out = _flow1("""
      (async () => {
        await boot();
        const R = win.OwnerResults;
        const mk = (sid, gid) => Object.assign(clone(bundle0), {diagnosis: {en: 'x'}, goal: {id: gid}, story_id: sid});
        const b1 = mk('C-labour', 'labour');
        try { R.renderScreen3(kid(), {bundle: b1}, b1); } catch (e) { /* the card text is not under test */ }
        const fresh = R.goal();
        R.setGoal('walking');
        const b2 = mk('D-cost', 'cost');
        try { R.renderScreen3(kid(), {bundle: b2}, b2); } catch (e) { /* the card text is not under test */ }
        console.log(JSON.stringify({fresh, afterPick: R.goal()}));
      })();
    """)
    assert out == {"fresh": "labour", "afterPick": "cost"}


def test_the_card_counts_a_usual_day_crew_and_never_says_template():
    js = (OWNER / "owner.js").read_text(encoding="utf-8")
    assert "if (p && p.only_on) return;" in js
    assert 'c.by === "template" ? "your answers"' in js
    assert 'o.source === "uci_sam"' in js
    assert "S.stage.ctl._freeze = false" in js and 'id="owner-better-why"' in js


def test_the_step_one_button_shows_the_wait_at_once_and_a_failed_rerun_offers_try_again():
    """Simulate my floor on step 1 goes to step 2 at once; a failed new simulation sits on top of the older day."""
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        F.update(Object.assign(editorSave(12), {hold_confirm: true}));
        win.fetch = storyFetch;
        const run = hooks['#owner-build']();
        const waiting = screenEl.innerHTML;
        await run;
        const built = screenEl.innerHTML;
        F.go(1);
        F.update(Object.assign(editorSave(13), {hold_confirm: true}));
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') return {ok: true, status: 200, json: async () => ({job: 'j'})};
          return {ok: true, status: 200, json: async () => ({status: 'error', error: 'no show day could be simulated'})};
        };
        await hooks['#owner-build']();
        const failed = screenEl.innerHTML;
        console.log(JSON.stringify({waiting, built, failed}));
      })();
    """)
    assert "Simulating a day on your floor" in out["waiting"]
    assert "Watch your day" in out["built"]
    failed = out["failed"]
    assert 'id="owner-sim-failed" role="alert"' in failed and ">Try again<" in failed
    assert "We could not run a normal day on your floor" in failed
    assert failed.index("owner-sim-failed") < failed.index("Watch your day"), "the failure is on top, the older day below"


def test_use_this_floor_saves_and_simulates_with_no_second_question():
    """A door that showed the floor (Edit your floor, the editor in the photo door) sends simulate_now: no card,
    step 2 at once with the waiting card, then the day."""
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        win.fetch = storyFetch;
        const run = F.update(Object.assign(editorSave(12), {simulate_now: true}));
        const waiting = screenEl.innerHTML;
        await new Promise((r) => setTimeout(r, 50));
        console.log(JSON.stringify({waiting}));
      })();
    """)
    assert "Simulating a day on your floor" in out["waiting"]
    assert 'id="owner-confirm-card"' not in out["waiting"]


def test_a_floor_from_another_door_clears_the_questions_doors_old_floor_answers():
    """The questions door re-sends the answers it kept; after the editor changes the floor it must not send the old
    floor back with a later stopwatch save."""
    out = _flow1("""
      (async () => {
        await boot();
        F.go(1);
        F.update({config: cfgFloor(12), method: 'template', given: {n_aisles: 12, pack_position: 'left', measured_s: 400},
          checklist: [ITEM('floor', 'done', 'template'), ITEM('calibration', 'done', 'template')]});
        const before = JSON.parse(JSON.stringify(F.state().given));
        F.update(editorSave(13));
        console.log(JSON.stringify({before, after: F.state().given, aisles: F.state().config.layout.n_aisles}));
      })();
    """)
    assert out["before"]["n_aisles"] == 12
    assert "n_aisles" not in out["after"] and "pack_position" not in out["after"], out["after"]
    assert out["after"]["measured_s"] == 400, "answers that are not about the floor are kept"
    assert out["aisles"] == 13
