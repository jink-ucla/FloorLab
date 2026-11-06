"""Picker zones (LAB-ZONES): split orders across zones, zone-pure tours."""
import copy

import pytest

from opsr.dc.anim import build_dc_payload
from opsr.dc.engine import simulate_dc
from opsr.dc.programs import FIFO_DC, TEMPLATE_DC, WAVE_DC
from opsr.dc.scenarios import (DCScenarioSpec, assign_zone_pickers,
                               equal_zones, is_dedicated_picker,
                               is_flex_picker, make_dc_scenario,
                               normalize_zones, zone_of_aisle)
from opsr.lab import analysis as lab_analysis
from opsr.lab import config as lab_config
from opsr.policy.sandbox import load_policy

Z2 = [16]
Z3 = [10, 21]


def _spec(zones=None, demand=0.15, family="normal", seed=5,
          layout="classic_1block_U", extra=None):
    over = {"demand_multiplier": demand}
    if zones is not None:
        over["zones"] = list(zones)
    over.update(extra or {})
    return DCScenarioSpec(family, seed, layout, over)


def _run(source, spec, trace=True):
    scenario = make_dc_scenario(spec)
    out = simulate_dc(scenario, load_policy(source), record_trace=trace,
                      policy_label="t")
    return scenario, out


def _payload(out, label="t"):
    assert out["trace"] is not None
    return build_dc_payload(out["trace"], label)


# -- null zones: byte-identical --------------------------------------------------

def test_null_zones_byte_identical():
    import hashlib
    import json as _json

    def _digest(scenario):
        workers = [(w.id, round(w.speed, 6), sorted(w.skills.items()),
                    w.break_group) for w in scenario.workers]
        return hashlib.sha256(_json.dumps(
            {"w": workers, "a": sorted(scenario.absent),
             "n": len(scenario.orders),
             "s": sorted((k, v["sku"]) for k, v in scenario.slots.items())},
            sort_keys=True).encode()).hexdigest()[:16]

    plain = make_dc_scenario(_spec())
    nulled = make_dc_scenario(_spec(None))
    assert "zones" not in plain.config["eff"]
    assert "zones" not in nulled.config["eff"]
    assert _digest(plain) == _digest(nulled)
    r0 = simulate_dc(plain, load_policy(TEMPLATE_DC))
    r1 = simulate_dc(nulled, load_policy(TEMPLATE_DC))
    assert r0["metrics"] == r1["metrics"]
    assert r0["reward"] == r1["reward"]


def test_bad_zones_rejected():
    for bad in ([], [0], [32], [5, 5], [16, 10], ["11"], [None]):
        with pytest.raises(ValueError):
            make_dc_scenario(_spec(bad))
    with pytest.raises(ValueError):
        make_dc_scenario(DCScenarioSpec("normal", 5, "twoblock_U",
                                        {"zones": [20]}))  # 20 aisles


# -- helpers ---------------------------------------------------------------------

def test_zone_helpers():
    assert normalize_zones(None, 32) is None
    assert normalize_zones([11, 22], 32) == [11, 22]
    assert zone_of_aisle([11, 22], 0) == 0
    assert zone_of_aisle([11, 22], 10) == 0
    assert zone_of_aisle([11, 22], 11) == 1
    assert zone_of_aisle([11, 22], 30) == 2
    assert equal_zones(32, 1) == []
    assert equal_zones(32, 2) == [16]
    assert equal_zones(10, 3) == [3, 6]
    split = assign_zone_pickers([f"W{i:02d}" for i in range(1, 11)], 3)
    assert [len(split[z]) for z in range(3)] == [4, 3, 3]
    assert split[0][0] == "W01"  # roster order kept
    split = assign_zone_pickers(["W01", "W02"], 3)
    assert [len(split[z]) for z in range(3)] == [1, 1, 0]
    assert assign_zone_pickers([], 3) == {0: [], 1: [], 2: []}


# -- config ------------------------------------------------------------------------

def test_config_zones_to_spec_and_depot_fix():
    cfg = lab_config.default_floor_config()
    assert cfg["zones"] is None
    spec = lab_config.to_spec(cfg)
    assert "zones" not in spec["overrides"]
    zoned = copy.deepcopy(cfg)
    zoned["zones"] = [11, 22]
    assert lab_config.to_spec(zoned)["overrides"]["zones"] == [11, 22]
    # Depot "right" is gone: the geometry treats it as left, misleading users.
    bad = copy.deepcopy(cfg)
    bad["layout"] = dict(cfg["layout"], depot="right")
    with pytest.raises(ValueError, match="depot"):
        lab_config.validate_config(bad)
    for depot in ("left", "center"):
        ok = copy.deepcopy(cfg)
        ok["layout"] = dict(cfg["layout"], depot=depot)
        assert lab_config.validate_config(ok)["layout"]["depot"] == depot
    assert lab_config.bounds()["layout"]["depot"] == ["left", "center"]


# -- policies run unchanged with zones ----------------------------------------------

POLICIES = {"fifo": FIFO_DC, "wave": WAVE_DC, "template": TEMPLATE_DC}


@pytest.mark.parametrize("name", ["fifo", "wave", "template"])
def test_policies_run_with_zones(name):
    scenario, out = _run(POLICIES[name], _spec(Z3), trace=False)
    metrics = out["metrics"]
    assert metrics["n_orders_due"] > 100
    assert metrics["policy_errors"] == 0
    assert metrics["violations"] == 0
    assert (metrics["n_orders_due"] == metrics["n_on_time"]
            + metrics["n_late"] + metrics["n_unshipped"])


def test_ai_runs_with_zones():
    # The AI rules are a result of the AI search, which is not in the repository.
    if not lab_config.AI_BEST_PATH.is_file():
        pytest.skip("%s missing" % lab_config.AI_BEST_PATH.relative_to(
            lab_config.ROOT).as_posix())
    source, _label = lab_config.resolve_policy("ai")
    _scenario, out = _run(source, _spec(Z2), trace=False)
    metrics = out["metrics"]
    assert metrics["n_orders_due"] > 100
    assert metrics["policy_errors"] == 0
    assert (metrics["n_orders_due"] == metrics["n_on_time"]
            + metrics["n_late"] + metrics["n_unshipped"])


def _zone_assignment(scenario, bounds):
    present_ded = [w.id for w in scenario.workers
                   if w.id not in scenario.absent
                   and is_dedicated_picker(w.skills)]
    amap = {}
    for z, ids in assign_zone_pickers(present_ded,
                                      len(bounds) + 1).items():
        for wid in ids:
            amap[wid] = z
    flex = {w.id for w in scenario.workers
            if w.id not in scenario.absent and is_flex_picker(w.skills)}
    return amap, flex


def _small_zone_payload():
    scenario, out = _run(TEMPLATE_DC, _spec(Z3, demand=0.3))
    return scenario, _payload(out)


def test_no_picker_walks_other_zone_aisles():
    scenario, payload = _small_zone_payload()
    amap, flex = _zone_assignment(scenario, Z3)
    aisle_x = [float(x) for x in payload["layout"]["aisle_x"]]
    cross_y = [float(y) for y in payload["layout"]["cross_y"]]
    wid_of = [w["id"] for w in payload["workers"]]
    checked = 0
    for pick in payload["picks"]:
        wid = wid_of[pick[0]]
        if wid in flex or wid not in amap:
            continue
        wz = amap[wid]
        path = [list(p) for p in pick[4]]
        for (_t0, x0, y0), (_t1, x1, y1) in zip(path, path[1:]):
            if abs(x1 - x0) > 0.02:
                continue  # cross-aisle leg: allowed anywhere
            aisle = next((a for a, ax in enumerate(aisle_x)
                          if abs(x0 - ax) <= 0.02 and abs(x1 - ax) <= 0.02),
                         None)
            if aisle is None:
                continue
            inside = any(cross_y[b] < y0 < cross_y[b + 1]
                         and cross_y[b] < y1 < cross_y[b + 1]
                         for b in range(len(cross_y) - 1))
            if not inside:
                continue  # depot / cross-aisle dwell: allowed
            checked += 1
            assert zone_of_aisle(Z3, aisle) == wz, (wid, aisle, wz)
    assert checked > 0  # the check actually saw aisle legs


def test_multi_zone_orders_pack_after_all_parts_arrive():
    _scenario, payload = _small_zone_payload()
    tours_by_row: dict[int, list] = {}
    for pick in payload["picks"]:
        for row in pick[3]:
            tours_by_row.setdefault(int(row), []).append(
                (float(pick[1]), float(pick[2])))
    multi = {row: tours for row, tours in tours_by_row.items()
             if len(tours) > 1}
    assert multi, "expected split multi-zone orders on a 3-zone day"
    pack_start: dict[int, float] = {}
    for pack in payload["packs"]:
        row = int(pack[4])
        pack_start[row] = min(pack_start.get(row, float("inf")),
                             float(pack[1]))
    for row, tours in multi.items():
        consolidated = max(end for _, end in tours)
        assert row in pack_start, f"split order {row} never packed"
        assert pack_start[row] + 1e-6 >= consolidated


def test_every_order_accounted_for():
    _scenario, payload = _small_zone_payload()
    analysis = lab_analysis.analyse(payload)
    totals = analysis["totals"]
    metrics = payload["metrics"]
    assert (totals["n_orders_due"] == totals["n_on_time"] + totals["n_late"]
            + totals["n_unshipped"] == metrics["n_orders_due"])
    late = analysis["late_causes"]
    assert (sum(late["counts"].values()) == late["n_late_unshipped"]
            == totals["n_late"] + totals["n_unshipped"])
    assert "waiting for its other zone parts" in late["counts"]


def test_zone_late_cause_classification():
    payload = {
        "orders": [[0, 0.0, 0, 0, 2], [1, 0.0, 0, 0, 1]],
        "olife": [[0.0, 300.0, -1.0, -1.0, -1.0, -1, -1.0, 0],
                  [0.0, 50.0, -1.0, -1.0, -1.0, -1, -1.0, 0]],
        "trucks": [{"id": "T1", "departs": 240.0, "cutoff": 225.0}],
        "picks": [[0, 0.0, 100.0, [0], [], "s_shape"],
                  [1, 150.0, 300.0, [0], [], "s_shape"],
                  [0, 0.0, 50.0, [1], [], "s_shape"]],
        "slot_dark": [],
    }
    late = lab_analysis._late_causes(payload)
    assert late["counts"]["waiting for its other zone parts"] == 1
    assert late["n_late_unshipped"] == 2


def test_small_day_compare_1v3_zones():
    _s1, out1 = _run(TEMPLATE_DC, _spec(None), trace=True)
    _s3, out3 = _run(TEMPLATE_DC, _spec(Z3), trace=True)
    a = lab_analysis.analyse(_payload(out1, "one-zone"))
    b = lab_analysis.analyse(_payload(out3, "three-zone"))
    for totals in (a["totals"], b["totals"]):
        assert totals["walking_km"] > 0
        assert 0.0 <= totals["on_time_rate"] <= 1.0
        assert totals["cost_per_order"] > 0
    comp = lab_analysis.compare(a, b)
    assert comp["sentences"]


# -- suggest -------------------------------------------------------------------------

def test_suggest_zone_candidates():
    from opsr.lab import suggest as lab_suggest

    cfg = lab_config.default_floor_config()
    edits = [c["edit"] for c in lab_suggest.fixed_candidates(cfg)
             if "zones" in c["edit"]]
    assert {"zones": [16]} in edits
    assert {"zones": [10, 21]} in edits
    for cand in lab_suggest.fixed_candidates(cfg):
        if "zones" in cand["edit"]:
            assert cand["kind"] == "zones", cand
            assert isinstance(cand["title"], str) and cand["title"], cand
    splits = [c["title"] for c in lab_suggest.fixed_candidates(cfg)
              if "zones" in c["edit"]]
    assert any("2 picker zones" in title for title in splits)
    for edit in edits:
        lab_config.apply_patch(cfg, edit)
    cfg2 = lab_config.apply_patch(cfg, {"zones": [16]})
    nudges = sorted(c["edit"]["zones"] for c in
                    lab_suggest.fixed_candidates(cfg2) if "zones" in c["edit"])
    assert [14] in nudges and [18] in nudges
    for edit in ({"zones": zones} for zones in nudges):
        lab_config.apply_patch(cfg2, edit)


# -- geometry --------------------------------------------------------------------------

def test_geometry_zone_outlines():
    from opsr.studio.server import lab_geometry

    layout = lab_config.default_floor_config()["layout"]
    geom = lab_geometry(layout, None, [11, 22])
    assert geom["zone_bounds"] == [11, 22]
    zones = geom["zones"]
    assert [(z["aisle_lo"], z["aisle_hi"]) for z in zones] == [
        (0, 10), (11, 21), (22, 31)]
    assert [len(z["pickers"]) for z in zones] == [4, 3, 3]
    assert zones[0]["pickers"][0] == "W01"
    assert zones[0]["x0"] < zones[1]["x0"] < zones[2]["x0"]
    assert geom["flex"] == ["W15", "W16", "W17", "W18"]
    plain = lab_geometry(layout)
    assert plain["zones"] == [] and plain["zone_bounds"] == []
    with pytest.raises(ValueError):
        lab_geometry(layout, None, [0])
    with pytest.raises(ValueError):
        lab_geometry(layout, None, [22, 11])
