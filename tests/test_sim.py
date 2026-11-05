"""Tests for the discrete-event simulator (SPEC 3)."""
from __future__ import annotations

import time

from opsr.sim import scenarios as sc
from opsr.sim.scenarios import Scenario, ScenarioSpec, make_scenario, parse_spec
from opsr.sim.engine import simulate


def fifo_decide(obs):
    """FIFO per SPEC 4.3: pack first free waiting-pack at lowest-id free station, else pick alone."""
    taken_orders: set[int] = set()
    taken_stations: set[str] = set()
    out = []
    free_stations = [s["id"] for s in sorted(obs["stations"], key=lambda s: s["id"]) if s["up"] and not s["busy"]]
    free_pack = [o["id"] for o in obs["waiting_pack"]]
    free_pick = [o["id"] for o in obs["waiting_pick"]]
    for w in sorted(obs["workers"], key=lambda w: w["id"]):
        if not w["idle"]:
            continue
        if w["pack_speed"] > 0:
            cand = [oid for oid in free_pack if oid not in taken_orders]
            st = [s for s in free_stations if s not in taken_stations]
            if cand and st:
                out.append({"worker": w["id"], "task": "pack", "order": cand[0], "station": st[0]})
                taken_orders.add(cand[0])
                taken_stations.add(st[0])
                continue
        if w["pick_speed"] > 0:
            cand = [oid for oid in free_pick if oid not in taken_orders]
            if cand:
                out.append({"worker": w["id"], "task": "pick", "orders": [cand[0]]})
                taken_orders.add(cand[0])
    return out


def test_determinism_ids_arrivals():
    s1 = make_scenario(ScenarioSpec("base", 3))
    s2 = make_scenario(ScenarioSpec("base", 3))
    assert [(o.id, o.arrival, o.due, o.zone, o.n_items) for o in s1.orders] == [
        (o.id, o.arrival, o.due, o.zone, o.n_items) for o in s2.orders
    ]
    assert [(d.time, d.kind, d.target) for d in s1.disruptions] == [
        (d.time, d.kind, d.target) for d in s2.disruptions
    ]
    s3 = make_scenario(ScenarioSpec("base", 4))
    assert [(o.arrival,) for o in s1.orders] != [(o.arrival,) for o in s3.orders]
    assert [o.id for o in s1.orders] == list(range(len(s1.orders)))
    for o in s1.orders:
        assert 0 <= o.arrival < 450
    arrs = [o.arrival for o in s1.orders]
    assert arrs == sorted(arrs)


def test_families_and_sets():
    for fam in ["base", "surge", "station_fail", "understaffed", "surge_late",
                "station_removed", "express_heavy", "absent_midshift", "zone_shift"]:
        s = make_scenario(ScenarioSpec(fam, 11))
        assert s.family == fam
    assert [s.name for s in sc.DEV] == ["base:1", "base:2", "surge:3", "surge:4",
                                        "station_fail:5", "station_fail:6",
                                        "understaffed:7", "understaffed:8"]
    assert [s.name for s in sc.HELDOUT_IID] == ["base:101", "base:102", "surge:103", "surge:104",
                                                "station_fail:105", "station_fail:106",
                                                "understaffed:107", "understaffed:108"]
    assert [s.name for s in sc.HELDOUT_SHIFT] == ["surge_late:201", "surge_late:202",
                                                  "station_removed:203", "station_removed:204",
                                                  "express_heavy:205", "express_heavy:206",
                                                  "absent_midshift:207", "absent_midshift:208",
                                                  "zone_shift:209", "zone_shift:210"]
    assert set(sc.SETS.keys()) == {"DEV", "HELDOUT_IID", "HELDOUT_SHIFT"}


def test_overrides_and_parse():
    b = make_scenario(ScenarioSpec("base", 1))
    c = make_scenario(ScenarioSpec("base", 1, {"base_rate": 0.05}))
    assert len(c.orders) < len(b.orders)
    r = make_scenario(ScenarioSpec("base", 1, {"remove_stations": ["S1"]}))
    assert ("station_down", "S1") in [(d.kind, d.target) for d in r.disruptions]
    a = make_scenario(ScenarioSpec("base", 1, {"absent_workers": ["W02"]}))
    assert ("worker_leave", "W02") in [(d.kind, d.target) for d in a.disruptions]
    for spec in sc.DEV + sc.HELDOUT_IID + sc.HELDOUT_SHIFT:
        rt = parse_spec(spec.name)
        assert rt.family == spec.family and rt.seed == spec.seed
    assert parse_spec("surge:3").family == "surge"
    d = ScenarioSpec("base", 1, {"base_rate": 0.9})
    assert d.name == "base:1+"
    assert ScenarioSpec.from_dict(d.to_dict()).to_dict() == d.to_dict()


def test_fifo_dev_zero_violations_fast_deterministic():
    for spec in sc.DEV:
        scen = make_scenario(spec)
        t0 = time.perf_counter()
        r1 = simulate(scen, fifo_decide, record_trace=True)
        dt = time.perf_counter() - t0
        assert dt < 1.5, f"{spec.name} took {dt:.3f}s"
        assert r1["metrics"]["violations"] == 0
        assert r1["metrics"]["policy_errors"] == 0
        r2 = simulate(scen, fifo_decide, record_trace=True)
        assert r1["metrics"] == r2["metrics"]
        assert r1["reward"] == r2["reward"]
        assert r1["trace"]["events"] == r2["trace"]["events"]


def test_conservation_and_trace_agreement():
    for spec in sc.DEV:
        scen = make_scenario(spec)
        r = simulate(scen, fifo_decide, record_trace=True)
        m = r["metrics"]
        assert m["n_done"] + m["n_unfinished"] == m["n_orders"]
        assert m["n_on_time"] + m["n_late"] == m["n_done"]
        ends = [e for e in r["trace"]["events"] if e["type"] == "pack_end"]
        assert len(ends) == m["n_done"]
        assert sum(1 for e in ends if e["on_time"]) == m["n_on_time"]
        assert sum(1 for e in ends if not e["on_time"]) == m["n_late"]


def _tiny_scenario(**kw):
    base_cfg = make_scenario(ScenarioSpec("base", 1)).config
    return base_cfg


def _direct_scenario(orders, disruptions, workers=None, stations=None):
    cfg = _tiny_scenario()
    from opsr.sim.scenarios import WorkerSpec, StationSpec
    w = workers if workers is not None else [WorkerSpec("W01", 1.0, 0.0), WorkerSpec("W05", 0.0, 1.0)]
    s = stations if stations is not None else [StationSpec("S2", 1.0)]
    return Scenario(name="tiny:0", family="base", seed=0, config=cfg, workers=w,
                    stations=s, orders=orders, disruptions=disruptions)


def test_feasibility_bad_actions():
    from opsr.sim.scenarios import Order, WorkerSpec, StationSpec, Disruption
    orders = [
        Order(0, 0.0, 500.0, "A", 2, "standard", 1.0, 1.0, 1.0),
        Order(1, 0.0, 500.0, "B", 2, "standard", 1.0, 1.0, 1.0),
        Order(2, 0.0, 500.0, "A", 2, "standard", 1.0, 1.0, 1.0),
    ]
    workers = [WorkerSpec("W01", 1.0, 0.0), WorkerSpec("W05", 0.0, 1.0), WorkerSpec("W08", 0.8, 0.8)]
    stations = [StationSpec("S1", 1.0), StationSpec("S2", 1.0)]

    def run_once(bad):
        called = {"n": 0}
        def decide(obs):
            called["n"] += 1
            if called["n"] == 1:
                return bad(obs)
            return []
        scen = _direct_scenario(list(orders), [], workers=workers, stations=stations)
        return simulate(scen, decide)

    # Busy worker + assigned twice in one list.
    r = run_once(lambda obs: [{"worker": "W01", "task": "pick", "orders": [0]},
                              {"worker": "W01", "task": "pick", "orders": [2]}])
    assert r["metrics"]["violations"] >= 1
    # Mixed zones.
    r = run_once(lambda obs: [{"worker": "W08", "task": "pick", "orders": [0, 1]}])
    assert r["metrics"]["violations"] >= 1
    # Too many orders.
    r = run_once(lambda obs: [{"worker": "W08", "task": "pick",
                               "orders": [0, 1, 2, 0, 1]}])
    assert r["metrics"]["violations"] >= 1
    # Too many items (16 max; use 8+8+8 via custom orders).
    big_orders = [
        Order(0, 0.0, 500.0, "A", 8, "standard", 1.0, 1.0, 1.0),
        Order(1, 0.0, 500.0, "A", 8, "standard", 1.0, 1.0, 1.0),
        Order(2, 0.0, 500.0, "A", 8, "standard", 1.0, 1.0, 1.0),
    ]
    def decide_big(obs):
        return [{"worker": "W08", "task": "pick", "orders": [0, 1, 2]}]
    scen = _direct_scenario(big_orders, [], workers=workers, stations=stations)
    assert simulate(scen, decide_big)["metrics"]["violations"] >= 1
    # Order not waiting.
    r = run_once(lambda obs: [{"worker": "W01", "task": "pick", "orders": [999]}])
    assert r["metrics"]["violations"] >= 1
    # Down station (remove S1).
    scen2 = _direct_scenario(list(orders),
                             [Disruption(0.0, "station_down", "S1")],
                             workers=workers, stations=stations)
    # First pick order 0 to waiting-pack, then try packing at down station.
    seq = {"n": 0}
    def decide_down(obs):
        seq["n"] += 1
        if seq["n"] == 1:
            return [{"worker": "W01", "task": "pick", "orders": [0]}]
        for o in obs["waiting_pack"]:
            return [{"worker": "W08", "task": "pack", "order": o["id"], "station": "S1"}]
        return []
    assert simulate(scen2, decide_down)["metrics"]["violations"] >= 1
    # Busy station: two packs same station same epoch.
    # Pack-only worker violation + garbage entries.
    r = run_once(lambda obs: [{"worker": "W01", "task": "pack", "order": 0, "station": "S1"}])
    assert r["metrics"]["violations"] >= 1
    r = run_once(lambda obs: ["garbage", None, 42])
    assert r["metrics"]["violations"] >= 1
    # Busy station double-use.
    def decide_busy_station(obs):
        # Force two packs at S2 after items are waiting-pack; use direct picks first.
        return "unused"
    # Build waiting-pack via picks then double-book station.
    st = {"n": 0}
    def decide2(obs):
        st["n"] += 1
        if st["n"] <= 2:
            # pick two batches with different workers
            acts = []
            avail = [o["id"] for o in obs["waiting_pick"]]
            idle = [w["id"] for w in obs["workers"] if w["idle"]]
            if "W01" in idle and 0 in avail:
                acts.append({"worker": "W01", "task": "pick", "orders": [0]})
            if "W08" in idle and 2 in avail:
                acts.append({"worker": "W08", "task": "pick", "orders": [2]})
            return acts
        if obs["waiting_pack"] and len(obs["waiting_pack"]) >= 2:
            oids = [o["id"] for o in obs["waiting_pack"][:2]]
            return [{"worker": "W05", "task": "pack", "order": oids[0], "station": "S2"},
                    {"worker": "W08", "task": "pack", "order": oids[1], "station": "S2"}]
        return fifo_decide(obs)
    scen3 = _direct_scenario(list(orders), [], workers=workers, stations=stations)
    assert simulate(scen3, decide2)["metrics"]["violations"] >= 1


def test_policy_raises_counted():
    scen = make_scenario(ScenarioSpec("base", 1))
    def boom(obs):
        raise RuntimeError("kaput")
    r = simulate(scen, boom)
    assert r["metrics"]["policy_errors"] > 0
    assert r["metrics"]["first_error"] is not None and "kaput" in r["metrics"]["first_error"]
    assert r["metrics"]["n_done"] + r["metrics"]["n_unfinished"] == r["metrics"]["n_orders"]


def test_disruptions():
    from opsr.sim.scenarios import Order, WorkerSpec, StationSpec, Disruption
    # Station down mid-pack aborts.
    orders = [Order(0, 0.0, 500.0, "A", 2, "standard", 1.0, 1.0, 1.0)]
    workers = [WorkerSpec("W01", 1.0, 0.0), WorkerSpec("W05", 0.0, 1.0)]
    stations = [StationSpec("S2", 1.0)]
    dis = [Disruption(5.0, "station_down", "S2"), Disruption(10.0, "station_up", "S2")]
    scen = _direct_scenario(orders, dis, workers=workers, stations=stations)
    r = simulate(scen, fifo_decide, record_trace=True)
    types = [(e["t"], e["type"]) for e in r["trace"]["events"]]
    assert any(t == "pack_abort" for _, t in types)
    assert r["metrics"]["n_done"] == 1  # retried after station recovers
    # Worker leave while busy deferred.
    dis2 = [Disruption(2.0, "worker_leave", "W01")]
    scen2 = _direct_scenario(orders, dis2, workers=workers, stations=stations)
    r2 = simulate(scen2, fifo_decide, record_trace=True)
    leaves = [e for e in r2["trace"]["events"] if e["type"] == "worker_leave"]
    assert len(leaves) == 1 and leaves[0]["t"] == 4.0  # pick 0..4 then leave
    # Absent workers never in obs.
    scen3 = make_scenario(ScenarioSpec("understaffed", 7))
    seen = {"checked": False}
    absent = {d.target for d in scen3.disruptions if d.kind == "worker_leave" and d.time == 0.0}
    assert len(absent) >= 1
    def spy(obs):
        seen["checked"] = True
        ids = {w["id"] for w in obs["workers"]}
        assert not (ids & absent), f"absent {absent} in obs"
        return fifo_decide(obs)
    simulate(scen3, spy)
    assert seen["checked"]
    # remove_stations down whole episode.
    scen4 = make_scenario(ScenarioSpec("base", 1, {"remove_stations": ["S1"]}))
    r4 = simulate(scen4, fifo_decide, record_trace=True)
    evs = r4["trace"]["events"]
    assert any(e["type"] == "station_down" and e.get("station") == "S1" for e in evs)
    assert not any(e["type"] == "station_up" and e.get("station") == "S1" for e in evs)
    assert all(s["stations_down"] >= 1 for s in r4["trace"]["snapshots"])


def test_costs_hand_computed():
    from opsr.sim.scenarios import Order, WorkerSpec, StationSpec
    orders = [
        Order(0, 0.0, 100.0, "A", 2, "standard", 1.0, 1.0, 1.0),
        Order(1, 1.0, 100.0, "A", 1, "standard", 1.0, 1.0, 1.0),
    ]
    workers = [WorkerSpec("W01", 1.0, 0.0), WorkerSpec("W05", 0.0, 1.0)]
    stations = [StationSpec("S2", 1.0)]
    scen = _direct_scenario(orders, [], workers=workers, stations=stations)
    r = simulate(scen, fifo_decide, record_trace=True)
    m = r["metrics"]
    # Hand computation: pick0 4.0 [0,4], pack0 2.3 [4,6.3], pick1 3.5 [4,7.5], pack1 1.9 [7.5,9.4].
    assert m["n_orders"] == 2 and m["n_done"] == 2 and m["n_on_time"] == 2
    assert abs(m["mean_cycle_time"] - 7.35) < 1e-9
    assert abs(m["p90_cycle_time"] - 8.4) < 1e-9
    assert abs(m["regular_cost"] - 480.0) < 1e-9
    assert abs(m["overtime_minutes"] - 0.0) < 1e-9
    assert abs(m["overtime_ratio"] - 0.0) < 1e-9
    assert abs(r["reward"] - 1.0) < 1e-9
    # Overtime case: arrival near shift end.
    orders2 = [Order(0, 479.0, 659.0, "C", 8, "standard", 1.0, 1.0, 1.0)]
    scen2 = _direct_scenario(orders2, [], workers=workers, stations=stations)
    r2 = simulate(scen2, fifo_decide)
    m2 = r2["metrics"]
    # pick (7+0.5*8)=11 [479,490]; pack (1.5+0.4*8)=4.7 [490,494.7]
    assert abs(m2["overtime_minutes"] - 24.7) < 1e-9
    assert abs(m2["regular_cost"] - 480.0) < 1e-9
    assert abs(m2["overtime_cost"] - 24.7 * 0.5 * 1.5) < 1e-9
    assert abs(m2["overtime_ratio"] - (24.7 * 0.5 * 1.5 / 480.0)) < 1e-9
    assert abs(r2["reward"] - (1.0 - 0.5 * m2["overtime_ratio"])) < 1e-9


def test_trace_schema():
    scen = make_scenario(ScenarioSpec("base", 1))
    r = simulate(scen, fifo_decide, record_trace=True)
    tr = r["trace"]
    assert tr["schema"] == "opsr-trace-1"
    assert set(tr["meta"].keys()) >= {"scenario", "family", "seed", "policy", "shift_end",
                                      "horizon", "end_time", "zones", "workers", "stations"}
    allowed = {"arrive", "pick_start", "pick_end", "pack_start", "pack_end", "pack_abort",
               "station_down", "station_up", "worker_leave", "worker_return",
               "violation", "policy_error"}
    ts = [e["t"] for e in tr["events"]]
    assert all(b >= a - 1e-9 for a, b in zip(ts, ts[1:]))
    for e in tr["events"]:
        assert e["type"] in allowed, e["type"]
        assert "t" in e
        if e["type"] == "arrive":
            assert set(e.keys()) >= {"order", "zone", "priority", "due", "n_items"}
        elif e["type"] == "pick_start":
            assert set(e.keys()) >= {"worker", "orders", "zone", "end"}
        elif e["type"] == "pick_end":
            assert set(e.keys()) >= {"worker", "orders"}
        elif e["type"] == "pack_start":
            assert set(e.keys()) >= {"worker", "order", "station", "end"}
        elif e["type"] == "pack_end":
            assert set(e.keys()) >= {"worker", "order", "station", "on_time"}
        elif e["type"] == "pack_abort":
            assert set(e.keys()) >= {"worker", "order", "station"}
    snaps = tr["snapshots"]
    assert len(snaps) >= 2
    assert abs(snaps[-1]["t"] - tr["meta"]["end_time"]) < 1e-9
    for a, b in zip(snaps, snaps[1:]):
        assert abs((b["t"] - a["t"]) - 5.0) < 1e-9 or b["t"] == tr["meta"]["end_time"]
    for s in snaps:
        assert set(s.keys()) >= {"t", "waiting_pick", "waiting_pick_by_zone", "waiting_pack",
                                 "picking", "packing", "done", "on_time", "late",
                                 "idle_workers", "absent_workers", "stations_down"}
