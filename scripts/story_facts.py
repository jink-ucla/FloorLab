"""Print per-story facts from built StoryBundles (run DOC1).

Usage: python scripts/story_facts.py [--dir results/v4/stories]

Reads results/v4/stories/{A,B,C,D}.json and prints, per story: title,
layout type, owner name, calibration level and each owner number
(model vs owner, pass), the shown day's label, the current way's
walking km, late orders and picker-hours on that day, the counts of
ideas proposed / verified, the recommended option's practice name,
hours a week (point and range), the verdict line, and the Muse mode
and spend from improve.muse. Every number printed comes straight
from the JSON, formatted with opsr.lab.fmt.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from opsr.lab.fmt import fmt_number


def _en(x):
    if isinstance(x, dict) and "en" in x:
        return str(x["en"])
    if x is None:
        return ""
    return str(x)


def _num(node):
    """Format a numbers-node dict with opsr.lab.fmt; return (point, lo-hi)."""
    if not isinstance(node, dict):
        return ("n/a", "n/a")
    unit = str(node.get("unit", "count"))
    try:
        point = fmt_number(node.get("value", 0), unit)
    except Exception:
        point = str(node.get("text", node.get("value", "n/a")))
    try:
        lo = fmt_number(node.get("lo", node.get("value", 0)), unit)
        hi = fmt_number(node.get("hi", node.get("value", 0)), unit)
    except Exception:
        lo = hi = point
    if lo == hi:
        rng = point
    else:
        rng = "%s-%s" % (lo, hi)
    return (point, rng)


def _raw(node):
    if not isinstance(node, dict):
        return "n/a"
    v = node.get("value", node.get("text", "n/a"))
    return str(v)


def _story_facts(doc: dict) -> list:
    lines = []
    sid = str(doc.get("story_id", "?"))
    title = _en(doc.get("title"))
    layout = str(doc.get("layout_type", "?"))
    site = doc.get("site") or {}
    owner = str(site.get("owner_name", "?"))
    lines.append("Story %s: %s (layout %s, owner %s)" % (sid, title, layout, owner))
    cal = doc.get("calibration_result") or {}
    level = str(cal.get("level", "?"))
    lines.append("  calibration: %s" % level)
    for n in cal.get("numbers", []) or []:
        nid = str(n.get("id", "?"))
        unit = str(n.get("unit", ""))
        owner_v = n.get("owner")
        model_v = n.get("model")
        passed = bool(n.get("passed"))
        try:
            o_txt = fmt_number(float(owner_v), _unit_for(nid, unit)) if owner_v is not None else "unknown"
        except Exception:
            o_txt = str(owner_v)
        try:
            if isinstance(model_v, (int, float)):
                m_txt = fmt_number(float(model_v), _unit_for(nid, unit))
            else:
                m_txt = str(model_v)
        except Exception:
            m_txt = str(model_v)
        lines.append("  check %s: model %s vs owner %s -> %s" % (
            nid, m_txt, o_txt, "pass" if passed else "FAIL"))
    day = doc.get("day") or {}
    lines.append("  shown day: %s" % _en(day.get("label")))
    nums = doc.get("numbers") or {}
    km_p, _ = _num(nums.get("km_today"))
    late_p, _ = _num(nums.get("late_orders_today"))
    wh_p, _ = _num(nums.get("walk_h_cur"))
    lines.append("  current way that day: walking %s km, late orders %s, picker-hours %s" % (
        km_p, late_p, wh_p))
    ni_p, _ = _num(nums.get("n_ideas"))
    nv_p, _ = _num(nums.get("n_verified"))
    lines.append("  ideas proposed %s, verified %s" % (ni_p, nv_p))
    rec_id = doc.get("recommended")
    opts = doc.get("options") or []
    rec = next((o for o in opts if o.get("id") == rec_id), None)
    if rec is None and opts:
        rec = opts[0]
    if rec is not None:
        prac = _en(rec.get("practice") or rec.get("title"))
        onums = rec.get("numbers") or {}
        hw = onums.get("hours_week")
        if isinstance(hw, dict):
            hw_p, hw_r = _num(hw)
        else:
            hw_p, hw_r = _num(nums.get("hours_week"))
        lines.append("  recommended %s: %s, %s h a week (range %s)" % (
            rec.get("id"), prac, hw_p, hw_r))
    else:
        lines.append("  recommended: none")
    verdict = doc.get("verdict") or {}
    lines.append("  verdict: %s" % _en(verdict.get("line")))
    muse = (doc.get("improve") or {}).get("muse") or {}
    mode = str(muse.get("mode", "?"))
    try:
        usd = float(muse.get("usd", 0.0) or 0.0)
    except (TypeError, ValueError):
        usd = 0.0
    try:
        calls = int(muse.get("calls", 0) or 0)
    except (TypeError, ValueError):
        calls = 0
    lines.append("  Muse: mode %s, %d calls, $%.4f" % (mode, calls, usd))
    if doc.get("built"):
        lines.append("  built: %s" % str(doc.get("built")))
    return lines


def _unit_for(nid: str, unit: str) -> str:
    if unit in ("orders/day", "orders/week"):
        return "count"
    if unit in ("h/week",):
        return "h"
    if unit in ("clock",):
        return "count"
    if unit:
        return "count"
    return "count"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="results/v4/stories")
    ns = ap.parse_args(argv)
    d = Path(ns.dir)
    if not d.is_absolute():
        d = ROOT / ns.dir
    for pid in ("A", "B", "C", "D"):
        p = d / ("%s.json" % pid)
        if not p.is_file():
            print("Story %s: missing (%s)" % (pid, p))
            print("")
            continue
        doc = json.loads(p.read_text(encoding="utf-8"))
        for line in _story_facts(doc):
            print(line)
        print("")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
