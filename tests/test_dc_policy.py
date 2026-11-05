"""Tests for DC policy programs, prompts, feedback and env (DC-POLICY).

Covers SPEC_DC sections 4-6 and 8: the three DC programs validate and
run cleanly on DC_DEV, TEMPLATE_DC beats WAVE_DC, the feedback
no-reward guarantee holds, the "dc" env registers with its three sets,
and evaluate/run_search work with env="dc".

Timing: full-day DEV evaluations run once per program (cached in this
module, 8-way parallel); search tests use tiny-volume specs.
"""

from __future__ import annotations

import pytest

from opsr.dc import feedback as dc_feedback
from opsr.dc import prompts as dc_prompts
from opsr.dc.programs import (
    FIFO_DC,
    PARAM_BOUNDS_DC,
    PROGRAMS_DC,
    TEMPLATE_DC,
    WAVE_DC,
    clip_params,
    get_params,
    params_in_bounds,
    set_params,
    structure_signature,
)
from opsr.dc.scenarios import DC_BASE, DCScenarioSpec
from opsr.envs import get_env
from opsr.policy.sandbox import load_policy, validate_source
from opsr.search.evaluate import evaluate_source

DEV_PROGRAMS = {"fifo_dc": FIFO_DC, "wave_dc": WAVE_DC, "template_dc": TEMPLATE_DC}
SEARCH_METHODS = ["param_search", "llm_best_of_n", "llm_iterative",
                  "llm_iterative_noreward", "llm_iterative_nohistory",
                  "llm_paramonly"]
ALL_METHODS = ["fifo", "edf", "template"] + SEARCH_METHODS

# Full-day DEV evaluations are slow: run once per program, reuse everywhere.
_DEV_CACHE: dict[str, dict] = {}


def _dev_eval(name: str) -> dict:
    if name not in _DEV_CACHE:
        env = get_env("dc")
        _DEV_CACHE[name] = evaluate_source(
            env.programs[name], env.sets["DC_DEV"], procs=8,
            timeout_s=600.0, env="dc")
    return _DEV_CACHE[name]


def _tiny_specs() -> list[dict]:
    """Two fast specs (reduced demand, same code path) for search tests."""
    return [DCScenarioSpec("normal", seed, "classic_1block_U",
                           overrides={"demand_multiplier": 0.05}).to_dict()
            for seed in (1, 2)]


# ---------------------------------------------------------------------------
# programs: validation, PARAMS helpers, template shape
# ---------------------------------------------------------------------------

def test_programs_validate_and_load():
    for name, src in DEV_PROGRAMS.items():
        assert validate_source(src) == [], (name, validate_source(src))
        assert callable(load_policy(src)), name


def test_template_line_limit_and_defaults():
    assert len(TEMPLATE_DC.splitlines()) <= 200
    params = get_params(TEMPLATE_DC)
    assert set(params) == set(PARAM_BOUNDS_DC)
    assert params_in_bounds(params)


def test_param_helpers_roundtrip():
    params = get_params(TEMPLATE_DC)
    sig_before = structure_signature(TEMPLATE_DC)
    moved = dict(params)
    for key, (low, high, kind) in PARAM_BOUNDS_DC.items():
        moved[key] = low if kind != "bool" else (not params[key])
    clipped = clip_params(moved)
    assert params_in_bounds(clipped)
    assert structure_signature(set_params(TEMPLATE_DC, clipped)) == sig_before
    assert get_params(set_params(TEMPLATE_DC, clipped)) == clipped
    # Out-of-range values clip back into bounds.
    wild = {k: (10 ** 9 if b[2] != "bool" else "yes")
            for k, b in PARAM_BOUNDS_DC.items()}
    assert params_in_bounds(clip_params(wild))


def test_program_aliases_cover_fixed_methods():
    for key in ("fifo", "edf", "template"):
        assert key in PROGRAMS_DC
        assert validate_source(PROGRAMS_DC[key]) == []


# ---------------------------------------------------------------------------
# prompts
# ---------------------------------------------------------------------------

def test_dc_system_prompt_tracks_dc_base():
    prompt = dc_prompts.DC_SYSTEM_PROMPT
    assert len(prompt) > 3000
    # dc-r1 objective with exact numbers read from DC_BASE.
    assert "-controllable_cost_per_order" in prompt
    assert "0.01" in prompt and "min(violations, 100)" in prompt
    for key in ("shift_end", "horizon", "wage_per_hour", "overtime_mult",
                "cart_max_orders", "cart_max_units", "walk_m_per_min",
                "load_cutoff_min"):
        assert f"{float(DC_BASE[key]):g}" in prompt, key
    assert f"{float(DC_BASE['penalty_late']['express']):g}" in prompt
    assert f"{float(DC_BASE['penalty_unshipped']['standard']):g}" in prompt
    # Mechanics, feasibility, sandbox, efficiency, output format.
    for token in ("pickable", "route_methods", "s_shape", "decide(obs)",
                  "PARAMS", "replenish", "overtime window",
                  "```python", "5 ms", "violations"):
        assert token in prompt, token
    # v1 helpers are re-exported and usable.
    assert callable(dc_prompts.build_user_prompt)
    assert callable(dc_prompts.extract_program)


def test_dc_system_prompt_size_guidance():
    prompt = dc_prompts.DC_SYSTEM_PROMPT
    assert "20,000" in prompt
    assert "40,000" in prompt
    assert "rejected without evaluation" in prompt
    assert str(len(TEMPLATE_DC)) in prompt
    for token in ("reuse and edit", "instead of rewriting",
                  "no long comments", "under 20,000"):
        assert token in prompt, token


# ---------------------------------------------------------------------------
# programs on DC_DEV: zero violations/errors, template beats wave
# ---------------------------------------------------------------------------

def test_programs_run_clean_on_dev():
    for name in DEV_PROGRAMS:
        res = _dev_eval(name)
        assert res["ok"], (name, res.get("error"))
        assert res["episodes"] == len(get_env("dc").sets["DC_DEV"])
        for entry in res["per_scenario"]:
            metrics = entry["metrics"]
            assert metrics["violations"] == 0, (name, entry["name"])
            assert metrics["policy_errors"] == 0, (name, entry["name"])


def test_template_beats_wave_on_dev():
    wave = _dev_eval("wave_dc")
    template = _dev_eval("template_dc")
    assert wave["ok"] and template["ok"]
    assert template["reward"] >= wave["reward"], (
        template["reward"], wave["reward"])


# ---------------------------------------------------------------------------
# feedback guarantees
# ---------------------------------------------------------------------------

_NO_REWARD_BANNED = ["reward", "cost", "$", "penalt", "on_time", "on-time",
                     "on time", "overtime", "late", "unshipped", "shipped",
                     "violat", "express", "standard"]


def test_feedback_reward_mode_mentions_scores():
    res = _dev_eval("template_dc")
    text = dc_feedback.format_feedback(res, True)
    assert len(text) <= 4000
    assert "reward" in text and "on-time" in text
    assert "violations" in text


def test_feedback_no_reward_guarantee():
    res = _dev_eval("template_dc")
    assert len(res["per_scenario"]) == 8
    blind = dc_feedback.format_feedback(res, False)
    assert len(blind) <= 4000
    lowered = blind.lower()
    for token in _NO_REWARD_BANNED:
        assert token not in lowered, token
    # Operational diagnostics remain visible.
    for token in ["travel share", "tour", "congest", "stockout", "replen",
                  "util pick", "pack ", "down station"]:
        assert token in lowered, token
    head = dc_feedback.headline(res, False)
    assert len(head) <= 200 and "\n" not in head
    for token in _NO_REWARD_BANNED:
        assert token not in head.lower(), token
    assert "reward" in dc_feedback.headline(res, True)


def test_feedback_failure_modes():
    bad = {"ok": False, "error": "boom"}
    assert "boom" in dc_feedback.format_feedback(bad, True)
    assert "boom" in dc_feedback.format_feedback(bad, False)
    assert "boom" in dc_feedback.headline(bad, True)


# ---------------------------------------------------------------------------
# env registration and plumbing
# ---------------------------------------------------------------------------

def test_dc_env_registration():
    env = get_env("dc")
    assert env.name == "dc"
    assert set(env.sets) == {"DC_DEV", "DC_HELDOUT_IID", "DC_HELDOUT_SHIFT"}
    assert len(env.sets["DC_DEV"]) == 8
    assert len(env.sets["DC_HELDOUT_IID"]) == 8
    assert len(env.sets["DC_HELDOUT_SHIFT"]) == 14
    assert env.programs["template_dc"] == TEMPLATE_DC
    assert env.template_source == TEMPLATE_DC
    assert env.param_bounds == PARAM_BOUNDS_DC
    assert env.system_prompt == dc_prompts.DC_SYSTEM_PROMPT
    assert env.reward_version == "dc-r1"
    from opsr.dc.scoring import build_dc_metrics
    assert env.metric_keys == list(build_dc_metrics(
        orders_due=[], shipped={}, unshipped_due=set()).keys())
    spec = env.parse_spec("normal:3@classic_1block_U")
    assert (spec.family, spec.seed, spec.layout) == ("normal", 3, "classic_1block_U")
    scenario = env.make_scenario(env.sets["DC_DEV"][0])
    assert scenario.name == "normal:1@classic_1block_U"
    tiny = env.make_scenario(_tiny_specs()[0])
    out = env.simulate(tiny, load_policy(FIFO_DC))
    assert {"metrics", "reward", "violation_reasons"} <= set(out)


def test_evaluate_source_dc_two_specs():
    env = get_env("dc")
    # WAVE_DC: a real full-volume DC check that stays fast.
    res = evaluate_source(WAVE_DC, env.sets["DC_DEV"][:2], procs=2,
                          timeout_s=300.0, env="dc")
    assert res["ok"], res.get("error")
    assert res["episodes"] == 2
    assert "on_time_rate" in res["metrics_mean"]
    assert len(dc_feedback.format_feedback(res, True)) <= 4000


def test_run_search_all_methods_budget_2():
    from opsr.search.llm import MockClient
    from opsr.search.methods import SearchConfig, run_search

    specs = _tiny_specs()
    for method in ALL_METHODS:
        cfg = SearchConfig(method=method, budget=2, seed=0, procs=1, env="dc")
        res = run_search(cfg, specs, llm=MockClient(seed=0))
        assert res["best_source"], method
        want_n = 1 if method in ("fifo", "edf", "template") else 3
        assert len(res["candidates"]) == want_n, (method, len(res["candidates"]))
        assert isinstance(res["best_dev_reward"], float), method


def test_zz_dev_summary_table():
    """Print each program's DC_DEV means (brief section: final report)."""
    wage = float(DC_BASE["wage_per_hour"]) * float(DC_BASE["overtime_mult"])
    print("\nDC_DEV summary (8 scenarios):")
    for name in DEV_PROGRAMS:
        res = _dev_eval(name)
        per = res["per_scenario"]
        n = len(per)
        mean = lambda k: sum(float(e["metrics"][k]) for e in per) / n
        ot_hours = mean("overtime_cost") / wage
        print(f"{name:12s} reward {res['reward']:+.3f} "
              f"on-time {mean('on_time_rate'):.3f} "
              f"unshipped {mean('n_unshipped'):.1f} "
              f"overtime {ot_hours:.1f}h "
              f"{res['wall_s'] / max(n, 1):.1f}s/day")
