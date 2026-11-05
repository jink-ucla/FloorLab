"""Subprocess worker for evaluate_source (SPEC 5).

Run as ``python -m opsr.search.worker`` with cwd = project root.
Reads one JSON object from stdin::

    {"source": str, "specs": [spec dicts], "record_trace": bool,
     "label": str, "env": str}

``env`` names a registered environment (SPEC_DC 8) and defaults to
``"v1"`` when absent, so payloads from older callers keep working.

Loads a fresh policy per scenario, simulates, and prints one JSON object::

    {"results": [{"name", "spec", "reward", "metrics",
                  "violation_reasons", "trace"?}]}
    or {"error": ...}
"""

from __future__ import annotations

import inspect
import json
import sys


def _simulate(env, scenario, decide, record_trace: bool, label: str) -> dict:
    """Call the env's simulate, tolerating no ``policy_label`` parameter."""
    try:
        params = inspect.signature(env.simulate).parameters
    except (TypeError, ValueError):
        params = {}
    accepts_label = (not params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        or "policy_label" in params)
    if accepts_label:
        return env.simulate(scenario, decide, record_trace=record_trace,
                            policy_label=label)
    return env.simulate(scenario, decide, record_trace=record_trace)


def main() -> None:
    try:
        raw = sys.stdin.read()
    except Exception as exc:  # defensive
        sys.stdout.write(json.dumps({"error": f"worker read stdin: {exc}"}))
        sys.stdout.flush()
        return
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except Exception as exc:
        sys.stdout.write(json.dumps({"error": f"worker bad input: {exc}"}))
        sys.stdout.flush()
        return
    try:
        source = payload.get("source", "")
        specs = payload.get("specs", [])
        record_trace = bool(payload.get("record_trace", False))
        label = str(payload.get("label", ""))
        env_name = str(payload.get("env", "v1") or "v1")

        from opsr.envs import get_env
        from opsr.policy.sandbox import load_policy

        env = get_env(env_name)

        results = []
        for spec_dict in specs:
            scenario = env.make_scenario(dict(spec_dict))
            decide = load_policy(source)
            out = _simulate(env, scenario, decide, record_trace, label)
            try:
                name = scenario.name
            except AttributeError:
                name = str(spec_dict.get("family", "?")) + ":" + str(
                    spec_dict.get("seed", "?"))
            entry = {
                "name": name,
                "spec": dict(spec_dict),
                "reward": float(out.get("reward", 0.0)),
                "metrics": dict(out.get("metrics", {})),
                "violation_reasons": list(out.get("violation_reasons", [])),
            }
            if record_trace:
                entry["trace"] = out.get("trace")
            results.append(entry)
        sys.stdout.write(json.dumps({"results": results}))
        sys.stdout.flush()
    except Exception as exc:
        try:
            sys.stdout.write(json.dumps({"error": f"worker failed: {exc}"}))
            sys.stdout.flush()
        except Exception:
            pass


if __name__ == "__main__":
    main()
