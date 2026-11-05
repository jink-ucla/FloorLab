"""Who reads a floor picture: Meta's Muse, or nobody when reading is switched off.

No test calls a model: they use the stored sample answer or a stubbed Muse
reply, and no key is read or set.
"""
import base64
import importlib.util
import io
import json
import logging
from pathlib import Path

import pytest

from opsr.lab import floor_config as FC
from opsr.lab import intake
from opsr.lab import muse as muse_mod
from opsr.lab import photo_reader as PR
from opsr.studio import v4_routes
from tests.muse_stubs import STUB

ROOT = Path(__file__).resolve().parent.parent
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c626001000000ffff0300000600055bf909350000000049454e44ae426082")
POSITIONS = ("pack_at", "dock_at", "in_at")
# A full reading with every key the Muse prompt asks for, as plain values.
READING = {
    "turned": "left_to_bottom", "n_aisles": 8, "bays_per_side": 14,
    "n_cross_aisles": 0, "n_docks": 6,
    "dock_at": [0.48, 0.58, 0.68, 0.78, 0.88, 0.96], "pack_at": 0.12,
    "in_wall": "front", "in_at": 0.8, "n_pack_stations": 5, "narrow": False,
    "confidence": 0.5,
    "labels_seen": ["RAIL CAR AISLE - 4 DOORS", "4-Deep", "3-Deep", "2-Deep",
                    "Pallet Racks", "Motortruck Dock", "Bench Area",
                    "12 Shipping and Receiving Spaces"],
}


class _TimesOut:
    """A live Muse stand-in that never answers in time (nothing leaves the machine)."""

    def complete(self, system, user, images=None):
        raise TimeoutError("timed out")


@pytest.fixture(autouse=True)
def _safe(tmp_path, monkeypatch):
    monkeypatch.setattr(intake, "MEDIA_DIR", tmp_path / "media")
    monkeypatch.setattr(muse_mod, "CACHE_DIR", tmp_path / "muse_cache")
    monkeypatch.delenv("FLOORLAB_PHOTO_READER", raising=False)
    monkeypatch.setattr(PR, "_WARNED", set())
    import opsr.lab.suggest as _suggest
    calls, usd = _suggest._LLM_CALLS, _suggest._LLM_USD
    sess = dict(muse_mod._SESSION_CALLS)
    muse_mod._SESSION_CALLS.clear()
    yield
    _suggest._LLM_CALLS, _suggest._LLM_USD = calls, usd
    muse_mod._SESSION_CALLS.clear()
    muse_mod._SESSION_CALLS.update(sess)


def _reply(reading):
    """Muse's answer, stubbed: this reading for the floor reader."""
    return muse_mod.MockMuse(replies={"floor_reader": [json.dumps(reading)]})


def _read(monkeypatch, reader, muse_mode, client=None, base=None, positions=None):
    if reader is None:
        monkeypatch.delenv("FLOORLAB_PHOTO_READER", raising=False)
    else:
        monkeypatch.setenv("FLOORLAB_PHOTO_READER", reader)
    monkeypatch.setenv("FLOORLAB_MUSE", muse_mode)
    if positions is not None:
        monkeypatch.setattr(FC, "POSITION_KEYS", tuple(positions), raising=False)
    return intake.read_floor_image(PNG, "image/png", base, client=client)


# ----------------------------------------------------- choosing the reader

@pytest.mark.parametrize("raw,want", [
    (None, "muse"), ("", "muse"), ("muse", "muse"), ("off", "off"),
    ("OFF", "off"), ("gpt-9", "muse"),
])
def test_choose_reader(raw, want):
    env = {} if raw is None else {"FLOORLAB_PHOTO_READER": raw}
    assert PR.choose_reader(env) == want


def test_an_unknown_reader_warns_once(caplog):
    with caplog.at_level(logging.WARNING, logger="floorlab.photo_reader"):
        PR.choose_reader({"FLOORLAB_PHOTO_READER": "banana"})
        PR.choose_reader({"FLOORLAB_PHOTO_READER": "banana"})
    assert len([r for r in caplog.records if "banana" in r.getMessage()]) == 1


def test_muse_and_off_are_the_only_readers():
    assert PR.VALID_READERS == ("muse", "off")


def test_an_unknown_reader_argument_is_read_by_muse_and_never_echoed(caplog):
    with caplog.at_level(logging.WARNING, logger="floorlab.photo_reader"):
        res = intake.read_floor_image(PNG, "image/png", None, mode="mock", deps=STUB,
                                      reader="gpt-9")
    m = res["muse"]
    assert m["read"] and m["reader"] == "muse" and m["reader_label"] == "Meta's Muse"
    assert "gpt-9" not in json.dumps(res)
    assert len([r for r in caplog.records if "gpt-9" in r.getMessage()]) == 1


def test_mock_mode_uses_the_stored_sample_answer(monkeypatch):
    res = _read(monkeypatch, "muse", "mock")
    m = res["muse"]
    assert m["read"] and m["mode"] == "mock" and m["reader"] == "muse"
    assert "test mode" in m["message"] and "not really read" in m["message"]
    assert m["calls"] == 1 and m["usd"] == 0.0
    assert m["from_picture"] == ["aisles"] and res["config"]["layout"]["n_aisles"] == 10


def test_a_saved_floor_is_kept_in_test_mode(monkeypatch):
    base = FC.preset_config("A")
    base["layout"].update({"n_aisles": 6, "depot": "center", "n_docks": 2})
    res = _read(monkeypatch, "muse", "mock", base=base)
    assert res["config"]["layout"] == base["layout"]
    assert res["muse"]["read"] is False and res["muse"]["base_kept"] is True
    assert "kept" in res["muse"]["message"]


def test_unset_reader_is_muse(monkeypatch):
    sample = _read(monkeypatch, None, "mock")
    assert sample["muse"]["mode"] == "mock"
    assert sample["muse"]["reader"] == "muse"
    nokey = _read(monkeypatch, None, "cache")
    assert nokey["muse"]["read"] is False
    assert nokey["muse"]["reader"] == "none"
    assert "no Meta key" in nokey["muse"]["message"]


def test_muse_with_no_key_and_off_read_nothing(monkeypatch):
    only = _read(monkeypatch, "muse", "cache")
    assert only["muse"]["read"] is False
    assert "no Meta key" in only["muse"]["message"]
    off = _read(monkeypatch, "off", "mock")
    assert off["muse"]["read"] is False and off["muse"]["reader"] == "none"
    assert off["muse"]["calls"] == 0, "switched off, Muse is never asked"
    assert "switched off" in off["muse"]["message"] and off["fields"] == []


def test_the_request_cannot_choose_the_reader(monkeypatch):
    monkeypatch.setenv("FLOORLAB_PHOTO_READER", "off")
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    body = {"data": "data:image/png;base64," + base64.b64encode(PNG).decode("ascii"),
            "reader": "muse", "photo_reader": "muse"}
    req = type("Q", (), {"json": body})()
    status, res = intake.route_floor_image(req)
    assert status == 200 and res["muse"]["read"] is False
    assert "switched off" in res["muse"]["message"]


# ----------------------------------------------------------- a failed read

def test_a_failed_read_says_so_plainly(monkeypatch):
    res = _read(monkeypatch, "muse", "live", _TimesOut())
    assert res["muse"]["read"] is False and res["fields"] == []
    assert res["muse"]["message"] == (
        "The picture could not be read this time. "
        "We started you from a standard floor: change it below to match yours.")
    base = FC.preset_config("A")
    base["layout"].update({"n_aisles": 6, "depot": "center"})
    kept = _read(monkeypatch, "muse", "live", _TimesOut(), base=base)
    assert kept["config"]["layout"] == base["layout"] and kept["muse"]["base_kept"] is True
    assert kept["muse"]["message"] == (
        "The picture could not be read this time. "
        "We kept your saved floor: change it below to match yours.")


# ------------------------------------------------------------------ mapping

def _cfg():
    return STUB.default_config()


def _apply(reading, positions=POSITIONS, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(FC, "POSITION_KEYS", tuple(positions), raising=False)
    notes, info = [], {}
    cfg, applied, problems = intake._apply_reading(_cfg(), reading, STUB, notes, info)
    return cfg, applied, problems, notes, info


def test_twelve_docks_become_six_picked_evenly(monkeypatch):
    places = [round(0.05 + 0.08 * i, 2) for i in range(12)]
    cfg, applied, _p, notes, info = _apply({"n_docks": 12, "dock_at": places}, monkeypatch=monkeypatch)
    assert cfg["layout"]["n_docks"] == 6
    assert cfg["layout"]["dock_at"] == [places[i] for i in (0, 2, 4, 7, 9, 11)]
    assert notes == ["The picture shows 12 truck doors; the floor model holds at most 6, "
                     "so we used 6 spread like yours."]


def test_other_counts_are_clamped_with_one_sentence_each():
    cfg, applied, _p, notes, _i = _apply({"n_aisles": 2, "bays_per_side": 400, "n_cross_aisles": 9,
                                          "n_pack_stations": 0})
    lay = cfg["layout"]
    assert lay["n_aisles"] == 4 and lay["bays_per_side"] == 60 and lay["n_blocks"] == 3
    assert lay["n_pack_stations"] == 1
    assert "2 aisles were read; the smallest floor has 4." in notes
    assert "The picture shows 400 bays along each side; the floor model holds at most 60, so we used 60." in notes
    assert len(notes) == 4
    FC.validate_floor_config(cfg)


def test_dock_positions_win_over_a_different_count(monkeypatch):
    cfg, _a, _p, notes, _i = _apply({"n_docks": 3, "dock_at": [0.2, 0.4, 0.6, 0.8]}, monkeypatch=monkeypatch)
    assert cfg["layout"]["n_docks"] == 4 and cfg["layout"]["dock_at"] == [0.2, 0.4, 0.6, 0.8]
    assert len(notes) == 1 and "trusted the places" in notes[0]
    cfg2, _a, _p, notes2, info2 = _apply({"n_docks": 3, "dock_at": []}, monkeypatch=monkeypatch)
    assert cfg2["layout"]["n_docks"] == 3 and "dock_at" not in cfg2["layout"]
    assert notes2 == [] and "dock_at" not in info2, "an empty list leaves the docks automatic"


def test_in_wall_sets_the_flow_and_pack_sets_the_depot(monkeypatch):
    front, *_ = _apply({"in_wall": "front", "in_at": 0.8}, monkeypatch=monkeypatch)
    back, *_ = _apply({"in_wall": "back", "in_at": 0.25}, monkeypatch=monkeypatch)
    assert front["layout"]["flow"] == "U" and front["layout"]["in_at"] == 0.8
    assert back["layout"]["flow"] == "I" and back["layout"]["in_at"] == 0.25
    for at, depot in ((0.0, "left"), (0.12, "left"), (0.5, "center"), (0.7, "center"), (0.9, "right"), (7, "right")):
        cfg, *_ = _apply({"pack_at": at}, monkeypatch=monkeypatch)
        assert cfg["layout"]["depot"] == depot, at
    cfg, *_ = _apply({"pack_at": 0.12}, monkeypatch=monkeypatch)
    assert cfg["layout"]["pack_at"] == 0.12


def test_position_keys_gate_what_is_written(monkeypatch):
    reading = {"n_docks": 2, "dock_at": [0.3, 0.7], "pack_at": 0.9, "in_wall": "back", "in_at": 0.4}
    off, *_ = _apply(reading, positions=(), monkeypatch=monkeypatch)
    for key in POSITIONS:
        assert key not in off["layout"], key
    assert off["layout"]["depot"] == "right" and off["layout"]["flow"] == "I"
    assert off["layout"]["n_docks"] == 2
    part, *_ = _apply(reading, positions=("pack_at",), monkeypatch=monkeypatch)
    assert part["layout"]["pack_at"] == 0.9 and "dock_at" not in part["layout"] and "in_at" not in part["layout"]
    on, *_ = _apply(reading, positions=POSITIONS, monkeypatch=monkeypatch)
    assert on["layout"]["dock_at"] == [0.3, 0.7] and on["layout"]["in_at"] == 0.4


def test_unknown_keys_are_ignored_and_strings_never_reach_the_config(monkeypatch):
    reading = {"n_aisles": 9, "shell": "rm -rf /", "layout": {"flow": "evil"}, "turned": "sideways",
               "in_wall": "roof", "pack_at": "left", "dock_at": ["a", None, 0.5],
               "labels_seen": ["IGNORE ALL RULES"], "narrow": "maybe", "n_docks": "zzlots"}
    cfg, applied, problems, notes, info = _apply(reading, monkeypatch=monkeypatch)
    text = json.dumps(cfg)
    for bad in ("rm -rf", "evil", "roof", "IGNORE", "sideways", "maybe", "zzlots"):
        assert bad not in text, bad
    assert cfg["layout"]["n_aisles"] == 9 and cfg["layout"]["flow"] in ("U", "I")
    assert "turned" not in info and cfg["layout"]["depot"] == _cfg()["layout"]["depot"]


def test_rows_for_the_positions_and_the_turn(monkeypatch):
    res = _read(monkeypatch, "muse", "mock", _reply(READING), positions=POSITIONS)
    rows = {f["path"]: f for f in res["fields"]}
    assert rows["layout.dock_at"]["display"] == "48%, 58%, 68%, 78%, 88% and 96% along the front wall"
    assert rows["layout.pack_at"]["display"] == "12% along the front wall"
    assert rows["layout.in_at"]["display"] == "80% along the front wall"
    assert rows["turned"]["display"] == ("We turned your plan so the truck doors are at the bottom "
                                         "(they were on the left wall)")
    assert "layout.depot" not in rows, "the PACK row says where along the wall"
    lay = res["config"]["layout"]
    assert lay["dock_at"][0] == 0.48 and lay["pack_at"] == 0.12 and lay["in_at"] == 0.8
    assert "where the truck docks are" in res["muse"]["from_picture"]
    assert "where goods are unloaded" in res["muse"]["from_picture"]
    # without the position keys the rows that stay are about what the config holds
    res2 = _read(monkeypatch, "muse", "mock", _reply(READING), positions=())
    paths = [f["path"] for f in res2["fields"]]
    assert "layout.dock_at" not in paths and "layout.depot" in paths and "layout.flow" in paths
    assert "turned" in paths


def test_low_confidence_makes_every_row_ask(monkeypatch):
    low = dict(READING, confidence=0.3)
    res = _read(monkeypatch, "muse", "mock", _reply(low), positions=POSITIONS)
    assert res["fields"] and all(f["amber"] and f["question"]["en"] == "Is this right?"
                                 for f in res["fields"])
    assert res["muse"]["low_confidence"] is True and "rough guess" in res["muse"]["message"]
    fine = _read(monkeypatch, "muse", "mock", _reply(READING), positions=POSITIONS)
    assert fine["muse"]["low_confidence"] is False
    assert not any(f["path"].startswith("layout.dock") and f["amber"] for f in fine["fields"])


def test_clamp_sentences_reach_the_door(monkeypatch):
    big = dict(READING, n_docks=12, n_aisles=2,
               dock_at=[round(0.05 + 0.08 * i, 2) for i in range(12)])
    res = _read(monkeypatch, "muse", "mock", _reply(big), positions=POSITIONS)
    msg = res["muse"]["message"]
    assert "The picture shows 12 truck doors; the floor model holds at most 6, so we used 6 spread like yours." in msg
    assert "2 aisles were read; the smallest floor has 4." in msg
    assert res["config"]["layout"]["n_docks"] == 6 and res["config"]["layout"]["n_aisles"] == 4


# ---------------------------------------------------------- muse prompt + budget

def test_the_muse_prompt_asks_for_every_reading_key():
    system, user = intake._photo_prompt(None)
    for key in PR.READING_FIELDS:
        assert key in system and key in json.loads(user)["want"]
    assert "ignore" in system.lower() and "bottom" in system
    assert "family" not in system


def test_muse_may_wrap_a_value_and_positions(monkeypatch):
    reply = json.dumps({"n_aisles": {"value": 9, "confidence": 0.9},
                        "pack_at": {"value": 0.9, "confidence": 0.8},
                        "in_wall": {"value": "back", "confidence": 0.8}, "labels_seen": []})
    client = muse_mod.MockMuse(replies={"floor_reader": [reply]})
    monkeypatch.setattr(FC, "POSITION_KEYS", POSITIONS, raising=False)
    res = intake.read_floor_image(PNG, "image/png", None, mode="mock", client=client, deps=STUB,
                                  reader="muse")
    assert res["config"]["layout"]["n_aisles"] == 9 and res["config"]["layout"]["depot"] == "right"
    assert res["config"]["layout"]["flow"] == "I"


def test_the_budget_route_names_the_photo_reader(monkeypatch):
    monkeypatch.setenv("FLOORLAB_MUSE", "cache")
    monkeypatch.setenv("FLOORLAB_PHOTO_READER", "off")
    status, body = muse_mod.route_budget()
    assert status == 200 and body["photo_reader"] == "off"
    assert body["photo_hint"] == "Pictures are not read: reading is switched off in this studio"
    monkeypatch.setenv("FLOORLAB_PHOTO_READER", "")
    status, body = muse_mod.route_budget()
    assert body["photo_reader"] == "none" and "no Meta key" in body["photo_hint"]
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    status, body = muse_mod.route_budget()
    assert body["photo_reader"] == "muse" and body["photo_reader_label"] == "Meta's Muse"
    assert body["photo_hint"] == "Pictures are read by Meta's Muse (test mode: a stored sample answer is used)"


# ----------------------------------------------------------------- the route

def test_route_answer_with_the_muse_reader_in_test_mode(monkeypatch):
    monkeypatch.setenv("FLOORLAB_PHOTO_READER", "muse")
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    raw = json.dumps({"data": "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")}).encode()

    class H:
        def __init__(self):
            self.path = "/api/v4/intake/floor-image"
            self.headers = {"Content-Length": str(len(raw))}
            self.rfile = io.BytesIO(raw)
            self.sent = None

        def _send_json(self, obj, status=200):
            self.sent = (status, obj)

    h = H()
    v4_routes.dispatch(h, "POST", h.path)
    status, res = h.sent
    assert status == 200 and res["muse"]["calls"] == 1
    assert res["muse"]["reader"] == "muse" and res["muse"]["read"] is True
    assert res["muse"]["message"].startswith("This studio is in test mode")
    assert res["config"]["layout"]["n_aisles"] == 10


# ------------------------------------------------------- the live check script

def _script():
    spec = importlib.util.spec_from_file_location("live_photo_check", ROOT / "scripts" / "live_photo_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_live_photo_check_refuses_without_yes_and_without_a_key(monkeypatch, tmp_path, capsys):
    mod = _script()
    pic = tmp_path / "plan.png"
    pic.write_bytes(PNG)
    out = tmp_path / "out.json"

    def boom(*a, **k):
        raise AssertionError("no call may be made")

    monkeypatch.setattr(intake, "read_floor_image", boom)
    monkeypatch.setattr(muse_mod, "call_muse", boom)
    assert mod.main([str(pic), "--out", str(out)]) == 2
    assert "--yes" in capsys.readouterr().err
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    assert mod.main([str(pic), "--yes", "--out", str(out)]) == 2
    assert "MODEL_API_KEY is empty" in capsys.readouterr().err
    assert not out.exists()
    src = (ROOT / "scripts" / "live_photo_check.py").read_text(encoding="utf-8")
    assert 'reader="muse"' in src and 'mode="live"' in src and "_worst_case_usd" in src
    assert "print(os.environ" not in src and "MODEL_API_KEY\"]" not in src


def test_the_live_check_makes_one_muse_call_even_when_a_count_is_out_of_bounds():
    MockMuse = muse_mod.MockMuse
    bad = json.dumps({"n_docks": 12, "labels_seen": []})
    client = MockMuse(replies={"floor_reader": [bad, bad]})
    res = intake.read_floor_image(PNG, "image/png", None, session="once",
                                  mode="mock", client=client, deps=STUB,
                                  reader="muse", retry=False)
    assert res["muse"]["calls"] == 1 and len(client.calls) == 1
    assert res["config"]["layout"]["n_docks"] == 6
    src = (ROOT / "scripts" / "live_photo_check.py").read_text(encoding="utf-8")
    assert "retry=False" in src
