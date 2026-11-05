"""Environment registry for search and experiments (SPEC_DC section 8).

An :class:`Env` bundles everything the search machinery (``opsr/search``)
and the experiment machinery (``experiments``) needs from a simulator
environment: scenario construction, simulation, policy programs, the LLM
system prompt, feedback formatting and scoring metadata.

``"v1"`` wraps the existing modules (``opsr.sim``, ``opsr.policy``,
``opsr.search.prompts``, ``opsr.search.feedback``) and is the default
everywhere, with byte-identical behaviour. ``"dc"`` is registered lazily:
:func:`get_env` imports ``opsr.dc.env`` on first use, which must call
:func:`register`; while that module does not exist yet a clear error is
raised.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class Env:
    """One registered simulation environment (SPEC_DC section 8)."""

    name: str
    make_scenario: Callable[[dict], Any]
    parse_spec: Callable[[str], Any]
    spec_from_dict: Callable[[dict], Any]
    sets: dict[str, list[dict]]
    simulate: Callable[..., dict]
    programs: dict[str, str]
    template_source: str
    param_bounds: dict[str, tuple]
    system_prompt: str
    format_feedback: Callable[[dict, bool], str]
    headline: Callable[[dict, bool], str]
    reward_version: str
    metric_keys: list[str]
    get_params: Callable[[str], dict] | None = None
    set_params: Callable[[str, dict], str] | None = None
    clip_params: Callable[[dict], dict] | None = None
    params_in_bounds: Callable[[dict], bool] | None = None
    structure_signature: Callable[[str], str] | None = None
    aggregate_metrics: Callable[[list[dict]], dict] | None = None

    def __post_init__(self) -> None:
        """Fill PARAMS/aggregation helpers with generic defaults."""
        from opsr.policy import programs as _programs

        if self.get_params is None:
            self.get_params = _programs.get_params
        if self.set_params is None:
            self.set_params = _programs.set_params
        if self.structure_signature is None:
            self.structure_signature = _programs.structure_signature
        if self.clip_params is None:
            bounds = self.param_bounds
            self.clip_params = lambda params: clip_to_bounds(params, bounds)
        if self.params_in_bounds is None:
            bounds = self.param_bounds
            self.params_in_bounds = lambda params: params_within_bounds(
                params, bounds)
        if self.aggregate_metrics is None:
            self.aggregate_metrics = aggregate_numeric


def clip_to_bounds(params: dict, bounds: dict) -> dict:
    """Clip each known param to its bounds, coercing to the declared kind."""
    out = dict(params)
    for key, (low, high, kind) in bounds.items():
        if key not in out:
            continue
        value = out[key]
        if kind == "bool":
            if isinstance(value, bool):
                out[key] = value
            elif isinstance(value, (int, float)):
                out[key] = bool(value)
            else:
                out[key] = True
        elif kind == "int":
            try:
                number = int(round(float(value)))
            except (TypeError, ValueError):
                number = int(low)
            out[key] = min(int(high), max(int(low), number))
        else:
            try:
                number = float(value)
            except (TypeError, ValueError):
                number = float(low)
            out[key] = min(float(high), max(float(low), number))
    return out


def params_within_bounds(params: dict, bounds: dict) -> bool:
    """Check that every bounded param is present and within bounds."""
    if set(params.keys()) != set(bounds.keys()):
        return False
    for key, (low, high, kind) in bounds.items():
        value = params[key]
        if kind == "bool":
            if isinstance(value, bool):
                continue
            if isinstance(value, int) and value in (0, 1):
                continue
            return False
        if kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                return False
            if value < low or value > high:
                return False
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return False
            if value < low or value > high:
                return False
    return True


def aggregate_numeric(metrics_list: list[dict]) -> dict:
    """Unweighted mean of numeric values; ``first_error`` takes first non-None."""
    if not metrics_list:
        return {}
    out: dict = {}
    for key in metrics_list[0].keys():
        if key == "first_error":
            chosen = None
            for metrics in metrics_list:
                if metrics.get(key) is not None:
                    chosen = metrics[key]
                    break
            out[key] = chosen
        else:
            out[key] = sum(float(m[key]) for m in metrics_list) / len(
                metrics_list)
    return out


_REGISTRY: dict[str, Env] = {}


def register(env: Env | str, name: str | None = None) -> Env:
    """Register an environment.

    Called as ``register(env)`` (uses ``env.name``) or ``register("dc", env)``.
    Re-registering a name overwrites it. Returns the registered env.
    """
    if isinstance(env, str):
        if name is None:
            raise TypeError("register(name, env) needs the env object too")
        key, obj = env, name
    else:
        obj = env
        key = name or getattr(obj, "name", None)
    if not isinstance(key, str) or not key:
        raise ValueError("env needs a non-empty string name to register")
    if not isinstance(obj, Env):
        raise TypeError(
            f"register expected an opsr.envs.Env, got {type(obj).__name__}")
    _REGISTRY[key] = obj
    return obj


def get_env(name: str) -> Env:
    """Return the registered env ``name`` (SPEC_DC section 8).

    ``"dc"`` is resolved lazily by importing ``opsr.dc.env``, which must
    register it via :func:`register`. Raises ``ValueError`` with a clear
    message when the env is unknown or ``opsr.dc.env`` does not exist yet.
    """
    if name in _REGISTRY:
        return _REGISTRY[name]
    if name == "dc":
        try:
            importlib.import_module("opsr.dc.env")
        except ImportError as exc:
            raise ValueError(
                "unknown env 'dc': module 'opsr.dc.env' does not exist yet "
                f"(or failed to import: {exc}); the DC environment has not "
                "been built/registered") from exc
        if "dc" in _REGISTRY:
            return _REGISTRY["dc"]
        raise ValueError(
            "module 'opsr.dc.env' imported but did not register env 'dc' "
            "via opsr.envs.register(...)")
    raise ValueError(
        f"unknown env {name!r}; registered envs: {sorted(_REGISTRY)}")


def list_envs() -> list[str]:
    """Sorted names of the currently registered environments."""
    return sorted(_REGISTRY)


def _build_v1_env() -> Env:
    """Wrap the existing v1 modules as an :class:`Env`."""
    from opsr.policy import programs as _programs
    from opsr.search import feedback as _feedback
    from opsr.search import prompts as _prompts
    from opsr.sim import engine as _engine
    from opsr.sim import scenarios as _scenarios
    from opsr.sim import scoring as _scoring

    def make_scenario(spec_dict: dict):
        spec = _scenarios.ScenarioSpec.from_dict(dict(spec_dict))
        return _scenarios.make_scenario(spec)

    def spec_from_dict(spec_dict: dict):
        return _scenarios.ScenarioSpec.from_dict(dict(spec_dict))

    def simulate(scenario, decide, record_trace: bool = False,
                 policy_label: str = "") -> dict:
        return _engine.simulate(scenario, decide, record_trace=record_trace,
                                policy_label=policy_label)

    sets = {key: [spec.to_dict() for spec in specs]
            for key, specs in _scenarios.SETS.items()}
    metric_keys = list(
        _scoring.build_metrics(orders=[], done={}).keys())
    return Env(
        name="v1",
        make_scenario=make_scenario,
        parse_spec=_scenarios.parse_spec,
        spec_from_dict=spec_from_dict,
        sets=sets,
        simulate=simulate,
        programs=dict(_programs.PROGRAMS),
        template_source=_programs.TEMPLATE_SOURCE,
        param_bounds=dict(_programs.PARAM_BOUNDS),
        system_prompt=_prompts.SYSTEM_PROMPT,
        format_feedback=_feedback.format_feedback,
        headline=_feedback.headline,
        reward_version=_scoring.REWARD_VERSION,
        metric_keys=metric_keys,
        get_params=_programs.get_params,
        set_params=_programs.set_params,
        clip_params=_programs.clip_params,
        params_in_bounds=_programs.params_in_bounds,
        structure_signature=_programs.structure_signature,
        aggregate_metrics=_scoring.aggregate_metrics,
    )


register(_build_v1_env())
