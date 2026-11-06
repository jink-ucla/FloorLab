"""FloorLab engine and animation tests."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from opsr.dc import anim as dc_anim
from opsr.dc import engine as dc_engine
from opsr.lab import floor_config as fc

ROOT = Path(__file__).resolve().parent.parent


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _catalog(n_sku=60):
    items = [{"sku": i, "code": f"SKU{i:05d}", "name": f"Item {i}",
              "family": "F0", "family_index": 0, "lines": 60 - i,
              "units": 60 - i, "arrival": i} for i in range(n_sku)]
    return {"version": "opsr-catalog-1", "source": "synthetic",
            "n_sku": n_sku, "rank_basis": "test", "families": ["F0"],
            "items": items}


def _day(orders, ref="march:1"):
    return {"version": "opsr-day-1", "ref": ref, "type": "march",
            "kind": "synthetic", "source": "synthetic", "date": None,
            "seed": 1, "volume_factor": 1.0,
            "effects": {"picker_out_index": None}, "orders": orders,
            "stats": {"orders": len(orders)}}


def _oline(oid, carrier, arrival, lines, units, ext=None):
    return {"id": oid, "ext_id": ext or f"E{oid}", "created_min": -60.0,
            "arrival_min": float(arrival), "backlog": arrival <= 0,
            "carrier": carrier, "promised": "T1",
            "promised_departs_min": 300.0, "lines": lines, "units": units}


def _floor_scenario(pid="A", orders=None, catalog=None, n_sku=60):
    """Small arrival-sorted v2 floor scenario (ids align with order_truck)."""
    from opsr.dc.floor import make_floor_scenario
    from opsr.dc.scenarios import DCScenarioSpec
    cfg = fc.preset_config(pid)
    carrier = cfg["carriers"][0]["name"]
    if orders is None:
        orders = [_oline(i, carrier, i * 5, [[i % n_sku, 1],
                                             [(i + 5) % n_sku, 2]], 3)
                  for i in range(6)]
    day = _day(copy.deepcopy(orders))
    cat = catalog if catalog is not None else _catalog(n_sku)
    spec = DCScenarioSpec(family="normal", seed=0, layout=f"floor_{pid}",
                          overrides={"floor": cfg})
    scen = make_floor_scenario(spec, day=day, catalog=cat)
    assert scen.config.get("v2") is not None
    return scen, cfg


def _trace_events(res, typ):
    return [e for e in res["trace"]["events"] if e.get("type") == typ]


def _first_picker(obs):
    for w in obs["workers"]:
        if w["state"] == "idle" and w["skills"].get("pick", 0) > 0:
            return w["id"]
    return None


# --------------------------------------------------------------------------
# One-line trip (shelf formula)
# --------------------------------------------------------------------------

def test_one_line_trip_shelf():
    PL, PU, SHARE = 0.15, 0.05, 0.6
    vet = dc_engine._v2_shelf_min(PL, PU, SHARE, 1, 600, False, 1, 1.0)
    # veteran k=1 rate 1 gets exactly v1's time: shelf_line + pick_unit*qty
    assert vet[0] == pytest.approx(PL + PU * 1)
    assert vet[0] == pytest.approx(vet[1] + vet[2])
    # day-1 temp searches ~1.289x longer (tenure multiplier on search)
    tmp = dc_engine._v2_shelf_min(PL, PU, SHARE, 1, 1, True, 1, 1.0)
    assert tmp[1] / vet[1] == pytest.approx(1.289, abs=0.005)
    # k=4 veteran shelf time is 16% longer
    k4 = dc_engine._v2_shelf_min(PL, PU, SHARE, 1, 600, False, 4, 1.0)
    assert k4[0] / vet[0] == pytest.approx(1.16, abs=1e-9)
    # rate 2 halves the shelf time
    fast = dc_engine._v2_shelf_min(PL, PU, SHARE, 1, 600, False, 1, 2.0)
    assert fast[0] == pytest.approx(vet[0] / 2.0)


def test_one_line_trip_tour_time():
    # 0.5 (setup) + walk + shelf + 0.5 (drop); single-order trips sort 0.
    scen, _cfg = _floor_scenario()
    eff = scen.config["eff"]
    V2 = scen.config["v2"]
    sku, qty = 3, 1
    orders = [_oline(0, _cfg["carriers"][0]["name"], 0, [[sku, qty]], qty)]
    scen, _ = _floor_scenario(orders=orders)
    eff = scen.config["eff"]
    V2 = scen.config["v2"]

    def decide(obs):
        wid = _first_picker(obs)
        if wid is None or not obs["orders"]:
            return []
        return [{"worker": wid, "task": "pick",
                 "orders": [obs["orders"][0]["id"]], "route": "s_shape"}]

    res = dc_engine.simulate_dc(scen, decide, record_trace=True,
                                policy_label="t")
    assert res["metrics"]["policy_errors"] == 0
    starts = _trace_events(res, "pick_start")
    ends = _trace_events(res, "pick_end")
    assert len(starts) == 1 and len(ends) == 1
    t0 = starts[0]["t"]
    # pause point [t0 + setup, depot] is present
    path = starts[0]["path"]
    assert path[0][0] == pytest.approx(t0)
    assert path[1][0] == pytest.approx(t0 + eff["tour_setup_min"])
    assert path[1][1:] == pytest.approx(list(starts[0]["path"][0][1:]))
    dur = ends[0]["t"] - t0
    from opsr.dc.layout import build_layout
    lay = build_layout(scen.layout)
    bin_id = V2["sku_bin"][sku]
    b = next(x for x in lay.bins if x.id == bin_id)
    route = lay.route([(b.x, b.y)], lay.depot, lay.pack_drop, "s_shape")
    walk = route.length / eff["walk_m_per_min"]
    person = next(p for p in V2["people"]
                  if p["id"] == starts[0]["worker"])
    k = len(V2["bins"].get(bin_id, [sku]))
    shelf, _s, _p = dc_engine._v2_shelf_min(
        eff["pick_line_min"], eff["pick_unit_min"], eff["search_share"],
        qty, person["tenure_days"], person["novice"], k, person["rate"])
    expect = (eff["tour_setup_min"] + walk + shelf + eff["drop_min"])
    assert dur == pytest.approx(expect, abs=1e-6)


# --------------------------------------------------------------------------
# Trips: sort time + pauses
# --------------------------------------------------------------------------

def test_trip_sort_and_pauses():
    # 3-order trip carries 3 x 20 s = 1.0 min of sort.
    scen, cfg = _floor_scenario()
    eff = scen.config["eff"]
    V2 = scen.config["v2"]
    sku = 7
    carrier = cfg["carriers"][0]["name"]
    orders = [_oline(i, carrier, 0, [[sku, 1]], 1) for i in range(3)]
    scen, _ = _floor_scenario(orders=orders)
    eff = scen.config["eff"]
    V2 = scen.config["v2"]

    def decide(obs):
        wid = _first_picker(obs)
        if wid is None or len(obs["orders"]) < 3:
            return []
        return [{"worker": wid, "task": "pick",
                 "orders": sorted(o["id"] for o in obs["orders"][:3]),
                 "route": "s_shape"}]

    res = dc_engine.simulate_dc(scen, decide, record_trace=True,
                                policy_label="t")
    starts = _trace_events(res, "pick_start")
    ends = _trace_events(res, "pick_end")
    assert len(starts) == 1 and len(ends) == 1
    assert len(starts[0]["orders"]) == 3
    sort_part = eff["sort_min_per_order"] * 3
    assert sort_part == pytest.approx(1.0)
    from opsr.dc.layout import build_layout
    lay = build_layout(scen.layout)
    bin_id = V2["sku_bin"][sku]
    b = next(x for x in lay.bins if x.id == bin_id)
    route = lay.route([(b.x, b.y)] * 3, lay.depot, lay.pack_drop, "s_shape")
    walk = route.length / eff["walk_m_per_min"]
    person = next(p for p in V2["people"]
                  if p["id"] == starts[0]["worker"])
    k = len(V2["bins"].get(bin_id, [sku]))
    shelf1, _, _ = dc_engine._v2_shelf_min(
        eff["pick_line_min"], eff["pick_unit_min"], eff["search_share"],
        1, person["tenure_days"], person["novice"], k, person["rate"])
    expect = (eff["tour_setup_min"] + walk + 3 * shelf1
              + eff["drop_min"] + sort_part)
    assert ends[0]["t"] - starts[0]["t"] == pytest.approx(expect, abs=1e-6)


# --------------------------------------------------------------------------
# Lines and trucks
# --------------------------------------------------------------------------

def test_lines_and_trucks():
    # two carriers alternate; pick lines == picked orders' items (multiset);
    # no order rides another carrier's truck.
    from opsr.dc.floor import make_floor_scenario
    from opsr.dc.scenarios import DCScenarioSpec
    cfg = fc.preset_config("B")
    names = [c["name"] for c in cfg["carriers"]]
    assert len(names) == 2
    orders = [_oline(i, names[i % 2], i, [[i % 60, 1]], 1) for i in range(8)]
    day = _day(copy.deepcopy(orders))
    spec = DCScenarioSpec(family="normal", seed=0, layout="floor_B",
                          overrides={"floor": cfg})
    scen = make_floor_scenario(spec, day=day, catalog=_catalog())
    V2 = scen.config["v2"]

    def decide(obs):
        acts = []
        wid = _first_picker(obs)
        if wid is not None and obs["orders"]:
            pickable = [o for o in obs["orders"] if o["pickable"]]
            if pickable:
                acts.append({"worker": wid, "task": "pick",
                             "orders": [pickable[0]["id"]],
                             "route": "s_shape"})
        return acts

    res = dc_engine.simulate_dc(scen, decide, record_trace=True,
                                policy_label="t")
    picked = []
    for e in _trace_events(res, "pick_end"):
        picked.extend(int(o) for o in e["orders"])
    assert picked
    need = []
    for oid in picked:
        for ln in scen.orders[oid].lines:
            need.append((oid, ln.sku, ln.qty))
    got = [(int(e.get("order", -1)), int(e.get("sku", -2)),
            int(e.get("qty", 0)))
           for e in _trace_events(res, "pick_line")]
    assert sorted(got) == sorted(need)
    order_truck = list(V2["order_truck"])
    trucks = res["trace"]["meta"]["trucks"]
    for e in _trace_events(res, "truck_depart"):
        ti = next(k for k, d in enumerate(trucks)
                  if d["id"] == e["truck"])
        for oid in e["orders"]:
            assert int(order_truck[int(oid)]) == ti


# --------------------------------------------------------------------------
# Custom shift (07:00-15:30)
# --------------------------------------------------------------------------

def test_custom_shift_breaks():
    scen, cfg = _floor_scenario(pid="A")
    assert cfg["shift"]["start"] == "07:00"
    assert cfg["shift"]["end"] == "15:30"

    def decide(obs):
        return []

    res = dc_engine.simulate_dc(scen, decide, record_trace=True,
                                policy_label="t")
    by_w: dict[str, list] = {}
    for e in _trace_events(res, "break_start"):
        by_w.setdefault(str(e["worker"]), []).append(float(e["t"]))
    # W01 break_group 0 -> at-times; W02 group 1 -> +15 stagger
    assert sorted(by_w["W01"]) == pytest.approx([120.0, 240.0, 390.0])
    assert sorted(by_w["W02"]) == pytest.approx([135.0, 255.0, 405.0])
    assert res["trace"]["meta"]["shift_end"] == pytest.approx(510.0)


# --------------------------------------------------------------------------
# Cart capacity
# --------------------------------------------------------------------------

def test_cart_capacity():
    scen, cfg = _floor_scenario(pid="B")
    cap = scen.config["eff"]["cart_max_units"]
    assert cap == 40
    carrier = cfg["carriers"][0]["name"]
    big = [_oline(0, carrier, 0, [[1, cap + 10]], cap + 10)]
    scen_big, _ = _floor_scenario(pid="B", orders=big)

    def decide_single(obs):
        wid = _first_picker(obs)
        if wid is None or not obs["orders"]:
            return []
        return [{"worker": wid, "task": "pick",
                 "orders": [obs["orders"][0]["id"]], "route": "s_shape"}]

    res = dc_engine.simulate_dc(scen_big, decide_single, record_trace=True,
                                policy_label="t")
    assert res["metrics"]["violations"] == 0
    assert len(_trace_events(res, "pick_end")) == 1

    pair = [_oline(0, carrier, 0, [[2, 30]], 30),
            _oline(1, carrier, 0, [[3, 30]], 30)]
    scen_pair, _ = _floor_scenario(pid="B", orders=pair)

    def decide_batch(obs):
        wid = _first_picker(obs)
        if wid is None or len(obs["orders"]) < 2:
            return []
        return [{"worker": wid, "task": "pick",
                 "orders": sorted(o["id"] for o in obs["orders"][:2]),
                 "route": "s_shape"}]

    res2 = dc_engine.simulate_dc(scen_pair, decide_batch,
                                 record_trace=True, policy_label="t")
    assert res2["metrics"]["violations"] >= 1
    assert _trace_events(res2, "pick_end") == []


# --------------------------------------------------------------------------
# Printed route
# --------------------------------------------------------------------------

def test_printed_route():
    scen, cfg = _floor_scenario()
    skus = [5, 2, 8]
    carrier = cfg["carriers"][0]["name"]
    orders = [_oline(0, carrier, 0, [[s, 1] for s in skus], 3)]
    scen, _ = _floor_scenario(orders=orders)
    scen.config["print_rank"] = {5: 0, 2: 1, 8: 2}

    def decide(obs):
        wid = _first_picker(obs)
        if wid is None or not obs["orders"]:
            return []
        return [{"worker": wid, "task": "pick",
                 "orders": [obs["orders"][0]["id"]], "route": "printed"}]

    res = dc_engine.simulate_dc(scen, decide, record_trace=True,
                                policy_label="t")
    assert res["metrics"]["policy_errors"] == 0
    got = [int(e["sku"]) for e in _trace_events(res, "pick_line")]
    assert got == [5, 2, 8]


# --------------------------------------------------------------------------
# Pace and size
# --------------------------------------------------------------------------

@pytest.mark.parametrize("pid,expect_aisles",
                         [("A", 10), ("B", 12), ("C", 8), ("D", 8)])
def test_pace_and_size(pid, expect_aisles):
    from opsr.dc.programs import PROGRAMS_DC
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
    from opsr.policy.sandbox import load_policy
    cfg = fc.preset_config(pid)
    spec = DCScenarioSpec.from_dict(fc.floor_to_spec(cfg))
    scen = make_dc_scenario(spec)
    decide = load_policy(PROGRAMS_DC["template"])  # TEMPLATE_DC override
    t0 = time.time()
    res = dc_engine.simulate_dc(scen, decide, record_trace=True,
                                policy_label="t")
    dt = time.time() - t0
    assert dt < 3.0
    payload = dc_anim.build_dc_payload(res["trace"], "t")
    assert len(json.dumps(payload)) < 3_000_000
    assert len(payload["layout"]["aisle_x"]) == expect_aisles


# --------------------------------------------------------------------------
# Anim-2 keys
# --------------------------------------------------------------------------

def test_anim2_keys():
    scen, cfg = _floor_scenario(pid="B")
    from opsr.dc.programs import PROGRAMS_DC
    from opsr.policy.sandbox import load_policy
    decide = load_policy(PROGRAMS_DC["template"])
    res = dc_engine.simulate_dc(scen, decide, record_trace=True,
                                policy_label="t")
    assert res["trace"]["schema"] == "opsr-dc-trace-2"
    p = dc_anim.build_dc_payload(res["trace"], "t")
    assert p["kind"] == "opsr-dc-anim-2"
    K = dc_anim.ANIM2_KEYS
    for k in K["top"]:
        assert k in p, k
    for k in K["layout"]:
        assert k in p["layout"], k
    for w in p["workers"]:
        for k in K["worker"]:
            assert k in w, k
    for t in p["trucks"]:
        for k in K["truck"]:
            assert k in t, k
    assert p["v2"] is True
    assert p["clock0"] == pytest.approx(
        float(res["trace"]["meta"]["clock0"]))
    # truck cutoff is load close (departs - 10) taken from the meta
    for t in p["trucks"]:
        assert t["cutoff"] == pytest.approx(t["departs"] - 10.0)
    # real units on the order rows
    assert all(r[4] > 0 for r in p["orders"])
    assert all(len(r) == 9 for r in p["pick_lines"])
    assert all(len(r) == 4 for r in p["breaks"])
    assert all(k in ("break", "meal") for r in p["breaks"] for k in [r[3]])
    assert len(p["items"]) == len(scen.config["v2"]["items"])
    assert len(p["bin_skus"]) == len(p["layout"]["bins"])
    assert len(p["bin_picks"]) == len(p["layout"]["bins"])
    assert sum(p["bin_picks"]) == len(p["pick_lines"])
    assert len(p["order_ext"]) == len(p["orders"])
    assert len(p["order_truck"]) == len(p["orders"])
    assert len(p["order_items"]) == len(p["orders"])
    assert p["zones"] is None or set(p["zones"]) == {
        "bounds", "names", "worker_zone"}


def test_anim1_unchanged_for_trace1():
    from tests.test_dc_anim import _simtiny
    res, _sc = _simtiny()
    assert res["trace"]["schema"] == "opsr-dc-trace-1"
    p = dc_anim.build_dc_payload(res["trace"], "tiny")
    assert p["kind"] == "opsr-dc-anim-1"
    assert "v2" not in p
    if p["pick_lines"]:
        assert all(len(r) == 4 for r in p["pick_lines"])
    if p["breaks"]:
        assert all(len(r) == 3 for r in p["breaks"])


# --------------------------------------------------------------------------
# Fairness: identical orders / people / handling across policies
# --------------------------------------------------------------------------

def test_fairness_across_policies():
    from opsr.dc.programs import FIFO_DC, TEMPLATE_DC
    from opsr.policy.sandbox import load_policy
    seen: dict[str, dict] = {}

    def run(name, source):
        scen, _cfg = _floor_scenario()
        captured: dict = {}
        base = load_policy(source)

        def decide(obs):
            if not captured:
                captured["orders"] = [
                    (o["id"], o["arrival"], o["units"],
                     [(ln["sku"], ln["slot"], ln["qty"])
                      for ln in o["lines"]]) for o in obs["orders"]]
                captured["people"] = [
                    (w["id"], sorted(w["skills"].items()), w["speed"])
                    for w in obs["workers"]]
                captured["handling"] = {
                    k: obs["config"][k] for k in
                    ("walk_m_per_min", "pick_line_min", "pick_unit_min",
                     "tour_setup_min", "drop_min") if k in obs["config"]}
                captured["route_methods"] = list(
                    obs["config"]["route_methods"])
            return base(obs)

        dc_engine.simulate_dc(scen, decide, record_trace=False,
                              policy_label=name)
        seen[name] = captured

    run("fifo", FIFO_DC)
    run("template", TEMPLATE_DC)
    assert seen["fifo"]["orders"] == seen["template"]["orders"]
    assert seen["fifo"]["people"] == seen["template"]["people"]
    assert seen["fifo"]["handling"] == seen["template"]["handling"]


# --------------------------------------------------------------------------
# Regression guard
# --------------------------------------------------------------------------

def test_regression_zero_differences():
    out = subprocess.run(
        [sys.executable, "scripts/regress_engine.py", "--check",
         "results/engine_regress.json"],
        cwd=str(ROOT), capture_output=True, text=True, timeout=600)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "zero differences" in out.stdout


def test_regression_check_lets_floats_differ_only_in_their_last_digits():
    import importlib.util
    spec = importlib.util.spec_from_file_location("regress_engine", ROOT / "scripts" / "regress_engine.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    saved = [2.4546036453305, {"n": 3, "ok": True, "rate": 0.5, "err": None}]
    other_platform = [2.4546036453305016, dict(saved[1])]
    assert mod.compare(saved, other_platform, "k") == (
        [], ["k[0]: 2.4546036453305016, saved 2.4546036453305"])
    assert mod.compare(saved, other_platform, "k", exact=True)[0] == [
        "difference in k[0]: 2.4546036453305016, expected 2.4546036453305"]
    for changed in ([saved[0] * (1 + 1e-9), saved[1]], [saved[0], dict(saved[1], n=4)],
                    [saved[0], dict(saved[1], ok=False)], [saved[0], dict(saved[1], ok=1)],
                    [saved[0], dict(saved[1], err="boom")], [saved[0], dict(saved[1], more=1)],
                    [saved[0], dict(saved[1], n=3 + 1e-13)]):
        assert mod.compare(saved, changed, "k")[0], changed
        assert mod.compare(changed, saved, "k")[0], changed
    # an int matches the same number as a float, as == did, but not with exact=True
    as_float = [saved[0], dict(saved[1], n=3.0)]
    assert mod.compare(saved, as_float, "k") == ([], [])
    assert mod.compare(saved, as_float, "k", exact=True)[0] == [
        "difference in k[1].n: 3.0, expected 3"]
