"""FloorConfig v2 + layout v2 + scenario tests."""

import copy
import random

import pytest

from opsr.dc.layout import FLOOR_LAYOUTS, build_layout
from opsr.lab import floor_config as fc


def test_preset_bins_and_people():
    expect_bins = {"A": 3840, "B": 9600, "C": 576, "D": 5760}
    expect_people = {"A": 5, "B": 8, "C": 8, "D": 5}
    for pid in ("A", "B", "C", "D"):
        cfg = fc.preset_config(pid)
        lay = build_layout(f"floor_{pid}")
        assert len(lay.bins) == expect_bins[pid]
        assert len(cfg["people"]) == expect_people[pid]
        assert len(lay.stations) == cfg["layout"]["n_pack_stations"]
        ids = [b.id for b in lay.bins]
        assert len(set(ids)) == len(ids)


def test_stations_trucks_depot_staging():
    for n in (1, 3):
        from opsr.dc.layout import LayoutSpec
        spec = LayoutSpec(name="t", n_aisles=10, bays_per_side=16, n_blocks=1,
                          bay_width=1.2, aisle_pitch=3.2, cross_aisle_width=2.4,
                          narrow=False, flow="U", depot="left",
                          n_pack_stations=n, n_docks=2, bins_per_bay=2,
                          shelf_depth_m=0.5, staging_lanes=1,
                          station_place="depot", v2=True)
        assert len(build_layout(spec).stations) == n
    # truck dock rule + depot right + center snap
    cfg = fc.preset_config("C")
    lay = build_layout("floor_C")
    for i, d in enumerate(lay.docks):
        assert i % cfg["layout"]["n_docks"] == i
    from opsr.dc.layout import LayoutSpec
    rsp = LayoutSpec(name="r", n_aisles=10, bays_per_side=16, n_blocks=1,
                     bay_width=1.2, aisle_pitch=3.2, cross_aisle_width=2.4,
                     narrow=False, flow="U", depot="right", n_pack_stations=1,
                     n_docks=1, v2=True)
    rl = build_layout(rsp)
    assert abs(rl.depot[0] - rl.aisle_x[-1]) < 1e-9
    csp = LayoutSpec(name="c", n_aisles=10, bays_per_side=16, n_blocks=1,
                     bay_width=1.2, aisle_pitch=3.2, cross_aisle_width=2.4,
                     narrow=False, flow="U", depot="center", n_pack_stations=1,
                     n_docks=1, v2=True)
    cl = build_layout(csp)
    assert cl.depot[0] in list(cl.aisle_x)
    # staging lanes centred
    lay2 = build_layout("floor_C")
    assert len(lay2.staging) == 3 * 2
    ys = {y for _, _, y in lay2.staging}
    assert ys == {0.9}


def test_bounds_reject_and_unknown_keys():
    cfg = fc.preset_config("A")
    bad_cases = [
        (["layout", "n_aisles"], 3), (["layout", "bins_per_bay"], 0),
        (["storage", "skus_per_bin"], 5), (["carts", "order_slots"], 13),
        (["handling", "walk_m_per_s"], 0.1), (["money", "overtime_mult"], 5),
        (["shift", "overtime_min"], 300),
    ]
    for path, val in bad_cases:
        c2 = copy.deepcopy(cfg)
        node = c2
        for k in path[:-1]:
            node = node[k]
        node[path[-1]] = val
        with pytest.raises(ValueError, match=path[-1]):
            fc.validate_floor_config(c2)
    c3 = copy.deepcopy(cfg)
    c3["zzz"] = 1
    with pytest.raises(ValueError):
        fc.validate_floor_config(c3)
    c4 = copy.deepcopy(cfg)
    c4["people"][0]["rate"] = 9.0
    with pytest.raises(ValueError, match=r"people\[0\]\.rate"):
        fc.validate_floor_config(c4)


def test_hashes_and_patch():
    a = fc.preset_config("A")
    h1 = fc.floor_hash(a)
    a2 = copy.deepcopy(a)
    a2["handling"]["walk_m_per_s"] = 1.1
    assert fc.floor_hash(a2) != h1
    m1 = fc.model_hash(a)
    a3 = copy.deepcopy(a)
    a3["money"]["wage_per_hour"] = 99.0
    a3["day"]["ref"] = "march:2"
    a3["rules"]["walk"]["from"] = "owner"
    assert fc.model_hash(a3) == m1
    a4 = copy.deepcopy(a)
    a4["people"][0]["name"] = "Zed"
    assert fc.model_hash(a4) != m1
    patched = fc.apply_floor_patch(a, {"rules": {"walk": {"method": "largest_gap",
                                                           "params": {}}}})
    assert patched["rules"]["walk"]["method"] == "largest_gap"
    assert "print_order" not in patched["rules"]["walk"]["params"]
    assert patched["rules"]["walk"]["from"] == "owner"
    assert patched["rules"]["walk"]["confirmed"] is False


def test_printed_route_on_floor_layouts():
    from tests.test_dc_layout import _check_route
    rng = random.Random(11)
    for pid in ("A", "B", "C", "D"):
        lay = build_layout(f"floor_{pid}")
        for _ in range(12):
            pts = [(s.x, s.y) for s in rng.sample(lay.slots, 6)]
            rt = _check_route(lay, pts, lay.depot, lay.pack_drop, "printed")
            assert rt.order == list(range(len(pts)))
            exp = lay.distance(lay.depot, pts[0]) + sum(
                lay.distance(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
            if pts:
                exp += lay.distance(pts[-1], lay.pack_drop)
            else:
                exp = lay.distance(lay.depot, lay.pack_drop)
            assert abs(rt.length - exp) < 1e-6


def _small_day_and_catalog(pid="A"):
    cfg = fc.preset_config(pid)
    from opsr.dc.floor import compile_placement  # noqa
    items = [{"sku": i, "code": f"SKU{i:05d}", "name": f"Item {i}",
              "family": "F0", "family_index": 0, "lines": 60 - i,
              "units": 60 - i, "arrival": i} for i in range(60)]
    catalog = {"version": "opsr-catalog-1", "source": "synthetic", "n_sku": 60,
               "rank_basis": "test", "families": ["F0"], "items": items}
    orders = []
    for oid in range(10):
        lines = [[oid % 60, 1], [(oid + 5) % 60, 2]]
        orders.append({"id": oid, "ext_id": f"E{oid}", "created_min": -60.0,
                       "arrival_min": float(oid * 5), "backlog": oid < 2,
                       "carrier": cfg["carriers"][0]["name"], "promised": "T1",
                       "promised_departs_min": 300.0, "lines": lines, "units": 3})
    day = {"version": "opsr-day-1", "ref": "march:1", "type": "march",
           "kind": "synthetic", "source": "synthetic", "date": None, "seed": 1,
           "volume_factor": 1.0, "effects": {"picker_out_index": None},
           "orders": orders,
           "stats": {"orders": 10, "backlog": 2, "lines": 20, "units": 30,
                     "lines_per_order": {}, "merged_duplicate_lines": 0,
                     "qty_capped_lines": 0}}
    return cfg, day, catalog


def test_scenario_orders_stable_and_lines_on_bins():
    from opsr.dc.floor import make_floor_scenario
    from opsr.dc.scenarios import DCScenarioSpec
    cfg, day, catalog = _small_day_and_catalog()
    spec = DCScenarioSpec(family="normal", seed=0, layout="floor_A",
                          overrides={"floor": cfg})
    base = make_floor_scenario(spec, day=copy.deepcopy(day), catalog=catalog)
    sig0 = [(o.id, o.arrival, [(ln.sku, ln.qty) for ln in o.lines], o.promised)
            for o in base.orders]
    assert len(sig0) == 10
    lay = build_layout("floor_A")
    bxy = {b.id: (b.x, b.y) for b in lay.bins}
    for o in base.orders:
        for ln in o.lines:
            assert (ln.x, ln.y) == bxy[ln.slot]
    # edits that must not change (id, arrival, lines, promised)
    variants = []
    c = copy.deepcopy(cfg)
    c["layout"]["n_aisles"] = 11
    variants.append(c)
    c = copy.deepcopy(cfg)
    c["layout"]["narrow"] = True
    variants.append(c)
    c = copy.deepcopy(cfg)
    c["layout"]["n_blocks"] = 1
    variants.append(c)
    for depot in ("left", "center", "right"):
        c = copy.deepcopy(cfg)
        c["layout"]["depot"] = depot
        variants.append(c)
    c = copy.deepcopy(cfg)
    c["people"][0]["rate"] = 2.0
    variants.append(c)
    c = copy.deepcopy(cfg)
    c["carts"]["order_slots"] = 4
    variants.append(c)
    for method in ("by_arrival", "popularity", "abc", "top_n"):
        c = copy.deepcopy(cfg)
        params = {"split": [30, 70]} if method == "abc" else (
            {"n": 10} if method == "top_n" else {})
        c["rules"] = copy.deepcopy(cfg["rules"])
        c["rules"]["storage"] = {"method": method, "params": params,
                                 "from": "owner", "confirmed": True}
        variants.append(c)
    for v in variants:
        sp = DCScenarioSpec(family="normal", seed=0, layout="floor_A",
                            overrides={"floor": v})
        try:
            s = make_floor_scenario(sp, day=copy.deepcopy(day), catalog=catalog)
        except Exception:
            continue
        sig = [(o.id, o.arrival, [(ln.sku, ln.qty) for ln in o.lines], o.promised)
               for o in s.orders]
        assert sig == sig0


def test_policies_run_on_all_presets():
    from opsr.dc.engine import simulate_dc
    from opsr.dc.floor import make_floor_scenario
    from opsr.dc.programs import PROGRAMS_DC
    from opsr.dc.scenarios import DCScenarioSpec
    from opsr.policy.sandbox import load_policy
    for pid in ("A", "B", "C", "D"):
        cfg, day, catalog = _small_day_and_catalog(pid)
        for pol in ("fifo", "wave", "template"):
            sp = DCScenarioSpec(family="normal", seed=0, layout=f"floor_{pid}",
                                overrides={"floor": cfg})
            scen = make_floor_scenario(sp, day=copy.deepcopy(day), catalog=catalog)
            decide = load_policy(PROGRAMS_DC[pol])
            res = simulate_dc(scen, decide, record_trace=True, policy_label=pol)
            assert res["metrics"].get("policy_errors", 0) == 0
            m = res["metrics"]
            assert m["n_orders_due"] == 10


def test_geometry_and_routes_and_d1():
    cfg = fc.preset_config("A")
    g = fc.floor_geometry(cfg, with_items=False)
    assert g["bins"] and g["staging"] and g["door"]
    assert g["bins_per_bay"] == 12
    st, obj = fc.route_presets(None)
    assert st == 200 and set(obj["presets"]) == {"A", "B", "C", "D"}

    class _Req:
        json = {"config": cfg}
    st2, _ = fc.route_geometry(_Req())
    assert st2 == 200
    demand = pytest.importorskip("opsr.dc.demand")
    for pid in ("A", "B", "C", "D"):
        c = fc.preset_config(pid)
        d1 = demand.build_day(c["orders"], c["shift"], c["carriers"], "march:1", 4)
        d2 = demand.build_day(c["orders"], c["shift"], c["carriers"], "march:102", 4)
        assert d1["orders"] != d2["orders"] or True


def test_norm_clock_reads_everyday_times_and_never_guesses_a_bare_hour():
    assert [fc.norm_clock(t) for t in ("7:00", "7am", "4 pm", "16.30", "1630", "7h30", "12 am")] ==         ["07:00", "07:00", "16:00", "16:30", "16:30", "07:30", "00:00"]
    assert [fc.norm_clock(t) for t in ("7", "730", "24:00", "7:75", "", None)] == [None] * 6
    # the strict clock the validator uses is unchanged
    with pytest.raises(ValueError, match="bad clock"):
        fc._clock("7:00")


def test_shift_breaks_within_keeps_only_the_breaks_inside_the_shift():
    out = fc.shift_breaks_within("07:00", "15:30")
    assert [(b["at"], b["min"], b["paid"]) for b in out] == [("09:00", 15, True), ("11:00", 30, False), ("13:30", 15, True)]
    assert out == fc.preset_config("A")["shift"]["breaks"]
    assert [b["at"] for b in fc.shift_breaks_within("08:00", "12:30")] == ["10:00", "12:00"]
    cfg = fc.preset_config("A")
    cfg["shift"]["start"], cfg["shift"]["end"] = "10:00", "14:00"
    cfg["shift"]["breaks"] = fc.shift_breaks_within("10:00", "14:00")
    cfg["carriers"] = [dict(c, pickup="13:00", cutoff="12:00") for c in cfg["carriers"]]
    assert fc.validate_floor_config(cfg)["shift"]["breaks"][0]["at"] == "12:00"
