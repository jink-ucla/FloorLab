"""Submission test: read one floor picture with Meta's Muse, live, exactly once.

    python scripts/live_photo_check.py IMAGE --yes

Run it by hand, once, when the studio is handed in. It refuses without --yes
and refuses when MODEL_API_KEY is empty (it only checks that the key is not
empty and never prints it). Before the call it prints the worst-case cost;
call_muse's budget guard (and META_BUDGET_USD, when that is set) still apply.
It writes results/v4/live_photo_check.json with the reading and the cost:
no key and no picture.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT_FILE = ROOT / "results" / "v4" / "live_photo_check.json"


def _refuse(text: str) -> int:
    print("live_photo_check: " + text, file=sys.stderr)
    return 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("image", help="a PNG or JPEG of a floor plan")
    ap.add_argument("--yes", action="store_true",
                    help="yes, spend a real Meta call on this picture")
    ap.add_argument("--out", default=str(OUT_FILE),
                    help="where to write the result (default: %(default)s)")
    args = ap.parse_args(argv)
    if not args.yes:
        return _refuse("this makes one real Meta call; run it again with "
                       "--yes to go ahead.")
    if not os.environ.get("MODEL_API_KEY"):
        return _refuse("MODEL_API_KEY is empty, so nothing was called. Set it "
                       "in this shell first (the key is never printed).")
    path = Path(args.image)
    if not path.is_file():
        return _refuse("there is no picture at %s." % path)
    from opsr.lab import intake, muse

    data = path.read_bytes()
    kind = intake.sniff_image(data)
    if kind is None:
        return _refuse("the picture must be a PNG or JPEG.")
    if len(data) > intake.MAX_IMAGE_BYTES:
        return _refuse("the picture is over 10 MB.")
    mime = "image/png" if kind == "png" else "image/jpeg"
    system, user = intake._photo_prompt(None)
    images = [{"mime": mime, "b64": base64.b64encode(data).decode("ascii")}]
    max_out = muse.ROLE_SETTINGS["floor_reader"]["max_output_tokens"]
    worst = muse._worst_case_usd(system, user, images, max_out)
    print("Reader: Meta's Muse, live. One picture, exactly one call (no retry; "
          "an out-of-bounds count is clamped instead).")
    print("Worst-case cost before the call: $%.4f (max_output_tokens %d)"
          % (worst, max_out))
    cap = os.environ.get("META_BUDGET_USD", "")
    print("Budget guards: call_muse's cap%s." % (
        " and META_BUDGET_USD=%s" % cap if cap else ""))
    started = time.monotonic()
    res = intake.read_floor_image(data, mime, None, session="live_photo_check",
                                  mode="live", reader="muse",
                                  retry=False)
    took = round(time.monotonic() - started, 1)
    m = res["muse"]
    print("Muse read it: %s (%.1f s, %d call(s), cached: %s)"
          % ("yes" if m.get("read") else "no", took, m.get("calls", 0),
             m.get("cached")))
    print("Reading: " + json.dumps(m.get("reading") or {}, sort_keys=True))
    print("From your picture: " + str(m.get("message", "")))
    print("Muse cost: $%.4f" % float(m.get("usd") or 0.0))
    doc = {"checked_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "reader": "muse", "mode": "live",
           "picture_sha256_16": hashlib.sha256(data).hexdigest()[:16],
           "worst_case_usd": round(worst, 6),
           "seconds": took, "calls": m.get("calls", 0),
           "usd": float(m.get("usd") or 0.0), "cached": bool(m.get("cached")),
           "read": bool(m.get("read")), "message": m.get("message", ""),
           "reading": m.get("reading") or {},
           "from_picture": m.get("from_picture", []),
           "defaults": m.get("defaults", []),
           "rows": [{"path": f.get("path"), "label": f["label"]["en"],
                     "value": f.get("value"), "display": f.get("display")}
                    for f in res.get("fields", [])]}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print("Wrote " + str(out))
    return 0 if m.get("read") else 1


if __name__ == "__main__":
    raise SystemExit(main())
