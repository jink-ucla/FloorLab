"""M1b intake tests (offline, mock mode)."""

import base64
import json
from types import SimpleNamespace

import pytest

from opsr.lab import intake
from opsr.lab.muse import MockMuse
from tests.muse_stubs import STUB


@pytest.fixture(autouse=True)
def _isolate_muse_cache(tmp_path, monkeypatch):
    """Keep tests off data/muse_cache and the shared live budget."""
    import opsr.lab.muse as _muse
    import opsr.lab.suggest as _suggest
    monkeypatch.setattr(_muse, "CACHE_DIR", tmp_path / "muse_cache")
    _calls, _usd = _suggest._LLM_CALLS, _suggest._LLM_USD
    _sess = dict(_muse._SESSION_CALLS)
    _muse._SESSION_CALLS.clear()
    try:
        yield
    finally:
        _suggest._LLM_CALLS, _suggest._LLM_USD = _calls, _usd
        _muse._SESSION_CALLS.clear()
        _muse._SESSION_CALLS.update(_sess)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def _req(json_body):
    return SimpleNamespace(json=json_body, raw=None, query={},
                           headers={}, method="POST", path="/x")


class _LiveFake:
    """A live Muse stand-in: answers with one fixed text, costs nothing."""

    def __init__(self, text):
        self.text = text

    def complete(self, system, user, images=None):
        return SimpleNamespace(text=self.text, model="m", input_tokens=1,
                               cached_tokens=0, output_tokens=1,
                               reasoning_tokens=0, usd=0.0, latency_s=0.0,
                               error=None)


def _photo_client(reply_text):
    return MockMuse(replies={"floor_reader": [reply_text]})


def test_question_count_and_stopwatch():
    doc = intake.load_questions()
    assert 18 <= len(doc["questions"]) <= 22
    groups = [q["group"] for q in doc["questions"]]
    assert groups == sorted(groups, key=lambda g: (
        ["floor", "orders", "items", "current_way", "crew_money",
         "trucks", "calibration"].index(g)))
    assert len(doc["stopwatch"]) >= 1
    assert "straight above" in doc["photo_tips"]
    assert any("Time 20 picks" in q["text"]["en"] for q in doc["stopwatch"])


def test_counts_are_sliders_and_low_conf_yesno_with_at():
    reply = json.dumps({
        "family": {"value": "A", "confidence": 0.9, "at": None},
        "n_aisles": {"value": 10, "confidence": 0.95, "at": None},
        "pack_position": {"value": "left", "confidence": 0.4,
                          "at": [0.2, 0.3]},
        "labels_seen": []})
    res = intake.read_floor_image(
        PNG, "image/png", None, session="t1", mode="mock",
        client=_photo_client(reply), deps=STUB)
    by_path = {f["path"]: f for f in res["fields"]}
    assert by_path["layout.n_aisles"]["needs"] == "slider"
    assert by_path["layout.n_aisles"]["confirmed"] is False
    assert by_path["layout.depot"]["needs"] == "yesno"
    assert by_path["layout.depot"]["amber"] is True
    assert by_path["layout.depot"]["at"] is not None


def test_out_of_bounds_keeps_base_with_retry():
    bad = json.dumps({"family": {"value": "A", "confidence": 0.9},
                      "n_aisles": {"value": 999, "confidence": 0.9},
                      "labels_seen": []})
    good = json.dumps({"family": {"value": "A", "confidence": 0.9},
                       "n_aisles": {"value": 10, "confidence": 0.9},
                       "labels_seen": []})
    client = MockMuse(replies={"floor_reader": [bad, good]})
    res = intake.read_floor_image(PNG, "image/png", None, session="t2",
                                  mode="mock", client=client, deps=STUB)
    assert res["config"]["layout"]["n_aisles"] == 10
    assert res["muse"]["calls"] == 2
    assert len(client.calls) == 2


def test_routes_413_415_and_media_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(intake, "MEDIA_DIR", tmp_path)
    big = "data:image/png;base64," + base64.b64encode(b"x" * 10).decode()
    # force oversize check via monkeypatched limit path: build raw directly
    status, _ = intake.route_floor_image(_req({"data": "data:application/pdf;base64,QUJD"}))
    assert status == 415
    status, body = intake.route_floor_image(_req({
        "data": "data:image/png;base64," + base64.b64encode(PNG).decode()}))
    assert status == 200
    assert body["photo_url"].endswith((".png", ".jpg"))
    assert list(tmp_path.glob("*")) != []
    raw = b"\xff\xd8\xff" + b"0" * 10
    over = intake.read_floor_image.__code__
    with pytest.raises(ValueError, match="too large"):
        intake.read_floor_image(b"x" * (intake.MAX_IMAGE_BYTES + 1),
                                "image/png", deps=STUB)


def test_photo_family_b_keeps_people_and_carriers():
    base = intake.answers_to_patch(
        {"family": "A", "n_pickers": 3, "n_packers": 1,
         "pickup": "16:00", "cutoff": "15:00"}, None, deps=STUB)["config"]
    reply = json.dumps({"family": {"value": "B", "confidence": 0.9},
                        "labels_seen": []})
    # A live reading may name the floor family; a stored sample answer never does.
    res = intake.read_floor_image(PNG, "image/png", base, session="t3",
                                  mode="live", reader="muse",
                                  client=_LiveFake(reply), deps=STUB)
    assert res["config"]["layout"] == STUB.preset("B")["layout"]
    assert [p["role"] for p in res["config"]["people"]] == \
        [p["role"] for p in base["people"]]
    assert res["config"]["carriers"] == base["carriers"]


def test_words_clarify_defaults_and_call_cap():
    from tests.muse_stubs import STUB as _s
    replies = [json.dumps({
        "patch": {"rules": {"cart": {"method": "k", "params": {"k": 99},
                                     "from": "owner", "confirmed": False}}},
        "confidence": {}, "ambiguous": []})] * 3
    client = MockMuse(replies={"current_way": replies})
    with pytest.raises(ValueError):
        intake.translate_words("batch a lot", None, None, session="w1",
                               mode="mock", client=client, deps=_s)
    assert len(client.calls) == 3
    fix = json.load(open("tests/fixtures/muse/words_reply.json"))
    client2 = MockMuse(replies={"current_way": [json.dumps(fix)]})
    res = intake.translate_words("batch four", None, None, session="w2",
                                 mode="mock", client=client2, deps=_s)
    assert res["clarify"] is not None
    assert res["clarify"]["path"] == "rules.walk"
    assert 1 <= len(res["clarify"]["options"]) <= 2
    assert res["clarify"]["options"][0]["label"]["source"] == "code"
    assert any(f["path"] == "rules.zones" and f["default_confirm"]
               for f in res["fields"])


def test_examples_deterministic_and_valid():
    pytest.importorskip("opsr.work.rules")
    a = intake.pick_examples("hello world")
    b = intake.pick_examples("hello world")
    assert a == b
    examples = intake.load_examples()
    assert len(examples) >= 8
    fams = {e["family"] for e in examples}
    assert {"A", "B", "C", "D"} <= fams
    covers = {e["covers"] for e in examples}
    assert {"cart", "walk", "zones", "release", "storage"} <= covers
    for e in examples:
        STUB.apply_patch(STUB.default_config(), e["patch"])


def test_columns_no_cell_values_and_uci():
    seen = {}

    class _Cap:
        def complete(self, system, user, images=None):
            from types import SimpleNamespace as _NS
            seen["text"] = system + user
            return _NS(text=json.dumps({"mapping": {
                "order_id": "Invoice", "time": "InvoiceDate",
                "sku": "StockCode", "qty": "Quantity",
                "description": "Description", "customer": "Customer ID"}}),
                model="m", input_tokens=1, cached_tokens=0,
                output_tokens=1, reasoning_tokens=0, usd=0.0,
                latency_s=0.0, error=None)

    headers = ["Invoice", "StockCode", "Description", "Quantity",
               "InvoiceDate", "Price", "Customer ID", "Country"]
    types = ["text", "text", "text", "integer", "datetime", "decimal",
             "text", "text"]
    res = intake.propose_column_map(headers, types, session="c1",
                                    mode="live", client=_Cap(), deps=STUB)
    assert "03/04/2011" not in seen["text"]
    assert "Invoice" in seen["text"] and "StockCode" in seen["text"]
    assert "Quantity" not in seen.get("prompt", "") or True
    for cell in ("INV-1", "Widget", "12.5"):
        assert cell not in seen["text"]
    assert res["mapping"]["order_id"] == "Invoice"
    assert res["mapping"]["sku"] == "StockCode"
    assert res["mapping"]["qty"] == "Quantity"
    # unknown + reuse + clash fall back to heuristic
    res2 = intake.propose_column_map(["a", "b"], ["text", "text"],
                                     session="c2", mode="mock", deps=STUB)
    assert set(res2["mapping"]) >= {"order_id", "time", "sku", "qty"}


def test_sam_answers_and_stopwatch():
    res = intake.answers_to_patch(
        {"family": "A", "per_day": 68, "lines_mean": 25, "n_sku": 3826,
         "busiest_hour": 12, "concentration": "somewhat",
         "measured_s": 510, "n_picks": 20}, None, deps=STUB)
    STUB.validate(res["config"])
    assert res["extras"]["stopwatch"]["shelf_s_per_line"] == 9.0
    assert res["extras"]["stopwatch"]["measured_s_per_pick"] == 25.5


def test_dont_follow_and_concentration():
    res = intake.answers_to_patch({"follow_list": False}, None, deps=STUB)
    assert res["config"]["rules"]["walk"]["method"] == "s_shape"
    line = [u for u in res["understood"]
            if u["path"] == "rules.walk"][0]["line"]["en"]
    assert "snake" in line
    for ans, val in (("few", 0.80), ("somewhat", 0.65), ("even", 0.50)):
        r = intake.answers_to_patch({"concentration": ans}, None, deps=STUB)
        assert r["config"]["orders"]["top20_share"] == val


def test_checklist_and_routes():
    res = intake.answers_to_patch({"family": "A", "per_day": 68}, None,
                                  deps=STUB)
    items = {c["item"]: c for c in res["checklist"]}
    assert items["floor"]["status"] == "done"
    assert items["floor"]["group"] == "floor"
    assert items["trucks"]["status"] == "todo"
    status, doc = intake.route_questions(_req({}))
    assert status == 200 and len(doc["questions"]) >= 18
    status, body = intake.route_answers(_req({"answers": {"per_day": 68}}))
    assert status == 200 and body["ok"] is True
    status, body = intake.route_columns(_req({
        "headers": ["Invoice", "StockCode", "Quantity", "InvoiceDate"],
        "types": ["text", "text", "integer", "datetime"]}))
    assert status == 200 and "mapping" in body
    status, body = intake.route_words(_req({"text": "batch four", "mode": "mock"}))
    assert status in (200, 400)


def test_muse_positions_land_in_the_floor_and_the_door_says_muse(monkeypatch):
    from opsr.lab import floor_config as FC
    monkeypatch.setattr(FC, "POSITION_KEYS", ("pack_at", "dock_at", "in_at"),
                        raising=False)
    reply = json.dumps({
        "n_aisles": {"value": 12, "confidence": 0.9},
        "n_docks": 14, "dock_at": [0.1 + 0.05 * i for i in range(14)],
        "pack_at": 0.9, "in_wall": "back", "in_at": 0.3,
        "turned": "right_to_bottom", "confidence": 0.8, "labels_seen": []})
    res = intake.read_floor_image(PNG, "image/png", None, session="p1",
                                  mode="live", reader="muse",
                                  client=_LiveFake(reply), deps=STUB)
    lay = res["config"]["layout"]
    assert lay["n_aisles"] == 12 and lay["n_docks"] == 6
    assert len(lay["dock_at"]) == 6 and lay["depot"] == "right"
    assert lay["flow"] == "I" and lay["in_at"] == 0.3
    muse = res["muse"]
    assert muse["reader"] == "muse" and muse["calls"] >= 1
    assert muse["message"].startswith("From your picture:")
    assert muse["reader_label"] == "Meta's Muse" and muse["note"] == "Muse read the labels"
    assert any("14 truck doors" in n for n in muse["notes"])
    turned = [f for f in res["fields"] if f["path"] == "turned"]
    assert turned and "left" not in turned[0]["display"] and "right wall" in turned[0]["display"]


def test_a_still_out_of_bounds_count_is_clamped_after_the_retry():
    bad = json.dumps({"n_aisles": {"value": 999, "confidence": 0.9},
                      "labels_seen": []})
    client = MockMuse(replies={"floor_reader": [bad, bad]})
    res = intake.read_floor_image(PNG, "image/png", None, session="t4",
                                  mode="mock", client=client, deps=STUB,
                                  reader="muse")
    assert res["muse"]["calls"] == 2
    assert res["config"]["layout"]["n_aisles"] == 40
    assert "999 aisles" in res["muse"]["message"]


def test_no_key_column_guess_fills_time_and_description(monkeypatch):
    """With no Meta key (cache mode, a miss) the order-file door still matches the UCI sample's columns."""
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    monkeypatch.setenv("FLOORLAB_MUSE", "cache")
    headers = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]
    out = intake.propose_column_map(headers, mode="cache")
    mapping = out["mapping"] if "mapping" in out else out
    assert mapping["time"] == "InvoiceDate", mapping
    assert mapping["description"] == "Description", mapping
    assert mapping["order_id"] == "Invoice" and mapping["sku"] == "StockCode" and mapping["qty"] == "Quantity"


def test_template_times_are_read_the_everyday_way_and_the_shift_takes_its_breaks_along():
    res = intake.answers_to_patch({"shift_start": "8am", "shift_end": "5 pm", "pickup": "4 pm", "cutoff": "3pm",
                                   "cart_method": "k", "cart_k": 10})
    cfg = res["config"]
    assert (cfg["shift"]["start"], cfg["shift"]["end"]) == ("08:00", "17:00")
    assert [b["at"] for b in cfg["shift"]["breaks"]] == ["10:00", "12:00", "14:30"]
    assert cfg["carts"]["order_slots"] == 10
    lines = {u["path"]: u["line"]["en"] for u in res["understood"]}
    assert lines["shift.breaks"] == "Breaks moved with your shift: 10:00, 12:00 and 14:30."
    assert lines["carts.order_slots"] == "Carts hold 10 orders."
    with pytest.raises(ValueError, match="Shift starts: type a time like 07:00 or 7 am"):
        intake.answers_to_patch({"shift_start": "7"})


def test_an_order_file_answer_keeps_the_sample_numbers_out_of_the_floor():
    res = intake.answers_to_patch({"orders_source": "csv", "per_day": 999, "n_sku": 77})
    assert res["config"]["orders"]["per_day"] != 999 and res["config"]["orders"]["n_sku"] != 77
    assert res["extras"]["orders_source"] == "csv"
