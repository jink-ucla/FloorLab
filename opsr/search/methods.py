"""Search methods over policy programs (SPEC 7)."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import random
import time
from dataclasses import dataclass, field


CUM_KEYS = ("usd", "input", "cached", "output", "reasoning", "llm_calls",
            "evals", "episodes", "wall_s", "llm_s", "sim_s")
LLM_KEYS = ("input", "cached", "output", "reasoning", "usd", "latency_s",
            "error")


@dataclass
class SearchConfig:
    """Configuration for :func:`run_search` (SPEC 7)."""

    method: str
    budget: int = 20
    seed: int = 0
    history_len: int = 6
    procs: int = 4
    eval_timeout_s: float = 120.0
    start_source: str | None = None
    env: str = "v1"


def _sha(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:12]


def _zero_llm() -> dict:
    return {"input": 0, "cached": 0, "output": 0, "reasoning": 0,
            "usd": 0.0, "latency_s": 0.0, "error": None}


def _llm_record(result) -> dict:
    return {"input": int(getattr(result, "input_tokens", 0) or 0),
            "cached": int(getattr(result, "cached_tokens", 0) or 0),
            "output": int(getattr(result, "output_tokens", 0) or 0),
            "reasoning": int(getattr(result, "reasoning_tokens", 0) or 0),
            "usd": float(getattr(result, "usd", 0.0) or 0.0),
            "latency_s": float(getattr(result, "latency_s", 0.0) or 0.0),
            "error": getattr(result, "error", None)}


def _sample_uniform(bounds: dict, rng: random.Random) -> dict:
    params: dict = {}
    for name in sorted(bounds.keys()):
        low, high, kind = bounds[name]
        if kind == "int":
            params[name] = rng.randint(int(low), int(high))
        elif kind == "bool":
            params[name] = bool(rng.getrandbits(1))
        else:
            params[name] = float(rng.uniform(float(low), float(high)))
    return params


def _perturb_params(base: dict, bounds: dict, rng: random.Random,
                   clip=None) -> dict:
    if clip is None:
        from opsr.policy.programs import clip_params as clip

    cand: dict = {}
    for name in sorted(bounds.keys()):
        low, high, kind = bounds[name]
        cur = base.get(name)
        if kind == "float":
            span = float(high) - float(low)
            try:
                cur_f = float(cur)
            except (TypeError, ValueError):
                cur_f = float(low)
            cand[name] = cur_f + rng.gauss(0.0, 0.15 * span) if span else cur_f
        elif kind == "int":
            try:
                cur_i = int(cur) if isinstance(cur, int) and not isinstance(cur, bool) else int(round(float(cur)))
            except (TypeError, ValueError):
                cur_i = int(low)
            cand[name] = cur_i + rng.choice((-1, 1))
        else:  # bool
            if isinstance(cur, bool):
                flip = rng.random() < 0.2
                cand[name] = (not cur) if flip else cur
            elif cur in (0, 1):
                flip = rng.random() < 0.2
                cand[name] = bool(1 - int(cur)) if flip else bool(cur)
            else:
                cand[name] = bool(rng.getrandbits(1))
    # Preserve any extra keys untouched.
    for k, v in base.items():
        if k not in cand:
            cand[k] = v
    return clip(cand)


def run_search(cfg: SearchConfig, dev_specs, llm=None, log_path=None) -> dict:
    """Run a search method on DEV specs only (SPEC 7).

    The environment comes from ``cfg.env`` (a registered env name or Env);
    ``"v1"`` (the default) behaves exactly as before.
    """
    from opsr.envs import get_env
    from opsr.search import prompts as prompts_mod
    from opsr.search.evaluate import evaluate_source
    from opsr.search.llm import BudgetExceeded, MockClient

    env = get_env(cfg.env) if isinstance(cfg.env, str) else cfg.env
    env_name = env.name
    template_source = env.template_source
    param_bounds = dict(env.param_bounds)
    system_prompt = env.system_prompt
    format_feedback = env.format_feedback
    headline = env.headline
    get_params = env.get_params
    set_params = env.set_params
    clip_params = env.clip_params
    params_in_bounds = env.params_in_bounds
    structure_signature = env.structure_signature

    t_start = time.time()
    specs = list(dev_specs)
    start_source = cfg.start_source if cfg.start_source is not None else template_source
    method = cfg.method
    budget = int(cfg.budget)
    history_len = int(cfg.history_len)

    if log_path is not None:
        parent = os.path.dirname(os.path.abspath(str(log_path)))
        if parent:
            os.makedirs(parent, exist_ok=True)

    # Cumulative state.
    cum_usd = 0.0
    cum_input = 0
    cum_cached = 0
    cum_output = 0
    cum_reasoning = 0
    cum_llm_calls = 0
    cum_evals = 0
    cum_episodes = 0
    cum_sim_s = 0.0
    cum_llm_s = 0.0

    candidates: list[dict] = []
    best_history: list[dict] = []
    eval_by_idx: dict[int, dict] = {}
    truncated = False
    truncated_reason = None
    best_reward: float | None = None
    best_idx: int | None = None
    best_source: str | None = None
    best_metrics: dict = {}

    def _cum() -> dict:
        return {"usd": cum_usd, "input": cum_input, "cached": cum_cached,
                "output": cum_output, "reasoning": cum_reasoning,
                "llm_calls": cum_llm_calls, "evals": cum_evals,
                "episodes": cum_episodes, "wall_s": time.time() - t_start,
                "llm_s": cum_llm_s, "sim_s": cum_sim_s}

    def _log(rec: dict) -> None:
        if log_path is None:
            return
        try:
            with open(str(log_path), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass

    def _register_evaluated(idx: int, source: str, parent_idx,
                            eval_res: dict, summary: str,
                            llm_rec: dict) -> dict:
        nonlocal cum_evals, cum_episodes, cum_sim_s
        nonlocal best_reward, best_idx, best_source, best_metrics
        ok = bool(eval_res.get("ok", False))
        cum_evals += 1
        cum_episodes += int(eval_res.get("episodes", 0) or 0)
        cum_sim_s += float(eval_res.get("wall_s", 0.0) or 0.0)
        dev_reward = float(eval_res.get("reward", 0.0)) if ok else 0.0
        dev_metrics = dict(eval_res.get("metrics_mean", {})) if ok else {}
        is_best = ok and (best_reward is None or dev_reward > best_reward)
        rec = {"idx": idx, "method": method, "seed": cfg.seed,
               "parent_idx": parent_idx, "ok": ok,
               "error": eval_res.get("error"), "dev_reward": dev_reward,
               "dev_metrics": dev_metrics, "summary": summary,
               "source_sha": _sha(source), "source": source,
               "llm": dict(llm_rec), "cum": _cum(), "is_best": bool(is_best)}
        candidates.append(rec)
        eval_by_idx[idx] = eval_res
        _log(rec)
        if is_best:
            best_reward = dev_reward
            best_idx = idx
            best_source = source
            best_metrics = dict(dev_metrics)
            best_history.append({"idx": idx, "dev_reward": dev_reward,
                                 "cum": dict(rec["cum"]), "source": source})
        return rec

    def _register_invalid(idx: int, source: str, parent_idx, error: str,
                          summary: str, llm_rec: dict) -> dict:
        rec = {"idx": idx, "method": method, "seed": cfg.seed,
               "parent_idx": parent_idx, "ok": False, "error": error,
               "dev_reward": 0.0, "dev_metrics": {}, "summary": summary,
               "source_sha": _sha(source), "source": source,
               "llm": dict(llm_rec), "cum": _cum(), "is_best": False}
        candidates.append(rec)
        eval_by_idx[idx] = {"ok": False, "error": error, "reward": 0.0,
                            "per_scenario": [], "metrics_mean": {},
                            "episodes": 0, "wall_s": 0.0}
        _log(rec)
        return rec

    def _charge_llm(result) -> dict:
        nonlocal cum_usd, cum_input, cum_cached, cum_output
        nonlocal cum_reasoning, cum_llm_calls, cum_llm_s
        rec = _llm_record(result)
        cum_usd += rec["usd"]
        cum_input += rec["input"]
        cum_cached += rec["cached"]
        cum_output += rec["output"]
        cum_reasoning += rec["reasoning"]
        cum_llm_calls += 1
        cum_llm_s += rec["latency_s"]
        return rec

    # ---- candidate 0 -----------------------------------------------------
    fixed = {"fifo": "fifo", "edf": "edf", "template": "template"}
    if method in fixed:
        c0_source = env.programs[fixed[method]]
        eval0 = evaluate_source(c0_source, specs, procs=cfg.procs,
                                timeout_s=cfg.eval_timeout_s, env=env_name)
        _register_evaluated(0, c0_source, None, eval0, "", _zero_llm())
        totals = candidates[-1]["cum"] if candidates else {
            k: 0.0 if k in ("usd", "wall_s", "llm_s", "sim_s") else 0
            for k in CUM_KEYS}
        return {"method": method, "seed": cfg.seed,
                "best_source": best_source if best_source is not None else c0_source,
                "best_idx": best_idx if best_idx is not None else 0,
                "best_dev_reward": best_reward if best_reward is not None else 0.0,
                "best_dev_metrics": dict(best_metrics),
                "candidates": candidates, "best_history": best_history,
                "totals": dict(totals), "truncated": False,
                "truncated_reason": None}

    eval0 = evaluate_source(start_source, specs, procs=cfg.procs,
                            timeout_s=cfg.eval_timeout_s, env=env_name)
    _register_evaluated(0, start_source, None, eval0, "", _zero_llm())

    # ---- param_search ----------------------------------------------------
    if method == "param_search":
        rng = random.Random(cfg.seed)
        n_total = max(0, budget)
        n_random = max(1, budget // 3) if n_total > 0 else 0
        for idx in range(1, n_total + 1):
            if idx <= n_random:
                params = _sample_uniform(param_bounds, rng)
            else:
                try:
                    base = get_params(best_source if best_source is not None else template_source)
                except Exception:
                    base = {}
                if not base:
                    params = _sample_uniform(param_bounds, rng)
                else:
                    params = _perturb_params(base, param_bounds, rng, clip_params)
            try:
                source = set_params(template_source, params)
            except Exception as exc:  # pragma: no cover - defensive
                _register_invalid(idx, template_source, best_idx,
                                  f"invalid program: {exc}", "", _zero_llm())
                continue
            parent_idx = 0 if idx <= n_random else best_idx
            eval_res = evaluate_source(source, specs, procs=cfg.procs,
                                       timeout_s=cfg.eval_timeout_s,
                                       env=env_name)
            _register_evaluated(idx, source, parent_idx, eval_res, "",
                                _zero_llm())
    elif method in ("llm_best_of_n", "llm_iterative", "llm_iterative_noreward",
                    "llm_iterative_nohistory", "llm_paramonly"):
        if llm is None:
            llm = MockClient(seed=cfg.seed, template_source=template_source,
                             param_bounds=param_bounds)
        show_reward = False if method == "llm_iterative_noreward" else True
        use_history = False if method == "llm_iterative_nohistory" else True
        param_only = True if method == "llm_paramonly" else False
        try:
            start_sig = structure_signature(start_source)
        except Exception:
            start_sig = None

        if method == "llm_best_of_n":
            user_prompt = prompts_mod.build_user_prompt(
                parent_source=start_source)
            # Up to 4 LLM calls in flight; deterministic idx assignment.
            n = max(0, budget)
            llm_outcomes: list = [None] * n
            truncated_flags = [False] * n

            def _call(_i: int):
                return llm.complete(system_prompt, user_prompt)

            if n:
                with concurrent.futures.ThreadPoolExecutor(
                        max_workers=min(4, n)) as ex:
                    futs = {ex.submit(_call, i): i for i in range(n)}
                    for fut in concurrent.futures.as_completed(futs):
                        i = futs[fut]
                        try:
                            llm_outcomes[i] = ("ok", fut.result())
                        except Exception as exc:
                            from opsr.search.llm import BudgetExceeded as _BE
                            if isinstance(exc, _BE):
                                llm_outcomes[i] = ("budget", exc)
                            else:  # pragma: no cover - defensive
                                llm_outcomes[i] = ("error", exc)
            for i in range(n):
                idx = i + 1
                kind = llm_outcomes[i]
                if kind is None:  # pragma: no cover - defensive
                    continue
                status, payload = kind
                if status == "budget":
                    truncated = True
                    truncated_reason = "budget"
                    break
                if status == "error":  # pragma: no cover - defensive
                    rec = _charge_llm(_zero_result(str(payload)))
                    _register_invalid(idx, "", 0,
                                      f"invalid program: LLM error: {payload}",
                                      "", rec)
                    continue
                result = payload
                if bool(getattr(result, "retryable", False)):
                    truncated = True
                    truncated_reason = "api_unavailable"
                    break
                llm_rec = _charge_llm(result)
                summary = prompts_mod.extract_summary(result.text or "")
                if getattr(result, "error", None):
                    _register_invalid(
                        idx, "", 0,
                        f"invalid program: LLM error: {result.error}",
                        summary, llm_rec)
                    continue
                prog = prompts_mod.extract_program(result.text or "")
                if prog is None:
                    _register_invalid(idx, "", 0,
                                      "invalid program: no code block found",
                                      summary, llm_rec)
                    continue
                eval_res = evaluate_source(prog, specs, procs=cfg.procs,
                                           timeout_s=cfg.eval_timeout_s,
                                           env=env_name)
                _register_evaluated(idx, prog, 0, eval_res, summary, llm_rec)
        else:
            rng = random.Random(cfg.seed)
            history_entries: list[dict] = []  # prior LLM candidates only
            for step in range(1, max(0, budget) + 1):
                valid = [c for c in candidates if c.get("ok")]
                if not valid:
                    parent = candidates[0]
                else:
                    ordered = sorted(valid, key=lambda c: (-c["dev_reward"], c["idx"]))
                    best_c = ordered[0]
                    if rng.random() < 0.7:
                        parent = best_c
                    else:
                        top = ordered[:4]
                        parent = top[rng.randrange(len(top))]
                parent_idx = parent["idx"]
                parent_source = parent["source"]
                parent_eval = eval_by_idx.get(parent_idx, eval0)
                fb = format_feedback(parent_eval, show_reward)
                hist = None
                if use_history and history_entries:
                    hist = history_entries[-history_len:] if history_len > 0 else []
                    if not hist:
                        hist = None
                user_prompt = prompts_mod.build_user_prompt(
                    parent_source=parent_source, feedback=fb, history=hist,
                    param_only=param_only,
                    param_bounds=param_bounds if param_only else None)
                try:
                    result = llm.complete(system_prompt, user_prompt)
                except Exception as exc:
                    from opsr.search.llm import BudgetExceeded as _BE
                    if isinstance(exc, _BE):
                        truncated = True
                        truncated_reason = "budget"
                        break
                    rec = _charge_llm(_zero_result(str(exc)))
                    err = f"invalid program: LLM error: {exc}"
                    _register_invalid(step, "", parent_idx, err, "", rec)
                    history_entries.append({
                        "summary": "",
                        "headline": headline(
                            {"ok": False, "error": err}, show_reward)})
                    continue
                if bool(getattr(result, "retryable", False)):
                    truncated = True
                    truncated_reason = "api_unavailable"
                    break
                llm_rec = _charge_llm(result)
                summary = prompts_mod.extract_summary(result.text or "")
                if getattr(result, "error", None):
                    err = f"invalid program: LLM error: {result.error}"
                    _register_invalid(step, "", parent_idx, err, summary, llm_rec)
                    history_entries.append({
                        "summary": summary,
                        "headline": headline(
                            {"ok": False, "error": err}, show_reward)})
                    continue
                prog = prompts_mod.extract_program(result.text or "")
                if prog is None:
                    err = "invalid program: no code block found"
                    _register_invalid(step, "", parent_idx, err, summary, llm_rec)
                    history_entries.append({
                        "summary": summary,
                        "headline": headline(
                            {"ok": False, "error": err}, show_reward)})
                    continue
                if param_only:
                    try:
                        sig = structure_signature(prog)
                    except Exception:
                        sig = None
                    if start_sig is None or sig != start_sig:
                        err = "invalid program: structure changed"
                        _register_invalid(step, prog, parent_idx, err, summary,
                                          llm_rec)
                        history_entries.append({
                            "summary": summary,
                            "headline": headline(
                                {"ok": False, "error": err}, show_reward)})
                        continue
                    try:
                        params = get_params(prog)
                        in_bounds = params_in_bounds(params)
                    except Exception:
                        in_bounds = False
                    if not in_bounds:
                        err = "invalid program: params out of bounds"
                        _register_invalid(step, prog, parent_idx, err, summary,
                                          llm_rec)
                        history_entries.append({
                            "summary": summary,
                            "headline": headline(
                                {"ok": False, "error": err}, show_reward)})
                        continue
                eval_res = evaluate_source(prog, specs, procs=cfg.procs,
                                           timeout_s=cfg.eval_timeout_s,
                                           env=env_name)
                _register_evaluated(step, prog, parent_idx, eval_res,
                                    summary, llm_rec)
                history_entries.append({
                    "summary": summary,
                    "headline": headline(eval_res, show_reward)})
    else:  # pragma: no cover - defensive: unknown method behaves like template
        pass

    if best_idx is None:
        best_idx = 0
        best_source = start_source
        best_reward = 0.0
        best_metrics = {}
    totals = dict(candidates[-1]["cum"]) if candidates else {
        k: 0.0 if k in ("usd", "wall_s", "llm_s", "sim_s") else 0
        for k in CUM_KEYS}
    return {"method": method, "seed": cfg.seed,
            "best_source": best_source, "best_idx": best_idx,
            "best_dev_reward": float(best_reward if best_reward is not None else 0.0),
            "best_dev_metrics": dict(best_metrics),
            "candidates": candidates, "best_history": best_history,
            "totals": totals, "truncated": bool(truncated),
            "truncated_reason": truncated_reason}


def _zero_result(message: str):
    from opsr.search.llm import LLMResult
    return LLMResult(text="", model="", error=str(message))
