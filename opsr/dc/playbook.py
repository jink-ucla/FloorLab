"""Disruption playbooks (SPEC_DC section 10).

For each disruption family, runs ``llm_iterative`` search (env ``"dc"``)
from a base policy on that family's DEV specs, evaluates base vs revised on
held-out seeds, stores ``playbooks.json`` entries, and records
supervisor approvals in an append-only ``approvals.jsonl`` log.

When ``opsr.dc.env`` is absent a local fallback DC env is
used with in-process evaluation; once the real env registers it is
preferred automatically.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
from datetime import datetime, timezone

from opsr.dc.rehearsal import (DC_PARAM_BOUNDS_FALLBACK, FALLBACK_DC_SOURCE,
                               default_policy_source)

KPI_KEYS = ("reward", "on_time_rate", "cost_per_order",
            "controllable_cost_per_order", "n_unshipped")

PLAYBOOKS_FILE = "playbooks.json"
APPROVALS_FILE = "approvals.jsonl"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:12]


def aggregate_dc(metrics_list: list[dict]) -> dict:
    """Mean of numeric values; first non-None for ``first_error``."""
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
            continue
        vals = []
        for metrics in metrics_list:
            try:
                vals.append(float(metrics.get(key)))
            except (TypeError, ValueError):
                continue
        if vals:
            out[key] = sum(vals) / len(vals)
    return out


def _dc_feedback(eval_result: dict, show_reward: bool) -> str:
    if not eval_result.get("ok", False):
        return f"dc evaluation failed: {eval_result.get('error')}"[:500]
    mean = eval_result.get("metrics_mean", {}) or {}
    reward = float(eval_result.get("reward", 0.0))
    line = (f"dc dev reward {reward:.3f}; on-time "
            f"{float(mean.get('on_time_rate', 0.0)):.3f}; cost/order "
            f"${float(mean.get('cost_per_order', 0.0)):.2f}; unshipped "
            f"{float(mean.get('n_unshipped', 0.0)):.1f}")
    if not show_reward:
        line = ("dc dev evaluation complete; on-time "
                f"{float(mean.get('on_time_rate', 0.0)):.3f}")
    return line[:2000]


def _dc_headline(eval_result: dict, show_reward: bool) -> str:
    if not eval_result.get("ok", False):
        return f"invalid: {eval_result.get('error')}"[:100]
    if not show_reward:
        return "dc evaluated"
    return f"dc reward {float(eval_result.get('reward', 0.0)):.3f}"


def get_dc_env():
    """Return the registered ``"dc"`` env, else a local fallback env.

    The fallback mirrors the real contract (scenario construction via
    ``DCScenarioSpec``, ``simulate_dc``, dc-r1 reward, DC metric keys) so
    playbook code written against it keeps working once ``opsr.dc.env``
    exists. It is registered as ``"dc-local"`` so it never squats the
    ``"dc"`` name owned by DC-POLICY.
    """
    from opsr.envs import get_env, register

    try:
        return get_env("dc")
    except ValueError:
        pass
    try:
        return get_env("dc-local")
    except ValueError:
        pass
    from opsr.dc.engine import simulate_dc
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
    from opsr.envs import Env

    try:
        import opsr.dc.programs as programs  # type: ignore

        template = getattr(programs, "TEMPLATE_DC", None) or FALLBACK_DC_SOURCE
        bounds = dict(getattr(programs, "PARAM_BOUNDS_DC", None)
                      or DC_PARAM_BOUNDS_FALLBACK)
    except ImportError:
        template, bounds = FALLBACK_DC_SOURCE, dict(
            DC_PARAM_BOUNDS_FALLBACK)

    def make_scenario(spec_dict: dict):
        return make_dc_scenario(DCScenarioSpec.from_dict(dict(spec_dict)))

    def simulate(scenario, decide, record_trace: bool = False,
                 policy_label: str = "") -> dict:
        return simulate_dc(scenario, decide, record_trace=record_trace,
                           policy_label=policy_label)

    metric_keys = [
        "n_orders_due", "n_on_time", "n_late", "n_unshipped",
        "n_next_day_shipped", "on_time_rate", "express_on_time_rate",
        "standard_on_time_rate", "lines_picked", "lines_per_picker_hour",
        "travel_share", "mean_tour_m", "congestion_wait_min",
        "stockout_blocked_order_min", "replenishments", "regular_cost",
        "overtime_cost", "penalty_cost", "total_cost", "cost_per_order",
        "controllable_cost_per_order", "util_pick", "util_pack",
        "station_down_min", "conveyor_down_min", "violations",
        "policy_errors", "first_error", "overtime_hours",
        "overtime_minutes",
    ]
    env = Env(
        name="dc-local",
        make_scenario=make_scenario,
        parse_spec=_parse_dc_spec_dict,
        spec_from_dict=lambda d: d,
        sets={},
        simulate=simulate,
        programs={"template": template},
        template_source=template,
        param_bounds=bounds,
        system_prompt=("DC fallback env: piece-picking distribution centre; "
                       "maximise on-time shipments while minimising "
                       "overtime and penalty cost."),
        format_feedback=_dc_feedback,
        headline=_dc_headline,
        reward_version="dc-r1",
        metric_keys=metric_keys,
        aggregate_metrics=aggregate_dc,
    )
    return register(env)


def _parse_dc_spec_dict(name: str) -> dict:
    from opsr.dc.scenarios import parse_dc_spec

    return parse_dc_spec(name).to_dict()


@contextlib.contextmanager
def _local_eval_patch(env):
    """Route ``evaluate_source`` through the fallback env in-process.

    The search worker subprocess cannot see the unregistered fallback env,
    so while the real ``"dc"`` env is missing, chunk evaluation runs
    in-process against ``env``.
    """
    import opsr.search.evaluate as evaluate_mod

    original = evaluate_mod._run_chunk

    def _in_process(source, chunk, record_trace, label, timeout_s,
                    env_name="dc-local"):
        from opsr.policy.sandbox import load_policy, validate_source

        problems = validate_source(source)
        if problems:
            return None, "invalid program: " + "; ".join(problems)
        try:
            decide = load_policy(source)
        except Exception as exc:
            return None, f"invalid program: {exc}"[:500]
        results = []
        for spec_dict in chunk:
            try:
                scenario = env.make_scenario(dict(spec_dict))
                out = env.simulate(scenario, decide,
                                   record_trace=record_trace,
                                   policy_label=label)
            except Exception as exc:
                return None, f"worker failed: {exc}"[:500]
            try:
                name = scenario.name
            except AttributeError:
                name = str(spec_dict.get("family", "?")) + ":" + str(
                    spec_dict.get("seed", "?"))
            results.append({
                "name": name,
                "spec": dict(spec_dict),
                "reward": float(out.get("reward", 0.0)),
                "metrics": dict(out.get("metrics", {})),
                "violation_reasons": list(
                    out.get("violation_reasons", [])),
            })
        return results, None

    evaluate_mod._run_chunk = _in_process
    try:
        yield
    finally:
        evaluate_mod._run_chunk = original


def _family_specs(family: str, seeds, layout: str,
                  overrides: dict | None) -> list[dict]:
    from opsr.dc.scenarios import DCScenarioSpec

    out = []
    for seed in seeds:
        spec = DCScenarioSpec(str(family), int(seed), layout,
                              copy.deepcopy(overrides or {}))
        out.append(spec.to_dict())
    return out


def _kpi_means(eval_res: dict) -> dict:
    """Headline KPIs from an ``evaluate_source`` result.

    ``reward`` is the evaluation's top-level mean reward (it is not part
    of ``metrics_mean``); the rest are means from ``metrics_mean``.
    """
    mean = dict(eval_res.get("metrics_mean", {}) or {})
    try:
        top_reward = float(eval_res.get("reward", 0.0))
    except (TypeError, ValueError):
        top_reward = 0.0
    kpi = {}
    for key in KPI_KEYS:
        if key == "reward":
            kpi[key] = top_reward
            continue
        try:
            kpi[key] = float(mean.get(key, 0.0))
        except (TypeError, ValueError):
            kpi[key] = 0.0
    return kpi


def build_playbooks(families, base_policy: str, llm, budget: int,
                    dev_seeds, eval_seeds, out: str, *,
                    layout: str = "classic_1block_U",
                    overrides: dict | None = None, procs: int = 1,
                    seed: int = 0) -> dict:
    """Build one playbook per disruption family.

    Runs ``llm_iterative`` search (env ``"dc"``) from ``base_policy`` on the
    family's DEV seeds, evaluates base vs revised on held-out eval seeds,
    and writes ``playbooks.json`` (plus ``<family>_revised.py`` sources) to
    ``out``. Tested with ``MockClient``; the orchestrator runs it live.
    """
    from opsr.search.evaluate import evaluate_source
    from opsr.search.methods import SearchConfig, run_search

    env = get_dc_env()
    needs_patch = (env.name != "dc")
    os.makedirs(out, exist_ok=True)
    entries = []
    ctx = _local_eval_patch(env) if needs_patch else contextlib.nullcontext()
    with ctx:
        for family in families:
            dev_specs = _family_specs(family, dev_seeds, layout, overrides)
            cfg = SearchConfig(method="llm_iterative", budget=int(budget),
                               seed=int(seed), procs=int(procs),
                               start_source=base_policy, env=env)
            search_res = run_search(cfg, dev_specs, llm=llm)
            revised = search_res.get("best_source") or base_policy
            eval_specs = _family_specs(family, eval_seeds, layout,
                                       overrides)
            base_ev = evaluate_source(base_policy, eval_specs,
                                      procs=procs, timeout_s=600.0, env=env)
            rev_ev = evaluate_source(revised, eval_specs, procs=procs,
                                     timeout_s=600.0, env=env)
            base_kpi = _kpi_means(base_ev)
            rev_kpi = _kpi_means(rev_ev)
            delta = {key: rev_kpi[key] - base_kpi[key] for key in KPI_KEYS}
            revised_name = f"{family}_revised.py"
            revised_path = os.path.join(out, revised_name)
            with open(revised_path, "w", encoding="utf-8") as handle:
                handle.write(revised)
            entries.append({
                "family": str(family),
                "layout": str(layout),
                "overrides": copy.deepcopy(overrides or {}),
                "base_policy": base_policy,
                "base_policy_sha": _sha(base_policy),
                "revised_policy_path": revised_path,
                "revised_policy_sha": _sha(revised),
                "dev_reward": float(search_res.get("best_dev_reward", 0.0)),
                "kpi": {"base": base_kpi, "revised": rev_kpi,
                        "delta": delta},
                "approval": {"status": "pending", "by": None, "at": None,
                             "note": ""},
            })
    payload = {"version": 1, "reward_version": "dc-r1",
               "playbooks": entries}
    with open(os.path.join(out, PLAYBOOKS_FILE), "w",
              encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
    return payload


def rescore_playbooks(out: str, eval_seeds, procs: int = 2) -> dict:
    """Re-evaluate stored playbooks on new seeds (no LLM calls).

    For each entry in ``playbooks.json``, evaluates the stored base and
    revised policies on ``family x eval_seeds`` (using the entry's
    ``layout``/``overrides`` when present, else the build defaults) and
    rewrites the ``kpi`` blocks. Approvals are left untouched and the
    approvals log is not appended to.
    """
    from opsr.search.evaluate import evaluate_source

    env = get_dc_env()
    needs_patch = (env.name != "dc")
    payload = _load_playbooks(out)
    seeds = [int(s) for s in list(eval_seeds)]
    ctx = _local_eval_patch(env) if needs_patch else contextlib.nullcontext()
    with ctx:
        for entry in payload.get("playbooks", []):
            family = str(entry.get("family", ""))
            layout = str(entry.get("layout") or "classic_1block_U")
            overrides = entry.get("overrides")
            if not isinstance(overrides, dict):
                overrides = None
            eval_specs = _family_specs(family, seeds, layout, overrides)
            base_source = str(entry.get("base_policy", ""))
            rev_path = str(entry.get("revised_policy_path", ""))
            candidates = [rev_path]
            if rev_path and not os.path.isabs(rev_path):
                candidates.append(
                    os.path.join(str(out), os.path.basename(rev_path)))
            revised_source: str | None = None
            for cand in candidates:
                try:
                    with open(cand, encoding="utf-8") as handle:
                        revised_source = handle.read()
                    break
                except OSError:
                    continue
            if revised_source is None:
                raise FileNotFoundError(
                    f"revised policy not found for family {family!r}: "
                    f"{rev_path!r}")
            base_ev = evaluate_source(base_source, eval_specs,
                                      procs=int(procs), timeout_s=600.0,
                                      env=env)
            rev_ev = evaluate_source(revised_source, eval_specs,
                                     procs=int(procs), timeout_s=600.0,
                                     env=env)
            base_kpi = _kpi_means(base_ev)
            rev_kpi = _kpi_means(rev_ev)
            delta = {key: rev_kpi[key] - base_kpi[key]
                     for key in KPI_KEYS}
            entry["kpi"] = {"base": base_kpi, "revised": rev_kpi,
                            "delta": delta}
    with open(os.path.join(out, PLAYBOOKS_FILE), "w",
              encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
    return payload


def _load_playbooks(out: str) -> dict:
    path = os.path.join(out, PLAYBOOKS_FILE)
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _record_decision(family: str, status: str, by: str, note: str,
                     out: str) -> dict:
    payload = _load_playbooks(out)
    found = None
    for entry in payload.get("playbooks", []):
        if entry.get("family") == family:
            found = entry
            break
    if found is None:
        raise ValueError(f"no playbook for family {family!r} in {out}")
    approval = {"status": status, "by": by, "at": _utc_now(),
                "note": note or ""}
    found["approval"] = approval
    with open(os.path.join(out, PLAYBOOKS_FILE), "w",
              encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
    with open(os.path.join(out, APPROVALS_FILE), "a",
              encoding="utf-8") as handle:
        handle.write(json.dumps({
            "family": family, "status": status, "by": by,
            "at": approval["at"], "note": note or "",
        }, sort_keys=True) + "\n")
    return approval


def approve(family: str, by: str, note: str = "",
            out: str = "results/playbooks") -> dict:
    """Approve a family's playbook; appends to ``approvals.jsonl``."""
    return _record_decision(family, "approved", by, note, out)


def reject(family: str, by: str, note: str = "",
           out: str = "results/playbooks") -> dict:
    """Reject a family's playbook; appends to ``approvals.jsonl``."""
    return _record_decision(family, "rejected", by, note, out)
