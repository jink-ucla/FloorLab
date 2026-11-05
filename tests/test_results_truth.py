"""BND2: the results screens show true, labelled numbers that follow the goal."""

import copy

import pytest

from opsr.lab import story_bundle as sb
from opsr.studio.story_schema import validate_story
from tests.test_goal_bundle import _doc, _improve, _rows
from tests.test_story_bundle import _cal, _cfg_b, _improve12

CUR = {"orders": [], "picks": [], "workers": []}


def _cal_numbers():
    """Story C's check: the model and the owner's four numbers."""
    cal = _cal()
    cal["numbers"] = [
        {"id": "capacity", "metric": "orders_per_day", "owner": 110, "kind": "rough",
         "model": 109.0, "tol": 27.0, "binding": True, "passed": True},
        {"id": "misses_per_week", "owner": 0, "kind": "rough", "model": 0.0,
         "tol": 2.0, "binding": False, "passed": True},
        {"id": "overtime_h_per_week", "owner": 0, "kind": "rough", "model": 0.0,
         "tol": 2.0, "binding": False, "passed": True},
        {"id": "finish_time", "owner": "14:00", "kind": "rough", "model": "13:42",
         "tol": 30.0, "binding": False, "passed": True},
    ]
    return cal


def _line_text(doc, line):
    """What owner.js prints for a Model check line that has an owner key."""
    nums = doc["numbers"]
    return "Model: %s · You: about %s — %s" % (
        nums[line["model"]]["text"], nums[line["owner"]]["text"],
        line["label"]["en"])


def _current(cal=None, improve=None, sid="A"):
    return sb.assemble(_cfg_b(), cal or _cal(), CUR, None, {}, improve=improve,
                       stage="current", story_id=sid, title={"en": "T"},
                       site={"owner_name": "Sam", "wage_per_h": 22},
                       disclosure={"en": "d"})


# ---- 1. Model check lines compare the numbers the check compared

def test_model_check_lines_follow_calibration_numbers():
    doc = _current(_cal_numbers())
    assert validate_story(doc) == []
    texts = {ln["id"]: _line_text(doc, ln) for ln in doc["calibration"]["lines"]}
    assert texts["capacity"] == "Model: 109 · You: about 110 — Orders a day"
    assert texts["misses"] == "Model: 0 a week · You: about 0 a week — Missed orders"
    assert texts["overtime_h_per_week"] == "Model: 0.0 h a week · You: about 0.0 h a week — Overtime"
    assert texts["finish_time"] == "Model: 1:42 pm · You: about 2 pm — Finish time"
    for ln in doc["calibration"]["lines"]:
        assert ln["owner"] and ln["model"]
        assert ln["model"] in doc["numbers"] and ln["owner"] in doc["numbers"]
        assert doc["numbers"][ln["owner"]]["source"] == "owner"
    assert doc["numbers"]["cutoff_clock"]["text"] not in texts.values()


def test_numbers_not_given_get_no_line():
    cal = _cal_numbers()
    cal["numbers"] = [n for n in cal["numbers"] if n["id"] in ("capacity", "finish_time")]
    cal["numbers"].append({"id": "overtime_h_per_week", "owner": None, "model": 0.4,
                           "binding": False, "passed": True})
    doc = _current(cal)
    assert [ln["id"] for ln in doc["calibration"]["lines"]] == ["capacity", "finish_time"]


def test_no_given_numbers_means_no_lines():
    cal = _cal()
    cal["numbers"] = []
    cal["level"] = "not_checked"
    section = sb._calibration_section(cal, {})
    assert section["lines"] == []
    doc = _current(cal)
    assert doc["calibration"]["lines"] == []
    # no numbers given is a valid bundle: the schema allows 0..5 lines
    assert validate_story(doc) == []


# ---- 2. Muse is not described as having failed before it was asked

def test_current_bundle_says_muse_not_asked_yet():
    doc = _current()
    f = doc["funnel"]
    assert f["asked"] is False and f["ideas"] == []
    assert f["header"]["en"] == ("Muse has not been asked yet: pick a goal below "
                                 "and press Ask Muse for improvements.")
    assert "no usable ideas" not in f["header"]["en"]
    assert validate_story(doc) == []
    blocked = _current(improve={"status": "blocked", "gate": "failed",
                                "why": {"en": "Calibration gate is failed."},
                                "rounds": [], "options": []})
    assert blocked["funnel"]["asked"] is False
    assert "Muse was not asked" in blocked["funnel"]["header"]["en"]


def test_asked_with_ideas_keeps_the_tested_header():
    doc = _doc(_improve(_rows({"walking_km": 8.3})), "walking", sid="A-walking")
    assert doc["funnel"]["asked"] is True and doc["funnel"]["muse_offline"] is False
    assert doc["funnel"]["header"]["en"] == "12 ideas were tested."


def test_cache_mode_with_no_ideas_says_muse_is_not_connected(monkeypatch):
    imp = _improve12()
    imp["rounds"] = [{"round": i, "ideas": []} for i in (1, 2, 3)]
    imp.update({"options": [], "recommendation": None, "verified": [],
                "muse": {"calls": 3, "usd": 0.0, "cache_hits": 0, "mode": "cache",
                         "note": "Muse failed"}})
    f = sb._funnel_of(imp, "current", {})
    assert f["asked"] is True and f["muse_offline"] is True
    assert f["header"]["en"].startswith("Muse is off in this studio")
    # the owner reads plain words; how to switch Muse on is a separate line for whoever runs FloorLab
    assert "FLOORLAB_MUSE=mock" in f["env_note"]["en"] and "MODEL_API_KEY" in f["env_note"]["en"]
    assert "MODEL_API_KEY" not in f["header"]["en"]
    imp["muse"]["mode"] = "mock"
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    assert sb._funnel_of(imp, "current", {})["muse_offline"] is False


def test_real_no_key_build_reads_as_not_connected(monkeypatch):
    """improve writes mode 'mock' when the UI passes none; with no key it is still offline."""
    monkeypatch.delenv("FLOORLAB_MUSE", raising=False)
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    imp = _improve12()
    imp["rounds"] = [{"round": i, "ideas": []} for i in (1, 2, 3)]
    imp.update({"options": [], "recommendation": None, "verified": [],
                "muse": {"calls": 3, "usd": 0.0, "cache_hits": 0, "mode": "mock",
                         "note": "Muse failed"}})
    f = sb._funnel_of(imp, "current", {})
    assert f["muse_offline"] is True
    assert f["header"]["en"].startswith("Muse is off in this studio")


def test_order_count_and_item_count_use_fmt(monkeypatch):
    score = {"walking_km": 1.9, "walking_share": 0.23, "n_orders_due": 1234,
             "n_pickers": 3, "late_orders": 0}
    monkeypatch.setattr(sb, "_score_of", lambda payload: dict(score) if payload else {})
    payload = {"orders": [[i] for i in range(1500)], "picks": [], "workers": []}
    doc = sb.assemble(_cfg_b(), _cal(), payload, None, {}, improve=None, stage="current",
                      story_id="A", title={"en": "T"}, site={"owner_name": "Sam"},
                      disclosure={"en": "d"})
    assert doc["numbers"]["n_orders_shown"]["text"] == "1,500"
    assert "(a normal day, 1,500 orders)" in doc["diagnosis"]["en"]
    line = sb._start_line("Saturday: move 3823 items (about 4 hours)",
                          {"move": "4", "total": "5"})
    assert "3,823 items" in line and "3823" not in line


# ---- 3. every figure says its basis

def test_diagnosis_and_goal_block_name_their_basis(monkeypatch):
    score = {"walking_km": 1.9, "walking_share": 0.23, "n_orders_due": 66,
             "n_pickers": 3, "late_orders": 0}
    monkeypatch.setattr(sb, "_score_of", lambda payload: dict(score) if payload else {})
    cur = {"orders": [[i] for i in range(66)], "picks": [], "workers": []}
    doc = sb.assemble(_cfg_b(), _cal(), cur, None, {}, stage="current",
                      story_id="A", title={"en": "T"}, site={"owner_name": "Sam"},
                      disclosure={"en": "d"})
    text = doc["diagnosis"]["en"]
    assert text.startswith("On the day shown (a normal day, 66 orders)")
    assert "1.9 km" in text and "23%" in text
    walk = _doc(_improve(_rows({"walking_km": 8.3})), "walking", sid="A-walking")
    assert walk["goal_summary"]["basis"] == "Before and after are medians of the 20 test days."
    assert walk["goal_summary"]["claim"].startswith("Walked a day: 30.0 -> 8.3 km")


# ---- 4. one total for the one-off work, parts that add up

def test_one_off_parts_add_up_to_the_total():
    rows = _rows({"walking_km": 8.3})
    imp = _improve(rows)
    imp["rounds"][0]["ideas"][0]["one_off"] = {"items_moved": 207, "changed_rules": 5}
    imp["rounds"][0]["ideas"][0]["verify"]["money"]["one_off_hours"] = 25.35
    doc = _doc(imp, "everything")
    opt = doc["options"][0]
    n = opt["numbers"]
    assert n["one_off_h"]["text"] == "25.4"
    assert n["one_off_move_h"]["text"] == "10.4"
    assert n["one_off_learn_h"]["text"] == "15.0"
    assert n["one_off_items"]["text"] == "207"
    assert round(n["one_off_move_h"]["value"] + n["one_off_learn_h"]["value"], 1) == 25.4
    assert round(sum(c["effort_h"] for c in opt["changes"]), 1) == 25.4
    assert doc["numbers"]["one_off_h"]["text"] == "25.4"
    assert validate_story(doc) == []


# ---- 5. money lines only where money applies

def test_money_words_only_for_goals_with_money():
    rows = _rows({"walking_km": 8.3})
    walk = _doc(_improve(rows), "walking", sid="A-walking")
    assert walk["goal"]["money_applies"] is False
    assert "worth" not in walk["plan_common"]["not_cash"]["en"]
    assert "cash" in walk["plan_common"]["not_cash"]["en"]
    labour = _doc(_improve(_rows({"hours_per_100_orders": 20.0})), "labour", sid="C-labour")
    assert labour["goal"]["money_applies"] is True
    assert "worth" in labour["plan_common"]["not_cash"]["en"]
    whole = _doc(_improve(rows), "everything")
    assert whole["goal"]["money_applies"] is True
    assert "worth" in whole["plan_common"]["not_cash"]["en"]


# ---- 6. an own floor is not Sam's

def test_own_floor_carries_no_owner_name():
    own = _doc(_improve(_rows({"walking_km": 8.3})), "walking", sid="own-976152c2")
    assert own["site"]["owner_name"] == ""
    assert validate_story(own) == []
    assert "Sam" not in str(own["diagnosis"]) and "Sam" not in str(own["plan_common"])
    story_a = _doc(_improve(_rows({"walking_km": 8.3})), "everything", sid="A")
    assert story_a["site"]["owner_name"] == "Sam"
    variant = _doc(_improve(_rows({"walking_km": 8.3})), "walking", sid="A-walking")
    assert variant["site"]["owner_name"] == "Sam"
    assert sb._site_of({}, None, "own-12345678")["owner_name"] == ""
    assert sb._site_of({}, None, "fixture")["owner_name"] == "Sam"


# ---- 7. the plan's Check line uses the goal's metric

def _check_lines(doc):
    plan = doc["options"][0]["plan"]
    return [ln["en"] for sec in plan if sec["id"] == "check" for ln in sec["lines"]]


def test_check_line_follows_the_goal_metric():
    walk = _doc(_improve(_rows({"walking_km": 8.3})), "walking", sid="A-walking")
    line = _check_lines(walk)[0]
    assert "now 30.0 km, expect about 8.3 km" in line and "trips" not in line
    labour = _doc(_improve(_rows({"hours_per_100_orders": 20.0})), "labour", sid="C-labour")
    assert "now 25.0 h, expect about 20.0 h" in _check_lines(labour)[0]
    assert "picker-hours per 100 orders shipped" in _check_lines(labour)[0]
    turn = _doc(_improve(_rows({"lead_p90_min": 40.0})), "turnaround")
    assert "now 50 min, expect about 40 min" in _check_lines(turn)[0]
    cost = _doc(_improve(_rows({"cost_per_order": 4.0})), "cost")
    assert "now $5, expect about $4" in _check_lines(cost)[0]
    crew = _doc(_improve(_rows({"n_workers": 6})), "crew")
    assert "now 8, expect about 6" in _check_lines(crew)[0]
    whole = _doc(_improve(_rows({"trips": 30, "picker_hours": 12.0})), "everything")
    assert _check_lines(whole) == [
        "In two weeks: about 30 trips a day (now 40) and about 12.0 picker-hours a day (now 14.0). "
        "Medians of the 20 test days."]


# ---- 8. option rows carry the goal metric

def test_options_carry_goal_metric_from_their_own_rows():
    walk = _doc(_improve(_rows({"walking_km": 8.3})), "walking", sid="A-walking")
    gm = walk["options"][0]["goal_metric"]
    assert gm["label"] == "Walked a day"
    assert gm["before"] == "30.0 km" and gm["after"] == "8.3 km"
    assert sb._goal_metric_of({"rows": []}, "walking") is None
    assert sb._goal_metric_of({"rows": _rows({})}, None) is None


# ---- 11. a refused Ask carries the level only when it is known

def _prepare_args(calibration=None):
    from opsr.lab.floor_config import preset_config
    cfg = preset_config("B")
    cfg["orders"]["per_day"] = 60
    for node in (cfg.get("rules") or {}).values():
        if isinstance(node, dict):
            node["confirmed"] = False
    args = {"config": cfg, "improve": True, "goal": "everything",
            "answers": {"period": "march", "capacity": {"kind": "unknown"}}}
    if calibration is not None:
        args["calibration"] = calibration
    return args


def test_gate_closed_level_only_with_a_calibration():
    from opsr.lab.verify import GateClosed
    with pytest.raises(GateClosed) as bare:
        sb.prepare_story(_prepare_args(), None)
    assert bare.value.message == "Confirm each line of your current way first"
    assert bare.value.level == ""
    with pytest.raises(GateClosed) as given:
        sb.prepare_story(_prepare_args({"level": "partly_checked"}), None)
    assert given.value.level == "partly_checked"
    assert given.value.message == "Confirm each line of your current way first"
    ok = _prepare_args()
    for node in ok["config"]["rules"].values():
        if isinstance(node, dict):
            node["confirmed"] = True
    assert sb.prepare_story(copy.deepcopy(ok), None)["goal"] == "everything"


# ---- 12. the quick start opens the Compare page

def test_quick_start_opens_compare(monkeypatch, capsys):
    import opsr.studio.__main__ as studio_main
    opened = []
    monkeypatch.setattr(studio_main.webbrowser, "open", lambda url: opened.append(url))
    monkeypatch.setattr(studio_main, "serve", lambda host, port: None)
    assert studio_main.main(["--port", "8999", "--open"]) == 0
    assert opened == ["http://127.0.0.1:8999/#compare"]
    assert "http://127.0.0.1:8999/#compare" in capsys.readouterr().out


# ---- BND3 1. an unasked or offline floor carries no verdict on the test days

def test_unasked_story_has_no_verdict_line():
    doc = _current()
    assert doc["funnel"]["asked"] is False
    assert doc["verdict"]["line"]["en"] == ""
    assert "No verified gain" not in str(doc["verdict"])
    assert validate_story(doc) == []
    blocked = _current(improve={"status": "blocked", "gate": "failed",
                                "why": {"en": "Calibration gate is failed."},
                                "rounds": [], "options": []})
    assert blocked["verdict"]["line"]["en"] == ""


def test_offline_story_has_no_verdict_line():
    imp = _improve12()
    imp["rounds"] = [{"round": i, "ideas": []} for i in (1, 2, 3)]
    imp.update({"options": [], "recommendation": None, "verified": [],
                "muse": {"calls": 3, "usd": 0.0, "cache_hits": 0, "mode": "cache",
                         "note": "Muse failed"}})
    doc = _current(improve=imp)
    assert doc["funnel"]["muse_offline"] is True
    assert doc["verdict"]["line"]["en"] == ""


def test_asked_with_nothing_verified_keeps_the_verdict_line(monkeypatch):
    monkeypatch.setenv("FLOORLAB_MUSE", "mock")
    imp = _improve12()
    for rnd in imp["rounds"]:
        for idea in rnd["ideas"]:
            idea["status"] = "rejected"
            idea["reason"] = "no gain"
    imp.update({"options": [], "recommendation": None, "verified": [], "textbook": {}})
    doc = _current(improve=imp)
    assert doc["funnel"]["asked"] is True and doc["funnel"]["muse_offline"] is False
    assert doc["verdict"]["line"]["en"] == "No verified gain on test days"


def _js(name):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "opsr" / "studio" / "static" / "owner"
    return (root / name).read_text(encoding="utf-8")


def test_compare_says_so_when_muse_was_not_asked_or_offline():
    js = _js("compare.js")
    assert "fun.asked === false" in js and "fun.muse_offline" in js
    i = js.index("fun.asked === false")
    block = js[i:i + 900]
    assert block.count('vline = ""') == 2
    assert "Muse has not been asked yet for this floor" in block


# ---- BND3 2. the interval sentence states the real comparison

def test_interval_states_the_gap_between_model_and_owner():
    cal = _cal_numbers()
    cal["level"] = "checked"
    cal["numbers"][0].update({"model": 98.0, "owner": 113})
    section = sb._calibration_section(cal, {})
    assert section["interval"]["en"] == "within 15 orders a day"
    cal["numbers"][0].update({"model": 109.0, "owner": 110})
    assert sb._calibration_section(cal, {})["interval"]["en"] == "within one order a day"
    cal["numbers"][0].update({"model": 1098.0, "owner": 113})
    assert sb._calibration_section(cal, {})["interval"]["en"] == "within 985 orders a day"
    cal["numbers"] = []
    assert sb._calibration_section(cal, {})["interval"] is None
    cal = _cal_numbers()
    cal["level"] = "partly_checked"
    assert sb._calibration_section(cal, {})["interval"] is None


# ---- BND3 3. Ask on a story opened by link uses the bundle's config

def test_ask_falls_back_to_the_bundle_config():
    js = _js("owner_results.js")
    i = js.index("a story opened by link has no owner state")
    block = js[i:i + 400]
    assert "Object.keys(args.config).length" in block and "bb.config" in block


# ---- BND3 4. an Ask that verifies nothing does not open an empty screen 4

def test_ask_with_no_verified_option_stays_on_screen_3():
    js = _js("owner_results.js")
    assert "res && res.options && res.options.length && ctx && ctx.go" in js
    assert "setInterval" not in js[js.index("btn.addEventListener(\"click\""):js.index("/* ---------------- screen 4")]
    assert "Loading verified options" in js
    i = js.index("function renderScreen4")
    body = js[i:i + 600]
    assert "noOptionsHtml(b)" in body
    assert "No change passed the checks on the test days, so your current way stays." in js
    j = js.index("function renderScreen5")
    assert "noOptionsHtml(b)" in js[j:js.index(chr(10) + "function ", j + 1)]


# ---- BND3 5. the whole-process Check line names its basis

def test_whole_process_check_line_says_medians():
    whole = _doc(_improve(_rows({"trips": 30, "picker_hours": 12.0})), "everything")
    line = _check_lines(whole)[0]
    assert line.endswith("Medians of the 20 test days.")
    goal = _doc(_improve(_rows({"walking_km": 8.3})), "walking", sid="A-walking")
    assert _check_lines(goal)[0].endswith("Medians of the 20 test days.")
    assert sb._check_line([], None) is None


# ---- BND3 8. no "0 fewer paid hours" when the crew did not change

def test_zero_paid_hours_is_not_shown_as_a_saving():
    js = _js("owner_results.js")
    assert "phw > 0" in js and "phw < 0" in js
    assert "fewer paid hours a week" in js
    assert "The crew stays the same, so paid hours do not change." in js


# ---- BND3 12. the schema allows 0-5 calibration lines, the story job keeps all findings

def test_schema_allows_zero_calibration_lines():
    doc = _current()
    doc["calibration"]["lines"] = []
    assert validate_story(doc) == []
    doc["calibration"]["lines"] = [{}] * 6
    assert validate_story(doc) == ["calibration lines must be 0..5"]


def test_story_job_has_no_schema_workaround():
    import inspect
    src = inspect.getsource(sb.job_story)
    assert "1..5" not in src and "must be" not in src.replace("config: must", "")
    assert "errs = [e for e in errs" not in src


# ---- BND4 items 3-8: honest words on screens 3-5 and Compare

import json as _json
import shutil as _shutil
import subprocess as _subprocess

_NODE = _shutil.which("node")
_node_only = pytest.mark.skipif(_NODE is None, reason="node is not installed")

_STUBS = r"""
const fs=require('fs');
const data=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
global.window=global; global.document={querySelector(){return null},querySelectorAll(){return[]},getElementById(){return null},addEventListener(){}};
const timers=[],ticks=[];
global.setTimeout=function(f){timers.push(f);return 0};global.setInterval=function(f){ticks.push(f);return 1};global.clearInterval=function(){};
"""

_SCREENS = _STUBS + r"""
eval(fs.readFileSync(process.argv[1],'utf8'));
const nodes={};
function mk(id){return nodes[id]||(nodes[id]={textContent:"",handlers:{},addEventListener(e,f){this.handlers[e]=f},querySelector(){return null},querySelectorAll(){return[]},getAttribute(){return null}});}
const el={innerHTML:"",querySelector(s){return mk(s)},querySelectorAll(){return[]},addEventListener(){}};
const ctx={chosen(){return data.chosen||data.bundle.recommended}};
const out={};
OwnerResults.renderScreen4(el,ctx,data.bundle);
out.paid=(el.innerHTML.match(/<p class="goal-guard">[^<]*<\/p>/g)||[]);
out.sub=(el.innerHTML.match(/class="change-row">[^<]*<\/p>/g)||[]);
mk("#watch-new").handlers.click();
out.watch=mk("#new-view-out").textContent;
timers.forEach(f=>f());
out.fair=mk("#fair-chips").textContent;
OwnerResults.renderScreen5(el,ctx,data.bundle);
out.assumed=(el.innerHTML.match(/<li>[^<]*<\/li>/g)||[]);
out.s5=el.innerHTML;
console.log(JSON.stringify(out));
"""

_ASK = _STUBS + r"""
eval(fs.readFileSync(process.argv[1],'utf8'));
const note={textContent:""};
const btn={disabled:false,handlers:{},addEventListener(e,f){this.handlers[e]=f}};
let h="";
const el={set innerHTML(v){h=v;note.textContent="";btn.disabled=false},get innerHTML(){return h},querySelector(s){return s==="#ask-note"?note:s==="#ask-improve"?btn:null},querySelectorAll(){return[]},addEventListener(){}};
let resolve;
const stale=data.bundle;
global.OwnerFlow={state(){return null},bundle(){return stale},startJob(){return new Promise(r=>{resolve=r})},registerScreen(){}};
OwnerResults.renderScreen3(el,{go(){}},stale);
btn.handlers.click();
const seen=[note.textContent];
ticks.forEach(f=>f()); seen.push(note.textContent);
resolve(data.result);
setImmediate(()=>{setImmediate(()=>{seen.push(note.textContent);console.log(JSON.stringify({seen:seen}))})});
"""

_CMP = r"""
const fs=require('fs');
const data=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const root={innerHTML:"",querySelector(){return null},querySelectorAll(){return[]},addEventListener(){}};
global.window=global; global.document={querySelector(){return null},querySelectorAll(){return[]},getElementById(){return root},addEventListener(){}};
global.setTimeout=function(){return 0};global.requestAnimationFrame=function(){return 0};
global.OpsStory={mount(){return {destroy(){},pause(){},setWay(){},renderAt(){},counters(){return {}}}}};
eval(fs.readFileSync(process.argv[1],'utf8').replace('global.FloorCompare = FloorCompare;','global.__cmp={S:S,render:render};'));
const C=global.__cmp;
const res=data.cases.map(c=>{C.S.storyId="A";C.S.bundle=Object.assign({day:{label:{en:"Tue"}},goal_summary:{days:20},runs:{new:null},recommended:"a",options:[],funnel:{asked:false,ideas:[]}},c);
 try{C.render()}catch(e){}
 return {basis:(root.innerHTML.match(/<p class="cmp-basis"[^>]*>[^<]*<\/p>/)||[""])[0].replace(/<[^>]+>/g,""),
         head:(root.innerHTML.match(/<p class="cmp-head">[^<]*<\/p>/)||[""])[0].replace(/<[^>]+>/g,"")};});
console.log(JSON.stringify(res));
"""


def _run_js(script, js_name, data, tmp_path):
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "opsr" / "studio" / "static" / "owner"
    dump = tmp_path / "data.json"
    dump.write_text(_json.dumps(data), encoding="utf-8")
    p = _subprocess.run([_NODE, "-e", script, str(root / js_name), str(dump)],
                        capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert p.returncode == 0, p.stderr
    return _json.loads(p.stdout)


_CREW_ROW = {"kind": "crew", "rule": "crew", "practice": {"en": "smaller crew"},
             "text": {"en": "Crew size: 4 pickers + 1 packer -> 3 pickers + 1 packer"},
             "from_short": {"en": "4 pickers + 1 packer"},
             "to_short": {"en": "3 pickers + 1 packer"}, "effort_h": 0.0, "truck": None}
_ZONES_ROW = {"kind": "zones", "rule": "zones", "practice": {"en": "zones"},
              "text": {"en": "Two zones"}, "effort_h": 1.0,
              "truck": {"on": 90, "of": 100}}


def _screen_bundle(with_crew, paid=None, lb_checked=True):
    opt = {"id": "o1", "kind": "idea", "title": {"en": "o1"}, "practice": {"en": "p"},
           "changes": [_ZONES_ROW] + ([_CREW_ROW] if with_crew else []),
           "numbers": {"hours_week": {"value": 67, "text": "67", "lo_text": "63", "hi_text": "71"},
                       "late_week": {"value": 0, "text": "0"}}, "plan": []}
    b = {"stage": "improved", "recommended": "o1", "options": [opt],
         "numbers": {"left_behind_new": {"value": 19, "text": "19", "checked": lb_checked}},
         "results": {"rows": [{"picker_hours_day": {"median": 10}, "late_orders_day": {"median": 2}}]},
         "follow": {}, "plan_common": {"assumptions": [{"en": "Crew and wage stay the same."}]}}
    if paid is not None:
        b["goal_summary"] = {"claim": "Cost: 5 -> 4", "guards": [], "paid_hours_week": paid, "days": 20}
    return b


@_node_only
def test_watch_line_uses_plain_words_and_the_tiles_numbers(tmp_path):
    got = _run_js(_SCREENS, "owner_results.js", {"bundle": _screen_bundle(False)}, tmp_path)
    assert "NEW WAY" not in got["watch"] and "chips" not in got["watch"]
    assert got["watch"] == ("Updated by Meta Muse: Saves 63-71 picker-hours a week · "
                            "19 left behind at the end of the day")
    off = _run_js(_SCREENS, "owner_results.js", {"bundle": _screen_bundle(False, lb_checked=False)}, tmp_path)
    assert "left behind" not in off["watch"]


@_node_only
def test_no_text_says_the_crew_stays_when_the_option_changes_it(tmp_path):
    same = _run_js(_SCREENS, "owner_results.js", {"bundle": _screen_bundle(False, paid=0)}, tmp_path)
    assert same["fair"].startswith("Same orders, same crew.")
    assert "orders · same crew</p>" in same["sub"][0]
    assert same["paid"] == ['<p class="goal-guard">The crew stays the same, so paid hours do not change.</p>']
    assert same["assumed"] == ["<li>Crew and wage stay the same.</li>"]
    new = _run_js(_SCREENS, "owner_results.js", {"bundle": _screen_bundle(True, paid=12.5)}, tmp_path)
    blob = " ".join(new["sub"] + [new["fair"]] + new["assumed"] + new["paid"]).lower()
    assert "same crew" not in blob and "crew stays the same" not in blob
    assert "crew and wage stay" not in blob
    assert "Crew: 4 pickers + 1 packer → 3 pickers + 1 packer" in new["fair"]
    assert new["assumed"] == ["<li>Crew: 4 pickers + 1 packer → 3 pickers + 1 packer.</li>",
                              "<li>Wage stays the same.</li>"]
    assert new["paid"] == ['<p class="goal-guard">About 12.5 fewer paid hours a week.</p>']


@_node_only
def test_paid_hours_below_zero_say_more_not_the_crew_is_unchanged(tmp_path):
    neg = _run_js(_SCREENS, "owner_results.js", {"bundle": _screen_bundle(True, paid=-8.25)}, tmp_path)
    assert neg["paid"] == ['<p class="goal-guard">About 8.3 more paid hours a week.</p>']
    zero = _run_js(_SCREENS, "owner_results.js", {"bundle": _screen_bundle(True, paid=0)}, tmp_path)
    assert zero["paid"] == ['<p class="goal-guard">Paid hours do not change.</p>']


def _two_option_bundle():
    b = _screen_bundle(True, paid=12.5)
    keep = {"id": "o2", "kind": "idea", "title": {"en": "o2"}, "practice": {"en": "p2"},
            "changes": [_ZONES_ROW],
            "numbers": {"hours_week": {"value": 45, "text": "45", "lo_text": "41", "hi_text": "49"},
                        "late_week": {"value": 0, "text": "0"}}, "plan": []}
    b["options"].append(keep)
    return b


@_node_only
def test_choosing_an_option_that_keeps_the_crew_says_so_on_screens_4_and_5(tmp_path):
    got = _run_js(_SCREENS, "owner_results.js", {"bundle": _two_option_bundle(), "chosen": "o2"}, tmp_path)
    assert "orders · same crew</p>" in got["sub"][0]
    assert got["assumed"] == ["<li>Crew and wage stay the same.</li>"]
    assert "4 pickers" not in " ".join(got["assumed"])


@_node_only
def test_watch_lines_describe_the_run_that_is_played_not_the_chosen_option(tmp_path):
    got = _run_js(_SCREENS, "owner_results.js", {"bundle": _two_option_bundle(), "chosen": "o2"}, tmp_path)
    # the stage plays the recommended run (o1: crew change, 63-71 hours)
    assert "Saves 63-71 picker-hours a week" in got["watch"]
    assert "41-49" not in got["watch"]
    assert got["fair"].startswith("Same orders. Crew: 4 pickers + 1 packer")
    assert "same crew" not in got["fair"]


@_node_only
def test_screen_5_why_line_prints_the_explanation_label_by_source(tmp_path):
    for src, label in (("muse", "Muse’s explanation: Top sellers go near packing."),
                       ("template", "What this change does: Top sellers go near packing.")):
        b = _screen_bundle(False)
        b["options"][0]["plan"] = [{"id": "why", "title": {"en": "Why"},
                                    "lines": [{"en": "Top sellers go near packing.", "source": src}]}]
        got = _run_js(_SCREENS, "owner_results.js", {"bundle": b}, tmp_path)
        assert "<li>%s</li>" % label in got["s5"]


def test_plan_why_line_keeps_the_explanation_source():
    src = {"explanation": {"en": "Muse's explanation: Top sellers go near packing.", "source": "muse"}}
    improve_stub = {}
    import opsr.lab.improve as imp
    orig = imp.plan_sections
    imp.plan_sections = lambda s, i, c: [{"id": "why", "title": "Why", "lines": [
        "Muse's explanation: Top sellers go near packing.", "Checked on 20 days."]}]
    try:
        out = sb._plan_of(src, improve_stub, {}, {}, None, None)
    finally:
        imp.plan_sections = orig
    why = [x for x in out if x["id"] == "why"][0]["lines"]
    assert why[0] == {"en": "Top sellers go near packing.", "source": "muse"}
    assert why[1] == {"en": "Checked on 20 days."}


def test_plan_common_assumption_is_the_keep_the_crew_words():
    assert not hasattr(sb, "_crew_assumptions")


def _interval(gap):
    cal = {"numbers": [{"id": "capacity", "metric": "orders_per_day", "model": 100.0 + gap, "owner": 100.0}]}
    return sb._capacity_interval(cal, "checked")["en"]


def test_capacity_interval_agrees_in_number():
    assert _interval(0.4) == "within one order a day"
    assert _interval(1.0) == "within one order a day"
    assert _interval(1.2) == "within 1 order a day"
    assert _interval(1.49) == "within 1 order a day"
    assert _interval(1.6) == "within 2 orders a day"
    assert _interval(13.0) == "within 13 orders a day"
    assert _interval(1234.0) == "within 1,234 orders a day"


@_node_only
def test_ask_note_survives_a_redraw_and_ends_with_the_outcome(tmp_path):
    asked = {"diagnosis": {"en": "d"}, "stage": "current", "numbers": {}, "options": [],
             "story_id": "s1", "config": {"x": 1},
             "funnel": {"asked": True, "header": {"en": "h"}, "footer": {"en": "f"}, "held_out": {"en": "ho"},
                        "ideas": [{"id": "r1i1", "round": 1, "verdict": "rejected", "title": {"en": "t"},
                                   "practice": {"en": "p"}, "reason": {"en": "no gain"}}]}}
    got = _run_js(_ASK, "owner_results.js", {"bundle": asked, "result": asked}, tmp_path)
    # the first note is "Starting." (today's old line was false), and no 1.5 s redraw timer ticks any more
    assert got["seen"] == ["Starting.", "Starting.",
                           "No change passed the checks on the test days, so your current way stays."]


@_node_only
def test_compare_basis_counts_the_orders_the_tiles_count(tmp_path):
    cases = [{"numbers": {"n_orders_today": {"text": "118"}}},
             {"numbers": {"n_orders_today": {"text": "118"}, "n_orders_shown": {"text": "150"}}}]
    got = _run_js(_CMP, "compare.js", {"cases": cases}, tmp_path)
    assert "118" not in got[0]["basis"] and "orders)" not in got[0]["basis"]
    assert "(Tue)." in got[0]["basis"]
    assert "(Tue, 150 orders)" in got[1]["basis"] and "118" not in got[1]["basis"]


@_node_only
def test_compare_header_does_not_say_same_people_when_the_crew_changes(tmp_path):
    cases = [{"numbers": {}, "options": [{"id": "a", "changes": [_ZONES_ROW]}]},
             {"numbers": {}, "options": [{"id": "a", "changes": [_ZONES_ROW, _CREW_ROW]}]}]
    got = _run_js(_CMP, "compare.js", {"cases": cases}, tmp_path)
    assert got[0]["head"].startswith("Same orders, same people, same day.")
    assert "same people" not in got[1]["head"] and "crew change" in got[1]["head"]
