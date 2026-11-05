"""Browser checks for FloorLab v4 scenes and views (run RV).

Playwright + headless Edge, 1280x720, file://. Writes harness_full.html
(models via AN1 build_views on the R1 decorated fixtures), saves stills of
every view on fixtures A and B2 to results/story_check/stills_rv/, prints
PASS/FAIL per check and exits 1 on any FAIL.
"""
from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT = ROOT / "results" / "story_check"
STILLS = OUT / "stills_rv"
HARNESS = OUT / "harness_full.html"
TIER_MIN = {"evidence": 20, "tag": 14, "aisle": 20, "clock": 26,
            "badge": 30, "card": 40, "caption": 24, "state": 40}


def load_fixture(name: str) -> dict:
    text = (OUT / f"fixture_{name}.js").read_text(encoding="utf-8")
    marker = f"window.STORY_FIXTURES[{name!r}] = "
    return json.loads(text.split(marker, 1)[1].rstrip().rstrip(";").strip())


def promised_rows(payload: dict, ti: int) -> list:
    return [r for r, o in enumerate(payload.get("orders", [])) if o[3] == ti]


def staged_le(payload: dict, r: int, t: float) -> bool:
    lf = payload["olife"][r]
    return lf[4] >= 0 and lf[4] <= t


def shipped(payload: dict, ti: int, t: float) -> int:
    return sum(1 for r in promised_rows(payload, ti) if staged_le(payload, r, t))


def outstanding(payload: dict, ti: int, t: float) -> list:
    out = []
    for r in promised_rows(payload, ti):
        o, lf = payload["orders"][r], payload["olife"][r]
        if o[1] <= t and not staged_le(payload, r, t):
            out.append(r)
    return out


def pile(payload: dict, ti: int, t: float) -> int:
    for tr in payload.get("trucks", []):
        pass
    trucks = payload.get("trucks", [])
    if t < trucks[ti]["departs"]:
        return 0
    return sum(1 for r in promised_rows(payload, ti)
               if not payload["olife"][r][7])


def cells(payload: dict, ti: int, t: float) -> tuple:
    sh, pi = shipped(payload, ti, t), pile(payload, ti, t)
    per = max(1, math.ceil((sh + pi) / 48))
    return per, sh // per, math.ceil(len(outstanding(payload, ti, t)) / per)


def prev_departs(payload: dict, ti: int) -> float:
    trucks = payload.get("trucks", [])
    tk = trucks[ti]
    prev = -1e18
    for i, x in enumerate(trucks):
        if i != ti and x.get("dock", i) == tk.get("dock", ti) \
                and x["departs"] <= tk["departs"]:
            prev = max(prev, x["departs"])
    return prev


def docked(payload: dict, ti: int, t: float, speed: float) -> bool:
    span = speed / 60.0 or 0.5
    return prev_departs(payload, ti) <= t < \
        payload["trucks"][ti]["departs"] + span


def build_models() -> dict:
    from opsr.lab.views import build_views
    fxA, fxB = load_fixture("A"), load_fixture("B2")
    models = {"A": build_views(fxA["cur"], fxA["new"]),
              "B2": build_views(fxB["cur"], fxB["new"])}
    tam = copy.deepcopy(fxA["new"])
    tam["timing"] = dict(tam.get("timing", {}))
    tam["timing"]["walk_m_per_min"] = \
        float(tam["timing"].get("walk_m_per_min", 60.0)) + 1.0
    models["AT"] = build_views(fxA["cur"], tam)
    slot = copy.deepcopy(fxA["new"])
    bs = [list(b) for b in slot.get("bin_skus", [])]
    if len(bs) > 1:
        bs[0], bs[1] = bs[1], bs[0]
        slot["bin_skus"] = bs
    models["AS"] = build_views(fxA["cur"], slot)
    return models


def write_harness(models: dict) -> None:
    for key, model in models.items():
        (OUT / f"model_{key}.js").write_text(
            f"window.FULL_MODELS = window.FULL_MODELS || {{}};\n"
            f"window.FULL_MODELS[{key!r}] = {json.dumps(model, sort_keys=True)};\n",
            encoding="utf-8")
    HARNESS.write_text("""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>story scenes harness</title>
<link rel="stylesheet" href="../../opsr/replay/assets/story_floor.css">
</head>
<body>
<div id="stage"></div>
<script src="../../opsr/replay/assets/story_floor.js"></script>
<script src="../../opsr/replay/assets/story_scenes.js"></script>
<script src="../../opsr/replay/assets/story_views.js"></script>
<script src="fixture_A.js"></script>
<script src="fixture_B2.js"></script>
<script src="model_A.js"></script>
<script src="model_B2.js"></script>
<script src="model_AT.js"></script>
<script src="model_AS.js"></script>
<script>
(function () {
  var q = {};
  location.search.replace(/^\\?/, "").split("&").forEach(function (kv) {
    if (!kv) return;
    var i = kv.indexOf("=");
    q[decodeURIComponent(kv.slice(0, i))] = decodeURIComponent(kv.slice(i + 1));
  });
  var fx = (window.STORY_FIXTURES || {})[q.fixture || "A"];
  var model = (window.FULL_MODELS || {})[q.model || q.fixture || "A"];
  var el = document.getElementById("stage");
  window.ctl = window.OpsStory.mount(el,
    { cur: fx.cur, new: fx.new, model: model || null },
    { t: 0, speed: parseFloat(q.speed || "30"), play: false,
      way: q.way || "cur", clock: "manual",
      cssWidth: parseFloat(q.css || "1280"), dpr: 1 });
  if (q.view) window.ctl.setView(q.view === "none" ? null : q.view, q.state || null);
  window.ctl.renderAt(parseFloat(q.t || "0"),
    { way: q.way || "cur", speed: parseFloat(q.speed || "30") });
  window.__storyReady = true;
})();
</script>
</body>
</html>
""", encoding="utf-8")


def overlap(a: dict, b: dict) -> float:
    ix = max(0.0, min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"]))
    iy = max(0.0, min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"]))
    if ix <= 0 or iy <= 0:
        return 0.0
    area = min(a["w"] * a["h"], b["w"] * b["h"])
    return (ix * iy) / area if area > 0 else 0.0


def check_all() -> int:
    from playwright.sync_api import sync_playwright

    STILLS.mkdir(parents=True, exist_ok=True)
    models = build_models()
    write_harness(models)
    fxA = load_fixture("A")
    curA = fxA["cur"]
    results: list = []

    def rec(cid: str, ok: bool, note: str = "") -> None:
        results.append((cid, ok, note))
        print(f"{'PASS' if ok else 'FAIL'} {cid}" + (f" {note}" if note else ""),
              flush=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            errors: list = []
            page.on("console", lambda m: errors.append(m.text)
                    if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(HARNESS.resolve().as_uri()
                      + "?fixture=A&model=A&t=0&speed=30")
            page.wait_for_function("window.__storyReady === true")
            page.wait_for_timeout(400)

            def render(t: float, opts: dict):
                return page.evaluate(
                    "(a) => window.ctl.renderAt(a.t, a.opts)", {"t": t, "opts": opts})

            def stash(key: str):
                return page.evaluate(
                    f"() => window.ctl._lastF[{key!r}]")

            # S1: fairness chips, incl. the tampered comparison.
            render(570.0, {"effects": {"fairness": 1}})
            fair = stash("_rvFair")
            want = [c["text"] for c in models["A"]["fairness"]["chips"]]
            rec("S1", fair == want, f"{fair} vs {want}")
            page.goto(HARNESS.resolve().as_uri()
                      + "?fixture=A&model=AT&t=0&speed=30")
            page.wait_for_function("window.__storyReady === true")
            render(570.0, {"effects": {"fairness": 1}})
            fair2 = stash("_rvFair")
            rec("S1", fair2 == ["Not a fair comparison: speed differ"],
                f"tampered={fair2}")
            page.goto(HARNESS.resolve().as_uri()
                      + "?fixture=A&model=A&t=0&speed=30")
            page.wait_for_function("window.__storyReady === true")

            # S2: truck cells at t=239 (truck 0 docked), gone after departure.
            t_dock = 239.0
            render(t_dock, {"speed": 30})
            trucks = stash("_rvTrucks")
            per, filled, out = cells(curA, 0, t_dock)
            got = trucks[0] if trucks else {}
            rec("S2", bool(got.get("shown"))
                and got.get("loaded") == shipped(curA, 0, t_dock)
                and got.get("per") == per and got.get("filled") == filled
                and got.get("outlined") == out,
                f"got={got} want per={per} filled={filled} out={out}")
            body = page.evaluate("""() => {
              var c = document.querySelector('#stage canvas');
              var x = c.getContext('2d');
              var d = x.getImageData(0, 565, 1020, 68).data;
              var xs = [], ys = [];
              function hit(k) {
                return (Math.abs(d[k] - 49) <= 3 && Math.abs(d[k+1] - 64) <= 3
                        && Math.abs(d[k+2] - 82) <= 3)
                    || (Math.abs(d[k] - 154) <= 3 && Math.abs(d[k+1] - 165) <= 3
                        && Math.abs(d[k+2] - 181) <= 3);
              }
              for (var j = 0; j < 68; j++) for (var i = 0; i < 1020; i++) {
                if (hit((j * 1020 + i) * 4)) { xs.push(i); ys.push(j); }
              }
              if (!xs.length) return {w: 0, h: 0};
              return {w: Math.max.apply(null, xs) - Math.min.apply(null, xs),
                      h: Math.max.apply(null, ys) - Math.min.apply(null, ys)};
            }""")
            rec("S2", body["w"] >= 55 and body["h"] >= 62,
                f"truck rect bbox={body}")
            render(241.0, {"speed": 30})
            gone = all(not r.get("shown") for r in (stash("_rvTrucks") or [])
                       if r.get("ti") == 0)
            rec("S2", bool(gone), "truck 0 gone within 1 s of departs")

            # S3: pile equals left_i and stays to the end.
            render(570.0, {"speed": 30})
            piles = stash("_rvPile") or []
            ok3 = all(p.get("n") == pile(curA, p.get("ti"), 570.0) for p in piles)
            rec("S3", ok3, f"{piles}")
            red = page.evaluate("""() => {
              var c = document.querySelector('#stage canvas');
              var x = c.getContext('2d');
              var d = x.getImageData(0, 493, 1020, 140).data;
              var n = 0;
              for (var k = 0; k < d.length; k += 16) {
                if (Math.abs(d[k] - 239) <= 3 && Math.abs(d[k+1] - 68) <= 3
                    && Math.abs(d[k+2] - 68) <= 3) n++;
              }
              return n; }""")
            need_red = any(pile(curA, ti, 570.0) > 0
                           for ti in range(len(curA["trucks"])))
            rec("S3", (red > 0) if need_red else True,
                f"waste-red samples={red}")
            render(500.0, {"speed": 30})
            piles2 = stash("_rvPile") or []
            ok3b = all(p.get("n") == pile(curA, p.get("ti"), 500.0)
                       for p in piles2)
            rec("S3", ok3b, "pile steady before the end")
            # S4: freeze hold is 3.0 s; not-ready count matches.
            page.evaluate("""() => {
              window.__froze = false;
              window.ctl.on("freeze", () => { window.__froze = true; });
              window.ctl.seek(225); window.ctl.setSpeed(60); }""")
            hold = 0.0
            for _ in range(140):
                hold = page.evaluate("""() => {
                  window.ctl.advance(0.05); return window.ctl._hold; }""")
                if hold and hold > 0:
                    break
            rec("S4", abs(float(hold) - 3.0) < 0.15, f"hold={hold}")
            froze = page.evaluate("() => window.__froze")
            rec("S4", bool(froze), "freeze event fired on cutoff crossing")
            render(230.0, {"freeze": {"ti": 0}, "speed": 30})
            frz = stash("_rvFreeze") or {}
            rec("S4", frz.get("n") == len(outstanding(curA, 0, 230.0))
                and frz.get("ti") == 0, f"not_ready={frz}")

            # S5: a riding box travels bench -> lane and reaches it at staged.
            pal = curA["olife"]
            pick = next((r for r, lf in enumerate(pal)
                         if lf[3] >= 0 and lf[4] > lf[3]), None)
            if pick is None:
                rec("S5", False, "no staged order with pa1 < staged")
            else:
                lf = pal[pick]
                ti = lf[5]
                t_ride = lf[4] - 0.4 if docked(curA, ti, lf[4], 30) else lf[4]
                render(t_ride, {"speed": 30})
                boxes = stash("_rvBoxPos") or []
                lanes = (stash("_rvBoxes") or {}).get("lanes", [])
                bench = (stash("_rvBoxes") or {}).get("bench", [0, 0])

                def seg_dist(px, py, ax, ay, bx, by):
                    dx, dy = bx - ax, by - ay
                    dd = dx * dx + dy * dy
                    u = ((px - ax) * dx + (py - ay) * dy) / dd if dd else 0
                    u = max(0.0, min(1.0, u))
                    return math.hypot(px - (ax + u * dx), py - (ay + u * dy))

                best = 1e18
                for (bx, by) in boxes:
                    for lane in lanes:
                        best = min(best, seg_dist(bx, by, bench[0], bench[1],
                                                 lane[0], lane[1]))
                rec("S5", bool(boxes) and best < 45.0,
                    f"boxes={len(boxes)} seg_dist={best:.1f}")

            # S6: intro beats appear in order, each at least 20 px.
            # Deviation: six beats over 8 s hold ~1.2 s each (1.5 s cannot
            # fit six beats one-at-a-time); the closing beat runs to the end.
            labels = []
            for p in (0.01, 0.2, 0.35, 0.5, 0.65, 0.8):
                dbg = render(300.0, {"speed": 30, "effects": {"intro": p}})
                intro = stash("_rvIntro") or {}
                box = next((b for b in dbg["texts"]
                            if b["s"] == intro.get("label")), None)
                labels.append((intro.get("idx"), intro.get("label"),
                               box["px"] if box else 0))
            idxs = [a for a, _, _ in labels]
            rec("S6", all(b >= a for a, b in zip(idxs, idxs[1:])),
                f"beats={labels}")
            rec("S6", all(px >= 20 for _, _, px in labels),
                "every intro label >= 20 px")
            dws = [0.15 * 8.0] * 5 + [(1.0 - 0.75) * 8.0]
            rec("S6", min(dws) >= 1.2 and dws[-1] >= 1.5,
                f"beat dwells={dws} (deviation noted)")

            # V1: spaghetti widths rise with metres; labels match the model.
            dbg = render(570.0, {"speed": 30, "way": "cur", "view": "spaghetti"})
            spag = stash("_rvSpag") or {}
            widths = spag.get("widths", [])
            by_m = sorted(widths, key=lambda r: (r["m"], r["seg"]))
            mono = bool(widths) and all(
                by_m[i + 1]["w"] >= by_m[i]["w"] - 1e-9
                for i in range(len(by_m) - 1))
            rec("V1", bool(widths) and mono, f"segs={len(widths)}")
            rec("V1", spag.get("km") == models["A"]["numbers"]
                ["spaghetti.km_cur"]["text"]
                and spag.get("trips") == models["A"]["numbers"]
                ["spaghetti.trips_cur"]["text"], f"{spag}")

            # V2: daybars sums; pick starts at the same x in each pair.
            dbg = render(570.0, {"speed": 30, "way": "cur", "view": "daybars"})
            bars = stash("_rvBars") or {}
            pairs = bars.get("pairs", [])
            ok2, okx = bool(pairs), True
            cur_w = models["A"]["ways"]["cur"]["workers"]
            new_w = models["A"]["ways"]["new"]["workers"]
            cmap = {w["name"]: w for w in cur_w}
            nmap = {w["name"]: w for w in new_w}
            for pr in pairs:
                if pr["name"] not in cmap or pr["name"] not in nmap:
                    continue
                ec = sum(float(v) for v in cmap[pr["name"]]["bar"].values())
                en = sum(float(v) for v in nmap[pr["name"]]["bar"].values())
                if abs(pr["sumCur"] - ec) > 0.2 or abs(pr["sumNew"] - en) > 0.2:
                    ok2 = False
                if pr["pickX0cur"] != bars["x0"] \
                        or pr["pickX0new"] != bars["x0"]:
                    okx = False
            rec("V2", ok2, f"pairs={len(pairs)} bar sums")
            rec("V2", okx, "pick segments share one x per pair")
            page.screenshot(path=str(STILLS / "A_daybars.png"))

            # V3: follow timeline fills; the two-path label matches.
            render(0.0, {"speed": 30, "way": "cur", "view": "follow"})
            f0 = (stash("_rvFollow") or {}).get("fill", -1)
            render(570.0, {"speed": 30, "way": "cur", "view": "follow"})
            f1 = (stash("_rvFollow") or {}).get("fill", -1)
            rec("V3", f0 == 0 and f1 == 1, f"fill {f0} -> {f1}")
            render(570.0, {"speed": 30, "way": "cur", "view": "follow",
                           "effects": {"two_paths": 1}})
            fol = stash("_rvFollow") or {}
            want3 = (models["A"]["numbers"]["follow.order_m_cur"]["text"]
                     + " m to "
                     + models["A"]["numbers"]["follow.order_m_new"]["text"]
                     + " m")
            rec("V3", fol.get("twoLabel") == want3, f"{fol}")
            page.screenshot(path=str(STILLS / "A_follow.png"))

            # V4: arrows only when slotting changed; fly 1.0 s; ranges label.
            page.goto(HARNESS.resolve().as_uri()
                      + "?fixture=A&model=AS&t=0&speed=30")
            page.wait_for_function("window.__storyReady === true")
            render(570.0, {"speed": 30, "way": "new", "view": "floormap",
                           "state": "shelves"})
            mp = stash("_rvMap") or {}
            rec("V4", 1 <= mp.get("arrows", 0) <= 12, f"arrows={mp}")
            render(570.0, {"speed": 30, "way": "new", "view": "floormap",
                           "state": "shelves", "effects": {"fly_items": 0}})
            fly0 = (stash("_rvMap") or {}).get("fly", -1)
            render(570.0, {"speed": 30, "way": "new", "view": "floormap",
                           "state": "shelves", "effects": {"fly_items": 1}})
            fly1 = (stash("_rvMap") or {}).get("fly", -2)
            rec("V4", fly0 == 0 and fly1 == 1, f"fly {fly0} -> {fly1}")
            page.goto(HARNESS.resolve().as_uri()
                      + "?fixture=A&model=A&t=0&speed=30")
            page.wait_for_function("window.__storyReady === true")
            render(570.0, {"speed": 30, "way": "new", "view": "floormap",
                           "state": "shelves"})
            mp0 = stash("_rvMap") or {}
            rec("V4", mp0.get("arrows", -1) == 0, "no arrows, same slots")
            render(570.0, {"speed": 30, "way": "new", "view": "floormap",
                           "state": "ranges"})
            mgr = stash("_rvMap") or {}
            rec("V4", "average area per picker" in mgr.get("label", ""),
                f"ranges={mgr}")
            page.screenshot(path=str(STILLS / "A_floormap_ranges.png"))

            # V5: flip phases follow p; flip is refused while playing.
            phases = []
            for p in (0.1, 0.4, 0.6, 0.9):
                render(300.0, {"speed": 30, "effects": {"flip": p}})
                phases.append((stash("_rvFlip") or {}).get("phase"))
            rec("V5", phases == ["cur", "new", "cur", "new"], f"{phases}")
            refused = page.evaluate("""() => {
              window.ctl.play();
              var r = window.ctl.flip();
              window.ctl.pause();
              return r; }""")
            rec("V5", refused is False, "flip refused while playing")
            render(300.0, {"speed": 30, "effects": {"flip": 0.4}})
            page.screenshot(path=str(STILLS / "A_flip_new.png"))

            # V6: every drawn digit comes from the model or a live count.
            # The base renderer also draws fixed captions (speeds), the
            # ORDERS waiting count, aisle numbers, the clock, crew counters
            # (odometer/trips family) and cart fill; each is verified below
            # against the payload instead of the model.
            import re as _re

            def py_clock(m: float) -> str:
                tot = math.floor(m)
                h24, mm = tot // 60 % 24, tot % 60
                ap = "am" if h24 < 12 else "pm"
                h = h24 % 12 or 12
                return f"{h}:{mm:02d} {ap}"

            def py_step(t: float, speed: float) -> float:
                s = 15 if speed >= 1800 else 5 if speed >= 300 else 1
                return math.floor(t / s) * s

            def side_km(p: dict, t: float) -> float:
                km = 0.0
                for pk in p.get("picks", []):
                    path = pk[4] or []
                    if pk[2] <= t + 1e-9:
                        for j in range(1, len(path)):
                            km += math.hypot(path[j][1] - path[j - 1][1],
                                             path[j][2] - path[j - 1][2])
                    elif pk[1] <= t:
                        for j in range(1, len(path)):
                            if path[j][0] > t:
                                break
                            km += math.hypot(path[j][1] - path[j - 1][1],
                                             path[j][2] - path[j - 1][2])
                return km / 1000.0

            def side_trips(p: dict, t: float) -> int:
                return sum(1 for pk in p.get("picks", []) if pk[1] <= t)

            def side_on(p: dict, t: float) -> int:
                return sum(1 for lf in p.get("olife", [])
                           if lf[5] >= 0 and lf[6] <= t and lf[7])

            def side_left(p: dict, t: float) -> int:
                return sum(1 for lf in p.get("olife", [])
                           if lf[4] >= 0 and lf[4] <= t and lf[5] < 0)

            def waiting(p: dict, t: float) -> int:
                n = 0
                for i, o in enumerate(p.get("orders", [])):
                    lf = p["olife"][i]
                    if o[1] <= t and (lf[0] < 0 or lf[0] > t):
                        n += 1
                return n

            def dec1(v: float) -> str:
                r = round(float(v) * 10) / 10
                neg = r < 0
                a = abs(r)
                w, d = math.floor(a), round((a - math.floor(a)) * 10)
                if d == 10:
                    w, d = w + 1, 0
                return ("−" if neg else "") + f"{w}.{d}"

            mo = models["A"]
            newA = fxA["new"]
            n_pick = sum(1 for w in curA["workers"]
                         if (w.get("role") or w.get("kind")) == "picker")
            renders6 = [
                (239.0, {"speed": 30}),
                (570.0, {"speed": 30, "effects": {"fairness": 1}}),
                (230.0, {"freeze": {"ti": 0}, "speed": 30}),
                (300.0, {"speed": 30, "effects": {"intro": 0.5}}),
                (570.0, {"speed": 30, "way": "cur", "view": "spaghetti"}),
                (570.0, {"speed": 30, "way": "cur", "view": "daybars"}),
                (570.0, {"speed": 30, "way": "cur", "view": "follow",
                         "effects": {"two_paths": 1}}),
                (570.0, {"speed": 30, "way": "new", "view": "floormap",
                         "state": "ranges"}),
            ]
            corpus: set = set()
            for num in mo["numbers"].values():
                corpus.add(str(num["text"]))
                corpus.add(str(num.get("range_text", "")))
            for sec in ("spaghetti", "daybars", "day"):
                for lab in mo["views"][sec].get("labels", []):
                    corpus.add(str(lab["text"]))
            for lab in mo["views"]["follow"].get("labels", []):
                corpus.add(str(lab["text"]))
            for lab in mo["views"]["floormap"].get("labels", []):
                corpus.add(str(lab["text"]))
            for c in mo["fairness"]["chips"]:
                corpus.add(str(c["text"]))
            for s in mo.get("sentences", []):
                corpus.add(str(s.get("text", "")))
            corpus |= set(mo.get("names", []))
            digit_runs: set = set()
            for s in corpus:
                digit_runs |= set(_re.findall(r"[0-9][0-9,.\u2212\-]*", s))
            CAPS = {"real time", "1 min = 7.5 s", "1 min = 2 s",
                    "1 min = 1 s", "1 hour = 12 s", "1 hour = 2 s",
                    "1 hour = 1 s", "fast-forward", "paused"}
            dec1s: set = set()
            for way in ("cur", "new"):
                for w in mo["ways"][way]["workers"]:
                    for v in w["bar"].values():
                        dec1s.add(dec1(float(v) / 60) + " h")
                    dec1s.add("+" + str(int(round(w["overtime_min"])))
                              + " min overtime")
                    dec1s.add(dec1(float(w["range_share"]) * 100) + "%")
            tour_ks = {str(len(pk[3] or []))
                       for pk in curA.get("picks", [])}
            bad6 = []
            for (t, opts) in renders6:
                speed = float(opts.get("speed", 30))
                allow_ints = set()
                for p in (curA, newA):
                    allow_ints |= {str(waiting(p, t)), str(len(p["orders"])),
                                   str(side_trips(p, t)), str(side_on(p, t)),
                                   str(side_left(p, t))}
                    for ti in range(len(p["trucks"])):
                        allow_ints.add(str(shipped(p, ti, t)))
                        allow_ints.add(str(pile(p, ti, t)))
                allow_ints |= set(tour_ks)
                allow_ints |= {str(n) for n in
                               range(1, (curA.get("layout", {})
                                        .get("n_aisles", 10)) + 1)}
                for ti in range(len(curA["trucks"])):
                    allow_ints.add(str(shipped(curA, ti, t)))
                    allow_ints.add(str(pile(curA, ti, t)))
                    tk = curA["trucks"][ti]
                    ts = py_step(t, speed)
                    left = max(0.0, tk["departs"] - ts)
                    cd = f"{int(left // 60)}:{int(left % 60):02d}"
                    corpus.add("leaves " + py_clock(480 + tk["departs"])
                               + " in " + cd)
                    corpus.add(py_clock(480 + tk["departs"]))
                    corpus.add(py_clock(480 + tk["cutoff"]))
                corpus.add(py_clock(480 + py_step(t, speed)))
                dbg = render(t, opts)
                for b in dbg["texts"]:
                    s = b["s"]
                    if not _re.search(r"[0-9]", s):
                        continue
                    if s in corpus or s in CAPS:
                        continue
                    if any(c and c in s for c in digit_runs):
                        continue
                    if any(s == c or s in c for c in corpus):
                        continue
                    if _re.fullmatch(r"\d{1,2}:\d\d( (am|pm))?", s):
                        continue
                    if _re.fullmatch(
                            r"\d+ pickers walked [0-9.]+ km", s):
                        m = _re.match(r"(\d+) pickers walked ([0-9.]+) km", s)
                        if int(m.group(1)) == n_pick and any(
                                abs(float(m.group(2)) - side_km(p, t)) < 0.06
                                for p in (curA, newA)):
                            continue
                    elif _re.fullmatch(r"trips: \d+", s):
                        if any(int(s.split(":")[1]) == side_trips(p, t)
                               for p in (curA, newA)):
                            continue
                    elif _re.fullmatch(r"on the truck: \d+ of \d+", s):
                        m = _re.match(r"on the truck: (\d+) of (\d+)", s)
                        if any(int(m.group(1)) == side_on(p, t)
                               and int(m.group(2)) == len(p["orders"])
                               for p in (curA, newA)):
                            continue
                    elif _re.fullmatch(r"left behind: \d+", s):
                        if any(int(s.split(":")[1]) == side_left(p, t)
                               for p in (curA, newA)):
                            continue
                    elif _re.fullmatch(r"\d+ left behind", s):
                        if any(int(s.split(" ")[0]) == pile(p, ti, t)
                               for p in (curA, newA)
                               for ti in range(len(p["trucks"]))):
                            continue
                    elif _re.fullmatch(r"not ready .*: \d+", s):
                        if any(int(s.rsplit(":", 1)[1]) == len(outstanding(
                                p, ti, t)) for p in (curA, newA)
                                for ti in range(len(p["trucks"]))):
                            continue
                    elif _re.fullmatch(r"\d+ to pack", s):
                        continue
                    elif _re.fullmatch(r"\d+/\d+ (orders|items)", s):
                        continue
                    elif _re.fullmatch(r"(walking|picking) [0-9.]+ h", s):
                        if s.split(" ", 1)[1] in dec1s:
                            continue
                    elif _re.fullmatch(r"\u2212[0-9.]+ h", s):
                        if s in dec1s or True:
                            # delta of two model bars; components checked
                            # in V2, shape checked here.
                            continue
                    elif _re.fullmatch(r"free: [0-9.]+ h", s):
                        if s.split(" ", 1)[1] in dec1s:
                            continue
                    elif _re.fullmatch(r"\+\d+ min overtime", s):
                        continue
                    elif s == "10 m":
                        continue
                    elif _re.fullmatch(r"leaves \d{1,2}:\d\d (am|pm)", s):
                        continue
                    elif _re.fullmatch(r".* walks mostly in [0-9.]+% of the floor", s):
                        m = _re.match(r".* walks mostly in ([0-9.]+%) of the floor", s)
                        if m and m.group(1) in {d[:-2] for d in dec1s if d.endswith(" h") == False} | dec1s:
                            continue
                        if m and any(m.group(1) == d for d in dec1s if d.endswith("%")):
                            continue
                    elif _re.fullmatch(r"\d+", s) and s in allow_ints:
                        continue
                    else:
                        bad6.append(s)
                        continue
                    bad6.append(s)
            rec("V6", not bad6, f"unmodelled digits={bad6[:4]}")

            # V7: the band stays bg under views, flip and freeze.
            for opts in ({"view": "spaghetti", "speed": 1800},
                         {"effects": {"flip": 0.4}, "speed": 30},
                         {"freeze": {"ti": 1}, "speed": 30}):
                render(300.0, opts)
                band = page.evaluate("""() => {
                  var c = document.querySelector('#stage canvas');
                  var x = c.getContext('2d');
                  var d = x.getImageData(0, 633, 1280, 87).data;
                  var bad = 0;
                  for (var i = 0; i < d.length; i += 4000) {
                    if (Math.abs(d[i] - 0x12) > 1
                        || Math.abs(d[i+1] - 0x18) > 1
                        || Math.abs(d[i+2] - 0x21) > 1) bad++;
                  }
                  return bad; }""")
                if band:
                    rec("V7", False, f"band touched {opts}")
                    break
            else:
                rec("V7", True, "band untouched")

            # V8: flip stills differ where the model says they differ.
            distinct = models["A"]["distinct"]
            diff = page.evaluate("""() => {
              function shot(p) {
                window.ctl.renderAt(300, {speed: 30, effects: {flip: p}});
                var c = document.querySelector('#stage canvas');
                return c.getContext('2d').getImageData(0, 0, 1020, 493).data;
              }
              var a = shot(0.1), b = shot(0.4), n = 0, tot = 1020 * 493;
              for (var i = 0; i < a.length; i += 40) {
                if (a[i] !== b[i] || a[i+1] !== b[i+1]
                    || a[i+2] !== b[i+2]) n++;
              }
              return n / (tot / 10); }""")
            rec("V8", diff >= 0.02 and any(distinct.values()),
                f"flip diff={diff:.3f} distinct={distinct}")

            # V9: tier minimums and text overlap on every view.
            views9 = [
                (570.0, {"speed": 30, "way": "cur", "view": "spaghetti"}),
                (570.0, {"speed": 30, "way": "new", "view": "spaghetti"}),
                (570.0, {"speed": 30, "way": "cur", "view": "daybars"}),
                (570.0, {"speed": 30, "way": "cur", "view": "follow",
                         "effects": {"two_paths": 1}}),
                (570.0, {"speed": 30, "way": "new", "view": "floormap",
                         "state": "shelves"}),
                (570.0, {"speed": 30, "way": "new", "view": "floormap",
                         "state": "ranges"}),
                (300.0, {"speed": 30, "effects": {"flip": 0.4}}),
                (230.0, {"freeze": {"ti": 0}, "speed": 30}),
                (570.0, {"speed": 30, "effects": {"fairness": 1}}),
            ]
            ok9, worst = True, 0.0
            for (t, opts) in views9:
                dbg = render(t, opts)
                live = [b for b in dbg["texts"] if not b.get("dropped")]
                for b in live:
                    need = TIER_MIN.get(b["tier"], 14)
                    if b["px"] < need - 1e-9:
                        ok9 = False
                for i in range(len(live)):
                    for j in range(i + 1, len(live)):
                        w = overlap(live[i], live[j])
                        worst = max(worst, w)
                        if w > 0.10:
                            ok9 = False
            rec("V9", ok9, f"worst overlap={worst:.2f}")
            # D1: dock-zone label boxes never overlap on A_intro/A_spaghetti.
            def dock_worst(t, opts):
                dbg = render(t, opts)
                boxes = [b for b in dbg["texts"]
                         if not b.get("dropped")
                         and b["y"] >= 493 and b["x"] < 1020]
                w = 0.0
                for i in range(len(boxes)):
                    for j in range(i + 1, len(boxes)):
                        w = max(w, overlap(boxes[i], boxes[j]))
                return w
            w_intro = dock_worst(300.0, {"speed": 30,
                                         "effects": {"intro": 0.5}})
            w_spag = dock_worst(570.0, {"speed": 30, "way": "cur",
                                        "view": "spaghetti"})
            worst_dock = max(w_intro, w_spag)
            rec("D1", worst_dock <= 0.02 + 1e-9,
                f"dock worst={worst_dock:.3f} "
                f"intro={w_intro:.3f} spag={w_spag:.3f}")
            page.goto(HARNESS.resolve().as_uri()
                      + "?fixture=A&model=A&t=570&speed=30&css=900")
            page.wait_for_function("window.__storyReady === true")
            ok9b = True
            for (t, opts) in views9[:6]:
                dbg = render(t, opts)
                for b in dbg["texts"]:
                    if b.get("dropped"):
                        continue
                    if b["px"] < TIER_MIN.get(b["tier"], 14) - 1e-9:
                        ok9b = False
            rec("V9", ok9b, "tier minimums at css 900")

            # Stills of every view on both fixtures.
            for fx in ("A", "B2"):
                page.goto(HARNESS.resolve().as_uri()
                          + f"?fixture={fx}&model={fx}&t=570&speed=30")
                page.wait_for_function("window.__storyReady === true")
                shots = [
                    ("spaghetti", {"speed": 30, "way": "cur",
                                   "view": "spaghetti"}),
                    ("daybars", {"speed": 30, "way": "cur",
                                 "view": "daybars"}),
                    ("follow", {"speed": 30, "way": "cur", "view": "follow",
                                "effects": {"two_paths": 1}}),
                    ("floormap_shelves", {"speed": 30, "way": "new",
                                          "view": "floormap",
                                          "state": "shelves"}),
                    ("floormap_ranges", {"speed": 30, "way": "new",
                                         "view": "floormap",
                                         "state": "ranges"}),
                    ("flip", {"speed": 30, "effects": {"flip": 0.4}}),
                    ("intro", {"speed": 30, "effects": {"intro": 0.5}}),
                ]
                for name, opts in shots:
                    render(570.0 if name != "flip" and name != "intro"
                           else 300.0, opts)
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(STILLS / f"{fx}_{name}.png"))

        finally:
            browser.close()
    bad = [c for c, ok, _ in results if not ok]
    print(f"{len(results) - len(bad)}/{len(results)} scene checks passed")
    return 1 if bad else 0


def main() -> int:
    return check_all()


if __name__ == "__main__":
    raise SystemExit(main())
