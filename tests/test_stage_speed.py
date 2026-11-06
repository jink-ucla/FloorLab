"""One look at every speed, and a speed slider instead of the speed buttons (run SPD1).

Light theme: every speed from x1 to x1800 draws what x300 draws: the same frame (no strip above the floor), the same floor
pixels. The dark theme keeps its three tiers. The owner stage bar and Compare's player bar each carry one labelled slider
(a native range over the stops x1 to x1800) that works with the keyboard and the pointer and changes the speed live.

The browser checks (Playwright, Edge or Playwright's Chromium; skipped when no browser is available) use the studio on a
free port, with no Meta key (tests/conftest.py clears the model settings).
"""
import json
import re
import socket
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "opsr" / "studio" / "static"
OWNER = STATIC / "owner"
ASSETS = ROOT / "opsr" / "replay" / "assets"
STORY = "A-walking"
STOPS = [1, 2, 3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 450, 600, 900, 1200, 1800]
SPEEDS_UNDER_TEST = [1, 8, 30, 60, 300, 900, 1800]


# ---------------------------------------------------------------- static

def test_one_list_of_stops_from_x1_to_x1800_is_shared():
    stage = (OWNER / "stage.js").read_text(encoding="utf-8")
    assert "var SPEEDS = [%s];" % ", ".join(str(s) for s in STOPS) in stage
    assert "SPEEDS: SPEEDS" in stage and "wireSpeed" in stage and "speedInputHtml" in stage
    compare = (OWNER / "compare.js").read_text(encoding="utf-8")
    # Compare reads the owner stage's list: it has none of its own and no speed buttons
    assert "var SPEEDS" not in compare and "OwnerStage" in compare and "wireSpeed" in compare
    for name in ("stage.js", "compare.js"):
        assert "data-speed" not in (OWNER / name).read_text(encoding="utf-8"), name
    for name in ("owner.css", "compare.css"):
        css = (OWNER / name).read_text(encoding="utf-8")
        assert ".owner-bar-speed," not in css and ".cmp-speed.active" not in css, name
    assert "title=" not in stage.split("function speedInputHtml", 1)[1].split("function barHtml", 1)[0]


# ---------------------------------------------------------------- browser

def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def base():
    from opsr.studio.server import StudioHandler

    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/" % port
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        try:
            br = pw.chromium.launch(channel="msedge", headless=True)
        except Exception:
            try:
                br = pw.chromium.launch(headless=True)
            except Exception as exc:
                pytest.skip("browser unavailable: %s" % exc)
        yield br
        br.close()


# the stages the pages mount are collected, so a test can read the speed the stage really has
CAPTURE = (
    "(() => { let o; Object.defineProperty(window, 'OpsStory', { configurable: true, get() { return o; },"
    " set(v) { o = v; if (v && v.mount && !v.__w) { const m = v.mount; v.__w = 1;"
    " v.mount = function () { const c = m.apply(this, arguments); c.__host = arguments[0]; (window.__ctls = window.__ctls || []).push(c); return c; }; } } }); })()"
)

FRAME_JS = """
async ([sid, cases, speeds]) => {
  const b = await (await fetch('/api/v4/stories/' + sid)).json();
  const out = [];
  for (const c of cases) {
    const rows = [];
    for (const sp of speeds) {
      const host = document.createElement('div');
      host.style.cssText = 'position:absolute;left:0;top:0;width:' + c.w + 'px;background:#fff';
      document.body.appendChild(host);
      const opts = Object.assign({ t: 0, speed: 30, way: 'cur', focus: 'auto', clock: 'auto', dpr: 1, lang: 'en', cssWidth: c.w }, c.opts || {});
      const ctl = OpsStory.mount(host, { cur: b.runs.current, new: b.runs.new, model: b.views || null }, opts);
      const end = ctl.endMin();
      const t = Math.round(end * c.share);
      const d = ctl.renderAt(t, { speed: sp, still: true });
      const F = ctl._lastF, fr = F.S.frame, cv = host.querySelector('canvas');
      const crop = (r) => {
        const tmp = document.createElement('canvas'); tmp.width = r.w; tmp.height = r.h;
        tmp.getContext('2d').drawImage(cv, r.x, r.y, r.w, r.h, 0, 0, r.w, r.h);
        return tmp.toDataURL('image/png');
      };
      rows.push({ speed: sp, tier: d.tier, badge: d.badge, plate: d.plate, hasStrip: !!F._plateR,
        frame: { floor: fr.floorRect, interior: fr.interiorRect, side: fr.sideRect, apron: fr.apronRect, head: fr.head, band: fr.bandRect },
        floorPng: crop(fr.floorRect), texts: d.texts.map(x => ({ s: x.s, x: x.x, y: x.y, w: x.w, h: x.h, tier: x.tier })) });
      ctl.destroy();
      host.remove();
    }
    out.push({ name: c.name, share: c.share, rows: rows });
  }
  return out;
}
"""

SIDELESS = {"side": "none", "people": "all", "freeze": False, "height": 720, "legend": False, "scenes": False}
FRAME_CASES = [
    {"name": "owner step 2", "w": 1080, "opts": {}, "share": 0.45},
    {"name": "owner step 2 late", "w": 1080, "opts": {}, "share": 0.9},
    {"name": "compare", "w": 780, "opts": SIDELESS, "share": 0.45},
    {"name": "compare late", "w": 780, "opts": SIDELESS, "share": 0.95},
]


@pytest.fixture(scope="module")
def frames(browser, base):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base)
    page.wait_for_selector("#hero-stage.live", timeout=60000)
    data = page.evaluate(FRAME_JS, [STORY, FRAME_CASES, SPEEDS_UNDER_TEST])
    ctx.close()
    assert not errors, errors
    return data


def test_every_speed_has_the_same_frame_and_no_strip(frames):
    assert len(frames) == len(FRAME_CASES)
    for case in frames:
        rows = case["rows"]
        assert [r["speed"] for r in rows] == SPEEDS_UNDER_TEST
        first = rows[0]
        for r in rows:
            assert r["tier"] == "simple", (case["name"], r["speed"], r["tier"])
            assert not r["plate"] and not r["hasStrip"], (case["name"], r["speed"])
            assert r["frame"]["head"] == 0, (case["name"], r["speed"])
            assert r["frame"] == first["frame"], (case["name"], r["speed"], r["frame"], first["frame"])


def test_every_speed_draws_the_same_floor_pixels(frames):
    for case in frames:
        rows = case["rows"]
        ref = rows[SPEEDS_UNDER_TEST.index(300)]["floorPng"]
        assert len(ref) > 5000, case["name"]
        for r in rows:
            # the speed is written in the side panel (outside the floor area), so the floor itself is identical
            assert r["floorPng"] == ref, (case["name"], r["speed"])


def test_the_speed_caption_reads_right_at_every_speed(frames):
    want = {1: "real time", 8: "1 min = 7.5 s", 30: "1 min = 2 s", 60: "1 hour = 60 s", 300: "1 hour = 12 s",
            900: "1 hour = 4 s", 1800: "1 hour = 2 s"}
    for case in frames:
        if not case["name"].startswith("owner"):
            continue
        for r in case["rows"]:
            assert r["badge"] == {"text": "x%d" % r["speed"], "caption": want[r["speed"]]}, (r["speed"], r["badge"])
            words = [t["s"] for t in r["texts"]]
            assert want[r["speed"]] in words and "x%d" % r["speed"] in words, (r["speed"], words)


def test_the_new_way_label_fits_the_side_panel(frames):
    for case in frames:
        if not case["name"].startswith("owner"):
            continue
        for r in case["rows"]:
            label = [t for t in r["texts"] if t["s"] == "Updated by Meta Muse"]
            assert len(label) == 1, (case["name"], r["speed"])
            side = r["frame"]["side"]
            assert label[0]["x"] >= side["x"] - 1 and label[0]["x"] + label[0]["w"] <= side["x"] + side["w"] + 1, (label, side)
            assert not [t for t in r["texts"] if t["s"] == "New way"], r["speed"]


def test_the_dark_theme_keeps_its_three_tiers(browser):
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto("about:blank")
    page.add_script_tag(path=str(ASSETS / "story_floor.js"))
    res = page.evaluate("() => [1, 30, 60, 300, 899, 900, 1800].map((s) => OpsStory.tierOf(s))")
    ctx.close()
    assert res == ["full", "full", "full", "simple", "simple", "counts", "counts"]


def test_speed_caption_words(browser, base):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.goto(base)
    page.wait_for_selector("#hero-stage.live", timeout=60000)
    light = page.evaluate("() => [1, 2, 8, 30, 45, 59, 60, 90, 300, 900, 1800, 3600].map((s) => OpsStory.speedCaption(s))")
    page.goto("about:blank")
    page.add_script_tag(path=str(ASSETS / "story_floor.js"))
    dark = page.evaluate("() => [1, 8, 30, 60, 300, 1800, 3600, 900].map((s) => OpsStory.speedCaption(s))")
    ctx.close()
    assert light == ["real time", "1 min = 30 s", "1 min = 7.5 s", "1 min = 2 s", "1 min = 1.3 s", "1 min = 1 s", "1 hour = 60 s",
                     "1 hour = 40 s", "1 hour = 12 s", "1 hour = 4 s", "1 hour = 2 s", "1 hour = 1 s"]
    # the dark theme words are the ones it always had
    assert dark == ["real time", "1 min = 7.5 s", "1 min = 2 s", "1 min = 1 s", "1 hour = 12 s", "1 hour = 2 s", "1 hour = 1 s", "x900"]


# ---------------------------------------------------------------- the slider on owner step 2

def _page(browser, base, url, viewport=None):
    ctx = browser.new_context(viewport=viewport or {"width": 1440, "height": 900},
                              has_touch=bool(viewport and viewport["width"] < 500))
    ctx.add_init_script(CAPTURE)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + url)
    return ctx, page, errors


def _stage(root: str, k: int = 0) -> str:
    """JS for the k-th live stage drawn inside a page root (the hero's stages are not the page's own)."""
    return ("window.__ctls.filter((c) => c.__host && c.__host.isConnected && c.__host.closest('%s'))[%d]" % (root, k))


def _stage_speed(page, k=0, root="#owner-root"):
    return page.evaluate("() => " + _stage(root, k) + ".getSpeed()")


def _owner_ready(page):
    page.wait_for_selector("#owner-root .owner-bar[data-bar-ready=yes]", timeout=90000)
    page.wait_for_timeout(400)


def test_owner_bar_has_one_labelled_slider_and_no_speed_buttons(browser, base):
    ctx, page, errors = _page(browser, base, "#owner?story=" + STORY + "&screen=2")
    try:
        _owner_ready(page)
        s = page.locator("#owner-root .owner-bar-speedrange")
        assert s.count() == 1
        assert page.locator("#owner-root [data-speed], #owner-root .owner-bar-speed").count() == 0
        assert s.get_attribute("type") == "range" and s.get_attribute("aria-label") == "Playback speed"
        assert (s.get_attribute("min"), s.get_attribute("max"), s.get_attribute("step")) == ("0", "19", "1")
        label = page.locator("#owner-root .owner-bar-speedlabel").inner_text().strip()
        assert re.fullmatch(r"x\d+ · (real time|1 (minute|hour) in [\d.]+ s)", label), label
        assert s.get_attribute("aria-valuetext") == label
        # the speed words for the ends of the scale
        s.focus()
        page.keyboard.press("Home")
        assert page.locator("#owner-root .owner-bar-speedlabel").inner_text().strip() == "x1 · real time"
        page.keyboard.press("End")
        assert page.locator("#owner-root .owner-bar-speedlabel").inner_text().strip() == "x1800 · 1 hour in 2 s"
        assert not errors, errors
    finally:
        ctx.close()


def test_owner_slider_changes_the_speed_live_by_keys_and_pointer(browser, base):
    ctx, page, errors = _page(browser, base, "#owner?story=" + STORY + "&screen=2")
    try:
        _owner_ready(page)
        s = page.locator("#owner-root .owner-bar-speedrange")
        s.scroll_into_view_if_needed()
        play = page.locator("#owner-root .owner-bar-play")
        if play.inner_text().strip() == "Pause":
            play.click()  # the scene card plays by itself; the first press takes over
        s.focus()
        page.keyboard.press("Home")
        assert _stage_speed(page) == 1
        for i in (1, 2, 3):
            page.keyboard.press("ArrowRight")
            assert _stage_speed(page) == STOPS[i], i  # one stop a press
        page.keyboard.press("ArrowLeft")
        assert _stage_speed(page) == STOPS[2]
        page.keyboard.press("End")
        assert _stage_speed(page) == 1800
        # a playing day keeps playing at the new speed
        page.keyboard.press("Home")
        play.click()
        page.wait_for_function("() => document.querySelector('#owner-root .owner-bar-play').innerText.trim() === 'Pause'")
        s.focus()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("ArrowRight")
        assert _stage_speed(page) == STOPS[2]
        assert page.evaluate("() => " + _stage("#owner-root") + ".isPlaying()") is True
        page.keyboard.press("End")
        assert _stage_speed(page) == 1800 and page.evaluate("() => " + _stage("#owner-root") + ".isPlaying()") is True
        # the speed survives pause and play
        play.click()
        assert page.evaluate("() => " + _stage("#owner-root") + ".isPlaying()") is False and _stage_speed(page) == 1800
        play.click()
        assert _stage_speed(page) == 1800
        play.click()
        # the pointer: a press in the middle of the track picks a stop in the middle of the list
        box = s.bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        mid = _stage_speed(page)
        assert 30 <= mid <= 180, mid
        label = page.locator("#owner-root .owner-bar-speedlabel").inner_text().strip()
        assert label.startswith("x%d " % mid), (label, mid)
        # a drag to the start
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] - 40, box["y"] + box["height"] / 2, steps=8)
        page.mouse.up()
        assert _stage_speed(page) == 1
        assert not errors, errors
    finally:
        ctx.close()


SCRIPTED_JS = """
async (sid) => {
  const b = await (await fetch('/api/v4/stories/' + sid)).json();
  const stageHost = document.createElement('div'); stageHost.style.cssText = 'width:900px;height:520px';
  const barHost = document.createElement('div'); barHost.style.cssText = 'width:900px';
  document.body.appendChild(stageHost); document.body.appendChild(barHost);
  const stage = OwnerStage.create(stageHost, b, { way: 'cur' });
  stage.mountBar(barHost, {});
  const read = () => { const i = barHost.querySelector('.owner-bar-speedrange');
    return { value: i.value, text: i.getAttribute('aria-valuetext'), label: barHost.querySelector('.owner-bar-speedlabel').textContent,
             speed: stage.speed() }; };
  await new Promise((r) => setTimeout(r, 300));
  const out = { start: read() };
  stage.play(1800); out.played = read();
  stage.pause(); stage.setSpeed(8); out.set8 = read();
  stage.setSpeed(400); out.between = read();
  stage.play(300); out.played300 = read(); stage.pause();
  stage.destroy();
  return out;
}
"""


def test_a_scripted_play_or_set_speed_moves_the_slider(browser, base):
    ctx, page, errors = _page(browser, base, "")
    try:
        page.wait_for_selector("#hero-stage.live", timeout=60000)
        out = page.evaluate(SCRIPTED_JS, STORY)
        assert out["played"]["value"] == "19" and out["played"]["text"] == "x1800 · 1 hour in 2 s"
        assert out["played"]["speed"] == 1800
        assert out["set8"]["value"] == "4" and out["set8"]["label"] == "x8 · 1 minute in 7.5 s"
        # between two stops: the nearest one (x400 is nearer x450 than x300 on the log scale)
        assert out["between"]["value"] == str(STOPS.index(450)) and out["between"]["speed"] == 400
        assert out["played300"]["label"] == "x300 · 1 hour in 12 s"
        assert not errors, errors
    finally:
        ctx.close()


# ---------------------------------------------------------------- the slider on Compare

def _compare_ready(page):
    page.wait_for_selector("#cmp-play:not([disabled])", timeout=90000)
    page.wait_for_timeout(300)


def test_compare_has_one_labelled_slider_that_changes_both_floors_live(browser, base):
    ctx, page, errors = _page(browser, base, "#compare?story=C-labour")
    try:
        _compare_ready(page)
        s = page.locator("#cmp-speed")
        assert s.count() == 1 and page.locator("#compare-root [data-speed]").count() == 0
        assert s.get_attribute("type") == "range" and s.get_attribute("aria-label") == "Playback speed"
        assert (s.get_attribute("min"), s.get_attribute("max")) == ("0", "19")
        assert page.locator("#cmp-speedlabel").inner_text().strip() == "x300 · 1 hour in 12 s"
        assert s.get_attribute("aria-valuetext") == "x300 · 1 hour in 12 s"
        s.focus()
        page.keyboard.press("Home")
        assert [_stage_speed(page, 0, "#compare-root"), _stage_speed(page, 1, "#compare-root")] == [1, 1]
        assert page.locator("#cmp-speedlabel").inner_text().strip() == "x1 · real time"
        page.keyboard.press("ArrowRight")
        assert [_stage_speed(page, 0, "#compare-root"), _stage_speed(page, 1, "#compare-root")] == [2, 2]
        page.keyboard.press("End")
        assert [_stage_speed(page, 0, "#compare-root"), _stage_speed(page, 1, "#compare-root")] == [1800, 1800]
        assert page.locator("#cmp-speedlabel").inner_text().strip() == "x1800 · 1 hour in 2 s"
        page.keyboard.press("ArrowLeft")
        assert _stage_speed(page, 0, "#compare-root") == 1200
        # playing: the day goes on at the new speed, and the speed survives pause and play
        page.click("#cmp-play")
        s.focus()
        page.keyboard.press("ArrowLeft")
        assert _stage_speed(page, 0, "#compare-root") == 900
        assert page.evaluate("() => document.getElementById('cmp-play').textContent") == "Pause"
        page.click("#cmp-play")
        assert _stage_speed(page, 0, "#compare-root") == 900 and s.get_attribute("aria-valuetext").startswith("x900 ")
        # the pointer
        box = s.bounding_box()
        page.mouse.click(box["x"] + box["width"] * 0.1, box["y"] + box["height"] / 2)
        assert _stage_speed(page, 0, "#compare-root") < 30
        # a script sets a speed: the slider follows, to the nearest stop
        page.evaluate("() => FloorCompare.setSpeed(1800)")
        assert s.input_value() == "19" and _stage_speed(page, 1, "#compare-root") == 1800
        page.evaluate("() => FloorCompare.setSpeed(400)")
        assert s.input_value() == str(STOPS.index(450))
        assert not errors, errors
    finally:
        ctx.close()


def test_the_end_of_the_day_does_not_depend_on_the_slider_speed(browser, base):
    ctx, page, errors = _page(browser, base, "#compare?story=C-labour")
    try:
        _compare_ready(page)
        read = ("() => ({ tiles: Array.from(document.querySelectorAll('.cmp-tile')).map(t => t.innerText.replace(/\\s+/g, ' ')),"
                " clock: document.getElementById('cmp-clock').textContent })")
        seen = []
        for rate in (1, 60, 300, 900, 1800):
            page.evaluate("(r) => FloorCompare.setSpeed(r)", rate)
            page.click("#cmp-end")
            page.wait_for_timeout(200)
            seen.append(page.evaluate(read))
        assert all(r == seen[0] for r in seen), seen
        assert not errors, errors
    finally:
        ctx.close()


# ---------------------------------------------------------------- phone and desktop widths

OVERFLOW_JS = """
(sel) => { const el = document.querySelector(sel); const r = el.getBoundingClientRect();
  return { doc: document.documentElement.scrollWidth - window.innerWidth, left: r.left, right: r.right, width: r.width, vw: window.innerWidth }; }
"""


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_no_horizontal_overflow_with_the_slider_on_owner_step_2(browser, base, viewport):
    ctx, page, errors = _page(browser, base, "#owner?story=" + STORY + "&screen=2", viewport)
    try:
        _owner_ready(page)
        page.locator("#owner-root .owner-bar").scroll_into_view_if_needed()
        for sel in ("#owner-root .owner-bar", "#owner-root .owner-bar-speedrange", "#owner-root .owner-bar-speedlabel",
                    "#owner-root .owner-bar-skip"):
            m = page.evaluate(OVERFLOW_JS, sel)
            assert m["doc"] <= 0, (sel, m)
            assert m["left"] >= -0.5 and m["right"] <= m["vw"] + 0.5 and m["width"] > 40, (sel, m)
        # the slider is no shorter than a finger target and no taller than the bar's own controls
        h = page.evaluate("() => document.querySelector('#owner-root .owner-bar-speedrange').getBoundingClientRect().height")
        assert 20 <= h <= 40, h
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_no_horizontal_overflow_with_the_slider_on_compare(browser, base, viewport):
    ctx, page, errors = _page(browser, base, "#compare?story=C-labour", viewport)
    try:
        _compare_ready(page)
        for sel in ("#cmp-controls", "#cmp-speeds", "#cmp-speed", "#cmp-speedlabel", ".cmp-row-main"):
            m = page.evaluate(OVERFLOW_JS, sel)
            assert m["doc"] <= 0, (sel, m)
            if sel != "#cmp-controls" or viewport["width"] > 760:  # on the phone the controls box is a layout-less wrapper
                assert m["left"] >= -0.5 and m["right"] <= m["vw"] + 0.5 and m["width"] > 40, (sel, m)
        if viewport["width"] < 500:
            # the playback row stays one sticky row, short enough to leave the floors in view
            row = page.evaluate("() => { const r = document.querySelector('.cmp-row-main'); const b = r.getBoundingClientRect();"
                                " return { pos: getComputedStyle(r).position, h: b.height, bottom: b.bottom, vh: innerHeight }; }")
            assert row["pos"] == "sticky" and row["h"] <= 130 and row["bottom"] <= row["vh"] + 1, row
        assert not errors, errors
    finally:
        ctx.close()
