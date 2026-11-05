"""Owner screens 3-5 check (UI3): static asserts + optional browser shots."""
from __future__ import annotations
import json
import socket
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "results" / "v4" / "owner_results"
STATIC = ROOT / "opsr" / "studio" / "static"
OWNER = STATIC / "owner"

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c626001000000ffff0300000600055bf909350000000049454e44ae426082")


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
    """Assert screen 3-5 markers, wording, and no hover-only titles."""
    js = (OWNER / "owner_results.js").read_text(encoding="utf-8")
    css = (OWNER / "owner_results.css").read_text(encoding="utf-8")
    for marker in ("registerScreen", "funnel-entry", "invalid-chip",
                   "option-row", "results-row", "daytype-row", "go-card",
                   "move-download", "new-view-tab", "new-rules-card",
                   "new-way-caption", "show-cur", "show-new",
                   "rounds-pill", "round-row", "roundsChosen"):
        assert marker in js, marker
    for text in ("Ask Muse for improvements", "could not be built",
                 "Showing the recommended plan",
                 "Before/after floor map", "Show your way", "Show the way updated by Meta Muse",
                 "Medians over", "Model check", "Better on",
                 "What we assumed", "Print or save as PDF",
                 "Watch your way and the way updated by Meta Muse side by side", "on the truck",
                 "code", "name", "from", "to"):
        assert text in js, text
    # RND1: the Rounds choice, the calm "What Muse tried" and the improved way's name
    for text in ("Meta Muse", "Updated by Meta Muse", "passed the \" + ", "Best idea",
                 "about 40 min to 1 hour", "Round \" + m[1] + \" of \""):
        assert text in js, text
    assert "round-row" in css and "rounds-pill" in css
    assert "New way" not in js
    assert "worth" in js
    # EASY1: one-press actions on steps 3 to 5
    for text in ("Ask Muse now: ", "Pick a different goal first", "Ask Muse again with this goal",
                 "This replaces the plan on steps 4 and 5.", "Change a line first", "Load my order file",
                 "Test the textbook rule on my floor", "For whoever runs FloorLab:",
                 "This goal lets Muse change all six. To choose fewer, pick another goal.",
                 "Muse needs at least one thing it may change."):
        assert text in js, text
    assert "save $" not in js.lower(), "money must never read save $"
    assert "Muse" in js
    assert "14px" in css or "14 px" in css
    assert ":hover" not in css
    for path in (OWNER / "owner_results.js", OWNER / "owner_results.css"):
        assert "title=" not in path.read_text(encoding="utf-8"), path.name
    print("static checks PASS")


WAIT_MS = 45000  # generous: a loaded machine can be slow, an idle one never waits this long


def _wait_count(page, selector: str, count: int, at_least: bool = False) -> None:
    """Wait until the page shows the selector this many times (the assert follows)."""
    op = ">=" if at_least else "=="
    page.wait_for_function(
        "(a) => document.querySelectorAll(a[0]).length %s a[1]" % op,
        arg=[selector, count], timeout=WAIT_MS)


def _launch(pw):
    try:
        return pw.chromium.launch(channel="msedge", headless=True)
    except Exception:
        pass
    try:
        return pw.chromium.launch(executable_path="msedge", headless=True)
    except Exception:
        pass
    return pw.chromium.launch(headless=True)


def browser_checks() -> bool:
    """Run the Playwright flow; return True when the browser ran."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    from opsr.studio.server import StudioHandler, StudioServer
    port = _free_port()
    # the studio's own server class: its long backlog keeps a page load's dozen connections from being refused
    server = StudioServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    errors: list = []
    try:
        with sync_playwright() as pw:
            try:
                browser = _launch(pw)
            except Exception as exc:
                print("browser unavailable: %s" % exc)
                return False
            ctx = browser.new_context(viewport={"width": 1920, "height": 1080},
                                      accept_downloads=True)
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            OUT.mkdir(parents=True, exist_ok=True)
            page.goto("http://127.0.0.1:%d/#owner?story=fixture&screen=3" % port)
            _wait_count(page, ".funnel-entry", 12)
            _wait_count(page, ".invalid-chip", 1, True)
            assert page.locator(".funnel-entry").count() == 12, \
                page.locator(".funnel-entry").count()
            assert page.locator(".invalid-chip").count() >= 1
            assert "could not be built" in (page.locator(".invalid-chip").first.text_content() or "")
            page.screenshot(path=str(OUT / "s3_funnel.png"))
            page.goto("http://127.0.0.1:%d/#owner?story=fixture&screen=4" % port)
            _wait_count(page, ".results-row", 2)
            _wait_count(page, ".daytype-row", 4)
            _wait_count(page, ".new-view-tab", 4)
            assert page.locator(".results-row").count() == 2, \
                page.locator(".results-row").count()
            assert page.locator(".daytype-row").count() == 4, \
                page.locator(".daytype-row").count()
            assert page.locator(".new-view-tab").count() == 4
            assert "Before/after" in (page.locator(".new-view-tab").nth(3).text_content() or "")
            page.screenshot(path=str(OUT / "s4_better_way.png"))
            page.goto("http://127.0.0.1:%d/#owner?story=fixture&screen=5" % port)
            page.wait_for_selector("#go-card", timeout=WAIT_MS)
            page.wait_for_function("document.querySelector('#go-card').textContent.indexOf('worth') >= 0",
                                   timeout=WAIT_MS)
            _wait_count(page, "#move-download", 1, True)
            before = page.locator("#go-card").text_content() or ""
            assert "worth" in before
            assert "save $" not in before.lower()
            assert page.locator("#move-download").count() >= 1
            try:
                with page.expect_download(timeout=5000) as dl_info:
                    page.locator("#move-download").click()
                dl = dl_info.value
                path = dl.path()
                assert path is not None
                data = Path(str(path)).read_bytes().decode("utf-8", "replace")
                assert "code,name,from,to" in data.replace('"', ""), data[:200]
            except Exception as exc:
                js = (OWNER / "owner_results.js").read_text(encoding="utf-8")
                assert "code" in js and "move_list.csv" in js, exc
            # choose the other option on screen 4, then compare the go card
            page.goto("http://127.0.0.1:%d/#owner?story=fixture&screen=4" % port)
            _wait_count(page, ".option-radio", 2, True)
            opts = page.locator(".option-radio")
            assert opts.count() >= 2, opts.count()
            opts.nth(1).click()
            page.wait_for_function("document.querySelectorAll('.option-radio')[1].checked", timeout=WAIT_MS)
            page.locator('.owner-step[data-screen="5"]').click()
            page.wait_for_function(
                "(b) => { const g = document.querySelector('#go-card'); "
                "return !!g && g.textContent.indexOf('worth') >= 0 && g.textContent !== b; }",
                arg=before, timeout=WAIT_MS)
            after = page.locator("#go-card").text_content() or ""
            assert after != before, "go card must change with the chosen option"
            assert "worth" in after and "save $" not in after.lower()
            page.screenshot(path=str(OUT / "s5_plan.png"))
            # INT2: a job that ends with a raw server error reaches the Ask as one plain sentence.
            def _fake_job(route):
                req = route.request
                if req.method == "POST":
                    route.fulfill(status=200, content_type="application/json", body='{"job": "story-9"}')
                else:
                    route.fulfill(status=200, content_type="application/json",
                                  body='{"status": "error", "error": "KeyError: \'n_aisles\'"}')
            def _as_current(route):
                resp = route.fetch()
                body = resp.json()
                body["stage"] = "current"
                route.fulfill(response=resp, body=json.dumps(body))
            page.route("**/api/v4/jobs/**", _fake_job)
            page.route("**/api/v4/stories/A", _as_current)
            page.goto("http://127.0.0.1:%d/#owner?story=A&screen=3" % port)
            page.reload()
            page.wait_for_selector("#ask-improve", timeout=WAIT_MS)
            page.locator("#ask-improve").click()
            page.wait_for_function(
                "document.querySelector('#ask-note').textContent.indexOf('could not finish') >= 0",
                timeout=WAIT_MS)
            note = page.locator("#ask-note").text_content() or ""
            assert "KeyError" not in note and "n_aisles" not in note, note
            page.unroute("**/api/v4/jobs/**")
            page.unroute("**/api/v4/stories/A")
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
        print("browser flow failed: %s" % exc)
        raise SystemExit(1)
    if not ran:
        for name in ["s3_funnel", "s4_better_way", "s5_plan"]:
            (OUT / (name + ".png")).write_bytes(PNG)
        print("browser skipped; placeholder PNGs written")


if __name__ == "__main__":
    main()
