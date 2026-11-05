"""BND2/BND3 checks: the results screens show true, labelled numbers that follow the goal.

BND3 adds: no "nothing passed" verdict on a floor Muse was never asked about, Ask
on a story opened by link, an Ask that verifies nothing, units and medians on
the guard lines and the table, the end-of-day km tile, and a page load while a
mock improve job is running.

Starts its own studio server (MODEL_API_KEY empty, FLOORLAB_MUSE=mock) on a free
port, then drives Edge headless over #compare (C-labour, A-walking) and the owner
screens 2-5 of story C. Story C is re-assembled in memory from the shipped
C.json with the current code, so the shipped stories stay untouched.
Screenshots go to results/v4/results_truth/.
"""
from __future__ import annotations

import copy
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "results" / "v4" / "results_truth"
STORY_C = ROOT / "results" / "v4" / "stories" / "C.json"

NOT_ASKED = ("Muse has not been asked yet: pick a goal below and press "
             "Ask Muse for improvements.")
MUSE_OFF = ("Muse is off in this studio: Ask still tests the textbook rule "
            "on your floor, but no new ideas are suggested.")
REFUSED = "Confirm each line of your current way first"
MIDDOT = "·"


def _free_port() -> int:
    for port in range(8930, 8960):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port between 8930 and 8959")


def _calibration() -> dict:
    base = json.loads(STORY_C.read_text(encoding="utf-8"))
    cal = copy.deepcopy(base.get("calibration_result") or {})
    cal.update({"level": "checked", "proposals_allowed": True})
    cal["numbers"] = [
        {"id": "capacity", "metric": "orders_per_day", "owner": 110, "kind": "rough",
         "model": 109.0, "tol": 27.0, "binding": True, "passed": True},
        {"id": "misses_per_week", "owner": 0, "kind": "rough", "model": 0.0,
         "tol": 2.0, "binding": True, "passed": True},
        {"id": "finish_time", "owner": "14:00", "kind": "rough", "model": "13:42",
         "tol": 30.0, "binding": True, "passed": True},
    ]
    cal["checked_metrics"] = ["capacity"]
    return cal


def build_bundles() -> dict:
    """Story C re-assembled with the current code, in several shapes."""
    from opsr.lab import story_bundle as sb
    base = json.loads(STORY_C.read_text(encoding="utf-8"))
    cal = _calibration()
    site = {"owner_name": "Kim", "wage_per_h": 22.0}

    def make(sid, improve, stage, goal=None, **kw):
        return sb.assemble(
            copy.deepcopy(base["config"]), copy.deepcopy(cal),
            copy.deepcopy(base["runs"]["current"]),
            copy.deepcopy(base["runs"]["new"]) if improve is not None else None,
            copy.deepcopy(base["views"]), improve=copy.deepcopy(improve),
            intake=copy.deepcopy(base.get("intake")), story_id=sid,
            title=base["title"], site=site, disclosure=base.get("disclosure"),
            stage=stage, goal=goal, **kw)

    out = {}
    out["cur"] = make("C", None, "current")
    walk = make("C", base["improve"], "improved", "walking",
                why="How far your people move (movement radius).", source="keywords")
    for idea in walk["funnel"]["ideas"]:
        if idea["id"] != walk["recommended"]:
            idea["verdict"], idea["reason"] = "invalid", {"en": "not part of this goal"}
            break
    out["walk"] = walk
    out["own"] = make("own-12345678", base["improve"], "improved", "walking")
    out["labour"] = make("C", base["improve"], "improved", "labour")
    off = copy.deepcopy(base["improve"])
    for rnd in off.get("rounds") or []:
        rnd["ideas"] = []
    off.update({"options": [], "recommendation": None, "textbook": {}, "verified": [],
                "muse": {"calls": 3, "usd": 0.0, "cache_hits": 0, "mode": "cache",
                         "note": "Muse failed"}})
    out["off"] = make("C", off, "improved", "walking")
    # a real build that found nothing has no second run
    out["off"]["runs"]["new"] = None
    # a floor Muse was never asked about, opened by link as an own story
    out["ownc"] = make("own-12345678", None, "current")
    out["ownc"]["disclosure"] = None
    # the same floor in the shape shipped stories have: the old verdict line
    old = copy.deepcopy(out["cur"])
    old["verdict"]["line"] = {"en": "No verified gain on test days"}
    out["oldverdict"] = old
    # Muse was asked and every idea failed the test days
    none = copy.deepcopy(base["improve"])
    for rnd in none.get("rounds") or []:
        for idea in rnd.get("ideas") or []:
            idea["status"] = "rejected"
            idea["reason"] = "no gain"
    none.update({"options": [], "recommendation": None, "textbook": {}, "verified": []})
    out["none"] = make("own-12345678", none, "current", "walking")
    out["none"]["runs"]["new"] = None
    return out


def bundle_checks(bundles: dict) -> None:
    cur, ownc, none = bundles["cur"], bundles["ownc"], bundles["none"]
    _need(cur["funnel"]["asked"] is False and cur["verdict"]["line"]["en"] == "",
          "an unasked floor carries no verdict line")
    _need(bundles["off"]["funnel"]["muse_offline"] is True
          and bundles["off"]["verdict"]["line"]["en"] == "",
          "an offline floor carries no verdict line")
    _need(none["funnel"]["asked"] is True and none["recommended"] is None
          and none["verdict"]["line"]["en"] == "No verified gain on test days",
          "an asked floor with nothing verified keeps its verdict line")
    nums = cur["numbers"]
    _need(nums["cal_model_misses"]["text"] == "0 a week" and nums["cal_owner_misses"]["text"] == "0 a week",
          "Model check numbers carry unit text: %r" % nums["cal_model_misses"]["text"])
    _need(cur["calibration"]["interval"]["en"] == "within one order a day",
          "interval states the real gap: %r" % (cur["calibration"]["interval"],))
    walk = bundles["walk"]
    _need(walk["calibration"]["interval"]["en"] == "within one order a day", "walk interval")
    _need(cur["plan_common"] is not None, "plan_common kept")
    _need(cur["funnel"]["n_rounds"] == 0 and isinstance(none["funnel"]["n_rounds"], int),
          "the funnel carries n_rounds (0 when Muse was never asked)")
    _ok("bundles: no verdict on unasked or offline floors, units on Model check numbers, interval states the gap")


def start_server(port: int):
    env = dict(os.environ, MODEL_API_KEY="", FLOORLAB_MUSE="mock", PYTHONIOENCODING="utf-8")
    proc = subprocess.Popen([sys.executable, "-m", "opsr.studio", "--port", str(port)],
                            cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=2).read(10)
            return proc
        except Exception:
            if proc.poll() is not None:
                raise RuntimeError("studio server exited early")
            time.sleep(0.3)
    proc.kill()
    raise RuntimeError("studio server did not start")


def _launch(pw):
    try:
        return pw.chromium.launch(channel="msedge", headless=True)
    except Exception:
        return pw.chromium.launch(headless=True)


def _ok(msg: str) -> None:
    print("PASS", msg)


def _need(cond, msg: str) -> None:
    if not cond:
        print("FAIL", msg)
        raise AssertionError(msg)


def browser_checks(base: str, bundles: dict) -> None:
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    errors: list = []
    holder = {"C": bundles["cur"], "own": bundles["own"]}
    state = {"budget": None, "job": None}

    def serve_story(route, key):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(holder[key]))

    def budget_route(route):
        if state["budget"] is None:
            route.continue_()
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(state["budget"]))

    def job_route(route):
        if state["job"] is None:
            route.continue_()
        else:
            route.fulfill(status=409, content_type="application/json",
                          body=json.dumps(state["job"]))

    with sync_playwright() as pw:
        browser = _launch(pw)

        def new_page(width=1280, height=1600):
            ctx = browser.new_context(viewport={"width": width, "height": height})
            ctx.route("**/api/v4/stories/C", lambda r: serve_story(r, "C"))
            ctx.route("**/api/v4/stories/own-12345678", lambda r: serve_story(r, "own"))
            ctx.route("**/api/v4/muse/budget", budget_route)
            ctx.route("**/api/v4/jobs/story", job_route)
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(m.text)
                    if m.type == "error" and not m.text.startswith("Failed to load resource") else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            return ctx, page

        def shot(page, name):
            page.screenshot(path=str(OUT / name), full_page=True)

        # ---------------- compare: C-labour and A-walking on the real stories
        ctx, page = new_page(1600, 1000)
        page.goto(base + "/#compare?story=C-labour")
        page.wait_for_selector("#cmp-found", timeout=30000)
        txt = page.locator("#compare-root").text_content() or ""
        _need("a year at your wage" in txt, "C-labour keeps its money line")
        _need("Chart: picker-hours saved per 100 orders by each verified idea" in txt, "C-labour chart title follows the goal's axis")
        _need("Before and after are medians of the" in txt, "C-labour basis line")
        shot(page, "compare_C-labour.png")
        _ok("compare C-labour: money line kept, chart titled, basis stated")
        page.goto(base + "/#compare?story=A-walking")
        page.wait_for_function("document.querySelector('#cmp-goalband') && "
                               "document.querySelector('#cmp-goalband').textContent.indexOf('Shorter walks') >= 0",
                               timeout=30000)
        page.wait_for_selector("#cmp-found", timeout=30000)
        txt = page.locator("#compare-root").text_content() or ""
        low = txt.lower()
        _need("at your wage" not in low and "worth" not in low and "payback" not in low,
              "A-walking shows no money")
        _need("Frees about" in txt and "picker-hours a week." in txt, "A-walking shows hours instead")
        _need("Chart: walking saved a day by each verified idea" in txt, "A-walking chart title names the goal's axis")
        _need("Before and after are medians of the" in txt, "A-walking basis line")
        shot(page, "compare_A-walking.png")
        _ok("compare A-walking: no money lines, goal metric and hours shown")
        ctx.close()
        ctx, page = new_page(1600, 1000)
        page.goto(base + "/#compare?story=own-12345678")
        page.wait_for_selector("#cmp-found", timeout=30000)
        sub = page.locator(".cmp-sub").text_content() or ""
        _need(re.search(r"\bSam\b", sub) is None and "Kim" not in sub and (MIDDOT + " " + MIDDOT) not in sub.replace("  ", " "),
              "own floor carries no name in Compare: %r" % sub)
        root_txt = page.locator("#compare-root").text_content() or ""
        m = re.search(r"\bSam\b", root_txt)
        _need(m is None, "no Sam on Compare")
        shot(page, "compare_own.png")
        _ok("compare own floor: no owner name")
        ctx.close()
        holder["own"] = bundles["ownc"]
        ctx, page = new_page(1600, 1000)
        page.goto(base + "/#compare?story=own-12345678")
        page.wait_for_selector(".cmp-sub", timeout=30000)
        sub = (page.locator(".cmp-sub").text_content() or "").strip()
        _need(not sub.endswith(MIDDOT) and not sub.startswith(MIDDOT), "no dangling middot: %r" % sub)
        ctx.close()
        holder["own"] = bundles["own"]
        _ok("compare own floor without a disclosure: no dangling separator")

        # unasked and offline floors say so and carry no "No verified gain" line
        for key, want, name in (("cur", "Muse has not been asked yet", "unasked"),
                                ("oldverdict", "Muse has not been asked yet", "unasked (old verdict line)"),
                                ("off", "Muse is off in this studio", "offline")):
            holder["C"] = bundles[key]
            ctx, page = new_page(1600, 1000)
            page.goto(base + "/#compare?story=C")
            page.wait_for_selector("#cmp-no-new", timeout=30000)
            txt = page.locator("#compare-root").text_content() or ""
            note = page.locator("#cmp-no-new").text_content() or ""
            _need(want in txt, "%s floor on Compare says %r" % (name, want))
            _need("No change passed the checks" not in txt, "%s floor: no 'No change passed'" % name)
            _need("No verified gain" not in txt, "%s floor: no 'No verified gain' line" % name)
            _need(note.strip() and not note.strip().endswith(MIDDOT), "note text: %r" % note)
            ctx.close()
        holder["C"] = bundles["none"]
        ctx, page = new_page(1600, 1000)
        page.goto(base + "/#compare?story=C")
        page.wait_for_selector("#cmp-no-new", timeout=30000)
        txt = page.locator("#compare-root").text_content() or ""
        _need("No change passed the checks" in txt, "an asked floor with nothing verified says so")
        ctx.close()
        holder["C"] = bundles["cur"]
        _ok("compare: unasked and offline floors say so, no verdict line; asked-and-failed keeps its words")

        # guard units, medians in the table, the end-of-day km tile
        ctx, page = new_page(1600, 1000)
        page.goto(base + "/#compare?story=A-walking")
        page.wait_for_selector("#cmp-found", timeout=30000)
        page.wait_for_selector(".cmp-guards", timeout=30000)
        guards = page.locator(".cmp-guards").text_content() or ""
        _need(re.search(r"90% of orders ready within \d[\d,]* min (?:->|→) \d[\d,]* min", guards) is not None,
              "turnaround guard has min: %r" % guards)
        _need(re.search(r"Picker-hours a day \d[\d,.]* h (?:->|→) \d[\d,.]* h", guards) is not None,
              "picker-hours guard has h: %r" % guards)
        page.wait_for_selector("#cmp-table", timeout=30000)
        table = page.locator("#cmp-table").text_content() or ""
        head = page.locator(".cmp-below h3").first.text_content() or ""
        _need(head.startswith("Medians over "), "table heading says medians: %r" % head)
        _need(re.search(r"Walked a day\d[\d,]*\.\d km \(\d[\d,]*\.\d-\d[\d,]*\.\d\)", table) is not None,
              "walked row has km and one decimal: %r" % table)
        _need(re.search(r"Picker-hours a day\d[\d,]*\.\d h \(", table) is not None, "picker-hours row has h")
        _need(re.search(r"90% of orders ready within\d+ min \(", table) is not None, "turnaround row has min")
        bundle_a = json.loads(urllib.request.urlopen(base + "/api/v4/stories/A-walking").read())
        from opsr.lab import fmt as _fmt
        km_cur = bundle_a["numbers"]["km_today"]["text"]
        km_new = _fmt.fmt_number(bundle_a["numbers"]["km_today"]["value"]
                                 + bundle_a["numbers"]["km_change_today"]["value"], "km")
        page.get_by_text("Skip to end of day").first.click()
        page.wait_for_function("document.getElementById('cmp-status') && "
                               "document.getElementById('cmp-status').textContent.indexOf('Day finished') >= 0",
                               timeout=15000)
        _need((page.locator("#cmp-cur-km").text_content() or "") == km_cur,
              "end-of-day tile (your way) equals the bundle: %r vs %r"
              % (page.locator("#cmp-cur-km").text_content(), km_cur))
        _need((page.locator("#cmp-new-km").text_content() or "") == km_new,
              "end-of-day tile (new way) equals the bundle: %r vs %r"
              % (page.locator("#cmp-new-km").text_content(), km_new))
        shot(page, "compare_A-walking_units.png")
        ctx.close()
        _ok("compare A-walking: guard units, medians with units, end-of-day tile equals the bundle")

        # ---------------- screen 2: Model check lines
        holder["C"] = bundles["cur"]
        ctx, page = new_page()
        page.goto(base + "/#owner?story=C&screen=2")
        page.wait_for_function("document.body.textContent.indexOf('Model check') >= 0", timeout=30000)
        card = page.locator("#owner-screen").text_content() or ""
        for want in ("Model: 109 %s You: about 110 ✓ — Orders a day" % MIDDOT,
                     "Model: 0 a week %s You: about 0 a week ✓ — Missed orders" % MIDDOT,
                     "Model: 1:42 pm %s You: about 2 pm ✓ — Finish time" % MIDDOT):
            _need(want in card, "screen 2 line: %s" % want)
        _need("Model: 115" not in card and "misses a week" not in card, "no old unrelated numbers")
        shot(page, "screen2_model_check.png")
        _ok("screen 2: Model check lines compare the checked numbers")

        # ---------------- screen 3 before Ask
        page.goto(base + "/#owner?story=C&screen=3")
        page.wait_for_selector("#goal-card", timeout=30000)
        s3 = page.locator("#owner-screen").text_content() or ""
        _need(NOT_ASKED in s3, "screen 3 says Muse has not been asked")
        _need("Muse sent no usable ideas" not in s3 and "Round 1" not in s3
              and "test days ·" not in s3, "screen 3 shows no empty funnel")
        _need((page.locator("#goal-muse-off").text_content() or "") == "", "mock server: Muse is connected")
        page.get_by_label("Shorter walks", exact=False).first.check()
        guards = page.locator(".goal-guards").text_content() or ""
        _need(guards == "Must not get worse: late orders, turnaround, picker-hours", guards)
        _need("It will not change: When work is released, Truck pickup times, Crew size"
              in (page.locator(".goal-locked").text_content() or ""), "locked levers listed")
        page.fill("#goal-text", "feet")
        plan_body = {"goal": "walking", "label": "Shorter walks", "levers": ["storage", "walk", "zones", "cart"],
                     "why": "How far your people move (movement radius).", "source": "keywords"}
        page.route("**/api/v4/goal/plan", lambda r: r.fulfill(
            status=200, content_type="application/json", body=json.dumps(plan_body)))
        page.click("#goal-read")
        page.wait_for_selector("#goal-why", timeout=10000)
        _need((page.locator("#goal-why").text_content() or "") ==
              "Why: How far your people move (movement radius).", "planner why shown")
        _need("Matched by keywords" in (page.locator("#goal-note").text_content() or ""), "keywords note kept")
        _ok("screen 3: not asked yet, guards and the planner's why on the goal card")

        # refused Ask shows the server's message
        state["job"] = {"error": "gate closed", "level": "", "message": REFUSED}
        page.click("#ask-improve")
        page.wait_for_function("document.querySelector('#lines-panel') && "
                               "!document.querySelector('#ask-improve').disabled", timeout=15000)
        note = (page.locator("#lines-panel").text_content() or "").strip()
        _need("how you work today" in note, "a refused Ask opens the lines panel: %r" % note[:120])
        _need("Not available in this build" not in note and "gate closed" not in note, "no server words")
        state["job"] = {"error": "no way to do that"}
        page.click("#ask-improve")
        page.wait_for_function("document.querySelector('#ask-note').textContent.indexOf('could not finish') >= 0",
                               timeout=15000)
        note2 = (page.locator("#ask-note").text_content() or "").strip()
        _need("no way" not in note2, "the server's own words stay off the screen: %r" % note2)
        state["job"] = None
        shot(page, "screen3_before_ask.png")
        _ok("screen 3: a refused Ask opens the lines; a failed Ask says so in plain words")
        ctx.close()

        # a story opened by link: the Ask sends the bundle's config
        link_bundle = json.loads(json.dumps(bundles["ownc"]))
        link_bundle["goal"] = {"id": "walking", "label": "Shorter walks", "source": "chosen",
                               "levers": [{"id": "storage"}, {"id": "walk"}, {"id": "zones"}, {"id": "cart"}]}
        cr = link_bundle.setdefault("calibration_result", {})
        cr["numbers"] = [{"id": "capacity", "metric": "orders_per_day", "owner": 42, "kind": "rough",
                          "model": 41.0},
                         {"id": "finish_time", "owner": "16:00", "kind": "rough", "model": "16:03"}]
        bundles["ownc"] = link_bundle
        holder["own"] = link_bundle
        posted = {}

        def capture(route):
            try:
                posted["body"] = json.loads(route.request.post_data or "{}")
            except Exception:
                posted["body"] = {}
            route.fulfill(status=409, content_type="application/json",
                          body=json.dumps({"error": "gate closed", "message": REFUSED}))
        ctx, page = new_page()
        page.route("**/api/v4/jobs/story", capture)
        page.goto(base + "/#owner?story=own-12345678&screen=3")
        page.wait_for_selector("#ask-improve", timeout=30000)
        page.click("#ask-improve")
        page.wait_for_function("document.querySelector('#lines-panel') && "
                               "!document.querySelector('#ask-improve').disabled", timeout=15000)
        note = (page.locator("#lines-panel").text_content() or "").strip()
        _need("how you work today" in note, "Ask by link reaches the server's own check (the lines panel): %r" % note[:120])
        _need("must be an object" not in note, "no 'must be an object' for a story opened by link")
        _need(isinstance(posted.get("body", {}).get("config"), dict) and posted["body"]["config"],
              "Ask by link posts the bundle's config")
        ob = bundles["ownc"]
        owner_nums = {n["id"]: n for n in (ob.get("calibration_result") or {}).get("numbers", [])
                      if n.get("owner") is not None}
        sent = posted["body"].get("answers") or {}
        for nid, n in owner_nums.items():
            if nid in ("capacity", "finish_time", "misses_per_week", "overtime_h_per_week"):
                _need((sent.get(nid) or {}).get("value") == n["owner"],
                      "Ask by link posts the owner's checked %s: %r" % (nid, sent.get(nid)))
        gid = (ob.get("goal") or {}).get("id") or "everything"
        _need(posted["body"].get("goal") == gid,
              "Ask by link asks for the story's goal %s, not %r" % (gid, posted["body"].get("goal")))
        ctx.close()
        _ok("screen 3: Ask on a story opened by link sends the bundle's config")

        # an Ask whose job verifies nothing stays on screen 3 and says so
        none_bundle = bundles["none"]

        def job_start(route):
            if route.request.method == "POST":
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"job": "nothing-1"}))
            else:
                route.continue_()

        def job_poll(route):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"status": "done", "result": none_bundle}))
        ctx, page = new_page()
        page.route("**/api/v4/jobs/story", job_start)
        page.route("**/api/v4/jobs/nothing-1", job_poll)
        page.goto(base + "/#owner?story=own-12345678&screen=3")
        page.wait_for_selector("#ask-improve", timeout=30000)
        page.click("#ask-improve")
        page.wait_for_function("document.querySelector('#ask-note') && "
                               "document.querySelector('#ask-note').textContent.indexOf('No change passed') >= 0",
                               timeout=20000)
        body = page.locator("#owner-screen").text_content() or ""
        _need("What slows you down" in body and "Loading verified options" not in body,
              "stays on screen 3 with a plain note")
        _need(page.evaluate("location.hash").find("screen=4") < 0, "did not move to screen 4")
        ctx.close()
        holder["own"] = none_bundle
        for n in (4, 5):
            ctx, page = new_page()
            page.goto(base + "/#owner?story=own-12345678&screen=%d" % n)
            page.wait_for_selector("#no-options", timeout=30000)
            t = page.locator("#owner-screen").text_content() or ""
            _need("No change passed the checks" in t and "Loading verified options" not in t
                  and "Choose a verified option first" not in t, "screen %d says plainly nothing passed: %r" % (n, t))
            ctx.close()
        holder["own"] = bundles["own"]
        _ok("screens 3-5: an Ask that verifies nothing says so and the current way stays")

        # budget says cache mode -> Muse is off in this studio
        state["budget"] = {"mode": "cache", "calls": 0, "usd": 0.0, "note": "Muse: off (no MODEL_API_KEY)"}
        ctx, page = new_page()
        page.goto(base + "/#owner?story=C&screen=3")
        page.wait_for_function("document.querySelector('#goal-muse-off') && "
                               "document.querySelector('#goal-muse-off').textContent.length > 0", timeout=15000)
        _need((page.locator("#goal-muse-off").text_content() or "") == MUSE_OFF, "Muse not connected text")
        shot(page, "screen3_muse_off.png")
        state["budget"] = None
        ctx.close()
        _ok("screen 3: goal card says Muse is off in this studio in cache mode")

        # built story where every call failed in cache mode
        holder["C"] = bundles["off"]
        ctx, page = new_page()
        page.goto(base + "/#owner?story=C&screen=3")
        page.wait_for_selector("#goal-card", timeout=30000)
        s3 = page.locator("#owner-screen").text_content() or ""
        _need(MUSE_OFF in s3 and "Muse sent no usable ideas this time" not in s3, "offline funnel text")
        page.wait_for_load_state("networkidle", timeout=15000)
        s3 = page.locator("#owner-screen").text_content() or ""
        _need(s3.count(MUSE_OFF) == 1, "the not-connected notice appears once, not %d times" % s3.count(MUSE_OFF))
        ctx.close()
        _ok("screen 3: failed calls in cache mode read as not connected")

        # ---------------- screens 3-5 on the improved walking story
        holder["C"] = bundles["walk"]
        ctx, page = new_page()
        page.goto(base + "/#owner?story=C&screen=3")
        page.wait_for_selector(".funnel-summary", timeout=30000)
        s3 = page.locator("#owner-screen").text_content() or ""
        _need("Not part of this goal:" in s3, "refused ideas listed apart")
        _need("not part of this goal)" not in s3.lower(), "refused ideas not under could not be built")
        _need("On the day shown" in s3 or "median of the" in s3, "diagnosis states its basis: %s" % s3[:200])
        shot(page, "screen3_improved.png")
        _ok("screen 3: refused ideas apart, diagnosis names its basis")

        page.goto(base + "/#owner?story=C&screen=4")
        page.wait_for_selector("#goal-result", timeout=30000)
        s4 = page.locator("#owner-screen").text_content() or ""
        res = page.locator("#goal-result").text_content() or ""
        _need("Before and after are medians of the 20 test days." in res, "goal block basis line: %s" % res)
        rows = page.locator(".option-row").all_text_contents()
        _need(rows, "option rows shown")
        for row in rows:
            _need("Walked a day:" in row and "→" in row, "row shows the goal metric: %r" % row)
            _need(re.search(r"(.+) \u00B7 \1(?: |$|\u00B7)", row) is None, "title not repeated: %r" % row)
        low4 = s4.lower()
        _need("worth" not in low4 and "payback" not in low4, "screen 4 has no money lines")
        changes = page.locator("#chosen-changes").text_content() or ""
        _need(re.search(r"One-off work: about [0-9.,]+ hours in total", changes) is not None,
              "one total on screen 4: %s" % changes)
        shot(page, "screen4_walking.png")
        _ok("screen 4: goal metric per option, one total, no money")

        page.goto(base + "/#owner?story=C&screen=5")
        page.wait_for_selector("#go-card", timeout=30000)
        s5 = page.locator("#go-card").text_content() or ""
        low5 = s5.lower()
        for bad in ("worth", "payback", "first year", "freed time"):
            _need(bad not in low5, "screen 5 has no %r" % bad)
        total = bundles["walk"]["numbers"]["one_off_h"]["text"]
        move = bundles["walk"]["numbers"].get("one_off_move_h", {}).get("text")
        learn = bundles["walk"]["numbers"].get("one_off_learn_h", {}).get("text")
        _need(s5.count("One-off work:") == 1 and ("about %s hours in total" % total) in s5,
              "screen 5 one total %s: %s" % (total, s5))
        seen = set(re.findall(r"about ([0-9.,]+) hours", s5))
        _need(seen <= {total, move, learn}, "only the total and its parts: %s vs %s" % (seen, (total, move, learn)))
        _need(re.search(r"In two weeks, walked a day: now [0-9.]+ km, expect about [0-9.]+ km", s5) is not None,
              "check line follows the goal: %s" % s5)
        _need("Before and after are medians of the 20 test days." in s5, "basis on screen 5")
        shot(page, "screen5_walking.png")
        _ok("screen 5: no money, one total with parts, goal check line")
        ctx.close()

        # labour keeps its money lines
        holder["C"] = bundles["labour"]
        ctx, page = new_page()
        page.goto(base + "/#owner?story=C&screen=5")
        page.wait_for_selector("#go-card", timeout=30000)
        s5 = page.locator("#go-card").text_content() or ""
        _need("Freed time worth" in s5 and "Payback" in s5, "labour keeps money lines")
        _need("Model check: matches your numbers" in s5 and "_" not in s5.split("Model check:")[1][:40],
              "screen 5 says the model check in words")
        _need(re.search(r"Payback (\d+)-\1 weeks", s5) is None, "no 'N-N weeks' payback")
        _need("Picker-hours per 100 orders shipped".lower() in s5.lower(), "labour check line")
        shot(page, "screen5_labour.png")
        ctx.close()
        _ok("screen 5: labour keeps its money lines")

        # own floor
        holder["C"] = bundles["own"]
        ctx, page = new_page()
        for n in (2, 4, 5):
            page.goto(base + "/#owner?story=C&screen=%d" % n)
            page.wait_for_selector("#owner-screen", timeout=30000)
            page.wait_for_function("document.querySelector('#owner-screen') && "
                                   "document.querySelector('#owner-screen').textContent.trim().length > 30",
                                   timeout=30000)
            page.wait_for_load_state("networkidle", timeout=15000)
            _need(re.search(r"\bSam\b", page.locator("#owner-screen").text_content() or "") is None,
                  "no Sam on screen %d of an own floor" % n)
        ctx.close()
        _ok("owner screens of an own floor never say Sam")
        browser.close()
    _need(not errors, "page errors: %s" % errors)
    _ok("no page errors")


def server_stays_up(base: str) -> None:
    """Page loads succeed while a mock improve job is running (BND3 6)."""
    from playwright.sync_api import sync_playwright
    from opsr.lab.floor_config import preset_config
    cfg = preset_config("B")
    for node in (cfg.get("rules") or {}).values():
        if isinstance(node, dict):
            node["confirmed"] = True
    body = {"config": cfg, "answers": {"period": "march", "capacity": {"kind": "unknown"}},
            "improve": True, "goal": "everything", "intake": {"method": "preset"}}
    req = urllib.request.Request(base + "/api/v4/jobs/story", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    job = json.loads(urllib.request.urlopen(req, timeout=60).read())["job"]
    time.sleep(2)
    failed: list = []
    with sync_playwright() as pw:
        browser = _launch(pw)
        for i in range(2):
            status = json.loads(urllib.request.urlopen(base + "/api/v4/jobs/" + job, timeout=60).read()).get("status")
            _need(status not in ("done", "error"), "the improve job is still running during load %d (%s)" % (i, status))
            page = browser.new_page()
            page.on("requestfailed", lambda r: failed.append((r.url, r.failure)))
            page.goto(base + "/#owner?story=C&screen=2")
            page.wait_for_selector("#owner-screen", timeout=60000)
            page.wait_for_selector(".owner-stepper", timeout=60000)
            _need(page.locator(".owner-stepper").count() == 1, "owner.js hydrated the page during the job")
            page.close()
        browser.close()
    _need(not failed, "no refused page loads while a job runs: %s" % failed[:4])
    status = json.loads(urllib.request.urlopen(base + "/api/v4/jobs/" + job, timeout=60).read()).get("status")
    _ok("server: two Playwright page loads succeeded while the mock improve job was %s" % status)


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        print("playwright is not installed")
        return 1
    bundles = build_bundles()
    try:
        bundle_checks(bundles)
    except AssertionError:
        return 1
    port = _free_port()
    # the improve job posted by server_stays_up may write a story: leave none behind
    stories_dir = STORY_C.parent
    before = {q.name for q in stories_dir.glob("*.json")}
    proc = start_server(port)
    try:
        browser_checks("http://127.0.0.1:%d" % port, bundles)
        server_stays_up("http://127.0.0.1:%d" % port)
    except AssertionError:
        return 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        # the server (and its job thread) is gone now, so nothing writes after this
        for q in stories_dir.glob("*.json"):
            if q.name not in before:
                try:
                    q.unlink()
                except OSError:
                    pass
    print("results truth checks PASS; screenshots in %s" % OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
