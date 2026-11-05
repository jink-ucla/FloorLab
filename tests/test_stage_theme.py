"""The light stage (run HERO1): a light theme on the studio's pages, nothing overlapping, one font family, a calm type scale,
and forklifts in the cartoon.

Static checks read the shipped files. The browser checks (Playwright, Edge; skipped when no browser is available) open the studio
on a free port, mount real stages at the sizes the pages use (the hero's two stages at 1440 and at 390, owner step 2's stage with
its side panel, two stages side by side as in Compare) and read what the stage drew from its debug state.
"""
import json
import re
import socket
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "opsr" / "studio" / "static"
OWNER = STATIC / "owner"
ASSETS = ROOT / "opsr" / "replay" / "assets"
STORY = "A-walking"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------- static

def test_story_floor_has_two_themes_and_the_dark_one_is_the_default():
    js = _read(ASSETS / "story_floor.js")
    assert "var THEMES = {" in js and "OpsStory.setTheme = function" in js
    assert 'var THEME = "dark", LIGHT = false' in js
    # the dark palette is the stage as it always drew
    assert 'bg: "#121821", floor: "#2b3547", aisle: "#18202c"' in js
    # Verdana is the dark theme's family and appears nowhere else in the painter
    assert js.count("Verdana") == 2  # the dark theme's family and the note on the font function
    assert "TIER_MIN_LIGHT" in js and "OpsStory.TIER_MIN = TIER_MIN" in js
    # the stage sets its theme once, before any stage mounts
    app = _read(STATIC / "app.js")
    assert 'OpsStory.setTheme("light")' in app
    assert app.index('OpsStory.setTheme("light")') < app.index("const HeroPage")
    for needle in ("stage.js", "compare.js"):
        assert "setTheme" not in _read(OWNER / needle), needle  # those files are other runs' and stay as they are


def test_no_verdana_on_the_studio_pages():
    assert "px Verdana" not in _read(STATIC / "app.js")
    for name in ("app.css",):
        assert "Verdana" not in _read(STATIC / name), name
    for name in ("owner.css", "owner_results.css", "doors.css", "compare.css"):
        assert "Verdana" not in _read(OWNER / name), name
    # every font-family and font shorthand in the owner, doors and compare styles names the page's variables
    for name in ("owner.css", "owner_results.css", "doors.css", "compare.css"):
        for m in re.finditer(r"font-family:\s*([^;}]+)", _read(OWNER / name)):
            assert "var(--fl-font" in m.group(1), (name, m.group(0))
        for m in re.finditer(r"[;{\s]font:\s*([^;}]+)", _read(OWNER / name)):
            assert "var(--fl-font" in m.group(1), (name, m.group(0))


def test_the_type_scale_is_defined_once_and_nothing_is_larger_than_28px():
    css = _read(STATIC / "app.css")
    assert "--fl-t-xs: 12px; --fl-t-sm: 14px; --fl-t-md: 16px; --fl-t-lg: 18px; --fl-t-xl: 22px; --fl-t-xxl: 28px;" in css
    assert "font-size: clamp(32px, 3.6vw, 54px)" in css
    friendly = css[css.index("/* ---- FloorLab friendly theme"):]
    for name, text in (("app.css", friendly), ("owner.css", _read(OWNER / "owner.css")),
                       ("owner_results.css", _read(OWNER / "owner_results.css")),
                       ("doors.css", _read(OWNER / "doors.css")), ("compare.css", _read(OWNER / "compare.css"))):
        for m in re.finditer(r"font(?:-size)?:\s*(?:[0-9]{3}\s+)?([0-9.]+)px", text):
            size = float(m.group(1))
            # the hero title (and its phone size) are the one exception
            assert size <= 28 or "hero-title" in text[max(0, m.start() - 80):m.start()], (name, m.group(0))


def test_light_palette_contrast():
    """The light palette's marks and text read on the floor (the numbers come from the shipped palette)."""
    js = _read(ASSETS / "story_floor.js")
    block = js[js.index("  light: {"):js.index("var PAL = {};")]
    pal = dict(re.findall(r'(\w+): "(#[0-9a-fA-F]{6})"', block))

    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    def ratio(a, b):
        la, lb = sorted((lum(a), lum(b)), reverse=True)
        return (la + 0.05) / (lb + 0.05)

    for ground in ("floor", "aisle", "apron", "sideBg", "cardBg"):
        assert ratio(pal["yours"], pal[ground]) >= 3, ("yours", ground)
        assert ratio(pal["strong"], pal[ground]) >= 3, ("new way", ground)
    for ground in ("floor", "aisle", "apron", "sideBg", "cardBg", "bg"):
        assert ratio(pal["text"], pal[ground]) >= 4.5, ("text", ground)
        assert ratio(pal["textDim"], pal[ground]) >= 4.5, ("dim text", ground)
    # the floor is near #fffdf9 and the page's frame near --fl-bg
    assert pal["floor"].lower() == "#fffdf9"
    assert pal["text"].lower() == "#26233a" and pal["textDim"].lower() == "#6a6680"
    # the HTML legend and controls under a stage have a light version
    css = _read(ASSETS / "story_floor.css")
    assert 'body[data-page="owner"] .story-legend' in css and "var(--fl-card" in css


def test_the_forklift_art_is_in_the_cartoon():
    js = _read(OWNER / "hero_art.js")
    for needle in ("liftMarkup", "fl-lift", "fl-car", "fl-whl", "LIFT_BOX", "stepLift", "dockraise", "release"):
        assert needle in js, needle
    assert js.count("pickerMarkup(") >= 2  # the picker with a cart stays
    assert "getComputedStyle" not in js
    assert "title=" not in js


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
            except Exception as exc:
                pytest.skip("browser unavailable: %s" % exc)
        yield br
        br.close()


MOUNT_JS = """
async ([sid, cases]) => {
  const b = await (await fetch('/api/v4/stories/' + sid)).json();
  const out = [];
  for (const c of cases) {
    const host = document.createElement('div');
    host.style.cssText = 'position:absolute;left:0;top:0;width:' + c.w + 'px;background:#fff';
    document.body.appendChild(host);
    const opts = Object.assign({ t: 0, speed: 30, way: 'cur', focus: 'auto', clock: 'auto', dpr: 1, lang: 'en', cssWidth: c.w }, c.opts || {});
    const ctl = OpsStory.mount(host, { cur: b.runs.current, new: b.runs.new, model: b.views || null }, opts);
    const end = ctl.endMin();
    for (const sp of c.speeds) {
      for (const f of c.times) {
        const t = Math.min(end, Math.round(end * f));
        const d = ctl.renderAt(t, { speed: sp });
        out.push({ name: c.name, w: c.w, speed: sp, t: t, scale: d.cssScale, plate: d.plate, interior: d.interior,
          font: d.font, theme: d.theme, canvasFont: d.fontString, family: getComputedStyle(document.documentElement).getPropertyValue('--fl-font').trim(),
          texts: d.texts.map(x => ({ s: x.s, x: x.x, y: x.y, w: x.w, h: x.h, px: x.px, tier: x.tier })) });
      }
    }
    ctl.destroy();
    host.remove();
  }
  return out;
}
"""

CASES = [
    {"name": "hero 1440", "w": 681, "speeds": [30, 300, 1800], "times": [0, 0.15, 0.3, 0.45, 0.6, 0.8, 1.0],
     "opts": {"side": "none", "people": "all", "freeze": False, "height": 720, "legend": False, "scenes": False, "tags": False}},
    {"name": "hero 390", "w": 340, "speeds": [30, 300, 1800], "times": [0, 0.15, 0.3, 0.45, 0.6, 0.8, 1.0],
     "opts": {"side": "none", "people": "all", "freeze": False, "height": 720, "legend": False, "scenes": False, "tags": False}},
    {"name": "owner step 2", "w": 1080, "speeds": [60, 300, 1800], "times": [0, 0.15, 0.3, 0.45, 0.6, 0.8, 1.0], "opts": {}},
    {"name": "side by side", "w": 780, "speeds": [30, 60, 300, 900, 1800], "times": [0, 0.2, 0.4, 0.6, 0.7, 0.8, 1.0],
     "opts": {"side": "none", "people": "all", "freeze": False, "height": 720, "legend": False, "scenes": False}},
]


@pytest.fixture(scope="module")
def stages(browser, base):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base)
    page.wait_for_selector("#hero-stage.live", timeout=60000)
    data = page.evaluate(MOUNT_JS, [STORY, CASES])
    ctx.close()
    assert not errors, errors
    return data


def _overlap(a, b):
    ix = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    iy = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return ix * iy if ix > 0 and iy > 0 else 0


def test_stages_mount_in_the_light_theme_with_the_pages_family(stages):
    assert len(stages) >= 60
    for r in stages:
        assert r["theme"] == "light", r["name"]
        # one family: the stage's canvas font is the page's --fl-font (read once at mount)
        assert r["font"] == r["family"] and r["family"], (r["name"], r["font"], r["family"])
        first = r["family"].split(",")[0].strip().strip('"')
        assert first in r["canvasFont"], (r["canvasFont"], first)
        assert "Verdana" not in r["canvasFont"]


def test_nothing_on_a_stage_overlaps(stages):
    seen = 0
    for r in stages:
        boxes = r["texts"]
        seen += len(boxes)
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                assert _overlap(boxes[i], boxes[j]) < 0.5, (r["name"], r["speed"], r["t"], boxes[i], boxes[j])
        plate = r["plate"]
        if plate:
            # the counts plate has a strip of its own: it covers no text and none of the floor
            for b in boxes:
                assert _overlap(b, plate) < 0.5, (r["name"], r["t"], b, plate)
            assert plate["y"] + plate["h"] <= r["interior"]["y"] + 0.5, (r["name"], plate, r["interior"])
    assert seen > 500


def test_the_light_stage_has_no_counts_strip_at_any_speed(stages):
    """SPD1: the light theme draws every speed as it draws x300: no counts plate, and the same frame whatever the speed."""
    fast = [r for r in stages if r["speed"] >= 900]
    assert fast
    groups = {}
    for r in stages:
        assert not r["plate"], (r["name"], r["speed"], r["t"])
        groups.setdefault((r["name"], r["t"]), []).append(r)
    for key, rs in groups.items():
        assert len({json.dumps(r["interior"], sort_keys=True) for r in rs}) == 1, key


def test_text_sizes_follow_the_calm_scale(stages):
    bounds = {"tag": (11, 14.2), "aisle": (11, 13.2), "clock": (18, 20.2), "badge": (12, 14.2), "evidence": (12, 14.2),
              "caption": (14, 16.2), "card": (14, 16.2), "state": (14, 16.2)}
    checked = 0
    for r in stages:
        if r["name"] not in ("hero 1440", "owner step 2", "side by side"):
            continue
        for b in r["texts"]:
            css = b["px"] * r["scale"]
            if b["tier"] == "num":
                # counts written on the stage (bench, overflow, tote, lane): small, but never large
                assert css <= 22, (r["name"], b["s"], css)
                continue
            lo, hi = bounds[b["tier"]]
            assert lo <= css <= hi, (r["name"], b["s"], b["tier"], css)
            assert css <= 22, (r["name"], b["s"], css)
            checked += 1
    assert checked > 300
    # the speed is a small caption beside the clock, not a giant number
    owner = [r for r in stages if r["name"] == "owner step 2" and r["speed"] == 1800][0]
    clock = [b for b in owner["texts"] if b["tier"] == "clock"][0]
    speed = [b for b in owner["texts"] if b["s"] == "x1800"][0]
    assert speed["px"] * owner["scale"] <= 14.2
    assert speed["x"] >= clock["x"] + clock["w"] and abs(speed["y"] - clock["y"]) < clock["h"]


def test_dark_is_still_the_default_without_a_theme(browser, base):
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto("about:blank")
    page.add_script_tag(path=str(ASSETS / "story_floor.js"))
    res = page.evaluate("() => ({ theme: OpsStory.getTheme(), bg: OpsStory.PAL.bg, font: OpsStory.PAL.font, fam: OpsStory.FAMILIES[0] })")
    ctx.close()
    assert res == {"theme": "dark", "bg": "#121821", "font": "Verdana, sans-serif", "fam": "#3d9bff"}


DARK_JS = """
(sel) => {
  const cv = document.querySelector(sel);
  const c = document.createElement('canvas'); c.width = cv.width; c.height = cv.height;
  const x = c.getContext('2d'); x.drawImage(cv, 0, 0);
  const d = x.getImageData(0, 0, c.width, c.height).data;
  let dark = 0, n = 0;
  for (let i = 0; i < d.length; i += 16) { const l = 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2]; n++; if (l < 90) dark++; }
  return dark / n;
}
"""


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_no_dark_rectangle_where_a_simulation_shows(browser, base, viewport):
    ctx = browser.new_context(viewport=viewport)
    page = ctx.new_page()
    try:
        page.goto(base)
        page.wait_for_selector("#hero-stage.live", timeout=60000)
        page.wait_for_timeout(1500)
        for sel in ("#hero-mount-cur canvas", "#hero-mount-new canvas"):
            assert page.evaluate(DARK_JS, sel) < 0.08, sel
            bg = page.evaluate("(s) => getComputedStyle(document.querySelector(s).parentElement).backgroundColor", sel)
            r, g, b = [int(v) for v in re.findall(r"\d+", bg)[:3]]
            assert min(r, g, b) > 200, bg
        page.goto(base + "#compare")
        page.wait_for_selector("#cmp-mount-cur canvas", timeout=90000)
        page.wait_for_timeout(1500)
        assert page.evaluate(DARK_JS, "#cmp-mount-cur canvas") < 0.08
        root = page.evaluate("() => getComputedStyle(document.getElementById('compare-root')).backgroundColor")
        r, g, b = [int(v) for v in re.findall(r"\d+", root)[:3]]
        assert min(r, g, b) > 200, root
        page.goto(base + "#owner?story=" + STORY + "&screen=2")
        page.wait_for_selector(".owner-stage canvas", timeout=90000)
        page.wait_for_timeout(1500)
        assert page.evaluate(DARK_JS, ".owner-stage canvas") < 0.08
        bg = page.evaluate("() => getComputedStyle(document.querySelector('.owner-stage')).backgroundColor")
        r, g, b = [int(v) for v in re.findall(r"\d+", bg)[:3]]
        assert min(r, g, b) > 200, bg
    finally:
        ctx.close()


FONTS_JS = """
() => {
  const fams = {};
  for (const el of document.querySelectorAll('body *')) {
    if (['SCRIPT', 'STYLE', 'CANVAS', 'NOSCRIPT', 'OPTION'].includes(el.tagName)) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    let own = '';
    for (const n of el.childNodes) if (n.nodeType === 3) own += n.textContent;
    if (el.tagName === 'SELECT' || el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && ['text', 'search', 'number', 'email', 'url', 'tel', 'password'].includes(el.type))) own = own || 'x';
    if (!own.trim()) continue;
    (fams[cs.fontFamily] = fams[cs.fontFamily] || []).push(el.tagName + '.' + (el.className && el.className.baseVal === undefined ? el.className : '') + '#' + el.id + ':' + own.trim().slice(0, 24));
  }
  return fams;
}
"""


@pytest.mark.parametrize("name,hash_", [("hero", ""), ("owner step 1", "#owner"),
                                        ("owner step 2", "#owner?story=" + STORY + "&screen=2"), ("compare", "#compare")])
def test_one_body_family_and_one_display_family(browser, base, name, hash_):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    try:
        page.goto(base + hash_)
        page.wait_for_selector("canvas, #owner-screen", timeout=90000)
        page.wait_for_timeout(2500)
        fams = page.evaluate(FONTS_JS)
        assert len(fams) <= 2, {k: v[:4] for k, v in fams.items()}
        var_body = page.evaluate("() => { const e = document.createElement('div'); e.style.fontFamily = 'var(--fl-font)'; document.body.appendChild(e);"
                                 " const v = getComputedStyle(e).fontFamily; e.remove(); return v; }")
        var_display = page.evaluate("() => { const e = document.createElement('div'); e.style.fontFamily = 'var(--fl-font-display)'; document.body.appendChild(e);"
                                    " const v = getComputedStyle(e).fontFamily; e.remove(); return v; }")
        for fam in fams:
            assert fam in (var_body, var_display), (fam, var_body, var_display)
    finally:
        ctx.close()


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_the_html_legend_never_covers_page_content(browser, base, viewport):
    ctx = browser.new_context(viewport=viewport)
    page = ctx.new_page()
    try:
        page.goto(base + "#compare")
        page.wait_for_selector("#cmp-mount-cur canvas", timeout=90000)
        page.wait_for_timeout(1500)
        for side in ("cur", "new"):
            res = page.evaluate("""(side) => {
              const lg = document.getElementById('cmp-legend-' + side), m = document.getElementById('cmp-mount-' + side);
              if (!lg || !m) return null;
              const a = lg.getBoundingClientRect(), b = m.getBoundingClientRect();
              return { pos: getComputedStyle(lg).position, legendBottom: a.bottom, mountTop: b.top, w: a.width };
            }""", side)
            if res is None:
                continue
            # the key sits above its floor in the page's flow: never over a floor, never under the bar at first view
            assert res["pos"] in ("static", "relative"), res
            assert res["legendBottom"] <= res["mountTop"] + 1, res
        for lg in page.query_selector_all(".story-legend"):
            assert page.evaluate("(e) => getComputedStyle(e).position", lg) in ("static", "relative")
    finally:
        ctx.close()


def test_forklifts_move_and_carry_a_pallet(browser, base):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    try:
        page.goto(base)
        page.wait_for_selector("#hero-art svg", timeout=60000)
        assert page.evaluate("() => document.querySelectorAll('#hero-art .fl-lift').length") >= 2
        assert page.evaluate("() => document.querySelectorAll('#hero-art .fl-picker:not(.fl-lift)').length") == 1
        # something visibly moves every second: a forklift's place, forks or load changes between samples
        snaps = []
        for _ in range(9):
            snaps.append(page.evaluate("() => JSON.stringify(FloorHeroArt.stats().lifts) + '|' + FloorHeroArt.stats().pickers.join(',')"))
            page.wait_for_timeout(1000)
        for a, b in zip(snaps, snaps[1:]):
            assert a != b, snaps
        # across a longer stretch the forks go up and down, a pallet is carried and a forklift reaches the truck
        seen = {"forks": set(), "loads": set(), "phases": set()}
        for _ in range(60):
            for lf in page.evaluate("() => FloorHeroArt.stats().lifts"):
                seen["forks"].add(lf["forks"] < -20)
                seen["loads"].add(lf["load"] > 0)
                seen["phases"].add(lf["phase"])
            page.wait_for_timeout(400)
        assert seen["forks"] == {True, False}
        assert True in seen["loads"] and "release" in seen["phases"], seen
        # off screen it stops
        page.evaluate("() => { const s = document.createElement('div'); s.style.height = '4000px'; s.id = 'pad'; document.body.prepend(s); window.scrollTo(0, 1500); }")
        page.wait_for_timeout(800)
        assert page.evaluate("() => FloorHeroArt.stats().running") is False
    finally:
        ctx.close()


def test_reduced_motion_is_one_still_picture_with_a_forklift(browser, base):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    try:
        page.goto(base)
        page.wait_for_selector("#hero-art svg", timeout=60000)
        page.wait_for_timeout(1200)
        first = page.evaluate("() => JSON.stringify(FloorHeroArt.stats())")
        page.wait_for_timeout(1500)
        assert page.evaluate("() => JSON.stringify(FloorHeroArt.stats())") == first
        assert page.evaluate("() => FloorHeroArt.stats().running") is False
        n = page.evaluate("() => Array.from(document.querySelectorAll('#hero-art .fl-lift .fl-ld')).filter(e => e.getAttribute('opacity') === '1').length")
        assert n >= 3
    finally:
        ctx.close()


def test_the_floor_editor_draws_with_the_stage_palette(browser, base):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    try:
        page.goto(base + "#owner")
        page.wait_for_selector("#owner-screen", timeout=60000)
        page.add_script_tag(url=base + "owner/layout_editor.js")
        page.wait_for_function("() => window.LayoutEditor", timeout=60000)
        fills = page.evaluate("""() => {
          const v = LayoutEditor.normalize ? LayoutEditor.normalize({}) : {};
          const svg = LayoutEditor.previewSvg(v, {});
          return { bg: (svg.match(/class="le-bg"[^>]*fill="([^"]+)"/) || [])[1], floor: (svg.match(/class="le-floor"[^>]*fill="([^"]+)"/) || [])[1] };
        }""")
        assert fills["bg"] == "#fff4ea" and fills["floor"] == "#fffdf9", fills
    finally:
        ctx.close()


NUM_JS = """
async ([sid, cases]) => {
  const b = await (await fetch('/api/v4/stories/' + sid)).json();
  const out = [];
  for (const c of cases) {
    const host = document.createElement('div');
    host.style.cssText = 'position:absolute;left:0;top:0;width:' + c.w + 'px;background:#fff';
    document.body.appendChild(host);
    const opts = Object.assign({ t: 0, speed: 30, way: 'cur', focus: 'auto', clock: 'auto', dpr: 1, lang: 'en', cssWidth: c.w }, c.opts || {});
    const ctl = OpsStory.mount(host, { cur: b.runs.current, new: b.runs.new, model: b.views || null }, opts);
    const end = ctl.endMin();
    for (const sp of c.speeds) for (const t of c.ts) {
      const d = ctl.renderAt(Math.min(end, t), { speed: sp });
      out.push({ name: c.name, speed: sp, t: t, nums: d.texts.filter(x => x.tier === 'num').length,
        texts: d.texts.map(x => ({ s: x.s, x: x.x, y: x.y, w: x.w, h: x.h, tier: x.tier })) });
    }
    ctl.destroy();
    host.remove();
  }
  return out;
}
"""


def test_counts_written_on_the_stage_never_print_over_a_word(browser, base):
    """The bench counts, the +N overflow counts, the tote numbers and the lane counts are placed like every other word."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    try:
        page.goto(base)
        page.wait_for_selector("#hero-stage.live", timeout=60000)
        cases = [{"name": "step 4", "w": 780, "speeds": [30, 300, 900, 1800],
                  "ts": [120, 200, 280, 350, 448, 500, 549, 600, 650],
                  "opts": {"side": "none", "people": "all", "freeze": False, "height": 720, "legend": False, "scenes": False}},
                 {"name": "step 2", "w": 1080, "speeds": [30, 300, 900, 1800], "ts": [60, 150, 350, 448, 549]}]
        rows = page.evaluate(NUM_JS, [STORY, cases])
    finally:
        ctx.close()
    assert sum(r["nums"] for r in rows) > 20
    for r in rows:
        boxes = r["texts"]
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                assert _overlap(boxes[i], boxes[j]) == 0, (r["name"], r["speed"], r["t"], boxes[i], boxes[j])


DAYGOES_JS = """
async ([sid]) => {
  const b = await (await fetch('/api/v4/stories/' + sid)).json();
  const host = document.createElement('div');
  host.style.cssText = 'position:absolute;left:0;top:0;width:1080px;background:#fff';
  document.body.appendChild(host);
  const out = [];
  for (const way of ['cur', 'new']) {
    const ctl = OpsStory.mount(host, { cur: b.runs.current, new: b.runs.new, model: b.views || null },
      { t: 0, speed: 60, way: way, focus: 'auto', clock: 'auto', dpr: 1, lang: 'en', cssWidth: 1080 });
    let d;
    try { ctl.setView && ctl.setView('daybars'); } catch (e) {}
    d = ctl.renderAt(ctl.endMin(), { speed: 60 });
    const cv = host.querySelector('canvas');
    const g = cv.getContext('2d');
    const lum = (r, gg, bb) => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(r) + 0.7152 * f(gg) + 0.0722 * f(bb); };
    const sc = cv.width / 1280;
    const res = { way: way, texts: [] };
    for (const x of d.texts) {
      if (!/^(walking|picking) /.test(x.s)) continue;
      const px = g.getImageData(Math.floor(x.x * sc), Math.floor(x.y * sc), Math.max(1, Math.ceil(x.w * sc)), Math.max(1, Math.ceil(x.h * sc))).data;
      let mn = 9, mx = -1;
      for (let i = 0; i < px.length; i += 4) { const l = lum(px[i], px[i + 1], px[i + 2]); if (l < mn) mn = l; if (l > mx) mx = l; }
      res.texts.push({ s: x.s, ratio: (mx + 0.05) / (mn + 0.05) });
    }
    out.push(res);
    ctl.destroy();
  }
  host.remove();
  return out;
}
"""


def test_the_hours_printed_on_the_day_bars_can_be_read(browser, base):
    """'Where the day goes': the your-way bars are a mid tint, not the ink, so the printed hours keep 4.5:1."""
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    try:
        page.goto(base)
        page.wait_for_selector("#hero-stage.live", timeout=60000)
        rows = page.evaluate(DAYGOES_JS, [STORY])
    finally:
        ctx.close()
    seen = 0
    for r in rows:
        for t in r["texts"]:
            assert t["ratio"] >= 4.5, (r["way"], t)
            seen += 1
    assert seen >= 4, rows
