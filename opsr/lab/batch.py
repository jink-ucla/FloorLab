"""Batch runner for FloorLab v4 (run AN2, SPEC section 4.11).

Sequential by default; ``workers>=1`` uses one persistent spawn
ProcessPoolExecutor with a clean environment, falling back to sequential.
``workers=None`` means the process-wide default (``set_default_workers``;
0 = one after another). The studio server sets it when it starts.
"""
from __future__ import annotations

import copy
import hashlib
import json
import atexit
import os
import threading
import time
from collections import OrderedDict
from typing import Any

DAY_TYPES = ("march", "november", "off_sick", "monday_backlog")

HOOKS = {
    "v4": {
        "run": "opsr.lab.floor_config:simulate_day",
        "patch": "opsr.lab.floor_config:apply_floor_patch",
        "textbook": "opsr.work.hooks:textbook_candidates",
        "one_off": "opsr.work.hooks:one_off",
    },
    "legacy": {
        "run": "opsr.lab.batch:legacy_runner",
        "patch": "opsr.lab.config:apply_patch",
        "textbook": "opsr.lab.batch:legacy_textbook",
        "one_off": "opsr.lab.batch:legacy_one_off",
    },
}

_FAMILY_OF = {
    "march": "normal",
    "november": "peak",
    "off_sick": "short_staffed",
    "monday_backlog": "normal",
}

_SCORE_CACHE: OrderedDict = OrderedDict()
_PAYLOAD_CACHE: OrderedDict = OrderedDict()
_SCORE_MAX = 4096
_PAYLOAD_MAX = 32
_POOL = None
_POOL_LOCK = threading.Lock()
_DEFAULT_WORKERS = 0


def set_default_workers(n) -> int:
    """Set the process-wide default worker count (0 = sequential)."""
    global _DEFAULT_WORKERS
    try:
        _DEFAULT_WORKERS = max(0, int(n))
    except (TypeError, ValueError):
        _DEFAULT_WORKERS = 0
    return _DEFAULT_WORKERS


def default_workers() -> int:
    """Return the process-wide default worker count."""
    return _DEFAULT_WORKERS


def shutdown_pool() -> None:
    """Stop the persistent worker pool, if one was started."""
    global _POOL
    with _POOL_LOCK:
        pool, _POOL = _POOL, None
    if pool is not None:
        try:
            pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


def kind_of(config: dict) -> str:
    """Return 'v4' for FloorConfig v2, else 'legacy'."""
    try:
        if isinstance(config, dict) and config.get("schema") == "floorlab-config-2":
            return "v4"
    except Exception:
        pass
    return "legacy"


def clear_cache() -> None:
    """Empty the score and payload caches."""
    _SCORE_CACHE.clear()
    _PAYLOAD_CACHE.clear()
    # NOTE: the worker pool persists across clear_cache (caches only).


def _resolve(dotted: str):
    mod_name, _, attr = dotted.rpartition(":")
    import importlib

    mod = importlib.import_module(mod_name)
    return getattr(mod, attr)


def _canon_key(hook: str, config: dict, day: str, knob: Any) -> str:
    blob = json.dumps({"hook": hook, "config": config, "day": day,
                       "knob": knob, "v": "v4.2"},
                      sort_keys=True, separators=(",", ":"),
                      default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def legacy_runner(config: dict, ref: str, knob: dict | None = None) -> dict:
    """Run one legacy day; attach timing and day (SPEC 4.11 item 1)."""
    from opsr.dc.anim import build_dc_payload
    from opsr.dc.engine import simulate_dc
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
    from opsr.lab import config as C
    from opsr.policy.sandbox import load_policy

    day_type, _, tail = str(ref).partition(":")
    try:
        seed = int(tail)
    except (TypeError, ValueError):
        raise ValueError("bad day.ref %r" % (ref,))
    family = _FAMILY_OF.get(day_type, "normal")
    spec_d = C.to_spec(config)
    over = dict(spec_d.get("overrides", {}))
    for k, v in dict(config.get("_overrides", {}) or {}).items():
        over[k] = copy.deepcopy(v)
    if day_type == "monday_backlog":
        over["backlog_frac"] = 0.5
    knob = knob or {}
    shelf_s = knob.get("shelf_s_per_line", None)
    setup_s = knob.get("setup_s", None)
    walk = knob.get("walk_m_per_s", None)
    if shelf_s is not None:
        over["pick_line_min"] = float(shelf_s) / 60.0
    if setup_s is not None:
        over["tour_setup_min"] = float(setup_s) / 60.0
    if walk is not None:
        over["walk_m_per_min"] = float(walk) * 60.0
    spec_d["family"] = family
    spec_d["seed"] = int(seed)
    spec_d["overrides"] = over
    sc = make_dc_scenario(DCScenarioSpec.from_dict(spec_d))
    policy = config.get("policy", "fifo") if isinstance(config, dict) else "fifo"
    params = config.get("policy_params", {}) if isinstance(config, dict) else {}
    if policy == "template":
        params = dict(params or {})
        if "best_seller_frac" in (config or {}) and config.get("best_seller_frac") is not None:
            params.setdefault("best_seller_frac", config["best_seller_frac"])
    src, _label = C.resolve_policy(policy, params or None)
    out = simulate_dc(sc, load_policy(src), record_trace=True,
                      policy_label=str(policy))
    payload = build_dc_payload(out["trace"], str(policy))
    eff = sc.config.get("eff", {})
    payload["timing"] = {k: eff[k] for k in
                         ("walk_m_per_min", "pick_line_min", "pick_unit_min",
                          "tour_setup_min", "drop_min", "sort_min_per_order",
                          "search_share", "load_cutoff_min") if k in eff}
    payload["day"] = {"ref": str(ref), "type": day_type, "seed": int(seed),
                      "date": None}
    return payload


def legacy_textbook(config: dict) -> list:
    """Legacy textbook patches (SPEC 4.11 item 3)."""
    return [{}, {"policy": "template"}, {"best_seller_frac": 0.2},
            {"policy": "template", "best_seller_frac": 0.2}]


def legacy_one_off(config: dict, patch: dict) -> dict:
    """Trivial one-off for legacy patches."""
    try:
        items = 1 if (patch.get("best_seller_frac", None) is not None
                      or (isinstance(patch.get("policy_params"), dict)
                          and "best_seller_frac" in patch["policy_params"])) else 0
    except Exception:
        items = 0
    changed = 0
    for key in ("policy", "best_seller_frac", "policy_params", "zones"):
        if key in (patch or {}):
            changed += 1
            break
    return {"items_moved": int(items), "changed_rules": int(changed),
            "training_only": bool(items == 0)}


def _apply_patch(kind: str, config: dict, patch: dict) -> dict:
    hook = HOOKS["v4" if kind == "v4" else "legacy"]["patch"]
    try:
        fn = _resolve(hook)
        return fn(copy.deepcopy(config), dict(patch or {}))
    except Exception:
        out = copy.deepcopy(config)
        for k, v in dict(patch or {}).items():
            out[k] = copy.deepcopy(v)
        return out


def _restore_underscore(base: dict, patched: dict) -> dict:
    for key in list(base or {}):
        if str(key).startswith("_") and key not in patched:
            patched[key] = copy.deepcopy(base[key])
    return patched


def _cache_store(key: str, rec: dict, payload: Any, keep_payload: bool) -> None:
    _SCORE_CACHE[key] = rec
    if len(_SCORE_CACHE) > _SCORE_MAX:
        _SCORE_CACHE.popitem(last=False)
    if keep_payload:
        _PAYLOAD_CACHE[key] = copy.deepcopy(payload)
        if len(_PAYLOAD_CACHE) > _PAYLOAD_MAX:
            _PAYLOAD_CACHE.popitem(last=False)


def _single_run(hook: str, config: dict, day: str, knob: Any,
                keep_payload: bool) -> dict:
    t0 = time.perf_counter()
    key = _canon_key(hook, config, day, knob)
    try:
        from opsr.lab.score import day_score as _day_score
    except Exception:
        _day_score = None  # type: ignore
    if key in _SCORE_CACHE and (keep_payload is False or key in _PAYLOAD_CACHE):
        hit = dict(_SCORE_CACHE[key])
        out = {"key": key, "day": day, "score": dict(hit.get("score", {})),
               "payload": copy.deepcopy(_PAYLOAD_CACHE[key]) if keep_payload else None,
               "error": hit.get("error"), "ms": 0.0}
        if not keep_payload:
            out["payload"] = hit.get("payload")
        return out
    try:
        fn = _resolve(hook)
        payload = fn(copy.deepcopy(config), str(day),
                     copy.deepcopy(knob) if knob is not None else None)
        score = _day_score(payload) if _day_score is not None else {}
        ms = (time.perf_counter() - t0) * 1000.0
        rec = {"score": copy.deepcopy(score), "error": None,
               "payload": None if keep_payload else None}
        _cache_store(key, rec, payload if keep_payload else None, keep_payload)
        return {"key": key, "day": str(day), "score": score,
                "payload": copy.deepcopy(payload) if keep_payload else None,
                "error": None, "ms": ms}
    except Exception as exc:  # failures never raise
        ms = (time.perf_counter() - t0) * 1000.0
        return {"key": key, "day": str(day), "score": {},
                "payload": None, "error": "%s" % (exc,), "ms": ms}


def _watch_parent() -> None:
    """Exit when the server process dies, even if it was force-killed
    (TerminateProcess skips atexit/finally, so workers must watch it)."""
    import multiprocessing as _mp
    from multiprocessing import connection as _conn
    parent = _mp.parent_process()
    if parent is None:
        return

    def _wait() -> None:
        try:
            _conn.wait([parent.sentinel])
        finally:
            os._exit(0)

    threading.Thread(target=_wait, name="parent-watch", daemon=True).start()


def _pool_init() -> None:
    _watch_parent()
    os.environ.pop("MODEL_API_KEY", None)
    for key in [k for k in os.environ if k.startswith("META_")]:
        os.environ.pop(key, None)


def _pool_job(args) -> dict:
    hook, config, day, knob, keep_payload = args
    return _single_run(hook, config, day, knob, keep_payload)


def run_day(config: dict, ref: str, knob: dict | None = None,
            keep_payload: bool = False) -> dict:
    """Run one day through the kind's hook (cached, never raises)."""
    kind = kind_of(config)
    hook = HOOKS["v4" if kind == "v4" else "legacy"]["run"]
    knob_n = copy.deepcopy(knob) if knob is not None else None
    return _single_run(hook, copy.deepcopy(config), str(ref), knob_n,
                       keep_payload)


def run_many(jobs: list, workers: int | None = None, keep_payload: bool = False,
             progress_cb=None) -> list:
    """Run jobs in order; workers=0 is sequential, n>=1 uses a spawn pool.

    ``workers=None`` takes the process-wide default (``set_default_workers``).
    Pool runs use and fill this process's score/payload caches.
    """
    jobs = list(jobs or [])
    if workers is None:
        workers = _DEFAULT_WORKERS
    if int(workers) <= 0:
        out = []
        for job in jobs:
            cfg = job.get("config", {})
            day = job.get("day", job.get("ref", "march:1"))
            knob = job.get("knob", None)
            if "patch" in job and job["patch"]:
                cfg = _restore_underscore(cfg, _apply_patch(kind_of(cfg), cfg,
                                                            job["patch"]))
            rec = run_day(cfg, str(day), knob, keep_payload=keep_payload)
            out.append(rec)
            if progress_cb is not None:
                try:
                    progress_cb(len(out), len(jobs))
                except Exception:
                    pass
        return out
    # Persistent spawn pool with clean env; fall back to sequential.
    global _POOL
    try:
        import concurrent.futures as _fut

        with _POOL_LOCK:
            if _POOL is None:
                import multiprocessing as _mp

                ctx = _mp.get_context("spawn")
                _POOL = _fut.ProcessPoolExecutor(max_workers=int(workers),
                                                 mp_context=ctx,
                                                 initializer=_pool_init)
                atexit.register(shutdown_pool)
            pool = _POOL
        slots = []  # (args, key, future or None)
        for job in jobs:
            cfg = job.get("config", {})
            if "patch" in job and job["patch"]:
                cfg = _restore_underscore(cfg, _apply_patch(kind_of(cfg), cfg,
                                                            job["patch"]))
            day = job.get("day", job.get("ref", "march:1"))
            knob = copy.deepcopy(job.get("knob", None))
            kind = kind_of(cfg)
            hook = HOOKS["v4" if kind == "v4" else "legacy"]["run"]
            a = (hook, copy.deepcopy(cfg), str(day), knob, bool(keep_payload))
            key = _canon_key(hook, a[1], a[2], knob)
            if key in _SCORE_CACHE and (not keep_payload or key in _PAYLOAD_CACHE):
                slots.append((a, key, None))  # cache hit: answered here
            else:
                slots.append((a, key, pool.submit(_pool_job, a)))
        out = []
        for a, key, fut in slots:
            if fut is None:
                rec = _pool_job(a)
            else:
                rec = fut.result()
                if rec.get("error") is None:
                    _cache_store(key, {"score": copy.deepcopy(rec.get("score", {})),
                                       "error": None, "payload": None},
                                 rec.get("payload"), bool(keep_payload))
            out.append(rec)
            if progress_cb is not None:
                try:
                    progress_cb(len(out), len(jobs))
                except Exception:
                    pass
        return out
    except Exception:
        shutdown_pool()  # a broken pool is dropped; the next run starts a fresh one
        return run_many(jobs, workers=0, keep_payload=keep_payload,
                        progress_cb=progress_cb)
