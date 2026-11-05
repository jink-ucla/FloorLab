"""Story fixtures for the FloorLab v4 renderer (R1).

Builds two small deterministic days on today's engine through
``opsr.lab.config.to_spec``, decorates them with anim-2 fields, and writes
``results/story_check/fixture_{A,B2}.js`` plus ``harness.html``.
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "story_check"
import sys as _sys
if str(ROOT) not in _sys.path:
    _sys.path.insert(0, str(ROOT))

NAMES = ["Ava", "Ben", "Cara", "Dan", "Eli", "Fay", "Gus", "Hal", "Ivy",
         "Kim", "Leo", "Mia", "Ned", "Ora", "Pat", "Quin", "Rosa", "Sam",
         "Tina", "Umar", "Vera", "Will", "Xena", "Yusuf", "Zara", "Owen",
         "Pia", "Raj", "Sue", "Tom"]
CARRIERS = ["Roadrunner", "BlueTruck", "FastFreight", "QuickHaul"]
CATS = ["food", "tools", "home", "toys"]


def _spec_for(n_aisles: int, bays: int, blocks: int, packs: int, docks: int,
              pickers: int, packers: int, demand_mult: float,
              family: str = "normal", seed: int = 101) -> dict:
    """Build a spec dict via to_spec, then apply fixture overrides."""
    from opsr.lab import config as lab_config

    classic = lab_config._classic_defaults()
    fields = dict(classic)
    fields.update({"n_aisles": n_aisles, "bays_per_side": bays,
                   "n_blocks": blocks, "n_pack_stations": packs,
                   "n_docks": docks})
    cfg = lab_config.default_floor_config()
    cfg["layout"] = {k: fields[k] for k in
                     ("n_aisles", "bays_per_side", "n_blocks", "depot",
                      "n_pack_stations", "n_docks", "narrow", "flow")}
    # Keep within validator: demand must be in bounds, so use 1.0 then
    # override the multiplier directly (fixture demands are tiny).
    cfg["day"] = {"family": family, "seed": seed, "demand": 1.0}
    cfg["crew"] = {"pickers": pickers, "packers": packers, "flex": 0}
    spec = lab_config.to_spec(cfg)
    spec["layout"] = lab_config.layout_name_for(fields)
    spec["overrides"]["demand_multiplier"] = float(demand_mult)
    return spec


def decorate(payload: dict) -> dict:
    """Add deterministic anim-2 fields; set decorated=true (in place)."""
    rng = random.Random("story-decorate-v1")
    p = payload
    p["kind"] = "opsr-dc-anim-2"
    p["v2"] = True
    p["decorated"] = True
    p["clock0"] = 480
    lay = p.get("layout", {})
    slots = lay.get("slots", [])
    n_slots = len(slots)
    # workers: names, roles, homes
    depot = lay.get("depot", [0, 0])
    stations = lay.get("stations", [])
    for i, w in enumerate(p.get("workers", [])):
        w["name"] = NAMES[i % len(NAMES)]
        kind = w.get("kind", "picker")
        w["role"] = kind
        w["tenure_days"] = 100 + i * 37
        w["novice"] = (i % 4 == 3)
        w["rate"] = round(float(w.get("speed", 1.0)), 3)
        if kind == "packer" and stations:
            s = stations[i % len(stations)]
            w["home"] = [s[1], s[2]]
        else:
            w["home"] = [float(depot[0]), float(depot[1])]
    # trucks: carrier, dock, order_cutoff; cutoff = departs - 10
    docks = lay.get("docks", [])
    for i, t in enumerate(p.get("trucks", [])):
        t["carrier"] = CARRIERS[i % len(CARRIERS)]
        t["dock"] = i % max(1, len(docks)) if docks else 0
        t["order_cutoff"] = round(float(t.get("departs", 0.0)) - 10.0, 3)
        t["cutoff"] = round(float(t.get("departs", 0.0)) - 10.0, 3)
    # floor echo
    lay["bins"] = [[f"B{i}", i, 1] for i in range(n_slots)]
    lay["bins_per_bay"] = 1
    lay["depot_side"] = "left"
    lay["shelf_depth_m"] = 1.0
    lay["staging"] = [[i, float(d[1]), float(d[2])] for i, d in enumerate(docks)]
    lay["door"] = list(map(float, lay.get("receiving", [0.0, 0.0])))
    p["floor"] = {"carts": 4, "preset": lay.get("name", ""),
                  "money": {"wage": 22.0}, "day": {"family": p.get("family", "")},
                  "absent": 0, "storage": {}, "handling_s": {},
                  "shift": {"start": "08:00", "end": "16:30"}}
    # items + bins
    n_items = max(1, min(n_slots, 48))
    items = []
    for i in range(n_items):
        items.append([f"SKU{i:03d}", f"Item {i}", CATS[i % len(CATS)], 0])
    # rank by line count happens in renderer; default rank 0 here
    p["items"] = items
    p["bin_skus"] = [[i % n_items] for i in range(n_slots)]
    p["bin_picks"] = [0] * n_slots
    for row in p.get("pick_lines", []):
        si = row[2] if len(row) > 2 else 0
        if 0 <= si < n_slots:
            p["bin_picks"][si] += 1
    # order_items + order_ext/order_truck
    order_items = []
    for r in range(len(p.get("orders", []))):
        order_items.append([])
    # map slot -> item (first sku in bin)
    for r, oi in enumerate(order_items):
        oi.append([r % n_items, 1, r % max(1, n_slots)])
    p["order_items"] = order_items
    p["order_ext"] = [{} for _ in p.get("orders", [])]
    p["order_truck"] = [o[3] if len(o) > 3 else -1 for o in p.get("orders", [])]
    # pick_lines cols 4..8: order_row, item_i, bin_i, search_min, pick_min
    picks = p.get("picks", [])
    # order rows per tour known; assign each line to first tour covering (wi,t)
    for li, row in enumerate(p.get("pick_lines", [])):
        t, wi, si = row[0], row[1], row[2]
        qty = row[3] if len(row) > 3 else 1
        tour = None
        for pk in picks:
            if pk[0] == wi and pk[1] - 1e-9 <= t <= pk[2] + 1e-9:
                tour = pk
                break
        order_row = tour[3][0] if tour and tour[3] else 0
        item_i = (p["bin_skus"][si][0] if 0 <= si < n_slots and p["bin_skus"][si]
                  else li % n_items)
        # dwell 60/40 split: estimate 0.2 min total
        tot = 0.2
        row2 = [t, wi, si, qty, order_row, item_i, si,
                round(0.6 * tot, 3), round(0.4 * tot, 3)]
        p["pick_lines"][li] = row2
    for b in p.get("breaks", []):
        while len(b) < 4:
            b.append("break" if len(b) == 3 else None)
        b[3] = "break"
    p["zones"] = None
    p["timing"] = {"walk_m_per_min": 60.0, "pick_line_min": 0.15,
                   "pick_unit_min": 0.05, "tour_setup_min": 0.5,
                   "drop_min": 0.5, "sort_min_per_order": 0.2,
                   "search_share": 0.6, "load_cutoff_min": 10.0}
    p["day"] = {"ref": f"day-{p.get('seed', 0)}", "type": "normal",
                "seed": int(p.get("seed", 0)), "date": "2026-03-04"}
    return p


def _tour_km(picks: list, wi: int) -> float:
    m = 0.0
    for pk in picks:
        if pk[0] != wi:
            continue
        path = pk[4] or []
        for j in range(1, len(path)):
            dx = path[j][1] - path[j - 1][1]
            dy = path[j][2] - path[j - 1][2]
            m += math.hypot(dx, dy)
    return m / 1000.0


def typical_of(payload: dict) -> int:
    """Mirror of the section 1.9 typical-worker rule."""
    picks = payload.get("picks", [])
    with_tours = sorted({pk[0] for pk in picks})
    if not with_tours:
        for i, w in enumerate(payload.get("workers", [])):
            if (w.get("role") or w.get("kind")) == "picker":
                return i
        return 0
    kms = [_tour_km(picks, wi) for wi in with_tours]
    s = sorted(kms)
    med = s[len(s) // 2]
    best, bd = with_tours[0], 1e18
    for wi, km in zip(with_tours, kms):
        d = abs(km - med)
        if d < bd - 1e-12 or (abs(d - bd) < 1e-12 and wi < best):
            bd, best = d, wi
    return int(best)


def side_at(payload: dict, t: float) -> dict:
    """Mirror of the renderer's crew side counters (exact tour math)."""
    picks = payload.get("picks", [])
    km = 0.0
    trips = 0
    for pk in picks:
        path = pk[4] or []
        if pk[2] <= t + 1e-9:
            trips += 1
            for j in range(1, len(path)):
                km += math.hypot(path[j][1] - path[j - 1][1],
                                 path[j][2] - path[j - 1][2]) / 1000.0
        elif pk[1] <= t:
            trips += 1
            for j in range(1, len(path)):
                if path[j][0] > t:
                    break
                km += math.hypot(path[j][1] - path[j - 1][1],
                                 path[j][2] - path[j - 1][2]) / 1000.0
    due = len(payload.get("orders", []))
    on = 0
    for lf in payload.get("olife", []):
        if lf[5] >= 0 and lf[6] <= t and lf[7]:
            on += 1
    left = sum(1 for lf in payload.get("olife", [])
               if lf[4] >= 0 and lf[4] <= t and lf[5] < 0)
    n_pick = sum(1 for w in payload.get("workers", [])
                 if (w.get("role") or w.get("kind")) == "picker"
                 or any(pk[0] == payload["workers"].index(w) for pk in picks))
    return {"km": round(km, 3), "trips": trips, "on": on, "due": due,
            "left": left, "nPick": n_pick}


def cart_at(payload: dict, wi: int, t: float) -> dict:
    """Mirror of the renderer's focus cart status."""
    tours = [pk for pk in payload.get("picks", []) if pk[0] == wi]
    if not tours:
        return {"k": 0, "done": 0, "total": 0, "text": ""}
    cur = None
    for pk in tours:
        if pk[1] <= t <= pk[2]:
            cur = pk
    if cur is not None:
        scope = cur
    else:
        past = [pk for pk in tours if pk[2] <= t]
        scope = past[-1] if past else tours[0]
    rows = scope[3] or []
    k = len(rows)
    # lines of this tour
    done_rows: set = set()
    n_lines = 0
    done_lines = 0
    for row in payload.get("pick_lines", []):
        if row[1] != wi:
            continue
        # same tour window
        if not (scope[1] - 1e-9 <= row[0] <= scope[2] + 1e-9):
            continue
        n_lines += 1
        if row[0] <= t:
            done_lines += 1
            done_rows.add(row[4])
    if k >= 2:
        return {"k": k, "done": len(done_rows), "total": k,
                "text": f"{len(done_rows)}/{k} orders"}
    return {"k": k, "done": done_lines, "total": n_lines,
            "text": f"{done_lines}/{n_lines} items"}


def build_one(name: str, spec: dict) -> dict:
    from opsr.dc.anim import simulate_dc_payload
    from opsr.lab.config import resolve_policy

    src_fifo, _ = resolve_policy("fifo")
    src_tmpl, _ = resolve_policy("template")
    cur = simulate_dc_payload(src_fifo, spec, "YOUR WAY")
    new = simulate_dc_payload(src_tmpl, spec, "NEW WAY")
    decorate(cur)
    decorate(new)
    typ_cur = typical_of(cur)
    typ_new = typical_of(new)
    # mid-tour time of typical's first tour (cur)
    tours = [pk for pk in cur.get("picks", []) if pk[0] == typ_cur]
    if tours:
        t0, t1 = tours[0][1], tours[0][2]
        mid = round((t0 + min(t1, t0 + 30.0)) / 2.0, 3)
    else:
        mid = 120.0
    expect = {
        "typical": typ_cur,
        "typicalNew": typ_new,
        "sideCur": side_at(cur, 570.0),
        "sideNew": side_at(new, 570.0),
        "cartMid": {"t": mid, "cart": cart_at(cur, typ_cur, mid)},
    }
    return {"cur": cur, "new": new, "model": None, "expect": expect}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    specs = {
        "A": _spec_for(10, 16, 1, 1, 1, 3, 1, 0.15),
        "B2": _spec_for(12, 20, 2, 2, 2, 6, 2, 0.4),
    }
    for name, spec in specs.items():
        data = build_one(name, spec)
        js = ("window.STORY_FIXTURES = window.STORY_FIXTURES || {};\n"
              + f"window.STORY_FIXTURES[{name!r}] = "
              + json.dumps(data, sort_keys=True) + ";\n")
        (OUT / f"fixture_{name}.js").write_text(js, encoding="utf-8")
    harness = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>story harness</title>
<link rel="stylesheet" href="../../opsr/replay/assets/story_floor.css">
</head>
<body>
<div id="stage"></div>
<script src="../../opsr/replay/assets/story_floor.js"></script>
<script src="fixture_A.js"></script>
<script src="fixture_B2.js"></script>
<script>
(function () {
  var q = {};
  location.search.replace(/^\\?/, "").split("&").forEach(function (kv) {
    if (!kv) return;
    var i = kv.indexOf("=");
    q[decodeURIComponent(kv.slice(0, i))] = decodeURIComponent(kv.slice(i + 1));
  });
  var name = q.fixture || "A";
  var fx = (window.STORY_FIXTURES || {})[name];
  var t = q.t !== undefined ? parseFloat(q.t) : 0;
  var speed = q.speed !== undefined ? parseFloat(q.speed) : 30;
  var way = q.way || "cur";
  var css = q.css !== undefined ? parseFloat(q.css) : 1280;
  var el = document.getElementById("stage");
  window.ctl = window.OpsStory.mount(el,
    { cur: fx.cur, new: fx.new, model: fx.model },
    { t: 0, speed: speed, play: false, way: way, clock: "manual",
      cssWidth: css, dpr: 1 });
  if (q.view) window.ctl.setView(q.view === "none" ? null : q.view);
  window.ctl.renderAt(t, { way: way, speed: speed });
  window.__storyReady = true;
})();
</script>
</body>
</html>
"""
    (OUT / "harness.html").write_text(harness, encoding="utf-8")
    print(f"wrote {len(specs)} fixtures to {OUT}")


if __name__ == "__main__":
    main()
