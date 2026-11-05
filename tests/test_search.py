"""Tests for evaluation workers and search methods (SPEC 5, 7). No network."""

from __future__ import annotations

import time

import pytest

from opsr.policy.programs import (EDF_SOURCE, FIFO_SOURCE, PARAM_BOUNDS,
                                  TEMPLATE_SOURCE, get_params, set_params)
from opsr.policy.sandbox import load_policy
from opsr.search.evaluate import evaluate_source
from opsr.search.llm import BudgetExceeded, LLMResult, MockClient
from opsr.search.methods import SearchConfig, run_search
from opsr.sim.engine import simulate
from opsr.sim.scenarios import DEV, make_scenario


SPECS2 = DEV[:2]
PROCS = 2

CAND_FIELDS = {"idx", "method", "seed", "parent_idx", "ok", "error",
               "dev_reward", "dev_metrics", "summary", "source_sha",
               "source", "llm", "cum", "is_best"}
LLM_FIELDS = {"input", "cached", "output", "reasoning", "usd", "latency_s",
              "error"}
CUM_FIELDS = {"usd", "input", "cached", "output", "reasoning", "llm_calls",
              "evals", "episodes", "wall_s", "llm_s", "sim_s"}
SEARCH_METHODS = ["param_search", "llm_best_of_n", "llm_iterative",
                  "llm_iterative_noreward", "llm_iterative_nohistory",
                  "llm_paramonly"]
ALL_METHODS = ["fifo", "edf", "template"] + SEARCH_METHODS


def _in_process(source, specs):
    out = []
    decide = load_policy(source)
    # Fresh policy per scenario (module state isolation parity).
    for spec in specs:
        decide = load_policy(source)
        out.append(simulate(make_scenario(spec), decide))
    return out


def _check_candidate_shape(cand, method, seed):
    assert CAND_FIELDS <= set(cand.keys())
    assert cand["method"] == method and cand["seed"] == seed
    assert LLM_FIELDS <= set(cand["llm"].keys())
    assert CUM_FIELDS <= set(cand["cum"].keys())
    assert isinstance(cand["source_sha"], str) and len(cand["source_sha"]) == 12
    assert isinstance(cand["summary"], str)
    assert isinstance(cand["is_best"], bool)


def _check_monotonic(cands):
    for prev, cur in zip(cands, cands[1:]):
        for k in CUM_FIELDS:
            assert cur["cum"][k] + 1e-9 >= prev["cum"][k], (k, prev["cum"], cur["cum"])


# ---------------------------------------------------------------------------
# evaluate on the three stock programs
# ---------------------------------------------------------------------------

def test_evaluate_stock_programs_match_in_process():
    for source in (FIFO_SOURCE, EDF_SOURCE, TEMPLATE_SOURCE):
        res = evaluate_source(source, SPECS2, procs=PROCS, timeout_s=30.0)
        assert res["ok"] and res["error"] is None
        assert res["episodes"] == len(SPECS2)
        rewards = [p["reward"] for p in res["per_scenario"]]
        assert res["reward"] == pytest.approx(sum(rewards) / len(rewards))
        assert [p["name"] for p in res["per_scenario"]] == [
            make_scenario(s).name for s in SPECS2]
        expected = _in_process(source, SPECS2)
        for got, want in zip(res["per_scenario"], expected):
            assert got["reward"] == pytest.approx(want["reward"])
            assert got["reward"] == want["reward"]  # exact across processes
            assert got["metrics"] == want["metrics"]


# ---------------------------------------------------------------------------
# failure modes
# ---------------------------------------------------------------------------

def test_evaluate_failure_modes_fast():
    bad_import = "import os\ndef decide(obs):\n    return []\n"
    r = evaluate_source(bad_import, SPECS2, procs=PROCS)
    assert not r["ok"] and "invalid program" in r["error"]
    assert r["episodes"] == 0 and r["per_scenario"] == []

    broken = "def decide(obs):\n  broken ((("
    r = evaluate_source(broken, SPECS2, procs=PROCS)
    assert not r["ok"] and "invalid program" in r["error"]

    raiser = "def decide(obs):\n    raise ValueError('boom')\n"
    r = evaluate_source(raiser, SPECS2, procs=PROCS, timeout_s=30.0)
    assert r["ok"]
    assert r["per_scenario"]
    assert all(p["metrics"]["policy_errors"] > 0 for p in r["per_scenario"])


def test_evaluate_infinite_loop_timeout():
    looper = "def decide(obs):\n    while True:\n        pass\n    return []\n"
    t0 = time.time()
    r = evaluate_source(looper, SPECS2, procs=PROCS, timeout_s=3)
    elapsed = time.time() - t0
    assert not r["ok"] and "timeout" in r["error"].lower()
    assert elapsed < 15.0


# ---------------------------------------------------------------------------
# every method end to end
# ---------------------------------------------------------------------------

def test_every_method_end_to_end():
    for method in ALL_METHODS:
        cfg = SearchConfig(method=method, budget=3, seed=0, procs=PROCS)
        res = run_search(cfg, SPECS2, llm=MockClient(seed=0))
        cands = res["candidates"]
        assert cands and cands[0]["idx"] == 0
        for c in cands:
            _check_candidate_shape(c, method, 0)
        if method in ("fifo", "edf", "template"):
            assert len(cands) == 1
        else:
            assert len(cands) == 4
        # is_best / best_history agreement
        flagged = [c["idx"] for c in cands if c["is_best"]]
        recorded = [e["idx"] for e in res["best_history"]]
        assert flagged == recorded
        if recorded:
            assert res["best_idx"] == recorded[-1]
            last = [c for c in cands if c["idx"] == recorded[-1]][0]
            assert res["best_dev_reward"] == pytest.approx(last["dev_reward"])
            assert res["best_source"] == last["source"]
        _check_monotonic(cands)
        assert res["truncated"] is False
        assert set(res["totals"].keys()) >= CUM_FIELDS


class _RecordingClient:
    """Wrap a client and record (system, user) prompts."""

    def __init__(self, inner):
        self.inner = inner
        self.users: list[str] = []
        self.systems: list[str] = []

    def complete(self, system, user):
        self.systems.append(system)
        self.users.append(user)
        return self.inner.complete(system, user)


def test_reward_visibility_and_history_sections():
    # llm_iterative carries reward + history; noreward hides it; nohistory drops it.
    rec_iter = _RecordingClient(MockClient(seed=0))
    rec_norew = _RecordingClient(MockClient(seed=0))
    rec_nohist = _RecordingClient(MockClient(seed=0))
    r_iter = run_search(SearchConfig(method="llm_iterative", budget=2, seed=0,
                                     procs=PROCS), SPECS2, llm=rec_iter)
    r_norew = run_search(SearchConfig(method="llm_iterative_noreward", budget=1,
                                      seed=0, procs=PROCS), SPECS2, llm=rec_norew)
    r_nohist = run_search(SearchConfig(method="llm_iterative_nohistory", budget=1,
                                       seed=0, procs=PROCS), SPECS2, llm=rec_nohist)
    assert len(rec_iter.users) == 2 and len(rec_norew.users) == 1
    # Iterative prompts contain the word reward and a numeric dev reward.
    dev_num = f"{r_iter['candidates'][0]['dev_reward']:.3f}"
    assert any("reward" in u.lower() for u in rec_iter.users)
    assert any(dev_num in u for u in rec_iter.users)
    # No-reward prompts carry no reward word outside the fixed instruction
    # ("mean development reward increases") and no numeric dev rewards.
    # (build_user_prompt's instruction always mentions reward once.)
    for u in rec_norew.users:
        assert u.lower().count("reward") == 1
        assert "Evaluation of the current program" in u
    for c in r_norew["candidates"][:2]:
        if c["ok"]:
            assert f"{c['dev_reward']:.3f}" not in " ".join(rec_norew.users)
    # History section present after the first iteration, never for nohistory.
    assert "Previous attempts" not in rec_iter.users[0]
    assert "Previous attempts" in rec_iter.users[1]
    assert all("Previous attempts" not in u for u in rec_nohist.users)
    assert r_nohist["candidates"] and r_norew["candidates"]


def test_paramonly_structure_and_bounds():
    base_params = get_params(TEMPLATE_SOURCE)
    # Structurally different reply.
    bad_struct = TEMPLATE_SOURCE + "\ndef extra_fn():\n    return 1\n"
    reply_bad = "- tweaked\n```python\n" + bad_struct + "\n```"
    r = run_search(SearchConfig(method="llm_paramonly", budget=1, seed=0,
                                procs=PROCS), SPECS2,
                   llm=MockClient(seed=0, responses=[reply_bad]))
    assert len(r["candidates"]) == 2
    assert not r["candidates"][1]["ok"]
    assert "structure changed" in r["candidates"][1]["error"]

    # Out-of-bounds params reply.
    oob = dict(base_params)
    oob["express_bonus"] = 9999.0
    oob_src = set_params(TEMPLATE_SOURCE, oob)
    reply_oob = "- tweaked\n```python\n" + oob_src + "\n```"
    r = run_search(SearchConfig(method="llm_paramonly", budget=1, seed=0,
                                procs=PROCS), SPECS2,
                   llm=MockClient(seed=0, responses=[reply_oob]))
    assert not r["candidates"][1]["ok"]
    assert "params out of bounds" in r["candidates"][1]["error"]

    # Valid params-only reply is evaluated.
    good = dict(base_params)
    good["express_bonus"] = 50.0
    good_src = set_params(TEMPLATE_SOURCE, good)
    reply_good = "- tuned\n```python\n" + good_src + "\n```"
    r = run_search(SearchConfig(method="llm_paramonly", budget=1, seed=0,
                                procs=PROCS), SPECS2,
                   llm=MockClient(seed=0, responses=[reply_good]))
    assert r["candidates"][1]["ok"]
    assert r["candidates"][1]["error"] is None


def test_replies_without_code_block_are_invalid_but_count():
    r = run_search(SearchConfig(method="llm_iterative", budget=2, seed=0,
                                procs=PROCS), SPECS2,
                   llm=MockClient(seed=0, responses=["just words, no fence"]))
    assert len(r["candidates"]) == 3
    assert not r["candidates"][1]["ok"] and not r["candidates"][2]["ok"]
    assert r["candidates"][1]["cum"]["llm_calls"] == 1
    assert r["candidates"][2]["cum"]["llm_calls"] == 2


def test_param_search_deterministic():
    cfg = SearchConfig(method="param_search", budget=2, seed=123, procs=PROCS)
    a = run_search(cfg, SPECS2, llm=None)
    b = run_search(cfg, SPECS2, llm=None)
    assert [c["source"] for c in a["candidates"]] == [
        c["source"] for c in b["candidates"]]
    assert a["best_source"] == b["best_source"]


def test_budget_exceeded_truncates():
    class _BudgetClient:
        def __init__(self):
            self.n = 0
            self.fallback = MockClient(seed=0)

        def complete(self, system, user):
            self.n += 1
            if self.n >= 2:
                raise BudgetExceeded("spent")
            return self.fallback.complete(system, user)

    r = run_search(SearchConfig(method="llm_iterative", budget=3, seed=0,
                                procs=PROCS), SPECS2, llm=_BudgetClient())
    assert r["truncated"] is True
    assert len(r["candidates"]) == 2  # start + first LLM candidate
    assert r["candidates"][0]["ok"]


def test_timing_template_full_dev_reports_both():
    t0 = time.time()
    r4 = evaluate_source(TEMPLATE_SOURCE, DEV, procs=4, timeout_s=60.0)
    t4 = time.time() - t0
    t0 = time.time()
    r1 = evaluate_source(TEMPLATE_SOURCE, DEV, procs=1, timeout_s=60.0)
    t1 = time.time() - t0
    assert r4["ok"] and r1["ok"]
    assert r4["reward"] == pytest.approx(r1["reward"])
    print(f"\nTEMPLATE DEVx8 procs=4: {t4:.2f}s wall (eval {r4['wall_s']:.2f}s)")
    print(f"TEMPLATE DEVx8 procs=1: {t1:.2f}s wall (eval {r1['wall_s']:.2f}s)")


# ---------------------------------------------------------------------------
# N2/B1/B2: retryable stop, unexpected-exception handling, cum accounting
# ---------------------------------------------------------------------------

def _valid_reply():
    return "- ok\n```python\n" + TEMPLATE_SOURCE + "\n```"


def _retryable_result(msg="network error after 3 retries: getaddrinfo failed"):
    return LLMResult(text="", model="mock", error=msg, retryable=True)


def test_truncated_reason_budget_and_none():
    class _BudgetClient:
        def __init__(self):
            self.n = 0
            self.fallback = MockClient(seed=0)

        def complete(self, system, user):
            self.n += 1
            if self.n >= 2:
                raise BudgetExceeded("spent")
            return self.fallback.complete(system, user)

    r = run_search(SearchConfig(method="llm_iterative", budget=3, seed=0,
                                procs=PROCS), SPECS2, llm=_BudgetClient())
    assert r["truncated"] is True
    assert r["truncated_reason"] == "budget"

    r2 = run_search(SearchConfig(method="llm_iterative", budget=1, seed=0,
                                 procs=PROCS), SPECS2,
                    llm=MockClient(seed=0))
    assert r2["truncated"] is False
    assert r2["truncated_reason"] is None


def test_iterative_retryable_stops_with_no_extra_candidate():
    class _RetryClient:
        def complete(self, system, user):
            return _retryable_result()

    r = run_search(SearchConfig(method="llm_iterative", budget=3, seed=0,
                                procs=PROCS), SPECS2, llm=_RetryClient())
    assert r["truncated"] is True
    assert r["truncated_reason"] == "api_unavailable"
    assert len(r["candidates"]) == 1  # start only, no budget slot consumed
    assert r["candidates"][0]["idx"] == 0
    assert r["totals"]["llm_calls"] == 0


def test_iterative_retryable_after_valid_keeps_valid():
    calls = {"n": 0}

    class _MixedClient:
        def complete(self, system, user):
            calls["n"] += 1
            if calls["n"] == 1:
                return MockClient(seed=0).complete(system, user)
            return _retryable_result()

    r = run_search(SearchConfig(method="llm_iterative", budget=3, seed=0,
                                procs=PROCS), SPECS2, llm=_MixedClient())
    assert r["truncated"] is True
    assert r["truncated_reason"] == "api_unavailable"
    assert len(r["candidates"]) == 2  # start + one valid
    assert r["candidates"][1]["idx"] == 1
    assert r["totals"]["llm_calls"] == 1


def test_best_of_n_retryable_stops_with_no_extra_candidate():
    class _RetryClient:
        def complete(self, system, user):
            return _retryable_result()

    r = run_search(SearchConfig(method="llm_best_of_n", budget=2, seed=0,
                                procs=PROCS), SPECS2, llm=_RetryClient())
    assert r["truncated"] is True
    assert r["truncated_reason"] == "api_unavailable"
    assert len(r["candidates"]) == 1
    assert r["totals"]["llm_calls"] == 0


def test_best_of_n_keeps_valid_then_stops(monkeypatch):
    import concurrent.futures as cf

    class _SyncExecutor:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def submit(self, fn, *a, **k):
            fut = cf.Future()
            try:
                fut.set_result(fn(*a, **k))
            except Exception as exc:  # pragma: no cover
                fut.set_exception(exc)
            return fut

    monkeypatch.setattr(cf, "ThreadPoolExecutor", _SyncExecutor)
    calls = {"n": 0}
    inner = MockClient(seed=0)

    class _MixedClient:
        def complete(self, system, user):
            calls["n"] += 1
            if calls["n"] == 1:
                return inner.complete(system, user)
            return _retryable_result()

    r = run_search(SearchConfig(method="llm_best_of_n", budget=3, seed=0,
                                procs=PROCS), SPECS2, llm=_MixedClient())
    assert r["truncated"] is True
    assert r["truncated_reason"] == "api_unavailable"
    # start + first valid kept; retryable consumes no slot, run stops
    assert len(r["candidates"]) == 2
    assert r["candidates"][1]["ok"] is True


def test_b1_unexpected_exception_becomes_invalid_and_continues():
    calls = {"n": 0}
    inner = MockClient(seed=0)

    class _BoomClient:
        def complete(self, system, user):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("boom")
            return inner.complete(system, user)

    r = run_search(SearchConfig(method="llm_iterative", budget=2, seed=0,
                                procs=PROCS), SPECS2, llm=_BoomClient())
    assert r["truncated"] is False
    assert r["truncated_reason"] is None
    assert len(r["candidates"]) == 3  # start + invalid + valid/invalid
    first = r["candidates"][1]
    assert first["ok"] is False
    assert "boom" in first["error"]
    assert first["cum"]["llm_calls"] == 1
    assert r["candidates"][2]["cum"]["llm_calls"] == 2


def test_b2_failed_evaluation_still_counts_episodes_and_time(monkeypatch):
    import opsr.search.evaluate as eval_mod
    real = eval_mod.evaluate_source

    def fake(source, specs, **kw):
        fake.n += 1
        if fake.n == 1:
            return real(source, specs, **kw)
        return {"ok": False, "error": "timeout after 3s",
                "reward": 0.0, "per_scenario": [], "metrics_mean": {},
                "episodes": 0, "wall_s": 2.5}

    fake.n = 0
    monkeypatch.setattr(eval_mod, "evaluate_source", fake)
    r = run_search(SearchConfig(method="llm_iterative", budget=1, seed=0,
                                procs=PROCS), SPECS2,
                   llm=MockClient(seed=0, responses=[_valid_reply()]))
    assert len(r["candidates"]) == 2
    assert r["candidates"][1]["ok"] is False
    # sim_s must include the failed evaluation's 2.5 s wall time.
    assert r["candidates"][1]["cum"]["sim_s"] >= 2.5
    assert r["candidates"][1]["cum"]["evals"] == 2
