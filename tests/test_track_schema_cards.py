"""AUD2: resolve_track drops a card whose number is unchecked, exactly as present.js cardChecked does."""
import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from opsr.studio.track_schema import resolve_track

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
PRESENT = ROOT / "opsr" / "studio" / "static" / "owner" / "present.js"
TRACK = ROOT / "opsr" / "studio" / "static" / "owner" / "tracks" / "story.json"
STORIES = ROOT / "results" / "v4" / "stories"

RESOLVE = r"""
const fs=require('fs');
global.window=global; global.document={};
eval(fs.readFileSync(process.argv[1],'utf8').replace('FloorPresent.init();',''));
const cases=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
console.log(JSON.stringify(cases.map(c=>global.FloorPresentResolve(c.track,c.bundle))));
"""


def _track():
    return json.loads(TRACK.read_text(encoding="utf-8"))


def _bundle(name="D-cost"):
    return json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))


def _slots(card):
    out = []
    for key in ("value", "range", "caption"):
        node = card.get(key)
        txt = node.get("en") if isinstance(node, dict) else None
        out += [m.split(".")[0] for m in re.findall(r"\{([^}]*)\}", str(txt))] if txt else []
    return out


def _card_ids(resolved):
    return [it["id"] for it in resolved["items"] if it.get("kind") == "card"]


def test_unchecked_number_drops_the_card_that_shows_it():
    track, bundle = _track(), _bundle()
    base = resolve_track(track, bundle)
    shown = _card_ids(base)
    assert shown
    target = None
    for c in track["cards"]:
        sl = [s for s in _slots(c) if isinstance(bundle["numbers"].get(s), dict)]
        if sl and (c.get("id") in shown):
            target = (c, sl[0])
            break
    assert target is not None
    card, key = target
    bundle2 = copy.deepcopy(bundle)
    bundle2["numbers"][key]["checked"] = False
    after = resolve_track(track, bundle2)
    gone = set(c.get("id") for c in track["cards"] if key in _slots(c))
    assert card.get("id") in gone
    assert not (set(_card_ids(after)) & gone)
    # a checked number leaves the card alone
    bundle3 = copy.deepcopy(bundle)
    bundle3["numbers"][key]["checked"] = True
    assert _card_ids(resolve_track(track, bundle3)) == shown


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_python_and_present_js_resolve_the_same_with_checked_and_unchecked(tmp_path):
    track = _track()
    cases, labels = [], []
    for name in ("D-cost", "A", "B-crew"):
        bundle = _bundle(name)
        cases.append({"track": track, "bundle": bundle})
        labels.append(name)
        keys = sorted(set(s for c in track["cards"] for s in _slots(c)
                          if isinstance(bundle["numbers"].get(s), dict)))
        assert keys
        for key in keys:
            b2 = copy.deepcopy(bundle)
            b2["numbers"][key]["checked"] = False
            cases.append({"track": track, "bundle": b2})
            labels.append("%s:%s" % (name, key))
        b3 = copy.deepcopy(bundle)
        for key in keys:
            b3["numbers"][key]["checked"] = False
        cases.append({"track": track, "bundle": b3})
        labels.append("%s:all" % name)
    dump = tmp_path / "cases.json"
    dump.write_text(json.dumps(cases), encoding="utf-8")
    p = subprocess.run([NODE, "-e", RESOLVE, str(PRESENT), str(dump)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr
    js = json.loads(p.stdout)
    assert len(js) == len(cases)
    differing = 0
    base = {}
    for lab, case, got in zip(labels, cases, js):
        want = json.loads(json.dumps(resolve_track(case["track"], case["bundle"])))
        assert [(i["id"], i["kind"], round(i["t0"], 6), round(i["t1"], 6)) for i in got["items"]] == \
               [(i["id"], i["kind"], round(i["t0"], 6), round(i["t1"], 6)) for i in want["items"]], lab
        assert got.get("total") == want.get("total") or abs(got.get("total", 0) - want.get("total", 0)) < 1e-6, lab
        if ":" not in lab:
            base[lab] = _card_ids(want)
    for lab, case, got in zip(labels, cases, js):
        if ":" in lab:
            if _card_ids(got) != base[lab.split(":")[0]]:
                differing += 1
    assert differing > 0  # unchecked numbers really remove cards
