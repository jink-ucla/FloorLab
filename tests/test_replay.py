"""Tests for the animated browser replay (payloads + self-containment)."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

from opsr.replay.anim import build_payload
from opsr.replay.build import build_replay


def make_synthetic_trace() -> dict:
    """Small plausible trace with disruptions, a late order and overtime."""
    meta = {
        "scenario": "base:1",
        "family": "base",
        "seed": 1,
        "policy": "synthetic",
        "shift_end": 480.0,
        "horizon": 540.0,
        "end_time": 500.0,
        "zones": ["A", "B", "C"],
        "workers": [
            {"id": "W01", "pick_speed": 1.0, "pack_speed": 0.0},
            {"id": "W05", "pick_speed": 0.0, "pack_speed": 1.0},
            {"id": "W08", "pick_speed": 0.8, "pack_speed": 0.8},
        ],
        "stations": [{"id": "S1", "speed": 1.3}, {"id": "S2", "speed": 1.0}],
    }
    E = [
        {"t": 5, "type": "arrive", "order": 0, "zone": "A", "priority": "express", "due": 65, "n_items": 2},
        {"t": 8, "type": "arrive", "order": 1, "zone": "A", "priority": "standard", "due": 188, "n_items": 3},
        {"t": 10, "type": "arrive", "order": 2, "zone": "B", "priority": "standard", "due": 190, "n_items": 1},
        {"t": 11, "type": "pick_start", "worker": "W01", "orders": [0, 1], "zone": "A", "end": 20},
        {"t": 12, "type": "pick_start", "worker": "W08", "orders": [2], "zone": "B", "end": 18},
        {"t": 18, "type": "pick_end", "worker": "W08", "orders": [2]},
        {"t": 19, "type": "pack_start", "worker": "W05", "order": 2, "station": "S1", "end": 26},
        {"t": 20, "type": "pick_end", "worker": "W01", "orders": [0, 1]},
        {"t": 21, "type": "pack_start", "worker": "W08", "order": 0, "station": "S2", "end": 35},
        {"t": 25, "type": "station_down", "station": "S2"},
        {"t": 25, "type": "pack_abort", "worker": "W08", "order": 0, "station": "S2"},
        {"t": 26, "type": "pack_end", "worker": "W05", "order": 2, "station": "S1", "on_time": True},
        {"t": 27, "type": "pack_start", "worker": "W05", "order": 1, "station": "S1", "end": 40},
        {"t": 40, "type": "pack_end", "worker": "W05", "order": 1, "station": "S1", "on_time": True},
        {"t": 45, "type": "station_up", "station": "S2"},
        {"t": 46, "type": "pack_start", "worker": "W08", "order": 0, "station": "S2", "end": 100},
        {"t": 50, "type": "worker_leave", "worker": "W01"},
        {"t": 60, "type": "arrive", "order": 3, "zone": "C", "priority": "express", "due": 80, "n_items": 2},
        {"t": 100, "type": "pack_end", "worker": "W08", "order": 0, "station": "S2", "on_time": False},
        {"t": 101, "type": "pick_start", "worker": "W08", "orders": [3], "zone": "C", "end": 110},
        {"t": 110, "type": "pick_end", "worker": "W08", "orders": [3]},
        {"t": 111, "type": "pack_start", "worker": "W05", "order": 3, "station": "S1", "end": 130},
        {"t": 130, "type": "pack_end", "worker": "W05", "order": 3, "station": "S1", "on_time": False},
        {"t": 300, "type": "worker_return", "worker": "W01"},
        {"t": 485, "type": "arrive", "order": 4, "zone": "A", "priority": "standard", "due": 665, "n_items": 1},
        {"t": 486, "type": "pick_start", "worker": "W01", "orders": [4], "zone": "A", "end": 492},
        {"t": 492, "type": "pick_end", "worker": "W01", "orders": [4]},
        {"t": 493, "type": "pack_start", "worker": "W05", "order": 4, "station": "S1", "end": 500},
        {"t": 500, "type": "pack_end", "worker": "W05", "order": 4, "station": "S1", "on_time": True},
    ]
    snaps = [{"t": 0, "waiting_pick": 0, "waiting_pick_by_zone": {}, "waiting_pack": 0, "picking": 0,
              "packing": 0, "done": 0, "on_time": 0, "late": 0, "idle_workers": 3,
              "absent_workers": 0, "stations_down": 0}]
    metrics = {"n_orders": 5, "n_done": 5, "n_on_time": 3, "n_late": 2, "n_unfinished": 0,
               "on_time_rate": 0.6, "weighted_on_time_rate": 0.6, "overtime_ratio": 0.0,
               "operating_cost": 100.0, "violations": 0, "policy_errors": 0}
    return {"schema": "opsr-trace-1", "meta": meta, "events": E, "snapshots": snaps,
            "metrics": metrics, "reward": 0.5}


def make_large_trace(seed: int = 0, n_orders: int = 400) -> dict:
    """Deterministic 540-minute trace with ~400 orders for the size check."""
    zones = ["A", "B", "C"]
    workers = [
        {"id": "W01", "pick_speed": 1.0, "pack_speed": 0.0},
        {"id": "W02", "pick_speed": 1.0, "pack_speed": 0.0},
        {"id": "W03", "pick_speed": 1.0, "pack_speed": 0.0},
        {"id": "W04", "pick_speed": 1.0, "pack_speed": 0.0},
        {"id": "W05", "pick_speed": 0.0, "pack_speed": 1.0},
        {"id": "W06", "pick_speed": 0.0, "pack_speed": 1.0},
        {"id": "W07", "pick_speed": 0.0, "pack_speed": 1.0},
        {"id": "W08", "pick_speed": 0.8, "pack_speed": 0.8},
        {"id": "W09", "pick_speed": 0.8, "pack_speed": 0.8},
        {"id": "W10", "pick_speed": 0.8, "pack_speed": 0.8},
    ]
    stations = [
        {"id": "S1", "speed": 1.3},
        {"id": "S2", "speed": 1.0},
        {"id": "S3", "speed": 1.0},
        {"id": "S4", "speed": 0.7},
    ]
    pickers = ["W01", "W02", "W03", "W04", "W08", "W09", "W10"]
    packers = ["W05", "W06", "W07", "W08", "W09", "W10"]
    events: list[dict] = []
    for i in range(n_orders):
        arr = round(i * (440.0 / n_orders), 3)
        zone = zones[i % 3]
        due = round(arr + 180.0, 3)
        w_pick = pickers[i % len(pickers)]
        w_pack = packers[(i + 2) % len(packers)]
        st = f"S{(i % 4) + 1}"
        late = (i % 10 == 9)
        pk_end = arr + 4.0
        pack_dur = (due + 10.0 - pk_end - 0.5) if late else 5.0
        pack_end = round(pk_end + 0.5 + pack_dur, 3)
        events.append({"t": arr, "type": "arrive", "order": i, "zone": zone,
                       "priority": "standard", "due": due, "n_items": 2})
        events.append({"t": round(arr + 0.5, 3), "type": "pick_start", "worker": w_pick,
                       "orders": [i], "zone": zone, "end": pk_end})
        events.append({"t": pk_end, "type": "pick_end", "worker": w_pick, "orders": [i]})
        events.append({"t": round(pk_end + 0.5, 3), "type": "pack_start", "worker": w_pack,
                       "order": i, "station": st, "end": pack_end})
        events.append({"t": pack_end, "type": "pack_end", "worker": w_pack, "order": i,
                       "station": st, "on_time": not late})
    events.append({"t": 150.0, "type": "station_down", "station": "S1"})
    events.append({"t": 200.0, "type": "station_up", "station": "S1"})
    events.sort(key=lambda e: float(e["t"]))
    n_late = sum(1 for i in range(n_orders) if i % 10 == 9)
    meta = {"scenario": f"base:{seed}", "family": "base", "seed": seed, "policy": "bulk",
            "shift_end": 480.0, "horizon": 540.0, "end_time": 540.0, "zones": zones,
            "workers": workers, "stations": stations}
    metrics = {"n_orders": n_orders, "n_done": n_orders, "n_on_time": n_orders - n_late,
               "n_late": n_late, "n_unfinished": 0, "on_time_rate": 0.9,
               "weighted_on_time_rate": 0.9, "overtime_ratio": 0.0, "operating_cost": 100.0,
               "violations": 0, "policy_errors": 0}
    return {"schema": "opsr-trace-1", "meta": meta, "events": events,
            "snapshots": [], "metrics": metrics, "reward": 0.8}


def _payloads_of(text: str) -> list[dict]:
    m = re.search(r'<script type="application/json" id="replay-data">(.*?)</script>', text, re.S)
    assert m, "replay-data script tag missing"
    return json.loads(m.group(1))["payloads"]


def test_payload_schema_embedded(tmp_path):
    out = tmp_path / "replay.html"
    build_replay([make_synthetic_trace()], ["demo"], out)
    payloads = _payloads_of(out.read_text(encoding="utf-8"))
    assert len(payloads) == 1
    p = payloads[0]
    for key in ("label", "scenario", "policy", "shift_end", "horizon", "end_time", "zones",
                "workers", "stations", "orders", "picks", "packs", "disruptions",
                "series", "metrics", "reward", "source"):
        assert key in p, f"payload key {key} missing"
    assert p["label"] == "demo"
    assert [o[0] for o in p["orders"]] == [0, 1, 2, 3, 4]
    assert {w["kind"] for w in p["workers"]} == {"picker", "packer", "flex"}
    assert any(d[1] == "station_down" for d in p["disruptions"])
    assert any(d[1] == "worker_leave" for d in p["disruptions"])
    assert any(pk[5] == -1 for pk in p["packs"])  # the aborted pack
    assert len(p["series"]["waiting"]) == 541
    assert p["series"]["on_time"][-1] == 3
    assert p["series"]["late"][-1] == 2


def test_html_self_contained(tmp_path):
    out = tmp_path / "replay.html"
    build_replay([make_synthetic_trace()], ["demo"], out)
    text = out.read_text(encoding="utf-8")
    assert "http://" not in text and "https://" not in text and "//cdn" not in text
    assert "OpsFloor" in text
    assert "requestAnimationFrame" in text  # smooth engine, not a flipbook
    assert "op-root" in text  # engine CSS is inlined
    assert 'createElement("canvas")' in text  # floors + timeline draw on canvas
    # Static pages honour URL parameters for the screenshot tool.
    assert 'q("t"' in text and 'q("play"' in text and 'q("speed"' in text
    assert "file://" not in text


def test_replay_polish_elements(tmp_path):
    """Subtitle, overtime badge, legend, metrics, diff with collapsed runs."""
    t1 = make_synthetic_trace()
    t2 = make_large_trace(seed=7)
    src_a = "PARAMS = {}\ndef decide(obs):\n    # pick the best order\n    x = 1\n    y = 2\n    z = 3\n    w = 4\n    return []\n"
    src_b = "PARAMS = {}\ndef decide(obs):\n    # pick the best order\n    x = 1\n    y = 2\n    z = 3\n    w = 5\n    return [1]\n"
    out = tmp_path / "polish.html"
    build_replay([t1, t2], ["small", "bulk"], out, sources=[src_a, src_b])
    text = out.read_text(encoding="utf-8")
    # Subtitle names what is compared (labels + scenario).
    assert "small" in text and "bulk" in text
    assert "scenario" in text.lower()
    # OVERTIME badge and skill colours.
    assert "OVERTIME" in text
    assert "#3b82f6" in text and "#2dd4bf" in text and "#a78bfa" in text
    # Urgency + worker-kind legend.
    assert "express" in text.lower()
    assert "picker" in text and "packer" in text and "flex" in text
    # Timeline labels and metrics (clock ticks render at runtime via fmtClock).
    assert "fmtClock" in text and "Waiting over time" in text
    assert "reward" in text
    # Side-by-side diff with added/removed highlighting and collapsed runs.
    assert "Code diff" in text
    assert 'class="add"' in text and 'class="del"' in text
    assert "unchanged lines" in text
    assert "return [1]" in text


def test_sources_produce_diff(tmp_path):
    src_a = "PARAMS = {}\ndef decide(obs):\n    return []\n"
    src_b = "PARAMS = {}\ndef decide(obs):\n    return [1]\n"
    out = tmp_path / "replay.html"
    build_replay([make_synthetic_trace(), make_synthetic_trace()], ["A", "B"], out,
                 sources=[src_a, src_b])
    text = out.read_text(encoding="utf-8")
    assert "Code diff" in text
    assert "return [1]" in text


def test_three_large_traces_under_5mb(tmp_path):
    traces = [make_large_trace(seed=k) for k in (1, 2, 3)]
    out = tmp_path / "big.html"
    build_replay(traces, ["one", "two", "three"], out)
    size = out.stat().st_size
    assert size < 5 * 1024 * 1024, f"replay too big: {size}"


def test_integration_with_simulator(tmp_path):
    engine = pytest.importorskip("opsr.sim.engine")
    scenarios = pytest.importorskip("opsr.sim.scenarios")

    def decide(obs):
        taken = set()
        busy = {w["id"] for w in obs["workers"] if not w["idle"]}
        free_st = [s["id"] for s in obs["stations"] if s["up"] and not s["busy"]]
        acts = []
        for w in obs["workers"]:
            if not w["idle"] or w["id"] in busy:
                continue
            if w["pack_speed"] > 0 and obs["waiting_pack"] and free_st:
                nxt = next((o for o in obs["waiting_pack"] if o["id"] not in taken), None)
                if nxt is not None:
                    acts.append({"worker": w["id"], "task": "pack", "order": nxt["id"],
                                 "station": free_st.pop(0)})
                    taken.add(nxt["id"])
                    busy.add(w["id"])
                    continue
            if w["pick_speed"] > 0 and obs["waiting_pick"]:
                nxt = next((o for o in obs["waiting_pick"] if o["id"] not in taken), None)
                if nxt is not None:
                    acts.append({"worker": w["id"], "task": "pick", "orders": [nxt["id"]]})
                    taken.add(nxt["id"])
                    busy.add(w["id"])
        return acts

    spec = scenarios.parse_spec("base:1")
    scenario = scenarios.make_scenario(spec)
    result = engine.simulate(scenario, decide, record_trace=True, policy_label="fifo-test")
    assert result["trace"] is not None
    out = tmp_path / "sim.html"
    build_replay([result["trace"]], ["fifo"], out)
    assert out.stat().st_size > 0
    payloads = _payloads_of(out.read_text(encoding="utf-8"))
    assert payloads[0]["metrics"]["n_done"] > 0


def _check_payload_invariants(trace: dict, payload: dict) -> None:
    n_workers = len(payload["workers"])
    n_stations = len(payload["stations"])
    orders = payload["orders"]
    assert [o[0] for o in orders] == list(range(len(orders)))
    per_worker: dict[int, list] = {}
    for wi, start, end, _zi, _oids in payload["picks"]:
        assert 0 <= wi < n_workers and start <= end
        per_worker.setdefault(wi, []).append((start, end))
    for wi, start, end, si, oid, outcome in payload["packs"]:
        assert 0 <= wi < n_workers and 0 <= si < n_stations
        assert 0 <= oid < len(orders) and outcome in (1, 0, -1)
        per_worker.setdefault(wi, []).append((start, end))
    for wi, ivs in per_worker.items():
        ivs.sort()
        for (s1, e1), (s2, _e2) in zip(ivs, ivs[1:]):
            assert s2 >= e1 - 0.002, f"worker {wi} overlaps"
    metrics = trace.get("metrics", {})
    assert sum(1 for p in payload["packs"] if p[5] == 1) == metrics["n_on_time"]
    assert sum(1 for p in payload["packs"] if p[5] == 0) == metrics["n_late"]
    assert sum(1 for p in payload["packs"] if p[5] == -1) == sum(
        1 for e in trace.get("events", []) if e.get("type") == "pack_abort")
    assert len(payload["series"]["waiting"]) == payload["horizon"] + 1
    assert payload["series"]["on_time"][-1] == metrics["n_on_time"]
    assert payload["series"]["late"][-1] == metrics["n_late"]


def test_real_edf_fifo_payload_invariants(tmp_path):
    """Real-trace replay: EDF on surge:3, FIFO on station_fail:5 (aborts)."""
    engine = pytest.importorskip("opsr.sim.engine")
    scenarios = pytest.importorskip("opsr.sim.scenarios")
    programs = pytest.importorskip("opsr.policy.programs")
    sandbox = pytest.importorskip("opsr.policy.sandbox")

    traces = []
    for key, spec_name, label in (("edf", "surge:3", "EDF"), ("fifo", "station_fail:5", "FIFO")):
        spec = scenarios.parse_spec(spec_name)
        scenario = scenarios.make_scenario(spec)
        decide = sandbox.load_policy(programs.PROGRAMS[key])
        result = engine.simulate(scenario, decide, record_trace=True, policy_label=label)
        assert result["trace"] is not None
        traces.append(result["trace"])
    out = tmp_path / "real.html"
    build_replay(traces, ["EDF", "FIFO"], out,
                 sources=[programs.PROGRAMS["edf"], programs.PROGRAMS["fifo"]],
                 title="Ops Rehearsal replay real")
    assert out.stat().st_size < 5 * 1024 * 1024
    text = out.read_text(encoding="utf-8")
    assert "http://" not in text and "https://" not in text
    payloads = _payloads_of(text)
    assert len(payloads) == 2
    for tr, p in zip(traces, payloads):
        assert len(p["workers"]) == 10
        _check_payload_invariants(tr, p)


def _load_check_anim():
    path = Path("scripts/check_anim.py")
    spec = importlib.util.spec_from_file_location("check_anim", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_browser_no_errors_and_debug_state(tmp_path):
    """Load the page in headless Edge: no console errors, sane engine state."""
    pytest.importorskip("playwright.sync_api", reason="playwright unavailable")
    out = tmp_path / "browser.html"
    build_replay([make_synthetic_trace(), make_large_trace(seed=7)],
                 ["small", "bulk"], out)
    check_anim = _load_check_anim()
    try:
        failures = check_anim.check_page(out, None, (10.0, 100.0, 500.0))
    except Exception as exc:
        pytest.skip(f"browser unavailable: {exc}")
    assert not failures, f"browser checks failed: {failures[:5]}"
