"""Tests for the DC animation payload, replay pages and stand-in policies.

Stand-in policies: the two wave-like programs below live in
this test/demo file until it appears. ``opsr/dc/replay.py`` and the
``results/dc`` pages reuse them via the ``WAVE_LIKE_DC`` / ``TEMPLATE_LIKE_DC``
source constants.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from opsr.dc import anim as dc_anim
from opsr.dc import engine as dc_engine
from opsr.dc import scenarios as dc_scen

WAVE_LIKE_DC = '''"""Stand-in wave policy (demo only; replaced by opsr.dc.programs.WAVE_DC)."""

def decide(obs):
    acts = []
    used = set()
    idle = [w for w in obs["workers"] if w["state"] == "idle"]
    packers = [w for w in idle
               if w["skills"].get("pack", 0) > 0 and w["skills"].get("pick", 0) <= 0]
    pickers = [w for w in idle
               if w["skills"].get("pick", 0) > 0 and w["skills"].get("replenish", 0) <= 0]
    flex = [w for w in idle if w["skills"].get("replenish", 0) > 0]
    free_st = [s["id"] for s in obs["stations"] if s["up"] and not s["busy"]]
    pq = [o["id"] for o in obs["pack_queue"]]
    k = 0
    for w in packers + flex:
        if k >= len(pq) or not free_st:
            break
        acts.append({"worker": w["id"], "task": "pack",
                     "order": pq[k], "station": free_st[0]})
        free_st = free_st[1:]
        used.add(w["id"])
        k += 1
    need = [r for r in obs["replenishment"] if not r["in_progress"]]
    need = sorted(need, key=lambda r: (-r["orders_blocked"], r["stock"]))
    j = 0
    for w in flex:
        if w["id"] in used or j >= len(need):
            break
        acts.append({"worker": w["id"], "task": "replenish",
                     "slot": need[j]["slot"]})
        used.add(w["id"])
        j += 1
    big = 10 ** 9
    cand = [o for o in obs["orders"] if o["pickable"]]
    cand = sorted(cand, key=lambda o: (o["promised_departs"] if o["promised_departs"] is not None else big,
                                       o["arrival"], o["id"]))
    tours = []
    cur = []
    units = 0
    for o in cand:
        if len(cur) >= 8 or units + o["units"] > 40:
            tours.append(cur)
            cur = []
            units = 0
        cur.append(o["id"])
        units = units + o["units"]
    if cur:
        tours.append(cur)
    crew = [w for w in pickers + flex if w["id"] not in used]
    for w, t in zip(crew, tours):
        acts.append({"worker": w["id"], "task": "pick",
                     "orders": t, "route": "s_shape"})
    return acts
'''

TEMPLATE_LIKE_DC = '''"""Stand-in template policy (demo only; replaced by TEMPLATE_DC)."""
PARAMS = {"express_boost": 60.0, "urgency_window": 150.0, "max_batch": 6,
          "route": "combined", "flex_to_pack": 8}


def order_score(o, now):
    pd = o["promised_departs"]
    base = (pd - now) if pd is not None else 10 ** 6
    if o["service"] == "express":
        base = base - PARAMS["express_boost"]
    return base


def order_aisles(o):
    out = set()
    for ln in o["lines"]:
        out.add(ln["aisle"])
    return out


def decide(obs):
    now = obs["time"]
    acts = []
    used = set()
    idle = [w for w in obs["workers"] if w["state"] == "idle"]
    flex = [w for w in idle if w["skills"].get("replenish", 0) > 0]
    pure_pack = [w for w in idle
                 if w["skills"].get("pack", 0) > 0 and w["skills"].get("pick", 0) <= 0]
    pure_pick = [w for w in idle
                 if w["skills"].get("pick", 0) > 0 and w["skills"].get("replenish", 0) <= 0]
    free_st = [s["id"] for s in obs["stations"] if s["up"] and not s["busy"]]
    pq = [o["id"] for o in obs["pack_queue"]]
    pack_crew = list(pure_pack)
    if len(pq) >= PARAMS["flex_to_pack"]:
        pack_crew = pack_crew + list(flex)
    k = 0
    for w in pack_crew:
        if k >= len(pq) or not free_st:
            break
        acts.append({"worker": w["id"], "task": "pack",
                     "order": pq[k], "station": free_st[0]})
        free_st = free_st[1:]
        used.add(w["id"])
        k += 1
    need = [r for r in obs["replenishment"] if not r["in_progress"]]
    need = sorted(need, key=lambda r: (-r["orders_blocked"], r["stock"]))
    j = 0
    for w in flex:
        if w["id"] in used or j >= len(need):
            break
        acts.append({"worker": w["id"], "task": "replenish",
                     "slot": need[j]["slot"]})
        used.add(w["id"])
        j += 1
    cand = [o for o in obs["orders"] if o["pickable"]]
    cand = sorted(cand, key=lambda o: (order_score(o, now), o["arrival"], o["id"]))
    taken = set()
    tours = []
    for seed in cand:
        if seed["id"] in taken:
            continue
        seed_aisles = order_aisles(seed)
        batch = [seed]
        units = seed["units"]
        taken.add(seed["id"])
        for o in cand:
            if o["id"] in taken:
                continue
            if len(batch) >= PARAMS["max_batch"]:
                break
            if units + o["units"] > 40:
                continue
            pd = o["promised_departs"]
            spd = seed["promised_departs"]
            if pd is not None and spd is not None and abs(pd - spd) > PARAMS["urgency_window"]:
                continue
            if seed_aisles & order_aisles(o):
                batch.append(o)
                units = units + o["units"]
                taken.add(o["id"])
        tours.append([o["id"] for o in batch])
    crew = [w for w in pure_pick + flex if w["id"] not in used]
    for w, t in zip(crew, tours):
        acts.append({"worker": w["id"], "task": "pick",
                     "orders": t, "route": PARAMS["route"]})
    return acts
'''


def _tiny_spec(**kw) -> dc_scen.DCScenarioSpec:
    over = {"daily_volume": 150}
    over.update(kw)
    return dc_scen.DCScenarioSpec("normal", 7, "classic_1block_U", overrides=over)


def _simtiny(source: str = WAVE_LIKE_DC):
    from opsr.policy.sandbox import load_policy

    spec = _tiny_spec()
    sc = dc_scen.make_dc_scenario(spec)
    decide = load_policy(source)
    return dc_engine.simulate_dc(sc, decide, record_trace=True,
                                 policy_label="tiny"), sc


def test_stand_in_policies_validate_and_run():
    from opsr.policy.sandbox import validate_source

    for src in (WAVE_LIKE_DC, TEMPLATE_LIKE_DC):
        assert validate_source(src) == []
    res, _sc = _simtiny(WAVE_LIKE_DC)
    assert res["trace"] is not None
    assert res["trace"]["schema"] == "opsr-dc-trace-1"
    res2, _sc2 = _simtiny(TEMPLATE_LIKE_DC)
    assert res2["trace"] is not None


def test_payload_schema_and_geometry():
    from opsr.dc.layout import build_layout

    res, _sc = _simtiny()
    p = dc_anim.build_dc_payload(res["trace"], "tiny")
    assert p["kind"] == "opsr-dc-anim-1"
    assert p["horizon"] == 570 and p["shift_end"] == 510.0
    g = p["layout"]
    lay = build_layout(g["name"])
    assert len(g["slots"]) == len(lay.slots) >= 2000
    assert len(g["aisle_x"]) == lay.n_aisles == len(lay.aisle_x)
    assert len(g["cross_y"]) == lay.n_blocks + 1 == len(lay.cross_y)
    assert g["width"] > 0 and g["depth"] > 0
    for key in ("depot", "pack_drop", "reserve", "receiving", "break_room"):
        assert len(g[key]) == 2
    assert len(g["stations"]) == 4 and len(g["docks"]) == 3
    assert len(p["workers"]) >= 9  # roster minus absentees
    assert {w["kind"] for w in p["workers"]} <= {"picker", "packer", "flex"}
    assert [t["id"] for t in p["trucks"]] == ["T1", "T2", "T3", "T4"]
    assert p["metrics"]["n_orders_due"] > 0


def test_every_order_appears_once_with_consistent_life():
    res, _sc = _simtiny()
    p = dc_anim.build_dc_payload(res["trace"], "tiny")
    ids = [r[0] for r in p["orders"]]
    assert len(ids) == len(set(ids))
    assert len(p["olife"]) == len(ids)
    n_trucks = len(p["trucks"])
    for row, lf in zip(p["orders"], p["olife"]):
        pk0, pk1, pa0, pa1, stg, trk, tdep, _on = lf
        assert row[2] in (0, 1) and row[3] in list(range(n_trucks)) + [-1]
        if pk0 >= 0:
            assert pk1 >= pk0
        if pa0 >= 0:
            assert pa1 >= pa0 and pk0 >= 0 and pa1 >= pk1
        if stg >= 0:
            assert pa1 >= 0 and stg >= pa1
        if trk >= 0:
            assert 0 <= trk < n_trucks and stg >= 0 and tdep >= stg
    # Every picked / packed / staged / shipped order id is a known order.
    known = set(ids)
    id_of_row = {i: oid for i, oid in enumerate(ids)}
    for pk in p["picks"]:
        assert all(id_of_row[o] in known for o in pk[3])
    for pk in p["packs"]:
        assert id_of_row[pk[4]] in known


def test_worker_tasks_never_overlap():
    res, _sc = _simtiny()
    p = dc_anim.build_dc_payload(res["trace"], "tiny")
    by_worker: dict[int, list] = {}
    for pk in p["picks"]:
        by_worker.setdefault(pk[0], []).append((pk[1], pk[2], "pick"))
    for pk in p["packs"]:
        by_worker.setdefault(pk[0], []).append((pk[1], pk[2], "pack"))
    for rp in p["replen"]:
        by_worker.setdefault(rp[0], []).append((rp[1], rp[2], "replen"))
    for br in p["breaks"]:
        by_worker.setdefault(br[0], []).append((br[1], br[2], "break"))
    assert by_worker, "expected some worker tasks"
    for wid, ivs in by_worker.items():
        ivs.sort()
        for (a0, a1, _ka), (b0, b1, _kb) in zip(ivs, ivs[1:]):
            assert b0 >= a1 - 1e-9, f"worker {wid}: overlap {a0}-{a1} vs {b0}-{b1}"


def test_truck_counts_match_metrics_and_series():
    res, _sc = _simtiny()
    p = dc_anim.build_dc_payload(res["trace"], "tiny")
    m = p["metrics"]
    shipped = sum(r[2] for r in p["trucks_out"])
    late = sum(r[3] for r in p["trucks_out"])
    nxt = sum(r[4] for r in p["trucks_out"])
    assert shipped - late - nxt == m["n_on_time"]
    assert late == m["n_late"]
    assert nxt == m["n_next_day_shipped"]
    s = p["series"]
    h = p["horizon"]
    assert s["on_time"][h] == m["n_on_time"]
    assert s["late"][h] == m["n_late"]
    assert s["next_day"][h] == m["n_next_day_shipped"]
    assert s["cost"][h] == pytest.approx(m["total_cost"], abs=0.05)


def test_paths_start_end_at_right_points_and_on_network():
    res, _sc = _simtiny()
    p = dc_anim.build_dc_payload(res["trace"], "tiny")
    g = p["layout"]
    assert p["picks"], "expected pick tours"
    dx, dy = g["depot"]
    px, py = g["pack_drop"]
    rx, ry = g["reserve"]
    for pk in p["picks"]:
        path = pk[4]
        assert len(path) >= 2
        assert abs(path[0][0] - pk[1]) < 1e-6
        assert abs(path[-1][0] - pk[2]) < 1e-6
        assert abs(path[0][1] - dx) < 1.5 and abs(path[0][2] - dy) < 1.5
        assert abs(path[-1][1] - px) < 1.5 and abs(path[-1][2] - py) < 1.5
    for rp in p["replen"]:
        path = rp[4]
        assert abs(path[0][1] - rx) < 1.5 and abs(path[0][2] - ry) < 1.5
        assert abs(path[-1][1] - rx) < 1.5 and abs(path[-1][2] - ry) < 1.5
    # Sampled path points must sit on the aisle network.
    ax = g["aisle_x"]
    cy = g["cross_y"]
    checked = 0
    for pk in p["picks"][:20]:
        for _t, x, y in pk[4][::3]:
            assert x == x and y == y
            on_aisle = min(abs(x - a) for a in ax) < 0.35
            on_cross = min(abs(y - c) for c in cy) < 1.6
            assert on_aisle or on_cross, f"({x}, {y}) off network"
            checked += 1
    assert checked > 0


def test_simulate_dc_payload_accepts_all_spec_forms():
    spec = _tiny_spec()
    p1 = dc_anim.simulate_dc_payload(WAVE_LIKE_DC, "normal:7@classic_1block_U",
                                     "A")
    p2 = dc_anim.simulate_dc_payload(WAVE_LIKE_DC, spec.to_dict(), "B")
    p3 = dc_anim.simulate_dc_payload(WAVE_LIKE_DC, spec, "C")
    for p in (p1, p2, p3):
        assert p["kind"] == "opsr-dc-anim-1"
    # Dict and object forms carry the same overrides; the bare string does not.
    assert len(p2["orders"]) == len(p3["orders"])
    assert len(p1["orders"]) > 1500


def test_full_day_payload_invariants():
    from opsr.dc.layout import build_layout

    p = dc_anim.simulate_dc_payload(WAVE_LIKE_DC, "normal:101@classic_1block_U",
                                    "wave")
    m = p["metrics"]
    assert m["n_orders_due"] > 1500
    lay = build_layout(p["layout"]["name"])
    assert len(p["layout"]["slots"]) == len(lay.slots) >= 2000
    assert len(p["orders"]) == len(p["olife"]) == len({r[0] for r in p["orders"]})
    h = p["horizon"]
    assert p["series"]["on_time"][h] == m["n_on_time"]
    assert p["series"]["late"][h] == m["n_late"]


def test_page_self_containment(tmp_path):
    from opsr.dc import replay as dc_replay

    p1 = dc_anim.simulate_dc_payload(WAVE_LIKE_DC, _tiny_spec(), "wave")
    p2 = dc_anim.simulate_dc_payload(TEMPLATE_LIKE_DC, _tiny_spec(), "template")
    out = tmp_path / "replay.html"
    dc_replay.build_dc_replay([p1, p2], ["wave", "template"], out,
                              sources=[WAVE_LIKE_DC, TEMPLATE_LIKE_DC])
    html = out.read_text(encoding="utf-8")
    assert "OpsDCFloor" in html
    assert "dc-floor" in html.lower() or "op-root" in html
    assert "http://" not in html and "https://" not in html
    m = re.search(r'<script type="application/json" id="replay-data">(.*?)</script>',
                  html, re.S)
    assert m, "replay-data tag missing"
    data = json.loads(m.group(1))
    assert [p["label"] for p in data["payloads"]] == ["wave", "template"]
    assert data["payloads"][0]["kind"] == "opsr-dc-anim-1"
