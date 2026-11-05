"""FLOW1: the first look. Browser walk in mock mode (Playwright, Edge): describe a floor with no order file,
confirm it, see the day, pick a goal from "Make it better", and follow it to Compare.

Run: MODEL_API_KEY= FLOORLAB_MUSE=mock PYTHONIOENCODING=utf-8 python scripts/check_first_look.py [--extras]
The Ask Muse step on a new floor takes about 10 minutes in mock mode; FIRST_LOOK_JOB_MIN sets how long to wait (25).
"""
from __future__ import annotations
import os
import re
import socket
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "results" / "v4" / "first_look_check"
WAIT = 45000
BUILD_MS = 12 * 60 * 1000
JOB_MS = int(os.environ.get("FIRST_LOOK_JOB_MIN", "25")) * 60 * 1000
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c626001000000ffff0300000600055bf909350000000049454e44ae426082")
TIMINGS: dict = {}
_STEP = [0]


def step(text: str) -> None:
    _STEP[0] += 1
    print("STEP %02d: %s" % (_STEP[0], text), flush=True)


def check(cond, text: str) -> None:
    if not cond:
        raise AssertionError(text)
    print("   ok: %s" % text, flush=True)


def _free_port() -> int:
    for port in range(9340, 9370):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port between 9340 and 9369")


def _shot(page, name: str) -> None:
    try:
        page.screenshot(path=str(OUT / (name + ".png")))
    except Exception:
        pass


def _use_floor(page, aisles: int) -> None:
    """Edit your floor: set the aisles, press Use this floor."""
    page.wait_for_selector(".door-layout .le-root", timeout=WAIT)
    page.locator('.door-layout .le-num[data-le-key="n_aisles"]').fill(str(aisles))
    page.locator(".door-layout [data-le-use]").click()


def describe_and_confirm(page, base: str) -> None:
    step("step 1 with no order file: the build button waits for a floor only")
    page.goto(base + "#owner")
    page.wait_for_selector("[data-check-group]", timeout=WAIT)
    # EASY1: no dead button before a floor: Set up my floor opens the editor on a standard floor
    check(page.locator("#owner-build").count() == 0, "there is no dead Simulate my floor button before any floor")
    check(page.locator("#owner-setup-floor").is_enabled(), "Set up my floor is on")
    check(page.locator("#owner-setup-floor").inner_text().strip() == "Set up my floor", "the button says Set up my floor")
    check(page.get_by_role("button", name="Use a photo or sketch instead").is_enabled(), "the photo door is one press away")
    check(page.locator("#owner-confirm-card").count() == 0, "no card before a floor is saved")

    step("Set up my floor: the editor opens in view, with one line saying it is a standard floor")
    page.locator("#owner-setup-floor").click()
    page.wait_for_selector(".door-layout .le-root", timeout=WAIT)
    check("Here is a standard floor" in page.locator("#owner-door-note").inner_text(), "the editor says it is a standard floor")
    check(page.evaluate("() => { const r = document.querySelector('#owner-door-host').getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight; }"),
          "the door is scrolled into view")
    check(page.evaluate("() => !!document.activeElement.closest('#owner-door-host')"), "the focus is inside the door")

    step("the questions door (no drawing of its own): saving floor answers shows the 'Your floor is saved' card")
    page.locator('[data-check-group="floor"]').first.click()
    page.wait_for_selector("[data-qgroup]", timeout=WAIT)
    page.locator('[data-qkey="n_aisles"]').first.fill("12")
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_selector("#owner-confirm-card", timeout=WAIT)
    _shot(page, "confirm_card")
    check(page.evaluate("() => document.querySelector('#owner-screen').firstElementChild.id") == "owner-confirm-card",
          "the card is at the top of step 1")
    check(page.locator("#owner-confirm-card h3").inner_text().strip() == "Your floor is saved",
          "the heading says what happened; it does not ask again")
    check(page.locator("#owner-confirm-draw svg").count() == 1, "a top-down drawing of the saved floor")
    check(page.locator("#owner-confirm-draw [data-le-handle][tabindex]").count() == 0, "the drawing has nothing to drag")
    summary = page.locator("#owner-confirm-summary").inner_text()
    check(summary.startswith("12 aisles"), "the summary sentence is the editor's: %s" % summary[:60])
    assume = page.locator("#owner-confirm-assume").inner_text()
    check("a standard day" in assume and "Load your order file for your real days" in assume,
          "the standard day is said plainly")
    for word in ("Crew:", "Shift hours:", "Truck times:"):
        check(word in assume, word + " is listed")
    check(page.locator("#owner-build").is_enabled(), "Simulate my floor is on without an order file")
    body = page.inner_text("#owner-confirm-card").lower()
    for word in ("template", "bundle", "calibration", "is this", "are you sure"):
        check(word not in body, "the card never says " + word)
    check(page.get_by_role("button", name="Simulate a day on it").count() == 1, "one button simulates")

    step("Keep editing: the card closes and the door stays open")
    page.get_by_role("button", name="Keep editing").click()
    check(page.locator("#owner-confirm-card").count() == 0, "the card is closed")
    check(page.locator("[data-qgroup]").count() >= 1, "the questions door is still open")
    check(page.locator("#owner-build").is_enabled(), "the build button still works")


def simulate_and_look(page) -> None:
    step("Edit your floor: the drawing and numbers are the check, so Use this floor saves and simulates at once")
    page.locator('[data-open-door="layout"]').first.click()
    t0 = time.time()
    _use_floor(page, 13)
    page.wait_for_selector("#owner-waiting", timeout=5000)
    TIMINGS["use_floor_to_waiting_card_s"] = round(time.time() - t0, 2)
    check("screen=2" in page.evaluate("() => location.hash"), "the owner is on step 2")
    check(page.locator("#owner-waiting h3").inner_text().startswith("Simulating a day on your floor"), "the waiting heading")
    check(page.locator("#owner-wait-floor svg").count() == 1, "the floor drawing is shown at once")
    check("so far" in page.locator("#owner-wait-time").inner_text() and "About a minute" not in page.locator("#owner-wait-time").inner_text(),
          "the timer counts the seconds so far and promises no total")
    check(page.locator("#owner-wait-bar").count() == 1, "a progress bar")
    check(page.locator("#owner-wait-stage").get_attribute("role") == "status", "the stage words are a status")
    check(page.locator(".owner-step.active").inner_text().startswith("2 Your floor today"), "step 2 is named Your floor today")
    _shot(page, "waiting")
    page.wait_for_selector("#owner-watch-card", timeout=BUILD_MS)
    TIMINGS["first_simulation_s"] = round(time.time() - t0, 1)
    print("   first simulation on a new floor with no numbers: %.1f s" % TIMINGS["first_simulation_s"], flush=True)

    step("the day stage first, then Make it better, then the existing cards")
    ids = page.evaluate("() => Array.from(document.querySelectorAll('#owner-screen > .owner-card')).map((c) => c.id)")
    check(ids[:2] == ["owner-watch-card", "owner-better-card"], "order: %s" % ids)
    check(ids.index("owner-better-card") < ids.index("owner-current-card") < ids.index("owner-model-card"),
          "then Your current way and the Model check")
    page.wait_for_selector("#owner-stage canvas, #owner-stage svg", timeout=WAIT)
    page.wait_for_selector("#owner-watch-card .owner-bar", timeout=WAIT)
    goals = [t.strip() for t in page.locator("#owner-better-goals button").all_inner_texts()]
    check(len(goals) == 6 and "Shorter walks" in goals, "six goal buttons: %s" % goals)
    better = page.locator("#owner-better-card").inner_text()
    check("Want to make it better? Pick what to improve:" in better, "the card asks")
    check("One step before Meta Muse can start:" in better, "it says One step before Meta Muse can start:")
    check("of how you work today, just below" in better, "it asks to confirm the lines")
    check(re.search(r"All \d+ lines below are how we work today", page.locator("#owner-current-card").inner_text()) is not None,
          "one owner press can say all lines are how they work")
    check(page.locator("input[data-confirm]:checked").count() == 0, "nothing is ticked before the owner presses")
    check(page.locator("#owner-views-card .owner-view-tab[disabled]").count() == 0, "the four view tabs are on from the start")
    _shot(page, "day_and_make_it_better")

    step("the end of the day repeats the prompt")
    check(page.locator("#owner-better-prompt").inner_text().strip() == "", "no prompt while the day plays")
    # The day ends on its own: no press on Skip to end of day.
    page.wait_for_function("() => document.querySelector('#owner-better-prompt').innerText.indexOf('Want to make it better?') >= 0",
                           timeout=120000)
    check(page.locator("#owner-better-prompt").inner_text().strip().startswith("Want to make it better? Pick what to improve"),
          "the one-line prompt under the stage")


def pick_goal_and_follow(page) -> None:
    step("pick Shorter walks: you land on what to do first")
    page.get_by_role("button", name="Shorter walks").click()
    page.wait_for_function("() => window.OwnerResults.goal() === 'walking'", timeout=WAIT)
    check("screen=2" in page.evaluate("() => location.hash"), "the owner stays on step 2: only the lines are left to confirm")
    check(page.get_by_role("button", name="Back to step 2").count() == 0, "there is no Back to step 2: the owner never left")
    check("template" not in page.locator("#owner-screen").inner_text().lower(), "no 'template' on screen")

    step("a stopwatch time typed in the door on the card runs the model check")
    page.get_by_role("button", name="Time 20 picks (about 15 min)").first.click()
    page.wait_for_selector('#owner-model-card [data-qgroup="stopwatch"]', timeout=WAIT)
    check("screen=2" in page.evaluate("() => location.hash"), "the stopwatch door opened on the card, not on step 1")
    page.locator('[data-qkey="measured_s"]').fill("480")
    t0 = time.time()
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_function("() => { const o = document.querySelector('.door-out'); return (o && o.innerText.indexOf('Saved') >= 0) || document.querySelector('#owner-waiting, #owner-watch-card'); }",
                           timeout=WAIT)
    check(page.locator("#owner-confirm-card").count() == 0, "a stopwatch save does not ask about the floor again")
    if page.locator("#owner-waiting, #owner-watch-card").count() == 0 or "screen=2" not in page.evaluate("() => location.hash"):
        # the door kept the owner on step 1 (it did not ask for the check): take the same road by hand
        page.locator('.owner-step[data-screen="2"]').click()
        page.wait_for_selector("#owner-current-card", timeout=WAIT)
        check(page.locator("#owner-stale").count() == 1, "step 2 says the answers changed")
        better = page.locator("#owner-better-card").inner_text()
        check("Check the model again" in better and "You picked: Shorter walks." in better, "Make it better says what is next")
        check(page.locator("#owner-recheck").count() == 1, "exactly one re-check button")
        page.locator("#owner-recheck").click()
    else:
        check("screen=2" in page.evaluate("() => location.hash"), "the owner landed on step 2")
    page.wait_for_function("() => !document.querySelector('#owner-stale') && !document.querySelector('#owner-waiting') && document.querySelector('#owner-current-card')",
                           timeout=BUILD_MS)
    TIMINGS["check_again_with_stopwatch_s"] = round(time.time() - t0, 1)
    badge = page.locator(".gate-badge").first.inner_text().strip()
    check(badge in ("checked", "partly checked"), "the stopwatch opens the model check (%s)" % badge)
    check(page.evaluate("() => window.OwnerResults.goal()") == "walking", "the goal Shorter walks is kept")

    step("one press says all the lines are how the owner works today")
    check("of how you work today, just below" in page.locator("#owner-better-card").inner_text(),
          "the card still asks for the lines")
    n = page.locator("input[data-confirm]").count()
    page.locator("#owner-confirm-all").click()
    check(page.locator("input[data-confirm]:checked").count() == n, "all %d lines are ticked by that one press" % n)
    page.locator("input[data-confirm]").first.uncheck()
    check(page.locator("input[data-confirm]:checked").count() == n - 1, "a box can still be unticked")
    page.locator("input[data-confirm]").first.check()
    page.wait_for_selector("#owner-better-go", timeout=WAIT)
    check("One step before Meta Muse can start:" not in page.locator("#owner-better-card").inner_text(),
          "nothing is left to do before Muse")
    check(page.locator("#owner-current-go-btn").count() == 1, "the way on sits right under the current-way card")
    _shot(page, "ready_to_ask")

    step("step 1 now says See your day, not a dead button")
    page.locator('.owner-step[data-screen="1"]').click()
    page.wait_for_selector("#owner-see-day", timeout=WAIT)
    check(page.locator("#owner-build").count() == 0, "no Simulate my floor button while the build is fresh")
    page.locator("#owner-see-day").click()
    page.wait_for_selector("#owner-current-card", timeout=WAIT)

    step("step 3: the goal is Shorter walks; Ask Muse (mock)")
    page.locator("#owner-current-go-btn").click()
    page.wait_for_selector("#goal-card", timeout=WAIT)
    check(page.locator('#goal-card input.goal-radio[value="walking"]').is_checked(), "the goal Shorter walks is chosen")
    check(page.evaluate("() => document.activeElement && document.activeElement.id") == "goal-card",
          "the goal card has the focus on arrival")
    t0 = time.time()
    page.locator("#ask-improve").click()
    try:
        page.wait_for_function(
            "() => /screen=4/.test(location.hash) || /No change passed/.test(document.body.innerText) || "
            "/Confirm each line|gate closed|could not|Not available|try again/i.test((document.querySelector('#ask-note')||{innerText:''}).innerText)",
            timeout=JOB_MS)
    finally:
        TIMINGS["ask_muse_mock_s"] = round(time.time() - t0, 1)
        _shot(page, "after_ask")
        print("   ask note: %r" % (page.locator("#ask-note").first.inner_text() if page.locator("#ask-note").count() else None), flush=True)
    if "screen=4" in page.evaluate("() => location.hash"):
        TIMINGS["ask_result"] = "options found"
        step("step 4 opens on your own floor")
        check(page.locator("#owner-screen h2").first.inner_text().strip() == "The better way", "step 4 opens")
    else:
        body = page.inner_text("#owner-screen")
        check("No change passed the checks on the test days, so your current way stays." in body,
              "mock Muse's ideas on this standard floor all failed the checks, and the page says so plainly")
        TIMINGS["ask_result"] = "no change passed (nothing to show on step 4 for this floor)"


def example_floor_path(page, base: str) -> None:
    """The same path on an example floor whose better way is built: Make it better, step 3, step 4, step 5, Compare."""
    step("example floor A-walking: Make it better, then step 3 with the goal chosen")
    page.goto(base + "#owner?story=A-walking&screen=2")
    page.wait_for_selector("#owner-better-card", timeout=WAIT)
    ids = page.evaluate("() => Array.from(document.querySelectorAll('#owner-screen > .owner-card')).map((c) => c.id)")
    check(ids.index("owner-watch-card") < ids.index("owner-better-card") < ids.index("owner-current-card"), "card order: %s" % ids)
    better = page.locator("#owner-better-card").inner_text()
    if "One step before Meta Muse can start:" in better:
        print("   note: this example is gated: %s" % better[:120], flush=True)
    page.get_by_role("button", name="Shorter walks").click()
    if "One step before Meta Muse can start:" in better:
        check("screen=3" not in page.evaluate("() => location.hash"), "a gated example does not jump to step 3")
        return
    page.wait_for_function("() => /screen=3/.test(location.hash)", timeout=WAIT)
    check(page.evaluate("() => window.OwnerResults.goal()") == "walking", "Shorter walks is the chosen goal on step 3")
    page.wait_for_selector("#owner-screen h2", timeout=WAIT)
    step("step 4, step 5, then side by side")
    page.locator('.owner-step[data-screen="4"]').click()
    page.wait_for_selector("#owner-screen h2", timeout=WAIT)
    check("screen=4" in page.evaluate("() => location.hash"), "step 4 opens")
    page.locator('.owner-step[data-screen="5"]').click()
    page.wait_for_selector("#play-present", timeout=WAIT)
    check(page.locator("#play-present").inner_text().strip() == "Watch your way and the way updated by Meta Muse side by side",
          "the side-by-side link is on step 5")
    page.locator("#play-present").click()
    page.wait_for_function("() => document.querySelectorAll('#compare-root canvas').length >= 2", timeout=JOB_MS)
    check(page.locator("#compare-root canvas").count() >= 2, "Compare shows your way and the way updated by Meta Muse")
    _shot(page, "compare")


# A sample answer with every part of a reading: the plan turned, six docks, PACK and the unloading door placed.
# Narrow aisles at the reading's 0.5 confidence is a row the reader was unsure of.
FULL_READING = {"turned": "left_to_bottom", "n_aisles": 8, "bays_per_side": 14, "n_cross_aisles": 0, "n_docks": 6,
                "dock_at": [0.48, 0.58, 0.68, 0.78, 0.88, 0.96], "pack_at": 0.12, "in_wall": "front",
                "in_at": 0.8, "n_pack_stations": 5, "narrow": False, "confidence": 0.5,
                "labels_seen": ["Pallet Racks", "Motortruck Dock", "Bench Area"]}


def photo_walk(page, base: str) -> None:
    step("the photo door (test mode): plain lines, no 'is this right?' questions; Use this floor simulates")
    import json
    from opsr.lab import muse
    saved = {k: os.environ.get(k) for k in ("FLOORLAB_PHOTO_READER", "FLOORLAB_MUSE")}
    saved_mock = muse._SHARED_MOCK
    os.environ["FLOORLAB_PHOTO_READER"] = "muse"
    os.environ["FLOORLAB_MUSE"] = "mock"
    sketch = OUT / "sketch_photo.png"
    sketch.write_bytes(PNG + bytes([3]))
    try:
        # The studio runs in this process: its mock Muse gives FULL_READING as the stored sample answer.
        muse._SHARED_MOCK = muse.MockMuse(replies=dict(muse.MOCK_REPLIES, floor_reader=[json.dumps(FULL_READING)]))
        page.goto("about:blank")
        page.goto(base + "#owner")
        page.wait_for_selector("[data-check-group]", timeout=WAIT)
        page.locator('[data-open-door="photo"]').first.click()
        page.wait_for_selector(".door-photo", timeout=WAIT)
        page.set_input_files(".door-photo input[type=file]", str(sketch))
        page.wait_for_selector("#door-photo-read", timeout=60000)
        page.wait_for_selector(".door-photo .le-root", timeout=WAIT)
        check(page.locator("#owner-confirm-card").count() == 0, "no card after a reading")
        check(page.locator(".door-photo .door-field-row.unsure").count() >= 1, "the reading has a row the reader was unsure of")
        check(page.locator("[data-circle-answer]").count() == 0 and page.locator("#door-photo-confirm").count() == 0,
              "no yes/no questions and no That's my floor")
        check("press Use this floor" in page.locator("#door-photo-next").inner_text(), "one plain line says what to do")
        _shot(page, "photo_read")
        page.locator(".door-photo [data-le-use]").click()
        page.wait_for_selector("#owner-waiting, #owner-watch-card", timeout=WAIT)
        check("screen=2" in page.evaluate("() => location.hash"), "Use this floor took the owner to step 2")
    finally:
        muse._SHARED_MOCK = saved_mock
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def main() -> int:
    os.environ["FLOORLAB_MUSE"] = "mock"
    os.environ.pop("MODEL_API_KEY", None)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        print("browser missing: Playwright is not installed (%s)" % exc)
        return 2
    from opsr.studio.server import StudioHandler
    OUT.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d/" % port
    errors: list = []
    code = 0
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1600, "height": 1000})
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            if "--extras" not in sys.argv:  # --extras runs only the example floor and the photo door
                describe_and_confirm(page, base)
                simulate_and_look(page)
                pick_goal_and_follow(page)
            page2 = browser.new_page(viewport={"width": 1600, "height": 1000})
            page2.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page2.on("pageerror", lambda e: errors.append(str(e)))
            page2.on("response", lambda r: print("   404: " + r.url, flush=True) if r.status == 404 else None)
            page.on("response", lambda r: print("   404: " + r.url, flush=True) if r.status == 404 else None)
            example_floor_path(page2, base)
            photo_walk(page2, base)
            check(not errors, "no console errors: %s" % errors[:3])
            browser.close()
    except Exception as exc:
        print("first look check FAILED: %s: %s" % (type(exc).__name__, exc))
        code = 1
    finally:
        server.shutdown()
    print("timings: %s" % TIMINGS)
    if code == 0:
        print("first look check PASS")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
