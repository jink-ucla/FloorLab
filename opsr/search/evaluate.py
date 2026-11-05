"""Parallel evaluation of policy source in subprocesses (SPEC 5)."""

from __future__ import annotations

import concurrent.futures
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


def _specs_to_dicts(specs) -> list[dict]:
    out = []
    for s in specs:
        if isinstance(s, dict):
            out.append(dict(s))
        elif hasattr(s, "to_dict"):
            out.append(s.to_dict())
        else:  # pragma: no cover - defensive
            out.append(dict(s))
    return out


def _chunked(items: list, n_chunks: int) -> list[list]:
    """Split into n_chunks contiguous chunks (n_chunks >= 1)."""
    if n_chunks <= 1:
        return [list(items)]
    n = len(items)
    size = int(math.ceil(n / n_chunks))
    chunks = []
    for i in range(0, n, size):
        chunks.append(list(items[i:i + size]))
    return chunks


def _child_env() -> dict:
    env = {k: v for k, v in os.environ.items()
           if k != "MODEL_API_KEY" and not k.startswith("META_")}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _run_chunk(source: str, chunk: list[dict], record_trace: bool,
               label: str, timeout_s: float, env: str = "v1"
               ) -> tuple[list | None, str | None]:
    """Run one worker chunk; return (results, error)."""
    payload = {"source": source, "specs": chunk,
               "record_trace": record_trace, "label": label, "env": env}
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "opsr.search.worker"],
            input=json.dumps(payload),
            capture_output=True, text=True, timeout=timeout_s,
            cwd=str(ROOT), env=_child_env(),
        )
    except subprocess.TimeoutExpired:
        return None, f"timeout after {timeout_s}s"
    except Exception as exc:  # pragma: no cover - defensive
        return None, f"worker failed: {exc.__class__.__name__}: {exc}"[:500]
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-500:]
        if not tail:
            tail = f"exit {proc.returncode}"
        return None, f"worker failed: {tail}"[:500]
    try:
        obj = json.loads(proc.stdout)
    except Exception:
        tail = (proc.stderr or "")[-500:]
        if tail.strip():
            return None, f"worker failed: {tail.strip()}"[:500]
        return None, "worker failed: bad JSON on stdout"[:500]
    if isinstance(obj, dict) and "error" in obj and "results" not in obj:
        return None, str(obj.get("error") or "worker failed")[:500]
    results = obj.get("results") if isinstance(obj, dict) else None
    if not isinstance(results, list):
        return None, "worker failed: bad results"[:500]
    return results, None


def evaluate_source(source, specs, *, procs=4, timeout_s=120.0,
                    record_trace=False, label="", env="v1") -> dict:
    """Evaluate policy source on scenario specs in subprocesses.

    ``env`` selects a registered environment (SPEC_DC 8); ``"v1"`` (the
    default) wraps the existing simulator and behaves as before.
    """
    from opsr.envs import get_env
    from opsr.policy.sandbox import validate_source

    t0 = time.time()
    spec_dicts = _specs_to_dicts(list(specs) if specs is not None else [])

    def _fail(error: str) -> dict:
        return {"ok": False, "error": error, "reward": 0.0,
                "per_scenario": [], "metrics_mean": {},
                "episodes": 0, "wall_s": time.time() - t0}

    try:
        env_obj = get_env(env) if isinstance(env, str) else env
    except Exception as exc:
        return _fail(f"unknown env: {exc}"[:500])
    aggregate = getattr(env_obj, "aggregate_metrics", None)

    if not isinstance(source, str):
        return _fail("invalid program: source must be a string")
    problems = validate_source(source)
    if problems:
        return _fail("invalid program: " + "; ".join(problems))
    if not spec_dicts:
        return {"ok": True, "error": None, "reward": 0.0,
                "per_scenario": [], "metrics_mean": {},
                "episodes": 0, "wall_s": time.time() - t0}

    n_chunks = max(1, min(int(procs) if procs else 1, len(spec_dicts)))
    chunks = _chunked(spec_dicts, n_chunks)
    # Map each chunk to its global offset so we can restore spec order.
    offsets: list[int] = []
    pos = 0
    for ch in chunks:
        offsets.append(pos)
        pos += len(ch)

    chunk_results: list = [None] * len(chunks)
    chunk_errors: list = [None] * len(chunks)

    def _work(i: int):
        env_name = env if isinstance(env, str) else env_obj.name
        return _run_chunk(source, chunks[i], record_trace, label, timeout_s,
                          env_name)

    if len(chunks) == 1:
        res, err = _work(0)
        chunk_results[0], chunk_errors[0] = res, err
    else:
        with concurrent.futures.ThreadPoolExecutor(
                max_workers=len(chunks)) as ex:
            futs = {ex.submit(_work, i): i for i in range(len(chunks))}
            for fut in concurrent.futures.as_completed(futs):
                i = futs[fut]
                try:
                    res, err = fut.result()
                except Exception as exc:  # pragma: no cover - defensive
                    res, err = None, f"worker failed: {exc}"[:500]
                chunk_results[i], chunk_errors[i] = res, err

    for err in chunk_errors:
        if err is not None:
            wall = time.time() - t0
            return {"ok": False, "error": err, "reward": 0.0,
                    "per_scenario": [], "metrics_mean": {},
                    "episodes": 0, "wall_s": wall}
    per: list = []
    for res in chunk_results:
        per.extend(res or [])
    # Restore input spec order (workers already return chunk order, but sort
    # defensively is impossible without names; chunks were contiguous so concat
    # preserves order).
    rewards = [float(p.get("reward", 0.0)) for p in per]
    reward = sum(rewards) / len(rewards) if rewards else 0.0
    try:
        metrics_mean = (aggregate(
            [dict(p.get("metrics", {})) for p in per])
            if (per and aggregate is not None) else {})
    except Exception:  # pragma: no cover - defensive
        metrics_mean = {}
    return {"ok": True, "error": None, "reward": float(reward),
            "per_scenario": per, "metrics_mean": metrics_mean,
            "episodes": len(per), "wall_s": time.time() - t0}
