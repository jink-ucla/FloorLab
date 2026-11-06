"""Present stays dark when it is reached from a light page .

The studio switches the stage's theme when its router shows a page, but Present has its own hash-change hook that draws
its first frame before that switch. Present starts paused, so the first frame is what stays on screen: arriving from
Compare or the front page drew a light stage on the dark Present page until Play was pressed. Present's show hook now sets
the dark theme itself before it draws.

Playwright with Edge or Playwright's Chromium (skipped when no browser is available), on the studio started on a free
port with no Meta key (tests/conftest.py clears the model settings): no model is called.
"""
import socket
import threading
from http.server import ThreadingHTTPServer

import pytest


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


# the share of sampled pixels that are dark on the Present stage's canvas
DARK_SHARE_JS = """
() => {
  const cv = document.querySelector('.present-stage canvas');
  if (!cv || !cv.width) return null;
  const c = document.createElement('canvas'); c.width = cv.width; c.height = cv.height;
  const x = c.getContext('2d'); x.drawImage(cv, 0, 0);
  const d = x.getImageData(0, 0, c.width, c.height).data;
  let dark = 0, n = 0;
  for (let i = 0; i < d.length; i += 16) { const l = 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]; n++; if (l < 90) dark++; }
  return dark / n;
}
"""


@pytest.mark.parametrize("start", ["#compare?story=C-labour", ""])
def test_present_reached_from_a_light_page_draws_dark(browser, base, start):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        page.goto(base + start)
        if start.startswith("#compare"):
            page.wait_for_selector("#cmp-play:not([disabled])", timeout=90000)
        else:
            page.wait_for_selector("#hero-stage.live", timeout=90000)
        assert page.evaluate("() => OpsStory.getTheme()") == "light"
        # the paused start of Present: its first frame is the one that stays on screen
        page.evaluate("() => { location.hash = '#present?story=A&tau=105&pause=1'; }")
        page.wait_for_selector("#tab-present:not(.hidden)", timeout=90000)
        page.wait_for_function("() => { const c = document.querySelector('.present-stage canvas'); return c && c.width > 0; }",
                               timeout=90000)
        page.wait_for_timeout(1500)
        assert page.evaluate("() => OpsStory.getTheme()") == "dark"
        share = page.evaluate(DARK_SHARE_JS)
        assert share is not None and share > 0.5, share
        # and back: Compare draws light again
        page.evaluate("() => { location.hash = '#compare?story=C-labour'; }")
        page.wait_for_selector("#tab-compare:not(.hidden)", timeout=90000)
        page.wait_for_timeout(1000)
        assert page.evaluate("() => OpsStory.getTheme()") == "light"
        assert not errors, errors
    finally:
        ctx.close()
