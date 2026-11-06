"""FloorLab backend tests: config, layouts, slotting, crew, analysis, rules."""
import copy

import pytest

from opsr.lab import analysis as lab_analysis
from opsr.lab import config as lab_config
from opsr.lab import rules as lab_rules


def _base_config(**over):
    cfg = lab_config.default_floor_config()
    for key, value in over.items():
        cfg[key] = copy.deepcopy(value)
    return cfg


# -- config validation --------------------------------------------------------

def test_config_defaults_use_preset():
    spec = lab_config.to_spec(lab_config.default_floor_config())
    assert spec["layout"] == "classic_1block_U"
    assert spec["overrides"] == {}
    assert spec["family"] == "normal" and spec["seed"] == 101


def test_config_bounds_rejected():
    bad_layouts = [
        {"n_aisles": 3}, {"n_aisles": 41}, {"bays_per_side": 7},
        {"bays_per_side": 61}, {"n_blocks": 0}, {"n_blocks": 4},
        {"depot": "up"}, {"n_pack_stations": 0}, {"n_pack_stations": 9},
        {"n_docks": 0}, {"n_docks": 7}, {"flow": "X"}, {"narrow": "yes"},
        {"nope": 1},
    ]
    for patch in bad_layouts:
        layout = _base_config()["layout"]
        layout.update(patch)
        with pytest.raises(ValueError):
            lab_config.validate_config(_base_config(layout=layout))
    for crew in ({"pickers": -1, "packers": 4, "flex": 4},
                 {"pickers": 31, "packers": 4, "flex": 4},
                 {"pickers": 10, "packers": 13, "flex": 4},
                 {"pickers": 10, "packers": 4, "flex": 9}):
        with pytest.raises(ValueError):
            lab_config.validate_config(_base_config(crew=crew))
    with pytest.raises(ValueError):
        lab_config.validate_config(_base_config(
            day={"family": "nope", "seed": 101, "demand": 1.0}))
    with pytest.raises(ValueError):
        lab_config.validate_config(_base_config(
            day={"family": "normal", "seed": 101, "demand": 2.5}))
    with pytest.raises(ValueError):
        lab_config.validate_config(_base_config(policy="nope"))
    with pytest.raises(ValueError):
        lab_config.validate_config(_base_config(best_seller_frac=1.5))
    with pytest.raises(ValueError):
        lab_config.validate_config(_base_config(zones=[22, 11]))
    with pytest.raises(ValueError):
        lab_config.validate_config(_base_config(zones=[0]))
    with pytest.raises(ValueError):
        lab_config.validate_config(_base_config(zones=[32]))
    with pytest.raises(ValueError):
        lab_config.validate_config(_base_config(
            policy_params={"route_method_idx": 9}))
    # Error messages name the field.
    with pytest.raises(ValueError, match="n_aisles"):
        lab_config.validate_config(_base_config(
            layout={**_base_config()["layout"], "n_aisles": 3}))
    with pytest.raises(ValueError, match="crew.flex"):
        lab_config.validate_config(_base_config(
            crew={"pickers": 10, "packers": 4, "flex": 9}))


def test_zones_valid_but_ignored_by_engine():
    cfg = _base_config(zones=[11, 22])
    norm = lab_config.validate_config(cfg)
    assert norm["zones"] == [11, 22]
    assert lab_config.to_spec(cfg)["overrides"]["zones"] == [11, 22]


def test_policy_params_validated_and_applied():
    cfg = _base_config(policy_params={"route_method_idx": 4})
    spec = lab_config.to_spec(cfg)
    assert spec["overrides"] == {}
    src, _label = lab_config.resolve_policy("template",
                                             {"route_method_idx": 4})
    assert '"route_method_idx": 4' in src or "'route_method_idx': 4" in src


# -- layouts ------------------------------------------------------------------

def test_preset_equal_layout_keeps_preset_name():
    from opsr.dc.layout import LAYOUTS

    for name in ("classic_1block_U", "twoblock_U", "classic_1block_I",
                 "narrow_1block_U", "wide_3block_center"):
        spec = LAYOUTS[name]
        cfg = _base_config(layout={
            "n_aisles": spec.n_aisles, "bays_per_side": spec.bays_per_side,
            "n_blocks": spec.n_blocks, "depot": spec.depot,
            "n_pack_stations": spec.n_pack_stations, "n_docks": spec.n_docks,
            "narrow": spec.narrow, "flow": spec.flow,
            "bay_width": spec.bay_width, "aisle_pitch": spec.aisle_pitch,
            "cross_aisle_width": spec.cross_aisle_width})
        assert lab_config.to_spec(cfg)["layout"] == name


def test_custom_layout_round_trip_and_geometry():
    from opsr.dc.anim import _layout_geometry
    from opsr.dc.layout import build_layout
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario

    cfg = _base_config(layout={**_base_config()["layout"], "n_aisles": 12,
                               "bays_per_side": 40, "n_blocks": 2})
    spec = lab_config.to_spec(cfg)
    assert spec["layout"].startswith("custom:")
    scenario = make_dc_scenario(DCScenarioSpec.from_dict(spec))
    assert len(scenario.slots) == 12 * 2 * 40
    geom = _layout_geometry(spec["layout"])
    assert geom["name"] == spec["layout"]
    assert len(geom["slots"]) == len(scenario.slots)
    assert geom["depot"] and geom["stations"] and geom["docks"]
    # Same fields give the same string; build_layout caches it.
    assert lab_config.to_spec(cfg)["layout"] == spec["layout"]
    assert build_layout(spec["layout"]) is build_layout(spec["layout"])


# -- best-seller area ----------------------------------------------------------

def _scenario_slots(cfg):
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario

    scenario = make_dc_scenario(
        DCScenarioSpec.from_dict(lab_config.to_spec(cfg)))
    return scenario


def test_best_seller_null_unchanged_and_one_equals_velocity():
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario

    base = _base_config(day={"family": "normal", "seed": 7, "demand": 1.0})
    plain = make_dc_scenario(DCScenarioSpec("normal", 7, "classic_1block_U"))
    assert (_scenario_slots(base).sku_to_slot == plain.sku_to_slot)
    velo = _scenario_slots(_base_config(
        day={"family": "normal", "seed": 7, "demand": 1.0},
        best_seller_frac=1.0)).sku_to_slot
    assert velo == plain.sku_to_slot


def test_best_seller_zero_equals_random():
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario

    zero = _scenario_slots(_base_config(
        day={"family": "normal", "seed": 7, "demand": 1.0},
        best_seller_frac=0.0)).sku_to_slot
    random_spec = make_dc_scenario(DCScenarioSpec(
        "normal", 7, "classic_1block_U", {"slotting": "random"}))
    assert zero == random_spec.sku_to_slot


def test_best_seller_quarter_nearest_slots():
    from opsr.dc.layout import build_layout

    cfg = _base_config(day={"family": "normal", "seed": 7, "demand": 1.0},
                       best_seller_frac=0.25)
    scenario = _scenario_slots(cfg)
    lay = build_layout("classic_1block_U")
    depot = tuple(lay.depot)
    nearest = sorted(lay.slots,
                     key=lambda s: lay.distance(depot, (s.x, s.y)))[:500]
    nearest_ids = {s.id for s in nearest}
    top_ids = {scenario.sku_to_slot[k] for k in range(500)}
    assert top_ids == nearest_ids


# -- crew ---------------------------------------------------------------------

def test_crew_mapping():
    assert lab_config.crew_overrides(
        {"pickers": 10, "packers": 4, "flex": 4}) == {}
    over = lab_config.crew_overrides({"pickers": 8, "packers": 4, "flex": 3})
    assert over["roster_remove"] == ["W09", "W10", "W18"]
    assert "extra_workers" not in over
    over = lab_config.crew_overrides({"pickers": 12, "packers": 5, "flex": 6})
    assert over.get("roster_remove", []) == []
    extras = over["extra_workers"]
    assert len(extras) == 2 + 1 + 2
    assert all(e["speed"] == 0.85 for e in extras)
    flex_extras = [e for e in extras
                   if e["skills"].get("replenish", 0) > 0]
    assert len(flex_extras) == 2
    spec = lab_config.to_spec(_base_config(
        crew={"pickers": 8, "packers": 5, "flex": 5}))
    assert spec["overrides"]["roster_remove"] == ["W09", "W10"]
    assert len(spec["overrides"]["extra_workers"]) == 2  # 1 pack + 1 flex


# -- analysis ------------------------------------------------------------------

def _small_payload(policy_source, demand_mult=0.15, family="short_staffed",
                 overrides=None):
    from opsr.dc.anim import build_dc_payload
    from opsr.dc.engine import simulate_dc
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
    from opsr.policy.sandbox import load_policy

    over = {"demand_multiplier": demand_mult}
    over.update(overrides or {})
    spec = DCScenarioSpec(family, 5, "classic_1block_U", over)
    scenario = make_dc_scenario(spec)
    out = simulate_dc(scenario, load_policy(policy_source),
                      record_trace=True, policy_label="t")
    return build_dc_payload(out["trace"], "t"), scenario


def test_analysis_small_day():
    from opsr.dc.programs import TEMPLATE_DC

    payload, _scenario = _small_payload(TEMPLATE_DC)
    metrics = payload["metrics"]
    analysis = lab_analysis.analyse(payload)
    totals = analysis["totals"]
    # Totals agree with the payload metrics.
    for key in ("n_orders_due", "n_on_time", "n_late", "n_unshipped",
                "on_time_rate", "lines_per_picker_hour", "overtime_hours",
                "cost_per_order", "controllable_cost_per_order",
                "congestion_wait_min", "stockout_blocked_order_min"):
        assert totals[key] == pytest.approx(metrics[key]), key
    assert totals["walking_km"] > 0
    # Time-use shares sum to 1 per role (shares are rounded to 4 decimals).
    for role, block in analysis["time_use"].items():
        assert sum(block["shares"].values()) == pytest.approx(1.0, abs=2e-3), \
            role
        assert set(block["shares"]) == {"walking", "picking", "packing",
                                        "replenishing", "waiting", "break",
                                        "absent"}
    # Late-cause counts equal late plus unshipped.
    late = analysis["late_causes"]
    assert (sum(late["counts"].values()) == late["n_late_unshipped"]
            == totals["n_late"] + totals["n_unshipped"])
    assert set(late["counts"]) == set(lab_analysis.CAUSES)
    # Heat + timeline shapes.
    assert all(isinstance(v, float) for v in analysis["heat"].values())
    timeline = analysis["timeline"]
    assert (len(timeline["shipped_on_time"])
            == len(timeline["shipped_late"])
            == len(timeline["walking_km"])
            == len(timeline["cost"]) == payload["horizon"] + 1)
    assert timeline["shipped_on_time"][-1] == totals["n_on_time"]
    assert timeline["walking_km"][-1] == pytest.approx(totals["walking_km"],
                                                       rel=0.05)


def test_analysis_has_late_causes_when_late():
    from opsr.dc.programs import FIFO_DC

    # Two pickers on a 588-order day: fast but late enough to classify.
    payload, _scenario = _small_payload(
        FIFO_DC, demand_mult=0.3, family="normal",
        overrides={"roster_remove": ["W%02d" % i for i in range(3, 11)]})
    analysis = lab_analysis.analyse(payload)
    totals = analysis["totals"]
    assert totals["n_late"] + totals["n_unshipped"] > 0
    late = analysis["late_causes"]
    assert (sum(late["counts"].values()) == late["n_late_unshipped"]
            == totals["n_late"] + totals["n_unshipped"])
    assert any(late["examples"].values())


def test_compare_sentences():
    from opsr.dc.programs import FIFO_DC, TEMPLATE_DC

    pa, _ = _small_payload(FIFO_DC)
    pb, _ = _small_payload(TEMPLATE_DC)
    comp = lab_analysis.compare(lab_analysis.analyse(pa),
                                lab_analysis.analyse(pb))
    assert comp["sentences"] and comp["summary"] == comp["sentences"][0]
    assert all(isinstance(s, str) and any(ch.isdigit() for ch in s)
               for s in comp["sentences"])
    assert "delta_b_minus_a" in comp["diffs"]["cost_per_order"]


def _fake_analysis(cost, late, unshipped, on_time, overtime, walk_km,
                   orders_per_trip, metres_per_item, items_per_hour,
                   crowded_min, restock_min, wait_min):
    """Minimal analysis dict for compare() classification tests."""
    return {
        "totals": {
            "n_orders_due": 1000, "n_on_time": 0, "n_late": late,
            "n_unshipped": unshipped, "on_time_rate": on_time,
            "walking_km": walk_km, "lines_per_picker_hour": items_per_hour,
            "overtime_hours": overtime, "cost_per_order": cost,
            "controllable_cost_per_order": cost,
            "congestion_wait_min": crowded_min,
            "stockout_blocked_order_min": restock_min,
            "total_cost": 0.0, "regular_cost": 0.0, "overtime_cost": 0.0,
            "penalty_cost": 0.0,
        },
        "measured": {"orders_per_trip": orders_per_trip,
                     "metres_per_line": metres_per_item},
        "time_use": {"picker": {"minutes": {
            "walking": 0.0, "picking": 0.0, "packing": 0.0,
            "replenishing": 0.0, "waiting": wait_min, "break": 0.0,
            "absent": 0.0}}},
        "late_causes": {"counts": {}, "examples": {}, "by_truck": {},
                        "n_late_unshipped": late + unshipped},
    }


def test_compare_better_worse_split():
    import re

    fa = _fake_analysis(10.0, 400, 50, 0.55, 20.0, 50.0, 1.0, 40.0,
                        10.0, 100.0, 100.0, 500.0)
    fb = _fake_analysis(7.41, 60, 11, 0.93, 5.0, 30.0, 3.0, 20.0,
                        15.0, 50.0, 1488.0, 300.0)
    comp = lab_analysis.compare(fa, fb)
    assert comp["headline"] == (
        "Over the full day, B costs $2.59 less per order and leaves "
        "379 fewer orders late or unshipped.")
    assert comp["summary"] == comp["sentences"][0]
    assert comp["better"] and comp["worse"]
    assert comp["sentences"] == comp["better"] + comp["worse"]
    # Cheaper-but-more-restocking: the restock wait is worse, never better.
    assert any("restocked" in s for s in comp["worse"])
    assert not any("restocked" in s for s in comp["better"])
    # Idle time is spare capacity, not a cost: a neutral capacity note,
    # never a better/worse sentence (B waited 200 fewer minutes here).
    assert not any("waiting for work" in s
                   for s in comp["better"] + comp["worse"])
    assert "fewer minutes with nothing to do" in comp["capacity"]
    assert "spare capacity" in comp["capacity"]
    assert "from 500 to 300 minutes" in comp["capacity"]
    # Tiny bases print raw values, solid ones keep the percentage.
    assert any("from $10.00 to $7.41" in s for s in comp["better"])
    assert any("from 20.0 hours to 5.0 hours" in s for s in comp["better"])
    assert any("restocked" in s and "%" in s for s in comp["worse"])
    # Plain words: no jargon, no duplicate cost, items not lines.
    blob = " ".join(comp["sentences"])
    assert "controllable" not in blob
    assert "stock-out" not in blob and "blocked order-minutes" not in blob
    assert re.search(r"\blines\b", blob) is None
    assert "items per picker-hour" in blob
    assert "metres per item" in blob
    # Outcomes first: the cost sentence leads the better list.
    assert "costs $" in comp["better"][0]
    # Legacy numbers stay for compatibility.
    assert "controllable" in comp["diffs"]
    assert comp["diffs"]["cost_per_order"]["delta_b_minus_a"] == \
        pytest.approx(-2.59)


def test_suggest_kinds_and_titles():
    from opsr.lab import suggest as lab_suggest

    cfg = _base_config(day={"family": "normal", "seed": 101, "demand": 0.5},
                       policy="template")
    cands = lab_suggest.fixed_candidates(cfg)
    assert len(cands) >= 5
    allowed = {"crew", "layout", "best-seller area", "zones", "rule setting"}
    for cand in cands:
        assert cand["kind"] in allowed, cand
        assert isinstance(cand["title"], str) and cand["title"], cand
        assert isinstance(cand["reason"], str) and cand["reason"], cand
    by_title = {c["title"]: c for c in cands}
    assert by_title["Add a cross-aisle"]["kind"] == "layout"
    assert by_title["Add a packing station"]["kind"] == "layout"
    assert by_title["Move 1 picker to packing"]["kind"] == "crew"
    assert by_title["Add 1 flex worker"]["kind"] == "crew"
    zone_titles = [c["title"] for c in cands if c["kind"] == "zones"]
    assert any("2 picker zones" in title for title in zone_titles)
    best = [c for c in cands if c["kind"] == "best-seller area"]
    assert best and all(c["title"].startswith("Best-seller area:")
                        for c in best)
    rule = [c for c in cands if c["kind"] == "rule setting"]
    assert rule and any("carts of up to" in c["title"] for c in rule)


def test_lab_static_lab_js_css(lab_base):
    status, body = _get(lab_base, "/lab.js")
    assert status == 200 and b"FloorLab" in body
    status, body = _get(lab_base, "/lab.css")
    assert status == 200 and b".lab-layout" in body


# -- rule cards -----------------------------------------------------------------

def _needs(path):
    """Skip where an AI search result is missing: results/ is not in the repository."""
    rel = path.relative_to(lab_config.ROOT).as_posix()
    return pytest.mark.skipif(not path.is_file(), reason="%s missing" % rel)


@pytest.mark.parametrize("policy", [
    "fifo", "wave", "template",
    pytest.param("ai", marks=_needs(lab_config.AI_BEST_PATH)),
    pytest.param("ai_gen:0", marks=_needs(lab_config.AI_CANDIDATES_PATH))])
def test_rule_cards(policy):
    card = lab_rules.rule_card(policy)
    assert card["title"] and card["summary"]
    assert 3 <= len(card["bullets"]) <= 5
    assert all(isinstance(b, str) and b for b in card["bullets"])
    assert card["measured"] is None


def test_rule_card_measured():
    from opsr.dc.programs import TEMPLATE_DC

    payload, _scenario = _small_payload(TEMPLATE_DC, demand_mult=0.075,
                                        family="normal")
    card = lab_rules.rule_card("template", payload)
    measured = card["measured"]
    assert measured["orders_per_trip"] == pytest.approx(1.2, abs=0.6)
    assert abs(sum(measured["route_share"].values()) - 1.0) < 1e-9
    assert measured["metres_per_line"] > 0
    assert measured["express_mean_ship"] is not None


@_needs(lab_config.AI_CANDIDATES_PATH)
def test_rule_card_gen0():
    gen0 = lab_rules.rule_card("ai_gen:0")
    assert "0" in gen0["title"]
    assert 3 <= len(gen0["bullets"]) <= 5


# -- suggest (mock LLM: fixed candidates only) -----------------------------------

def test_suggest_mock_small_day():
    from opsr.lab import suggest as lab_suggest

    cfg = _base_config(day={"family": "normal", "seed": 101, "demand": 0.5},
                       policy="template")
    ranked = lab_suggest.suggest(cfg, n_llm=3, llm="mock")
    assert len(ranked) >= 5
    for row in ranked:
        assert set(row) >= {"edit", "reason", "kpis", "deltas", "verified",
                            "origin", "kind", "title"}
        assert row["reason"] and row["origin"] == "fixed"
        assert row["kind"] in {"crew", "layout", "best-seller area",
                               "zones", "rule setting"}
        assert isinstance(row["title"], str) and row["title"]
        lab_config.apply_patch(cfg, row["edit"])  # patch applies cleanly
    costs = [(r["kpis"]["cost_per_order"], -r["kpis"]["on_time_rate"])
             for r in ranked]
    assert costs == sorted(costs)


def test_suggest_llm_proposals_simulated(monkeypatch):
    """Stubbed Meta model (no network): proposals parsed, simulated, labelled."""
    import json as _json2

    from opsr.lab import suggest as lab_suggest
    from opsr.search.llm import LLMResult, MetaChatClient

    monkeypatch.setenv("MODEL_API_KEY", "test-key")
    reply = _json2.dumps([
        {"patch": {"crew": {"pickers": 10, "packers": 4, "flex": 5}},
         "reason": "One more flex worker to cover the pack queue."},
        {"patch": {"best_seller_frac": 0.25},
         "reason": "Keep the most-wanted items closest to the depot."},
    ])

    def _fake_complete(self, system, user):
        assert "FloorConfig patch" in user  # the schema made it into the prompt
        return LLMResult(text="Here are two ideas:\n" + reply,
                         model="muse-spark-1.3", usd=0.0, error=None)

    monkeypatch.setattr(MetaChatClient, "complete", _fake_complete)
    cfg = _base_config(day={"family": "normal", "seed": 101, "demand": 0.5},
                       policy="template")
    ranked = lab_suggest.suggest(cfg, n_llm=2, llm=None)
    llm_rows = [r for r in ranked if r.get("origin") == "llm"]
    assert len(llm_rows) == 2
    for row in llm_rows:
        assert set(row) >= {"edit", "reason", "kpis", "deltas", "verified",
                            "origin", "kind", "title"}
        assert row["kind"] and row["title"]
        lab_config.apply_patch(cfg, row["edit"])
    assert getattr(ranked, "llm_note") == "AI ideas: 2 proposed, 2 simulated"


def test_suggest_llm_failure_keeps_fixed_candidates(monkeypatch):
    """A blowing-up model path still yields the fixed candidates + a note."""
    from opsr.lab import suggest as lab_suggest
    from opsr.search.llm import MetaChatClient

    monkeypatch.setenv("MODEL_API_KEY", "test-key")

    def _boom(self, system, user):
        raise RuntimeError("net down")

    monkeypatch.setattr(MetaChatClient, "complete", _boom)
    cfg = _base_config(day={"family": "normal", "seed": 101, "demand": 0.5},
                       policy="template")
    ranked = lab_suggest.suggest(cfg, n_llm=2, llm=None)
    assert len(ranked) >= 5
    assert all(r.get("origin") == "fixed" for r in ranked)
    assert getattr(ranked, "llm_note") == (
        "AI ideas failed: RuntimeError: net down")


# -- HTTP round trips (server fixture pattern from tests/test_studio.py) --------

import json as _json
import socket as _socket
import threading as _threading
import time as _time
import urllib.error as _urlerror
import urllib.request as _urlrequest
from http.server import ThreadingHTTPServer as _ThreadingHTTPServer


def _free_port():
    sock = _socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture(scope="module")
def lab_base():
    from opsr.studio.server import StudioHandler

    port = _free_port()
    server = _ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    thread = _threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def _get(base, path):
    try:
        with _urlrequest.urlopen(base + path, timeout=300) as response:
            return response.status, response.read()
    except _urlerror.HTTPError as exc:
        return exc.code, exc.read()


def _post(base, path, obj):
    data = _json.dumps(obj).encode()
    req = _urlrequest.Request(base + path, data=data,
                              headers={"Content-Type": "application/json"})
    try:
        with _urlrequest.urlopen(req, timeout=300) as response:
            return response.status, _json.loads(response.read().decode())
    except _urlerror.HTTPError as exc:
        return exc.code, _json.loads(exc.read().decode())


def _small_day(policy="template", demand=0.5):
    return _base_config(day={"family": "normal", "seed": 101,
                             "demand": demand},
                        policy=policy)


def _wait_job(base, path, timeout_s=280):
    deadline = _time.time() + timeout_s
    while True:
        status, body = _get(base, path)
        assert status == 200
        job = _json.loads(body)
        if job["status"] == "done":
            return job
        assert job["status"] == "running", job
        assert _time.time() < deadline, "lab job did not finish in time"
        _time.sleep(2)


def test_lab_presets(lab_base):
    status, body = _get(lab_base, "/api/lab/presets")
    assert status == 200
    data = _json.loads(body)
    assert set(data) >= {"defaults", "bounds", "policies"}
    assert data["defaults"]["policy"] == "template"
    assert data["bounds"]["layout"]["n_aisles"] == [4, 40]
    ids = [p["id"] for p in data["policies"]]
    # "ai" is always listed (config.policy_labels); the ai_gen:<k> ids come
    # from the AI search's candidates.jsonl, which is not in the repository.
    wanted = ["fifo", "wave", "template", "ai"]
    if lab_config.AI_CANDIDATES_PATH.is_file():
        wanted.append("ai_gen:0")
    for want in wanted:
        assert want in ids, want


def test_lab_geometry(lab_base):
    layout = {**_base_config()["layout"], "n_aisles": 6, "bays_per_side": 8,
              "n_blocks": 1}
    status, data = _post(lab_base, "/api/lab/geometry",
                         {"layout": layout, "best_seller_frac": 0.25})
    assert status == 200, data
    assert data["n_slots"] == 6 * 2 * 8 == len(data["slots"])
    assert len(data["best_seller"]) == 24  # nearest quarter of 96 slots
    assert data["depot"] and data["stations"] and data["docks"]
    status, data = _post(lab_base, "/api/lab/geometry",
                         {"layout": {**layout, "n_aisles": 3}})
    assert status == 400 and "error" in data


def test_lab_run_roundtrip(lab_base):
    status, data = _post(lab_base, "/api/lab/run",
                         {"a": _small_day("template"),
                          "b": _small_day("fifo")})
    assert status == 200, data
    job = _wait_job(lab_base, f"/api/lab/run/{data['job']}")
    for side in ("a", "b"):
        assert set(job[side]) >= {"payload", "analysis", "rule", "spec",
                                  "label"}
        assert job[side]["payload"]["kind"] == "opsr-dc-anim-1"
        assert job[side]["analysis"]["totals"]["n_orders_due"] > 100
    assert job["compare"]["sentences"]
    assert job["progress"] == 1.0
    # Validation + unknown job.
    status, data = _post(lab_base, "/api/lab/run",
                         {"a": {"policy": "ghost"}, "b": _small_day()})
    assert status == 400
    assert _get(lab_base, "/api/lab/run/lab-r99999")[0] == 404


def test_lab_suggest_roundtrip(lab_base, monkeypatch):
    # Independent of the developer's shell: no model key, so the fixed
    # candidates run and the job carries an "off" llm_note.
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    status, data = _post(lab_base, "/api/lab/suggest",
                         {"config": _small_day("template")})
    assert status == 200, data
    job = _wait_job(lab_base, f"/api/lab/suggest/{data['job']}")
    ranked = job["suggestions"]
    assert len(ranked) >= 5
    costs = [(r["kpis"]["cost_per_order"], -r["kpis"]["on_time_rate"])
             for r in ranked]
    assert costs == sorted(costs)
    assert all(set(r) >= {"edit", "reason", "kpis", "deltas", "verified"}
               for r in ranked)
    assert job["llm_note"] == "AI ideas: off (no MODEL_API_KEY)"
    # The request can also choose the mock path explicitly (same result).
    status, data = _post(lab_base, "/api/lab/suggest",
                         {"config": _small_day("template"), "llm": "mock"})
    assert status == 200, data
    job = _wait_job(lab_base, f"/api/lab/suggest/{data['job']}")
    assert len(job["suggestions"]) >= 5
    assert "off" in job["llm_note"]
    status, _ = _post(lab_base, "/api/lab/suggest",
                      {"config": {"policy": "ghost"}})
    assert status == 400
    assert _get(lab_base, "/api/lab/suggest/lab-s99999")[0] == 404


# -- engine / scenario regression (must stay byte-identical) ----------------------

_FINGERPRINTS = {
    "DC_DEV|normal:1@classic_1block_U": "0c42d6ece9a56f12",
    "DC_DEV|normal:2@classic_1block_U": "39fb921b91d6a666",
    "DC_DEV|promo_spike:1@classic_1block_U": "e122806f9d1c6d4e",
    "DC_DEV|promo_spike:2@classic_1block_U": "7bbd429b3dbcf006",
    "DC_DEV|short_staffed:1@classic_1block_U": "d6050030d6db3454",
    "DC_DEV|short_staffed:2@classic_1block_U": "1ce0eb1c1a722c5b",
    "DC_DEV|station_failure:1@classic_1block_U": "8f6305be7722dcc7",
    "DC_DEV|station_failure:2@classic_1block_U": "6ad15185465ed7dd",
    "DC_HELDOUT_IID|normal:101@classic_1block_U": "db5956a818a9b9eb",
    "DC_HELDOUT_IID|normal:102@classic_1block_U": "96d36b585619a8f1",
    "DC_HELDOUT_IID|promo_spike:101@classic_1block_U": "db9fbb4336e23e6b",
    "DC_HELDOUT_IID|promo_spike:102@classic_1block_U": "3926327bb490ccad",
    "DC_HELDOUT_IID|short_staffed:101@classic_1block_U": "eecfd111d95349a7",
    "DC_HELDOUT_IID|short_staffed:102@classic_1block_U": "5c8d0487b94fac16",
    "DC_HELDOUT_IID|station_failure:101@classic_1block_U":
        "7268ca9194d2c9eb",
    "DC_HELDOUT_IID|station_failure:102@classic_1block_U":
        "2ff5c06b2a14acf7",
    "DC_HELDOUT_SHIFT|conveyor_down:201@classic_1block_U":
        "9492d10f43260e94",
    "DC_HELDOUT_SHIFT|conveyor_down:202@classic_1block_U":
        "1ed435f314cb1649",
    "DC_HELDOUT_SHIFT|early_truck:201@classic_1block_U": "bfcabee6ef9ca802",
    "DC_HELDOUT_SHIFT|early_truck:202@classic_1block_U": "a161aa4f69477fb1",
    "DC_HELDOUT_SHIFT|normal:301@classic_1block_I": "e5e85726fc0e1769",
    "DC_HELDOUT_SHIFT|normal:301@narrow_1block_U": "c392f639b9e99733",
    "DC_HELDOUT_SHIFT|normal:301@twoblock_U": "d4e7b95d4e228304",
    "DC_HELDOUT_SHIFT|peak:201@classic_1block_U": "eaf3e1677c03d7ca",
    "DC_HELDOUT_SHIFT|peak:202@classic_1block_U": "de696de9791d90f7",
    "DC_HELDOUT_SHIFT|replen_stress:201@classic_1block_U":
        "1ed30102a38a40d5",
    "DC_HELDOUT_SHIFT|replen_stress:202@classic_1block_U":
        "ba0c914cef1360ed",
    "DC_HELDOUT_SHIFT|station_failure:301@classic_1block_I":
        "5275c3ebe2cb873c",
    "DC_HELDOUT_SHIFT|station_failure:301@narrow_1block_U":
        "06a6f093b0673e57",
    "DC_HELDOUT_SHIFT|station_failure:301@twoblock_U": "adfeb7d292e39f75",
}


def test_dc_fingerprints_unchanged():
    import hashlib
    import json as _json2

    from opsr.dc.scenarios import DC_SETS, make_dc_scenario

    assert set(DC_SETS) >= {"DC_DEV", "DC_HELDOUT_IID", "DC_HELDOUT_SHIFT"}
    seen = 0
    for setname, specs in DC_SETS.items():
        for spec in specs:
            scenario = make_dc_scenario(spec)
            key = f"{setname}|{spec.family}:{spec.seed}@{spec.layout}"
            workers = [(w.id, round(w.speed, 6),
                        sorted(w.skills.items()), w.break_group)
                       for w in scenario.workers]
            digest = hashlib.sha256(_json2.dumps(
                {"w": workers, "a": sorted(scenario.absent),
                 "n": len(scenario.orders),
                 "s": sorted((k, v["sku"])
                             for k, v in scenario.slots.items())},
                sort_keys=True).encode()).hexdigest()[:16]
            assert digest == _FINGERPRINTS[key], key
            seen += 1
    assert seen == len(_FINGERPRINTS)


def test_template_metrics_unchanged():
    from opsr.dc.engine import simulate_dc
    from opsr.dc.programs import TEMPLATE_DC
    from opsr.dc.scenarios import DC_SETS, make_dc_scenario
    from opsr.policy.sandbox import load_policy

    want = {("normal", 1): (1.722536, 0.119965, 1823, 44),
            ("normal", 2): (1.7495, 0.282833, 1799, 121)}
    for spec in DC_SETS["DC_DEV"][:2]:
        scenario = make_dc_scenario(spec)
        out = simulate_dc(scenario, load_policy(TEMPLATE_DC),
                          record_trace=False, policy_label="t")
        metrics = out["metrics"]
        cpo, ccpo, on_time, late = want[(spec.family, spec.seed)]
        assert metrics["cost_per_order"] == pytest.approx(cpo, abs=1e-6)
        assert metrics["controllable_cost_per_order"] == pytest.approx(
            ccpo, abs=1e-6)
        assert metrics["n_on_time"] == on_time
        assert metrics["n_late"] == late

