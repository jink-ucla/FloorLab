"""Engine regression guard (FIXES3).

Runs FIFO, EDF and TEMPLATE on every spec of DEV, HELDOUT_IID and
HELDOUT_SHIFT, both with record_trace=False and True, and either saves
{name: [reward, metrics]} to a JSON file (--save PATH) or compares
against one (--check PATH), exiting non-zero on any difference (exact
equality, including floats).

Key format: "{policy}|{spec_name}|trace={0|1}", e.g. "fifo|surge:3|trace=1".
A fresh policy is loaded per episode (as in opsr.search.worker).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


POLICIES = ("fifo", "edf", "template")
SET_NAMES = ("DEV", "HELDOUT_IID", "HELDOUT_SHIFT")


def collect() -> dict:
    """Run all policy x spec x trace-mode episodes; return {name: [reward, metrics]}."""
    from opsr.policy.programs import PROGRAMS
    from opsr.policy.sandbox import load_policy
    from opsr.sim import scenarios as sc
    from opsr.sim.engine import simulate

    out: dict = {}
    for policy in POLICIES:
        src = PROGRAMS[policy]
        for set_name in SET_NAMES:
            for spec in sc.SETS[set_name]:
                for record_trace in (False, True):
                    decide = load_policy(src)
                    scenario = sc.make_scenario(spec)
                    res = simulate(
                        scenario,
                        decide,
                        record_trace=record_trace,
                        policy_label=policy,
                    )
                    key = f"{policy}|{spec.name}|trace={int(record_trace)}"
                    out[key] = [res["reward"], res["metrics"]]
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Engine regression guard.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save", type=str, default=None, help="Save results to PATH.")
    group.add_argument("--check", type=str, default=None, help="Compare against PATH.")
    args = parser.parse_args(argv)

    if args.save is not None:
        data = collect()
        path = Path(args.save)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        print(f"saved {len(data)} entries to {path}")
        return 0

    path = Path(args.check)
    try:
        expected = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"expected file not found: {path}", file=sys.stderr)
        return 2
    actual = collect()
    diffs: list[str] = []
    if set(actual.keys()) != set(expected.keys()):
        missing = sorted(set(expected.keys()) - set(actual.keys()))
        extra = sorted(set(actual.keys()) - set(expected.keys()))
        if missing:
            diffs.append(f"missing keys: {missing}")
        if extra:
            diffs.append(f"extra keys: {extra}")
    for key in sorted(set(actual.keys()) & set(expected.keys())):
        if actual[key] != expected[key]:
            diffs.append(f"difference in {key}")
    if diffs:
        for line in diffs:
            print(line, file=sys.stderr)
        print(f"{len(diffs)} differences", file=sys.stderr)
        return 1
    print(f"zero differences ({len(actual)} entries)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
