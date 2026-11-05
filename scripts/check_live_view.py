"""LIVE1 end-to-end checks.

Usage (mock mode only, never a live Meta Muse call):
  check_live_view.py rebuild-c  [--out DIR]   rebuild story C in cache mode with the job's partials recorded
  check_live_view.py compare    [--old FILE]  compare the rebuilt story with results/v4/stories/C.json
  check_live_view.py pages [--merged]         Playwright checks against a studio you start in mock mode
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
LIVE = ROOT / "results" / "v4" / "live1"

# Ten paths differ on a rebuild of untouched code too (the stored file is older than the code).
OLD_DIFFS = {"/built", "/funnel/env_note", "/funnel/n_rounds", "/funnel/rounds_asked", "/improve/muse/mode",
             "/improve/muse/replayed", "/improve/muse/usd", "/improve/rounds_asked", "/improve/rounds_run",
             "/improve/stopped"}
ALLOWED = OLD_DIFFS | {"/funnel/chart", "/improve/chart"}


def rebuild_c(out_dir: Path, record: Path, mode: str = "cache", workers: int = 4) -> dict:
    """Rebuild story C as build_stories.build_one does, with a recording ctx. Nothing lands in results/v4/stories."""
    import build_stories as bs
    from opsr.lab import batch
    from opsr.lab.floor_config import apply_floor_patch, preset_config
    from opsr.lab.story_bundle import job_story, prepare_story

    batch.set_default_workers(workers)
    pid = "C"
    entry = bs._load_entry(pid)
    cfg = preset_config(entry.get("preset", pid))
    if isinstance(entry.get("patch"), dict) and entry["patch"]:
        cfg = apply_floor_patch(cfg, entry["patch"])
    if entry.get("confirm_all"):
        for _rk, node in list((cfg.get("rules") or {}).items()):
            if isinstance(node, dict):
                node["confirmed"] = True
    intake = {"method": "questions", "photo_url": None,
              "checklist": [{"item": "floor", "status": "done", "by": "owner"}], "ask": []}
    site = {"owner_name": entry.get("owner_name", pid),
            "wage_per_h": (cfg.get("money") or {}).get("wage_per_hour"),
            "days_per_week": (cfg.get("money") or {}).get("days_per_week", 5),
            "weeks_per_year": (cfg.get("money") or {}).get("weeks_per_year", 50)}
    args = {"config": cfg, "answers": entry.get("answers") or {}, "stopwatch": entry.get("stopwatch"),
            "intake": intake, "improve": True, "mode": mode, "session": "build-" + pid, "story_id": pid,
            "title": {"en": "%s floor" % entry.get("owner_name", pid)}, "site": site,
            "disclosure": entry.get("disclosure"), "goal": "everything"}
    t0 = time.time()
    log: list = []
    seen_cal = {"v": False}

    class Rec:
        def __init__(self):
            self.p = 0.0
            self.stage = ""

        def progress(self, p, stage=""):
            self.p, self.stage = float(p), stage

        def partial(self, obj):
            o = dict(obj)
            if "calibration" in o:
                if seen_cal["v"]:
                    o["calibration"] = "__same__"
                seen_cal["v"] = True
            log.append({"t": round(time.time() - t0, 2), "progress": self.p, "stage": self.stage,
                        "partial": copy.deepcopy(o)})

    ctx = Rec()
    prepared = prepare_story(args, ctx)
    res = job_story(prepared, ctx, out_dir=out_dir)
    total = round(time.time() - t0, 2)
    LIVE.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"total_s": total, "partials": log}, separators=(",", ":")), encoding="utf-8")
    batch.shutdown_pool()
    return {"path": res["path"], "total_s": total, "n_partials": len(log)}


def diff_paths(a, b, base="") -> set:
    out = set()
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) | set(b):
            if k not in a or k not in b:
                out.add("%s/%s" % (base, k))
            else:
                out |= diff_paths(a[k], b[k], "%s/%s" % (base, k))
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.add(base or "/")
        else:
            for i, (x, y) in enumerate(zip(a, b)):
                out |= diff_paths(x, y, "%s/%d" % (base, i))
    elif a != b:
        out.add(base or "/")
    return out


def dots_report(record: Path) -> dict:
    """When each dot arrived, and the first dot as a share of the run."""
    data = json.loads(record.read_text(encoding="utf-8"))
    total = float(data["total_s"])
    first_msg = None
    seen: dict = {}
    for row in data["partials"]:
        ch = (row["partial"] or {}).get("chart")
        if first_msg is None and ch is not None:
            first_msg = row["t"]
        for pt in (ch or {}).get("points", []):
            if pt.get("state") == "passed" and pt["id"] not in seen:
                seen[pt["id"]] = row["t"]
    first = min(seen.values()) if seen else None
    return {"total_s": total, "first_chart_message_s": first_msg, "dots": seen,
            "first_dot_s": first, "first_dot_share": (round(first / total, 3) if first is not None else None)}


def marks_report(record: Path) -> dict:
    """For a recorded Ask: when each idea's mark (a dot, or an x) first appeared, and how the run ended."""
    data = json.loads(record.read_text(encoding="utf-8"))
    total = float(data["total_s"])
    seen: dict = {}
    last = None
    for row in data["partials"]:
        ch = (row["partial"] or {}).get("chart")
        if not ch:
            continue
        last = ch
        for pt in ch.get("points", []):
            if pt.get("state") in ("passed", "failed", "lost", "refused", "not_tested") and pt["id"] not in seen:
                seen[pt["id"]] = {"t": row["t"], "state": pt["state"]}
    states = [p["state"] for p in (last or {}).get("points", [])]
    return {"total_s": total, "marks": seen, "n_marks": len(seen), "final_run": (last or {}).get("run"),
            "final_states": {k: states.count(k) for k in set(states)},
            "marks_before_end": bool(seen) and max(v["t"] for v in seen.values()) < total}


def compare(new_path: Path) -> dict:
    old = json.loads((ROOT / "results" / "v4" / "stories" / "C.json").read_text(encoding="utf-8"))
    new = json.loads(new_path.read_text(encoding="utf-8"))
    diffs = diff_paths(old, new)
    extra = sorted(d for d in diffs if not any(d == a or d.startswith(a + "/") for a in ALLOWED)
                   and not _failed_test_path(new, d))
    return {"all": sorted(diffs), "unexpected": extra}


def _failed_test_path(new, path) -> bool:
    """A verdict or reason of an idea that passed the trial days and failed the 20 test days may differ."""
    parts = path.strip("/").split("/")
    if len(parts) >= 3 and parts[0] == "funnel" and parts[1] == "ideas" and parts[-1] in ("verdict", "reason"):
        try:
            return new["funnel"]["ideas"][int(parts[2])]["verdict"] == "rejected"
        except Exception:
            return False
    if "rounds" in parts and "ideas" in parts and parts[-1] in ("status", "reason"):
        return True
    return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["rebuild-c", "compare", "dots", "pages", "marks"])
    ap.add_argument("--out", default=str(LIVE / "c_rebuild"))
    ap.add_argument("--merged", action="store_true")
    ap.add_argument("--mode", default="cache", choices=["cache", "mock"])
    ap.add_argument("--record", default="c_partials.json")
    ns = ap.parse_args(argv)
    out = Path(ns.out)
    if ns.cmd == "rebuild-c":
        res = rebuild_c(out, LIVE / ns.record, mode=ns.mode)
        print(json.dumps(res))
        return 0
    if ns.cmd == "compare":
        rep = compare(out / "C.json")
        print(json.dumps(rep, indent=1))
        print("COMPARE", "OK" if not rep["unexpected"] else "UNEXPECTED DIFFERENCES")
        return 0 if not rep["unexpected"] else 1
    if ns.cmd == "marks":
        print(json.dumps(marks_report(LIVE / ns.record), indent=1))
        return 0
    if ns.cmd == "pages":
        return pages_checks(ns.merged)
    if ns.cmd == "dots":
        rep = dots_report(LIVE / "c_partials.json")
        (LIVE / "c_dots_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
        print(json.dumps(rep, indent=1))
        return 0
    return 0


# ---------------------------------------------------------------------------------------------------- the pages ----
import socket  # noqa: E402
import threading  # noqa: E402


def real_build_dots(page, base) -> None:
    """A real day with a number typed: a dot per picking speed comes on the waiting card, and the old words never do."""
    page.goto(base + "/#owner")
    page.wait_for_selector("[data-check-group]", timeout=30000)
    page.locator('[data-check-group="floor"]').first.click()
    page.locator('[data-qkey="n_aisles"]').first.fill("7")
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_selector("#owner-confirm-card", timeout=30000)
    page.get_by_role("button", name="Keep editing").click()
    page.locator('[data-check-group="calibration"]').first.click()
    page.locator('[data-qkey="capacity_value"]').fill("2")
    page.get_by_role("button", name="Keep the sample shop's day").click()
    page.get_by_role("button", name="Save answers").click()
    page.wait_for_function("() => { const o = document.querySelector('.door-out'); return o && o.innerText.indexOf('Saved') >= 0; }", timeout=30000)
    page.locator("#owner-build").click()
    page.wait_for_selector("#owner-waiting", timeout=30000)
    most, seen, words = 0, [], ""
    for _ in range(600):
        if page.locator("#owner-waiting").count() == 0:
            break
        n = page.locator("#owner-waiting .mc-sdot").count()
        if n > most:
            most = n
            seen.append(n)
        words += page.locator("#owner-waiting").inner_text() if page.locator("#owner-waiting").count() else ""
        page.wait_for_timeout(500)
    print("waiting card dots as they came: %s" % seen)
    _need(most >= 10 and len(seen) >= 3, "the dots came one after another on a real build: %s" % seen)
    _need("do not fit" not in words and "does not fit" not in words, "the old words never showed on the waiting card")
    _need("About a minute" not in words, "no 'About a minute'")


def _free_port() -> int:
    for port in range(9540, 9560):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port between 9540 and 9559")


def _need(cond, msg: str) -> None:
    if not cond:
        print("FAIL", msg)
        raise AssertionError(msg)
    print("PASS", msg)


def _story(name: str) -> dict:
    return json.loads((ROOT / "results" / "v4" / "stories" / (name + ".json")).read_text(encoding="utf-8"))


def _asking_bundle() -> dict:
    """Story C as an owner's floor before the Ask: no ideas yet, so step 3 shows the Ask card."""
    b = _story("C")
    b["story_id"] = "own-12345678"
    b["stage"] = "current"
    b["options"], b["recommended"] = [], None
    b["funnel"] = {"asked": False, "ideas": [], "header": {"en": "Muse has not been asked yet."}, "footer": {"en": "x"},
                   "held_out": {"en": "x"}, "best_textbook": None, "days_tested": 20, "n_rounds": 0}
    return b


def _results_bundle() -> dict:
    b = _story("C")
    b["story_id"] = "own-12345678"
    return b


def _expand(partials: list) -> list:
    cal = None
    out = []
    for row in partials:
        p = dict(row["partial"])
        if p.get("calibration") not in (None, "__same__"):
            cal = p["calibration"]
        if p.get("calibration") == "__same__":
            p["calibration"] = cal
        out.append({"t": row["t"], "progress": row["progress"], "stage": row["stage"], "partial": p})
    return out


def _launch(pw):
    try:
        return pw.chromium.launch(channel="msedge", headless=True)
    except Exception:
        return pw.chromium.launch(headless=True)


JS_CHART = """() => { const s = document.querySelector('%s'); if (!s) return null; const r = s.getBoundingClientRect(); const vb = s.viewBox.baseVal;
  const t = [...s.querySelectorAll('text.mc-tick')].map((x) => parseFloat(getComputedStyle(x).fontSize) * (r.width / vb.width));
  const w = [...s.querySelectorAll('text:not(.mc-tick)')].map((x) => parseFloat(getComputedStyle(x).fontSize) * (r.width / vb.width));
  return {vb: vb.width, box: r.width, tick: Math.min(...t), words: Math.min(...w), ncircles: s.querySelectorAll('circle.mc-dot').length}; }"""

BUILD_HTML = """([b]) => { const info = {stage: 'checking', progress: 0.1, note: 'Starting.', partial: {build: b}, started: Date.now() - 65000,
  now: Date.now(), numbers: true, floorSvg: '', floorLoading: false,
  floorSummary: '9 aisles \u00B7 13 bays along each side \u00B7 1 block \u00B7 5 packing benches \u00B7 1 staging lane at each dock'};
  document.querySelector('#owner-screen').innerHTML = OwnerLive.buildCardHtml(info);
  OwnerLive.paintBuild(info); OwnerLive.paintBuild(info); return document.querySelector('#owner-wait-plot svg') ? 1 : 0; }"""


def pages_checks(merged: bool = False) -> int:
    from playwright.sync_api import sync_playwright
    from opsr.studio.server import StudioHandler, StudioServer
    LIVE.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    server = StudioServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:%d" % port
    rec = json.loads((LIVE / "c_partials.json").read_text(encoding="utf-8"))
    parts = _expand(rec["partials"])
    errors: list = []
    state = {"bundle": _asking_bundle(), "t0": None, "scale": rec["total_s"] / 22.0, "posts": []}
    fails = 0
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)

            def new_page(w, h):
                ctx = browser.new_context(viewport={"width": w, "height": h})
                page = ctx.new_page()
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" and not m.text.startswith("Failed to load") else None)
                page.on("pageerror", lambda e: errors.append(str(e)))

                def story(route):
                    route.fulfill(status=200, content_type="application/json", body=json.dumps(state["bundle"]))
                ctx.route("**/api/v4/stories/own-12345678", story)

                def post(route):
                    state["posts"].append(route.request.post_data)
                    state["t0"] = time.time()
                    route.fulfill(status=200, content_type="application/json", body=json.dumps({"job": "j1"}))
                ctx.route("**/api/v4/jobs/story", post)

                def poll(route):
                    el = (time.time() - (state["t0"] or time.time())) * state["scale"]
                    row = None
                    for r in parts:
                        if r["t"] <= el:
                            row = r
                    if el >= rec["total_s"]:
                        state["bundle"] = _results_bundle()
                        body = {"status": "done", "result": {"story_id": "own-12345678"}}
                    else:
                        body = {"status": "running", "progress": row["progress"] if row else 0.0, "stage": row["stage"] if row else "",
                                "partial": row["partial"] if row else {}}
                    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))
                ctx.route("**/api/v4/jobs/j1", poll)
                ctx.route("**/api/v4/muse/budget", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"mode": "mock"})))
                return ctx, page

            def no_overflow(page, what, scope=None):
                """No horizontal overflow. With a scope, nothing inside it reaches past the window: the page's own stage bar
                (.owner-bar-truck) already runs 3 px wide at 390 on step 4."""
                if scope:
                    over = page.evaluate("(sc) => Math.max(0, ...[...document.querySelectorAll(sc + ', ' + sc + ' *')].map(e => e.getBoundingClientRect().right - innerWidth))", scope)
                    _need(over <= 0.5, "nothing in %s reaches past the window: %s" % (scope, what))
                    return
                over = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
                _need(over <= 0, "no horizontal overflow: %s" % what)

            for (w, h, tag) in ((1440, 900, "1440"), (390, 844, "390")):
                # ---- the live card, from the recorded partials
                state["bundle"], state["t0"] = _asking_bundle(), None
                ctx, page = new_page(w, h)
                page.goto(base + "/#owner?story=own-12345678&screen=3")
                page.wait_for_selector("#ask-improve", timeout=30000)
                page.click("#ask-improve")
                page.wait_for_selector("#muse-live", timeout=10000)
                _need(page.evaluate("() => document.activeElement && document.activeElement.id") == "muse-live-h",
                      "the card takes the focus at the press (%s)" % tag)
                notes, dots_seen, pills_before_dot, first_dot_t = [], 0, None, None
                t_start = time.time()
                mid_shot = False
                while time.time() - t_start < 45:
                    if "screen=4" in page.url:
                        break
                    snap = page.evaluate("() => ({n: document.querySelectorAll('#ask-note').length, found: !!document.querySelector('#found-card'), "
                                         "txt: (document.querySelector('#ask-note') || {}).textContent || '', dots: document.querySelectorAll('#muse-live .mc-dot').length, "
                                         "pills: document.querySelectorAll('#muse-live .mc-pill').length, aim: document.querySelectorAll('#muse-live .mc-aim-line').length})")
                    if snap["n"] != 1:
                        if "screen=4" in page.url or snap["found"]:
                            break            # the Ask ended and the owner moved on to step 4
                        _need(False, "exactly one #ask-note at every moment (saw %d)" % snap["n"])
                    txt = snap["txt"].strip()
                    if txt and (not notes or notes[-1] != txt):
                        notes.append(txt)
                    d = snap["dots"]
                    if d and first_dot_t is None:
                        first_dot_t = time.time() - t_start
                        pills_before_dot = snap["pills"] == 3 and snap["aim"] == 1
                    dots_seen = max(dots_seen, d)
                    if d >= 5 and not mid_shot:
                        mid_shot = True
                        page.screenshot(path=str(LIVE / ("live_card_midrun_%s.png" % tag)), full_page=False)
                        no_overflow(page, "live card at %s" % tag)
                        m = page.evaluate(JS_CHART % "#muse-live svg.mc-chart")
                        _need(m and abs(m["vb"] - m["box"]) <= 1 and m["tick"] >= 11.9 and m["words"] >= 13.9,
                              "live chart drawn at true size at %s: %s" % (tag, m))
                    page.wait_for_timeout(300)
                _need(len(notes) >= 6, "the note line changes as the job runs: %d lines (%s ...)" % (len(notes), notes[:3]))
                _need(first_dot_t is not None and dots_seen >= 5, "dots appear before the end: first at %.1f s of the replay, %d dots" % (first_dot_t or -1, dots_seen))
                _need(pills_before_dot is True, "the aim line and its pills are there before the first dot")
                page.wait_for_function("location.hash.indexOf('screen=4') >= 0", timeout=30000)
                page.wait_for_selector("#found-card", timeout=15000)
                _need(page.locator("#found-card svg.mc-chart").count() == 1, "step 4 shows the chart at the end (%s)" % tag)
                m = page.evaluate(JS_CHART % "#found-card svg.mc-chart")
                _need(m and abs(m["vb"] - m["box"]) <= 1 and m["tick"] >= 11.9, "step 4 chart true width at %s: %s" % (tag, m))
                no_overflow(page, "step 4 at %s" % tag, "#found-card")
                page.locator("#found-card").scroll_into_view_if_needed()
                page.wait_for_timeout(700)
                page.locator("#found-card").screenshot(path=str(LIVE / ("step4_found_card_%s.png" % tag)))
                if tag == "1440":
                    page.click("#found-card .mc-replay-btn")
                    page.wait_for_timeout(2500)
                    part = page.locator("#found-card .mc-dot").count()
                    page.locator("#found-card").screenshot(path=str(LIVE / "step4_replay_partway_1440.png"))
                    page.wait_for_function("document.querySelector('#found-card .mc-replay-btn') && "
                                           "!document.querySelector('#found-card .mc-replay-btn').disabled", timeout=25000)
                    full = page.locator("#found-card .mc-dot").count()
                    _need(part < full == 12, "step 4 Replay adds dots one by one (%d then %d)" % (part, full))
                ctx.close()

                # ---- Compare on story C and a goal story
                ctx, page = new_page(w, h)
                page.goto(base + "/#compare?story=C")
                page.wait_for_selector("#cmp-found svg.mc-chart", timeout=30000)
                m = page.evaluate(JS_CHART % "#cmp-found svg.mc-chart")
                _need(m and abs(m["vb"] - m["box"]) <= 1 and m["tick"] >= 11.9 and m["words"] >= 13.9,
                      "Compare chart at %s: viewBox equals its box, text sizes: %s" % (tag, m))
                no_overflow(page, "Compare at %s" % tag)
                page.wait_for_timeout(700)
                page.locator("#cmp-found").screenshot(path=str(LIVE / ("compare_found_%s.png" % tag)))
                if tag == "1440":
                    page.click("#cmp-found .mc-replay-btn")
                    page.wait_for_timeout(2500)
                    part = page.locator("#cmp-found .mc-dot").count()
                    page.locator("#cmp-found").screenshot(path=str(LIVE / "compare_replay_partway_1440.png"))
                    page.wait_for_function("document.querySelector('#cmp-found .mc-replay-btn') && "
                                           "!document.querySelector('#cmp-found .mc-replay-btn').disabled", timeout=25000)
                    full = page.locator("#cmp-found .mc-dot").count()
                    _need(part < full == 12, "Compare Replay adds dots one by one, the end is the finished chart (%d then %d)" % (part, full))
                page.goto(base + "/#compare?story=A-walking")
                page.wait_for_function("document.querySelector('#cmp-found svg.mc-chart') && "
                                       "document.querySelector('#cmp-found svg.mc-chart').getAttribute('aria-label').indexOf('Walking saved a day') === 0", timeout=30000)
                page.wait_for_timeout(700)
                page.locator("#cmp-found").screenshot(path=str(LIVE / ("goal_story_chart_%s.png" % tag)))
                _need("Chart: walking saved a day by each verified idea" in (page.locator("#cmp-chart-title").text_content() or ""),
                      "A-walking on Compare: the axis is the goal's (%s)" % tag)
                ctx.close()

            # ---- the unchecked line and the tiny-day line, from a routed story
            unchecked = _results_bundle()
            unchecked["calibration"]["gate"] = "partly_checked"
            unchecked["unchecked"] = True
            state["bundle"] = unchecked
            ctx, page = new_page(1440, 900)
            for screen in (3, 4, 5):
                page.goto(base + "/#owner?story=own-12345678&screen=%d" % screen)
                page.wait_for_selector("#owner-screen h2", timeout=30000)
                page.wait_for_timeout(600)
                sel = {3: "#tried-unchecked", 4: "#results-unchecked", 5: "#plan-unchecked"}[screen]
                _need(page.locator(sel).count() == 1, "step %d shows the unchecked line" % screen)
                page.screenshot(path=str(LIVE / ("unchecked_step%d.png" % screen)))
            page.goto(base + "/#compare?story=own-12345678")
            page.wait_for_selector("#cmp-unchecked", timeout=30000)
            page.locator("#cmp-unchecked").scroll_into_view_if_needed()
            page.screenshot(path=str(LIVE / "unchecked_compare.png"))
            _need(True, "Compare shows the unchecked line")
            tiny = _asking_bundle()
            tiny["numbers"]["n_orders_shown"] = {"value": 3, "text": "3", "unit": "count"}
            state["bundle"] = tiny
            ctx.close()
            ctx, page = new_page(1440, 900)
            page.goto(base + "/#owner?story=own-12345678&screen=3")
            page.wait_for_selector("#ask-tiny", timeout=30000)
            page.locator("#ask-tiny").scroll_into_view_if_needed()
            page.screenshot(path=str(LIVE / "ask_tiny.png"))
            _need("about 3 orders a day" in (page.locator("#ask-tiny").text_content() or ""), "#ask-tiny at 3 orders")
            ctx.close()

            # ---- the model-check card with stub info, on a page of my own
            ctx, page = new_page(1440, 900)
            page.goto(base + "/#owner?story=own-12345678&screen=3")
            page.wait_for_selector("#owner-screen h2", timeout=30000)
            build = {"step": "check", "numbers": True, "stopwatch": False, "speeds": 13, "days": 3, "speed": 6, "show_days": 5,
                     "grid": [4, 6, 8, 10, 12, 15, 18, 22, 27, 33, 40, 50, 60], "owner": {"kind": "orders", "value": 2, "said": "about 2"},
                     "points": [{"shelf_s": g, "orders_out": o, "finish": "14:55", "due": 68} for g, o in ((4, 40), (6, 36), (8, 33), (10, 31), (12, 29))],
                     "check": None}
            failed = dict(build, step="day", speed=14, points=build["points"] + [{"shelf_s": 60, "orders_out": 26, "finish": "12:10", "due": 68}],
                          check={"level": "failed", "text": "Your numbers do not fit this floor yet. You said about 2 orders a day. Pick a fix below.",
                                 "closest": {"text": "Closest the simulated day got: 26 orders a day, at 60 s a line. You said about 2."}})
            nonum = dict(build, numbers=False, points=[], speed=1, owner=None)
            for name, b in (("during", build), ("no_numbers", nonum), ("failed", failed)):
                for (w, h) in ((1440, 900), (390, 844)):
                    page.set_viewport_size({"width": w, "height": h})
                    page.evaluate(BUILD_HTML, [b])
                    page.wait_for_timeout(200)
                    no_overflow(page, "build card %s at %d" % (name, w))
                    page.locator("#owner-waiting").screenshot(path=str(LIVE / ("build_card_%s_%d.png" % (name, w))))
            if merged:
                real_build_dots(browser.new_context(viewport={"width": 1440, "height": 900}).new_page(), base)
            ctx.close()
            browser.close()
        _need(not errors, "no console errors: %s" % errors[:3])
        if not merged:
            print("SKIP the real build with numbers (run with --merged)")
    except AssertionError:
        fails += 1
    finally:
        server.shutdown()
        server.server_close()
    print("check_live_view pages:", "FAIL" if fails else "PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
