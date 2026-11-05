"""Tests for the LLM layer: client, mock, prompts, feedback (SPEC 6). No network."""

import io
import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from opsr.search import llm
from opsr.search.feedback import format_feedback, headline
from opsr.search.llm import (
    BudgetExceeded,
    LLMResult,
    MetaChatClient,
    MockClient,
    compute_usd,
)
from opsr.search.prompts import (
    SYSTEM_PROMPT,
    build_user_prompt,
    extract_program,
    extract_summary,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._data


def _usage_payload(text="hello", prompt=1000, completion=500,
                   cached=100, reasoning=50):
    return {
        "choices": [{"message": {"content": text}}],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "prompt_tokens_details": {"cached_tokens": cached},
            "completion_tokens_details": {"reasoning_tokens": reasoning},
        },
    }


def _req_header(req, name):
    for store in (getattr(req, "headers", {}),
                  getattr(req, "unredirected_hdrs", {})):
        for key, value in store.items():
            if key.lower() == name.lower():
                return value
    return None


def _metrics(**kw):
    base = {
        "n_orders": 120, "n_done": 118, "n_on_time": 100, "n_late": 18,
        "n_unfinished": 2, "on_time_rate": 0.833,
        "weighted_on_time_rate": 0.810, "express_on_time_rate": 0.750,
        "standard_on_time_rate": 0.830, "mean_cycle_time": 52.1,
        "p90_cycle_time": 90.4, "mean_lateness": 12.0, "regular_cost": 1500.0,
        "overtime_minutes": 20.0, "overtime_cost": 15.0,
        "operating_cost": 1515.0, "overtime_ratio": 0.010,
        "worker_busy_frac": 0.65, "station_busy_frac": 0.70,
        "mean_waiting_pick": 8.3, "mean_waiting_pack": 2.1,
        "max_waiting_pick": 20.0, "max_waiting_pack": 7.0, "n_batches": 40,
        "mean_batch_orders": 2.4, "violations": 2, "policy_errors": 0,
        "first_error": None,
    }
    base.update(kw)
    return base


def _eval_result(n=2, reward=0.734):
    per = [{
        "name": f"base:{i + 1}",
        "spec": {"family": "base", "seed": i + 1},
        "reward": reward,
        "metrics": _metrics(),
        "violation_reasons": ["worker W01 is busy", "station S2 is down"],
    } for i in range(n)]
    return {"ok": True, "error": None, "reward": reward,
            "per_scenario": per, "metrics_mean": _metrics(),
            "episodes": n, "wall_s": 1.2}


# ---------------------------------------------------------------------------
# pricing
# ---------------------------------------------------------------------------

def test_compute_usd_spark():
    assert compute_usd("muse-spark-1.3", 1000, 100, 500) == pytest.approx(
        (900 * 1.25 + 100 * 0.15 + 500 * 4.25) / 1e6)


def test_compute_usd_unknown_model_uses_dearest():
    dearest = compute_usd("muse-wonder-1.0", 1000, 0, 1000)
    assert compute_usd("no-such-model", 1000, 0, 1000) == pytest.approx(dearest)


# ---------------------------------------------------------------------------
# MetaChatClient: successful reply
# ---------------------------------------------------------------------------

def test_successful_reply(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "test-key-123")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["url"] = req.full_url
        seen["auth"] = _req_header(req, "Authorization")
        seen["timeout"] = timeout
        seen["body"] = json.loads(req.data.decode("utf-8"))
        return _FakeResponse(_usage_payload(text="done!"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    client = MetaChatClient(model="muse-spark-1.3", label="t")
    res = client.complete("sys", "usr")

    assert seen["url"] == "https://api.meta.ai/v1/chat/completions"
    assert seen["body"]["model"] == "muse-spark-1.3"
    assert seen["body"]["messages"] == [
        {"role": "developer", "content": "sys"},
        {"role": "user", "content": "usr"}]
    assert seen["body"]["max_completion_tokens"] == 16000
    assert seen["body"]["reasoning_effort"] == "medium"
    assert seen["auth"] == "Bearer test-key-123"
    assert res.error is None
    assert res.text == "done!"
    assert (res.input_tokens, res.cached_tokens, res.output_tokens,
            res.reasoning_tokens) == (1000, 100, 500, 50)
    assert res.usd == pytest.approx(
        (900 * 1.25 + 100 * 0.15 + 500 * 4.25) / 1e6)
    assert client.totals["calls"] == 1
    assert client.totals["input"] == 1000
    assert client.totals["cached"] == 100
    assert client.totals["output"] == 500
    assert client.totals["reasoning"] == 50
    assert client.totals["usd"] == pytest.approx(res.usd)


def test_missing_usage_fields_default_to_zero(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResponse(
                            {"choices": [{"message": {"content": "hi"}}]}))
    res = MetaChatClient().complete("s", "u")
    assert res.error is None and res.text == "hi"
    assert (res.input_tokens, res.cached_tokens, res.output_tokens,
            res.reasoning_tokens) == (0, 0, 0, 0)
    assert res.usd == 0.0


# ---------------------------------------------------------------------------
# MetaChatClient: retry, errors, budgets, ledger
# ---------------------------------------------------------------------------

def test_429_then_success_retries(monkeypatch):
    import time as time_mod
    monkeypatch.setenv("MODEL_API_KEY", "k")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    calls = {"n": 0}
    sleeps = []
    monkeypatch.setattr(time_mod, "sleep", lambda s: sleeps.append(s))

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests",
                                         {}, io.BytesIO(b"slow down"))
        return _FakeResponse(_usage_payload(text="recovered"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    res = MetaChatClient().complete("s", "u")
    assert res.error is None
    assert res.text == "recovered"
    assert calls["n"] == 2
    assert len(sleeps) == 1 and sleeps[0] >= 1.0


def test_400_returns_error_without_exception_or_key(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "SECRET-KEY-XYZ")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request",
                                     {}, io.BytesIO(b"bad model param"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    res = MetaChatClient().complete("s", "u")  # must not raise
    assert res.error is not None
    assert "400" in res.error
    assert "SECRET-KEY-XYZ" not in res.error


def test_budget_refusal_from_ledger(monkeypatch, tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    rows = [
        {"ts": 1.0, "label": "", "model": "m", "path": "/chat/completions",
         "input": 10, "cached": 0, "output": 10, "reasoning": 0, "usd": 0.3},
        {"ts": 2.0, "label": "", "model": "m", "path": "/chat/completions",
         "input": 10, "cached": 0, "output": 10, "reasoning": 0, "usd": 0.3},
    ]
    ledger.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    monkeypatch.setenv("META_LEDGER", str(ledger))
    monkeypatch.setenv("META_BUDGET_USD", "0.5")

    def boom(req, timeout=None):
        raise AssertionError("must not touch the network")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(BudgetExceeded):
        MetaChatClient().complete("s", "u")


def test_budget_refusal_from_max_usd(monkeypatch):
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)

    def boom(req, timeout=None):
        raise AssertionError("must not touch the network")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    client = MetaChatClient(max_usd=0.01)
    client.totals["usd"] = 0.02
    with pytest.raises(BudgetExceeded):
        client.complete("s", "u")


def test_ledger_line_exact_keys(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    path = tmp_path / "spend.jsonl"
    monkeypatch.setenv("META_LEDGER", str(path))
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResponse(
                            _usage_payload(prompt=200, completion=300,
                                           cached=20, reasoning=5)))
    res = MetaChatClient(model="muse-spark-1.3", label="lbl").complete("s", "u")
    assert res.error is None
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    obj = json.loads(lines[0])
    assert set(obj.keys()) == {"ts", "label", "model", "path", "input",
                               "cached", "output", "reasoning", "usd"}
    assert obj["label"] == "lbl"
    assert obj["model"] == "muse-spark-1.3"
    assert obj["path"] == "/chat/completions"
    assert (obj["input"], obj["cached"], obj["output"],
            obj["reasoning"]) == (200, 20, 300, 5)
    assert obj["usd"] == pytest.approx(res.usd)


def test_ledger_label_falls_back_to_env(monkeypatch, tmp_path):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    path = tmp_path / "spend.jsonl"
    monkeypatch.setenv("META_LEDGER", str(path))
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    monkeypatch.setenv("META_LABEL", "env-label")
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: _FakeResponse(
                            _usage_payload()))
    MetaChatClient().complete("s", "u")
    obj = json.loads(path.read_text(encoding="utf-8").strip())
    assert obj["label"] == "env-label"


# ---------------------------------------------------------------------------
# MockClient
# ---------------------------------------------------------------------------

_SMALL_TEMPLATE = ('PARAMS = {"a": 1, "b": 2.0, "c": True}\n'
                   'def decide(obs):\n    return []\n')
_SMALL_BOUNDS = {"a": (0, 10, "int"), "b": (0.0, 5.0, "float"),
                 "c": (0, 1, "bool")}


def test_mock_does_not_import_policy_module():
    root = Path(__file__).resolve().parent.parent
    subprocess.run(
        [sys.executable, "-c",
         "import opsr.search.llm, sys; assert 'opsr.policy' not in sys.modules"],
        cwd=str(root),
        check=True,
        capture_output=True,
    )


def test_mock_responses_cycle_in_order():
    mock = MockClient(seed=0, responses=["r1", "r2"])
    got = [mock.complete("sys", "user").text for _ in range(3)]
    assert got == ["r1", "r2", "r1"]


def test_mock_fake_usage():
    mock = MockClient(seed=0, responses=["hello"])
    res = mock.complete("ab", "cdef")
    assert res.input_tokens == len("ab" + "cdef") // 4
    assert res.output_tokens == 500
    assert res.cached_tokens == 0
    assert res.usd == 0
    assert res.error is None


def test_mock_perturbs_params_within_bounds():
    mock = MockClient(seed=1, template_source=_SMALL_TEMPLATE,
                      param_bounds=_SMALL_BOUNDS)
    res = mock.complete("system", "user")
    assert res.text.startswith("- adjusted parameters")
    program = extract_program(res.text)
    assert program is not None and "def decide" in program
    namespace: dict = {}
    exec(compile(program, "<mock>", "exec"), namespace)  # noqa: S102
    params = namespace["PARAMS"]
    assert 0 <= params["a"] <= 10 and isinstance(params["a"], int)
    assert 0.0 <= params["b"] <= 5.0
    assert params["c"] in (True, False)


def test_mock_is_deterministic_for_same_seed():
    m1 = MockClient(seed=7, template_source=_SMALL_TEMPLATE,
                    param_bounds=_SMALL_BOUNDS)
    m2 = MockClient(seed=7, template_source=_SMALL_TEMPLATE,
                    param_bounds=_SMALL_BOUNDS)
    assert m1.complete("s", "u").text == m2.complete("s", "u").text


# ---------------------------------------------------------------------------
# prompts
# ---------------------------------------------------------------------------

def test_system_prompt_covers_contract():
    words = len(SYSTEM_PROMPT.split())
    assert 1000 <= words <= 1800
    for term in ("weighted_on_time_rate", "overtime_ratio", "decide(obs)",
                 "waiting-pack", "station_down", "```python", "math",
                 "switch_time", "violations", "r1"):
        assert term in SYSTEM_PROMPT
    assert "0.5" in SYSTEM_PROMPT and "0.002" in SYSTEM_PROMPT


def test_system_prompt_matches_simulator():
    from opsr.sim import scenarios as sc

    base = sc.BASE
    assert str(float(base["base_rate"])) in SYSTEM_PROMPT
    for zone, minutes in base["travel"].items():
        assert zone in SYSTEM_PROMPT
        assert str(float(minutes)) in SYSTEM_PROMPT
    for key, minutes in base["sla"].items():
        assert f"{float(minutes):g}" in SYSTEM_PROMPT
    share = float(base["express_share"])
    assert f"{share * 100.0:g}" in SYSTEM_PROMPT
    assert f"{(1.0 - share) * 100.0:g}" in SYSTEM_PROMPT
    profile = getattr(sc, "_profile", None)
    assert profile is not None
    for probe in (0.0, 150.0, 350.0):
        assert f"{float(profile(probe)):g}" in SYSTEM_PROMPT


def test_build_user_prompt_sections():
    prompt = build_user_prompt(
        parent_source="def decide(obs):\n    return []",
        feedback="some feedback",
        history=[{"summary": "tried batching", "headline": "reward 0.500"},
                 {"summary": "tuned pack", "headline": "reward 0.600"}])
    assert "Current program" in prompt
    assert "Evaluation of the current program" in prompt
    assert "Previous attempts (oldest first)" in prompt
    assert prompt.index("reward 0.500") < prompt.index("reward 0.600")
    assert "def decide(obs):" in prompt

    plain = build_user_prompt(parent_source="src")
    assert "Current program" in plain
    assert "Previous attempts" not in plain
    assert "Evaluation of the current program" not in plain


def test_build_user_prompt_param_only():
    prompt = build_user_prompt(parent_source="src", param_only=True,
                               param_bounds=_SMALL_BOUNDS)
    assert "PARAMS" in prompt
    assert "character for character" in prompt
    for name in ("a", "b", "c"):
        assert name in prompt


def test_extract_program_fences():
    assert extract_program("```python\nCODE1\n```") == "CODE1"
    assert extract_program("```py\nCODE2\n```") == "CODE2"
    assert extract_program("```\nCODE3\n```") == "CODE3"
    multi = "first ```python\nOLD\n``` middle ```py\nNEW\n```"
    assert extract_program(multi) == "NEW"
    assert extract_program("no fences here") is None
    assert extract_summary("no fences here") == "no fences here"


def test_extract_summary_truncates():
    text = "x" * 500 + "\n```python\nCODE\n```"
    assert extract_summary(text) == "x" * 400
    assert extract_program(text) == "CODE"


# ---------------------------------------------------------------------------
# feedback
# ---------------------------------------------------------------------------

def test_feedback_full_shows_reward_components():
    out = format_feedback(_eval_result(2, 0.734), show_reward=True)
    assert "0.734" in out
    for label in ("weighted_on_time_rate", "express_on_time_rate",
                  "standard_on_time_rate", "overtime_ratio", "violations"):
        assert label in out
    assert "base:1" in out and "base:2" in out
    assert len(out) <= 4000


def test_feedback_no_reward_hides_scores():
    ev = _eval_result(2, 0.734)
    out = format_feedback(ev, show_reward=False)
    lowered = out.lower()
    for banned in ("reward", "on_time", "on-time", "overtime", "violations"):
        assert banned not in lowered
    assert "0.734" not in out
    # diagnostics remain
    assert "base:1" in out
    assert "52.1" in out  # mean cycle time still reported


def test_feedback_stays_short_for_8_scenarios():
    ev = _eval_result(8, 0.701)
    assert len(format_feedback(ev, show_reward=True)) <= 4000
    assert len(format_feedback(ev, show_reward=False)) <= 4000
    lowered = format_feedback(ev, show_reward=False).lower()
    for banned in ("reward", "on_time", "on-time", "overtime", "violations"):
        assert banned not in lowered


def test_feedback_shows_evaluation_time_in_both_modes():
    ev = _eval_result(2, 0.734)
    full = format_feedback(ev, show_reward=True)
    quiet = format_feedback(ev, show_reward=False)
    assert "evaluation time: 1.2 s for 2 episodes" in full
    assert "evaluation time: 1.2 s for 2 episodes" in quiet
    assert len(full) <= 4000 and len(quiet) <= 4000


def test_feedback_failed_evaluation():
    out = format_feedback({"ok": False, "error": "boom happened"},
                          show_reward=True)
    assert "boom happened" in out
    assert format_feedback({"ok": False, "error": "boom happened"},
                           show_reward=False) == out


def test_headlines():
    assert headline(_eval_result(2, 0.734), True) == "reward 0.734"
    quiet = headline(_eval_result(2, 0.734), False)
    assert "reward" not in quiet.lower()
    assert "52.1" in quiet and "unfinished" in quiet
    bad = headline({"ok": False, "error": "invalid program: nope"}, True)
    assert bad.startswith("invalid:")
    assert isinstance(llm.LLMResult(text="t"), LLMResult)


def test_append_ledger_line_concurrent(tmp_path):
    """4 subprocesses x 100 + 4 threads x 50 appends: all 600 lines survive."""
    import threading

    from opsr.search.llm import append_ledger_line

    ledger = tmp_path / "concurrent.jsonl"
    ledger.write_text("", encoding="utf-8")
    n_procs, per_proc = 4, 100
    n_threads, per_thread = 4, 50
    worker_code = (
        "import sys, json\n"
        "from opsr.search.llm import append_ledger_line\n"
        "path = sys.argv[1]\n"
        "wid = sys.argv[2]\n"
        "n = int(sys.argv[3])\n"
        "for i in range(n):\n"
        "    append_ledger_line(path, json.dumps({\"w\": wid, \"i\": i}))\n"
    )
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", worker_code, str(ledger), f"p{k}",
             str(per_proc)]
        )
        for k in range(n_procs)
    ]

    def _thread_work(tid):
        for i in range(per_thread):
            append_ledger_line(
                str(ledger), json.dumps({"w": f"t{tid}", "i": i}))

    threads = [threading.Thread(target=_thread_work, args=(t,))
               for t in range(n_threads)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    for p in procs:
        p.wait(timeout=60)
        assert p.returncode == 0

    lines = ledger.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == n_procs * per_proc + n_threads * per_thread
    objs = [json.loads(line) for line in lines]
    seen = {(o["w"], o["i"]) for o in objs}
    expected = ({(f"p{k}", i) for k in range(n_procs) for i in range(per_proc)}
                | {(f"t{t}", i) for t in range(n_threads)
                   for i in range(per_thread)})
    assert seen == expected


# ---------------------------------------------------------------------------
# N1: extended retry with total-wait budget (network outage behaviour)
# ---------------------------------------------------------------------------

def _patch_clock(monkeypatch, sleeps, now):
    import time as time_mod
    import opsr.search.llm as llm_mod

    def _sleep(s):
        sleeps.append(s)
        now[0] += s

    monkeypatch.setattr(time_mod, "sleep", _sleep)
    monkeypatch.setattr(time_mod, "monotonic", lambda: now[0])
    monkeypatch.setattr(llm_mod.random, "uniform", lambda a, b: 0.0)


def test_retry_then_success_across_simulated_outage(monkeypatch, capsys):
    import time as time_mod
    monkeypatch.setenv("MODEL_API_KEY", "k")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    sleeps: list = []
    now = [1000.0]
    _patch_clock(monkeypatch, sleeps, now)
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        if calls["n"] <= 3:
            raise urllib.error.URLError(OSError("getaddrinfo failed"))
        return _FakeResponse(_usage_payload(text="back online"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    res = MetaChatClient(max_wait_s=1800).complete("s", "u")
    assert res.error is None
    assert res.text == "back online"
    assert getattr(res, "retryable", False) is False
    assert calls["n"] == 4
    assert sleeps == [1.0, 2.0, 4.0]
    err = capsys.readouterr().err
    assert err.count("retry") == 3
    assert "getaddrinfo failed" in err
    assert "SECRET" not in err


def test_exhaustion_returns_retryable_with_reason(monkeypatch, capsys):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    sleeps: list = []
    now = [0.0]
    _patch_clock(monkeypatch, sleeps, now)

    def fake_urlopen(req, timeout=None):
        raise urllib.error.URLError(OSError("getaddrinfo failed"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    res = MetaChatClient(max_wait_s=7).complete("s", "u")
    assert res.error is not None
    assert "getaddrinfo failed" in res.error
    assert getattr(res, "retryable", False) is True
    # waits 1, 2, 4 overshoot the 7 s budget, then exhaustion
    assert sleeps == [1.0, 2.0, 4.0]
    assert sum(sleeps) >= 7
    err = capsys.readouterr().err
    assert "retry" in err


def test_http_503_exhaustion_is_retryable_with_snippet(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    sleeps: list = []
    now = [0.0]
    _patch_clock(monkeypatch, sleeps, now)

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable",
                                     {}, io.BytesIO(b"server overloaded"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    res = MetaChatClient(max_wait_s=3).complete("s", "u")
    assert res.error is not None
    assert "503" in res.error
    assert "server overloaded" in res.error
    assert getattr(res, "retryable", False) is True
    assert sleeps == [1.0, 2.0]


def test_400_not_retried_and_not_retryable(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "SECRET-KEY-XYZ")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    sleeps: list = []
    now = [0.0]
    _patch_clock(monkeypatch, sleeps, now)
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request",
                                     {}, io.BytesIO(b"bad model param"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    res = MetaChatClient(max_wait_s=100).complete("s", "u")
    assert res.error is not None
    assert "400" in res.error
    assert getattr(res, "retryable", False) is False
    assert calls["n"] == 1
    assert sleeps == []
    assert "SECRET-KEY-XYZ" not in res.error


def test_backoff_capped_at_60s(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    monkeypatch.delenv("META_LEDGER", raising=False)
    monkeypatch.delenv("META_BUDGET_USD", raising=False)
    sleeps: list = []
    now = [0.0]
    _patch_clock(monkeypatch, sleeps, now)
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        if calls["n"] <= 8:
            raise urllib.error.URLError(OSError("WinError 10060"))
        return _FakeResponse(_usage_payload(text="ok"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    res = MetaChatClient(max_wait_s=10000).complete("s", "u")
    assert res.error is None
    assert sleeps[:7] == [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0]
    assert sleeps[7] == 60.0
    assert "WinError 10060" not in res.error if res.error else True


def test_max_wait_s_default_is_1800():
    import inspect
    sig = inspect.signature(MetaChatClient.__init__)
    assert sig.parameters["max_wait_s"].default == 1800
    assert MetaChatClient().max_wait_s == 1800
