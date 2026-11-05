"""Static checks for the Compare tab (run CMP1)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "opsr" / "studio" / "static"
OWNER = STATIC / "owner"
ASSETS = ROOT / "opsr" / "replay" / "assets"


def test_compare_files_exist():
    assert (OWNER / "compare.js").exists()
    assert (OWNER / "compare.css").exists()
    assert (ROOT / "scripts" / "check_compare.py").exists()


def test_index_compare_entries():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '<a href="#compare" data-tab="compare">Watch an example</a>' in html
    assert 'id="tab-compare"' in html
    assert 'id="compare-root"' in html
    assert "/owner/compare.css" in html
    present = html.find("/owner/present.js")
    compare = html.find("/owner/compare.js")
    app = html.find("/app.js")
    assert present >= 0 and compare >= 0 and app >= 0
    assert present < compare < app


def test_no_title_attrs():
    for name in ("compare.js", "compare.css"):
        text = (OWNER / name).read_text(encoding="utf-8")
        assert "title=" not in text, name


def test_tabs_wiring():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert '"compare"' in app
    assert "FloorCompare" in app
    assert "onShow" in app


def test_renderer_options():
    js = (ASSETS / "story_floor.js").read_text(encoding="utf-8")
    for marker in ("_noSide", "_allPeople", "ctl.counters", "ctl.endMin"):
        assert marker in js, marker


def test_compare_api():
    js = (OWNER / "compare.js").read_text(encoding="utf-8")
    for marker in ("FloorCompare", "onShow", "#compare",
                   "cmp-play", "cmp-scrub", "cmp-clock", "counters()"):
        assert marker in js, marker


def test_height_option():
    floor = (ASSETS / "story_floor.js").read_text(encoding="utf-8")
    assert "opts.height" in floor
    assert "_height" in floor
    assert "633" not in floor and "493" not in floor
    js = (OWNER / "compare.js").read_text(encoding="utf-8")
    assert "height: hgt" in js
    assert "canvasHeight" in js


def test_found_and_changes_sections():
    js = (OWNER / "compare.js").read_text(encoding="utf-8")
    for marker in ("How Meta Muse found this way", "What Meta Muse changed",
                   "Meta Muse tried ", "foundSentence", "roundCount", "cmp-rounds-details", "n_rounds",
                   "Muse sent no usable ideas for this floor",
                   "cmp-chosen", "cmp-chart"):
        assert marker in js, marker
    # the chart itself moved to muse_live.js: one function draws it for the job, step 4 and Compare
    live = (OWNER / "muse_live.js").read_text(encoding="utf-8")
    assert "best so far" in live and "OwnerLive.blockHtml" in js
    css = (OWNER / "compare.css").read_text(encoding="utf-8")
    assert "cmp-found" in css and "cmp-chosen" in css


def test_floors_first_layout_markers():
    """The floors come first: one claim line, then the floors and the player bar, Details under them."""
    js = (OWNER / "compare.js").read_text(encoding="utf-8")
    for marker in ("claimLineHTML", "cmp-claimbar", "cmp-ticks", "guardTickHTML", "cmp-stage",
                   "<details class=\\\"cmp-details\\\" id=\\\"cmp-details\\\"><summary>Details</summary>",
                   "cmp-controls", "cmp-timeline", "cmp-tl-marks", "cmp-tl-truck", "timelineMarksHTML",
                   "Loading\\u2026", "Skip to end of day", "Follow an order", "Zoom on the order",
                   "Zoom on the dock", "setZoom", "applyZoomBox", "speedBoxHTML", "cmp-speedrange", "wireSpeed"):
        assert marker in js, marker
    # the speed buttons are gone: one slider over OwnerStage's list of stops replaces them
    assert "var SPEEDS" not in js and "data-speed" not in js and "cmp-speed active" not in js
    assert "OwnerStage" in js
    # the claim line is built before the stage, Details after it
    body = js[js.index("function render()"):]
    assert body.index("claimLineHTML()") < body.index("cmp-stage") < body.index("html += subHtml + detailsHtml")
    css = (OWNER / "compare.css").read_text(encoding="utf-8")
    for marker in ("position: sticky", "cmp-claimbar", "cmp-timeline", "cmp-tl-truck", "cmp-details",
                   "cmp-zoomed", "cmp-playbtn", "cmp-speedrange"):
        assert marker in css, marker
    assert ".cmp-speed.active" not in css and ".cmp-speeds button" not in css


def test_play_waits_for_both_floors():
    js = (OWNER / "compare.js").read_text(encoding="utf-8")
    assert "id=\\\"cmp-play\\\" class=\\\"cmp-playbtn\\\" disabled>Loading\\u2026</button>" in js
    assert "finishMount" in js and "S.ready" in js
    # Play restarts the day when it is pressed at the end of the day
    assert "S.t >= S.end - 1e-6) seekTo(0)" in js


def test_pickup_change_is_named_like_the_owner_screens():
    js = (OWNER / "compare.js").read_text(encoding="utf-8")
    owner = (OWNER / "owner_results.js").read_text(encoding="utf-8")
    assert 'pickup: "Truck pickup times"' in js and 'pickup: "Truck pickup times"' in owner
    assert "if (LEVERS[rule]) return LEVERS[rule];" in js


def test_renderer_new_drawing_markers():
    floor = (ASSETS / "story_floor.js").read_text(encoding="utf-8")
    for marker in ("ctl.setZoom", "function zoomWindow", "OpsStory.ZOOM_VIEW_H", "function orderSpot",
                   "function unitWord", "F.dayEnd", "rt.dayEnd", "quantizeRT(rt3, ctl._t, ctl._speed, false)",
                   "more than a tote can draw"):
        assert marker in floor, marker


def test_goal_chips_and_band():
    js = (OWNER / "compare.js").read_text(encoding="utf-8")
    for marker in ("var GOALS", "Improve the whole process", "Shorter walks",
                   "Fewer labour hours", "Faster turnaround", "Lower cost per order",
                   "Same work with fewer people", "Where items live", "Crew size",
                   "goalChipsHTML", "goalBandHTML", "cmp-goalband", "cmp-goal-claim",
                   "Muse may change: ", "Not touched: ", "No worse", "Worse",
                   "Within the allowed margin", "goal_summary", "allIds"):
        assert marker in js, marker
    assert "[A-Z]$/.test" in js
    css = (OWNER / "compare.css").read_text(encoding="utf-8")
    for marker in ("cmp-goal", "cmp-goalband", "cmp-goal-claim", "cmp-guard"):
        assert marker in css, marker
    assert ":hover" not in css


def test_compare_is_light_and_its_legend_is_not_sticky():
    css = (OWNER / "compare.css").read_text(encoding="utf-8")
    assert "background: #121821" not in css and "Verdana" not in css
    assert ".cmp-legend { position: static" in css
    # the key sits above its floor, so the sticky bar never covers it at first view
    assert "#compare-root .cmp-panel > .cmp-legend { order: 1" in css
    assert "position: sticky; bottom: calc(var(--cmp-bar-h" not in css
