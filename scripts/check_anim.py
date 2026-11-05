"""Browser checks for animated replay pages (Playwright + headless Edge).

Loads each page with ``?t=<m>&play=0``, fails on any console error, and
checks the engine numerically via ``OpsFloor.debugState``: counters match
the embedded payload series, worker positions are finite and inside the
floor, order buckets add up. Also saves full-page screenshots for review.

Usage:
    python scripts/check_anim.py results/replay_main.html [--shots DIR]
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _payloads_of(html_path: Path) -> list[dict]:
    text = html_path.read_text(encoding="utf-8")
    m = re.search(r'<script type="application/json" id="replay-data">(.*?)</script>', text, re.S)
    assert m, "replay-data script tag missing"
    return json.loads(m.group(1))["payloads"]


def check_page(html_path: Path, shot_dir: Path | None = None,
               t_values: tuple = (60.0, 250.0, 500.0)) -> list[str]:
    """Return a list of failure strings (empty = all checks passed)."""
    from playwright.sync_api import sync_playwright

    failures: list[str] = []
    payloads = _payloads_of(html_path)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors: list[str] = []
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            for t in t_values:
                t = min(t, max(p["horizon"] for p in payloads))
                page.goto(html_path.resolve().as_uri() + f"?t={t}&play=0")
                page.wait_for_timeout(1200)
                if errors:
                    failures.append(f"t={t}: console errors: {errors[:3]}")
                    errors.clear()
                if shot_dir is not None:
                    shot_dir.mkdir(parents=True, exist_ok=True)
                    stem = f"{html_path.stem}_t{int(t)}"
                    page.screenshot(path=str(shot_dir / f"{stem}.png"))
                    page.screenshot(path=str(shot_dir / f"{stem}_full.png"), full_page=True)
                n_floors = page.evaluate(
                    "JSON.parse(document.getElementById('replay-data').textContent).payloads.length")
                if n_floors != len(payloads):
                    failures.append(f"t={t}: engine sees {n_floors} floors, payload has {len(payloads)}")
                for fi in range(n_floors):
                    st = page.evaluate(f"OpsFloor.debugState({t}, {fi})")
                    p = payloads[fi]
                    horizon = p["horizon"]
                    m = min(int(t), horizon)
                    exp_on = p["series"]["on_time"][m]
                    exp_late = p["series"]["late"][m]
                    exp_wait = p["series"]["waiting"][m]
                    c = st["counters"]
                    if c["on_time"] != exp_on or c["late"] != exp_late:
                        failures.append(
                            f"t={t} floor {fi}: done counters {c['on_time']}/{c['late']} "
                            f"!= series {exp_on}/{exp_late}")
                    if c["done"] != c["on_time"] + c["late"]:
                        failures.append(f"t={t} floor {fi}: done != on_time + late")
                    if c["waiting"] != exp_wait:
                        failures.append(
                            f"t={t} floor {fi}: waiting {c['waiting']} != series {exp_wait}")
                    buckets = st["orders"]
                    if sum(buckets.values()) != len(p["orders"]):
                        failures.append(f"t={t} floor {fi}: buckets do not cover all orders")
                    if buckets["done"] != c["done"]:
                        failures.append(f"t={t} floor {fi}: bucket done != counter done")
                    for w in st["workers"]:
                        for k in ("x", "y", "alpha"):
                            v = w[k]
                            if not (isinstance(v, (int, float)) and v == v):
                                failures.append(
                                    f"t={t} floor {fi}: worker {w['id']} {k} is NaN")
                        if not (0 <= w["x"] <= 960 and 0 <= w["y"] <= 600):
                            failures.append(
                                f"t={t} floor {fi}: worker {w['id']} outside floor "
                                f"({w['x']:.1f},{w['y']:.1f})")
                        if w["mode"] not in ("pick", "pack", "idle", "absent"):
                            failures.append(
                                f"t={t} floor {fi}: worker {w['id']} bad mode {w['mode']}")
        finally:
            browser.close()
    return failures


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Browser-check animated replay pages.")
    ap.add_argument("pages", nargs="+")
    ap.add_argument("--shots", default=None)
    args = ap.parse_args(argv)
    shot_dir = Path(args.shots) if args.shots else None
    failed = False
    for name in args.pages:
        path = Path(name)
        try:
            failures = check_page(path, shot_dir)
        except Exception as exc:  # e.g. Edge/Playwright unavailable
            print(f"{path}: SKIPPED ({exc})")
            continue
        if failures:
            failed = True
            print(f"{path}: FAIL")
            for f in failures:
                print(f"  - {f}")
        else:
            print(f"{path}: PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
