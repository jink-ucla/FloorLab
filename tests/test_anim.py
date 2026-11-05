"""Tests for the animation payload (opsr/replay/anim.py) on real traces."""

from __future__ import annotations

import json

import pytest

from opsr.replay.anim import build_payload, simulate_payload


def _real_trace(policy_key: str, spec_name: str, label: str) -> dict:
    engine = pytest.importorskip("opsr.sim.engine")
    scenarios = pytest.importorskip("opsr.sim.scenarios")
    programs = pytest.importorskip("opsr.policy.programs")
    sandbox = pytest.importorskip("opsr.policy.sandbox")
    spec = scenarios.parse_spec(spec_name)
    scenario = scenarios.make_scenario(spec)
    decide = sandbox.load_policy(programs.PROGRAMS[policy_key])
    result = engine.simulate(scenario, decide, record_trace=True, policy_label=label)
    assert result["trace"] is not None
    return result["trace"]


def _check_invariants(trace: dict, payload: dict) -> None:
    horizon = payload["horizon"]
    n_workers = len(payload["workers"])
    n_stations = len(payload["stations"])
    n_zones = len(payload["zones"])
    assert n_workers == 10
    assert n_stations == 4
    assert n_zones == 3

    # Every order appears exactly once, ids 0..n-1 in order.
    orders = payload["orders"]
    assert [o[0] for o in orders] == list(range(len(orders)))
    for oid, arrival, due, z, express, n_items in orders:
        assert 0 <= z < n_zones
        assert express in (0, 1)
        assert arrival <= due
        assert 1 <= n_items <= 8
        assert arrival == round(arrival, 3) and due == round(due, 3)

    # Task indices are valid and times rounded.
    for wi, start, end, zi, oids in payload["picks"]:
        assert 0 <= wi < n_workers
        assert 0 <= zi < n_zones
        assert start <= end
        assert start == round(start, 3) and end == round(end, 3)
        assert len(oids) >= 1
    for wi, start, end, si, oid, outcome in payload["packs"]:
        assert 0 <= wi < n_workers
        assert 0 <= si < n_stations
        assert 0 <= oid < len(orders)
        assert start <= end
        assert outcome in (1, 0, -1)

    # Pick and pack intervals of one worker never overlap.
    per_worker: dict[int, list] = {}
    for wi, start, end, _zi, _oids in payload["picks"]:
        per_worker.setdefault(wi, []).append((start, end))
    for wi, start, end, _si, _oid, _out in payload["packs"]:
        per_worker.setdefault(wi, []).append((start, end))
    for wi, ivs in per_worker.items():
        ivs.sort()
        for (s1, e1), (s2, _e2) in zip(ivs, ivs[1:]):
            assert s2 >= e1 - 0.002, f"worker {wi} overlaps {(s1, e1)} {(s2, _e2)}"

    # Outcome counts match the trace metrics.
    metrics = trace.get("metrics", {})
    n_on = sum(1 for p in payload["packs"] if p[5] == 1)
    n_late = sum(1 for p in payload["packs"] if p[5] == 0)
    n_abort = sum(1 for p in payload["packs"] if p[5] == -1)
    assert n_on == metrics["n_on_time"]
    assert n_late == metrics["n_late"]
    n_abort_events = sum(1 for e in trace.get("events", []) if e.get("type") == "pack_abort")
    assert n_abort == n_abort_events

    # Disruption targets are valid indices.
    for t, typ, ti in payload["disruptions"]:
        assert typ in ("station_down", "station_up", "worker_leave", "worker_return")
        if typ.startswith("station"):
            assert 0 <= ti < n_stations
        else:
            assert 0 <= ti < n_workers

    # Series: one value per minute 0..horizon, counters consistent.
    series = payload["series"]
    assert series["step"] == 1
    assert len(series["waiting"]) == horizon + 1
    assert len(series["on_time"]) == horizon + 1
    assert len(series["late"]) == horizon + 1
    assert all(w >= 0 for w in series["waiting"])
    assert series["on_time"][-1] == metrics["n_on_time"]
    assert series["late"][-1] == metrics["n_late"]
    assert series["on_time"][-1] + series["late"][-1] == metrics["n_done"]

    # Scalars mirror the trace.
    assert payload["scenario"] == trace["meta"]["scenario"]
    assert payload["reward"] == pytest.approx(float(trace.get("reward", 0.0)))
    for key in ("weighted_on_time_rate", "on_time_rate", "n_done", "n_late",
                "n_unfinished", "overtime_ratio", "operating_cost"):
        assert payload["metrics"][key] == metrics[key]

    # JSON-safe.
    json.dumps(payload)


def test_payload_edf_surge3():
    trace = _real_trace("edf", "surge:3", "EDF")
    payload = build_payload(trace, "EDF", source="src")
    assert payload["label"] == "EDF"
    assert payload["source"] == "src"
    _check_invariants(trace, payload)


def test_payload_fifo_station_fail5():
    """station_fail:5 has a station failure and pack aborts."""
    trace = _real_trace("fifo", "station_fail:5", "FIFO")
    assert any(e.get("type") == "station_down" for e in trace["events"])
    assert any(e.get("type") == "pack_abort" for e in trace["events"])
    payload = build_payload(trace, "FIFO")
    assert payload["source"] is None
    assert any(p[5] == -1 for p in payload["packs"])
    assert any(d[1] == "station_down" for d in payload["disruptions"])
    _check_invariants(trace, payload)


def test_simulate_payload_base1():
    programs = pytest.importorskip("opsr.policy.programs")
    payload = simulate_payload(programs.PROGRAMS["fifo"], "base:1", "FIFO")
    assert payload["scenario"] == "base:1"
    assert payload["source"] == programs.PROGRAMS["fifo"]
    assert len(payload["orders"]) > 0
    assert payload["metrics"]["n_done"] > 0
    json.dumps(payload)
