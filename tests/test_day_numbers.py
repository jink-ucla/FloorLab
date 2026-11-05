"""AUD2/AUD3: the shown day's trips and km are counted to the end of the day, as Compare's tiles count them,
at every speed, and every screen that quotes them quotes the same figures."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from opsr.lab import fmt as F
from opsr.lab import story_bundle as sb

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
STORY_FLOOR = ROOT / "opsr" / "replay" / "assets" / "story_floor.js"
STORIES = ROOT / "results" / "v4" / "stories"
SHIPPED = ("A", "A-walking", "B", "B-crew", "C", "C-labour", "C-turnaround", "D", "D-cost")

COUNT = r"""
const fs=require('fs');
global.window=global; global.document={createElement(){return {getContext(){return null}}}};
eval(fs.readFileSync(process.argv[1],'utf8').replace('function drawSide(','OpsStory.__t = {buildRT: buildRT, sideCounters: sideCounters};\nfunction drawSide('));
const T=global.OpsStory.__t;
const payloads=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const ends=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));
console.log(JSON.stringify(payloads.map((p,i)=>{const s=T.sideCounters(T.buildRT(p),ends[i],1,true);return {trips:s.trips,km:s.km,on:s.on,due:s.due};})));
"""


def _reassemble(d):
    """Assemble the story again from the pieces the shipped file stores (the file itself may be older)."""
    g = d.get("goal") or {}
    return sb.assemble(d["config"], d["calibration_result"], d["runs"]["current"], d["runs"]["new"], d["views"],
                       improve=d["improve"], intake=d["intake"], story_id=d["story_id"], title=d["title"],
                       site=d["site"], disclosure=d["disclosure"], stage=d["stage"],
                       goal=g.get("id"), levers=[l["id"] for l in g.get("levers", [])] or None,
                       why=g.get("why"), source=g.get("source"))


def _tour(t0, t1, path):
    return [0, t0, t1, [], path, "r"]


def test_trip_counts_when_started_and_km_stops_at_end_of_day():
    path = [[0.0, 0, 0], [10.0, 1000, 0], [20.0, 1000, 2000]]
    payload = {"picks": [_tour(0, 12, [[0.0, 0, 0], [10.0, 1000, 0], [12.0, 1000, 2000]]),  # ended before: whole path, 3 km
                         _tour(5, 30, path),          # running at the end: segments up to 15
                         _tour(16, 40, path),         # started after: not a trip
                         ]}
    trips, km = sb._end_of_day_counters(payload, 15.0)
    assert trips == 2
    assert km == pytest.approx(3.0 + 1.0)
    assert sb._end_of_day_counters(payload, 100.0)[0] == 3
    assert sb._end_of_day_counters({}, 15.0) is None


def test_end_of_day_truck_counts_shipped_on_time_orders_of_all_orders():
    payload = {"orders": [[0, 1], [1, 2], [2, 3]],
               "olife": [[0, 0, 0, 0, 0, 0, 10.0, True], [0, 0, 0, 0, 0, 1, 50.0, True], [0, 0, 0, 0, 0, -1, 0, False]]}
    assert sb._end_of_day_truck(payload, 20.0) == (1, 3)
    assert sb._end_of_day_truck(payload, 60.0) == (2, 3)
    assert sb._end_of_day_truck({}, 20.0) == (0, 0)
    assert sb._end_of_day_truck(payload, None) is None


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_bundle_numbers_equal_the_compare_tiles_at_end_of_the_day(tmp_path):
    payloads, want, ends, trucks = [], [], [], {}
    for name in SHIPPED:
        shipped = json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))
        doc = _reassemble(shipped)
        runs = doc["runs"]
        n = doc["numbers"]
        assert runs.get("new"), name
        km_cur = n["km_today"]["value"]
        km_new = n["km_new_today"]["value"]
        # saved and change are the difference of the two figures as shown (one decimal)
        shown = round(F.round_half_away(km_cur, 1) - F.round_half_away(km_new, 1), 1)
        assert n["km_saved_today"]["value"] == pytest.approx(shown), name
        assert n["km_change_today"]["value"] == pytest.approx(-shown), name
        assert float(n["km_today"]["text"]) - float(n["km_new_today"]["text"]) == pytest.approx(
            float(n["km_saved_today"]["text"])), name
        for way, tkey, km in (("current", "trips_cur", km_cur), ("new", "trips_new", km_new)):
            payloads.append(runs[way])
            ends.append(doc["views"]["end_min"])
            want.append((name, way, n[tkey]["value"], km))
            if way == "new":
                rec = [o for o in doc["options"] if o.get("recommended")]
                zl = [c for o in rec for c in o["changes"] if c.get("kind") == "zones" and c.get("truck")]
                trucks[len(want) - 1] = (zl[0]["truck"] if zl else None)
    dump = tmp_path / "payloads.json"
    dump.write_text(json.dumps(payloads), encoding="utf-8")
    dump_ends = tmp_path / "ends.json"
    dump_ends.write_text(json.dumps(ends), encoding="utf-8")
    p = subprocess.run([NODE, "-e", COUNT, str(STORY_FLOOR), str(dump), str(dump_ends)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr
    tiles = json.loads(p.stdout)
    assert len(tiles) == len(want) == 18
    for tile, (name, way, trips, km) in zip(tiles, want):
        assert trips == tile["trips"], (name, way)
        assert km == pytest.approx(tile["km"], abs=1e-9), (name, way)
    for i, tr in trucks.items():
        if tr is not None:
            assert (tr["on"], tr["of"]) == (tiles[i]["on"], tiles[i]["due"]), want[i][:2]


def test_views_spaghetti_numbers_labels_and_sentences_equal_the_bundle_numbers():
    for name in SHIPPED:
        shipped = json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))
        before = json.dumps(shipped["views"], sort_keys=True)
        doc = _reassemble(shipped)
        n, vn = doc["numbers"], doc["views"]["numbers"]
        assert vn["spaghetti.trips_cur"]["value"] == n["trips_cur"]["value"], name
        assert vn["spaghetti.trips_new"]["value"] == n["trips_new"]["value"], name
        assert vn["spaghetti.km_cur"]["text"] == n["km_today"]["text"], name
        assert vn["spaghetti.km_new"]["text"] == n["km_new_today"]["text"], name
        assert vn["spaghetti.km_delta"]["text"] == n["km_change_today"]["text"], name
        assert vn["spaghetti.km_delta"]["value"] == pytest.approx(n["km_change_today"]["value"]), name
        labels = [l["text"] for l in doc["views"]["views"]["spaghetti"]["labels"]]
        assert "crew walked %s km" % n["km_today"]["text"] in labels, (name, labels)
        assert "%s trips" % n["trips_cur"]["text"] in labels, (name, labels)
        sents = {s["id"]: s for s in doc["views"]["sentences"]}
        assert sents["trips"]["slots"] == {"cur": n["trips_cur"]["value"], "new": n["trips_new"]["value"]}, name
        assert sents["trips"]["text"] == "trips today: %s vs %s" % (n["trips_cur"]["text"], n["trips_new"]["text"]), name
        assert sents["km"]["text"] == "−%s km" % n["km_today"]["text"], (name, sents["km"])
        # the shown day is one day: no number draws a range whose two ends read the same ("11.0 to 11.0 km over 10 days")
        for key, ent in vn.items():
            rt = ent.get("range_text")
            assert not (rt and rt != "one day only" and abs(ent["hi"] - ent["lo"]) < 1e-9), (name, key, rt)
        for view in doc["views"]["views"].values():
            for lab in view.get("labels") or []:
                assert not (" to " in str(lab.get("range_text")) and " over 1" in str(lab.get("range_text")) and
                            lab["range_text"].split(" to ")[0].strip(" (") == lab["range_text"].split(" to ")[1].split(" ")[0]), (name, lab)
        # assembling works on a copy: the views the caller passed stay as they were
        assert json.dumps(shipped["views"], sort_keys=True) == before, name


def test_refresh_end_of_day_counts_the_tours_started_by_the_end_and_the_path_up_to_it():
    from opsr.lab import views as V
    path = [[0.0, 0, 0], [10.0, 1000, 0], [20.0, 1000, 2000]]
    cur = {"picks": [_tour(0, 12, [[0.0, 0, 0], [10.0, 1000, 0], [12.0, 1000, 2000]]), _tour(5, 30, path),
                     _tour(16, 40, path)]}
    new = {"picks": [_tour(0, 12, [[0.0, 0, 0], [12.0, 500, 0]])]}

    def entry(v, unit, text, rt="one day only"):
        return {"value": v, "unit": unit, "text": text, "lo": v, "hi": v, "n_days": 4, "range_text": rt}

    model = {"end_min": 15.0, "numbers": {
        "spaghetti.km_cur": entry(9.0, "km", "9.0", " (9.0 to 9.0 km over 4 days)"),
        "spaghetti.km_new": entry(1.0, "km", "1.0"),
        "spaghetti.km_delta": entry(-8.0, "km", "-8.0"),
        "spaghetti.trips_cur": entry(3.0, "trips", "3"),
        "spaghetti.trips_new": entry(1.0, "trips", "1")},
        "views": {"spaghetti": {"labels": [{"text": "crew walked 9.0 km", "slot": "scene", "range_text": "x"},
                                           {"text": "3 trips", "slot": "panel", "range_text": "x"}]}},
        "sentences": [{"id": "km", "slots": {"km": 9.0}, "text": "t"},
                      {"id": "trips", "slots": {"cur": 3, "new": 1}, "text": "t"}]}
    V.refresh_end_of_day(model, cur, new)
    n = model["numbers"]
    assert n["spaghetti.trips_cur"]["value"] == 2 and n["spaghetti.trips_new"]["value"] == 1
    assert n["spaghetti.km_cur"]["value"] == pytest.approx(3.0 + 1.0)   # the whole first tour, 1 km of the second
    assert n["spaghetti.km_cur"]["range_text"] == "one day only" and n["spaghetti.km_cur"]["n_days"] == 1  # no "4.0 to 4.0 over 4 days"
    assert n["spaghetti.km_new"]["value"] == pytest.approx(0.5)
    # the change is the two shown figures subtracted: 0.5 -> 0.5 (half away from zero), 4.0 -> 4.0
    assert n["spaghetti.km_delta"]["value"] == pytest.approx(-3.5)
    assert model["views"]["spaghetti"]["labels"][1]["text"] == "2 trips"
    assert model["views"]["spaghetti"]["labels"][0]["text"] == "crew walked 4.0 km"
    assert {s["id"]: s["slots"] for s in model["sentences"]}["trips"] == {"cur": 2, "new": 1}
    # no tours, nothing to count: the model is left as it was
    same = {"end_min": 15.0, "numbers": {"spaghetti.km_cur": entry(9.0, "km", "9.0")}}
    V.refresh_end_of_day(same, {}, None)
    assert same["numbers"]["spaghetti.km_cur"]["value"] == 9.0


SKIP = r"""
const fs=require('fs');
global.window=global; global.document={createElement(){return {getContext(){return null}}}};
eval(fs.readFileSync(process.argv[1],'utf8').replace('function drawSide(','OpsStory.__t = {buildRT: buildRT, sideCounters: sideCounters, quantize: quantize, stepClock: stepClock};\nfunction drawSide('));
const T=global.OpsStory.__t;
const jobs=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const speeds=[60,300,900,1800];
console.log(JSON.stringify(jobs.map(j=>{
  const rt=T.buildRT(j.payload); rt.dayEnd=j.end;
  return {tiles: speeds.map(sp=>{const s=T.sideCounters(rt,j.end,sp,false);
            const q=T.sideCounters(rt,j.end,sp,true);
            return {sp:sp,trips:s.trips,km:s.km,on:s.on,due:s.due,left:s.left,still:[q.trips,q.km,q.on,q.left],
                    clock:T.stepClock(j.end,sp)};}),
          mid: speeds.map(sp=>{ const t=j.end*0.4137; const s=T.sideCounters(rt,t,sp,false);
            return {sp:sp,tq:s.tq,t:t,clock:T.stepClock(t,sp),quant:T.quantize(t,sp,false)}; })};
})));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_skip_to_end_tiles_are_the_bundle_numbers_at_every_speed(tmp_path):
    jobs, want = [], []
    for name in SHIPPED:
        shipped = json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))
        doc = _reassemble(shipped)
        n = doc["numbers"]
        for way, tkey, kkey in (("current", "trips_cur", "km_today"), ("new", "trips_new", "km_new_today")):
            jobs.append({"payload": doc["runs"][way], "end": float(doc["views"]["end_min"])})
            want.append((name, way, n[tkey]["value"], n[kkey]["text"]))
    dump = tmp_path / "jobs.json"
    dump.write_text(json.dumps(jobs), encoding="utf-8")
    p = subprocess.run([NODE, "-e", SKIP, str(STORY_FLOOR), str(dump)],
                       capture_output=True, text=True, encoding="utf-8", timeout=240)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert len(out) == len(want) == 18
    for res, (name, way, trips, km_text) in zip(out, want):
        base = res["tiles"][0]
        for tile in res["tiles"]:
            # the same values at x60, x300, x900 and x1800, equal to the bundle, and to a paused (still) stage
            assert tile["trips"] == trips, (name, way, tile["sp"], tile)
            assert F.fmt_number(tile["km"], "km") == km_text, (name, way, tile["sp"], tile)
            assert (tile["trips"], tile["km"], tile["on"], tile["left"]) == (
                base["trips"], base["km"], base["on"], base["left"]), (name, way, tile["sp"])
            assert tuple(tile["still"]) == (tile["trips"], tile["km"], tile["on"], tile["left"]), (name, way)
            # the clock at the end of the day is the exact end at every speed, not a step below it
            assert tile["clock"] == pytest.approx(base["clock"]), (name, way, tile["sp"])
        # while playing, the counters and the stage clock read the exact time too (the bars floor the same time)
        for m in res["mid"]:
            assert m["tq"] == pytest.approx(m["t"]) and m["clock"] == pytest.approx(m["t"]), (name, way, m)
            assert m["quant"] == pytest.approx(m["t"]), (name, way, m)


LABEL = r"""
const fs=require('fs');
global.window=global; global.document={createElement(){return {getContext(){return null}}}};
eval(fs.readFileSync(process.argv[1],'utf8').replace('function drawSide(','OpsStory.__t = {text: text, worldTransform: worldTransform, makeFrame: makeFrame};\nfunction drawSide('));
const T=global.OpsStory.__t;
const ctx={save(){},restore(){},measureText(s){return {width:s.length*7}},fillRect(){},fillText(){}};
const sp={view:'spaghetti',texts:[],textScale:1}, other={view:'daybars',texts:[],textScale:1};
T.text(sp,ctx,'Kai 68.6 km',10,10,'evidence'); T.text(sp,ctx,'Mary Ann 1,068.6 km',10,40,'evidence');
T.text(sp,ctx,'150 trips',10,70,'tag'); T.text(sp,ctx,'BREAK',10,90,'tag');
T.text(other,ctx,'walking 4.0 h',10,10,'evidence');
const layout={slots:[[0,0,0,1,4],[0,0,0,10,36]],cross_y:[2,40.4],depth:40.4};
const frame=T.makeFrame(1280,0,false,722), wt=T.worldTransform(layout,frame,0);
console.log(JSON.stringify({labels:sp.texts.map(b=>[b.s,b.avoid]),other:other.texts.map(b=>b.s),
  topY:wt.toScreen(5,40.4)[1], ymax:wt.ymax}));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_spaghetti_end_label_names_the_crew_and_the_frame_holds_the_top_cross_aisle(tmp_path):
    p = subprocess.run([NODE, "-e", LABEL, str(STORY_FLOOR)], capture_output=True, text=True, encoding="utf-8",
                       timeout=60)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    # one picker's name never labels the crew's km; the trips tag stays clear of the counts plate
    assert out["labels"] == [["crew walked 68.6 km", False], ["crew walked 1,068.6 km", False],
                             ["150 trips", True], ["BREAK", False]]
    assert out["other"] == ["walking 4.0 h"]
    # a picker on the top cross-aisle is on the stage (screen y >= 0), not above its top edge
    assert out["topY"] >= 0 and out["ymax"] >= 40.4


def test_funnel_card_counts_only_muse_ideas():
    """'{n_verified} of {n_ideas} ideas passed every test' never counts the textbook rule as one of Muse's ideas."""
    for sid in SHIPPED:
        d = json.loads((STORIES / (sid + ".json")).read_text(encoding="utf-8"))
        b = _reassemble(d)
        n = b["numbers"]
        if "n_verified" not in n:
            continue
        assert n["n_verified"]["value"] <= n["n_ideas"]["value"], sid
        assert n["n_verified"]["value"] == len((b.get("improve") or {}).get("verified") or []), sid
