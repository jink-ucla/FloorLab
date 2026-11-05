"""Owner shell tests (UI1b)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "opsr" / "studio" / "static"
OWNER = STATIC / "owner"

ORDER = ["/assets/story_floor.js", "/assets/story_scenes.js",
         "/assets/story_views.js", "/owner/stage.js", "/owner/muse_live.js", "/owner/owner.js",
         "/owner/doors.js", "/owner/owner_results.js", "/owner/present.js"]


def test_owner_js_api():
    """OwnerFlow shell API and OwnerStage exist."""
    owner = (OWNER / "owner.js").read_text(encoding="utf-8")
    for marker in ("OwnerFlow", "registerScreen", "registerDoor", "openDoor"):
        assert marker in owner, marker
    stage = (OWNER / "stage.js").read_text(encoding="utf-8")
    assert "OwnerStage" in stage


def test_index_script_order():
    """Index loads owner scripts in the stated order, before app.js."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    pos = [html.find(src) for src in ORDER]
    assert all(p >= 0 for p in pos), pos
    assert pos == sorted(pos)
    app = html.find("/app.js")
    assert app > max(pos)
    assert 'id="owner-root"' in html
    assert 'id="tab-owner"' in html


def test_no_title_attrs():
    """No hover-only title attributes in owner files."""
    for path in OWNER.glob("*.js"):
        text = path.read_text(encoding="utf-8")
        assert "title=" not in text, path.name
    for path in OWNER.glob("*.css"):
        text = path.read_text(encoding="utf-8")
        assert "title=" not in text, path.name


def test_fixture_live_validates():
    """fixture_live.json passes validate_story."""
    from opsr.studio.story_schema import validate_story
    doc = json.loads((OWNER / "fixture_live.json").read_text(encoding="utf-8"))
    assert validate_story(doc) == []


def test_step_two_failed_check_card_follows_the_model_check():
    """The card at the top of step 2 says what the model check says and presses the model card's own first button."""
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "Your numbers do not fit this floor yet" in app
    assert "Your numbers did not fit the model" not in app
    for marker in ("#owner-cal-sentence", "#owner-sw-short", "#owner-model-card .owner-controls button",
                   "does not fit yet", "gate-badge gate-failed"):
        assert marker in app, marker
    # no path of its own: the press is the model card's button, clicked
    assert "inf.press && t.click" in app
