"""Goal card and goal result checks (GOAL_C2): static asserts + Edge headless flow on in-memory stories."""
from __future__ import annotations
import copy
import json
import socket
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = Path(tempfile.gettempdir()) / "goal_ui_check"
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"
STORY_C = ROOT / "results" / "v4" / "stories" / "C.json"

GOAL_LABELS = ["Improve the whole process", "Shorter walks", "Fewer labour hours",
               "Faster turnaround", "Lower cost per order", "Same work with fewer people"]
WALK_LEVERS = ["Where items live", "Walking order", "Who works where", "Orders per cart"]
PLAN_OK = {"goal": "walking", "label": "Shorter walks",
           "detail": "how far your people move (movement radius)", "metric_label": "Walked a day",
           "levers": [{"id": "storage", "label": "Where items live"}, {"id": "walk", "label": "Walking order"},
                      {"id": "zones", "label": "Who works where"}, {"id": "cart", "label": "Orders per cart"}],
           "locked": [{"id": "release", "label": "When work is released"},
                      {"id": "pickup", "label": "Truck pickup times"}, {"id": "crew", "label": "Crew size"}],
           "why": "You asked for shorter walks.", "source": "muse"}
GOAL_BLOCK = {
    "id": "walking", "label": "Shorter walks", "detail": "how far your people move (movement radius)",
    "metric": "walking_km", "metric_label": "Walked a day", "unit": "km",
    "levers": PLAN_OK["levers"], "locked": PLAN_OK["locked"],
    "why": "You asked for shorter walks, so Muse may move items, carts, routes and zones only.",
    "source": "muse", "money_applies": False}
GOAL_SUMMARY = {
    "metric_label": "Walked a day", "unit": "km",
    "before": {"median": 85.5, "lo": 56.2, "hi": 95.0}, "after": {"median": 26.3, "lo": 18.8, "hi": 43.9},
    "change_pct": -69, "better_days": 20, "days": 20,
    "guards": [{"label": "Late orders a day", "before": "38", "after": "3", "ok": True},
               {"label": "90% of orders ready within", "before": "266", "after": "169", "ok": True},
               {"label": "Picker-hours a day", "before": "46.2", "after": "48.0", "ok": True}],
    "paid_hours_week": None,
    "claim": "Walked a day: 85.5 -> 26.3 km (−69%), better on 20 of 20 test days; "
             "no worse on late orders or turnaround."}


def _free_port() -> int:
    for port in range(8860, 8940):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            s.close()
            return port
        except OSError:
            continue
    raise RuntimeError("no free port")


def _launch(pw):
    try:
        return pw.chromium.launch(channel="msedge", headless=True)
    except Exception:
        return pw.chromium.launch(headless=True)


def static_checks() -> None:
    js = (OWNER / "owner_results.js").read_text(encoding="utf-8")
    css = (OWNER / "owner_results.css").read_text(encoding="utf-8")
    for text in ("What should Muse improve?", "Read my goal", "It will not change", "Or say it in your own words",
                 "Muse read this as", "Matched by keywords", "Goal reading is not available in this build",
                 "Recommended option:", "No worse:", "Within the allowed margin:", "Worse:",
                 "The goal result was simulated for the recommended option.", "/api/v4/goal/plan"):
        assert text in js, text
    for label in GOAL_LABELS:
        assert label in js, label
    assert ":hover" not in css and "14px" in css
    for path in (OWNER / "owner_results.js", OWNER / "owner_results.css", OWNER / "owner.js"):
        assert "title=" not in path.read_text(encoding="utf-8"), path.name
    print("static checks PASS")


def _story(stage: str, story_id: str, goal: bool) -> dict:
    b = copy.deepcopy(json.loads(STORY_C.read_text(encoding="utf-8")))
    b["stage"] = stage
    b["story_id"] = story_id
    if goal:
        b["goal"] = copy.deepcopy(GOAL_BLOCK)
        b["goal_summary"] = copy.deepcopy(GOAL_SUMMARY)
    return b


def browser_checks() -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    from opsr.studio.server import StudioHandler
    port = _free_port()
    base = "http://127.0.0.1:%d" % port
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    OUT.mkdir(parents=True, exist_ok=True)
    errors: list = []
    cur_json = json.dumps(_story("current", "C", False))
    walk_json = json.dumps(_story("improved", "C-walking", True))
    try:
        with sync_playwright() as pw:
            browser = _launch(pw)

            def new_page(ctx):
                page = ctx.new_page()
                page.on("console", lambda m: errors.append(m.text)
                        if m.type == "error" and not m.text.startswith("Failed to load resource") else None)
                page.on("pageerror", lambda e: errors.append(str(e)))
                return page

            # ---- screen 3: goal card on C served as "current"
            ctx = browser.new_context(viewport={"width": 1280, "height": 1500})
            jobs: list = []
            plan = {"mode": 404}
            ctx.route("**/api/v4/stories/C", lambda r: r.fulfill(
                status=200, content_type="application/json", body=cur_json))
            ctx.route("**/api/v4/jobs/story", lambda r: (
                jobs.append(r.request.post_data_json),
                r.fulfill(status=503, content_type="application/json", body='{"error": "not built yet"}')))

            def plan_route(r):
                if plan["mode"] == 404:
                    r.fulfill(status=404, content_type="application/json", body='{"error": "no route"}')
                else:
                    r.fulfill(status=200, content_type="application/json", body=json.dumps(plan["body"]))
            ctx.route("**/api/v4/goal/plan", plan_route)
            page = new_page(ctx)
            page.goto(base + "/#owner?story=C&screen=3")
            page.wait_for_selector("#goal-card", timeout=20000)
            card = page.locator("#goal-card")
            assert page.locator("#ask-improve").count() == 1
            # the goal card, then the Rounds choice, then the button's controls
            assert page.evaluate("document.querySelector('#goal-card').nextElementSibling.id === 'rounds-card'")
            assert page.evaluate("document.querySelector('#rounds-card').nextElementSibling"
                                 ".querySelector('#ask-improve') !== null")
            assert page.locator(".goal-radio").count() == 6
            text = card.text_content() or ""
            for label in GOAL_LABELS:
                assert label in text, label
            # default: whole process, six chips on, cannot be switched off
            # E31: a plain list of six, no buttons that do nothing
            assert page.locator(".goal-chip").count() == 0
            assert page.locator(".goal-lever-list li").count() == 6
            assert "This goal lets Muse change all six" in (page.locator(".goal-fixed").text_content() or "")
            assert "It will not change: Crew size" in (page.locator(".goal-locked").text_content() or "")
            page.click("#ask-improve")
            page.wait_for_function("document.querySelector('#ask-improve') && !document.querySelector('#ask-improve').disabled")
            assert jobs and jobs[-1]["goal"] == "everything" and "levers" not in jobs[-1], jobs[-1]
            assert jobs[-1]["improve"] is True
            print("whole process card + job args PASS")

            # shorter walks: four chips, locked text, toggling
            page.get_by_label("Shorter walks", exact=False).first.check()
            chips = [c.strip(" ✓") for c in page.locator(".goal-chip").all_text_contents()]
            assert chips == WALK_LEVERS, chips
            assert page.locator(".goal-chip.goal-on").count() == 4
            assert page.locator(".goal-chip[disabled]").count() == 0
            assert "It will not change: When work is released" in (page.locator(".goal-locked").text_content() or "")
            page.locator(".goal-chip").nth(3).click()          # Orders per cart off
            page.locator(".goal-chip").nth(1).click()          # Walking order off
            assert page.locator(".goal-chip.goal-on").count() == 2
            page.screenshot(path=str(OUT / "s3_card_walking.png"), full_page=True)
            page.click("#ask-improve")
            page.wait_for_function("document.querySelector('#ask-improve') && !document.querySelector('#ask-improve').disabled")
            sent = jobs[-1]
            assert sent["goal"] == "walking" and sent["levers"] == ["storage", "zones"], sent
            assert sent["source"] == "chosen" and sent.get("why") in (None, ""), sent
            # last chip that is on cannot be turned off
            page.locator(".goal-chip").nth(0).click()          # Where items live off
            assert page.locator(".goal-chip.goal-on").count() == 1
            assert page.locator(".goal-chip.goal-on[disabled]").count() == 0
            page.locator(".goal-chip.goal-on").click()
            assert page.locator(".goal-chip.goal-on").count() == 1
            assert "at least one" in (page.locator("#goal-note").text_content() or "")
            print("walking chips + job args PASS")

            # state survives a re-render of screen 3
            page.goto(base + "/#owner?story=C&screen=2")
            page.wait_for_timeout(500)
            page.locator(".owner-step[data-screen='3']").click()
            page.wait_for_selector("#goal-card")
            assert page.get_by_label("Shorter walks", exact=False).first.is_checked()
            print("module-level state PASS")

            # planner 404: fallback message, radios still work
            page.fill("#goal-text", "")
            assert page.locator("#goal-read").is_disabled()
            page.fill("#goal-text", "I want my people to walk less")
            assert page.locator("#goal-read").is_enabled()
            assert page.locator("#goal-text").get_attribute("maxlength") == "600"
            page.click("#goal-read")
            page.wait_for_function("document.querySelector('#goal-note').textContent.indexOf('not available') >= 0")
            assert (page.locator("#goal-note").text_content() or "").strip() == \
                "Goal reading is not available in this build; pick a goal from the list"
            page.get_by_label("Faster turnaround", exact=False).first.check()
            assert page.get_by_label("Faster turnaround", exact=False).first.is_checked()
            assert page.locator(".goal-chip").count() == 5
            print("planner fallback PASS")

            # planner 200
            plan["mode"] = 200
            plan["body"] = PLAN_OK
            page.click("#goal-read")
            page.wait_for_function("document.querySelector('#goal-note').textContent.indexOf('Muse read this as') >= 0")
            note = (page.locator("#goal-note").text_content() or "").strip()
            assert note == "Muse read this as: Shorter walks. Why: You asked for shorter walks.", note
            assert page.get_by_label("Shorter walks", exact=False).first.is_checked()
            assert page.locator(".goal-chip.goal-on").count() == 4
            page.locator(".goal-chip").nth(2).click()
            assert page.locator(".goal-chip.goal-on").count() == 3
            page.screenshot(path=str(OUT / "s3_card_read.png"), full_page=True)
            page.locator(".goal-chip").nth(2).click()
            page.click("#ask-improve")
            page.wait_for_function("document.querySelector('#ask-improve') && !document.querySelector('#ask-improve').disabled")
            sent = jobs[-1]
            assert sent["goal"] == "walking" and sent["source"] == "muse", sent
            assert sent["why"] == "You asked for shorter walks." and len(sent["levers"]) == 4, sent
            # keywords source
            plan["body"] = dict(PLAN_OK, source="keywords", why="")
            page.click("#goal-read")
            page.wait_for_function("document.querySelector('#goal-note').textContent.indexOf('Matched by keywords') >= 0")
            assert (page.locator("#goal-note").text_content() or "").strip() == \
                "Matched by keywords (Muse was not reached): Shorter walks."
            print("planner reply PASS")
            ctx.close()

            # ---- screens 4 and 5 on C-walking
            def walk_ctx():
                c = browser.new_context(viewport={"width": 1280, "height": 1400})
                c.route("**/api/v4/stories/C-walking", lambda r: r.fulfill(
                    status=200, content_type="application/json", body=walk_json))
                return c
            ctx = walk_ctx()
            page = new_page(ctx)
            page.goto(base + "/#owner?story=C-walking&screen=4")
            page.wait_for_selector("#goal-result", timeout=20000)
            res = page.locator("#goal-result").text_content() or ""
            assert "Recommended option:" in res and GOAL_SUMMARY["claim"] in res, res
            assert page.locator(".guard-ok").count() == 2 and page.locator(".guard-margin").count() == 1
            assert "No worse: Late orders a day 38" in res and "Within the allowed margin: Picker-hours a day" in res
            page.screenshot(path=str(OUT / "s4_goal.png"), full_page=True)
            rec = page.locator(".option-radio:checked").get_attribute("value")
            other = "r1i1" if rec != "r1i1" else "r1i2"
            page.locator(".option-radio[value='%s']" % other).check()
            page.wait_for_timeout(300)
            page.locator(".owner-step[data-screen='5']").click()
            page.wait_for_selector("#go-card")
            card5 = page.locator("#go-card").text_content() or ""
            assert "The goal result was simulated for the recommended option." in card5
            assert "No worse:" not in card5 and page.locator("#go-card #goal-result").count() == 0
            ctx.close()
            ctx = walk_ctx()
            page = new_page(ctx)
            page.goto(base + "/#owner?story=C-walking&screen=5")
            page.wait_for_selector("#go-card", timeout=20000)
            assert page.locator("#go-card #goal-result").count() == 1
            card5 = page.locator("#go-card").text_content() or ""
            assert "Recommended option:" in card5 and "No worse:" in card5 and GOAL_SUMMARY["claim"] in card5
            page.screenshot(path=str(OUT / "s5_goal.png"), full_page=True)
            print("screens 4 and 5 PASS (recommended %s)" % rec)
            ctx.close()
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
    print("browser checks PASS; screenshots in %s" % OUT)
    return True


def main() -> None:
    static_checks()
    try:
        ran = browser_checks()
    except Exception as exc:
        print("browser flow failed: %r" % exc)
        raise SystemExit(1)
    if not ran:
        print("browser unavailable: static checks only")


if __name__ == "__main__":
    main()
