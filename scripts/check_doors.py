"""Intake door checks (UI2): static asserts + browser flow against real routes.

Browser flow runs with FLOORLAB_MUSE=mock and fails on any console error.
PNGs go to results/v4/door_check/.
"""
from __future__ import annotations
import os
import socket
import sys
import threading
import traceback
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["FLOORLAB_MUSE"] = "mock"
OUT = ROOT / "results" / "v4" / "door_check"
STATIC = ROOT / "opsr" / "studio" / "static"
OWNER = STATIC / "owner"

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c626001000000ffff0300000600055bf909350000000049454e44ae426082")


def _uci_sample() -> str:
    """A small UCI-layout order file that meets the door minimums: 8 orders
    a day (2 lines each) on 7 weekdays. The dates read the same under the
    door's default date order, which takes the first number as the day:
    4/1/2010 to 12/1/2010 (Monday 4 to Tuesday 12 January)."""
    rows = ["Invoice,StockCode,Description,Quantity,InvoiceDate,Price,"
            "Customer ID,Country"]
    stock = [("85123A", "WHITE HANGING HEART T-LIGHT HOLDER", "2.55"),
             ("71053", "WHITE METAL LANTERN", "3.39"),
             ("84406B", "CREAM CUPID HEARTS COAT HANGER", "2.75"),
             ("22752", "SET 7 BABUSHKA NESTING BOXES", "7.65")]
    order = 536365
    for day in (4, 5, 6, 7, 8, 11, 12):
        for k in range(8):
            for line in range(2):
                code, name, price = stock[(order + line) % len(stock)]
                rows.append("%d,%s,%s,%d,%d/1/2010 %d:%02d,%s,%d,United "
                            "Kingdom" % (order, code, name, 2 + 2 * line,
                                         day, 8 + k % 6, 5 + 7 * k, price,
                                         17850 + k))
            order += 1
    return "\n".join(rows) + "\n"


UCI_CSV = _uci_sample()


def _free_port() -> int:
    for port in range(9370, 9400):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port between 9370 and 9399")


def static_checks() -> None:
    """Assert door sources, shared behaviour strings, and no titles."""
    doors = (OWNER / "doors.js").read_text(encoding="utf-8")
    css = (OWNER / "doors.css").read_text(encoding="utf-8")
    for marker in ("registerDoor", "questions", "photo", "orders", "words",
                   "Not available in this build",
                   "seen from above works best", "Yes, that's right", "Not quite",
                   "Here is what I understood", "fixture_doors",
                   "/api/v4/intake/questions", "/api/v4/intake/answers",
                   "/api/v4/intake/floor-image", "/api/v4/intake/words",
                   "/api/v4/orders/upload", "/api/v4/orders/load",
                   "/api/v4/intake/columns",
                   "Median order", "door-stopwatch-value",
                   "Model check numbers", "optionLabel", "loadState",
                   "Edit your floor", "/owner/layout_editor.js", "door-photo-read",
                   "door-photo-reader", "/api/v4/muse/budget", "about 20 seconds",
                   "fieldProblem", "Read the picture again", "Pick another picture", "Try again",
                   "Save these answers and load my order file", "Answer five numbers instead",
                   "Read dates month first and load again", "Use column ", "Load without quantities (1 unit a line)",
                   "We also work weekends: count all 7 days", "Type how many orders you finish a day",
                   "Time 20 picks (about 15 min)", "simulate_now", "Save my other answers without the stopwatch",
                   "Day first (31/12/2024)", "explain: true"):
        assert marker in doors, marker
    assert "Shoot from above" not in doors and "Static floor model" not in doors
    editor = (OWNER / "layout_editor.js").read_text(encoding="utf-8")
    for marker in ("Use this floor", "Where PACK is", "Packing benches", "Truck docks",
                   "Staging lanes at each dock", "Narrow aisles", "Flow of goods",
                   "/api/v4/intake/answers", "previewSvg", "BOUNDS"):
        assert marker in editor, marker
    assert '" (" + f.unit' not in doors, "no raw unit id on a field label"
    assert "Test days come from the later part of your file." not in doors
    assert "1600" in doors
    assert "50 MB" in doors and "50 * 1000 * 1000" in doors, "a photo is shrunk to 1600 px, so only a huge file is refused"
    assert "10 * 1000 * 1000" not in doors
    assert "25 MB" in doors or "25 * 1000 * 1000" in doors
    assert "font-size: 14px" in css or "font-size:14px" in css
    for path in OWNER.glob("*.js"):
        assert "title=" not in path.read_text(encoding="utf-8"), path.name
    print("static checks PASS")


NO_KEY_SENTENCE = ("This studio has no Meta key, so the picture was not read. We started you "
                   "from a standard floor: change it below to match yours.")


def _no_key_answer(route) -> None:
    """Answer the floor-image call the way a studio with no key does (no model call is made)."""
    import base64
    import json
    from opsr.lab import intake
    body = json.loads(route.request.post_data)
    raw = base64.b64decode(body["data"].split(",", 1)[1])
    res = intake.read_floor_image(raw, "image/png", body.get("base"), mode="cache")
    route.fulfill(status=200, content_type="application/json", body=json.dumps(res))


NO_CLAUDE_SENTENCE = ("Claude could not read the picture this time (the claude command is not installed). "
                      "We started you from a standard floor: change it below to match yours.")


def reader_walk(page, port: int) -> None:
    """The photo door with Claude Sonnet as the reader, in two studios.

    One is in test mode (the stored test reading, the command never starts); the other is a studio in
    cache mode whose claude command is a missing file (the plain "could not read" sentence)."""
    from opsr.lab import floor_config
    keys = set(getattr(floor_config, "POSITION_KEYS", ()) or ())
    base = "http://127.0.0.1:%d/" % port
    sketch = OUT / "sketch_reader.png"
    sketch.write_bytes(PNG + bytes([1]))
    missing = OUT / "no_such_claude.exe"
    assert not missing.exists()
    saved = {k: os.environ.get(k) for k in ("FLOORLAB_PHOTO_READER", "FLOORLAB_CLAUDE_CLI", "FLOORLAB_MUSE")}
    try:
        # --- test mode: the stored test reading, named as Claude Sonnet's stand-in
        os.environ["FLOORLAB_PHOTO_READER"] = "claude-sonnet"
        os.environ["FLOORLAB_MUSE"] = "mock"
        os.environ["FLOORLAB_CLAUDE_CLI"] = str(missing)  # even if it were asked for, nothing could start
        page.goto("about:blank")  # a full load: the fixture demo page before this one must not carry over
        page.goto(base + "#owner")
        page.wait_for_selector("[data-check-group]", timeout=30000)
        page.locator('[data-open-door="photo"]').first.click()
        page.wait_for_selector(".door-photo", timeout=20000)
        page.wait_for_function(
            "() => { const o = document.querySelector('#door-photo-reader'); return o && o.innerText.indexOf('Pictures are read by Claude Sonnet') === 0; }",
            timeout=20000)
        # Slow the answer down a little, so the waiting words and the disabled picker can be seen.
        page.evaluate("""() => { const f = window.fetch.bind(window); window.fetch = function (u, o) {
            if (String(u).indexOf('floor-image') >= 0) return new Promise(r => setTimeout(r, 1500)).then(() => f(u, o));
            return f(u, o); }; }""")
        page.set_input_files(".door-photo input[type=file]", str(sketch))
        page.wait_for_function(
            "() => { const o = document.querySelector('.door-photo .door-out'); return o && o.innerText.indexOf('Reading your picture with Claude Sonnet (about 20 seconds)') === 0; }",
            timeout=20000)
        assert page.locator(".door-photo input[type=file]").is_disabled(), "the picker waits for the answer"
        page.wait_for_selector("#door-photo-read", timeout=30000)
        said = page.locator("#door-photo-read").inner_text()
        assert "test mode" in said and "Claude Sonnet" in said and "not really read" in said, said
        assert "Muse read" not in page.locator(".door-photo").inner_text()
        assert not page.locator(".door-photo input[type=file]").is_disabled()
        rows = page.locator(".door-photo .door-field-row").all_inner_texts()
        text = chr(10).join(rows)
        assert "We turned your plan so the truck doors are at the bottom (they were on the left wall)" in text, text
        assert "(from the test reading)" in text and "from your picture" not in text, text
        if "dock_at" in keys:
            assert "Truck docks: 48%, 58%, 68%, 78%, 88% and 96% along the front wall" in text, text
        else:
            assert "Docks: 6" in text, text
        if "pack_at" in keys:
            assert "PACK: 12% along the front wall" in text, text
        else:
            assert "PACK: left" in text, text
        if "in_at" in keys:
            assert "Unloading door: 80% along the front wall" in text, text
        else:
            assert "Unloading door: on the front wall" in text, text
        ed = page.locator(".door-photo .le-root")
        assert ed.count() == 1
        assert int(ed.locator('.le-num[data-le-key="n_aisles"]').input_value()) == 8
        assert int(ed.locator('.le-num[data-le-key="n_docks"]').input_value()) == 6
        assert ed.locator('select[data-le-key="depot"]').input_value() == "left"
        page.wait_for_selector(".door-photo .le-preview svg", timeout=10000)
        page.screenshot(path=str(OUT / "door_photo_claude_test_mode.png"))
        # --- cache mode, the claude command is a missing file: one plain sentence
        os.environ["FLOORLAB_MUSE"] = "cache"
        page.goto("about:blank")
        page.goto(base + "#owner")
        page.wait_for_selector("[data-check-group]", timeout=30000)
        page.locator('[data-open-door="photo"]').first.click()
        page.wait_for_selector(".door-photo", timeout=20000)
        page.set_input_files(".door-photo input[type=file]", str(sketch))
        page.wait_for_selector("#door-photo-read", timeout=60000)
        assert page.locator("#door-photo-read").inner_text().strip() == NO_CLAUDE_SENTENCE
        assert page.locator("#door-photo-read").get_attribute("data-read") == "no"
        assert page.locator(".door-photo .door-field-row").count() == 0
        assert page.locator(".door-photo .le-root").count() == 1
        page.screenshot(path=str(OUT / "door_photo_claude_missing.png"))
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        page.goto("about:blank")


def editor_walk(page, port: int) -> None:
    """The owner's own floor: honest photo reading, the editor, Use this floor, orders, Build, screen 2."""
    base = "http://127.0.0.1:%d/" % port
    sketch = OUT / "sketch.png"
    sketch.write_bytes(PNG)
    sketch2 = OUT / "sketch_two.png"
    sketch2.write_bytes(PNG + b"\x00")
    page.goto(base + "#owner")
    page.wait_for_selector("[data-check-group]", timeout=30000)
    # The editor is a fourth way to describe the floor, on its own.
    assert page.locator('[data-open-door="layout"]').count() == 1
    page.locator('[data-open-door="photo"]').first.click()
    page.wait_for_selector(".door-photo", timeout=20000)
    hint = page.locator("#door-photo-hint").inner_text()
    assert "plan or sketch seen from above works best" in hint, hint
    page.screenshot(path=str(OUT / "door_photo_start.png"))
    # A studio in test mode: a stored sample answer, said plainly.
    page.set_input_files(".door-photo input[type=file]", str(sketch))
    page.wait_for_selector("#door-photo-read", timeout=30000)
    said = page.locator("#door-photo-read").inner_text()
    assert "not really read" in said, said
    assert page.locator(".door-photo .le-root").count() == 1
    assert "from your picture" not in page.locator(".door-photo").inner_text()
    page.screenshot(path=str(OUT / "door_photo_test_mode.png"))
    # A studio with no key: the picture was not read, nothing is "found".
    page.route("**/api/v4/intake/floor-image", _no_key_answer)
    page.set_input_files(".door-photo input[type=file]", str(sketch2))
    page.wait_for_function(
        "t => { const o = document.querySelector('#door-photo-read'); return o && o.innerText.indexOf(t) >= 0; }",
        arg="no Meta key", timeout=30000)
    assert page.locator("#door-photo-read").inner_text().strip() == NO_KEY_SENTENCE
    assert page.locator("#door-photo-read").get_attribute("data-read") == "no"
    assert page.locator(".door-photo .door-field-row").count() == 0, "nothing is listed as found"
    assert "found" not in page.locator(".door-photo").inner_text().lower()
    assert "Static floor model" not in page.locator(".door-photo").inner_text()
    assert page.locator(".door-photo .le-root").count() == 1, "the editor follows the honest fallback"
    page.wait_for_selector(".door-photo .le-preview svg", timeout=10000)
    page.screenshot(path=str(OUT / "door_photo_no_key.png"))
    page.unroute("**/api/v4/intake/floor-image")
    # Edit by hand: aisles and the PACK side; the drawing redraws; nothing outside the bounds is kept.
    ed = page.locator(".door-photo .le-root")
    num = ed.locator('.le-num[data-le-key="n_aisles"]')
    assert ed.locator(".le-preview .le-aisle").count() == 10
    num.fill("14")
    num.press("Tab")
    assert ed.locator(".le-preview .le-aisle").count() == 14, "the drawing redraws"
    before = ed.locator(".le-preview").inner_html()
    ed.locator('select[data-le-key="depot"]').select_option("right")
    assert ed.locator(".le-preview").inner_html() != before, "the PACK side redraws"
    num.fill("500")
    num.press("Tab")
    assert int(num.input_value()) == 40, "clamped to the bound"
    num.fill("14")
    num.press("Tab")
    ed.locator('input[type=checkbox][data-le-key="narrow"]').check()
    docks = ed.locator('.le-num[data-le-key="n_docks"]')
    docks.fill("2")
    docks.press("Tab")
    assert ed.locator(".le-preview .le-dock").count() == 2
    page.screenshot(path=str(OUT / "door_editor.png"))
    ed.locator("[data-le-undo]").click()
    assert ed.locator(".le-preview .le-aisle").count() == 10, "Undo goes back to the standard floor"
    num.fill("14")
    num.press("Tab")
    ed.locator('select[data-le-key="depot"]').select_option("right")
    ed.locator("[data-le-use]").click()
    # Use this floor saves the floor and simulates a day on it at once (a standard day: no order file yet)
    page.wait_for_selector("#owner-waiting, #owner-watch-card", timeout=30000)
    lay = page.evaluate("() => window.OwnerFlow.state().config.layout")
    assert lay["n_aisles"] == 14 and lay["depot"] == "right", lay
    assert lay["n_docks"] == 1 and lay["flow"] == "U" and lay["narrow"] is False, lay
    page.wait_for_selector("#owner-watch-card, #owner-sim-failed, #owner-needs-build", timeout=12 * 60 * 1000)
    assert page.locator("#owner-watch-card").count() == 1, page.locator("#owner-screen").inner_text()[:400]
    # Back on step 1 the checklist reads the floor as done; the orders door loads a file; Build; screen 2 shows it.
    page.get_by_role("button", name="1 Your warehouse").first.click()
    page.wait_for_selector('[data-check-group="floor"]', timeout=20000)
    assert "done" in page.locator('[data-check-group="floor"]').first.inner_text()
    page.locator('[data-open-door="orders"]').first.click()
    page.wait_for_selector('.door-orders input[type="file"]', timeout=20000)
    csv_path = OUT / "uci_sample_build.csv"
    csv_path.write_text(UCI_CSV, encoding="utf-8")
    page.set_input_files('.door-orders input[type="file"]', str(csv_path))
    page.wait_for_selector(".door-mapping", timeout=60000)
    page.get_by_role("button", name="Load orders").click()
    page.wait_for_selector(".door-facts .door-fact", timeout=120000)
    page.wait_for_function("() => { const b = document.querySelector('#owner-build'); return b && !b.disabled; }",
                           timeout=60000)
    page.screenshot(path=str(OUT / "door_before_build.png"))
    page.locator("#owner-build").click()
    page.wait_for_function(
        "() => /screen=2/.test(location.hash) || document.querySelector('#owner-build-error')",
        timeout=12 * 60 * 1000)
    err = page.locator("#owner-build-error")
    assert not err.count(), err.first.inner_text() if err.count() else ""
    page.wait_for_selector("#owner-current-card", timeout=60000)
    page.wait_for_selector("#owner-stage canvas, #owner-stage svg", timeout=60000)
    built = page.evaluate("() => window.OwnerFlow.bundle().config.layout")
    assert built["n_aisles"] == 14 and built["depot"] == "right", built
    page.wait_for_selector(".owner-bar", timeout=20000)
    page.screenshot(path=str(OUT / "door_screen2_new_floor.png"))


def _pair_csv() -> str:
    """An order file whose dates and times of day are in two columns: 8 orders a day on 7 weekdays."""
    rows = ["Invoice,OrderDate,OrderTime,StockCode,Quantity"]
    order = 700000
    for day in (4, 5, 6, 7, 8, 11, 12):
        for k in range(8):
            for line in range(2):
                rows.append("%d,2010-01-%02d,%02d:%02d:00,SKU%d,%d" % (order, day, 8 + k % 6, 5 + 7 * k,
                                                                     (order + line) % 5, 1 + line))
            order += 1
    return "\n".join(rows) + "\n"


def easy_walk(page, port: int, errors: list) -> None:
    """The presses that put a refusal right, in the real studio: everyday times, a bare hour, dates that read either
    way, a date and a time in two columns, an upload that fails and is tried again."""
    base = "http://127.0.0.1:%d/" % port
    page.goto("about:blank")
    page.goto(base + "#owner")
    page.wait_for_selector("[data-check-group]", timeout=30000)

    def saved() -> None:
        page.wait_for_function(
            "() => { const o = document.querySelector('.door-out'); return o && o.innerText.indexOf('Saved') >= 0; }",
            timeout=30000)

    # 7am and 4 pm are clock times: the form saves, and the saved floor holds 07:00 and 16:00
    page.locator('[data-check-group="crew_money"]').first.click()
    page.wait_for_selector('[data-qgroup="crew_money"]', timeout=20000)
    page.locator('[data-qkey="shift_start"]').fill("7am")
    page.locator('[data-qkey="shift_end"]').fill("4 pm")
    page.get_by_role("button", name="Save answers").click()
    saved()
    shift = page.evaluate("() => window.OwnerFlow.state().config.shift")
    assert shift["start"] == "07:00" and shift["end"] == "16:00", shift
    assert page.locator('[data-qkey="shift_start"]').input_value() == "07:00"
    # a bare hour is never guessed: the sentence sits under the field, with two presses
    page.locator('[data-qkey="shift_start"]').fill("8")
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_selector(".door-problem", timeout=10000)
    said = page.locator(".door-problem").first.inner_text()
    assert "Shift starts must be a clock time like 07:00 or 7 am; you typed 8." in said, said
    assert page.locator(".door-problem button").all_inner_texts() == ["Use 08:00", "Use 20:00"]
    assert page.evaluate("() => document.activeElement && document.activeElement.getAttribute('data-qkey')") == "shift_start"
    page.get_by_role("button", name="Use 08:00").click()
    saved()
    assert page.evaluate("() => window.OwnerFlow.state().config.shift.start") == "08:00"
    page.screenshot(path=str(OUT / "door_clock_fix.png"))

    # dates that read either way across the whole file: the file's own example, two presses
    page.locator('[data-open-door="orders"]').first.click()
    page.wait_for_selector('.door-orders input[type="file"]', timeout=20000)
    csv_path = OUT / "uci_sample_either_way.csv"
    csv_path.write_text(UCI_CSV, encoding="utf-8")
    page.set_input_files('.door-orders input[type="file"]', str(csv_path))
    page.wait_for_selector(".door-mapping", timeout=60000)
    page.wait_for_selector(".door-ambiguous", timeout=10000)
    labels = page.locator(".door-ambiguous button").all_inner_texts()
    assert labels == ["Day first: 4/1/2010 is 4 January", "Month first: 4/1/2010 is April 1"], labels
    assert "ambiguous" not in " ".join(page.locator(".door-datefmt option").all_inner_texts())
    page.get_by_role("button", name="Load orders").click()
    page.wait_for_selector(".door-facts .door-fact", timeout=120000)
    page.get_by_role("button", name="Day first: 4/1/2010 is 4 January").click()
    page.wait_for_function("() => !document.querySelector('.door-ambiguous')", timeout=10000)
    page.wait_for_selector(".door-facts .door-fact", timeout=120000)
    page.screenshot(path=str(OUT / "door_date_either_way.png"))

    # a date column and a time column: the pair is offered, and the load keeps the real hours
    page.goto("about:blank")
    page.goto(base + "#owner")
    page.wait_for_selector("[data-check-group]", timeout=30000)
    page.locator('[data-open-door="orders"]').first.click()
    page.wait_for_selector('.door-orders input[type="file"]', timeout=20000)
    pair_path = OUT / "pair_sample.csv"
    pair_path.write_text(_pair_csv(), encoding="utf-8")
    # the first upload fails; the same file goes again with Try again
    page.route("**/api/v4/orders/upload", lambda route: route.abort())
    page.set_input_files('.door-orders input[type="file"]', str(pair_path))
    page.wait_for_selector(".door-orders-stuck", timeout=20000)
    assert page.locator(".door-orders-stuck").inner_text().strip() == "We could not reach the studio; is it still running?"
    page.unroute("**/api/v4/orders/upload")
    # the browser logs the refused upload itself; that one line is the failure this walk made on purpose
    errors[:] = [e for e in errors if e != "Failed to load resource: net::ERR_FAILED"]
    page.get_by_role("button", name="Try again").click()
    page.wait_for_selector(".door-mapping", timeout=60000)
    assert page.locator('[data-col-target="time"]').input_value() == "OrderDate"
    assert page.locator('[data-col-target="time2"]').input_value() == "OrderTime"
    page.get_by_role("button", name="Load orders").click()
    page.wait_for_selector(".door-facts .door-fact", timeout=120000)
    assert page.locator(".door-notimes").count() == 0, "the times of day were read from their own column"
    page.screenshot(path=str(OUT / "door_date_and_time.png"))


def browser_checks() -> bool:
    """Drive the four doors in fixture mode; return True when run."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    from opsr.studio.server import StudioHandler
    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    errors: list = []
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except Exception:
                try:
                    browser = pw.chromium.launch(headless=True)
                except Exception as exc:
                    print("browser unavailable: %s" % exc)
                    return False
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            OUT.mkdir(parents=True, exist_ok=True)
            page.goto("http://127.0.0.1:%d/#owner?story=fixture&screen=1" % port)
            page.wait_for_timeout(2500)
            # The Orders row opens the order file door: the owner's file, not five guessed numbers (E16).
            page.locator('[data-check-group="orders"]').first.click()
            page.wait_for_timeout(1500)
            assert page.locator(".door-orders").count() >= 1
            # Questions door opens at a group from a checklist row.
            page.locator('[data-check-group="crew_money"]').first.click()
            page.wait_for_timeout(1500)
            assert page.locator(".door-questions").count() >= 1
            assert page.locator('[data-qgroup="crew_money"]').count() >= 1
            page.screenshot(path=str(OUT / "door_questions.png"))
            for _ in range(9):
                back = page.locator(".door-questions button", has_text="Back")
                if not back.count() or back.first.is_disabled():
                    break
                back.first.click()
                page.wait_for_timeout(200)
            # Every field and choice on every group reads in plain words.
            seen = []
            for _ in range(9):
                seen += page.locator(".door-questions .door-field span").all_inner_texts()
                seen += page.locator(".door-questions .door-field option").all_inner_texts()
                nxt = page.locator(".door-questions button", has_text="Next")
                if not nxt.count():
                    break
                nxt.first.click()
                page.wait_for_timeout(200)
            assert len(seen) > 20, seen
            bad = [t for t in seen if "_" in t or "(count)" in t or "(money)" in t or "(clock)" in t]
            assert not bad, bad
            # Photo door shows circles and sliders (fixture demo data).
            page.locator('[data-open-door="photo"]').first.click()
            page.wait_for_timeout(1200)
            assert page.locator(".door-photo").count() >= 1
            assert page.locator(".door-photo .door-circle").count() >= 1
            assert page.locator(".door-photo input[type=range].door-count").count() >= 1
            assert page.locator(".door-photo .door-model svg").count() >= 1
            page.screenshot(path=str(OUT / "door_photo.png"))
            # CSV door maps a UCI-style file and shows facts.
            page.locator('[data-open-door="orders"]').first.click()
            page.wait_for_timeout(800)
            assert page.locator(".door-orders").count() >= 1
            csv_path = OUT / "uci_sample.csv"
            csv_path.write_text(UCI_CSV, encoding="utf-8")
            page.locator(".door-orders input[type=file]").set_input_files(str(csv_path))
            page.wait_for_timeout(2500)
            assert page.locator(".door-mapping select[data-col-target]").count() >= 4
            page.screenshot(path=str(OUT / "door_csv_map.png"))
            load = page.locator(".door-orders button", has_text="Load orders")
            if load.count():
                load.first.click()
                page.wait_for_timeout(3000)
            if page.locator(".door-orders").count() == 0:
                # Merged UI closes the orders door on a successful load
                # (ctx.update re-renders screen 1); reopen to verify facts.
                page.locator('[data-open-door="orders"]').first.click()
                page.wait_for_timeout(1500)
            assert page.locator(".door-orders .door-fact").count() >= 2
            facts = page.locator(".door-orders .door-fact").all_inner_texts()
            assert any("Median order" in f for f in facts), facts
            assert any("latest" in f for f in facts), facts
            door_text = page.locator(".door-orders").first.inner_text()
            assert "Loading orders" not in door_text, door_text
            assert "later part of your file" not in door_text, door_text
            page.screenshot(path=str(OUT / "door_csv_facts.png"))
            # Words door shows the understood card and one clarify.
            page.locator('[data-open-door="words"]').first.click()
            page.wait_for_timeout(1200)
            assert page.locator(".door-words .door-understood").count() >= 1
            assert "Here is what I understood" in page.locator(".door-understood").first.inner_text()
            assert page.locator(".door-words .door-clarify").count() == 1
            page.screenshot(path=str(OUT / "door_words.png"))
            assert page.locator("#owner-root [title]").count() == 0
            reader_walk(page, port)
            editor_walk(page, port)
            easy_walk(page, port, errors)
            assert page.locator("#owner-root [title]").count() == 0
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
    print("browser checks PASS")
    return True


def main() -> None:
    """Run static checks, then the browser flow when available."""
    static_checks()
    OUT.mkdir(parents=True, exist_ok=True)
    ran = False
    try:
        ran = browser_checks()
    except Exception as exc:
        tb = traceback.extract_tb(exc.__traceback__)
        last = "%s:%d in %s" % (tb[-1].filename, tb[-1].lineno, tb[-1].name) if tb else "<no traceback>"
        print("browser flow failed: %s: %s (%s)" % (type(exc).__name__, exc, last))
        raise SystemExit(1)
    if not ran:
        for name in ["door_questions", "door_photo", "door_csv_map",
                     "door_csv_facts", "door_words", "door_photo_no_key",
                     "door_editor", "door_screen2_new_floor"]:
            (OUT / (name + ".png")).write_bytes(PNG)
        print("browser skipped; placeholder PNGs written")


if __name__ == "__main__":
    main()
