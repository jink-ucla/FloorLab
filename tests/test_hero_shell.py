"""The front door (run UI1): a hero page on the bare URL, a slim top bar, Compare with the floors first.

Static checks read the shipped files; the browser checks (Playwright, skipped when no browser is
available) open the studio on a free port, with no Meta key (tests/conftest.py clears the model settings).
"""
import json
import re
import socket
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "opsr" / "studio" / "static"
OWNER = STATIC / "owner"
STORIES = ROOT / "results" / "v4" / "stories"
FOOTER_TEXT = "FloorLab (Ops Rehearsal Studio)"
OLD_SCREENS = ("lab", "floor", "evolution", "results", "about", "race", "dc-floor",
               "dc-rehearsal", "dc-playbooks", "dc-data")


def _index() -> str:
    return (STATIC / "index.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------- static

def test_title_and_no_footer():
    html = _index()
    assert "<title>FloorLab</title>" in html
    assert "Ops Rehearsal Studio" not in html
    assert FOOTER_TEXT not in html and "offline demo" not in html and "control-room theme" not in html
    assert "<footer" not in html


def test_hero_elements():
    html = _index()
    assert 'id="tab-hero"' in html
    assert html.count("<h1") == 1 and "FloorLab" in html.split('id="tab-hero"', 1)[1]
    hero = html.split('id="tab-hero"', 1)[1].split("</section>", 1)[0]
    for marker in ('class="hero-title"', 'id="hero-sub"', 'id="hero-bring"', 'href="#owner"',
                   'id="hero-watch"', 'href="#compare"', 'id="hero-proof"', 'id="hero-mount-cur"',
                   'id="hero-mount-new"', "Bring your floor", "Watch an example", "simulated"):
        assert marker in hero, marker
    for phrase in ("pick what to improve", "Muse proposes changes only inside that goal",
                   "simulated test days", "side by side"):
        assert phrase in hero, phrase
    # one headline, one sentence, two buttons: no third call to action
    assert hero.count('class="hero-btn ') == 2


def test_navigation_has_three_links_and_no_old_tabs():
    html = _index()
    bar = html.split('<header class="topbar">', 1)[1].split("</header>", 1)[0]
    links = re.findall(r'<a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', bar, flags=re.S)
    hrefs = [h for h, _ in links]
    assert hrefs == ["#hero", "#compare", "#owner"], hrefs
    labels = [" ".join(re.sub(r"&#\d+;", "", re.sub(r"<[^>]+>", "", t)).split()) for _, t in links]
    assert labels == ["FloorLab", "Watch an example", "Your warehouse"], labels
    for old in OLD_SCREENS:
        assert 'data-tab="%s"' % old not in html
        assert 'href="#%s"' % old not in bar
    assert "tagline" not in bar


def test_old_screens_are_hidden_by_default():
    html = _index()
    for name in ("lab", "floor", "owner", "compare", "present", "evolution", "results", "about"):
        m = re.search(r'<section id="tab-%s" class="([^"]*)"' % name, html)
        assert m, name
        assert "hidden" in m.group(1).split(), name
    m = re.search(r'<section id="tab-hero" class="([^"]*)"', html)
    assert m and "hidden" not in m.group(1).split()


def test_bare_url_is_the_hero_and_nothing_jumps():
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'const h = (location.hash || "").slice(1)' in app
    assert 'return TABS.includes(h) ? h : "hero";' in app
    assert 'TABS = ["hero"' in app
    # no automatic move to Compare, and no "Loading floor" text in the page shell
    assert 'location.hash = "#compare"' not in app
    assert "Loading floor" not in _index()
    # the owner and developer screens start on demand, not before the first paint
    assert "Boot.ownerStart" in app and "Boot.devStart" in app


def test_words_the_audit_flagged_are_gone():
    # a simulated evaluation is never called "measured" on these pages; the raw rule id "pickup:"
    # is never shown (the Compare check in scripts/check_compare.py covers the rendered list)
    for path in (STATIC / "index.html", STATIC / "app.js", OWNER / "compare.js"):
        text = path.read_text(encoding="utf-8")
        assert "measured" not in text.lower(), path.name
    js = (OWNER / "compare.js").read_text(encoding="utf-8")
    assert "if (LEVERS[rule]) return LEVERS[rule];" in js
    assert "evaluated on" in _index()
    assert "measured on" not in _index()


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
            except Exception as exc:  # no browser installed
                pytest.skip("browser unavailable: %s" % exc)
        yield br
        br.close()


def _page(browser, base, hash_="", viewport=None):
    ctx = browser.new_context(viewport=viewport or {"width": 1500, "height": 950})
    page = ctx.new_page()
    errors: list = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + hash_)
    return ctx, page, errors


def _story(base, sid):
    with urllib.request.urlopen(base + "api/v4/stories/" + sid, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def _visible(page, sel):
    return page.evaluate(
        "(s) => { var e = document.querySelector(s); if (!e) return false;"
        " var r = e.getBoundingClientRect(); var cs = getComputedStyle(e);"
        " return cs.display !== 'none' && r.width > 0 && r.height > 0; }", sel)


def test_bare_url_stays_on_the_hero_for_ten_seconds(browser, base):
    ctx, page, errors = _page(browser, base)
    try:
        seen = []
        t0 = time.time()
        while time.time() - t0 < 10.5:
            seen.append(page.evaluate(
                "() => ({ hash: location.hash, hero: !!document.querySelector('#tab-hero:not(.hidden)'),"
                " compare: !!document.querySelector('#tab-compare:not(.hidden)'),"
                " owner: !!document.querySelector('#tab-owner:not(.hidden)'),"
                " lab: !!document.querySelector('#tab-lab:not(.hidden)'),"
                " loading: /Loading floor/.test(document.body.innerText) })"))
            page.wait_for_timeout(500)
        for s in seen:
            assert s["hash"] in ("", "#"), s
            assert s["hero"] and not s["compare"] and not s["owner"] and not s["lab"], s
            assert not s["loading"], s
        assert not errors, errors
        assert page.title() == "FloorLab"
        assert page.evaluate("() => document.querySelectorAll('nav.tabs a').length") == 2
        # a live loop is playing on its own
        stats = page.evaluate("() => FloorHero.stats()")
        assert stats["running"] and stats["frames"] > 30, stats
        assert page.evaluate("() => document.querySelectorAll('#hero-stage canvas').length") == 2
    finally:
        ctx.close()


def test_both_buttons_route(browser, base):
    ctx, page, errors = _page(browser, base)
    try:
        page.wait_for_selector("#hero-bring")
        page.get_by_text("Bring your floor", exact=True).first.click()
        page.wait_for_function("() => location.hash.indexOf('#owner') === 0")
        page.wait_for_selector("#tab-owner:not(.hidden)", timeout=30000)
        assert not _visible(page, "#tab-hero")
        page.click(".brand")
        page.wait_for_selector("#tab-hero:not(.hidden)")
        page.get_by_text("Watch an example", exact=True).first.click()
        page.wait_for_function("() => location.hash.indexOf('#compare') === 0")
        page.wait_for_selector("#tab-compare:not(.hidden)", timeout=30000)
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=60000)
        assert not errors, errors
    finally:
        ctx.close()


def test_proof_chips_equal_the_story_claims(browser, base):
    ctx, page, errors = _page(browser, base)
    try:
        page.wait_for_function("() => document.querySelectorAll('.proof-chip').length >= 3", timeout=60000)
        page.wait_for_timeout(2500)
        chips = page.evaluate(
            "() => Array.from(document.querySelectorAll('.proof-chip')).map(a => ({ id: a.getAttribute('data-story'),"
            " text: a.innerText, href: a.getAttribute('href') }))")
        assert 3 <= len(chips) <= 4, chips
        for chip in chips:
            gs = _story(base, chip["id"])["goal_summary"]
            claim = gs["claim"]
            pct = re.search(r"\(([−+-]?\d+%)\)", claim).group(1)
            label = claim.split(":")[0]
            fig = re.search(r": (.+?) \(", claim).group(1).replace(" -> ", " → ")
            text = " ".join(chip["text"].split())
            assert pct in text, (chip, pct)
            assert label in text, (chip, label)
            assert fig in text, (chip, fig)
            assert "better on %d of %d test days" % (gs["better_days"], gs["days"]) in text, chip
            assert chip["href"] == "#compare?story=" + chip["id"]
        # the C-labour claim's percent and "20 of 20 test days" are among them
        ids = [c["id"] for c in chips]
        assert "C-labour" in ids
        first = [c for c in chips if c["id"] == "C-labour"][0]
        assert "−46%" in first["text"] and "20 of 20 test days" in first["text"]
        # a chip opens its own story on Compare, with its own claim
        page.click(".proof-chip[data-story='C-labour']")
        page.wait_for_selector("#cmp-goal-claim", timeout=60000)
        gs = _story(base, "C-labour")["goal_summary"]
        shown = page.evaluate("() => document.getElementById('cmp-goal-claim').textContent")
        # SPD1: the banner is a headline and one plain line built from the claim's numbers
        assert "−%d%%" % round(abs(gs["change_pct"])) in shown, shown
        assert re.search(r": (.+?) \(", gs["claim"]).group(1).replace(" -> ", " → ") in shown, shown
        assert "better on %d of %d test days" % (gs["better_days"], gs["days"]) in shown, shown
        assert not errors, errors
    finally:
        ctx.close()


def test_compare_timeline_moves_the_clock_when_dragged(browser, base):
    ctx, page, errors = _page(browser, base, "#compare?story=C-labour")
    try:
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=60000)
        before = page.text_content("#cmp-clock")
        box = page.locator("#cmp-scrub").bounding_box()
        y = box["y"] + box["height"] / 2
        page.mouse.move(box["x"] + 10, y)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] * 0.35, y, steps=6)
        page.mouse.move(box["x"] + box["width"] * 0.6, y, steps=6)
        page.mouse.up()
        page.wait_for_timeout(500)
        after = page.text_content("#cmp-clock")
        assert after != before, (before, after)
        frac = page.evaluate("() => { var s = document.getElementById('cmp-scrub');"
                             " return Number(s.value) / Number(s.max); }")
        assert 0.45 < frac < 0.75, frac
        # clicking the track jumps too
        page.mouse.click(box["x"] + box["width"] * 0.9, y)
        page.wait_for_timeout(400)
        frac2 = page.evaluate("() => { var s = document.getElementById('cmp-scrub');"
                              " return Number(s.value) / Number(s.max); }")
        assert frac2 > 0.8, frac2
        assert page.text_content("#cmp-clock") != after
        # the bar has clock labels and the trucks' departures marked
        assert page.evaluate("() => document.querySelectorAll('#cmp-tl-marks .cmp-tl-hour').length") >= 3
        trucks = _story(base, "C-labour")["runs"]["current"]["trucks"]
        assert page.evaluate("() => document.querySelectorAll('#cmp-tl-marks .cmp-tl-truck').length") == len(trucks)
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.parametrize("sid", ["A", "B", "C", "D"])
def test_play_starts_on_every_example(browser, base, sid):
    ctx, page, errors = _page(browser, base, "#compare?story=" + sid)
    try:
        page.wait_for_selector("#cmp-play", timeout=60000)
        # not ready yet or ready: it never starts a half-built floor
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=60000)
        assert page.text_content("#cmp-play") == "Play"
        c0 = page.text_content("#cmp-clock")
        page.click("#cmp-play")
        page.wait_for_timeout(1800)
        assert page.text_content("#cmp-play") == "Pause"
        assert page.text_content("#cmp-clock") != c0
        page.click("#cmp-play")
        assert page.text_content("#cmp-play") == "Play"
        # at the end of the day Play starts the day again
        page.click("#cmp-end")
        page.wait_for_timeout(300)
        page.click("#cmp-play")
        page.wait_for_timeout(900)
        assert page.text_content("#cmp-play") == "Pause"
        assert not errors, errors
    finally:
        ctx.close()


def test_compare_puts_the_floors_first(browser, base):
    ctx, page, errors = _page(browser, base, "#compare?story=C-labour")
    try:
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=60000)
        pos = page.evaluate(
            "() => { var r = (s) => document.querySelector(s).getBoundingClientRect();"
            " var d = document.getElementById('cmp-details');"
            " return { claim: r('#cmp-claimbar'), cvs: r('#cmp-mount-cur canvas'), bar: r('#cmp-controls'),"
            " det: r('#cmp-details'), open: d.open, vh: innerHeight }; }")
        assert pos["claim"]["bottom"] <= pos["cvs"]["top"] + 1
        # the floors start in the top 40% of the screen; the key above each floor (HERO1) sits between them and the claim
        assert pos["cvs"]["top"] < 400, pos
        assert pos["bar"]["top"] >= pos["cvs"]["top"]
        assert pos["det"]["top"] > pos["cvs"]["top"] and not pos["open"]
        # the player bar stays in view while the floors are on screen
        page.mouse.wheel(0, 500)
        page.wait_for_timeout(300)
        bar = page.evaluate("() => document.getElementById('cmp-controls').getBoundingClientRect()")
        assert 0 <= bar["top"] and bar["bottom"] <= 950, bar
        assert not errors, errors
    finally:
        ctx.close()


# ---------------------------------------------------------------- fix pass: review findings

def _seek(page, minutes):
    page.evaluate("(v) => { var s = document.getElementById('cmp-scrub'); s.value = String(v);"
                  " s.dispatchEvent(new Event('input', {bubbles: true})); }", minutes)
    page.wait_for_timeout(250)


def test_hero_is_light_and_does_not_move(browser, base):
    """The proof chips read only the top of each story file; the stage keeps its place while they arrive."""
    ctx = browser.new_context(viewport={"width": 1500, "height": 950})
    page = ctx.new_page()
    try:
        cdp = ctx.new_cdp_session(page)
        cdp.send("Network.enable")
        urls, got = {}, {}
        cdp.on("Network.requestWillBeSent", lambda e: urls.__setitem__(e["requestId"], e["request"]["url"]))
        cdp.on("Network.dataReceived", lambda e: got.__setitem__(e["requestId"], got.get(e["requestId"], 0) + e["dataLength"]))
        page.add_init_script(
            "window.__cls = 0; new PerformanceObserver(function (l) { l.getEntries().forEach(function (e) {"
            " if (!e.hadRecentInput) window.__cls += e.value; }); }).observe({type: 'layout-shift', buffered: true});"
            "window.__tops = []; setInterval(function () { var s = document.getElementById('hero-stage');"
            " if (s) window.__tops.push(Math.round(s.getBoundingClientRect().top)); }, 200);")
        page.goto(base)
        # the stage position counts from the moment the styles are applied (the page has loaded)
        page.evaluate("() => { window.__tops = []; }")
        page.wait_for_function("() => document.querySelectorAll('.proof-chip').length === 4", timeout=60000)
        page.wait_for_timeout(5000)
        total = sum(n for rid, n in got.items()
                    if "/api/v4/stories/" in urls.get(rid, "") and not urls[rid].endswith("/index"))
        # one full bundle for the loop; the chips add only what the browser reads ahead (it was about 24 MB)
        assert total < 9_000_000, total
        # the owner screens are not warmed up on their own (that loads another 6 MB example)
        assert not any(u.endswith("/api/v4/stories/A") for u in urls.values())
        tops = page.evaluate("() => window.__tops")
        assert max(tops) - min(tops) <= 2, (min(tops), max(tops))
        assert page.evaluate("() => window.__cls") < 0.06
    finally:
        ctx.close()


def test_hero_has_no_typed_number_when_the_data_is_missing(browser, base):
    ctx = browser.new_context(viewport={"width": 1500, "height": 950})
    page = ctx.new_page()
    try:
        page.route("**/api/v4/stories/index", lambda r: r.fulfill(
            status=200, content_type="application/json", body='{"stories": []}'))
        page.goto(base)
        page.wait_for_timeout(3500)
        text = page.evaluate("() => document.getElementById('hero-sub').innerText")
        assert not re.search(r"\d", text), text
        assert "simulated test days" not in text
        assert page.evaluate("() => document.querySelectorAll('.proof-chip').length") == 0
        # with the data, the number is the story's own
        page.unroute("**/api/v4/stories/index")
        page.goto(base)
        page.wait_for_function("() => !document.getElementById('hero-days-clause').hidden", timeout=60000)
        days = _story(base, "C-labour")["goal_summary"]["days"]
        assert page.text_content("#hero-days") == str(days)
    finally:
        ctx.close()


def test_phone_shows_the_live_loop_and_every_compare_control(browser, base):
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    try:
        page.goto(base)
        page.wait_for_function("() => FloorHero.ctls.length === 2", timeout=60000)
        top = page.evaluate("() => document.getElementById('hero-mount-cur').getBoundingClientRect().top")
        assert top < 560, top   # the first floor starts well inside the first screen
        page.goto(base + "#compare?story=C-labour")
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=60000)
        boxes = page.evaluate(
            "() => ['#cmp-follow', \"[data-view='']\", \"[data-view='order']\", \"[data-view='dock']\", '#cmp-end']"
            ".map(s => { var e = document.querySelector(s); var r = e.getBoundingClientRect();"
            " return [s, Math.round(r.left), Math.round(r.right), Math.round(r.top), Math.round(r.bottom), innerWidth]; })")
        for sel, left, right, top_, bottom, vw in boxes:
            assert left >= 0 and right <= vw and bottom > top_, (sel, left, right, vw)
        # the floors are not hidden behind the bar: the bar is the short playback row only
        bar = page.evaluate("() => { var r = document.querySelector('.cmp-row-main').getBoundingClientRect();"
                            " return [r.top, r.bottom, r.height]; }")
        assert bar[2] < 110, bar
        assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    finally:
        ctx.close()


def test_follow_line_is_not_hidden_behind_the_bar(browser, base):
    ctx, page, errors = _page(browser, base, "#compare?story=D-cost")
    try:
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=60000)
        page.check("#cmp-follow")
        for minutes in (5, 40, 120):
            _seek(page, minutes)
            for side in ("cur", "new"):
                hit = page.evaluate(
                    "(s) => { var l = document.getElementById('cmp-follow-' + s); var r = l.getBoundingClientRect();"
                    " var b = document.getElementById('cmp-controls').getBoundingClientRect();"
                    " var e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
                    " return { hidden: l.hidden, top: r.top, bottom: r.bottom, barTop: b.top, vh: innerHeight,"
                    " onTop: e === l || l.contains(e) }; }", side)
                assert not hit["hidden"] and hit["onTop"], hit
                assert hit["bottom"] <= hit["barTop"] and hit["bottom"] <= hit["vh"], hit
        assert not errors, errors
    finally:
        ctx.close()


def test_left_behind_is_zero_all_day_and_the_end_totals_ignore_the_speed(browser, base):
    ctx, page, errors = _page(browser, base, "#compare?story=D-cost")
    try:
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=60000)
        read = ("() => ({ clock: document.getElementById('cmp-clock').textContent,"
                " tile: [document.getElementById('cmp-cur-left').textContent, document.getElementById('cmp-new-left').textContent],"
                " legend: [document.getElementById('cmp-lgn-cur-6').textContent, document.getElementById('cmp-lgn-new-6').textContent],"
                " trips: document.getElementById('cmp-cur-trips').textContent,"
                " all: [4, 5, 0, 1, 2, 3].map(i => document.getElementById('cmp-lgn-cur-' + i).textContent) })")
        for minutes in (60, 150, 250, 350, 440):
            _seek(page, minutes)
            v = page.evaluate(read)
            assert v["tile"] == ["0", "0"] and v["legend"] == ["0", "0"], (minutes, v)
        page.click("#cmp-end")
        page.wait_for_timeout(300)
        slow = page.evaluate(read)
        assert slow["tile"] == slow["legend"] and int(slow["tile"][0]) > 0, slow
        # the same end of the day after running at x1800 for a moment
        _seek(page, 0)
        page.focus("#cmp-speed")
        page.keyboard.press("End")  # the slider's last stop is x1800
        assert page.evaluate("() => document.getElementById('cmp-speedlabel').textContent").startswith("x1800")
        page.click("#cmp-play")
        page.wait_for_timeout(1500)
        page.click("#cmp-play")
        page.click("#cmp-end")
        page.wait_for_timeout(300)
        fast = page.evaluate(read)
        assert fast == slow, (slow, fast)
        assert not errors, errors
    finally:
        ctx.close()
