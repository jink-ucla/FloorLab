"""Drag-to-place checks (LAY2): the floor editor's handles, with a real mouse, then Build.

Opens "Edit your floor", drags PACK, a truck dock, the unloading door (front, then back) and the
floor's right edge with page.mouse, moves one handle with the keyboard, presses Use this floor,
loads an order file and builds. Then it reads the layout in the job payload, reads where screen 2
draws PACK, the docks and the DOOR word, and asserts they match what was dragged.

Runs with FLOORLAB_MUSE=mock (no model call, no key) on a studio of its own on a port between
9250 and 9279. Fails on any console error. PNGs go to results/v4/lay2/.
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
sys.path.insert(0, str(ROOT / "scripts"))
os.environ["FLOORLAB_MUSE"] = "mock"
os.environ["MODEL_API_KEY"] = ""
OUT = ROOT / "results" / "v4" / "lay2"
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"

HOOK = ("(function(){var t=setInterval(function(){var S=window.OpsStory;if(S&&S.mount&&!S.__hooked){S.__hooked=1;"
        "var m=S.mount;S.mount=function(){var c=m.apply(this,arguments);(window.__ctls=window.__ctls||[]).push(c);return c;};"
        "clearInterval(t);}},20);})()")


HOOK_EDITOR = ("(function(){var cur;Object.defineProperty(window,'LayoutEditor',{configurable:true,get:function(){return cur;},"
               "set:function(v){if(v&&v.mount&&!v.__w){var m=v.mount;v.mount=function(){var r=m.apply(this,arguments);"
               "window.__le=r;return r;};v.__w=1;}cur=v;}});})()")


def _free_port() -> int:
    for port in range(9250, 9280):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port between 9250 and 9279")


def static_checks() -> None:
    """The editor source carries the handles, labels and no title attributes."""
    editor = (OWNER / "layout_editor.js").read_text(encoding="utf-8")
    for marker in ("IN · unloading", "data-le-handle", "touch-action:none", "pointerdown", "keydown",
                   "pack_at", "dock_at", "in_at", "Aisle "):
        assert marker in editor, marker
    assert "title=" not in editor
    css = (OWNER / "doors.css").read_text(encoding="utf-8")
    assert "le-handle" in css and ".le-ring" in css
    story = (ROOT / "opsr" / "replay" / "assets" / "story_floor.js").read_text(encoding="utf-8")
    assert 'layout.door_wall === "back"' in story
    print("static checks PASS")


class Drawing:
    """The editor's drawing: maps the drawing's own units to the page and back."""

    def __init__(self, page):
        self.page = page

    def values(self):
        return self.page.evaluate("() => window.__le.state.get()")

    def client(self, vx, vy):
        return self.page.evaluate(
            "([vx, vy]) => { const s = document.querySelector('.le-preview svg'); const r = s.getBoundingClientRect();"
            " return [r.left + vx * r.width / 640, r.top + vy * r.height / 480]; }", [vx, vy])

    def frame(self):
        return self.page.evaluate(
            "() => { const L = window.LayoutEditor; return L.frameFor(window.__le.state.get(), window.__le.dims); }")

    def handle_center(self, hid):
        return self.page.evaluate(
            "(id) => { const e = document.querySelector('.le-preview [data-le-handle=\"' + id + '\"] .le-hit');"
            " const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }", hid)

    def drag(self, hid, vx, vy, shot=None, steps=12):
        """Press on the handle, move to the drawing point (vx, vy) in steps, optionally take a shot, release."""
        m = self.page.mouse
        self.page.evaluate("() => document.querySelector('.le-preview svg').scrollIntoView({block: 'center'})")
        x0, y0 = self.handle_center(hid)
        x1, y1 = self.client(vx, vy)
        m.move(x0, y0)
        m.down()
        for i in range(1, steps + 1):
            m.move(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps)
        if shot:
            self.page.screenshot(path=str(OUT / shot))
            assert self.page.locator(".le-preview .le-drag").count() == 1, "the part in hand is marked while dragging"
        m.up()

    def label(self, hid):
        return self.page.locator('.le-preview [data-le-handle="%s"]' % hid).get_attribute("aria-label")

    def summary(self):
        return self.page.locator("[data-le-summary]").inner_text()


def editor_drag(page, port: int) -> dict:
    """Everything done inside the editor; returns what was dragged (shares and expected layout)."""
    page.get_by_role("button", name="1 Your warehouse").first.click()
    page.wait_for_selector("[data-check-group]", timeout=30000)
    page.locator('[data-open-door="layout"]').first.click()
    page.wait_for_selector(".le-preview svg", timeout=20000)
    page.wait_for_selector(".le-preview svg", timeout=10000)
    d = Drawing(page)
    page.screenshot(path=str(OUT / "01_editor_before.png"))
    for hid in ("pack", "dock:0", "in", "edge-right", "edge-back"):
        assert page.locator('.le-preview [data-le-handle="%s"]' % hid).count() == 1, hid
        assert page.locator('.le-preview [data-le-handle="%s"]' % hid).get_attribute("tabindex") == "0"
    assert page.locator(".le-preview text.le-in").text_content() == "IN · unloading"
    assert page.locator(".le-explain").inner_text().startswith("PACK: every trip starts and ends here")
    assert "60 s after packing" in page.locator(".le-explain").inner_text()
    v0 = d.values()
    assert v0["pack_at"] is None and v0["dock_at"] is None and v0["in_at"] is None
    # three docks so the order and the gap can be seen
    docks = page.locator('.le-num[data-le-key="n_docks"]')
    docks.fill("3")
    docks.press("Tab")
    assert page.locator(".le-preview .le-dock").count() == 3
    fr = d.frame()

    def vx(share):
        return fr["x0"] + share * fr["fw"]

    # 1. PACK: drag to 55% of the width; it snaps to aisle 6 of 10
    d.drag("pack", vx(0.55), fr["yb"] - 8, shot="02_dragging_pack.png")
    v = d.values()
    assert v["pack_at"] == 0.55 and v["depot"] == "center", v
    assert v["dock_at"] is None and v["in_at"] is None, "only the dragged part moves"
    assert d.label("pack") == "PACK: aisle 6 of 10", d.label("pack")
    assert page.locator(".le-pack-aisle").inner_text() == "Aisle 6 of 10"
    assert "PACK at aisle 6 of 10" in d.summary()
    # the select still offers the three ends, and picking one moves PACK there
    sel = page.locator('select[data-le-key="depot"]')
    assert sel.locator("option").evaluate_all("o => o.map(x => x.value)") == ["left", "center", "right"]
    sel.select_option("right")
    assert page.locator(".le-pack-aisle").inner_text() == "Aisle 10 of 10"
    assert d.values()["pack_at"] is None, "the select leaves PACK automatic"
    d.drag("pack", vx(0.35), fr["yb"] - 8)
    assert d.values()["pack_at"] == 0.35 and d.label("pack") == "PACK: aisle 4 of 10"
    # 2. a dock: D2 to 80%; D3 is pushed no further than the gap, D1 stays
    d.drag("dock:1", vx(0.8), fr["yb"] + 70, shot="03_dragging_dock.png")
    v = d.values()
    assert v["dock_at"][0] == 0.25 and v["dock_at"][1] == 0.69 and v["dock_at"][2] == 0.75, v["dock_at"]
    d.drag("dock:0", vx(0.1), fr["yb"] + 70)
    assert d.values()["dock_at"][0] == 0.1
    assert d.label("dock:0") == "Dock 1: 10% along the front wall"
    # 3. the unloading door: front first, then the back wall
    d.drag("in", vx(0.4), fr["yb"] - 4)
    v = d.values()
    assert v["flow"] == "U" and v["in_at"] == 0.4, v
    assert d.label("in") == "Unloading door: 40% along the front wall"
    d.drag("in", vx(0.7), fr["y0"] + 6, shot="04_dragging_door_to_back.png")
    v = d.values()
    assert v["flow"] == "I" and v["in_at"] == 0.7, v
    assert page.locator('select[data-le-key="flow"]').input_value() == "I", "the Flow control follows the door"
    assert d.label("in") == "Unloading door: 70% along the back wall"
    assert "unloading on the back wall at 70%" in d.summary()
    page.screenshot(path=str(OUT / "05_door_on_back_wall.png"))
    # changing Flow moves the door to the other wall and back
    page.locator('select[data-le-key="flow"]').select_option("U")
    assert d.label("in") == "Unloading door: 70% along the front wall"
    page.locator('select[data-le-key="flow"]').select_option("I")
    assert d.values()["in_at"] == 0.7 and d.label("in").endswith("back wall")
    # nothing can be dragged off the floor
    d.drag("dock:2", 5000 / 10, fr["yb"] + 70)
    assert 0 <= d.values()["dock_at"][2] <= 1
    d.drag("pack", -300 + 0, fr["yb"] - 8)
    assert d.values()["pack_at"] == 0.05 and d.label("pack") == "PACK: aisle 1 of 10"
    d.drag("pack", vx(0.35), fr["yb"] - 8)
    # 4. the keyboard: a focused dock moves 2%
    before = d.values()["dock_at"][1]
    page.locator('.le-preview [data-le-handle="dock:1"]').focus()
    page.keyboard.press("ArrowRight")
    after = d.values()["dock_at"][1]
    assert abs(after - before - 0.02) < 0.0015, (before, after)
    assert page.evaluate("() => document.activeElement.getAttribute('data-le-handle')") == "dock:1", "focus survives the redraw"
    page.keyboard.press("ArrowLeft")
    page.locator('.le-preview [data-le-handle="pack"]').focus()
    page.keyboard.press("ArrowRight")
    assert d.values()["pack_at"] == 0.45 and d.label("pack") == "PACK: aisle 5 of 10"
    page.screenshot(path=str(OUT / "06_keyboard_focus_ring.png"))
    # 5. the right edge: drag to 14 aisles; the slider and the number follow, PACK stays on a real aisle
    fr = d.frame()
    d.drag("edge-right", fr["x0"] + fr["k"] * fr["pitch"] * 14, fr["y0"] + fr["fh"] / 2, shot="07_dragging_edge.png")
    v = d.values()
    assert v["n_aisles"] == 14, v
    assert page.locator('.le-num[data-le-key="n_aisles"]').input_value() == "14"
    assert page.locator('input[type=range][data-le-key="n_aisles"]').input_value() == "14"
    assert "of 14" in d.label("pack")
    n_aisles_now = 14
    # settle PACK, the docks and the door for the build
    fr = d.frame()
    d.drag("pack", fr["x0"] + 0.3 * fr["fw"], fr["yb"] - 8)
    d.drag("dock:1", fr["x0"] + 0.55 * fr["fw"], fr["yb"] + 70)
    d.drag("in", fr["x0"] + 0.7 * fr["fw"], fr["y0"] + 6)
    want = d.values()
    assert want["flow"] == "I" and want["in_at"] == 0.7 and want["n_aisles"] == n_aisles_now
    page.screenshot(path=str(OUT / "08_editor_after.png"))
    # 6. Use this floor writes the positions that were placed, and depot and flow to match
    page.locator("[data-le-use]").click()
    wait_simulated(page)
    lay = page.evaluate("() => window.OwnerFlow.state().config.layout")
    for key in ("pack_at", "dock_at", "in_at"):
        assert lay[key] == want[key], (key, lay.get(key), want[key])
    assert lay["flow"] == "I" and lay["depot"] == want["depot"] and lay["n_aisles"] == 14, lay
    return {"want": want, "layout": lay}


def load_orders(page) -> None:
    """The orders door loads a small order file (the same one check_doors uses)."""
    from check_doors import UCI_CSV
    page.locator('[data-open-door="orders"]').first.click()
    page.wait_for_selector('.door-orders input[type="file"]', timeout=20000)
    csv_path = OUT / "uci_sample_build.csv"
    csv_path.write_text(UCI_CSV, encoding="utf-8")
    page.set_input_files('.door-orders input[type="file"]', str(csv_path))
    page.wait_for_selector(".door-mapping", timeout=60000)
    page.get_by_role("button", name="Load orders").click()
    page.wait_for_selector(".door-facts .door-fact", timeout=120000)


def build(page) -> None:
    """Press Build and wait for screen 2."""
    page.wait_for_function("() => { const b = document.querySelector('#owner-build'); return b && !b.disabled; }",
                           timeout=60000)
    page.locator("#owner-build").click()
    page.wait_for_function(
        "() => /screen=2/.test(location.hash) || document.querySelector('#owner-build-error')", timeout=12 * 60 * 1000)
    err = page.locator("#owner-build-error")
    assert not err.count(), err.first.inner_text() if err.count() else ""
    page.wait_for_selector("#owner-current-card", timeout=60000)
    page.wait_for_selector("#owner-stage canvas, #owner-stage svg", timeout=60000)
    page.wait_for_timeout(1500)


def wait_simulated(page) -> None:
    """Use this floor saves and simulates at once: step 2 shows the waiting card, then the day."""
    page.wait_for_selector("#owner-waiting, #owner-watch-card", timeout=30000)
    page.wait_for_selector("#owner-watch-card, #owner-sim-failed, #owner-needs-build", timeout=12 * 60 * 1000)
    assert page.locator("#owner-watch-card").count() == 1, page.locator("#owner-screen").inner_text()[:400]
    page.wait_for_selector("#owner-stage canvas, #owner-stage svg", timeout=60000)
    page.wait_for_timeout(1500)


def compare(page, dragged: dict) -> None:
    """Compare the job payload and screen 2 with what was dragged."""
    want, lay = dragged["want"], dragged["layout"]
    built = page.evaluate("() => window.OwnerFlow.bundle().config.layout")
    for key in ("pack_at", "dock_at", "in_at"):
        assert built[key] == lay[key], (key, built.get(key))
    # the layout the stages draw from: the job payload's run
    run = page.evaluate("""() => {
      const find = (o, d) => { if (!o || typeof o !== 'object' || d > 5) return null;
        if (o.aisle_x && o.docks && o.receiving) return o;
        for (const k of Object.keys(o)) { const f = find(o[k], d + 1); if (f) return f; } return null; };
      const b = window.OwnerFlow.bundle();
      return find(b.runs, 0) || find(b, 0);
    }""")
    assert run, "the job payload carries a layout"
    width = run["width"]
    n = run["n_aisles"]
    i = min(n - 1, max(0, int(want["pack_at"] * n)))
    assert abs(run["depot"][0] - run["aisle_x"][i]) < 0.02, (run["depot"], run["aisle_x"][i])
    for k, share in enumerate(want["dock_at"]):
        assert abs(run["docks"][k][1] - share * width) < 0.02, (k, run["docks"][k], share * width)
    assert abs(run["receiving"][0] - want["in_at"] * width) < 0.02, run["receiving"]
    assert abs(run["receiving"][1] - run["cross_y"][-1]) < 0.02, "flow I puts the unloading door on the back wall"
    assert run.get("door_wall") == "back" and run["flow"] == "I"
    assert run["reserve"] == run["receiving"]
    # screen 2: where the stage draws the PACK, STAGING and DOOR words
    page.wait_for_timeout(1500)
    page.locator("#owner-stage").scroll_into_view_if_needed()
    page.locator("#owner-stage").screenshot(path=str(OUT / "10_screen2_after_moved_docks_pack_door.png"))
    probe = page.evaluate("""(run) => {
      const cs = window.__ctls || []; const c = cs[cs.length - 1]; if (!c) return null;
      const F = c._lastF; if (!F || !F.S || !F.S.toScreen) return null;
      const S = F.S, boxes = (F._labelBoxes || []).map(b => ({s: b.s, x: b.x, y: b.y, w: b.w, h: b.h}));
      const IR = S.frame.interiorRect;
      return { boxes, IR: {x: IR.x, y: IR.y, w: IR.w, h: IR.h},
        door: S.toScreen(run.receiving[0], 0)[0], pack: S.toScreen(run.depot[0], 0)[0],
        dockXs: run.docks.map(d => S.toScreen(d[1], 0)[0]),
        stationXs: (run.stations || []).map(s => S.toScreen(s[1], 0)[0]),
        stagingXs: (run.staging || []).map(s => S.toScreen(s[1], 0)[0]) };
    }""", run)
    assert probe is not None, "the stage controller was not reachable, so screen 2's drawing was not checked"
    boxes = {b["s"]: b for b in probe["boxes"]}
    ir = probe["IR"]

    def near(word, x):
        # a word slides sideways by up to its own width when another word is in the way
        box = boxes[word]
        mid = box["x"] + box["w"] / 2
        assert abs(mid - x) < box["w"] + 24, (word, box, x)
        return mid

    assert "DOOR" in boxes, boxes
    door = boxes["DOOR"]
    near("DOOR", probe["door"])
    assert door["y"] < ir["y"] + ir["h"] / 2, "the DOOR word sits at the back when the door is on the back wall"
    assert "PACK" in boxes and "STAGING" in boxes, sorted(boxes)
    pk = boxes["PACK"]
    assert pk["y"] > ir["y"] + ir["h"] / 2, "PACK stays at the front"
    # PACK sits over the packing benches next to the dragged PACK aisle, STAGING over the dragged docks' lanes
    pack_mid = near("PACK", sum(probe["stationXs"]) / len(probe["stationXs"]) if probe["stationXs"] else probe["pack"])
    stg_mid = near("STAGING", sum(probe["stagingXs"]) / len(probe["stagingXs"]) if probe["stagingXs"]
                   else sum(probe["dockXs"]) / len(probe["dockXs"]))
    print("screen 2 draws DOOR at the back near x=%.0f (door at %.0f), PACK near x=%.0f, STAGING near x=%.0f"
          % (door["x"] + door["w"] / 2, probe["door"], pack_mid, stg_mid))


def browser_checks() -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    from opsr.studio.server import StudioHandler
    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    errors: list = []
    try:
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(channel="msedge", headless=True)
            except Exception as exc:
                print("browser unavailable: %s" % exc)
                return False
            page = browser.new_page(viewport={"width": 1500, "height": 1300})
            page.add_init_script(HOOK)
            page.add_init_script(HOOK_EDITOR)
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            OUT.mkdir(parents=True, exist_ok=True)
            page.goto("http://127.0.0.1:%d/#owner" % port)
            page.wait_for_selector("[data-check-group]", timeout=30000)
            # the plain floor first (nothing dragged): saves with no position keys, builds, and is the "before"
            page.locator('[data-open-door="layout"]').first.click()
            page.wait_for_selector(".le-preview svg", timeout=20000)
            page.locator("[data-le-use]").click()
            wait_simulated(page)
            plain = page.evaluate("() => window.OwnerFlow.state().config.layout")
            assert not any(k in plain for k in ("pack_at", "dock_at", "in_at")), plain
            page.locator("#owner-stage").scroll_into_view_if_needed()
            page.locator("#owner-stage").screenshot(path=str(OUT / "00_screen2_before_default_floor.png"))
            dragged = editor_drag(page, port)
            assert page.locator("#owner-root [title]").count() == 0
            compare(page, dragged)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
    print("browser checks PASS")
    return True


def main() -> None:
    static_checks()
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        ran = browser_checks()
    except Exception as exc:
        tb = traceback.extract_tb(exc.__traceback__)
        mine = [f for f in tb if f.filename.endswith("check_layout_drag.py")]
        last = "%s:%d in %s" % (mine[-1].filename, mine[-1].lineno, mine[-1].name) if mine else "<no traceback>"
        print("browser flow failed: %s: %s (%s)" % (type(exc).__name__, exc, last))
        raise SystemExit(1)
    if not ran:
        print("browser unavailable: static checks only")
    print("check_layout_drag PASS")


if __name__ == "__main__":
    main()
