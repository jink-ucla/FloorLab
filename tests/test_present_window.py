"""AUD3: Present plays the shown day in payload minutes; every card equals the side column at its moment."""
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
PRESENT = ROOT / "opsr" / "studio" / "static" / "owner" / "present.js"
TRACK = ROOT / "opsr" / "studio" / "static" / "owner" / "tracks" / "story.json"
STORIES = ROOT / "results" / "v4" / "stories"
SHIPPED = ("A", "A-walking", "B", "B-crew", "C", "C-labour", "C-turnaround", "D", "D-cost")
WHOLE_DAY = ("spaghetti", "shelves", "ranges", "daybars")

HARNESS = r"""
const fs=require('fs');
global.window=global;
global.document={readyState:'complete',addEventListener(){},getElementById(){return null},
  createElement(){return {getContext(){return null}}},body:{classList:{add(){},remove(){}}}};
global.location={hash:''};
global.addEventListener=function(){};
eval(fs.readFileSync(process.argv[1],'utf8').replace('function drawSide(','OpsStory.__t = {buildRT: buildRT, sideCounters: sideCounters};\nfunction drawSide('));
eval(fs.readFileSync(process.argv[2],'utf8').replace('var FloorPresent = {',
  'global.__P = {S: S, resolveTrack: resolveTrack, simMinFor: simMinFor, beatAt: beatAt, trackBeat: trackBeat};\nvar FloorPresent = {'));
const P=global.__P, T=global.OpsStory.__t;
const track=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));
const docs=JSON.parse(fs.readFileSync(process.argv[4],'utf8'));
const out=docs.map(path=>{
  const doc=JSON.parse(fs.readFileSync(path,'utf8'));
  P.S.bundle=doc; P.S.track=track; P.S.resolved=P.resolveTrack(track,doc);
  const end=doc.views.end_min;
  const cur=T.buildRT(doc.runs.current); cur.dayEnd=end;
  const hasNew=doc.runs.new&&Object.keys(doc.runs.new).length>0;
  const nw=hasNew?T.buildRT(doc.runs.new):null; if(nw) nw.dayEnd=end;
  const side=(rt,t,sp)=>{ if(!rt) return null; const s=T.sideCounters(rt,t,sp,true);
    return {km:s.km,trips:s.trips,left:s.left,on:s.on,due:s.due}; };
  const R=P.S.resolved, items=R.items;
  const cards=items.filter(i=>i.kind==='card').map(c=>{
    const tau=(c.t0+c.t1)/2, beat=P.beatAt(R,tau), spec=P.trackBeat(beat.beat);
    const rate=Number(spec.stage&&spec.stage.rate)||1800;
    const sim=P.simMinFor(spec,beat,tau);
    return {id:c.id,beat:beat.beat,value:c.value,caption:c.caption,range:c.range,sim:sim,
      cur:side(cur,sim,rate),new:side(nw,sim,rate)};
  });
  const beats=items.filter(i=>i.kind==='beat').map(b=>{
    const spec=P.trackBeat(b.beat);
    if(!spec||!spec.stage) return {id:b.id,stage:false};
    return {id:b.id,stage:true,from:P.simMinFor(spec,b,b.t0+0.01),to:P.simMinFor(spec,b,b.t1-0.01),
      rate:Number(spec.stage.rate)||0};
  });
  return {cards:cards,beats:beats,end:end,tiles:{cur:side(cur,end,1800),new:side(nw,end,1800)},
    start:{cur:side(cur,0,1800)}};
});
console.log(JSON.stringify(out));
"""


def _reassemble(d):
    """Assemble the story again from the pieces the shipped file stores (the file itself may be older)."""
    g = d.get("goal") or {}
    return sb.assemble(d["config"], d["calibration_result"], d["runs"]["current"], d["runs"]["new"], d["views"],
                       improve=d["improve"], intake=d["intake"], story_id=d["story_id"], title=d["title"],
                       site=d["site"], disclosure=d["disclosure"], stage=d["stage"],
                       goal=g.get("id"), levers=[l["id"] for l in g.get("levers", [])] or None,
                       why=g.get("why"), source=g.get("source"))


def _km(v):
    return F.fmt_number(v, "km")


@pytest.fixture(scope="module")
def played(tmp_path_factory):
    if NODE is None:
        pytest.skip("node is not installed")
    scratch = tmp_path_factory.mktemp("present_window")
    paths, docs = [], {}
    for name in SHIPPED:
        shipped = json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))
        doc = _reassemble(shipped)
        p = scratch / ("%s.json" % name)
        p.write_text(json.dumps(doc), encoding="utf-8")
        paths.append(str(p))
        docs[name] = doc
    dump = scratch / "paths.json"
    dump.write_text(json.dumps(paths), encoding="utf-8")
    p = subprocess.run([NODE, "-e", HARNESS, str(STORY_FLOOR), str(PRESENT), str(TRACK), str(dump)],
                       capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert len(out) == len(SHIPPED)
    return {name: (docs[name], res) for name, res in zip(SHIPPED, out)}


def test_the_day_beats_play_the_shown_day_in_payload_minutes(played):
    for name, (doc, res) in played.items():
        end = float(doc["views"]["end_min"])
        beats = {b["id"]: b for b in res["beats"]}
        for bid in ("day", "day_new"):
            if bid not in beats:
                continue
            b = beats[bid]
            # payload minutes: the shift starts at 0 and the day ends at the views' end_min, never at clock minutes
            assert 0 <= b["from"] < 0.2 * end, (name, bid, b)
            assert b["to"] == pytest.approx(end, abs=1e-6), (name, bid, b)
        assert "day" in beats, name
        for bid in WHOLE_DAY:
            if bid in beats:
                assert beats[bid]["from"] == pytest.approx(end, abs=1e-9), (name, bid)
                assert beats[bid]["to"] == pytest.approx(end, abs=1e-9), (name, bid)
        if "intake" in beats:
            assert beats["intake"]["from"] == pytest.approx(0.0, abs=1e-9), name
        f = beats["follow"]
        assert 0 <= f["from"] < f["to"] <= end + 1e-6, (name, f)


def test_every_present_card_equals_the_side_column_at_its_moment(played):
    seen = set()
    for name, (doc, res) in played.items():
        n = doc["numbers"]
        end = float(doc["views"]["end_min"])
        for c in res["cards"]:
            cid, cur, new = c["id"], c["cur"], c["new"]
            seen.add(cid)
            if c["beat"] in ("day", "day_new") or c["beat"] in WHOLE_DAY:
                assert c["sim"] == pytest.approx(end, abs=1e-9), (name, cid, c["sim"])
            if cid == "c_day_km":
                assert c["value"] == _km(cur["km"]) + " km", (name, c["value"], cur)
                assert c["value"] == n["km_today"]["text"] + " km", name
            elif cid == "c_day_left":
                assert c["value"] == str(cur["left"]), (name, c["value"], cur)
            elif cid == "c_daynew_km":
                shown = F.round_half_away(cur["km"], 1) - F.round_half_away(new["km"], 1)
                assert c["value"] == "-" + _km(round(shown, 1)) + " km", (name, c["value"], cur, new)
            elif cid == "c_daynew_left":
                assert c["value"] == str(new["left"]), (name, c["value"], new)
                assert c["caption"] == "left behind, was %d" % cur["left"], (name, c["caption"])
            elif cid == "c_daybars":
                # the card says what the daybars view says on the same frame: walking hours per picker
                vn = doc["views"]["numbers"]
                assert c["value"] == vn["daybars.walk_h_new"]["text"] + " h", (name, c["value"])
                assert c["range"] == "was " + vn["daybars.walk_h_cur"]["text"] + " h", (name, c["range"])
                assert c["caption"] == "walking per picker", (name, c["caption"])
            elif cid == "c_spag":
                assert c["value"] == str(new["trips"]), (name, c["value"], new)
                assert c["range"] == "was %d" % cur["trips"], (name, c["range"], cur)
    # the cards worth checking came up on the shipped stories
    assert {"c_day_km", "c_daynew_km", "c_spag", "c_daybars"} <= seen


def test_the_side_column_at_the_end_of_the_day_is_the_bundle(played):
    for name, (doc, res) in played.items():
        n = doc["numbers"]
        cur, new = res["tiles"]["cur"], res["tiles"]["new"]
        assert cur["trips"] == n["trips_cur"]["value"], name
        assert _km(cur["km"]) == n["km_today"]["text"], name
        assert new is not None
        assert new["trips"] == n["trips_new"]["value"], name
        assert _km(new["km"]) == n["km_new_today"]["text"], name
        # nothing has been walked at the start of the day
        assert res["start"]["cur"]["km"] == 0 and res["start"]["cur"]["left"] == 0, name
        # the km saved is the two km as shown
        saved = round(F.round_half_away(cur["km"], 1) - F.round_half_away(new["km"], 1), 1)
        assert float(n["km_saved_today"]["text"].replace("−", "-")) == pytest.approx(saved), name


def test_the_red_pile_plates_do_not_use_the_left_behind_tiles_words():
    src = (ROOT / "opsr" / "replay" / "assets" / "story_scenes.js").read_text(encoding="utf-8")
    assert '"missed this truck"' in src
    assert 'fmtInt(n) + " left behind"' not in src
