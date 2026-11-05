"""BND4: left_behind counts orders packed and on no truck at the end of the day."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from opsr.lab import score

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
STORY_FLOOR = ROOT / "opsr" / "replay" / "assets" / "story_floor.js"
STORIES = ROOT / "results" / "v4" / "stories"
TU = {"workers": []}
LAYERS = {"avg_share": 0.0}


def _payload(olife, trucks_out):
    orders = [[i + 1, 0.0, 0, 10, 5] for i in range(len(olife))]
    return {"orders": orders, "olife": olife, "trucks_out": trucks_out,
            "end_time": 570.0, "shift_end": 510.0, "horizon": 570,
            "trucks": [{"departs": 480.0}]}


def _score(payload):
    return score.day_score(payload, _tu=TU, _layers=LAYERS)


def test_order_that_misses_two_trucks_then_ships_counts_zero():
    # it missed the first two departures, then rode the third
    olife = [[0, 0, 0, 0, 50.0, 2, 480.0, 1]]
    trucks_out = [[0, 240.0, 1, 0, 0, 1], [1, 390.0, 1, 0, 0, 1], [2, 480.0, 1, 0, 1, 0]]
    assert _score(_payload(olife, trucks_out))["left_behind"] == 0


def test_packed_order_never_shipped_counts_one():
    olife = [[0, 0, 0, 0, 50.0, 0, 240.0, 1],
             [0, 0, 0, 0, 60.0, -1, -1.0, 0],
             [0, 0, 0, 0, -1.0, -1, -1.0, 0]]
    assert _score(_payload(olife, [[0, 240.0, 1, 0, 0, 5]]))["left_behind"] == 1


def test_never_above_the_days_orders():
    olife = [[0, 0, 0, 0, 50.0, -1, -1.0, 0] for _ in range(4)]
    trucks_out = [[k, 100.0 * k, 4, 0, 0, 4] for k in range(5)]
    res = _score(_payload(olife, trucks_out))
    assert res["left_behind"] == 4 <= res["n_orders_due"]


def test_other_keys_do_not_depend_on_the_departures_column():
    olife = [[0, 0, 0, 0, 50.0, 0, 240.0, 1], [0, 0, 0, 0, 60.0, -1, -1.0, 0]]
    a = _score(_payload(olife, [[0, 240.0, 1, 0, 0, 0]]))
    b = _score(_payload(olife, [[0, 240.0, 1, 0, 0, 9]]))
    a.pop("left_behind"), b.pop("left_behind")
    assert a == b


COUNT = r"""
const fs=require('fs');
global.window=global; global.document={createElement(){return {getContext(){return null}}}};
eval(fs.readFileSync(process.argv[1],'utf8').replace('function drawSide(','OpsStory.__t = {buildRT: buildRT, sideCounters: sideCounters};\nfunction drawSide('));
const T=global.OpsStory.__t;
const payloads=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const ends=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));
console.log(JSON.stringify(payloads.map((p,i)=>T.sideCounters(T.buildRT(p),ends[i],1,true).left)));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_real_payloads_equal_the_compare_tile_at_the_end_of_the_day(tmp_path):
    payloads, want, ends = [], [], []
    for name in sorted(p.stem for p in STORIES.glob("*.json")):
        doc = json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))
        for way in ("current", "new"):
            run = (doc.get("runs") or {}).get(way)
            if run:
                payloads.append(run)
                # Compare's "Skip to end of day" stops at the story's views.end_min
                ends.append(doc["views"]["end_min"])
                res = score.day_score(run)
                assert res["left_behind"] <= res["n_orders_due"]
                want.append(res["left_behind"])
    assert len(want) >= 5
    dump = tmp_path / "payloads.json"
    dump.write_text(json.dumps(payloads), encoding="utf-8")
    dump_ends = tmp_path / "ends.json"
    dump_ends.write_text(json.dumps(ends), encoding="utf-8")
    p = subprocess.run([NODE, "-e", COUNT, str(STORY_FLOOR), str(dump), str(dump_ends)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == want
