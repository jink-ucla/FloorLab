"""Engine regression guard (FIXES3).

Runs FIFO, EDF and TEMPLATE on every spec of DEV, HELDOUT_IID and
HELDOUT_SHIFT, both with record_trace=False and True, and either saves
{name: [reward, metrics]} to a JSON file (--save PATH) or compares
against one (--check PATH), exiting non-zero on any difference.

--check compares the structure, the keys, ints, bools, strings and None
exactly, and two floats with math.isclose(rel_tol=1e-12, abs_tol=1e-12): the
same run on another platform can differ in a float's last digits
(results/engine_regress.json was saved on Windows). An int gets no such
tolerance, even next to a float: 791 matches 791.0 but not 791.0000000001.
The success line counts the floats that differ only in their last digits.
With --exact every float must match bit for bit and an int never matches a
float; each value that does not match is listed as a difference.

Key format: "{policy}|{spec_name}|trace={0|1}", e.g. "fifo|surge:3|trace=1".
A fresh policy is loaded per episode (as in opsr.search.worker).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


POLICIES = ("fifo", "edf", "template")
SET_NAMES = ("DEV", "HELDOUT_IID", "HELDOUT_SHIFT")
# How far a float may be from the saved one and still count as the same:
# only its last digits.
REL_TOL = 1e-12
ABS_TOL = 1e-12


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


def _same_number(exp, act, exact: bool) -> bool:
    """Equal values; with exact, two floats must also be the same bit for bit,
    and an int never matches a float."""
    if isinstance(exp, float) and isinstance(act, float):
        return exp.hex() == act.hex() or (not exact and exp == act)
    if exact and isinstance(exp, float) != isinstance(act, float):
        return False
    return exp == act


def compare(expected, actual, where: str, exact: bool = False) -> tuple[list[str], list[str]]:
    """Compare one saved entry with a fresh one; return (differences, near floats).

    Dicts must have the same keys and lists the same length; ints, bools,
    strings and None must be equal, and a bool is never read as a number
    (True is not 1). An int must be equal even when the other value is a
    float (791 and 791.0, never 791.0000000001). Two floats that are not
    equal but are math.isclose(REL_TOL, ABS_TOL) are near, not a difference;
    with exact=True they are a difference, two floats must match bit for bit,
    and an int never matches a float.
    """
    diffs: list[str] = []
    near: list[str] = []

    def walk(exp, act, at: str) -> None:
        if isinstance(exp, dict) and isinstance(act, dict):
            missing = sorted(set(exp) - set(act))
            extra = sorted(set(act) - set(exp))
            if missing or extra:
                diffs.append(f"difference in {at}: missing keys {missing}, extra keys {extra}")
            for key in sorted(set(exp) & set(act)):
                walk(exp[key], act[key], f"{at}.{key}")
        elif isinstance(exp, list) and isinstance(act, list):
            if len(exp) != len(act):
                diffs.append(f"difference in {at}: {len(act)} items, expected {len(exp)}")
                return
            for i, (e, a) in enumerate(zip(exp, act)):
                walk(e, a, f"{at}[{i}]")
        elif isinstance(exp, bool) or isinstance(act, bool):
            if not (isinstance(exp, bool) and isinstance(act, bool) and exp == act):
                diffs.append(f"difference in {at}: {act!r}, expected {exp!r}")
        elif (isinstance(exp, (int, float)) and isinstance(act, (int, float))
              and (isinstance(exp, float) or isinstance(act, float))):
            if _same_number(exp, act, exact):
                return
            # only two floats can be near: an int on either side must be equal, as == required
            if (not exact and isinstance(exp, float) and isinstance(act, float)
                    and math.isclose(exp, act, rel_tol=REL_TOL, abs_tol=ABS_TOL)):
                near.append(f"{at}: {act!r}, saved {exp!r}")
            else:
                diffs.append(f"difference in {at}: {act!r}, expected {exp!r}")
        elif exp != act:
            diffs.append(f"difference in {at}: {act!r}, expected {exp!r}")

    walk(expected, actual, where)
    return diffs, near


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Engine regression guard.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save", type=str, default=None, help="Save results to PATH.")
    group.add_argument("--check", type=str, default=None, help="Compare against PATH.")
    parser.add_argument("--exact", action="store_true",
                        help="With --check: floats must match bit for bit too, "
                             "and an int never matches a float.")
    args = parser.parse_args(argv)
    if args.exact and args.check is None:
        parser.error("--exact goes with --check")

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
    near: list[str] = []
    if set(actual.keys()) != set(expected.keys()):
        missing = sorted(set(expected.keys()) - set(actual.keys()))
        extra = sorted(set(actual.keys()) - set(expected.keys()))
        if missing:
            diffs.append(f"missing keys: {missing}")
        if extra:
            diffs.append(f"extra keys: {extra}")
    for key in sorted(set(actual.keys()) & set(expected.keys())):
        entry_diffs, entry_near = compare(expected[key], actual[key], key, exact=args.exact)
        diffs.extend(entry_diffs)
        near.extend(entry_near)
    if diffs:
        for line in diffs:
            print(line, file=sys.stderr)
        print(f"{len(diffs)} differences", file=sys.stderr)
        return 1
    line = f"zero differences ({len(actual)} entries"
    if near:
        line += (f"; {len(near)} floats differ only in their last digits" if len(near) > 1
                 else "; 1 float differs only in its last digits")
    print(line + ")")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
