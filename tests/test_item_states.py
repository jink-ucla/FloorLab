"""VIZ1: where every picked item is, from payload events only.

Runs the real renderer file under node (no canvas) on two shipped stories,
both ways, at 40 times each. Every pick line has exactly one state; the states
only move forward in the order of life; each boundary is a payload time; the
orders whose lines are all on a truck equal the On the truck tile; the lines
left behind equal the Left behind tile.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
STORY_FLOOR = ROOT / "opsr" / "replay" / "assets" / "story_floor.js"
STORIES = ROOT / "results" / "v4" / "stories"
ORDER = ["shelf", "cart", "waiting to pack", "packing", "staged", "on truck", "left behind"]
N_TIMES = 40

RUN = r"""
const fs=require('fs');
global.window=global; global.document={createElement(){return {getContext(){return null}}}};
eval(fs.readFileSync(process.argv[1],'utf8').replace('function drawSide(','OpsStory.__t = {buildRT: buildRT, sideCounters: sideCounters};\nfunction drawSide('));
const T=global.OpsStory.__t, O=global.OpsStory;
const jobs=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const out=jobs.map(j=>{
  const rt=T.buildRT(j.payload);
  const idx={}; O.ITEM_STATES.forEach((s,i)=>idx[s]=i);
  const rows=j.times.map(t=>{
    const st=O.itemStatesAt(rt,t);
    const sc=T.sideCounters(rt,t,1,true);
    return {t:t, codes:st.map(s=>idx[s]), names_ok:st.every(s=>s in idx), on:sc.on, left:sc.left};
  });
  const bounds=rt.lines.map((r,i)=>O.itemBoundaries(rt,i));
  return {rows:rows, bounds:bounds.map(b=>[b.pick,b.tourEnd,b.packStart,b.packEnd,b.staged,b.departs,b.truck,b.left]),
          anomalies:rt.itemAnomalies, nlines:rt.lines.length,
          probe: rt.lines.slice(0,200).map((r,i)=>{
            const b=O.itemBoundaries(rt,i), res=[];
            [b.pick,b.tourEnd,b.packStart,b.staged,b.departs].forEach(x=>{
              if(isFinite(x)){res.push([x, idx[O.itemStatesAt(rt,x-1e-6)[i]], idx[O.itemStatesAt(rt,x)[i]]]);}
            });
            return res;})};
});
console.log(JSON.stringify(out));
"""


def _runs():
    out = []
    for name in ("C-labour", "D-cost"):
        doc = json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))
        for way in ("current", "new"):
            run = (doc.get("runs") or {}).get(way)
            if run:
                end = float(run["end_time"])
                times = [end * k / (N_TIMES - 1) for k in range(N_TIMES)]
                out.append((name, way, run, times))
    return out


def _tour_end(run, line):
    for tour in run["picks"]:
        if tour[0] == line[1] and tour[1] - 1e-9 <= line[0] <= tour[2] + 1e-9:
            return tour[2]
    raise AssertionError("line has no tour")


def _reference(run, line, t):
    """The order of life, written out from the payload alone."""
    row = line[4]
    pk0, pk1, pa0, pa1, staged, truck, tdep, _ = run["olife"][row]
    if t < line[0]:
        return 0
    if t < _tour_end(run, line):
        return 1
    if pa0 < 0 or t < pa0:
        return 2
    if staged < 0 or t < staged:
        return 3
    if truck < 0:
        return 6
    return 5 if t >= tdep else 4


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    if NODE is None:
        pytest.skip("node is not installed")
    runs = _runs()
    dump = tmp_path_factory.mktemp("items") / "jobs.json"
    dump.write_text(json.dumps([{"payload": r[2], "times": r[3]} for r in runs]), encoding="utf-8")
    p = subprocess.run([NODE, "-e", RUN, str(STORY_FLOOR), str(dump)],
                       capture_output=True, text=True, encoding="utf-8", timeout=240)
    assert p.returncode == 0, p.stderr
    return runs, json.loads(p.stdout)


def test_exactly_one_known_state_per_line(result):
    runs, out = result
    assert len(runs) >= 4
    for (name, way, run, _), res in zip(runs, out):
        assert res["nlines"] == len(run["pick_lines"])
        for row in res["rows"]:
            assert row["names_ok"]
            assert len(row["codes"]) == len(run["pick_lines"]), (name, way)


def test_states_only_move_forward_in_the_order_of_life(result):
    runs, out = result
    for (name, way, run, _), res in zip(runs, out):
        prev = None
        for row in res["rows"]:
            if prev is not None:
                for i, (a, b) in enumerate(zip(prev, row["codes"])):
                    # staged-and-left (6) comes from staged (4's place), never back
                    ra = 4 if a == 6 else a
                    rb = 4 if b == 6 else b
                    assert rb >= ra, (name, way, i, a, b)
            prev = row["codes"]
        # first time is the start of the day: nothing is picked yet
        assert set(res["rows"][0]["codes"]) <= {0, 1}


def test_states_match_the_payload_order_of_life(result):
    runs, out = result
    for (name, way, run, _), res in zip(runs, out):
        lines = run["pick_lines"]
        for row in res["rows"]:
            for i, line in enumerate(lines):
                assert row["codes"][i] == _reference(run, line, row["t"]), (name, way, i, row["t"])


def test_each_boundary_is_a_payload_time(result):
    runs, out = result
    for (name, way, run, _), res in zip(runs, out):
        lines = run["pick_lines"]
        for i, line in enumerate(lines):
            pick, tend, pa0, pa1, staged, dep, truck, left = res["bounds"][i]
            _, _, o_pa0, o_pa1, o_staged, o_truck, o_tdep, _ = run["olife"][line[4]]
            assert pick == line[0]
            assert tend == _tour_end(run, line)
            if o_pa0 >= 0:
                assert (pa0, pa1) == (o_pa0, o_pa1), (name, way, i)
            else:
                assert pa0 is None or pa0 == float("inf") or pa0 > 1e17
            if o_staged >= 0:
                assert staged == o_staged
            if o_truck >= 0:
                assert dep == o_tdep and truck == o_truck and left is False
            else:
                assert left == (o_staged >= 0)
        # the state flips exactly at each boundary
        for i, probes in enumerate(res["probe"]):
            for x, before, at in probes:
                assert at >= before
        flips = sum(1 for probes in res["probe"] for x, b, a in probes if a > b)
        assert flips > 100, (name, way)


def test_orders_on_trucks_and_left_behind_equal_the_tiles(result):
    runs, out = result
    for (name, way, run, _), res in zip(runs, out):
        lines = run["pick_lines"]
        by_row = {}
        for i, line in enumerate(lines):
            by_row.setdefault(line[4], []).append(i)
        for row in res["rows"]:
            all_truck = sum(1 for idxs in by_row.values()
                            if all(row["codes"][i] == 5 for i in idxs))
            all_left = sum(1 for idxs in by_row.values()
                           if all(row["codes"][i] == 6 for i in idxs))
            assert all_truck == row["on"], (name, way, row["t"], all_truck, row["on"])
            assert all_left == row["left"], (name, way, row["t"], all_left, row["left"])
            # the tile counts an order from the moment it is staged with no truck
            want = sum(1 for o in run["olife"] if 0 <= o[4] <= row["t"] and o[5] < 0)
            assert row["left"] == want, (name, way, row["t"])
        # at the end of the day every box that never rode a truck is counted
        assert res["rows"][-1]["left"] == sum(
            1 for o in run["olife"] if o[4] >= 0 and o[5] < 0) > 0


def test_events_out_of_order_are_written_down_not_guessed(result):
    runs, out = result
    for (name, way, run, _), res in zip(runs, out):
        # the shipped stories hold no line with missing or misordered events
        assert res["anomalies"] == [], (name, way, res["anomalies"][:3])


FOLLOW = r"""
const fs=require('fs');
global.window=global; global.document={createElement(){return {getContext(){return null}}}};
eval(fs.readFileSync(process.argv[1],'utf8').replace('function drawSide(','OpsStory.__t = {buildRT: buildRT, sideCounters: sideCounters, quantize: quantize};\nfunction drawSide('));
const T=global.OpsStory.__t, O=global.OpsStory;
const jobs=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const out=jobs.map(j=>{
  const rt=T.buildRT(j.payload), idx={}; O.ITEM_STATES.forEach((s,i)=>idx[s]=i);
  const def=O.defaultFollowRow(rt);
  const split=rt.boxList.filter(b=>new Set(b.lines.map(l=>l.tour)).size>1).slice(0,12).map(b=>b.row);
  const rows=[def].concat(split).map(row=>{
    const box=rt.boxByRow[row];
    const lo=box.lines[0].t-0.5, hi=box.tEnd+1;
    const samples=[];
    for(let k=0;k<30;k++){
      const t=lo+(hi-lo)*k/29;
      const st=O.itemStatesAt(rt,t);
      const lines=box.lines.map(l=>({state:idx[st[l.i]], who:l.wi, tote:l.tote}));
      samples.push({t:t, text:O.followLine(rt,row,t).text, lines:lines, tEnd:box.tEnd,
                    tours:new Set(box.lines.map(l=>l.tour)).size, n:box.lines.length});
    }
    return {row:row, samples:samples};
  });
  const words=[];
  rt.boxList.slice(0,60).forEach(b=>{[b.tStage+0.2,b.tTruck+0.2,b.tPack+0.1,1e9].forEach(t=>{ if(isFinite(t)) words.push(O.followLine(rt,b.row,t).text); });});
  const tile=[];
  [60,300,900,1800].forEach(sp=>{ for(let k=0;k<25;k++){ const t=rt.endMin*k/24;
    const c=O.itemCountsAt(rt,T.quantize(t,sp,false)), s=T.sideCounters(rt,t,sp,false);
    tile.push([sp,t,c.boxes.left,s.left]); }});
  return {rows:rows, words:words, tile:tile, truckNames:rt.trucks.map(x=>x.carrier||x.id)};
});
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def follow_result(tmp_path_factory):
    if NODE is None:
        pytest.skip("node is not installed")
    jobs = []
    for name in ("D-cost", "C-labour", "A", "B"):
        doc = json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))
        for way in ("current", "new"):
            run = (doc.get("runs") or {}).get(way)
            if run:
                jobs.append({"name": name, "way": way, "payload": run})
    dump = tmp_path_factory.mktemp("follow") / "jobs.json"
    dump.write_text(json.dumps([{"payload": j["payload"]} for j in jobs]), encoding="utf-8")
    p = subprocess.run([NODE, "-e", FOLLOW, str(STORY_FLOOR), str(dump)],
                       capture_output=True, text=True, encoding="utf-8", timeout=240)
    assert p.returncode == 0, p.stderr
    return jobs, json.loads(p.stdout)


def test_follow_line_counts_each_item_where_it_is_when_an_order_is_split(follow_result):
    """D-cost's default order is picked by two pickers: the line counts items per cart, not per order."""
    import re
    jobs, out = follow_result
    seen_split = 0
    for job, res in zip(jobs, out):
        for row in res["rows"]:
            for s in row["samples"]:
                lines = s["lines"]
                n_shelf = sum(1 for l in lines if l["state"] == 0)
                n_cart = sum(1 for l in lines if l["state"] == 1)
                n_wait = sum(1 for l in lines if l["state"] == 2)
                text = s["text"]
                if s["t"] >= s["tEnd"] or s["tours"] < 2 or n_shelf == s["n"]:
                    continue
                seen_split += 1
                m = re.search(r"(\d+) of (\d+) items picked", text)
                assert m, (job["name"], job["way"], text)
                assert int(m.group(1)) == s["n"] - n_shelf and int(m.group(2)) == s["n"], (text, n_shelf)
                in_carts = sum(int(x) for x in re.findall(r"(\d+) in \S+'s cart", text))
                waiting = sum(int(x) for x in re.findall(r"(\d+) waiting at PACK", text))
                assert in_carts == n_cart and waiting == n_wait, (job["name"], job["way"], text, n_cart, n_wait)
    assert seen_split > 50


def test_no_truck_truck_and_no_one_boxes(follow_result):
    jobs, out = follow_result
    names = set()
    for job, res in zip(jobs, out):
        names.update(res["truckNames"])
        for text in res["words"]:
            assert "Truck truck" not in text and "truck truck" not in text, text
            assert " 1 boxes" not in text and " 1 items" not in text, text
    assert "Truck" in names  # story A's carrier is called "Truck"
    a_words = [t for job, res in zip(jobs, out) if job["name"] == "A" for t in res["words"]]
    assert any("the truck lane" in t or "on the truck" in t for t in a_words)


def test_legend_left_behind_equals_the_tile_at_the_same_time(follow_result):
    jobs, out = follow_result
    n = 0
    for job, res in zip(jobs, out):
        for speed, t, legend, tile in res["tile"]:
            assert legend == tile, (job["name"], job["way"], speed, t, legend, tile)
            n += 1
    assert n >= 400


HELD = r"""
const fs=require('fs');
global.window=global; global.document={createElement(){return {getContext(){return null}}}};
eval(fs.readFileSync(process.argv[1],'utf8').replace('function drawSide(','OpsStory.__t = {buildRT: buildRT, sideCounters: sideCounters, quantizeRT: quantizeRT};\nfunction drawSide('));
const T=global.OpsStory.__t, O=global.OpsStory;
const jobs=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const out=jobs.map(j=>{
  const rt=T.buildRT(j.payload); rt.dayEnd=j.end;
  const rows=[];
  for(let k=0;k<=24;k++){ const t=j.end*k/24, sp=[60,300,900,1800][(k+3)%4];
    const tq=T.quantizeRT(rt,t,sp,false);
    const c=O.itemCountsAt(rt,tq), s=T.sideCounters(rt,t,sp,false);
    rows.push({t:t, sp:sp, tq:tq, left:c.boxes.left, held:c.boxes.held, staged:c.boxes.staged, itemsLeft:c.items[6],
      tile:s.left, follow:rt.boxList.filter(b=>b.left&&isFinite(b.tStage)&&t>=b.tStage).slice(0,3).map(b=>O.followLine(rt,b.row,t).text)}); }
  return {rows:rows, nLeft:rt.boxList.filter(b=>b.left&&b.tStage<=j.end).length,
          leftItems:rt.lines.filter(l=>l.left&&l.tStage<=j.end).length};
});
console.log(JSON.stringify(out));
"""


def test_a_box_with_no_truck_waits_staged_and_is_left_behind_only_at_the_end_of_the_day(tmp_path):
    """UI1 MUST 4c: the Left behind count, the legend and the tile stay 0 all day; at the end of the day
    they all show the same boxes; a paused stage at the end shows the end state at every speed."""
    if NODE is None:
        pytest.skip("node is not installed")
    jobs = []
    for name in ("C-labour", "D-cost"):
        doc = json.loads((STORIES / ("%s.json" % name)).read_text(encoding="utf-8"))
        for way in ("current", "new"):
            run = (doc.get("runs") or {}).get(way)
            if run:
                jobs.append({"name": name, "way": way, "payload": run, "end": float(doc["views"]["end_min"])})
    dump = tmp_path / "jobs.json"
    dump.write_text(json.dumps([{"payload": j["payload"], "end": j["end"]} for j in jobs]), encoding="utf-8")
    p = subprocess.run([NODE, "-e", HELD, str(STORY_FLOOR), str(dump)],
                       capture_output=True, text=True, encoding="utf-8", timeout=240)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    held_seen = 0
    for job, res in zip(jobs, out):
        assert res["nLeft"] > 0, (job["name"], job["way"])
        for row in res["rows"][:-1]:
            assert row["left"] == 0 and row["tile"] == 0 and row["itemsLeft"] == 0, (job["name"], job["way"], row)
            for text in row["follow"]:
                assert "left behind: boxed" not in text and "no truck" in text, text
            held_seen += 1 if row["held"] else 0
        last = res["rows"][-1]
        # the end of the day: exact (never floored to an earlier step), and every count agrees
        assert last["tq"] == last["t"] == job["end"] and last["sp"] == 1800
        assert last["left"] == last["tile"] == res["nLeft"], (job["name"], job["way"], last)
        assert last["itemsLeft"] == res["leftItems"] and last["held"] == 0
    assert held_seen > 10
