"""Tests for the environment registry and env plumbing (SPEC_DC 8)."""

from __future__ import annotations

import io
import json

import pytest

import opsr.search.evaluate as eval_mod
from opsr.envs import Env, aggregate_numeric, get_env, list_envs, register

FAKE_NAME = "fake-test-env"

FAKE_TEMPLATE = (
    'PARAMS = {"thr": 1.0}\n'
    "\n"
    "\n"
    "def decide(obs):\n"
    "    return []\n"
)

FAKE_BOUNDS = {"thr": (0.0, 2.0, "float")}

FAKE_SETS = {
    "FAKE_DEV": [{"family": "fake", "seed": 1},
                 {"family": "fake", "seed": 2}],
    "FAKE_HOLD": [{"family": "fake", "seed": 3}],
}

FAKE_SYSTEM = "Fake system prompt for plumbing tests."


def _fake_simulate(scenario, decide, record_trace=False, policy_label=""):
    """Trivial simulate: reward 1.0 when decide returns [], else 0.0."""
    actions = decide({"seed": scenario["seed"]})
    reward = 1.0 if actions == [] else 0.0
    out = {"metrics": {"custom_reward": reward, "violations": 0,
                       "first_error": None},
           "reward": reward, "violation_reasons": []}
    if record_trace:
        out["trace"] = {"fake": True}
    return out


def _fake_feedback(eval_result, show_reward):
    if not eval_result.get("ok", False):
        return f"fake evaluation failed: {eval_result.get('error')}"[:500]
    return f"fake dev reward {float(eval_result.get('reward', 0.0)):.3f}"


def _fake_headline(eval_result, show_reward):
    if not eval_result.get("ok", False):
        return f"invalid: {eval_result.get('error')}"[:100]
    return f"fake reward {float(eval_result.get('reward', 0.0)):.3f}"


def _parse_fake_spec(name):
    family, seed = name.split(":")
    return {"family": family, "seed": int(seed)}


def make_fake_env(name=FAKE_NAME):
    """Build (but do not register) the tiny fake env used by these tests."""
    return Env(
        name=name,
        make_scenario=lambda spec_dict: dict(spec_dict),
        parse_spec=_parse_fake_spec,
        spec_from_dict=lambda spec_dict: dict(spec_dict),
        sets={key: [dict(spec) for spec in specs]
              for key, specs in FAKE_SETS.items()},
        simulate=_fake_simulate,
        programs={"template": FAKE_TEMPLATE},
        template_source=FAKE_TEMPLATE,
        param_bounds=dict(FAKE_BOUNDS),
        system_prompt=FAKE_SYSTEM,
        format_feedback=_fake_feedback,
        headline=_fake_headline,
        reward_version="fake-r1",
        metric_keys=["custom_reward", "violations", "first_error"],
        aggregate_metrics=aggregate_numeric,
    )


@pytest.fixture(scope="module")
def fake_env():
    """Register the fake env once for this module."""
    env = make_fake_env()
    register(env)
    return env


def _in_process_chunk(source, chunk, record_trace, label, timeout_s,
                      env="v1"):
    """In-process stand-in for evaluate._run_chunk (same payload contract)."""
    from opsr.policy.sandbox import load_policy, validate_source

    problems = validate_source(source)
    if problems:
        return None, "invalid program: " + "; ".join(problems)
    env_obj = get_env(env)
    results = []
    for spec_dict in chunk:
        scenario = env_obj.make_scenario(dict(spec_dict))
        decide = load_policy(source)
        out = env_obj.simulate(scenario, decide, record_trace=record_trace,
                               policy_label=label)
        results.append({
            "name": f"fake:{scenario['seed']}",
            "spec": dict(spec_dict),
            "reward": float(out.get("reward", 0.0)),
            "metrics": dict(out.get("metrics", {})),
            "violation_reasons": list(out.get("violation_reasons", [])),
        })
    return results, None


# ---------------------------------------------------------------------------
# registry behaviour
# ---------------------------------------------------------------------------

def test_v1_env_wraps_existing_modules():
    from opsr.policy.programs import PARAM_BOUNDS, PROGRAMS, TEMPLATE_SOURCE
    from opsr.search import prompts as prompts_mod
    from opsr.sim.scenarios import SETS

    env = get_env("v1")
    assert env.name == "v1"
    assert env.programs == PROGRAMS
    assert env.template_source == TEMPLATE_SOURCE
    assert env.param_bounds == PARAM_BOUNDS
    assert env.system_prompt == prompts_mod.SYSTEM_PROMPT
    assert env.reward_version == "r1"
    assert sorted(env.sets) == sorted(SETS)
    assert len(env.sets["DEV"]) == len(SETS["DEV"])
    assert env.sets["DEV"][0] == SETS["DEV"][0].to_dict()
    assert env.parse_spec("surge:3").seed == 3
    assert env.metric_keys
    assert "v1" in list_envs()


def test_unknown_env_error_lists_registered():
    with pytest.raises(ValueError, match="unknown env 'nope'"):
        get_env("nope")


def test_dc_missing_message():
    try:
        import opsr.dc.env  # noqa: F401
    except ImportError:
        with pytest.raises(ValueError, match="does not exist yet"):
            get_env("dc")
    else:  # pragma: no cover - dc already exists in this checkout
        assert get_env("dc").name == "dc"


def test_register_and_list_roundtrip(fake_env):
    assert get_env(FAKE_NAME) is fake_env
    assert FAKE_NAME in list_envs()
    again = make_fake_env()
    register(FAKE_NAME, again)
    assert get_env(FAKE_NAME) is again
    register(fake_env)  # restore


# ---------------------------------------------------------------------------
# v1 equivalence: env="v1" behaves exactly like the old default
# ---------------------------------------------------------------------------

def test_evaluate_v1_equivalence():
    from opsr.policy.programs import TEMPLATE_SOURCE
    from opsr.sim.scenarios import DEV

    specs = DEV[:2]
    plain = eval_mod.evaluate_source(TEMPLATE_SOURCE, specs, procs=2,
                                     timeout_s=60.0)
    via_env = eval_mod.evaluate_source(TEMPLATE_SOURCE, specs, procs=2,
                                       timeout_s=60.0, env="v1")
    assert plain["ok"] and via_env["ok"]
    assert via_env["reward"] == plain["reward"]
    assert via_env["per_scenario"] == plain["per_scenario"]
    assert via_env["metrics_mean"] == plain["metrics_mean"]
    assert via_env["episodes"] == plain["episodes"]


def test_evaluate_unknown_env_fails_fast():
    from opsr.policy.programs import TEMPLATE_SOURCE
    from opsr.sim.scenarios import DEV

    res = eval_mod.evaluate_source(TEMPLATE_SOURCE, DEV[:1], env="nope")
    assert not res["ok"] and "unknown env" in res["error"]


def test_worker_defaults_to_v1(monkeypatch):
    from opsr.policy.programs import TEMPLATE_SOURCE
    from opsr.policy.sandbox import load_policy
    from opsr.sim.engine import simulate
    from opsr.sim.scenarios import DEV, make_scenario

    import opsr.search.worker as worker_mod

    spec = DEV[0]
    payload = {"source": TEMPLATE_SOURCE, "specs": [spec.to_dict()],
               "record_trace": False, "label": "t"}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    out_buf = io.StringIO()
    monkeypatch.setattr("sys.stdout", out_buf)
    worker_mod.main()
    obj = json.loads(out_buf.getvalue())
    assert "results" in obj and len(obj["results"]) == 1
    want = simulate(make_scenario(spec), load_policy(TEMPLATE_SOURCE))
    assert obj["results"][0]["reward"] == want["reward"]
    assert obj["results"][0]["metrics"] == want["metrics"]


# ---------------------------------------------------------------------------
# fake env: worker plumbing plus run_search end to end
# ---------------------------------------------------------------------------

def test_worker_fake_env(monkeypatch, fake_env):
    import opsr.search.worker as worker_mod

    payload = {"source": FAKE_TEMPLATE, "specs": FAKE_SETS["FAKE_DEV"],
               "record_trace": False, "label": "t", "env": FAKE_NAME}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    out_buf = io.StringIO()
    monkeypatch.setattr("sys.stdout", out_buf)
    worker_mod.main()
    obj = json.loads(out_buf.getvalue())
    assert [entry["reward"] for entry in obj["results"]] == [1.0, 1.0]
    assert all(entry["metrics"]["custom_reward"] == 1.0
               for entry in obj["results"])


def test_run_search_fake_env_param_search(monkeypatch, fake_env):
    from opsr.search.methods import SearchConfig, run_search

    monkeypatch.setattr(eval_mod, "_run_chunk", _in_process_chunk)
    cfg = SearchConfig(method="param_search", budget=2, seed=0, procs=1,
                       env=FAKE_NAME)
    res = run_search(cfg, FAKE_SETS["FAKE_DEV"], llm=None)
    assert len(res["candidates"]) == 3  # start + budget
    assert all(cand["ok"] for cand in res["candidates"])
    assert res["best_dev_reward"] == 1.0
    assert res["best_source"] is not None


def test_run_search_fake_env_llm_iterative(monkeypatch, fake_env):
    from opsr.search.llm import MockClient
    from opsr.search.methods import SearchConfig, run_search

    monkeypatch.setattr(eval_mod, "_run_chunk", _in_process_chunk)
    tweaked = FAKE_TEMPLATE.replace('"thr": 1.0', '"thr": 1.5')
    reply = "- raised thr\n```python\n" + tweaked + "\n```"

    seen = {}

    class _RecordingClient(MockClient):
        def complete(self, system, user):
            seen["system"] = system
            seen["user"] = user
            return super().complete(system, user)

    llm = _RecordingClient(seed=0, responses=[reply])
    cfg = SearchConfig(method="llm_iterative", budget=1, seed=0, procs=1,
                       env=FAKE_NAME)
    res = run_search(cfg, FAKE_SETS["FAKE_DEV"], llm=llm)
    assert len(res["candidates"]) == 2
    assert res["candidates"][1]["ok"]
    assert "thr" in res["candidates"][1]["source"]
    # The env's prompt/feedback/headline drove the call, not v1's.
    assert seen["system"] == FAKE_SYSTEM
    assert "fake dev reward 1.000" in seen["user"]


def test_search_config_defaults_to_v1():
    from opsr.search.methods import SearchConfig

    assert SearchConfig(method="template").env == "v1"
