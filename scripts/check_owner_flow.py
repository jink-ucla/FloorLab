"""Owner flow check (UI1b): static asserts + optional browser screenshots."""
from __future__ import annotations
import socket
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "results" / "v4" / "owner_check"
STATIC = ROOT / "opsr" / "studio" / "static"
OWNER = STATIC / "owner"


WAIT_MS = 45000


def _free_port() -> int:
    for port in range(9340, 9370):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port")


def static_checks() -> None:
    """Assert stepper, checklist, doors, tiles, and no titles."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    owner = (OWNER / "owner.js").read_text(encoding="utf-8")
    for label in ("1 Your warehouse", "2 Your floor today", "3 What slows you down",
                  "4 The better way", "5 Your plan"):
        assert label in owner, label
    for item in ("Floor", "Orders", "Where items live", "Current way",
                 "Crew and money", "Trucks", "Model check numbers"):
        assert item in owner, item
    assert '"Calibration"' not in owner, "the checklist row is named after its door"
    for door in ("Answer questions", "Photo or sketch of your floor", "Edit your floor",
                 "Order file (CSV)", "Tell us in your own words"):
        assert door in owner, door
    for tile in ("Small shelving room", "Two-block cart floor",
                 "Pallet-rack DC", "Parts and kitting store"):
        assert tile in owner, tile
    for tab in ("Spaghetti diagram", "Follow one worker",
                "Where the day goes", "Floor map"):
        assert tab in owner, tab
    assert "Model check first" in owner
    assert "out of date" in owner
    assert "Skip to end of day" in owner
    assert "FIXTURE DATA - not a simulation" in owner
    for path in OWNER.glob("*.js"):
        assert "title=" not in path.read_text(encoding="utf-8"), path.name
    assert 'id="owner-root"' in html
    # INT1: one Model check card, drawn from the bundle's own formatted lines.
    assert "fmtNum" not in owner, "the JS number formatter for the Model check is gone"
    assert "haveOwnerLines" in owner and "numText(b, ln.owner)" in owner
    assert "\\u00B7 You: about " in owner
    assert "an hour" in owner and "(1/h)" not in owner
    # INT2: screen 2 inputs do what they say; money is plain text with one Change button.
    assert "data-money" not in owner and "markEdited" not in owner and "seconds_per_line" not in owner
    assert "owner-money-change" in owner and "owner-money-stale" in owner and "setRule" in owner
    assert "e.raw || e.message" in owner and "plainJobError" in owner
    # LAY1: every owner-screen stage carries the one control bar built in stage.js.
    stage = (OWNER / "stage.js").read_text(encoding="utf-8")
    for marker in ("owner-bar", "Loading", "Skip to end of day", "SPEEDS = [1, 2, 3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 450, 600, 900, 1200, 1800]",
                   "owner-bar-speedrange", "pointerdown", "mountBar"):
        assert marker in stage, marker
    assert "mountBar" in owner and "mountBar" in (OWNER / "owner_results.js").read_text(encoding="utf-8")
    # FLOW1: step 2 is the original view; the confirmation card, the waiting card and the empty states have their words.
    for words in ("Your floor is saved", "What we will assume", "Simulate a day on it", "Keep editing",
                  "Simulating a day on your floor", "Want to make it better? Pick what to improve",
                  "Your floor is saved. Simulate a day on it now.", "Simulate my floor",
                  "Describe your floor on step 1 first: a photo, Edit your floor or the questions.",
                  "No order file yet: we will use", "Add one number you know (a stopwatch time for one pick, or how many orders you finish a day)",
                  "of how you work today, just below"):
        assert words in owner, words
    assert "We have not built your floor yet" not in owner and "Build my floor" not in owner
    results = (OWNER / "owner_results.js").read_text(encoding="utf-8")
    assert "setGoal: presetGoal" in results and "goals: goalList" in results
    print("static checks PASS")


def timeline_checks(page, shot: str) -> None:
    """The video-player style bar under a stage: play, a draggable day timeline with clock labels, speeds, skip."""
    page.wait_for_selector("#owner-root .owner-bar", timeout=WAIT_MS)
    assert page.locator("#owner-root .owner-bar").count() == 1
    page.wait_for_function("() => document.querySelector('#owner-root .owner-bar').getAttribute('data-bar-ready') === 'yes'",
                           timeout=WAIT_MS)
    # SPD1: one labelled speed slider (x1 to x1800) replaces the speed buttons
    slider = page.locator("#owner-root .owner-bar-speedrange")
    assert slider.count() == 1 and page.locator("#owner-root [data-speed]").count() == 0
    assert slider.get_attribute("type") == "range" and slider.get_attribute("aria-label") == "Playback speed"
    assert slider.get_attribute("min") == "0" and slider.get_attribute("max") == "19"
    assert page.locator("#owner-root .owner-bar-tick").count() >= 3, "clock labels on the timeline"
    assert page.locator("#owner-root .owner-bar-skip").inner_text().strip() == "Skip to end of day"
    play = page.locator("#owner-root .owner-bar-play")
    assert play.inner_text().strip() in ("Play", "Pause"), play.inner_text()
    if play.inner_text().strip() == "Pause":
        play.click()  # the scene card is playing by itself; the first press takes over
    page.locator("#owner-root .owner-bar-track").scroll_into_view_if_needed()
    box = page.locator("#owner-root .owner-bar-track").bounding_box()
    assert box and box["width"] > 300, box
    start = page.locator("#owner-root .owner-bar-clock").inner_text().strip()
    page.mouse.click(box["x"] + box["width"] * 0.7, box["y"] + 30)
    page.wait_for_timeout(300)
    page.screenshot(path=str(OUT / (shot + "_timeline.png")))
    jumped = page.locator("#owner-root .owner-bar-clock").inner_text().strip()
    assert jumped != start, (start, jumped)
    pct = page.evaluate("() => parseFloat(document.querySelector('#owner-root .owner-bar-handle').style.left)")
    assert 55 < pct < 85, pct
    page.mouse.move(box["x"] + box["width"] * 0.7, box["y"] + 30)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.2, box["y"] + 30, steps=6)
    page.mouse.up()
    page.wait_for_timeout(200)
    dragged = page.evaluate("() => parseFloat(document.querySelector('#owner-root .owner-bar-handle').style.left)")
    assert 10 < dragged < 35, dragged
    slider.focus()
    page.keyboard.press("End")
    assert page.locator("#owner-root .owner-bar-speedlabel").inner_text().strip().startswith("x1800")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")  # x1200, then x900
    assert page.locator("#owner-root .owner-bar-speedlabel").inner_text().strip() == "x900 · 1 hour in 4 s"
    assert slider.get_attribute("aria-valuetext") == "x900 · 1 hour in 4 s"
    if play.inner_text().strip() == "Pause":
        play.click()
    play.click()
    page.wait_for_function("() => document.querySelector('#owner-root .owner-bar-play').innerText.trim() === 'Pause'",
                           timeout=10000)
    play.click()


def step2_order_checks(page) -> None:
    """FLOW1: Watch your day comes first, then Make it better, then the existing cards; both empty states."""
    ids = page.evaluate("""() => Array.from(document.querySelectorAll('#owner-screen > .owner-card')).map((c) => c.id)""")
    for need in ("owner-watch-card", "owner-better-card", "owner-current-card", "owner-model-card", "owner-views-card"):
        assert need in ids, (need, ids)
    assert ids.index("owner-watch-card") < ids.index("owner-better-card") < ids.index("owner-current-card") \
        < ids.index("owner-model-card"), ids
    goals = [t.strip() for t in page.locator("#owner-better-goals button").all_inner_texts()]
    assert len(goals) == 6 and "Shorter walks" in goals and "Improve the whole process" in goals, goals
    assert "Want to make it better? Pick what to improve:" in page.locator("#owner-better-card").inner_text()
    assert page.locator("#owner-better-prompt").inner_text().strip() == "", "no end-of-day prompt before the day ends"
    page.locator("#owner-skip").click()
    page.wait_for_function("() => document.querySelector('#owner-better-prompt').innerText.indexOf('Want to make it better?') >= 0",
                           timeout=WAIT_MS)
    # No floor at all, then a floor that is saved but not simulated.
    page.evaluate("() => { window.OwnerFlow.update({config: {}}); window.OwnerFlow.go(2); }")
    page.wait_for_selector("#owner-needs-build", timeout=WAIT_MS)
    text = page.locator("#owner-needs-build").inner_text()
    assert "Describe your floor on step 1 first: a photo, Edit your floor or the questions." in text, text
    assert "order file" not in text, text
    for words in ("Edit your floor", "Use a photo or sketch", "Answer the floor questions"):
        assert page.get_by_role("button", name=words).count() >= 1, words
    assert page.locator("#owner-to-step1").count() == 1
    page.evaluate("""() => window.OwnerFlow.update({config: {layout: {n_aisles: 12, bays_per_side: 20}, orders: {per_day: 68}},
        method: 'floor editor', checklist: [{item: 'floor', status: 'done', by: 'floor editor', group: 'floor'}]})""")
    page.evaluate("() => window.OwnerFlow.go(1)")
    page.wait_for_selector("#owner-confirm-card", timeout=WAIT_MS)
    page.evaluate("() => window.OwnerFlow.go(2)")
    page.wait_for_selector("#owner-simulate", timeout=WAIT_MS)
    text = page.locator("#owner-needs-build").inner_text()
    assert "Your floor is saved. Simulate a day on it now." in text, text
    assert "No order file yet: we will use a standard day of about 68 orders." in text, text
    assert page.locator("#owner-simulate").inner_text().strip() == "Simulate my floor"


def browser_checks() -> bool:
    """Run the Playwright flow in headless Edge; raise on any failure."""
    from playwright.sync_api import sync_playwright
    from opsr.studio.server import StudioHandler
    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    errors: list = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            OUT.mkdir(parents=True, exist_ok=True)
            page.goto("http://127.0.0.1:%d/#owner?story=fixture&screen=1" % port)
            page.wait_for_selector(".owner-step", timeout=WAIT_MS)
            page.screenshot(path=str(OUT / "s1_start.png"))
            assert page.locator(".owner-step").count() == 5
            page.goto("http://127.0.0.1:%d/#owner?story=fixture&screen=2" % port)
            page.wait_for_selector("#owner-current-card", timeout=WAIT_MS)
            page.wait_for_selector("#owner-skip", timeout=WAIT_MS)
            page.screenshot(path=str(OUT / "s2_current_way.png"))
            card = page.locator("#owner-current-card").inner_text()
            assert page.locator("#owner-current-card input[type=text], #owner-current-card input:not([type])").count() == 0
            assert page.locator("#owner-current-card [data-money]").count() == 0
            assert page.locator("#owner-current-card select[data-rule]").count() == 0, "one option is plain text"
            assert "$0 an hour" not in card, card
            assert "Model: n/a" not in page.inner_text("body"), "a check line with no values is not shown"
            assert page.locator("#owner-money-change").count() == 1
            page.locator("#owner-money-change").click()
            page.wait_for_selector('[data-qgroup="crew_money"]', timeout=WAIT_MS)
            labels = page.locator(".door-questions .door-field span").all_inner_texts()
            assert labels and not any("_" in t or "(count)" in t or "(money)" in t for t in labels), labels
            page.goto("http://127.0.0.1:%d/#owner?story=fixture&screen=2" % port)
            page.wait_for_selector("#owner-current-card", timeout=WAIT_MS)
            skip = page.locator("#owner-skip")
            if skip.count():
                # EASY1: the four tabs are on from the start; a press before the end skips to it and shows the view
                tabs_before = page.locator(".owner-view-tab[disabled]").count()
                assert tabs_before == 0, tabs_before
                skip.click()
                page.wait_for_function("document.querySelector('#owner-better-prompt').innerText.indexOf('Want to make it better?') >= 0",
                                       timeout=WAIT_MS)
                page.screenshot(path=str(OUT / "s2_day_end.png"))
                for i, name in enumerate(["spaghetti", "follow", "daybars", "floormap"]):
                    page.locator(".owner-view-tab").nth(i).click()
                    page.wait_for_function("document.querySelector('#owner-view-out').textContent.length > 0",
                                           timeout=WAIT_MS)
                    page.screenshot(path=str(OUT / ("s2_view_%s.png" % name)))
            # LAY1: a gallery floor has a real stage, so its Watch your day card carries the whole player bar.
            page.close()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto("http://127.0.0.1:%d/#owner?story=A&screen=2" % port)
            page.wait_for_selector("#owner-current-card", timeout=WAIT_MS)
            timeline_checks(page, "s2")
            step2_order_checks(page)
            page.close()
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto("http://127.0.0.1:%d/#owner" % port)
            page.wait_for_selector(".owner-check-list", timeout=WAIT_MS)
            page.wait_for_function("document.body.innerText.indexOf('Sam') >= 0", timeout=WAIT_MS)
            page.screenshot(path=str(OUT / "s1_default_story.png"))
            body = page.inner_text("body")
            assert "FIXTURE DATA" not in body, "fixture ribbon on default story"
            assert page.locator(".owner-ribbon").count() == 0
            assert "Sam" in body, "default story is not Sam's floor"
            check = page.locator(".owner-check-list").inner_text()
            assert check.count("to do") == 7, check  # the owner's own list starts empty (OWN2 MUST 7)
            assert "Model check numbers" in check and "Calibration" not in check, check
            assert page.locator('[data-check-group="calibration"]').first.inner_text().startswith("Model check numbers")
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
    print("browser checks PASS")
    return True


def main() -> None:
    """Run static checks, then the browser flow (Edge required)."""
    import traceback

    static_checks()
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        browser_checks()
    except ImportError as exc:
        print("browser missing: Playwright is not installed (%s)" % exc)
        raise SystemExit(2)
    except Exception as exc:
        tb = traceback.extract_tb(exc.__traceback__)
        last = "%s:%d in %s" % (tb[-1].filename, tb[-1].lineno, tb[-1].name) if tb else "<no traceback>"
        if "Executable doesn't exist" in str(exc) or "browser has not been found" in str(exc).lower():
            print("browser missing: Edge not available for channel=msedge (%s)" % exc)
            raise SystemExit(2)
        print("browser flow failed: %s: %s (%s)" % (type(exc).__name__, exc, last))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
