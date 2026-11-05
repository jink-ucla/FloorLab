"""Precompute StoryBundles for gallery floors (run MS2).

Usage: build_stories.py --story A|B|C|D|all --mode live|cache|mock [--goal ID] [--out results/v4/stories]

A goal variant (--goal walking) writes story id <ID>-<goal> to <ID>-<goal>.json.

Adding one more story (layout, orders source, crew, answers) is a single
entry in STORIES below.
"""
from __future__ import annotations
import argparse, copy, json, shutil, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
STORIES = {"A": "data/stories/A.json", "B": "data/stories/B.json",
           "C": "data/stories/C.json", "D": "data/stories/D.json"}

def _load_entry(pid):
    p = ROOT / STORIES[pid]
    return json.loads(p.read_text(encoding="utf-8"))

def build_one(pid, mode, out_dir, budget, goal="everything"):
    sid = pid if goal == "everything" else "%s-%s" % (pid, goal)
    entry = _load_entry(pid)
    from opsr.lab.floor_config import preset_config, apply_floor_patch
    cfg = preset_config(entry.get("preset", pid))
    if isinstance(entry.get("patch"), dict) and entry["patch"]:
        cfg = apply_floor_patch(cfg, entry["patch"])
    if entry.get("confirm_all"):
        for rk, node in list((cfg.get("rules") or {}).items()):
            if isinstance(node, dict):
                node["confirmed"] = True
    answers = entry.get("answers") or {}
    stopwatch = entry.get("stopwatch")
    intake = {"method": "questions", "photo_url": None,
              "checklist": [{"item": "floor", "status": "done", "by": "owner"}],
              "ask": []}
    media_png = ROOT / "results" / "v4" / "media" / "sam_sketch.png"
    if entry.get("sketch") and media_png.is_file():
        intake = {"method": "photo", "photo_url": "/api/v4/media/sam_sketch.png",
                  "checklist": [{"item": "floor", "status": "done", "by": "owner"}],
                  "ask": []}
    site = {"owner_name": entry.get("owner_name", pid),
            "wage_per_h": (cfg.get("money") or {}).get("wage_per_hour"),
            "days_per_week": (cfg.get("money") or {}).get("days_per_week", 5),
            "weeks_per_year": (cfg.get("money") or {}).get("weeks_per_year", 50)}
    from opsr.lab.story_bundle import prepare_story, job_story
    args = {"config": cfg, "answers": answers, "stopwatch": stopwatch,
            "intake": intake, "improve": True, "mode": mode,
            "session": "build-" + sid, "story_id": sid,
            "title": {"en": "%s floor" % entry.get("owner_name", pid)},
            "site": site, "disclosure": entry.get("disclosure"),
            "goal": goal}
    class Ctx:
        def progress(self, p, stage=""): pass
        def partial(self, o): pass
    prepared = prepare_story(args, Ctx())
    res = job_story(prepared, Ctx())
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = Path(res["path"])
    try:
        dest.relative_to(out_dir)
        inside = True
    except Exception:
        inside = False
    if not inside:
        target = out_dir / dest.name
        if str(dest) != str(target):
            shutil.move(str(dest), str(target))
        res = {"story_id": res.get("story_id"), "path": str(target)}
    doc = json.loads(Path(res["path"]).read_text(encoding="utf-8"))
    muse = (doc.get("improve") or {}).get("muse") or {"mode": mode, "calls": 0, "usd": 0.0}
    calls = int(muse.get("calls", 0) or 0)
    try:
        usd = float(muse.get("usd", 0.0) or 0.0)
    except (TypeError, ValueError):
        usd = 0.0
    cache = out_dir / ("muse_cache_%s.json" % sid)
    cache.write_text(json.dumps({"mode": muse.get("mode", mode), "calls": calls, "usd": usd}), encoding="utf-8")
    budget["calls"] = float(budget.get("calls", 0)) + calls
    budget["usd"] = float(budget.get("usd", 0.0)) + usd
    print(json.dumps(res))
    return res

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--story", default="all")
    ap.add_argument("--mode", default="mock")
    ap.add_argument("--goal", default="everything")
    ap.add_argument("--out", default="results/v4/stories")
    ap.add_argument("--workers", type=int, default=0,
                    help="Simulate days in N pool processes (0 = one after another).")
    ns = ap.parse_args(argv)
    from opsr.lab import batch
    batch.set_default_workers(ns.workers)
    pids = ["A", "B", "C", "D"] if ns.story == "all" else [ns.story]
    out_dir = (ROOT / ns.out) if not str(ns.out).startswith("/") else Path(ns.out)
    budget = {"calls": 0, "usd": 0.0}
    for pid in pids:
        build_one(pid, ns.mode, out_dir, budget, goal=ns.goal)
        if budget["calls"] > 9 or budget["usd"] > 0.30:
            raise SystemExit("Muse budget exceeded")
    batch.shutdown_pool()
if __name__ == "__main__":
    main()
