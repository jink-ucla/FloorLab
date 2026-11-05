"""AUD1: the Present left-behind cards use one measure (day_score left_behind)."""
import json
from pathlib import Path

from opsr.lab import story_bundle as sb

ROOT = Path(__file__).resolve().parent.parent
TRACK = ROOT / "opsr" / "studio" / "static" / "owner" / "tracks" / "story.json"


def _flags(cur, new, checked=True, has_new=True):
    return sb._flags_of({}, has_new, "improved", True, True, False, cur, new, checked)


def test_day_left_card_needs_left_behind_above_zero_and_checked():
    assert _flags({"left_behind": 3}, {"left_behind": 1})["late_any"] is True
    # late_orders is a different measure and no longer drives the card
    assert _flags({"left_behind": 0, "late_orders": 9}, {"left_behind": 0})["late_any"] is False
    assert _flags({"left_behind": 3}, {"left_behind": 1}, checked=False)["late_any"] is False
    assert _flags({}, {})["late_any"] is False


def test_new_left_card_only_when_strictly_fewer_and_both_checked():
    assert _flags({"left_behind": 5}, {"left_behind": 2})["fewer_late"] is True
    assert _flags({"left_behind": 5}, {"left_behind": 5})["fewer_late"] is False
    assert _flags({"left_behind": 12}, {"left_behind": 16, "late_orders": 0})["fewer_late"] is False
    assert _flags({"left_behind": 5, "late_orders": 9}, {"left_behind": 7, "late_orders": 1})["fewer_late"] is False
    assert _flags({"left_behind": 5}, {"left_behind": 2}, checked=False)["fewer_late"] is False
    assert _flags({"left_behind": 5}, {}, has_new=False)["fewer_late"] is False
    assert _flags({"left_behind": 5}, {})["fewer_late"] is False


def test_track_wording():
    text = TRACK.read_text(encoding="utf-8")
    assert "One real order" not in text
    assert "test weeks" not in text.lower()
    assert "One order, start to end" in text
    src = (ROOT / "opsr" / "studio" / "static" / "owner" / "present.js").read_text(encoding="utf-8")
    assert "test weeks" not in src.lower()
    json.loads(text)


def test_no_static_string_calls_a_simulated_result_measured():
    base = ROOT / "opsr" / "studio" / "static"
    for rel in ("owner/owner_results.js", "lab.js"):
        txt = (base / rel).read_text(encoding="utf-8")
        assert "was measured for" not in txt and "Measured today" not in txt
