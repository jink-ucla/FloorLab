"""Presentation track tests (UI4)."""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"

from opsr.studio.track_schema import resolve_track, validate_track


def _track():
    return json.loads((OWNER / "tracks" / "story.json").read_text(encoding="utf-8"))


def _live():
    return json.loads((OWNER / "fixture_live.json").read_text(encoding="utf-8"))


def test_track_validates():
    assert validate_track(_track()) == []


def test_resolve_fixture_live():
    track, bundle = _track(), _live()
    res = resolve_track(track, bundle)
    assert res["total_s"] <= 240
    beats = {i["id"]: i for i in res["items"] if i["kind"] == "beat"}
    # intake panel beat uses dur 12; follow sim (492-480)*60/30=24 + rest 3.
    assert beats["intake"]["t1"] - beats["intake"]["t0"] == 12
    assert beats["rules"]["t1"] - beats["rules"]["t0"] == 8
    assert beats["follow"]["t1"] - beats["follow"]["t0"] == 27
    assert beats["gocard"]["t1"] - beats["gocard"]["t0"] == 12
    # day beat: 510 min at 1800 = 17 s + 3 s freeze + 6 s rest.
    assert beats["day"]["t1"] - beats["day"]["t0"] == 26
    kinds = {i["id"] for i in res["items"] if i["kind"] == "transition"}
    assert "follow__ff" in kinds  # forward jump rules -> follow
    assert "day__back" in kinds  # backward jump follow -> day
    # when-skips on the fixture: no capacity card, no ranges beat.
    ids = {i["id"] for i in res["items"]}
    assert "c_intake" not in ids
    assert "ranges" not in ids
    assert "c_ranges" not in ids
    assert "stays" not in ids  # verified, so no stays beat
    assert "gocard" in ids


def test_nothing_verified_ends_on_stays():
    track, bundle = _track(), _live()
    bundle = copy.deepcopy(bundle)
    bundle["flags"]["verified"] = False
    bundle["flags"]["improved"] = True
    res = resolve_track(track, bundle)
    beats = [i for i in res["items"] if i["kind"] == "beat"]
    assert beats[-1]["id"] == "stays"
    ids = {i["id"] for i in res["items"]}
    assert "gocard" not in ids
    assert "follow_new" not in ids


def test_every_card_fits_limits():
    from opsr.studio.story_schema import fill_slots

    track, bundle = _track(), _live()
    numbers, site = dict(bundle["numbers"]), bundle["site"]
    numbers.setdefault("orders_by_cutoff", {"value": 60, "text": "60"})
    numbers.setdefault("owner_orders", {"value": 60, "text": "60"})
    for card in track["cards"]:
        value = fill_slots(card["value"]["en"], numbers, site=site)
        caption = fill_slots(card["caption"]["en"], numbers, site=site)
        assert len(value) <= 10, card["id"]
        assert len(caption) <= 28, card["id"]
        assert len(caption.split()) <= 6, card["id"]
        assert float(card.get("dur", 3)) >= 3, card["id"]
        if card.get("range"):
            assert len(fill_slots(card["range"]["en"], numbers, site=site)) <= 32, card["id"]
