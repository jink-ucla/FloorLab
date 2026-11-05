"""FIT1: the owner's orders a day sizes the day, and a check that did not pass is fixed where the owner is.
Browser walk in mock mode (Playwright, Edge), at 1440x900 and 390x844.

  A small day end to end: a fresh 7-aisle floor, no order file, 3 orders a day, picking finishes 4:30 pm, 200 s for 20 picks.
  Nothing fails, and one press on the card ("How many items are in a usual pick?") makes the stopwatch set the speed.
  A number the day cannot reach: 2 orders a day on the sample shop's days. The closest result shows, the editor opens on the
  card with the focus in its field, and step 3 is open with no job.

Run: MODEL_API_KEY= FLOORLAB_MUSE=mock PYTHONIOENCODING=utf-8 python scripts/check_fit_orders.py [--size 1440x900] [--merged]
--merged also presses Ask on the unchecked model and reads the results line.
Screenshots go to results/v4/fit1/.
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
OUT = ROOT / "results" / "v4" / "fit1"
WAIT = 45000
BUILD_MS = 15 * 60 * 1000
SIZES = {"1440x900": (1440, 900), "390x844": (390, 844)}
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
    for port in range(9560, 9580):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port between 9560 and 9579")


def _shot(page, name: str, size: str, sel: str = "") -> None:
    """The element (the card the screenshot is about) when given, else the page."""
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        path = str(OUT / ("%s_%s.png" % (name, size)))
        if sel and page.locator(sel).count():
            page.locator(sel).first.scroll_into_view_if_needed()
            page.locator(sel).first.screenshot(path=path)
        else:
            page.screenshot(path=path, full_page=False)
    except Exception:
        pass


def _no_overflow(page, where: str) -> None:
    wide = page.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: window.innerWidth})")
    check(wide["sw"] <= wide["iw"] + 1, "no horizontal overflow %s (%s of %s px)" % (where, wide["sw"], wide["iw"]))


def _no_failure_words(page, where: str) -> None:
    check(page.locator(".fl-heads-up").count() == 0, "no 'does not fit yet' top card %s" % where)
    check(page.locator(".gate-failed").count() == 0, "no failed badge %s" % where)
    card = page.locator("#owner-model-card")
    if card.count():
        check("✗" not in card.inner_text(), "no cross in the model card %s" % where)


def _fresh_floor(page, base: str, aisles: int = 7) -> None:
    """Step 1: the floor from the questions, saved, the card closed, the door left open."""
    page.goto("about:blank")
    page.goto(base + "#owner")
    page.wait_for_selector("[data-check-group]", timeout=WAIT)
    page.locator('[data-check-group="floor"]').first.click()
    page.wait_for_selector('[data-qgroup="floor"]', timeout=WAIT)
    page.locator('[data-qkey="n_aisles"]').first.fill(str(aisles))
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_selector("#owner-confirm-card", timeout=WAIT)
    page.get_by_role("button", name="Keep editing").click()


def _open_group(page, group: str) -> None:
    page.locator('[data-check-group="%s"]' % group).first.click()
    page.wait_for_selector('[data-qgroup="%s"]' % group, timeout=WAIT)


def _wait_card(page) -> None:
    """The simulation is done: the day card is there and the waiting card is gone."""
    page.wait_for_function("() => !document.querySelector('#owner-waiting') && document.querySelector('#owner-model-card')",
                           timeout=BUILD_MS)


def _hash_log(page) -> None:
    page.evaluate("() => { window.__hashes = []; window.addEventListener('hashchange', () => window.__hashes.push(location.hash)); }")


def owners_case(page, base: str, size: str, merged: bool) -> None:
    step("[%s] the owner's case: a new 7-aisle floor, no order file" % size)
    _fresh_floor(page, base, 7)
    _no_overflow(page, "on step 1")
    _hash_log(page)

    step("[%s] 3 orders a day: the note under the field says it is the size of the simulated day" % size)
    _open_group(page, "calibration")
    page.locator('[data-qkey="capacity_value"]').fill("3")
    slot = page.locator('[data-qcheck="capacity_value"]')
    page.wait_for_function("() => document.querySelector('[data-qcheck=capacity_value]').innerText.indexOf('Saving makes it 3') >= 0",
                           timeout=WAIT)
    note = slot.inner_text()
    check("sample shop's orders" in note and "the check runs on your size of day" in note, "the note: %s" % note[:90])
    check("Keep the sample shop's day" in note, "the note offers to keep the day")
    check(page.evaluate("() => document.activeElement.getAttribute('data-qkey')") == "capacity_value", "the cursor stays in the field")
    check(page.locator('[data-qcheck="capacity_value"] [role="status"]').count() == 1, "the note is a status line")
    _shot(page, "note_under_field", size, ".door-questions")
    _no_overflow(page, "with the note")

    step("[%s] 4:30 pm, then 200 s for 20 picks" % size)
    page.locator('[data-qkey="finish_time"]').fill("4:30 pm")
    page.get_by_role("button", name="Next").click()
    page.wait_for_selector('[data-qgroup="stopwatch"]', timeout=WAIT)
    page.locator('[data-qkey="measured_s"]').fill("200")
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_selector(".door-pick-items", timeout=WAIT)
    out = page.locator(".door-out").inner_text()
    check("shorter than a pick of 5.5 units a line takes in the model" in out, "the door says the timing is shorter than a pick")
    check("How many items are in a usual pick?" in page.locator(".door-pick-items").inner_text(), "the door asks how many items")
    check("Your usual day: 3 orders" in page.locator("body").inner_text(), "the saved note says the usual day: 3 orders")
    _no_overflow(page, "with the items question in the door")

    step("[%s] simulate: nothing fails, and the card says not checked in plain words" % size)
    t0 = time.time()
    page.locator("#owner-build").click()
    page.wait_for_selector("#owner-waiting", timeout=WAIT)
    wait = page.locator("#owner-wait-time").inner_text()
    check("so far" in wait and "About a minute" not in wait, "the waiting card promises no total: %s" % wait)
    _no_failure_words(page, "while it waits")
    _wait_card(page)
    TIMINGS["owners_case_first_s_" + size] = round(time.time() - t0, 1)
    page.wait_for_selector("#owner-cal-sentence", timeout=WAIT)
    badge = page.locator("#owner-model-card .gate-badge").inner_text().strip()
    sentence = page.locator("#owner-cal-sentence").inner_text()
    print("   badge: %s | sentence: %s" % (badge, sentence), flush=True)
    check(badge == "not checked", "the badge says not checked (%s)" % badge)
    check("Your orders a day (3) is the size of your simulated day" in sentence and "cannot tell how fast your pickers are" in sentence,
          "the 3 orders sentence")
    check(page.locator("#owner-cal-noted").count() == 1 and "cannot be compared" in page.locator("#owner-cal-noted").inner_text()
          and "4:30 pm" in page.locator("#owner-cal-noted").inner_text(), "the finish is noted, not failed")
    check(page.locator("#owner-closest").count() == 1 and "Closest the simulated day got" in page.locator("#owner-closest").inner_text(),
          "the closest line is on the card")
    check(page.locator("#owner-pick-items").count() == 1, "the card asks the items question")
    _no_failure_words(page, "on the not checked card")
    _shot(page, "not_checked_noted_closest_items", size, "#owner-model-card")
    _no_overflow(page, "on the not checked card")
    page.wait_for_selector("#owner-pick-items", state="visible", timeout=WAIT)

    step("[%s] one press on the card: 1 item a pick; the stopwatch sets the speed" % size)
    page.locator('#owner-pick-items [data-act="pick-items"][data-arg="1"]').click()
    page.wait_for_selector("#owner-waiting", timeout=WAIT)
    _no_failure_words(page, "during the second simulation")
    _wait_card(page)
    page.wait_for_selector("#owner-cal-sentence", timeout=WAIT)
    badge = page.locator("#owner-model-card .gate-badge").inner_text().strip()
    sentence = page.locator("#owner-cal-sentence").inner_text()
    print("   badge: %s | sentence: %s" % (badge, sentence), flush=True)
    check(badge == "partly checked", "the level is partly checked (%s)" % badge)
    check(sentence.startswith("Checked against your stopwatch"), "the sentence starts: Checked against your stopwatch")
    check("match your numbers" not in sentence, "it never says the numbers match")
    check(page.locator("#owner-pick-items").count() == 0, "the question is answered and gone")
    _no_failure_words(page, "on the partly checked card")
    check(page.locator("#owner-cal-noted").count() == 1, "the finish stays noted")
    _shot(page, "owners_case_partly_checked", size, "#owner-model-card")

    step("[%s] the lines are confirmed by their own press, and Ask is on at step 3" % size)
    page.locator("#owner-confirm-all").click()
    check(page.locator("input[data-confirm]:checked").count() == page.locator("input[data-confirm]").count(), "every line is ticked by the press")
    page.locator('.owner-step[data-screen="3"]').click()
    page.wait_for_selector("#owner-screen h2", timeout=WAIT)
    body = page.inner_text("#owner-screen")
    check("Model check first" not in body and "locked" not in body.lower(), "step 3 is open")
    ask = page.locator("#ask-improve")
    check(ask.count() == 1 and ask.is_enabled(), "Ask is on")
    hashes = page.evaluate("() => window.__hashes")
    check(not any("screen=1" in h for h in hashes), "no trip to step 1 after the first save (%s)" % hashes)
    _no_overflow(page, "on step 3")
    if merged:
        step("[%s] --merged: the build card's verdict and step 5 read the stopwatch" % size)
        # step 5 says the model check was the stopwatch's, never that the numbers matched
        page.locator("#ask-improve").click()
        page.wait_for_function("() => /screen=4/.test(location.hash) || /No change passed/.test(document.body.innerText)", timeout=BUILD_MS)
        body = page.inner_text("body")
        check("partly matches your numbers" not in body, "never 'partly matches your numbers'")


def old_dead_end(page, base: str, size: str, merged: bool) -> None:
    step("[%s] the old dead end: 2 orders a day on the sample shop's days" % size)
    _fresh_floor(page, base, 7)
    _open_group(page, "calibration")
    page.locator('[data-qkey="capacity_value"]').fill("2")
    page.wait_for_function("() => document.querySelector('[data-qcheck=capacity_value]').innerText.indexOf('Keep the sample shop') >= 0",
                           timeout=WAIT)
    page.get_by_role("button", name="Keep the sample shop's day").click()
    check(page.locator('[data-qcheck="capacity_value"] .door-ordersnote').count() == 0, "keeping the day saves nothing and ends the note")
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_function("() => { const o = document.querySelector('.door-out'); return o && o.innerText.indexOf('Saved') >= 0; }", timeout=WAIT)
    check(page.evaluate("() => window.OwnerFlow.state().config.orders.source") == "uci_sam", "the sample shop's days are kept")

    step("[%s] simulate: nothing stops the owner, and the page shows the best the day did" % size)
    t0 = time.time()
    page.locator("#owner-build").click()
    _wait_card(page)
    TIMINGS["dead_end_first_s_" + size] = round(time.time() - t0, 1)
    page.wait_for_selector("#owner-best", timeout=WAIT)
    badge = page.locator("#owner-model-card .gate-badge").inner_text().strip()
    best = page.locator("#owner-best").inner_text()
    print("   badge: %s | best: %s" % (badge, best), flush=True)
    check(badge == "closest we could get", "the badge says closest we could get (%s)" % badge)
    check("Closest the simulated day got" in best, "the closest line sits above the day: %s" % best)
    check("Not checked against your numbers" in best, "and says it was not checked")
    check(page.locator(".fl-heads-up").count() == 0 and page.locator(".gate-failed").count() == 0, "no alarm card, no failed badge")
    body = page.inner_text("body")
    check("does not fit" not in body and "do not fit" not in body and "cannot be asked" not in body, "none of the old words")
    check("uses a usual picking speed" in best, "the day stays at a usual speed, and says so")
    first = page.locator("#owner-model-card .owner-controls button").first.inner_text().strip()
    check(first == "My usual day is 2 orders", "the first press on the card: %s" % first)
    _shot(page, "failed_card_closest", size)
    _no_overflow(page, "on the closest card")

    step("[%s] Change my orders a day: the editor opens on the card, the focus in the field, and 2 is stopped as it is typed" % size)
    page.locator("#owner-fix-numbers").click()
    page.wait_for_selector("#owner-fix-orders", timeout=WAIT)
    check(page.evaluate("() => document.activeElement && document.activeElement.id") == "owner-fix-orders", "the focus is in the orders field")
    check("screen=2" in page.evaluate("() => location.hash"), "still on step 2")
    page.wait_for_function("() => document.querySelector('#owner-fix-orders-check').innerText.indexOf('cannot be checked here') >= 0", timeout=WAIT)
    stop = page.locator("#owner-fix-orders-check").inner_text()
    check(re.search(r"between \d+ and \d+ orders a day at the picking speeds we tried, so 2 cannot be checked here", stop) is not None,
          "2 is stopped by what the last check showed: %s" % stop[:120])
    check(page.locator("#owner-fix-save").is_disabled(), "Save is off while the stop stands")
    check("33" not in " ".join(page.locator("#owner-fix-orders-check button").all_inner_texts()), "no press offers the model's own number")
    _shot(page, "editor_with_a_stop", size, "#owner-model-card")
    _no_overflow(page, "with the editor open")
    page.locator("#owner-fix-cancel").click()
    check(page.locator("#owner-fix-orders").count() == 0, "Cancel closes the editor")

    step("[%s] the way on is already there: no press unlocks it, and no job starts" % size)
    check(page.locator("#owner-waiting").count() == 0, "no job is started")
    check("Meta Muse will work from the picking speed the simulated day used. Your results will say they were not checked against your numbers."
          in page.locator("#owner-unchecked").inner_text(), "the words beside Ask")
    _shot(page, "after_improve_anyway", size, "#owner-model-card")
    page.locator("#owner-confirm-all").click()
    page.locator("#owner-unchecked-go").click()
    page.wait_for_function("() => /screen=3/.test(location.hash)", timeout=WAIT)
    check(page.locator("#ask-improve").count() == 1, "step 3 is open with Ask")
    if merged:
        step("[%s] --merged: Ask on the unchecked model, and the results line" % size)
        page.locator("#ask-improve").click()
        page.wait_for_function("() => /screen=4/.test(location.hash) || /No change passed/.test(document.body.innerText)", timeout=BUILD_MS)
        check("not checked against your numbers" in page.inner_text("body"), "the results say they were not checked against the owner's numbers")
    page.locator('.owner-step[data-screen="2"]').click()
    page.wait_for_selector("#owner-model-card", timeout=WAIT)

    step("[%s] My usual day is 2 orders still works: it sizes the day and the check carries on" % size)
    page.locator("#owner-fix-per-day").click()
    page.wait_for_selector("#owner-waiting", timeout=WAIT)
    _wait_card(page)
    badge = page.locator("#owner-model-card .gate-badge").inner_text().strip()
    print("   badge: %s | sentence: %s" % (badge, page.locator("#owner-cal-sentence").inner_text()), flush=True)
    check(badge in ("not checked", "partly checked", "checked"), "the check no longer fails (%s)" % badge)
    check(page.evaluate("() => window.OwnerFlow.state().config.orders.per_day") == 2, "the simulated day is 2 orders")
    _no_overflow(page, "after the day was sized")


def run_size(browser, base: str, size: str, merged: bool, errors: list) -> None:
    w, h = SIZES[size]
    for name, fn in (("owners_case", owners_case), ("old_dead_end", old_dead_end)):
        ctx = browser.new_context(viewport={"width": w, "height": h})
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        try:
            fn(page, base, size, merged)
        finally:
            ctx.close()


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
    sizes = list(SIZES)
    if "--size" in sys.argv:
        sizes = [sys.argv[sys.argv.index("--size") + 1]]
    merged = "--merged" in sys.argv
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
            for size in sizes:
                run_size(browser, base, size, merged, errors)
            check(not errors, "no console errors: %s" % errors[:3])
            browser.close()
    except Exception as exc:
        print("fit orders check FAILED: %s: %s" % (type(exc).__name__, exc))
        code = 1
    finally:
        server.shutdown()
    print("timings: %s" % TIMINGS)
    if code == 0:
        print("fit orders check PASS")
    return code


if __name__ == "__main__":
    sys.exit(main())
