"""OWN1: owner flow defaults to a real story; derived checklist; idea-count rule."""

import copy
import json
from pathlib import Path

from opsr.studio.story_schema import validate_story

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"


def _js():
    return (OWNER / "owner.js").read_text(encoding="utf-8")


def test_default_story_is_a():
    assert 'storyId: "A"' in _js()


def test_fallback_order():
    js = _js()
    a = js.index("await loadBundle(S.storyId)")
    idx = js.index("/api/v4/stories/index", a)
    fx = js.index('loadBundle("fixture")', idx)
    assert a < idx < fx


def test_derived_checklist_rules_exist():
    js = _js()
    for needle in ("derivedChecklist", "b.runs.current", "cfg.people", "wage_per_h",
                   "config.carriers".replace("config.", "cfg."), "partly_checked",
                   "from the story", '"failed"'):
        assert needle in js, needle


def test_eleven_ideas_validate_at_improved():
    doc = json.loads((OWNER / "fixture_story.json").read_text(encoding="utf-8"))
    doc = copy.deepcopy(doc)
    doc["funnel"]["ideas"].pop()
    assert len(doc["funnel"]["ideas"]) == 11
    assert validate_story(doc) == []
    doc["funnel"]["ideas"] = doc["funnel"]["ideas"] * 2
    assert any("at most 12" in e for e in validate_story(doc))


# --- FLOW1: the first look -----------------------------------------------------------------
def test_step_two_is_the_original_view_with_its_words():
    js = _js()
    assert '"2 Your floor today"' in js and "2 Your current way" not in js
    for words in ("Your floor is saved", "What we will assume", "Simulate a day on it",
                  "Keep editing", "Simulating a day on your floor",
                  "Your floor is saved. Simulate a day on it now.",
                  "Describe your floor on step 1 first: a photo, Edit your floor or the questions.",
                  "Want to make it better? Pick what to improve:", "Go to step 1", "Try again"):
        assert words in js, words
    assert "We have not built your floor yet" not in js
    # the day plays first, then Make it better, then the existing cards
    order = [js.index(w) for w in ("owner-watch-card", "betterCardHtml();", "owner-current-card",
                                   "owner-model-card", "owner-views-card")]
    body = js[js.index("function renderScreen2"):]
    order = [body.index(w) for w in ("owner-watch-card", "betterCardHtml();", 'id="owner-current-card"',
                                     'id="owner-model-card"', "owner-views-card")]
    assert order == sorted(order)


def test_the_build_button_needs_only_the_floor():
    js = _js()
    assert 'var ready = ownDone("floor");' in js
    assert 'ownDone("floor") && ownDone("orders")' not in js
    assert 'build: "Simulate my floor"' in js
    # no floor: a live "Set up my floor"; a built floor: "See your day"; the Simulate button keeps its id for the rest
    assert '"Set up my floor"' in js and "Tell us your floor first." not in js and "your orders first" not in js
    assert "No order file yet: we will use " in js and "a standard day of " in js
    assert '"See your day"' in js and "Change an answer to simulate again." in js
    assert "Your floor is built. Change an answer to build again." not in js
    assert "Your changes are not in the model yet." in js


def test_make_it_better_gating_words_and_goal_hook():
    js = _js()
    assert ("Add one number you know (a stopwatch time for one pick, "
            "or how many orders you finish a day)") in js
    assert '"Confirm the " + open' in js and "of how you work today, just below" in js
    assert 'fixDoor("questions", "calibration", { focus: "capacity_value", after: "check" })' in js
    assert 'fixDoor("questions", "stopwatch", { focus: "measured_s", after: "check" })' in js
    assert "owner-current-card" in js
    results = (OWNER / "owner_results.js").read_text(encoding="utf-8")
    assert "setGoal: presetGoal" in results and "G.pinned = true" in results
    assert "if (G.pinned && /^own-/.test(String(sid)))" in results
    # the six goals the buttons list are the card's own table
    assert results.count('{ id: "') >= 6 and "goals: goalList" in results


def test_the_editor_tags_its_floor_row():
    editor = (OWNER / "layout_editor.js").read_text(encoding="utf-8")
    assert 'by: "floor editor"' in editor and 'method: "floor editor"' in editor
