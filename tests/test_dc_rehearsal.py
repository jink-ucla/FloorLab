"""Tests for DC rehearsal and playbooks (SPEC_DC section 10)."""
from __future__ import annotations

import json
import os

from opsr.dc.playbook import approve, build_playbooks, reject
from opsr.dc.rehearsal import (FALLBACK_DC_SOURCE, evaluate_cells,
                               percentile, pick_recommended_cell, rehearse,
                               rep_seeds, rerank_saved_report, save_report,
                               staffing_cells, staffing_overrides, summarise)


def tiny_spec(**kw):
    spec = {"family": "normal", "seed": 7,
            "layout": "classic_1block_U",
            "overrides": {"daily_volume": 40}}
    spec.update(kw)
    return spec


def test_percentile_maths():
    assert percentile([], 50) == 0.0
    assert percentile([3.0], 90) == 3.0
    assert percentile([0.0, 10.0], 50) == 5.0
    assert percentile([0.0, 10.0, 20.0], 50) == 10.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 25) == 1.75
    assert summarise([])["n"] == 0
    assert summarise([1.0, 2.0])["mean"] == 1.5


def _cell(pickers, packers, p10_on=0.99, p90_on=0.995, p90_un=0.001,
          p50_cost=5.0):
    return {
        "pickers": pickers, "packers": packers,
        "summary": {
            "on_time_rate": {"p10": p10_on, "p50": p10_on, "p90": p90_on},
            "unshipped_rate": {"p90": p90_un},
            "cost_per_order": {"p50": p50_cost},
        },
    }


def test_recommendation_rule_synthetic():
    cells = [_cell(8, 3, 0.97, 0.995, 0.001, 4.0),
             _cell(9, 3, 0.985, 0.995, 0.008, 4.5),
             _cell(10, 4, 0.995, 0.999, 0.001, 5.0)]
    best, meets = pick_recommended_cell(cells)
    assert meets
    assert (best["pickers"], best["packers"]) == (10, 4)
    cells = [_cell(8, 3, 0.90, 0.99, 0.002, 4.0),
             _cell(9, 3, 0.95, 0.99, 0.001, 4.5)]
    best, meets = pick_recommended_cell(cells)
    assert not meets
    assert (best["pickers"], best["packers"]) == (9, 3)


def test_recommendation_uses_p10_not_p90():
    """A cell with P90 on-time >= 98 % but P10 < 98 % must not qualify."""
    optimistic = _cell(8, 3, p10_on=0.96, p90_on=0.995, p90_un=0.001,
                       p50_cost=4.0)
    solid = _cell(10, 4, p10_on=0.985, p90_on=0.999, p90_un=0.001,
                  p50_cost=5.0)
    best, meets = pick_recommended_cell([optimistic, solid])
    assert meets
    assert (best["pickers"], best["packers"]) == (10, 4)
    # Optimistic cell alone: fails the gate despite its P90 passing.
    best, meets = pick_recommended_cell([optimistic])
    assert not meets
    # Unshipped gate still applies (P90 unshipped rate <= 0.5 %).
    leaky = _cell(9, 3, p10_on=0.99, p90_on=0.999, p90_un=0.02,
                  p50_cost=4.0)
    best, meets = pick_recommended_cell([leaky, solid])
    assert meets
    assert (best["pickers"], best["packers"]) == (10, 4)


def test_recommendation_fallback_ranks_by_p10_then_cost():
    """Fallback is best available by P10 on-time, then cheapest P50 cost."""
    low = _cell(8, 3, p10_on=0.90, p90_on=0.999, p90_un=0.02, p50_cost=3.0)
    mid = _cell(9, 3, p10_on=0.95, p90_on=0.999, p90_un=0.02, p50_cost=9.0)
    best, meets = pick_recommended_cell([low, mid])
    assert not meets
    # mid wins on P10 despite a higher P90-identical optimistic tail and
    # a higher cost: P90 must not decide the fallback order.
    assert (best["pickers"], best["packers"]) == (9, 3)


def test_rep_seeds_deterministic():
    first = rep_seeds({"seed": 101}, 5)
    assert first == rep_seeds({"seed": 101}, 5)
    assert len(set(first)) == 5
    assert rep_seeds({"seed": 102}, 5) != first


def test_staffing_overrides_shape():
    base = {}
    over = staffing_overrides(base, {"pickers": 8, "packers": 3})
    assert over["roster_remove"] == ["W09", "W10", "W14"]
    assert "absent" not in over
    assert "extra_workers" not in over
    over = staffing_overrides(base, {"pickers": 8, "packers": 5})
    assert over["roster_remove"] == ["W09", "W10"]
    assert "absent" not in over
    assert len(over["extra_workers"]) == 1
    assert over["extra_workers"][0]["speed"] == 0.85
    over = staffing_overrides(base, {"pickers": 12, "packers": 6})
    assert "roster_remove" not in over
    assert "absent" not in over
    assert len(over["extra_workers"]) == 4
    assert all(t["speed"] == 0.85 for t in over["extra_workers"])
    pick_temps = [t for t in over["extra_workers"]
                  if t["skills"].get("pick", 0) > 0]
    pack_temps = [t for t in over["extra_workers"]
                  if t["skills"].get("pack", 0) > 0]
    assert len(pick_temps) == 2 and len(pack_temps) == 2
    over = staffing_overrides(base, {"pickers": 10, "packers": 4})
    assert over == {}
    kept = staffing_overrides({"absent": ["W03"]},
                              {"pickers": 8, "packers": 3})
    assert kept["absent"] == ["W03"]
    assert kept["roster_remove"] == ["W09", "W10", "W14"]


def test_tiny_rehearsal_staffing_grid_cells():
    spec = tiny_spec()
    spec["overrides"] = {"daily_volume": 30}
    report = rehearse(spec, FALLBACK_DC_SOURCE, n_reps=2,
                      staffing={"pickers": (8, 9), "packers": (3, 4)},
                      procs=1, label="fallback_dc")
    assert len(report["staffing_grid"]) == 4
    seen = set()
    for cell in report["staffing_grid"]:
        seen.add((cell["pickers"], cell["packers"]))
        assert {"summary", "trucks", "bottlenecks"} <= set(cell)
        assert {"p10", "p50", "p90", "mean"} <= set(
            cell["summary"]["on_time_rate"])
    assert seen == {(8, 3), (8, 4), (9, 3), (9, 4)}
    assert report["recommendation"] is not None


def test_tiny_rehearsal_end_to_end(tmp_path):
    report = rehearse(tiny_spec(), FALLBACK_DC_SOURCE, n_reps=2,
                      staffing={"pickers": (10, 10), "packers": (3, 4)},
                      procs=1, label="fallback_dc")
    assert report["n_reps"] == 2
    assert len(report["rep_seeds"]) == 2
    base = report["base"]
    assert base["n"] == 2
    for key in ("on_time_rate", "n_unshipped", "overtime_hours",
                "cost_per_order", "lines_per_picker_hour"):
        assert {"p10", "p50", "p90", "mean"} <= set(
            base["summary"][key])
    assert set(base["trucks"]) >= {"T1", "T2", "T3", "T4"}
    assert {"utilisation", "pack_queue_peak", "congestion_top_segments",
            "stockout_blocked_order_min"} <= set(base["bottlenecks"])
    assert len(base["queue_by_tod"]) == 19
    assert len(report["staffing_grid"]) == 2
    assert report["recommendation"] is not None
    assert report["recommendations"]
    paths = save_report(report, str(tmp_path))
    assert os.path.isfile(paths["json"])
    assert os.path.isfile(paths["html"])
    html = open(paths["html"], encoding="utf-8").read()
    assert "<svg" in html and "http" not in html.replace(
        "http-equiv", "").replace("charset", "")


def test_rehearsal_determinism():
    first = rehearse(tiny_spec(), FALLBACK_DC_SOURCE, n_reps=2,
                     staffing={"pickers": (10, 10), "packers": (3, 3)},
                     procs=1)
    second = rehearse(tiny_spec(), FALLBACK_DC_SOURCE, n_reps=2,
                      staffing={"pickers": (10, 10), "packers": (3, 3)},
                      procs=1)
    assert json.dumps(first, sort_keys=True) == json.dumps(
        second, sort_keys=True)


def test_evaluate_cells_metrics_only(tmp_path):
    from opsr.dc.scenarios import DCScenarioSpec

    specs = [DCScenarioSpec("normal", 5000 + i, "classic_1block_U",
                            {"daily_volume": 20}).to_dict()
             for i in range(2)]
    entries = evaluate_cells(FALLBACK_DC_SOURCE, specs, procs=1,
                             want_detail=False)
    assert len(entries) == 2
    assert entries[0]["metrics"]["violations"] == 0
    assert "detail" not in entries[0]


def test_playbook_build_mock_and_approvals(tmp_path):
    from opsr.search.llm import MockClient
    from opsr.dc.rehearsal import (DC_PARAM_BOUNDS_FALLBACK,
                                   FALLBACK_DC_SOURCE)

    reply = ("- keep base policy\n```python\n" + FALLBACK_DC_SOURCE
             + "\n```")
    llm = MockClient(seed=0, responses=[reply],
                     template_source=FALLBACK_DC_SOURCE,
                     param_bounds=dict(DC_PARAM_BOUNDS_FALLBACK))
    out = str(tmp_path / "playbooks")
    payload = build_playbooks(["normal"], FALLBACK_DC_SOURCE, llm,
                              budget=1, dev_seeds=[1], eval_seeds=[2],
                              out=out,
                              overrides={"daily_volume": 30}, procs=1)
    assert len(payload["playbooks"]) == 1
    entry = payload["playbooks"][0]
    assert entry["family"] == "normal"
    assert {"base", "revised", "delta"} <= set(entry["kpi"])
    assert entry["approval"]["status"] == "pending"
    assert os.path.isfile(entry["revised_policy_path"])
    stored = json.load(open(os.path.join(out, "playbooks.json"),
                            encoding="utf-8"))
    assert stored["playbooks"][0]["family"] == "normal"
    first = approve("normal", by="supervisor", note="good delta", out=out)
    assert first["status"] == "approved" and first["by"] == "supervisor"
    second = reject("normal", by="supervisor", note="changed mind", out=out)
    assert second["status"] == "rejected"
    log = os.path.join(out, "approvals.jsonl")
    lines = [line for line in open(log, encoding="utf-8")
             if line.strip()]
    assert len(lines) == 2  # append-only: both decisions kept
    assert json.loads(lines[0])["status"] == "approved"
    assert json.loads(lines[1])["status"] == "rejected"
    stored = json.load(open(os.path.join(out, "playbooks.json"),
                            encoding="utf-8"))
    assert stored["playbooks"][0]["approval"]["status"] == "rejected"


def test_staffing_cells_count():
    assert staffing_cells(None) == []
    cells = staffing_cells({"pickers": (8, 9), "packers": (3, 4)})
    assert len(cells) == 4
    assert cells[0] == {"pickers": 8, "packers": 3}


def test_congestion_matches_engine_metric():
    """Path-derived congestion waits must agree with the engine metric.

    Pick handling appears as stationary path dwells; it must not be counted
    as congestion (wide layouts have no blocking, so ~0 is expected).
    """
    from opsr.dc.engine import simulate_dc
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
    from opsr.dc.rehearsal import trace_detail
    from opsr.policy.sandbox import load_policy

    decide = load_policy(FALLBACK_DC_SOURCE)
    for layout, volume in (("classic_1block_U", 60),
                           ("narrow_1block_U", 200)):
        spec = DCScenarioSpec("normal", 11, layout,
                              {"daily_volume": volume})
        out = simulate_dc(make_dc_scenario(spec), decide,
                          record_trace=True)
        detail = trace_detail(out["trace"], layout_name=layout)
        total = sum(detail["congestion_by_segment"].values())
        metric = float(out["metrics"].get("congestion_wait_min", 0.0))
        assert total == metric or abs(total - metric) <= 1e-6 * max(
            1.0, metric)
        if layout == "classic_1block_U":
            assert total == 0.0


def test_playbook_kpi_reward_and_controllable(tmp_path):
    """FIXES5: kpi reward comes from top-level reward; controllable kept."""
    from opsr.dc.playbook import KPI_KEYS, _kpi_means

    assert "controllable_cost_per_order" in KPI_KEYS
    assert "reward" in KPI_KEYS
    eval_res = {"reward": -1.25,
                "metrics_mean": {"on_time_rate": 0.8,
                                 "cost_per_order": 2.0,
                                 "controllable_cost_per_order": 0.4,
                                 "n_unshipped": 5.0,
                                 "reward": 999.0}}
    kpi = _kpi_means(eval_res)
    assert kpi["reward"] == -1.25  # top-level, not metrics_mean
    assert kpi["controllable_cost_per_order"] == 0.4


def test_playbook_build_records_reward_and_controllable(tmp_path):
    """FIXES6: kpi reward/controllable match an independent dc evaluation."""
    from opsr.search.llm import MockClient
    from opsr.dc.rehearsal import (DC_PARAM_BOUNDS_FALLBACK,
                                   FALLBACK_DC_SOURCE)
    from opsr.dc.scenarios import DCScenarioSpec
    from opsr.search.evaluate import evaluate_source

    reply = ("- keep base policy\n```python\n" + FALLBACK_DC_SOURCE
             + "\n```")
    llm = MockClient(seed=0, responses=[reply],
                     template_source=FALLBACK_DC_SOURCE,
                     param_bounds=dict(DC_PARAM_BOUNDS_FALLBACK))
    out = str(tmp_path / "playbooks")
    payload = build_playbooks(["normal"], FALLBACK_DC_SOURCE, llm,
                              budget=1, dev_seeds=[1], eval_seeds=[2],
                              out=out,
                              overrides={"daily_volume": 30}, procs=1)
    entry = payload["playbooks"][0]
    for side in ("base", "revised"):
        assert "controllable_cost_per_order" in entry["kpi"][side]
        assert "reward" in entry["kpi"][side]
    # Independent re-evaluation on the same eval specs (tiny: one seed).
    eval_specs = [DCScenarioSpec("normal", 2, "classic_1block_U",
                                 {"daily_volume": 30}).to_dict()]
    with open(entry["revised_policy_path"], encoding="utf-8") as handle:
        revised_source = handle.read()
    base_ev = evaluate_source(FALLBACK_DC_SOURCE, eval_specs, procs=1,
                              timeout_s=600.0, env="dc")
    rev_ev = evaluate_source(revised_source, eval_specs, procs=1,
                             timeout_s=600.0, env="dc")
    assert base_ev.get("ok") and rev_ev.get("ok")
    for side, ev in (("base", base_ev), ("revised", rev_ev)):
        assert abs(entry["kpi"][side]["reward"] -
                   float(ev["reward"])) <= 1e-9
        viol = float((ev.get("metrics_mean", {}) or {}).get(
            "violations", 0.0))
        expected = -float(ev["reward"]) - 0.01 * min(viol, 100)
        assert abs(entry["kpi"][side]["controllable_cost_per_order"] -
                   expected) <= 1e-9
    delta = entry["kpi"]["delta"]
    assert abs(delta["controllable_cost_per_order"] -
               (entry["kpi"]["revised"]["controllable_cost_per_order"] -
                entry["kpi"]["base"]["controllable_cost_per_order"])) < 1e-9


def test_rescore_keeps_approvals(tmp_path):
    """FIXES5: rescore rewrites kpi blocks but leaves approvals alone."""
    from opsr.search.llm import MockClient
    from opsr.dc.playbook import rescore_playbooks
    from opsr.dc.rehearsal import (DC_PARAM_BOUNDS_FALLBACK,
                                   FALLBACK_DC_SOURCE)

    reply = ("- keep base policy\n```python\n" + FALLBACK_DC_SOURCE
             + "\n```")
    llm = MockClient(seed=0, responses=[reply],
                     template_source=FALLBACK_DC_SOURCE,
                     param_bounds=dict(DC_PARAM_BOUNDS_FALLBACK))
    out = str(tmp_path / "playbooks")
    build_playbooks(["normal"], FALLBACK_DC_SOURCE, llm,
                    budget=1, dev_seeds=[1], eval_seeds=[2],
                    out=out, overrides={"daily_volume": 30}, procs=1)
    approve("normal", by="supervisor", note="ok", out=out)
    before = json.load(open(os.path.join(out, "playbooks.json"),
                            encoding="utf-8"))
    assert before["playbooks"][0]["approval"]["status"] == "approved"
    rescored = rescore_playbooks(out, [2], procs=1)
    entry = rescored["playbooks"][0]
    assert entry["approval"]["status"] == "approved"
    assert entry["approval"]["by"] == "supervisor"
    for side in ("base", "revised"):
        assert "reward" in entry["kpi"][side]
        assert "controllable_cost_per_order" in entry["kpi"][side]
    log_lines = [line for line in open(os.path.join(out, "approvals.jsonl"),
                                       encoding="utf-8") if line.strip()]
    assert len(log_lines) == 1  # rescore does not append decisions


def _synthetic_report():
    """Minimal saved-report dict with a stale recommendation on purpose."""
    base_summary = {
        "on_time_rate": {"p10": 0.96, "p50": 0.97, "p90": 0.99,
                         "mean": 0.97},
        "n_unshipped": {"p10": 0.0, "p50": 1.0, "p90": 4.0, "mean": 1.5},
        "unshipped_rate": {"p10": 0.0, "p50": 0.001, "p90": 0.004,
                           "mean": 0.001},
        "overtime_hours": {"p10": 0.0, "p50": 0.0, "p90": 0.0, "mean": 0.0},
        "cost_per_order": {"p10": 4.0, "p50": 4.5, "p90": 5.0, "mean": 4.5},
        "lines_per_picker_hour": {"p10": 10.0, "p50": 12.0, "p90": 14.0,
                                  "mean": 12.0},
    }
    base = {
        "n": 4,
        "summary": base_summary,
        "rep_on_time_rate": [0.96, 0.97, 0.97, 0.98],
        "trucks": {},
        "bottlenecks": {
            "utilisation": {"pick": {"p50": 0.5}, "pack": {"p50": 0.5}},
            "pack_queue_peak": {"p50": 3.0},
            "pack_queue_peak_t_p50": 100.0,
            "pack_queue_peak_clock_p50": "07:40",
            "congestion_total_min": 0.0,
            "congestion_top_segments": [],
            "stockout_blocked_order_min": {"p50": 0.0},
            "stockout_top_slots": [],
        },
        "queue_by_tod": [],
    }
    grid = [
        _cell(8, 3, p10_on=0.96, p90_on=0.995, p90_un=0.001, p50_cost=4.0),
        _cell(10, 4, p10_on=0.985, p90_on=0.999, p90_un=0.001, p50_cost=5.0),
    ]
    return {
        "spec": {"family": "normal", "seed": 7,
                 "layout": "classic_1block_U", "overrides": {}},
        "policy_label": "synthetic",
        "n_reps": 4,
        "rep_seeds": [7000, 7001, 7002, 7003],
        "staffing_request": {"pickers": (8, 10), "packers": (3, 4)},
        "base": base,
        "staffing_grid": grid,
        # Stale on purpose: points at the optimistic cheap cell.
        "recommendation": {"pickers": 8, "packers": 3,
                           "meets_target": True},
        "recommendations": ["stale line"],
    }


def test_rerank_saved_report_rewrites_json_and_html(tmp_path):
    report = _synthetic_report()
    paths = save_report(report, str(tmp_path))
    assert os.path.isfile(paths["json"])
    # Overwrite the recommendation with the stale one (save keeps it).
    stored = json.load(open(paths["json"], encoding="utf-8"))
    assert stored["recommendation"] == {"pickers": 8, "packers": 3,
                                        "meets_target": True}
    updated = rerank_saved_report(paths["json"])
    assert updated["recommendation"] == {"pickers": 10, "packers": 4,
                                         "meets_target": True}
    assert any("P10 on-time" in line
               for line in updated["recommendations"])
    assert any("P90 unshipped rate" in line
               for line in updated["recommendations"])
    assert any("on-time >= 98 % on 90 % of days" in line
               for line in updated["recommendations"])
    reread = json.load(open(paths["json"], encoding="utf-8"))
    assert reread["recommendation"] == updated["recommendation"]
    assert reread["recommendations"] == updated["recommendations"]
    html = open(paths["html"], encoding="utf-8").read()
    assert "P10 on-time" in html
    assert "P90 unshipped rate" in html
    assert "on-time &gt;= 98 % on 90 % of days" in html
    assert "P90 on-time" not in html


def test_rerank_saved_report_missing_p10_raises(tmp_path):
    report = _synthetic_report()
    del report["staffing_grid"][0]["summary"]["on_time_rate"]["p10"]
    # Write the JSON directly: save_report would render HTML first and
    # fail there, so bypass it to exercise rerank_saved_report itself.
    json_path = os.path.join(str(tmp_path), "synthetic_missing_p10.json")
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(report, handle)
    try:
        rerank_saved_report(json_path)
    except ValueError as exc:
        assert "p10" in str(exc).lower()
    else:
        raise AssertionError("expected ValueError for missing P10 on-time")
