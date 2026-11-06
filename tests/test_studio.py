"""Studio API tests: status codes, validation, traversal, simulate, caching."""
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import opsr.studio.server as studio_server
from opsr.studio.server import StudioHandler, build_payload
from http.server import ThreadingHTTPServer

ROOT_RESULTS = Path(__file__).resolve().parent.parent / "results"

BODY = {
    "scenario": {"family": "base", "seed": 1, "demand": 1.0,
                 "remove_stations": [], "absent_workers": []},
    "policies": ["fifo"],
}


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def base():
    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def _get(base, path):
    try:
        with urllib.request.urlopen(base + path, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _post(base, path, obj):
    data = json.dumps(obj).encode()
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def test_index_and_static(base):
    status, body = _get(base, "/")
    assert status == 200 and b"<title>FloorLab</title>" in body
    assert b"Ops Rehearsal Studio" not in body and b"offline demo" not in body
    assert b'id="tab-hero"' in body
    for path, marker in (("/app.js", b"FloorTab"), ("/app.css", b"--bg")):
        status, body = _get(base, path)
        assert status == 200 and marker in body


def test_meta(base):
    status, body = _get(base, "/api/meta")
    assert status == 200
    meta = json.loads(body)
    assert {"families", "sets", "workers", "stations", "base_rate"} <= set(meta)
    assert "surge" in meta["families"] and len(meta["workers"]) == 10
    assert len(meta["stations"]) == 4


def _need(pattern):
    """Skip where a result file is missing: the search runs' results/ are not in the repository."""
    if not any(ROOT_RESULTS.glob(pattern)):
        pytest.skip("results/%s missing" % pattern)


def test_policies(base):
    status, body = _get(base, "/api/policies")
    assert status == 200
    ids = [p["id"] for p in json.loads(body)["policies"]]
    assert "fifo" in ids and "edf" in ids and "template" in ids


def test_policies_list_the_evolved_programs(base):
    _need("main/*/seed*/best_program.py")
    status, body = _get(base, "/api/policies")
    ids = [p["id"] for p in json.loads(body)["policies"]]
    assert any(i.startswith("main/") for i in ids)


def test_runs_and_run(base):
    status, body = _get(base, "/api/runs")
    assert status == 200
    _need("main/manifest.json")
    _need("main/llm_iterative/seed0/candidates.jsonl")
    runs = {r["run"]: r for r in json.loads(body)["runs"]}
    assert "main" in runs and "llm_iterative" in runs["main"]["methods"]
    status, body = _get(base, "/api/run/main/llm_iterative/seed0")
    assert status == 200
    cands = json.loads(body)["candidates"]
    assert len(cands) > 1 and all("source" not in c for c in cands)
    idx = cands[0]["idx"]
    status, body = _get(base, f"/api/source/main/llm_iterative/seed0/{idx}")
    assert status == 200 and "decide" in json.loads(body)["source"]
    status, _ = _get(base, "/api/source/main/llm_iterative/seed0/99999")
    assert status == 404


def test_results_endpoints(base):
    _need("main/summary.json")
    status, body = _get(base, "/api/results/main")
    assert status == 200 and "methods" in json.loads(body)
    _need("main/plots/cost_vs_heldout.png")
    status, body = _get(base, "/results/main/plots/cost_vs_heldout.png")
    assert status == 200 and body[:4] == b"\x89PNG"
    assert _get(base, "/api/results/main")[0] == 200


def test_no_traversal(base):
    for path in (
        "/api/run/../../opsr/studio/server",
        "/api/source/../..",
        "/api/results/..",
        "/api/results/main%00",
        "/results/main/plots/../../studio/server.py",
        "/results/main/plots/cost_vs_heldout.png%00x",
        "/results/nope/plots/cost_vs_heldout.png",
        "/results/main/plots/other.txt",
    ):
        assert _get(base, path)[0] == 404, path
    # Encoded dots must not escape either.
    assert _get(base, "/results/%2e%2e/%2e%2e/opsr/studio/server.py")[0] == 404


def test_simulate_validation(base):
    bad_bodies = [
        {"scenario": {"family": "nope", "seed": 1}, "policies": ["fifo"]},
        {"scenario": {"family": "base", "seed": -1}, "policies": ["fifo"]},
        {"scenario": {"family": "base", "seed": 1, "demand": 2.0}, "policies": ["fifo"]},
        {"scenario": {"family": "base", "seed": 1}, "policies": []},
        {"scenario": {"family": "base", "seed": 1},
         "policies": ["fifo", "edf", "template", "main/llm_iterative/seed0"]},
        {"scenario": {"family": "base", "seed": 1}, "policies": ["ghost"]},
        {"scenario": {"family": "base", "seed": 1}, "policies": ["fifo", "fifo"]},
        {"scenario": {"family": "base", "seed": 1, "remove_stations": ["S9"]},
         "policies": ["fifo"]},
    ]
    for b in bad_bodies:
        status, data = _post(base, "/api/simulate", b)
        assert status == 400 and "error" in data, b
    assert _get(base, "/api/simulate")[0] in (404, 405)


def test_simulate_small_and_cache(base):
    status, data = _post(base, "/api/simulate", BODY)
    assert status == 200
    assert data.get("cached") is False
    assert len(data["payloads"]) == 1
    p = data["payloads"][0]
    for key in ("label", "scenario", "policy", "shift_end", "horizon",
                "end_time", "zones", "workers", "stations", "orders",
                "picks", "packs", "disruptions", "series", "metrics",
                "reward", "source"):
        assert key in p, key
    assert p["scenario"] == "base:1"
    assert all(w["kind"] in ("picker", "packer", "flex") for w in p["workers"])
    assert [o[0] for o in p["orders"]] == list(range(len(p["orders"])))
    assert len(p["series"]["waiting"]) == p["horizon"] + 1
    assert len(p["series"]["on_time"]) == p["horizon"] + 1
    assert all(o in (1, 0, -1) for o in [q[5] for q in p["packs"]])
    # One worker's pick/pack intervals never overlap.
    for wi in range(len(p["workers"])):
        ivals = sorted([(pk[1], pk[2]) for pk in p["picks"] if pk[0] == wi]
                       + [(pk[1], pk[2]) for pk in p["packs"] if pk[0] == wi])
        for (s1, e1), (s2, e2) in zip(ivals, ivals[1:]):
            assert e1 <= s2 + 1e-9, (wi, (s1, e1), (s2, e2))
    status2, data2 = _post(base, "/api/simulate", BODY)
    assert status2 == 200 and data2.get("cached") is True
    assert data2["payloads"] == data["payloads"]


def test_build_payload_outcome_counts():
    # outcomes must be consistent with the trace metrics (no anim.py needed).
    from opsr.policy.sandbox import load_policy
    from opsr.policy.programs import FIFO_SOURCE
    from opsr.sim.engine import simulate
    from opsr.sim.scenarios import ScenarioSpec, make_scenario

    scenario = make_scenario(ScenarioSpec("base", 1, {}))
    out = simulate(scenario, load_policy(FIFO_SOURCE), record_trace=True)
    trace = out["trace"]
    payload = build_payload(trace, "FIFO", FIFO_SOURCE)
    metrics = trace["metrics"]
    assert sum(1 for q in payload["packs"] if q[5] == 1) == metrics["n_on_time"]
    assert sum(1 for q in payload["packs"] if q[5] == 0) == metrics["n_late"]
    assert len(payload["orders"]) == metrics["n_orders"]


# ---------------------------------------------------------------------------
# DC (v2) tabs: floor race, rehearsal jobs, playbooks, data profile.
# ---------------------------------------------------------------------------

DC_BODY = {
    "scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 101,
                 "demand_multiplier": 1.0, "absence_p": 0.05,
                 "down": [], "extra_temps": 0},
    "policies": ["wave_dc"],
}


def test_dc_index_tabs_and_assets(base):
    status, body = _get(base, "/")
    assert status == 200
    text = body.decode()
    for tab in ("dc-floor", "dc-rehearsal", "dc-playbooks", "dc-data"):
        assert f'id="tab-{tab}"' in text, tab
    assert '<a href="#compare" data-tab="compare">Watch an example</a>' in text
    assert '<a href="#owner" data-tab="owner">Your warehouse</a>' in text
    # the old screens stay in the page for developers but are hidden and not in the navigation
    for tab in ("lab", "floor"):
        assert f'<section id="tab-{tab}" class="tab hidden"' in text, tab
    assert 'data-tab="lab"' not in text and 'href="#lab"' not in text
    assert 'href="#dc-floor"' not in text
    status, body = _get(base, "/assets/dc_floor.js")
    assert status == 200 and b"OpsDCFloor" in body
    status, body = _get(base, "/assets/dc_floor.css")
    assert status == 200 and len(body) > 100
    status, body = _get(base, "/app.js")
    assert status == 200
    for marker in (b"DCFloorTab", b"DCRehearsalTab", b"DCPlaybooksTab", b"DCDataTab"):
        assert marker in body, marker


def test_dc_meta(base):
    status, body = _get(base, "/api/dc/meta")
    assert status == 200
    meta = json.loads(body)
    assert "classic_1block_U" in meta["layouts"]
    assert "normal" in meta["families"]
    assert meta["defaults"]["policies"] == ["wave_dc", "template_dc"]
    ids = [p["id"] for p in meta["policies"]]
    assert "fifo_dc" in ids and "wave_dc" in ids and "template_dc" in ids
    status, body = _get(base, "/api/dc/policies")
    assert status == 200 and "policies" in json.loads(body)


def test_dc_meta_lists_the_evolved_programs(base):
    _need("dc_main/*/seed*/best_program.py")
    status, body = _get(base, "/api/dc/meta")
    ids = [p["id"] for p in json.loads(body)["policies"]]
    assert any(i.startswith("dc:evolved/") for i in ids)


def test_dc_simulate_validation(base):
    bad = [
        {"scenario": {"layout": "nope", "family": "normal", "seed": 1},
         "policies": ["wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "nope", "seed": 1},
         "policies": ["wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": -1},
         "policies": ["wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1,
                      "demand_multiplier": 9.0}, "policies": ["wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1,
                      "absence_p": 0.9}, "policies": ["wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1,
                      "down": [["S9", 10, 20]]}, "policies": ["wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1,
                      "down": [["P1", 50, 40]]}, "policies": ["wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1,
                      "extra_temps": 9}, "policies": ["wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1},
         "policies": []},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1},
         "policies": ["wave_dc", "template_dc", "fifo_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1},
         "policies": ["ghost_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1},
         "policies": ["wave_dc", "wave_dc"]},
        {"scenario": {"layout": "classic_1block_U", "family": "normal", "seed": 1,
                      "date": "15-11-2011"}, "policies": ["wave_dc"]},
    ]
    for b in bad:
        status, data = _post(base, "/api/dc/simulate", b)
        assert status == 400 and "error" in data, b
    # Path traversal in policy ids must not escape results/.
    status, data = _post(base, "/api/dc/simulate",
                         {"scenario": DC_BODY["scenario"],
                          "policies": ["dc:evolved/../../studio/seed0"]})
    assert status == 400


def test_dc_simulate_small_and_cache(base):
    status, data = _post(base, "/api/dc/simulate", DC_BODY)
    assert status == 200, data
    assert data.get("cached") is False
    assert len(data["payloads"]) == 1
    p = data["payloads"][0]
    assert p.get("kind") == "opsr-dc-anim-1"
    for key in ("label", "scenario", "layout", "workers", "stations",
                "trucks", "orders", "picks", "metrics", "reward", "source"):
        assert key in p, key
    assert p["scenario"] == "normal:101@classic_1block_U+"  # "+" = overrides set
    for key in ("on_time_rate", "n_unshipped", "overtime_hours",
                "penalty_cost", "controllable_cost_per_order",
                "lines_per_picker_hour", "travel_share"):
        assert key in p["metrics"], key
    status2, data2 = _post(base, "/api/dc/simulate", DC_BODY)
    assert status2 == 200 and data2.get("cached") is True
    assert data2["payloads"] == data["payloads"]


def test_dc_rehearse_tiny(base, tmp_path, monkeypatch):
    monkeypatch.setattr(studio_server, "DC_REHEARSAL_DIR", tmp_path)
    status, data = _post(base, "/api/dc/rehearse", {
        "family": "normal", "seed": 101, "layout": "classic_1block_U",
        "policy": "template_dc", "reps": 2})
    assert status == 200, data
    job_id = data["job_id"]
    report = None
    for _ in range(150):
        time.sleep(2)
        status, body = _get(base, f"/api/dc/rehearse/{job_id}")
        assert status == 200
        job = json.loads(body)
        assert job["job_id"] == job_id
        if job["status"] == "done":
            report = job["report"]
            break
        assert job["status"] == "running", job
    assert report is not None, "rehearsal job did not finish in time"
    assert report["n_reps"] == 2
    summary = report["base"]["summary"]
    for key in ("on_time_rate", "n_unshipped", "overtime_hours",
                "cost_per_order", "lines_per_picker_hour"):
        assert {"p10", "p50", "p90", "mean"} <= set(summary[key]), key
    assert report["base"]["trucks"], "per-truck risk missing"
    assert report["base"]["bottlenecks"], "bottlenecks missing"
    assert report["recommendations"], "recommendations missing"
    # Bad rehearsal requests are rejected.
    for bad in ({"policy": "template_dc", "reps": 99},
                {"policy": "ghost_dc", "reps": 2},
                {"policy": "template_dc", "reps": 2,
                 "staffing": {"pickers": [1, 30]}}):
        status, _ = _post(base, "/api/dc/rehearse", bad)
        assert status == 400, bad
    assert _get(base, "/api/dc/rehearse/nope")[0] == 404
    # The finished run is saved; latest serves it back.
    status, body = _get(base, "/api/dc/rehearsals/latest")
    assert status == 200 and json.loads(body)["report"] is not None


def test_dc_playbooks_roundtrip(base, tmp_path, monkeypatch):
    out = tmp_path / "playbooks"
    out.mkdir()
    base_src = 'PARAMS = {}\n\n\ndef decide(obs):\n    return []\n'
    revised_src = ('PARAMS = {"batch_orders": 4}\n\n\ndef decide(obs):\n'
                   '    actions = []\n    return actions\n')
    (out / "station_failure_revised.py").write_text(revised_src)
    payload = {"version": 1, "reward_version": "dc-r1", "playbooks": [{
        "family": "station_failure", "base_policy": base_src,
        "base_policy_sha": "abc123",
        "revised_policy_path": str(out / "station_failure_revised.py"),
        "revised_policy_sha": "def456", "dev_reward": -1.0,
        "kpi": {"base": {"reward": -2.0, "on_time_rate": 0.9,
                         "cost_per_order": 2.0, "n_unshipped": 5.0},
                "revised": {"reward": -1.0, "on_time_rate": 0.97,
                            "cost_per_order": 1.8, "n_unshipped": 1.0},
                "delta": {"reward": 1.0, "on_time_rate": 0.07,
                          "cost_per_order": -0.2, "n_unshipped": -4.0}},
        "approval": {"status": "pending", "by": None, "at": None,
                     "note": ""}}]}
    (out / "playbooks.json").write_text(json.dumps(payload))
    monkeypatch.setattr(studio_server, "DC_PLAYBOOKS_DIR", out)
    status, body = _get(base, "/api/dc/playbooks")
    assert status == 200
    entries = json.loads(body)["playbooks"]
    assert len(entries) == 1 and entries[0]["family"] == "station_failure"
    assert entries[0]["approval"]["status"] == "pending"
    status, body = _get(base, "/api/dc/playbooks/diff?family=station_failure")
    assert status == 200
    diff = json.loads(body)["diff"]
    assert "batch_orders" in diff  # readable revised-vs-base diff
    for action, by, want in (("approve", "Ada", "approved"),
                           ("reject", "Bo", "rejected")):
        status, data = _post(base, "/api/dc/playbooks/decision",
                             {"family": "station_failure", "action": action,
                              "by": by, "note": f"{action}d in test"})
        assert status == 200, data
        assert data["approval"]["status"] == want
        assert data["approval"]["by"] == by
    log = (out / "approvals.jsonl").read_text().strip().splitlines()
    assert len(log) == 2  # append-only history kept both decisions
    assert json.loads(log[0])["status"] == "approved"
    assert json.loads(log[1])["status"] == "rejected"
    # Validation: unknown family, bad action, missing name.
    for bad in ({"family": "nope", "action": "approve", "by": "Ada"},
                {"family": "station_failure", "action": "merge", "by": "Ada"},
                {"family": "station_failure", "action": "approve", "by": "  "},
                {"family": "../x", "action": "approve", "by": "Ada"}):
        status, data = _post(base, "/api/dc/playbooks/decision", bad)
        assert status in (400, 404), bad


def test_dc_data(base):
    status, body = _get(base, "/api/dc/data")
    assert status == 200
    data = json.loads(body)
    assert "import_summary" in data and "profile" in data
    assert len(data["profile"]["hourly_profile"]) == 8
    assert len(data["profile"]["hourly_labels"]) == 8
    assert data["profile"]["daily_volume"] > 0
    val = data["validation"]
    assert val["pass"] in (True, False)
    assert {"orders_per_day", "hourly_profile", "lines_per_order",
            "top20_share"} <= set(val["metrics"])
    for metric in val["metrics"].values():
        assert metric["pass"] in (True, False)


@pytest.mark.skipif(__import__("os").environ.get("STUDIO_E2E") != "1",
                    reason="browser e2e only with STUDIO_E2E=1")
def test_e2e_browser(base, tmp_path):
    """Full browser pass: console errors, auto race, what-if rerun, all tabs."""
    pw = pytest.importorskip("playwright.sync_api")
    outdir = ROOT_RESULTS / "studio_check"
    outdir.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    with pw.sync_playwright() as api:
        browser = api.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1920, "height": 1080})
        page.on("console", lambda m: errors.append(m.text)
                if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base + "/#floor", wait_until="networkidle")
        page.wait_for_selector("#f-pol0", timeout=20000)
        page.wait_for_function(
            "() => document.querySelectorAll('#f-pol0 option').length > 1",
            timeout=20000)
        page.wait_for_selector("#race-mount:not(.hidden), #race-empty:not(.hidden)",
                               timeout=120000)
        page.wait_for_timeout(4000)
        page.screenshot(path=str(outdir / "e2e_floor.png"))
        # What-if rerun: remove S1 and click Run.
        page.check("#f-stations input[value='S1']")
        page.click("#f-run")
        page.wait_for_selector("#race-mount:not(.hidden)", timeout=120000)
        page.wait_for_timeout(6000)
        page.screenshot(path=str(outdir / "e2e_floor_whatif.png"))
        for tab in ("evolution", "results", "about"):
            page.goto(base + f"#{tab}", wait_until="networkidle")
            page.wait_for_timeout(6000 if tab != "evolution" else 15000)
            page.screenshot(path=str(outdir / f"e2e_{tab}.png"))
        browser.close()
    assert not errors, f"console errors: {errors[:5]}"


def _load_site_profile_or_skip():
    import json
    from pathlib import Path
    path = Path("data/processed/site_profile_online_retail.json")
    if not path.is_file():
        pytest.skip("site profile missing")
    return json.loads(path.read_text(encoding="utf-8"))


def test_dc_date_whatif_uses_dc_scale():
    """Date what-if helper targets the DC-scaled volume (FIXES10)."""
    from opsr.dc.data import dc_volume_for_date
    from opsr.studio.server import build_dc_spec_dict
    profile = _load_site_profile_or_skip()
    day = "2011-11-21"
    expected_mult = (float(dc_volume_for_date(profile, day))
                     / float(profile["daily_volume"]))
    spec = build_dc_spec_dict({"layout": "classic_1block_U", "family": "normal",
                               "seed": 101, "demand_multiplier": 1.0,
                               "date": day})
    assert spec["overrides"]["demand_multiplier"] == pytest.approx(expected_mult)
    assert spec["overrides"]["site_profile"] is not None
    # the what-if "demand" factor still multiplies on top
    spec_hi = build_dc_spec_dict({"layout": "classic_1block_U", "family": "normal",
                                  "seed": 101, "demand_multiplier": 1.2,
                                  "date": day})
    assert spec_hi["overrides"]["demand_multiplier"] == pytest.approx(
        expected_mult * 1.2)


def test_dc_rehearsal_date_uses_dc_scale():
    """Rehearsal-spec helper targets the DC-scaled volume (FIXES10)."""
    from opsr.dc.data import dc_volume_for_date
    from opsr.studio.server import _rehearsal_base_spec
    profile = _load_site_profile_or_skip()
    day = "2011-11-21"
    expected_mult = (float(dc_volume_for_date(profile, day))
                     / float(profile["daily_volume"]))
    spec = _rehearsal_base_spec({"layout": "classic_1block_U", "family": "normal",
                                 "seed": 101, "date": day})
    assert spec["overrides"]["demand_multiplier"] == pytest.approx(expected_mult)
    assert spec["overrides"]["site_profile"] is not None
