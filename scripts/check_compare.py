"""Browser checks for the Compare tab (runs CMP2, CMP3)."""
from __future__ import annotations

import socket
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "results" / "v4" / "compare_check"


def _free_port() -> int:
    for port in range(9191, 9200):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port")


# the stops of the speed slider (OwnerStage.SPEEDS): x1 to x1800
STOPS = [1, 2, 3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 450, 600, 900, 1200, 1800]


def _set_speed(page, rate: int) -> None:
    """Move the speed slider to a stop, the way a drag does (an input event on the range)."""
    page.evaluate("(i) => { const s = document.getElementById('cmp-speed'); s.value = String(i);"
                  " s.dispatchEvent(new Event('input', { bubbles: true })); }", STOPS.index(rate))


def _fail(msg: str) -> None:
    print("compare check FAILED: %s" % msg)
    raise SystemExit(1)


GOAL = {"id": "walking", "label": "Shorter walks",
        "detail": "how far your people move (movement radius)",
        "metric": "walking_km", "metric_label": "Walked a day", "unit": "km",
        "levers": [{"id": "storage", "label": "Where items live"},
                   {"id": "walk", "label": "Walking order"},
                   {"id": "zones", "label": "Who works where"},
                   {"id": "cart", "label": "Orders per cart"}],
        "locked": [{"id": "release", "label": "When work is released"},
                   {"id": "pickup", "label": "Truck pickup times"},
                   {"id": "crew", "label": "Crew size"}],
        "why": "You asked for shorter walks, so Muse may move items, carts, "
               "routes and zones only.",
        "source": "muse", "money_applies": False}
CLAIM = ("Walked a day: 85.5 -> 26.3 km (−69%), better on 20 of 20 test days; "
         "no worse on late orders or turnaround.")
SUMMARY = {"metric_label": "Walked a day", "unit": "km",
           "before": {"median": 85.5, "lo": 56.2, "hi": 95.0},
           "after": {"median": 26.3, "lo": 18.8, "hi": 43.9},
           "change_pct": -69, "better_days": 20, "days": 20,
           "guards": [
               {"label": "Late orders a day", "before": "38", "after": "3", "ok": True},
               {"label": "90% of orders ready within", "before": "266",
                "after": "169", "ok": True},
               {"label": "Picker-hours a day", "before": "46.2", "after": "48.0",
                "ok": True}],
           "paid_hours_week": None, "claim": CLAIM}


def _check_goal(browser, port: int) -> None:
    import json

    ctx = browser.new_context(viewport={"width": 1600, "height": 1000})
    errs: list = []

    def index_route(route):
        resp = route.fetch()
        data = resp.json()
        if "C-walking" not in data.get("stories", []):
            data["stories"] = sorted(data.get("stories", []) + ["C-walking"])
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    def walking_route(route):
        path = ROOT / "results" / "v4" / "stories" / "C.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["story_id"] = "C-walking"
        data["goal"] = GOAL
        data["goal_summary"] = SUMMARY
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    ctx.route("**/api/v4/stories/index", index_route)
    ctx.route("**/api/v4/stories/C-walking", walking_route)
    page = ctx.new_page()
    page.on("pageerror", lambda e: errs.append(str(e)))
    try:
        page.goto("http://127.0.0.1:%d/#compare?story=C-walking" % port)
        page.wait_for_selector("#cmp-goalband", state="attached", timeout=15000)
        page.wait_for_timeout(2500)
    except Exception as exc:
        _fail("open C-walking: %s" % exc)
    try:
        page.screenshot(path=str(OUT / "C_walking.png"), full_page=True)
        info = page.evaluate(
            "() => ({ story: Array.from(document.querySelectorAll('.cmp-story.active'))"
            ".map(b => b.getAttribute('data-story')),"
            " chip: Array.from(document.querySelectorAll('.cmp-goal.active')).map(b => b.textContent),"
            " claim: document.getElementById('cmp-claimbar').textContent,"
            " band: document.getElementById('cmp-goalband').textContent })")
    except Exception as exc:
        _fail("read goal band: %s" % exc)
    if info["story"] != ["C"]:
        _fail("active story button %r, want ['C']" % (info["story"],))
    if info["chip"] != ["Shorter walks"]:
        _fail("active goal chip %r" % (info["chip"],))
    band = info["band"] + " " + info["claim"]
    # SPD1: the banner is a headline and one plain line built from the numbers (the claim's facts, not its sentence)
    for fact in ("−69%", "distance walked a day", "85.5 → 26.3 km a day", "better on 20 of 20 test days",
                 "Also no worse on late orders or turnaround"):
        if fact not in info["claim"]:
            _fail("claim line lacks %r: %r" % (fact, info["claim"]))
    for want in ("Goal: Shorter walks", "better on 20 of 20 test days",
                 "Muse may change: Where items live",
                 "Not touched: When work is released",
                 "No worse: Late orders a day 38 → 3",
                 "Within the allowed margin: Picker-hours a day 46.2 h → 48.0 h"):
        if want not in band:
            _fail("goal band missing %r in %r" % (want, band))
    if errs:
        _fail("page errors on C-walking: %s" % errs)

    # Story A: band starts with the default goal, no numbers.
    try:
        page.goto("http://127.0.0.1:%d/#compare?story=A" % port)
        page.wait_for_timeout(3000)
        a_band = page.evaluate(
            "() => (document.getElementById('cmp-goalband') || {}).textContent || ''")
        page.screenshot(path=str(OUT / "A_goal.png"))
    except Exception as exc:
        _fail("open A for goal band: %s" % exc)
    if not a_band.startswith("Goal: Improve the whole process"):
        _fail("story A band %r" % a_band)
    if errs:
        _fail("page errors on A band: %s" % errs)
    ctx.close()


def _check_layout(browser, port: int) -> None:
    """Floors first: claim line, two floors, player bar, Details under them; zoom; no stray words."""
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000})
    errs: list = []
    page = ctx.new_page()
    page.on("pageerror", lambda e: errs.append(str(e)))
    try:
        page.goto("http://127.0.0.1:%d/#compare?story=C-labour" % port)
        page.wait_for_selector("#cmp-play", timeout=30000)
        label0 = page.text_content("#cmp-play")
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=30000)
        if page.text_content("#cmp-play") != "Play":
            _fail("Play button text after loading: %r (was %r)" % (page.text_content("#cmp-play"), label0))
        pos = page.evaluate(
            "() => { var r = (s) => document.querySelector(s).getBoundingClientRect();"
            " return { claim: r('#cmp-claimbar'), cvs: r('#cmp-mount-cur canvas'), cvs2: r('#cmp-mount-new canvas'),"
            " bar: r('#cmp-controls'), det: r('#cmp-details'), open: document.getElementById('cmp-details').open,"
            " sticky: getComputedStyle(document.getElementById('cmp-controls')).position,"
            " summary: document.querySelector('#cmp-details > summary').textContent }; }")
    except Exception as exc:
        _fail("layout read: %s" % exc)
    if pos["claim"]["bottom"] > pos["cvs"]["top"] + 1:
        _fail("claim line is not above the floors: %r" % pos)
    # the floors start in the top 40% of the screen; the key above each floor (HERO1) sits between them and the claim
    if pos["cvs"]["top"] > 400:
        _fail("floors start too low on the page (%r px)" % pos["cvs"]["top"])
    if abs(pos["cvs"]["top"] - pos["cvs2"]["top"]) > 40 or pos["cvs2"]["left"] < pos["cvs"]["right"] - 5:
        _fail("the two floors are not side by side: %r" % pos)
    if pos["bar"]["top"] < pos["cvs"]["top"] or pos["sticky"] != "sticky":
        _fail("player bar is not a sticky bar under the floors: %r" % pos)
    if pos["summary"] != "Details" or pos["open"] or pos["det"]["top"] < pos["cvs"]["top"]:
        _fail("Details expander missing or not under the floors: %r" % pos)
    ids = page.evaluate(
        "() => ({ speeds: Array.from(document.querySelectorAll('[data-speed]')).map(b => b.textContent),"
        " slider: Array.from(document.querySelectorAll('#cmp-speeds input[type=range]')).map(i => [i.id, i.getAttribute('aria-label'),"
        " i.min, i.max, i.getAttribute('aria-valuetext')]),"
        " label: document.getElementById('cmp-speedlabel').textContent,"
        " bar: document.getElementById('cmp-controls').innerText,"
        " hours: document.querySelectorAll('#cmp-tl-marks .cmp-tl-hour').length,"
        " trucks: document.querySelectorAll('#cmp-tl-marks .cmp-tl-truck').length })")
    if ids["speeds"]:
        _fail("speed buttons are still on the page %r" % (ids["speeds"],))
    if ids["slider"] != [["cmp-speed", "Playback speed", "0", "19", "x300 · 1 hour in 12 s"]] or ids["label"] != "x300 · 1 hour in 12 s":
        _fail("speed slider %r label %r" % (ids["slider"], ids["label"]))
    for want in ("Skip to end of day", "Follow an order"):
        if want not in ids["bar"]:
            _fail("player bar lacks %r: %r" % (want, ids["bar"]))
    if ids["hours"] < 3 or ids["trucks"] != 3:
        _fail("timeline marks: %r" % (ids,))
    # the details hold the rest of the text and keep it (moved, not removed)
    page.evaluate("() => { document.getElementById('cmp-details').open = true; }")
    det = page.evaluate("() => document.getElementById('cmp-details').innerText")
    for want in ("Goal: Fewer labour hours", "Muse may change:", "Not touched:", "Before and after are medians of the 20 test days",
                 "Only the way of working changes", "medians of the 20 test days", "No worse: Late orders a day"):
        if want not in det:
            _fail("Details lacks %r: %r" % (want, det[:400]))
    sub = page.evaluate(
        "() => { var e = document.querySelector('.cmp-sub'); var r = e.getBoundingClientRect();"
        " var c = document.querySelector('#cmp-mount-cur canvas').getBoundingClientRect();"
        " return { text: e.innerText, shown: r.width > 0 && r.height > 0, below: r.top >= c.bottom - 2 }; }")
    if not (sub["shown"] and sub["below"]) or "a typical normal day" not in sub["text"] or "Example floor" not in sub["text"]:
        _fail("the day shown and the example-floor disclaimer are not visible under the floors: %r" % (sub,))
    page.screenshot(path=str(OUT / "C_details.png"), full_page=True)
    page.evaluate("() => { document.getElementById('cmp-details').open = false; }")
    # dragging the timeline moves the clock
    clock0 = page.text_content("#cmp-clock")
    box = page.locator("#cmp-scrub").bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 10, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.5, y, steps=8)
    page.mouse.up()
    page.wait_for_timeout(300)
    if page.text_content("#cmp-clock") == clock0:
        _fail("dragging the timeline did not move the clock (%r)" % clock0)
    # zoom: on the order, on the dock, and back
    try:
        page.click("[data-view='order']")
        page.wait_for_timeout(500)
        z = page.evaluate(
            "() => ({ zoomed: document.getElementById('cmp-mount-cur').classList.contains('cmp-zoomed'),"
            " follow: document.getElementById('cmp-follow').checked,"
            " line: (document.getElementById('cmp-follow-cur') || {}).textContent,"
            " drawn: document.querySelector('#cmp-mount-cur canvas').toDataURL().length })")
        if not (z["zoomed"] and z["follow"] and z["line"] and z["drawn"] > 20000):
            _fail("zoom on the order: %r" % (z,))
        page.click("[data-view='dock']")
        page.wait_for_timeout(400)
        z2 = page.evaluate("() => document.querySelector('#cmp-mount-cur canvas').toDataURL().length")
        if z2 <= 20000:
            _fail("zoom on the dock not drawn (%r)" % z2)
        page.click("[data-view='']")
        page.wait_for_timeout(300)
        if page.evaluate("() => document.getElementById('cmp-mount-cur').classList.contains('cmp-zoomed')"):
            _fail("whole floor view still zoomed")
    except Exception as exc:
        _fail("zoom buttons: %s" % exc)
    # a floor clicked shows full width
    page.click("#cmp-mount-cur canvas")
    page.wait_for_timeout(300)
    w = page.evaluate("() => document.querySelector('#cmp-mount-cur canvas').getBoundingClientRect().width")
    if w < 1000:
        _fail("clicking a floor did not show it full width (%r px)" % w)
    page.click("#cmp-mount-cur canvas")
    # words that were wrong: "Truck truck", "1 boxes", "1 items"
    page.click("#cmp-end")
    page.wait_for_timeout(300)
    body = page.evaluate("() => document.getElementById('compare-root').innerText")
    import re as _re
    for bad in (r"Truck truck", r"\b1\s+boxes\b", r"\b1\s+items\b"):
        if _re.search(bad, body):
            _fail("found %r on the page" % bad)
    if errs:
        _fail("page errors in the layout check: %s" % errs)
    ctx.close()


def _check_day_end_and_bar(browser, port: int) -> None:
    """AUD3: end-of-day tiles do not depend on speed; the bar is opaque and never covers a legend; the zoom
    buttons keep their subject in frame; a quick hash change from #compare shows the story asked for."""
    import json

    ctx = browser.new_context(viewport={"width": 1500, "height": 950})
    ctx.add_init_script(
        "(() => { let o; Object.defineProperty(window, 'OpsStory', { configurable: true, get() { return o; },"
        " set(v) { o = v; if (v && v.mount && !v.__w) { const m = v.mount; v.__w = 1;"
        " v.mount = function () { const c = m.apply(this, arguments); (window.__ctls = window.__ctls || []).push(c); return c; }; } } }); })()")
    errs: list = []
    page = ctx.new_page()
    page.on("pageerror", lambda e: errs.append(str(e)))
    tiles_js = ("() => ({ tiles: Array.from(document.querySelectorAll('.cmp-tile')).map(t => t.innerText.replace(/\\s+/g, ' ')),"
                " clock: document.getElementById('cmp-clock').textContent,"
                " scrub: document.getElementById('cmp-scrub').value,"
                " legends: Array.from(document.querySelectorAll('.cmp-legend')).map(l => l.innerText.replace(/\\s+/g, ' ')) })")
    try:
        # a hash change within 200 ms of opening Compare shows the story asked for, not story A
        page.goto("http://127.0.0.1:%d/#compare" % port)
        page.wait_for_timeout(60)
        page.goto("http://127.0.0.1:%d/#compare?story=C-labour" % port)
        page.wait_for_selector("#cmp-play:not([disabled])", timeout=60000)
        active = page.evaluate("() => Array.from(document.querySelectorAll('.cmp-story.active, .cmp-goal.active')).map(b => b.textContent)")
        if not active or not active[0].startswith("C"):
            _fail("a hash change right after opening Compare did not show C-labour: %r" % (active,))
        if "Fewer labour hours" not in " ".join(active):
            _fail("the goal chip of C-labour is not the active one: %r" % (active,))
        # skip to the end of the day at every speed: the same tiles, the same clock
        seen = []
        for sp in (60, 300, 900, 1800):
            _set_speed(page, sp)
            page.click("#cmp-end")
            page.wait_for_timeout(250)
            seen.append(page.evaluate(tiles_js))
        for sp, r in zip((300, 900, 1800), seen[1:]):
            if r["tiles"] != seen[0]["tiles"] or r["clock"] != seen[0]["clock"] or r["legends"] != seen[0]["legends"]:
                _fail("end of day at x%d differs from x60: %r vs %r" % (sp, r, seen[0]))
        # the bar's clock is the stage's clock (floored to the minute) while playing
        _set_speed(page, 1800)
        page.evaluate("() => { const s = document.getElementById('cmp-scrub'); s.value = 100; s.dispatchEvent(new Event('input', { bubbles: true })); }")
        page.click("#cmp-play")
        page.wait_for_timeout(700)
        page.click("#cmp-play")
        bad = page.evaluate(
            "() => { const c = window.__ctls[0]; const t = c.getTime(); const d = c.debugState(t);"
            " return { bar: document.getElementById('cmp-clock').textContent, stage: d.clock, t: t }; }")
        if bad["bar"] != bad["stage"]:
            _fail("the bar clock and the stage clock differ at x1800: %r" % (bad,))
        # the bar is opaque and never sits on a legend, at any scroll position
        alpha = page.evaluate(
            "() => getComputedStyle(document.getElementById('cmp-controls')).backgroundColor")
        if alpha.startswith("rgba") and not alpha.rstrip(")").endswith(", 1"):
            _fail("the player bar is see-through: %r" % alpha)
        cover = ("() => { const bar = document.getElementById('cmp-controls').getBoundingClientRect(); const hits = [];"
                 " document.querySelectorAll('.cmp-lg').forEach(x => { const q = x.getBoundingClientRect();"
                 " if (q.bottom <= 0 || q.top >= innerHeight) return;"
                 " const e = document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2);"
                 " if (e && e.closest('#cmp-controls')) hits.push(x.innerText.replace(/\\s+/g, ' ')); });"
                 " return hits; }")
        # HERO1: a legend is the key above its floor, plain page content in the flow (it never floats over a floor),
        # so at first view the bar is never on it; scrolled up above the bar, no legend is under it either
        lay = page.evaluate(
            "() => Array.from(document.querySelectorAll('.cmp-legend')).map(l => { const m = l.parentElement.querySelector('.cmp-mount');"
            " return { pos: getComputedStyle(l).position, above: m ? l.getBoundingClientRect().bottom <= m.getBoundingClientRect().top + 1 : true }; })")
        for item in lay:
            if item["pos"] not in ("static", "relative") or not item["above"]:
                _fail("a legend is not in the flow above its floor: %r" % (item,))
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(80)
        first = page.evaluate(cover)
        if first:
            _fail("the player bar covers a legend at first view: %r" % (first,))
        n_leg = page.evaluate("() => document.querySelectorAll('.cmp-legend').length")
        for k in range(n_leg):
            page.evaluate(
                "k => { const l = document.querySelectorAll('.cmp-legend')[k]; const bar = document.getElementById('cmp-controls').getBoundingClientRect();"
                " const q = l.getBoundingClientRect(); window.scrollTo(0, Math.max(0, q.bottom + window.scrollY - (bar.top - 12))); }", k)
            page.wait_for_timeout(80)
            hits = page.evaluate(cover)
            if hits:
                _fail("the player bar covers a legend scrolled above it: %r" % (hits,))
        page.evaluate("() => window.scrollTo(0, 0)")
        # zoom on the dock shows every truck lane whole
        _set_speed(page, 60)
        page.click("[data-view='dock']")
        page.wait_for_timeout(300)
        for m in (150, 480):
            page.evaluate("(m) => { const s = document.getElementById('cmp-scrub'); s.value = m; s.dispatchEvent(new Event('input', { bubbles: true })); }", m)
            page.wait_for_timeout(250)
            z = page.evaluate(
                "() => window.__ctls.slice(0, 2).map(c => { const F = c._lastF; const G = F._G; const w = F.zoom;"
                " return { lanes: G.lanes.map(l => [l.x, l.x + l.w]), pile: G.pile ? [G.pile.x, G.pile.x + G.pile.w] : null,"
                " x0: w.x0, x1: w.x0 + w.ww }; })")
            for side in z:
                spans = side["lanes"] + ([side["pile"]] if side["pile"] else [])
                for a, b in spans:
                    if a < side["x0"] - 0.5 or b > side["x1"] + 0.5:
                        _fail("zoom on the dock cuts a lane at minute %d: lane %r, window %r" % (m, (a, b), side))
        # zoom on the order at x60 keeps the followed picker, cart and ring in the window all the way
        page.click("[data-view='order']")
        page.wait_for_timeout(300)
        page.evaluate("() => { const s = document.getElementById('cmp-scrub'); s.value = 0; s.dispatchEvent(new Event('input', { bubbles: true })); }")
        page.click("#cmp-play")
        out = []
        for _ in range(14):
            page.wait_for_timeout(500)
            out.append(page.evaluate(
                "() => window.__ctls.slice(0, 2).map(c => { const w = c._lastF.zoom; return w && w.bb ? [w.bb.x0 >= w.x0 - 0.5 || w.x0 <= 0.5,"
                " w.bb.x1 <= w.x0 + w.ww + 0.5 || w.x0 + w.ww >= 1279.5, w.bb.y0 >= w.y0 - 0.5 || w.y0 <= 0.5,"
                " w.bb.y1 <= w.y0 + w.wh + 0.5, w.mode] : null; })"))
        page.click("#cmp-play")
        framed = [r for row in out for r in row if r]
        if not framed:
            _fail("zoom on the order never had a picker to follow")
        for r in framed:
            if not all(r[:4]):
                _fail("zoom on the order lost the followed picker from the window at x60: %r" % (framed[:6],))
    except Exception as exc:
        _fail("day end and bar checks: %s" % exc)
    if errs:
        _fail("page errors in the day end and bar checks: %s" % errs)
    ctx.close()


def _check_pickup_label(browser, port: int) -> None:
    """A change on the truck pickup time is named 'Truck pickup times', never by its raw id."""
    import json

    ctx = browser.new_context(viewport={"width": 1600, "height": 1000})
    errs: list = []

    def index_route(route):
        data = route.fetch().json()
        data["stories"] = sorted(set(data.get("stories", []) + ["C-pickup"]))
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    def pickup_route(route):
        data = json.loads((ROOT / "results" / "v4" / "stories" / "C.json").read_text(encoding="utf-8"))
        data["story_id"] = "C-pickup"
        for opt in data.get("options", []):
            if opt.get("id") == data.get("recommended"):
                opt.setdefault("changes", []).append(
                    {"rule": "pickup", "kind": "pickup", "from_short": {"en": "16:00"},
                     "to_short": {"en": "15:30"}})
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    ctx.route("**/api/v4/stories/index", index_route)
    ctx.route("**/api/v4/stories/C-pickup", pickup_route)
    page = ctx.new_page()
    page.on("pageerror", lambda e: errs.append(str(e)))
    try:
        page.goto("http://127.0.0.1:%d/#compare?story=C-pickup" % port)
        page.wait_for_selector("#cmp-changes", timeout=30000)
        txt = page.evaluate("() => document.getElementById('cmp-changes').innerText")
    except Exception as exc:
        _fail("open C-pickup: %s" % exc)
    if "Truck pickup times:" not in txt or "pickup:" in txt.replace("Truck pickup times:", ""):
        _fail("pickup change is not named 'Truck pickup times': %r" % txt)
    if errs:
        _fail("page errors on C-pickup: %s" % errs)
    ctx.close()


def main() -> None:
    from opsr.studio.server import StudioHandler

    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except Exception:
                try:
                    browser = pw.chromium.launch(headless=True)
                except Exception as exc:
                    print("browser unavailable: %s" % exc)
                    raise SystemExit(1)
            errors: list = []
            page = browser.new_page(viewport={"width": 1600, "height": 1000})
            page.on("pageerror", lambda e: errors.append(str(e)))
            OUT.mkdir(parents=True, exist_ok=True)

            # a. Story A start: two drawn canvases.
            try:
                page.goto("http://127.0.0.1:%d/#compare?story=A" % port)
            except Exception as exc:
                _fail("open A: %s" % exc)
            page.wait_for_timeout(6000)
            if errors:
                _fail("page errors on A start: %s" % errors)
            try:
                page.screenshot(path=str(OUT / "A_start.png"))
            except Exception as exc:
                _fail("screenshot A_start: %s" % exc)
            try:
                n_canvas = page.evaluate(
                    "() => document.querySelectorAll('#compare-root canvas').length")
            except Exception as exc:
                _fail("count canvases: %s" % exc)
            if n_canvas != 2:
                _fail("expected 2 canvases in #compare-root, got %s" % n_canvas)
            try:
                lens = page.evaluate(
                    "() => Array.from(document.querySelectorAll('#compare-root canvas'))"
                    ".map(c => { try { return c.toDataURL().length; }"
                    " catch (e) { return -1; } })")
            except Exception as exc:
                _fail("canvas toDataURL: %s" % exc)
            for i, ln in enumerate(lens):
                if not isinstance(ln, (int, float)) or ln <= 20000:
                    _fail("canvas %d not drawn (dataURL length %r)" % (i, ln))

            # a2. Floors are not letterboxed; found + changes sections exist.
            try:
                dims = page.evaluate(
                    "() => Array.from(document.querySelectorAll('#compare-root canvas'))"
                    ".map(c => { var r = c.getBoundingClientRect();"
                    " return [r.width, r.height]; })")
            except Exception as exc:
                _fail("canvas sizes: %s" % exc)
            for i, (cw, ch) in enumerate(dims):
                if not (cw > 0 and ch > 0.75 * cw):
                    _fail("canvas %d still letterboxed (%rx%r)" % (i, cw, ch))
            try:
                found = page.evaluate(
                    "() => { var f = document.getElementById('cmp-found');"
                    " if (!f) return null;"
                    " return { h: (f.querySelector('h3') || {}).textContent,"
                    " rounds: f.querySelectorAll('.cmp-round').length,"
                    " chosen: f.querySelectorAll('.cmp-idea.cmp-chosen').length,"
                    " chart: f.querySelectorAll('svg.cmp-chart circle').length }; }")
            except Exception as exc:
                _fail("read found section: %s" % exc)
            if not found:
                _fail("#cmp-found section missing on A")
            if found["h"] != "How Meta Muse found this way":
                _fail("found section title %r" % found["h"])
            if found["rounds"] != 3:
                _fail("found section has %r rounds, want 3" % found["rounds"])
            if found["chosen"] < 1:
                _fail("no card marked chosen in found section")
            if found["chart"] < 1:
                _fail("found chart has no dots")
            try:
                chg = page.evaluate(
                    "() => { var c = document.getElementById('cmp-changes');"
                    " if (!c) return null;"
                    " return { h: (c.querySelector('h3') || {}).textContent,"
                    " n: c.querySelectorAll('li').length }; }")
            except Exception as exc:
                _fail("read changes box: %s" % exc)
            if not chg or chg["n"] < 1:
                _fail("changes box missing or empty (%r)" % (chg,))
            if chg["h"] != "What Meta Muse changed":
                _fail("changes box title %r" % chg["h"])
            try:
                page.screenshot(path=str(OUT / "A_full.png"), full_page=True)
            except Exception as exc:
                _fail("screenshot A_full: %s" % exc)

            # b. Play at x1800: clock moves, both km tiles > 0 and differ.
            try:
                clock0 = page.text_content("#cmp-clock") or ""
            except Exception as exc:
                _fail("read #cmp-clock: %s" % exc)
            try:
                _set_speed(page, 1800)
                page.click("#cmp-play")
            except Exception as exc:
                _fail("click x1800/play: %s" % exc)
            page.wait_for_timeout(5000)
            if errors:
                _fail("page errors while playing: %s" % errors)
            try:
                page.screenshot(path=str(OUT / "A_mid.png"))
            except Exception as exc:
                _fail("screenshot A_mid: %s" % exc)
            try:
                clock1 = page.text_content("#cmp-clock") or ""
            except Exception as exc:
                _fail("read #cmp-clock after play: %s" % exc)
            if clock1 == clock0:
                _fail("clock did not change after play (%r)" % clock0)
            try:
                cur_km = page.text_content("#cmp-cur-km") or ""
                new_km = page.text_content("#cmp-new-km") or ""
            except Exception as exc:
                _fail("read km tiles: %s" % exc)
            try:
                cur_f = float(cur_km.strip().split()[0])
                new_f = float(new_km.strip().split()[0])
            except Exception:
                _fail("km tiles not numbers (%r, %r)" % (cur_km, new_km))
            if not (cur_f > 0 and new_f > 0):
                _fail("km tiles not above 0 (%r, %r)" % (cur_km, new_km))
            if cur_f == new_f:
                _fail("km tiles do not differ (%r, %r)" % (cur_km, new_km))

            # c. Focus toggle hides/shows the new panel.
            try:
                page.click("#cmp-focus-cur")
            except Exception as exc:
                _fail("click #cmp-focus-cur: %s" % exc)
            page.wait_for_timeout(300)
            try:
                vis = page.evaluate(
                    "() => { var el = document.querySelector('.cmp-panel.cmp-new');"
                    " if (!el) return 'missing';"
                    " var s = getComputedStyle(el);"
                    " var r = el.getBoundingClientRect();"
                    " return (s.display !== 'none' && r.width > 0 && r.height > 0)"
                    " ? 'visible' : 'hidden'; }")
            except Exception as exc:
                _fail("check new panel visibility: %s" % exc)
            if vis != "hidden":
                _fail(".cmp-panel.cmp-new still displayed after focus (%r)" % vis)
            try:
                page.screenshot(path=str(OUT / "A_focus.png"))
            except Exception as exc:
                _fail("screenshot A_focus: %s" % exc)
            try:
                page.click("#cmp-focus-cur")
            except Exception as exc:
                _fail("click #cmp-focus-cur again: %s" % exc)
            page.wait_for_timeout(300)
            try:
                vis2 = page.evaluate(
                    "() => { var el = document.querySelector('.cmp-panel.cmp-new');"
                    " if (!el) return 'missing';"
                    " var s = getComputedStyle(el);"
                    " var r = el.getBoundingClientRect();"
                    " return (s.display !== 'none' && r.width > 0 && r.height > 0)"
                    " ? 'visible' : 'hidden'; }")
            except Exception as exc:
                _fail("recheck new panel visibility: %s" % exc)
            if vis2 != "visible":
                _fail(".cmp-panel.cmp-new not displayed after unfocus (%r)" % vis2)

            # d. Scrub to end: clock changes again.
            try:
                page.evaluate(
                    "() => { var el = document.getElementById('cmp-scrub');"
                    " el.value = el.max;"
                    " el.dispatchEvent(new Event('input')); }")
            except Exception as exc:
                _fail("set scrubber to max: %s" % exc)
            page.wait_for_timeout(1000)
            if errors:
                _fail("page errors after scrub: %s" % errors)
            try:
                page.screenshot(path=str(OUT / "A_end.png"))
            except Exception as exc:
                _fail("screenshot A_end: %s" % exc)
            try:
                clock2 = page.text_content("#cmp-clock") or ""
            except Exception as exc:
                _fail("read #cmp-clock after scrub: %s" % exc)
            if clock2 == clock1:
                _fail("clock did not change after scrub (%r)" % clock1)

            # d2. VIZ1: where items are. A legend under each stage in plain words,
            # a follow-an-order line that moves with the clock, and no product code
            # or forklift word anywhere on the page.
            LEGEND = ["On the shelf", "In a cart", "Waiting to pack", "Being packed",
                      "Staged at the dock", "On a truck", "Left behind"]
            try:
                leg = page.evaluate(
                    "() => ['cur', 'new'].map(s => { var el = document.getElementById('cmp-legend-' + s);"
                    " return el ? { text: el.innerText, imgs: el.querySelectorAll('img').length } : null; })")
            except Exception as exc:
                _fail("read legends: %s" % exc)
            for side, item in zip(("cur", "new"), leg):
                if not item:
                    _fail("legend under the %s stage is missing" % side)
                for want in LEGEND:
                    if want not in item["text"]:
                        _fail("legend %s lacks %r: %r" % (side, want, item["text"]))
                if item["imgs"] != 7:
                    _fail("legend %s has %r glyphs, want 7" % (side, item["imgs"]))
                # the unit of every number is written out: four item counts, three box counts
                import re as _re
                n_items = len(_re.findall(r"\bitems?\b", item["text"]))
                n_boxes = len(_re.findall(r"\bbox(?:es)?\b", item["text"]))
                if n_items != 4 or n_boxes != 3:
                    _fail("legend %s does not name its units (4 items, 3 boxes): %r" % (side, item["text"]))
                if _re.search(r"\b1\s+(items|boxes)\b", item["text"]):
                    _fail("legend %s says '1 items' or '1 boxes': %r" % (side, item["text"]))
            try:
                page.click("#cmp-end")
                page.check("#cmp-follow")
            except Exception as exc:
                _fail("click follow an order: %s" % exc)
            page.wait_for_timeout(400)
            follow_texts = []
            for tmin in (1, 60, 200, 400, None):
                try:
                    page.evaluate(
                        "(t) => { var el = document.getElementById('cmp-scrub');"
                        " el.value = t === null ? el.max : String(t);"
                        " el.dispatchEvent(new Event('input')); }", tmin)
                    page.wait_for_timeout(250)
                    got = page.evaluate(
                        "() => ['cur', 'new'].map(s => { var el = document.getElementById('cmp-follow-' + s);"
                        " return el && !el.hidden ? el.textContent : null; })")
                except Exception as exc:
                    _fail("read follow line at %r: %s" % (tmin, exc))
                if not got[0] or not got[1]:
                    _fail("follow line missing at %r: %r" % (tmin, got))
                for line in got:
                    if not line.startswith("Order ") or " · " not in line:
                        _fail("follow line has the wrong shape: %r" % line)
                follow_texts.extend(got)
            if len(set(follow_texts)) < 3:
                _fail("follow line does not change as the day plays: %r" % follow_texts)
            try:
                codes = page.evaluate(
                    "async () => { var d = await (await fetch('/api/v4/stories/A')).json();"
                    " var out = []; ['current', 'new'].forEach(w => { var r = d.runs && d.runs[w];"
                    " ((r && r.items) || []).forEach(it => { out.push(String(it[0])); out.push(String(it[1])); }); });"
                    " return out; }")
                body = page.evaluate(
                    "() => document.getElementById('compare-root').innerText")
            except Exception as exc:
                _fail("read product codes: %s" % exc)
            import re
            tokens = set(re.findall(r"[A-Za-z0-9]+", " ".join(follow_texts) + " " + " ".join(
                item["text"] for item in leg)))
            clash = sorted(c for c in set(codes) if c in tokens)
            if clash:
                _fail("product codes in the legend or follow line: %r" % clash[:5])
            if "forklift" in body.lower():
                _fail("the word forklift appears on the page")
            try:
                page.uncheck("#cmp-follow")
            except Exception as exc:
                _fail("uncheck follow: %s" % exc)
            page.wait_for_timeout(200)
            if errors:
                _fail("page errors in the items checks: %s" % errors)

            # e. A story without a new way shows the note (found by lookup).
            try:
                no_new_id = page.evaluate(
                    "async () => { var ix = await (await fetch('/api/v4/stories/index')).json();"
                    " var ids = (ix.stories || []).filter(s => /^[A-Z]$/.test(s));"
                    " for (var i = 0; i < ids.length; i++) {"
                    " var d = await (await fetch('/api/v4/stories/' + ids[i])).json();"
                    " if (d && d.runs && d.runs.new === null) return ids[i]; }"
                    " return null; }")
            except Exception as exc:
                _fail("look up stories: %s" % exc)
            target = no_new_id or "B"
            try:
                page.goto("http://127.0.0.1:%d/#compare?story=%s" % (port, target))
            except Exception as exc:
                _fail("open %s: %s" % (target, exc))
            page.wait_for_timeout(6000)
            if errors:
                _fail("page errors on %s: %s" % (target, errors))
            try:
                page.screenshot(path=str(OUT / "B.png"))
            except Exception as exc:
                _fail("screenshot B: %s" % exc)
            if no_new_id:
                try:
                    no_new = page.text_content("#cmp-no-new") or ""
                except Exception as exc:
                    _fail("read #cmp-no-new: %s" % exc)
                if "no updated way" not in no_new.lower():
                    _fail("#cmp-no-new missing 'no updated way' (%r)" % no_new)
            else:
                try:
                    nc = page.evaluate(
                        "() => document.querySelectorAll('#compare-root canvas').length")
                    shown = page.evaluate(
                        "() => { var el = document.querySelector('.cmp-panel.cmp-new');"
                        " if (!el) return false;"
                        " var r = el.getBoundingClientRect();"
                        " return getComputedStyle(el).display !== 'none'"
                        " && r.width > 0 && r.height > 0; }")
                except Exception as exc:
                    _fail("read B panels: %s" % exc)
                if nc != 2:
                    _fail("expected 2 canvases on B, got %s" % nc)
                if not shown:
                    _fail("Updated by Meta Muse panel not shown on B")
                print("no story without a new way; no-new-way note not exercised")

            if errors:
                _fail("page errors: %s" % errors)

            # f. Goal chips and band, with in-memory C-walking data.
            _check_goal(browser, port)
            # g. Floors first, the player bar, Details, zoom, and the pickup label.
            _check_layout(browser, port)
            _check_day_end_and_bar(browser, port)
            _check_pickup_label(browser, port)
            browser.close()
    finally:
        server.shutdown()
    print("compare checks PASS")


if __name__ == "__main__":
    main()
