"""Owner walk check (OWN2): the whole "Your warehouse" path with clicks only.

Starts its own studio server (MODEL_API_KEY empty, FLOORLAB_MUSE=mock) on a
free port, then drives headless Edge through screens 1 to 4 with no state
injection: the page is only ever read, never written, from the script.
Screenshots go to results/v4/owner_walk/. Exit code 0 means the owner could
get from the first door to a goal result (or a clear "no change passed"
message); anything else prints the failing step and exits non-zero.
"""
from __future__ import annotations
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "results" / "v4" / "owner_walk"
CSV = OUT / "owner_walk_orders.csv"
GOAL = "피커들 동작반경을 줄이고 싶어요. 출고 시간은 그대로 두세요."
BUILD_MS = 12 * 60 * 1000
JOB_MS = 25 * 60 * 1000
ITEMS = ["floor", "orders", "items", "current_way", "crew_money", "trucks", "calibration"]

_STEP = [0]


def step(text: str) -> None:
    _STEP[0] += 1
    print("STEP %02d: %s" % (_STEP[0], text), flush=True)


def check(cond, text: str) -> None:
    if not cond:
        raise AssertionError(text)
    print("   ok: %s" % text, flush=True)


def _make_csv(path: Path) -> None:
    """A small order file in the UCI Online Retail layout (the script owns it; no fixture file)."""
    import random
    rng = random.Random(7)
    rows = ["Invoice,StockCode,Description,Quantity,InvoiceDate,Price,Customer ID,Country"]
    invoice = 540000
    for day in range(1, 23):
        if day % 7 in (0, 6):
            continue
        for _ in range(24):
            invoice += 1
            when = "2010-11-%02d %02d:%02d:00" % (day, rng.randint(8, 16), rng.randint(0, 59))
            for _line in range(rng.choice([1, 1, 2, 2, 3, 4])):
                sku = rng.randint(0, 48)
                rows.append("%d,SKU%03d,ITEM NUMBER %d,%d,%s,2.50,%d,United Kingdom"
                            % (invoice, sku, sku, rng.randint(1, 6), when, 17000 + rng.randint(1, 60)))
    path.write_text(chr(10).join(rows) + chr(10), encoding="utf-8")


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


def _start_server(port: int):
    env = dict(os.environ)
    env["MODEL_API_KEY"] = ""
    env["FLOORLAB_MUSE"] = "mock"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, "-m", "opsr.studio", "--port", str(port)],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    url = "http://127.0.0.1:%d/" % port
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError("studio server exited early")
        try:
            urllib.request.urlopen(url, timeout=1).read(10)
            return proc
        except Exception:
            time.sleep(0.3)
    proc.terminate()
    raise RuntimeError("studio server did not start")


def _stop_server(proc) -> None:
    if proc is None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _row_text(page, item: str) -> str:
    return page.locator('[data-check-group="%s"]' % item).first.inner_text()


def _shot(page, name: str) -> None:
    page.screenshot(path=str(OUT / ("%02d_%s.png" % (_STEP[0], name))))


def _save_stopwatch(page) -> None:
    """Save a stopwatch time. The door may ask for the model check at once (the owner lands on step 2) or stay on step 1."""
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_function(
        "() => { const o = document.querySelector('.door-out'); "
        "return (o && o.innerText.indexOf('Saved') >= 0) || document.querySelector('#owner-waiting, #owner-current-card'); }",
        timeout=30000)


def _save_in_door(page, expect_text: str) -> None:
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_function(
        "t => { const o = document.querySelector('.door-out'); "
        "return o && o.innerText.indexOf(t) >= 0; }", arg=expect_text, timeout=30000)


def _rule_flags(page) -> dict:
    return page.evaluate(
        "() => { const r = window.OwnerFlow.state().config.rules; const out = {};"
        " Object.keys(r).forEach(k => { if (r[k] && typeof r[k] === 'object' && 'confirmed' in r[k]) out[k] = r[k].confirmed; });"
        " return out; }")


def _steps_locked(page) -> list:
    return page.evaluate(
        "() => Array.from(document.querySelectorAll('.owner-step')).slice(2).map(b => b.getAttribute('aria-disabled'))")


STALE_TEXT = "Your answers changed since the last build. Build again to check the model."


def walk(page, base: str, problems: list) -> None:
    step("open #owner with nothing injected")
    page.goto(base + "#owner")
    page.wait_for_selector(".owner-step", timeout=30000)
    page.wait_for_selector("[data-check-group]", timeout=30000)
    for item in ITEMS:
        check("to do" in _row_text(page, item), "%s starts as to do" % item)
    # EASY1: no dead button before a floor: Set up my floor opens the editor, and the photo door is one press away
    check(page.locator("#owner-build").count() == 0, "no Simulate button before a floor")
    check(page.locator("#owner-setup-floor").is_enabled(), "Set up my floor is on before any answer")
    check(page.get_by_role("button", name="Use a photo or sketch instead").count() == 1, "the photo door is one press away")
    _shot(page, "start")

    step("questions door first: floor")
    page.locator('[data-check-group="floor"]').first.click()
    page.wait_for_selector('[data-qgroup="floor"]', timeout=20000)
    page.locator('[data-qkey="n_aisles"]').fill("12")
    _save_in_door(page, "Saved")
    check("done" in _row_text(page, "floor"), "floor reads done after the save")
    check("to do" in _row_text(page, "current_way"), "a floor-only save leaves Current way to do")
    check("Sam is fictional" not in page.inner_text("body"), "no gallery disclosure once a door was used")
    check(page.locator('[data-msg="floor"]').count() == 1, "the floor row keeps its Saved message")

    step("questions door: crew and money")
    page.locator('[data-check-group="crew_money"]').first.click()
    page.wait_for_selector('[data-qgroup="crew_money"]', timeout=20000)
    page.locator('[data-qkey="n_pickers"]').fill("4")
    _save_in_door(page, "Saved")
    check("done" in _row_text(page, "crew_money"), "crew and money reads done")
    page.locator('[data-check-group="crew_money"]').first.click()
    page.wait_for_selector('[data-qgroup="crew_money"]', timeout=20000)
    check(page.locator('[data-qkey="n_pickers"]').input_value() == "4", "reopening shows the saved crew")

    step("questions door: trucks")
    page.locator('[data-check-group="trucks"]').first.click()
    page.wait_for_selector('[data-qgroup="trucks"]', timeout=20000)
    _save_in_door(page, "Saved")
    check("done" in _row_text(page, "trucks"), "trucks reads done")

    step("questions door: model-check numbers left blank")
    page.locator('[data-check-group="calibration"]').first.click()
    page.wait_for_selector('[data-qgroup="calibration"]', timeout=20000)
    for inp in page.locator('.door-questions [data-qkey]').all():
        check((inp.input_value() or "") == "", "model-check field starts blank")
    _save_in_door(page, "Saved")
    check("not checked" in page.locator('[data-msg="calibration"]').first.inner_text(),
          "blank numbers are saved as not given")
    check(page.locator("#owner-build").is_enabled(), "Simulate my floor is on with the floor alone")

    step("a number can be given and taken back")
    page.locator('[data-check-group="calibration"]').first.click()
    page.wait_for_selector('[data-qgroup="calibration"]', timeout=20000)
    # The day's own 68: any other number would size the simulated day, and taking it back would leave that day as it was.
    page.locator('[data-qkey="capacity_value"]').fill("99999")
    page.locator('[data-qkey="capacity_value"]').dispatch_event("input")
    check("Type a whole number of orders from 1 to 5,000" in page.locator(".door-check").first.inner_text(),
          "a number over 5,000 is stopped as it is typed")
    page.get_by_role("button", name="Save answers").click()
    check(page.locator(".door-problem").count() >= 1, "a stop holds up the save")
    page.locator('[data-qkey="capacity_value"]').fill("68")
    page.locator('[data-qkey="capacity_value"]').dispatch_event("input")
    _save_in_door(page, "Saved")
    kind = page.evaluate("() => window.OwnerFlow.state().answers.capacity.kind")
    check(kind == "rough", "the number is stored")
    page.locator('[data-check-group="calibration"]').first.click()
    page.wait_for_selector('[data-qgroup="calibration"]', timeout=20000)
    check(page.locator('[data-qkey="capacity_value"]').input_value() == "68", "reopening shows the saved number")
    page.locator('[data-qkey="capacity_value"]').fill("")
    _save_in_door(page, "Saved")
    kind = page.evaluate("() => window.OwnerFlow.state().answers.capacity.kind")
    check(kind == "unknown", "a blanked number is taken back")

    step("words door adds to the floor and keeps it")
    page.locator('[data-open-door="words"]').click()
    page.wait_for_selector(".door-text", timeout=20000)
    page.locator(".door-text").fill("We put four small orders on one cart.")
    page.get_by_role("button", name="Understand this").click()
    page.get_by_role("button", name="Yes, that's right").wait_for(timeout=30000)
    page.get_by_role("button", name="Yes, that's right").click()
    page.wait_for_selector('[data-msg="current_way"]', timeout=20000)
    check("done" in _row_text(page, "current_way"), "Current way reads done after the words")
    aisles = page.evaluate("() => window.OwnerFlow.state().config.layout.n_aisles")
    pickers = page.evaluate("() => window.OwnerFlow.state().config.people.filter(p => p.role === 'picker').length")
    check(aisles == 12 and pickers == 4, "the floor and the crew survive the words door")
    check("done" in _row_text(page, "floor") and "done" in _row_text(page, "crew_money"), "floor and crew still read done")

    step("order file door")
    page.locator('[data-open-door="orders"]').click()
    page.wait_for_selector('.door-orders input[type="file"]', timeout=20000)
    page.set_input_files('.door-orders input[type="file"]', str(CSV))
    page.wait_for_selector(".door-mapping", timeout=60000)
    page.get_by_role("button", name="Load orders").click()
    page.wait_for_selector(".door-facts .door-fact", timeout=120000)
    facts = page.locator(".door-facts").inner_text()
    check("About" in facts and "orders a day" in facts, "CSV facts are shown: " + facts.replace("\n", " | ")[:120])
    page.wait_for_selector('[data-msg="orders"]', timeout=20000)
    check("done" in _row_text(page, "orders"), "orders reads done")
    check("orders a day" in page.locator('[data-msg="orders"]').first.inner_text(),
          "the CSV facts stay under the orders row")
    _shot(page, "orders_loaded")
    check(page.locator("#owner-build").is_enabled(), "Build my floor is on")

    step("a negative stopwatch time is refused and nothing is saved")
    page.locator('[data-check-group="calibration"]').first.click()
    page.wait_for_selector('[data-qgroup="calibration"]', timeout=20000)
    page.get_by_role("button", name="Next").click()
    page.wait_for_selector('[data-qgroup="stopwatch"]', timeout=20000)
    page.locator('[data-qkey="measured_s"]').fill("-200")
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_function(
        "() => { const o = document.querySelector('.door-problem'); return o && o.innerText.indexOf('does not look right') >= 0; }",
        timeout=20000)
    check(page.locator(".door-problem button").count() >= 1, "the refusal comes with presses that fix it")
    check(page.evaluate("() => window.OwnerFlow.state().stopwatch") is None, "the negative stopwatch was not saved")
    check(page.locator(".door-stopwatch-value").count() == 0, "no stopwatch result is shown for a negative time")
    check("Saved" not in page.locator(".door-out").first.inner_text(), "the door does not say Saved")
    _shot(page, "negative_stopwatch")

    def build_and_wait() -> None:
        page.locator("#owner-build").click()
        page.wait_for_function(
            "() => /screen=2/.test(location.hash) || document.querySelector('#owner-build-error')",
            timeout=BUILD_MS)
        err = page.locator("#owner-build-error")
        if err.count():
            raise AssertionError("build failed on screen 1: " + err.first.inner_text())

    step("Build my floor")
    build_and_wait()
    page.wait_for_selector("#owner-current-card", timeout=60000)
    sid = page.evaluate("() => window.OwnerFlow.status().story_id")
    check(str(sid).startswith("own-"), "screen 2 shows the owner's floor (%s)" % sid)
    body = page.inner_text("body")
    # "Same work with fewer people" is one of the Make it better goals; Sam is the gallery story's owner
    check("Example floor" not in body and "Sam" not in body.replace("Same work", ""), "no gallery story on screen 2")
    badge = page.locator(".gate-badge").first.inner_text().strip()
    print("   gate badge: %s" % badge, flush=True)
    check(badge in ("checked", "partly checked", "not checked", "does not fit yet"), "badge uses display words")
    check(page.locator("#owner-cal-sentence").count() == 1, "the calibration sentence is shown")
    print("   sentence: %s" % page.locator("#owner-cal-sentence").inner_text(), flush=True)
    check("8.0-8.0" not in body, "no 8.0-8.0 line")
    check("Model: n/a" not in body, "no n/a numbers in the model check")
    check(page.evaluate("() => window.OwnerFlow.state().config.layout.n_aisles") == 12, "the built floor has the owner's aisles")
    _shot(page, "screen2_first_build")

    if badge not in ("checked", "partly checked"):
        step("model check is open: time 20 picks")
        check(page.locator("#owner-fix-stopwatch").count() == 1, "the card offers the stopwatch door")
        page.locator("#owner-fix-stopwatch").click()
        page.wait_for_selector('#owner-model-card [data-qgroup="stopwatch"]', timeout=20000)
        check("screen=2" in page.evaluate("() => location.hash"), "the stopwatch door opens on the model card, not on step 1")
        print("   focus after the button: %s" % page.evaluate(
            "() => document.activeElement && (document.activeElement.getAttribute('data-qkey') || document.activeElement.tagName)"), flush=True)
        page.locator('[data-qkey="measured_s"]').fill("480")
        _save_stopwatch(page)
        if page.locator("#owner-build").count():
            check(page.locator(".door-stopwatch-value").count() == 1, "the stopwatch conversion is shown")
            check(page.locator('[data-msg="calibration"]').count() == 1, "the stopwatch result stays under calibration")
            check(page.locator("#owner-build").is_enabled(), "Build is on again after an input changed")
            step("Build my floor again with the stopwatch")
            build_and_wait()
        else:
            step("the stopwatch save ran the model check and brought the owner back to step 2")
        page.wait_for_function(
            "() => { const b = document.querySelector('.gate-badge'); "
            "return b && ['checked', 'partly checked'].indexOf(b.innerText.trim()) >= 0; }", timeout=BUILD_MS)
        badge = page.locator(".gate-badge").first.inner_text().strip()
        print("   gate badge: %s" % badge, flush=True)
        check(badge in ("checked", "partly checked"), "the stopwatch opens the gate")
        _shot(page, "screen2_stopwatch")

    step("tick every \"That's how we work\"")
    boxes = page.locator("input[data-confirm]")
    n = boxes.count()
    check(n >= 5, "%d lines to confirm" % n)
    for i in range(n):
        boxes.nth(i).check()
    check(page.locator("input[data-confirm]:checked").count() == n, "all lines ticked")
    _shot(page, "ticked")

    step("save the questions door again, unchanged: the ticks stay")
    flags_before = _rule_flags(page)
    check(len(flags_before) >= 5 and all(flags_before.values()), "every rule is ticked in the config: %s" % flags_before)
    page.locator('.owner-step[data-screen="1"]').click()
    page.wait_for_selector("[data-check-group]", timeout=30000)
    page.locator('[data-check-group="trucks"]').first.click()
    page.wait_for_selector('[data-qgroup="trucks"]', timeout=20000)
    _save_in_door(page, "Saved")
    flags_after = _rule_flags(page)
    check(flags_after == flags_before, "a re-save keeps every confirmed flag: %s" % flags_after)
    check(page.locator("#owner-build").count() == 0 and page.locator("#owner-see-day").is_enabled(),
          "no Simulate button: nothing changed since the build, so the button says See your day")
    page.locator('.owner-step[data-screen="2"]').click()
    page.wait_for_selector("#owner-current-card", timeout=30000)
    check(page.locator("input[data-confirm]:checked").count() == n, "all %d ticks are still shown on screen 2" % n)
    check(page.locator("#owner-stale").count() == 0, "screen 2 does not say the answers changed")
    _shot(page, "ticks_after_resave")

    step("open screen 3")
    page.locator('.owner-step[data-screen="3"]').click()
    page.wait_for_selector("#goal-text", timeout=30000)
    check(page.locator("#owner-blocked").count() == 0, "screen 3 is not blocked")

    step("type the goal and read it")
    page.locator("#goal-text").fill(GOAL)
    page.locator("#goal-read").click()
    page.wait_for_function(
        "() => { const n = document.querySelector('#goal-note'); "
        "return n && n.innerText.trim().length > 0 && n.innerText.indexOf('Reading') < 0; }",
        timeout=60000)
    print("   goal note: %s" % page.locator("#goal-note").inner_text(), flush=True)
    _shot(page, "goal_read")

    step("Ask Muse for improvements")
    page.locator("#ask-improve").click()
    page.wait_for_function(
        "() => /screen=4/.test(location.hash) || "
        "(document.querySelector('.funnel-summary') && !document.querySelector('#ask-improve')) || "
        "/Confirm each line|gate closed|Not available/.test((document.querySelector('#ask-note')||{innerText:''}).innerText)",
        timeout=JOB_MS)
    note = page.locator("#ask-note")
    if note.count() and note.first.inner_text().strip():
        text = note.first.inner_text().strip()
        if "Muse is testing" not in text:
            raise AssertionError("Ask Muse stopped: " + text)

    ask_note = page.locator("#ask-note").first.inner_text() if page.locator("#ask-note").count() else ""
    check("Confirm each line" not in ask_note and "gate closed" not in ask_note.lower(),
          "Ask Muse is accepted after the re-save (no silent 409)")
    check(not any("409" in p for p in problems), "no 409 from the server")

    step("screen 4 or a clear no-change message")
    if "screen=4" in page.evaluate("() => location.hash"):
        page.wait_for_selector(".option-row", timeout=60000)
        got_goal = page.locator("#goal-result").count() == 1
        print("   screen 4 shows %d verified option(s); goal result: %s"
              % (page.locator(".option-row").count(), got_goal), flush=True)
        check(page.locator(".option-row").count() >= 1, "screen 4 lists options")
        _shot(page, "screen4")
    else:
        summary = page.locator(".funnel-summary").first.inner_text()
        check("verified" in summary, "no change passed, said plainly: " + summary)
        _shot(page, "no_change_passed")

    step("change one answer: steps 3-5 lock until Build")
    page.locator('.owner-step[data-screen="1"]').click()
    page.wait_for_selector("[data-check-group]", timeout=30000)
    page.locator('[data-check-group="crew_money"]').first.click()
    page.wait_for_selector('[data-qgroup="crew_money"]', timeout=20000)
    pickers = int(page.locator('[data-qkey="n_pickers"]').input_value())
    page.locator('[data-qkey="n_pickers"]').fill(str(pickers + 1 if pickers < 9 else pickers - 1))
    _save_in_door(page, "Saved")
    check(page.locator("#owner-build").is_enabled(), "Build is on again after the answer changed")
    page.locator('.owner-step[data-screen="2"]').click()
    page.wait_for_selector("#owner-current-card", timeout=30000)
    check(page.locator("#owner-stale").inner_text().strip() == STALE_TEXT, "screen 2 says the answers changed")
    check(_steps_locked(page) == ["true", "true", "true"], "steps 3-5 are locked: %s" % _steps_locked(page))
    # The step button carries aria-disabled; a real finger can still press it, and the page must hold.
    page.locator('.owner-step[data-screen="3"]').click(force=True)
    page.wait_for_selector("#owner-blocked", timeout=20000)
    check(page.locator("#goal-text").count() == 0, "screen 3 stays closed")
    _shot(page, "locked_after_change")
    page.locator('.owner-step[data-screen="1"]').click()
    page.wait_for_selector("#owner-build", timeout=30000)
    step("Build again: steps 3-5 open")
    build_and_wait()
    page.wait_for_selector("#owner-current-card", timeout=60000)
    check(page.locator("#owner-stale").count() == 0, "screen 2 no longer says the answers changed")
    check(_steps_locked(page) == ["false", "false", "false"], "steps 3-5 are open again: %s" % _steps_locked(page))
    _shot(page, "unlocked_after_build")
    for pe in list(problems):
        print("   problem: %s" % pe, flush=True)


def main() -> int:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    _make_csv(CSV)
    port = _free_port()
    proc = None
    problems: list = []
    code = 1
    try:
        step("start a mock studio server on port %d" % port)
        proc = _start_server(port)
        base = "http://127.0.0.1:%d/" % port
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            page.set_default_timeout(60000)
            page.on("pageerror", lambda e: problems.append("page error: %s" % e))
            page.on("console", lambda m: problems.append("console error: %s" % m.text)
                    if m.type == "error" else None)

            def _resp(r):
                if r.status >= 400 and not r.url.endswith("favicon.ico"):
                    problems.append("HTTP %d %s %s" % (r.status, r.request.method, r.url))
            page.on("response", _resp)
            try:
                walk(page, base, problems)
            except Exception as exc:
                print("FAIL at step %d: %s: %s" % (_STEP[0], type(exc).__name__, exc), flush=True)
                try:
                    _shot(page, "failure")
                except Exception:
                    pass
                problems.append("walk stopped")
            browser.close()
        if problems:
            print("PROBLEMS:", flush=True)
            for p in problems:
                print("  - %s" % p, flush=True)
            print("owner walk FAIL", flush=True)
        else:
            print("owner walk PASS", flush=True)
            code = 0
    except ImportError as exc:
        print("browser missing: Playwright is not installed (%s)" % exc)
        code = 2
    finally:
        _stop_server(proc)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
