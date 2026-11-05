"""Parse every cached Muse ideas reply with this tree's idea parser (PARSE3).

Prints one line per reply file: the file, the parse status and the
(lever, label) list. ``--cache DIR`` parses the replies in that folder (default:
this tree's data/muse_cache/ideas). With ``--compare OTHER_TREE`` the same
command (same ``--cache``) is run in OTHER_TREE in a separate process and every
reply whose status, number of ideas or full idea dicts differ is printed.

Mock only: nothing here calls a model or reads a key.

Usage (from the project root)::

    python scripts/check_parse_replies.py [--cache DIR] [--compare OTHER_TREE]
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def cache_dir(tree: Path, cache=None) -> Path:
    """The folder of cached ideas replies: ``cache`` or the tree's own."""
    if cache:
        return Path(cache).resolve()
    return tree / "data" / "muse_cache" / "ideas"


def parse_tree(tree: Path, cache=None) -> dict:
    """{file name: {"status": ..., "ideas": [idea dict, ...]}} for a tree."""
    sys.path.insert(0, str(tree))
    from opsr.lab import improve as imp
    where = Path(imp.__file__).resolve()
    if tree.resolve() not in where.parents:
        raise SystemExit("parser comes from %s, not %s" % (where, tree))
    out = {}
    for path in sorted(glob.glob(str(cache_dir(tree, cache) / "*.json"))):
        with open(path, encoding="utf-8") as handle:
            text = json.load(handle).get("text", "")
        ideas, status = imp._parse_ideas_info(text)
        out[os.path.basename(path)] = {"status": status, "ideas": ideas}
    return out


def run_other(tree: Path, cache=None) -> dict:
    """The same run in another tree, in its own process."""
    env = dict(os.environ, MODEL_API_KEY="", FLOORLAB_MUSE="mock",
               PYTHONIOENCODING="utf-8")
    cmd = [sys.executable, str(Path(__file__).resolve()), "--json",
           "--tree", str(tree)]
    if cache:
        cmd += ["--cache", str(Path(cache).resolve())]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", env=env, cwd=str(tree),
                          timeout=300)
    if proc.returncode != 0:
        raise SystemExit("other tree failed: %s" % proc.stderr[-500:])
    return json.loads(proc.stdout)


def short(row: dict) -> list:
    """[(lever, label), ...] of a row, for one-line output."""
    return [(str(i.get("lever", "")), str(i.get("label", "")))
            for i in row["ideas"]]


def describe(row: dict) -> str:
    return "%s %d %s" % (row["status"], len(row["ideas"]), short(row))


def idea_diff(mine: dict, other: dict) -> str:
    """Where two ideas differ: the keys that moved, appeared or changed."""
    keys = sorted(set(mine) | set(other))
    parts = []
    for key in keys:
        if key not in other:
            parts.append("%s only here" % key)
        elif key not in mine:
            parts.append("%s only there" % key)
        elif mine[key] != other[key]:
            parts.append("%s differs" % key)
    return ", ".join(parts)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--cache", metavar="DIR",
                        help="folder of cached replies (default: this "
                             "tree's data/muse_cache/ideas)")
    parser.add_argument("--compare", metavar="OTHER_TREE",
                        help="run the same command in OTHER_TREE and print "
                             "every reply that differs")
    parser.add_argument("--tree", help=argparse.SUPPRESS)
    parser.add_argument("--json", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    tree = Path(args.tree) if args.tree else ROOT
    mine = parse_tree(tree, args.cache)
    if args.json:
        print(json.dumps(mine))
        return 0
    for name, row in mine.items():
        print("%s  %s  %s" % (name[:12], row["status"], short(row)))
    counts = {}
    for row in mine.values():
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print("files %d  %s" % (len(mine), counts))
    if not args.compare:
        return 0
    other = run_other(Path(args.compare), args.cache)
    diffs = 0
    for name in sorted(set(mine) | set(other)):
        a, b = mine.get(name), other.get(name)
        if a is None or b is None:
            side = "other tree only" if a is None else "this tree only"
            print("NOTE %s is in the %s (not compared)" % (name[:12], side))
        elif a != b:
            diffs += 1
            print("DIFF %s\n  this : %s\n  other: %s" % (
                name[:12], describe(a), describe(b)))
            if len(a["ideas"]) == len(b["ideas"]):
                for k, (x, y) in enumerate(zip(a["ideas"], b["ideas"])):
                    if x != y:
                        print("  idea %d: %s" % (k + 1, idea_diff(x, y)))
    print("differences %d of %d shared files" % (
        diffs, len(set(mine) & set(other))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
