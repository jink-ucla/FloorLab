"""Register the DC ("dc") environment with ``opsr.envs`` (SPEC_DC 8).

Importing this module registers an :class:`~opsr.envs.Env` named ``"dc"``
that wraps the DC scenario/engine/scoring/policy/prompt/feedback modules,
exposing ``DC_DEV``, ``DC_HELDOUT_IID`` and ``DC_HELDOUT_SHIFT`` spec sets.
``get_env("dc")`` imports this module lazily.
"""

from __future__ import annotations

from opsr.dc import feedback as _feedback
from opsr.dc import prompts as _prompts
from opsr.dc import programs as _programs
from opsr.dc import scenarios as _scenarios
from opsr.dc import scoring as _scoring
from opsr.dc.engine import simulate_dc
from opsr.envs import Env, register

__all__ = ["DC_ENV", "build_dc_env"]


def _make_scenario(spec_dict: dict):
    """Build a ``DCScenario`` from a JSON-safe spec dict."""
    spec = _scenarios.DCScenarioSpec.from_dict(dict(spec_dict))
    return _scenarios.make_dc_scenario(spec)


def _spec_from_dict(spec_dict: dict):
    """Parse a spec dict into a ``DCScenarioSpec``."""
    return _scenarios.DCScenarioSpec.from_dict(dict(spec_dict))


def _simulate(scenario, decide, record_trace: bool = False,
              policy_label: str = "") -> dict:
    """Run one DC day; ``policy_label`` is accepted and ignored."""
    return simulate_dc(scenario, decide, record_trace=record_trace,
                       policy_label=policy_label)


def _metric_keys() -> list[str]:
    """Exact metric keys from the dc-r1 scorer (no hardcoded names)."""
    metrics = _scoring.build_dc_metrics(
        orders_due=[], shipped={}, unshipped_due=set())
    return list(metrics.keys())


def build_dc_env() -> Env:
    """Build (but do not register) the ``"dc"`` environment."""
    sets = {key: [spec.to_dict() for spec in specs]
            for key, specs in _scenarios.DC_SETS.items()}
    return Env(
        name="dc",
        make_scenario=_make_scenario,
        parse_spec=_scenarios.parse_dc_spec,
        spec_from_dict=_spec_from_dict,
        sets=sets,
        simulate=_simulate,
        programs=dict(_programs.PROGRAMS_DC),
        template_source=_programs.TEMPLATE_DC,
        param_bounds=dict(_programs.PARAM_BOUNDS_DC),
        system_prompt=_prompts.DC_SYSTEM_PROMPT,
        format_feedback=_feedback.format_feedback,
        headline=_feedback.headline,
        reward_version=_scoring.REWARD_VERSION,
        metric_keys=_metric_keys(),
        get_params=_programs.get_params,
        set_params=_programs.set_params,
        clip_params=_programs.clip_params,
        params_in_bounds=_programs.params_in_bounds,
        structure_signature=_programs.structure_signature,
    )


DC_ENV = build_dc_env()
register(DC_ENV)
