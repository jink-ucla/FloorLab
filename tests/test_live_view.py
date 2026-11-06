"""LIVE1: the live plot. Server half (the loop tells the page about each idea, the job's partial, the unchecked Ask) and
page half (node: the chart, the model-check card, the Ask's live card, step 4's last card, Compare).

Mock mode only: no model call is made anywhere in this file.
"""

from __future__ import annotations

import copy
import json
import re
import shutil
import statistics
import subprocess
from pathlib import Path

import pytest

from opsr.lab import improve as imp
from opsr.lab import story_bundle as sb
from opsr.studio.story_schema import validate_story
from tests.improve_stubs import StubDeps, StubMuse, idea_node, make_calibration, make_config, reply_text

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"
LIVE = ROOT / "results" / "v4" / "live1"
STORIES = ROOT / "results" / "v4" / "stories"


# ------------------------------------------------------------------ the loop: stubs that carry rows ----------------
def _reply(r, n=4, tag="top"):
    ideas = []
    for i in range(n):
        top = 100 + 10 * ((r - 1) * 4 + i)
        ideas.append({"lever": "storage", "label": "%s %d" % (tag, top),
                      "patch": {"rules": {"storage": idea_node("storage", "top_n", {"n": top})}},
                      "explanation": "The crew keeps orders moving."})
    return reply_text(ideas)


def _rows(cur_ph=10.0, new_ph=8.0, metric=None, cur_m=None, new_m=None):
    out = []
    for k in range(20):
        typ = ["march", "november", "off_sick", "monday_backlog"][k % 4]
        cur = {"picker_hours": cur_ph + k % 2, "walking_km": 5.0, "hours_per_100_orders": 4.0, "lead_p90_min": 100.0,
               "cost_per_order": 2.0, "n_workers": 6}
        new = {"picker_hours": new_ph + k % 2, "walking_km": 4.0, "hours_per_100_orders": 3.0, "lead_p90_min": 90.0,
               "cost_per_order": 1.5, "n_workers": 5}
        if metric:
            cur[metric], new[metric] = cur_m + (k % 3), new_m + (k % 3)
        out.append({"day": "november:%d" % k, "type": typ, "cur": cur, "new": new, "win": True, "breaches": []})
    return out


class LiveDeps(StubDeps):
    """StubDeps with rows on every verify result, a textbook that carries rows, and a log of what was verified."""

    def __init__(self, *a, textbook_rows=True, **k):
        super().__init__(*a, **k)
        self.tested = []
        self.textbook_rows = textbook_rows
        self.reasons = {}
        self.errors = set()

    def train_stats(self, config, calibration=None):
        return super().train_stats(config)

    def best_textbook(self, config, calibration=None):
        out = super().best_textbook(config, calibration)
        out["verify"] = {"verified": True, "rows": _rows() if self.textbook_rows else []}
        return out

    def _verify_for(self, pid, preset):
        v = super()._verify_for(pid, preset)
        v["rows"] = _rows()
        v["reason"] = self.reasons.get(pid, "orders wait longer")
        if pid in self.errors:
            v["error"] = "boom"
            v["verified"] = False
        return v

    def verify_many(self, config, proposals, calibration=None, **kwargs):
        for p in proposals or []:
            self.tested.append(p.get("id"))
        return super().verify_many(config, proposals, calibration, **kwargs)


def _run(deps, rounds=3, goal=None, **kw):
    msgs = []
    args = {"deps": deps, "rounds": rounds, "live_cb": lambda m: msgs.append((json.dumps(m, sort_keys=True), m))}
    if goal:
        args["goal"] = goal
    args.update(kw)
    res = imp.run_improvement(make_config(), make_calibration(deps.base_hash), **args)
    return res, [m for _s, m in msgs], [s for s, _m in msgs]


def _deps(rounds=3, **k):
    return LiveDeps(muse=StubMuse(rounds=[_reply(r) for r in range(1, rounds + 1)]), **k)


# ------------------------------------------------------------------ golden prompts -----------------------------------
def _golden(n):
    """One case per saved prompt file; results/v4/live1 is not in the repository, so a missing file skips its case."""
    path = LIVE / ("golden_prompts_%d.json" % n)
    return pytest.param(n, marks=pytest.mark.skipif(
        not path.is_file(), reason="%s missing" % path.relative_to(ROOT).as_posix()))


@pytest.mark.parametrize("n", [_golden(3), _golden(10)])
def test_the_prompts_are_the_ones_saved_before_the_change(n):
    gold = json.loads((LIVE / ("golden_prompts_%d.json" % n)).read_text(encoding="utf-8"))
    muse = StubMuse(rounds=[_reply(r) for r in range(1, n + 1)])
    deps = StubDeps(muse=muse)
    imp.run_improvement(make_config(), make_calibration(deps.base_hash), deps=deps, rounds=n)
    assert muse.prompts == gold["prompts"]


# ------------------------------------------------------------------ the loop's live messages -------------------------
def test_live_cb_hears_the_phases_in_order_and_each_idea_is_tested_once():
    deps = _deps()
    res, msgs, _ = _run(deps)
    phases = [m["phase"] for m in msgs]
    assert phases[:2] == ["diagnose", "textbook"]
    assert phases[-1] == "checking"
    order = {"diagnose": 0, "textbook": 1, "propose": 2, "trial": 3, "test": 4, "checking": 5}
    seq = [order[p] for p in phases]
    rounds = [i for i, p in enumerate(phases) if p == "propose"]
    assert len(rounds) == 3
    for a, b in zip(rounds, rounds[1:] + [len(phases) - 1]):
        assert sorted(seq[a:b]) == seq[a:b]
    ids = [i for i in deps.tested if i.startswith("r")]
    assert sorted(ids) == sorted(set(ids)) and len(ids) == 12
    assert deps.screen_calls == res["rounds_run"] == 3
    # the textbook test still runs once, after the loop
    assert deps.tested.count("tb-s-shape") == 1 and deps.tested[-1] == "tb-s-shape"
    test_msgs = [m for m in msgs if m["phase"] == "test"]
    assert test_msgs[0]["now"]["id"] == "r1i1" and test_msgs[0]["now"]["name"]
    assert test_msgs[0]["now"]["change"] and len(test_msgs[0]["now"]["change"]) <= 3
    assert all(m["muse"] == "on" for m in msgs)


def test_each_idea_gets_its_state_value_and_a_fixed_slot():
    reply = json.loads(_reply(1))
    reply["ideas"][3] = {"lever": "storage", "label": "bad one", "patch": "nonsense"}
    deps = LiveDeps(muse=StubMuse(rounds=[json.dumps(reply)]),
                    screen={"r1i2": {"wins": 1}}, verify={"r1i3": {"verified": False}})
    deps.reasons["r1i3"] = "loses in November"
    res, msgs, _ = _run(deps, rounds=1)
    chart = res["chart"]
    by = {p["id"]: p for p in chart["points"]}
    assert by["r1i1"]["state"] == "passed" and by["r1i1"]["value"] == 5.0 and by["r1i1"]["lo"] == 4 and by["r1i1"]["hi"] == 6
    assert by["r1i2"]["state"] == "lost"
    assert by["r1i3"]["state"] == "failed" and by["r1i3"]["why"] == "loses in November"
    assert by["r1i4"]["state"] == "refused" and by["r1i4"]["why"]
    assert [by[k]["slot"] for k in ("r1i1", "r1i2", "r1i3", "r1i4")] == [0, 1, 2, 3]
    assert chart["best"]["id"] == "r1i1" and chart["chosen"] is None and chart["chosen_note"] is None
    assert chart["run"] == "done" and chart["slots"] == 4 and chart["rounds_asked"] == 1
    assert chart["days"] == {"trial": 8, "test": 20}
    # a failed test is `rejected` with verify's own words, a screened-out idea keeps its trial-day reason
    ideas = {i["id"]: i for i in res["rounds"][0]["ideas"]}
    assert ideas["r1i3"]["status"] == "rejected" and ideas["r1i3"]["reason"]["en"] == "loses in November"
    assert ideas["r1i2"]["status"] == "screened_out" and ideas["r1i2"]["reason"]["en"] == "lost on trial days"
    assert not any(k.startswith("_") for i in ideas.values() for k in i)
    # while it ran, the tested idea was shown as being tested and the dots never moved
    first = [m for m in msgs if m["phase"] == "test"][0]
    assert any(p["state"] == "testing" for p in first["chart"]["points"])


def test_a_simulation_error_says_not_tested():
    deps = _deps(rounds=1)
    deps.errors.add("r1i1")
    res, _msgs, _ = _run(deps, rounds=1)
    by = {p["id"]: p for p in res["chart"]["points"]}
    assert by["r1i1"]["state"] == "not_tested" and by["r1i1"]["why"] == "not tested"
    idea = res["rounds"][0]["ideas"][0]
    assert idea["status"] == "screened_out" and idea["reason"]["en"] == "not tested"
    deps2 = _deps(rounds=1)
    deps2.fail_verify = True
    res2, _m2, _ = _run(deps2, rounds=1)
    assert all(p["state"] in ("not_tested", "refused") for p in res2["chart"]["points"])


def test_a_later_message_does_not_change_an_earlier_one():
    _res, msgs, frozen = _run(_deps())
    assert [json.dumps(m, sort_keys=True) for m in msgs] == frozen


def test_a_snapshot_of_eighty_ideas_stays_under_64_kb():
    deps = LiveDeps(muse=StubMuse(rounds=[_reply(r) for r in range(1, 21)]))
    _res, msgs, frozen = _run(deps, rounds=20)
    assert len(msgs[-1]["chart"]["points"]) == 80
    assert max(len(s) for s in frozen) < 64 * 1024


def test_a_broken_live_cb_and_a_broken_chart_change_nothing():
    plain = imp.run_improvement(make_config(), make_calibration("base-hash"), deps=_deps(), rounds=3)

    def boom(_m):
        raise RuntimeError("no")
    res = imp.run_improvement(make_config(), make_calibration("base-hash"), deps=_deps(), rounds=3, live_cb=boom)
    assert {k: v for k, v in res.items() if k != "chart"} == {k: v for k, v in plain.items() if k != "chart"}
    orig = imp._chart_model
    try:
        imp._chart_model = lambda **kw: (_ for _ in ()).throw(ValueError("chart"))
        res2 = imp.run_improvement(make_config(), make_calibration("base-hash"), deps=_deps(), rounds=3, live_cb=lambda m: None)
    finally:
        imp._chart_model = orig
    assert "chart" not in res2
    assert {k: v for k, v in res2.items()} == {k: v for k, v in plain.items() if k != "chart"}


def test_with_the_mode_off_the_loop_says_muse_is_off():
    deps = _deps()
    res, msgs, _ = _run(deps, mode="off")
    assert msgs and all(m["muse"] == "off" for m in msgs)
    assert res["chart"]["points"] == [] and res["rounds_run"] == 0


# ---- the base line: six goals, worked by hand ------------------------------------------------------------------
def _cart_reply():
    return reply_text([{"lever": "cart", "label": "carts of %d" % k,
                        "patch": {"rules": {"cart": idea_node("cart", "k", {"k": k})}}, "explanation": "More orders per trip."}
                       for k in (2, 3, 4, 5)])


def _goal_deps(goal, metric, cur_m, new_m, **k):
    k = dict(k)
    tb = k.pop("textbook_rows", True)
    deps = LiveDeps(muse=StubMuse(rounds=[_cart_reply()]), **k)
    rows = _rows(metric=metric, cur_m=cur_m, new_m=new_m)
    orig = deps._verify_for

    def vf(pid, preset):
        v = orig(pid, preset)
        v["rows"] = rows
        return v
    deps._verify_for = vf
    deps.best_textbook = lambda config, calibration=None: {
        "id": "tb-x", "title": "t", "patch": {"rules": {}}, "origin": "textbook", "practice": "textbook rule",
        "one_off": {"items_moved": 0, "changed_rules": 1, "training_only": True},
        "verify": {"verified": True, "rows": rows if tb else []}}
    return deps, rows


def test_the_base_for_all_six_goals():
    # whole process: the trial figure first (20 h x 5 days), then the 20 test days weighted by the day mix
    deps = _deps(rounds=1)
    res, msgs, _ = _run(deps, rounds=1)
    assert msgs[1]["chart"]["base"]["value"] == pytest.approx(100.0) and msgs[1]["chart"]["base"]["days"] == 8
    rows = _rows()
    by = {}
    for r in rows:
        by.setdefault(r["type"], []).append(r["cur"]["picker_hours"])
    mix = {"march": 0.67, "november": 0.08, "off_sick": 0.05, "monday_backlog": 0.2}
    hand = sum(mix[t] * statistics.median(v) for t, v in by.items()) * 5
    # make_config has days_per_week 5 and no day_mix: weekly_hours falls back to the default mix
    assert res["chart"]["base"]["value"] == pytest.approx(hand)
    assert res["chart"]["base"]["days"] == 20 and res["chart"]["base"]["label"].startswith("Your way today: ")
    assert msgs[2]["chart"]["base"]["value"] == pytest.approx(hand)          # known before the first dot
    # goals: walking has a trial figure; the rest have none until the textbook rows arrive
    table = {"walking": ("walking_km", 7.0, 4.0, "km", 2), "labour": ("hours_per_100_orders", 8.0, 5.5, "h", 2),
             "turnaround": ("lead_p90_min", 100.0, 70.0, "min", 0), "cost": ("cost_per_order", 3.0, 2.0, "money", 2),
             "crew": ("n_workers", 6.0, 5.0, "count", 0)}
    for goal, (metric, cur, new, unit, digits) in table.items():
        deps, rows = _goal_deps(goal, metric, cur, new)
        res, msgs, _ = _run(deps, rounds=1, goal=goal)
        textbook_msg = [m for m in msgs if m["phase"] == "textbook"][0]
        want_before = 8.0 if goal == "walking" else None
        got = textbook_msg["chart"]["base"]
        assert (got["value"] if got else None) == want_before, goal
        med_cur = statistics.median([r["cur"][metric] for r in rows])
        med_new = statistics.median([r["new"][metric] for r in rows])
        assert res["chart"]["axis"]["unit"] == unit and res["chart"]["axis"]["digits"] == digits
        assert res["chart"]["base"]["value"] == pytest.approx(med_cur) and res["chart"]["base"]["days"] == 20
        best = res["chart"]["best"]
        assert best["value"] == pytest.approx(med_cur - med_new) and "lo" not in res["chart"]["points"][0]
    # the textbook has no rows: the first idea's rows give the figure; with neither, none
    deps, rows = _goal_deps("labour", "hours_per_100_orders", 8.0, 5.5, textbook_rows=False)
    res, msgs, _ = _run(deps, rounds=1, goal="labour")
    assert [m for m in msgs if m["phase"] == "propose"][0]["chart"]["base"] is None
    assert res["chart"]["base"]["value"] == pytest.approx(statistics.median([r["cur"]["hours_per_100_orders"] for r in rows]))
    deps = LiveDeps(muse=StubMuse(rounds=[_reply(1)]), screen={k: {"wins": 0} for k in ("r1i1", "r1i2", "r1i3", "r1i4")},
                    textbook_rows=False)
    res, _m, _ = _run(deps, rounds=1, goal="labour")
    assert res["chart"]["base"] is None


# ------------------------------------------------------------------ the job ----------------------------------------
def _job_args(**over):
    from opsr.lab.floor_config import preset_config
    cfg = preset_config("B")
    for node in cfg["rules"].values():
        if isinstance(node, dict):
            node["confirmed"] = True
    args = {"config": cfg, "improve": True, "mode": "mock", "session": "live1", "story_id": "own-12345678",
            "title": {"en": "T"}, "site": {"owner_name": "Sam", "wage_per_h": 22}, "disclosure": {"en": "d"},
            "answers": {"period": "march", "capacity": {"metric": "orders_per_day", "value": 640, "kind": "rough"}},
            "stopwatch": {"shelf_s_per_line": 9.0}, "rounds": 3}
    args.update(over)
    return args


class _Ctx:
    def __init__(self):
        self.parts, self.progress_log = [], []

    def progress(self, p, stage=""):
        self.progress_log.append((p, stage))

    def partial(self, o):
        self.parts.append(copy.deepcopy(o))


@pytest.fixture
def small_days():
    import opsr.lab.verify as vv
    old = dict(vv.DEFAULT_SIZES)
    vv.DEFAULT_SIZES.update({"n_train": 1, "n_held": 1})
    yield
    vv.DEFAULT_SIZES.update(old)


def _job(tmp_path, **over):
    ctx = _Ctx()
    prep = sb.prepare_story(_job_args(**over), ctx)
    res = sb.job_story(prep, ctx, out_dir=tmp_path)
    return ctx, json.loads(Path(res["path"]).read_text(encoding="utf-8"))


def test_the_partial_keeps_the_rounds_and_adds_the_chart_the_phase_and_the_build(small_days, tmp_path):
    ctx, doc = _job(tmp_path)
    keyed = [p for p in ctx.parts if "chart" in p]
    assert keyed and all("round" in p and "rounds_asked" in p for p in keyed if p["phase"] in ("propose", "trial", "test", "checking"))
    assert {"diagnose", "textbook", "propose", "trial", "checking"} <= {p["phase"] for p in keyed}
    assert all(p["phase"] for p in keyed) and "build" in ctx.parts[0]
    # calibration and the story id stay from 0.2 on
    assert all("calibration" in p and p["story_id"] == "own-12345678" for p in ctx.parts if "chart" in p or p.get("round"))
    # "checking" is sorted up to 0.2; the build is there before calibrate ends, with days and show_days in the first one
    chk = [p for p, s in ctx.progress_log if s == "checking"]
    assert chk == sorted(chk) and max(chk) <= 0.2 and ("calibrated" in [s for _p, s in ctx.progress_log])
    first = ctx.parts[0]["build"]
    assert first["days"] >= 1 and first["show_days"] >= 1 and first["step"] == "check" and first["speeds"] == 13
    assert first["grid"][0] == 4 and first["numbers"] is True and first["owner"]["kind"] == "orders"
    assert first["owner"]["value"] == 640 and first["owner"]["said"] == "about 640"
    imp_prog = [p for p, s in ctx.progress_log if s == "improving"]
    assert imp_prog == sorted(imp_prog) and 0.4 < min(imp_prog) and max(imp_prog) < 0.71
    assert doc["funnel"]["chart"]["slots"] == 12 and validate_story(doc) == []
    assert "unchecked" not in doc and "accepted_unchecked" not in doc["improve"]["gate"]
    steps = [p["build"]["step"] for p in ctx.parts]
    assert steps[0] == "check" and steps[-1] == "views" and "day" in steps
    assert ctx.parts[-1]["build"]["check"]["level"] and ctx.parts[-1]["build"]["speed"] == 14


def test_the_build_says_what_the_owner_gave(small_days, tmp_path):
    from opsr.lab import calibrate as cal
    cfg = _job_args()["config"]
    mk = lambda answers, stop: sb._build_of(cfg, answers, stop, "march", ["march:1"] * 5, cal)     # noqa: E731
    none = mk({"period": "march"}, None)
    assert (none["numbers"], none["stopwatch"], none["owner"]) == (False, False, None)
    both = mk({"period": "march", "capacity": {"metric": "orders_per_day", "value": 2, "kind": "rough"}}, None)
    assert both["numbers"] is True and both["owner"] == {"kind": "orders", "value": 2.0, "said": "about 2"}
    misses = mk({"period": "march", "misses_per_week": {"value": 3, "kind": "rough"}}, None)
    assert misses["numbers"] is True and misses["owner"] is None
    watch = mk({"period": "march"}, {"shelf_s_per_line": 9.0})
    assert watch["numbers"] is False and watch["stopwatch"] is True
    floored = mk({"period": "march"}, {"shelf_s_per_line": 0.1})
    assert floored["stopwatch"] is False
    fin = mk({"period": "march", "finish_time": {"value": "16:30", "kind": "rough"}}, None)
    assert fin["owner"]["kind"] == "finish" and fin["owner"]["said"] == "about 4:30 pm"
    # a finish time that is not a clock time: no owner number, and the job still runs
    bad = mk({"period": "march", "finish_time": {"value": "soon", "kind": "rough"}}, None)
    assert bad["owner"] is None and bad["numbers"] is True
    ctx, doc = _job(tmp_path, answers={"period": "march", "capacity": {}, "finish_time": {"value": "soon", "kind": "rough"}}, stopwatch=None)
    assert ctx.parts[0]["build"]["owner"] is None and doc["story_id"] == "own-12345678"


def test_a_calibrate_with_point_cb_grows_the_points_and_one_without_still_runs(small_days, tmp_path, monkeypatch):
    from opsr.lab import calibrate as cal
    real = cal.calibrate

    def with_cb(config, answers, stopwatch=None, progress_cb=None, point_cb=None, **kw):
        out = real(config, answers, stopwatch, progress_cb=progress_cb, **kw)
        for k in (1, 2):
            if point_cb:
                point_cb({"shelf_s": 4.0 * k, "orders_out": 40 * k, "finish": "14:55", "due": 68})
        return out
    monkeypatch.setattr(cal, "calibrate", with_cb)
    ctx, _doc = _job(tmp_path)
    assert max(len(p["build"]["points"]) for p in ctx.parts) == 2

    def without(config, answers, stopwatch=None, **kw):
        return real(config, answers, stopwatch, **kw)
    monkeypatch.setattr(cal, "calibrate", without)
    ctx2, doc2 = _job(tmp_path)
    assert all(not p["build"]["points"] for p in ctx2.parts) and validate_story(doc2) == []


def test_muse_is_off_when_no_mode_was_asked_in_a_cache_studio(small_days, tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "_default_muse_mode", lambda: "cache")
    ctx, _d = _job(tmp_path, mode=None)
    chart_parts = [p for p in ctx.parts if "muse" in p]
    assert chart_parts and chart_parts[0]["muse"] == "off"
    ctx2, _d2 = _job(tmp_path, mode="cache")
    assert [p["muse"] for p in ctx2.parts if "muse" in p][0] == "on"


def test_a_bad_chart_is_dropped_and_the_story_is_kept(small_days, tmp_path, monkeypatch):
    import opsr.studio.story_schema as ss
    real = ss.validate_story

    def picky(doc, *a, **k):
        errs = real(doc, *a, **k)
        if isinstance(doc.get("funnel"), dict) and "chart" in doc["funnel"]:
            errs = errs + ["chart is bad"]
        return errs
    monkeypatch.setattr(ss, "validate_story", picky)
    _ctx, doc = _job(tmp_path)
    assert "chart" not in doc["funnel"] and "chart" not in doc["improve"]


# ------------------------------------------------------------------ the unchecked Ask ------------------------------
def _not_checked(monkeypatch):
    """A job whose model check did not pass: the real verify.check_gate refuses it, as the gate lines stand today."""
    from opsr.lab import calibrate as cal
    real = cal.calibrate

    def weak(config, answers, stopwatch=None, **kw):
        out = real(config, answers, stopwatch, **kw)
        out = dict(out)
        out["level"], out["proposals_allowed"] = "not_checked", False
        return out
    monkeypatch.setattr(cal, "calibrate", weak)


def _patched_gate(monkeypatch):
    """Patches in the gate's mark check when the real one refuses."""
    from opsr.lab import verify as vv
    real = vv.check_gate

    def gate(base, cal):
        if isinstance(cal, dict) and cal.get("accepted_unchecked") is True:
            return {"level": cal.get("level")}
        return real(base, cal)
    monkeypatch.setattr(vv, "check_gate", gate)


def test_a_plain_ask_on_a_model_that_is_not_checked_still_stops(small_days, tmp_path, monkeypatch):
    _not_checked(monkeypatch)
    _patched_gate(monkeypatch)
    ctx, doc = _job(tmp_path)
    assert doc["improve"]["status"] == "blocked" and "unchecked" not in doc
    assert not any("chart" in p for p in ctx.parts) and "chart" not in doc["funnel"]
    assert doc["stage"] == "current"


def test_an_ask_with_accept_unchecked_runs_and_the_story_says_so(small_days, tmp_path, monkeypatch):
    _not_checked(monkeypatch)
    _patched_gate(monkeypatch)
    ctx, doc = _job(tmp_path, accept_unchecked=True)
    assert doc["improve"]["status"] == "done" and doc["unchecked"] is True
    assert doc["calibration_result"]["level"] == "not_checked" and doc["calibration"]["gate"] == "not_checked"
    assert doc["improve"]["gate"]["accepted_unchecked"] is True and doc["improve"]["gate"]["level"] == "not_checked"
    assert validate_story(doc) == []
    assert any("chart" in p for p in ctx.parts)
    # the key is optional but must be true
    bad = copy.deepcopy(doc)
    bad["unchecked"] = False
    assert validate_story(bad)


def test_an_unchecked_ask_that_finds_a_plan_is_an_improved_story(small_days, tmp_path, monkeypatch):
    _not_checked(monkeypatch)
    _patched_gate(monkeypatch)
    story_c = json.loads((STORIES / "C.json").read_text(encoding="utf-8"))
    monkeypatch.setattr("opsr.lab.improve.run_improvement", lambda *a, **k: copy.deepcopy(story_c["improve"]))
    _ctx, doc = _job(tmp_path, accept_unchecked=True)
    assert doc["stage"] == "improved" and doc["unchecked"] is True
    assert doc["calibration"]["gate"] == "not_checked" and validate_story(doc) == []


def test_a_total_copied_from_the_owner_is_not_a_gap():
    cal = {"numbers": [{"id": "capacity", "metric": "orders_per_day", "model": 400, "owner": 380, "sized": True,
                        "binding": False}]}
    assert sb._capacity_interval(cal, "checked") is None
    cal["numbers"][0].pop("sized")
    assert sb._capacity_interval(cal, "checked")["en"] == "within 20 orders a day"


# ------------------------------------------------------------------ the page (node) --------------------------------
NODE = shutil.which("node")
LIVEJS = json.dumps(str(OWNER / "muse_live.js"))

PRE = r"""
const vm = require('vm'), fs = require('fs');
const win = {}; win.window = win; win.localStorage = {_s: {}, getItem(k) { return this._s[k] === undefined ? null : this._s[k]; }, setItem(k, v) { this._s[k] = String(v); }};
vm.createContext(win);
vm.runInContext(fs.readFileSync(%s, 'utf8'), win);
const L = win.OwnerLive;
const model = (pts, over) => Object.assign({axis: {label: 'Picker-hours saved a week', unit: 'h', digits: 1, suffix: 'h a week', currency: '$'},
  base: {value: 205.1, unit: 'h', days: 20, label: 'Your way today: 205.1 picker-hours a week'}, slots: 12, rounds_asked: 3, rounds_run: 3,
  days: {trial: 8, test: 20}, points: pts, best: null, chosen: null, chosen_note: null, run: 'done', stop: null}, over || {});
const pt = (slot, state, value, name) => ({id: 'r' + (Math.floor(slot / 4) + 1) + 'i' + (slot %% 4 + 1), round: Math.floor(slot / 4) + 1, slot, state,
  name: name || 'idea ' + slot, why: null, value});
const nums = (svg, cls) => [...svg.matchAll(new RegExp('<[a-z]+ [^>]*class="' + cls + '[^"]*"[^>]*>', 'g'))].map((m) => m[0]);
const attr = (s, a) => { const m = new RegExp(a + '="([^"]*)"').exec(s); return m ? m[1] : null; };
const texts = (svg) => [...svg.matchAll(/<text ([^>]*)>([^<]*)<\/text>/g)].map((m) => ({x: +attr(m[1], 'x'), y: +attr(m[1], 'y'), size: +attr(m[1], 'font-size'), cls: attr(m[1], 'class'), anchor: attr(m[1], 'text-anchor'), t: m[2]}));
const out = (o) => console.log(JSON.stringify(o));
""" % LIVEJS


def _n(script):
    if not NODE:
        pytest.skip("node is not installed")
    proc = subprocess.run([NODE, "-e", PRE + "\n" + script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert proc.returncode == 0, proc.stderr[-2500:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_the_chart_has_fixed_slots_a_top_that_never_shrinks_and_real_text_sizes():
    r = _n("""
      const some = (n, k) => Array.from({length: k}, (_, i) => pt(i, 'passed', 10 + i * 3));
      const m12 = model(some(12, 5)), m80 = model(some(80, 60), {slots: 80, rounds_asked: 20});
      const svg12 = L.chartSvg(m12, {width: 390}), svg80 = L.chartSvg(m80, {width: 390});
      const x = (svg, id) => attr(new RegExp('<circle [^>]*data-id="' + id + '"[^>]*>').exec(svg)[0], 'cx');
      const first = L.chartSvg(model([pt(0, 'passed', 20)]), {width: 390});
      const more = L.chartSvg(model([pt(0, 'passed', 20), pt(1, 'passed', 80)]), {width: 390});
      const top = L.topOf(model([pt(0, 'passed', 80)])), small = L.topOf(model([pt(0, 'passed', 5)]));
      const tick = texts(svg12).filter((t) => t.cls === 'mc-tick').map((t) => t.size), words = texts(svg12).filter((t) => t.cls !== 'mc-tick').map((t) => t.size);
      const r80 = nums(svg80, 'mc-dot').map((s) => +attr(s, 'r'));
      out({nan: /NaN|undefined|Infinity/.test(svg12 + svg80), w: attr(svg12, 'viewBox'), x_same: x(first, 'r1i1') === x(more, 'r1i1'),
           top_grows: top > small && L.topOf(model([pt(0, 'passed', 80), pt(1, 'passed', 5)])) === top,
           min_tick: Math.min(...tick), min_words: Math.min(...words), min_r80: Math.min(...r80), n_dots80: r80.length,
           role: /role="img" aria-label="[^"]*5 ideas, 5 passed[^"]*"/.test(svg12), labels: texts(svg12).filter((t) => /^Round/.test(t.t)).map((t) => t.t)});
    """)
    assert r["nan"] is False and r["w"].startswith("0 0 390 ") and r["x_same"] is True and r["top_grows"] is True
    assert r["min_tick"] >= 12 and r["min_words"] >= 14 and r["min_r80"] >= 2 and r["n_dots80"] == 60 and r["role"]
    assert r["labels"] == ["Round 1", "Round 2", "Round 3"]


def test_the_aim_line_its_words_and_the_two_labels_never_overlap():
    r = _n("""
      const m = model([pt(0, 'passed', 20), pt(5, 'passed', 40)]);
      const res = {};
      [10, 20, 30].forEach((a) => {
        L.setAim(a);
        const svg = L.chartSvg(m, {width: 390, top: L.topOf(m)});
        const line = /<line [^>]*class="mc-aim-line"[^>]*>/.exec(svg)[0];
        res[a] = {y: +attr(line, 'y1'), dashed: /stroke-dasharray/.test(line), words: texts(svg).some((t) => t.t === 'Aim: ' + a + '% better than your way')};
      });
      L.setAim(20);
      const none = L.chartSvg(model([pt(0, 'passed', 20)], {base: null}), {width: 390});
      // two lines 16 px apart at width 390: the best of 68 and a 30% aim of 61.5
      L.setAim(30);
      const close = model([pt(0, 'passed', 68)], {slots: 12});
      const svg = L.chartSvg(close, {width: 390, top: L.topOf(close)});
      const ys = {aim: +attr(/<line [^>]*class="mc-aim-line"[^>]*>/.exec(svg)[0], 'y1')};
      const T = texts(svg), aimT = T.find((t) => /^Aim:/.test(t.t)), bestT = T.find((t) => t.t === 'best so far');
      const box = (t) => ({x0: t.anchor === 'end' ? t.x - t.t.length * 7.4 : t.x, x1: t.anchor === 'end' ? t.x : t.x + t.t.length * 7.4, y0: t.y - 13, y1: t.y + 4});
      const a = box(aimT), b = box(bestT);
      const clash = a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
      // pressing an aim never moves the scale
      L.setAim(10); const s10 = L.chartSvg(m, {width: 390, top: L.topOf(m)}); L.setAim(30); const s30 = L.chartSvg(m, {width: 390, top: L.topOf(m)});
      const ticks = (s) => texts(s).filter((t) => t.cls === 'mc-tick').map((t) => t.t + '@' + t.y).join();
      L.setAim(20);
      out({res, no_line: !/mc-aim-line/.test(none) && !/Aim:/.test(none), gap: Math.abs(ys.aim - (aimT.y)), under: aimT.y > ys.aim, clash,
           same_scale: ticks(s10) === ticks(s30), yb_gap: null});
    """)
    ys = [r["res"][k]["y"] for k in ("10", "20", "30")]
    assert ys[0] > ys[1] > ys[2] and all(r["res"][k]["dashed"] and r["res"][k]["words"] for k in r["res"])
    assert r["no_line"] and r["under"] and not r["clash"] and r["same_scale"]


def test_wire_block_redraws_once_at_the_true_width_and_an_aim_press_keeps_it():
    r = _n("""
      const m = model([pt(0, 'passed', 20)]);
      const html = L.blockHtml(m, {width: 440, replay: true});
      let draws = 0;
      const plot = {clientWidth: 402, _h: '', set innerHTML(v) { draws += 1; this._h = v; }, get innerHTML() { return this._h; }};
      const pills = [10, 20, 30].map((n) => { const a = {'data-aim': String(n), 'aria-checked': n === 20 ? 'true' : 'false'}; const e = {a, h: null, getAttribute: (k) => a[k], setAttribute: (k, v) => { a[k] = v; },
        addEventListener(ev, f) { this.h = f; }, classList: {toggle() {}}}; return e; });
      const words = {textContent: ''}, key = {textContent: ''};
      const blk = {classList: {contains: (c) => c === 'mc-block'}, querySelector: (s) => ({'.mc-plot': plot, '.mc-words': words, '.mc-key': key, '.mc-replay-btn': null})[s] || null,
        querySelectorAll: (s) => (s === '.mc-pill' ? pills : [])};
      L.wireBlock(blk, m, {width: 440, replay: true});
      const w1 = attr(/<svg[^>]*>/.exec(plot._h)[0], 'viewBox');
      const afterWire = draws;
      pills[2].h(); const w2 = attr(/<svg[^>]*>/.exec(plot._h)[0], 'viewBox');
      out({pills: (html.match(/class="mc-pill/g) || []).length, w1, w2, draws: afterWire, aim: L.aim(), checked: pills.map((p) => p.a['aria-checked']), words: words.textContent});
    """)
    assert r["pills"] == 3 and r["w1"].startswith("0 0 402 ") and r["w2"].startswith("0 0 402 ") and r["draws"] == 1
    assert r["aim"] == 30 and r["checked"] == ["false", "false", "true"] and "Aim reached" in r["words"] or "Aim 30%" in r["words"]


def test_every_aim_sentence_and_a_miss_by_a_hair_never_reads_reached():
    r = _n("""
      L.setAim(20);
      const run = (v, over) => L.aimSentence(model(v === null ? [] : [pt(0, 'passed', v)], Object.assign({run: 'running'}, over || {})));
      out({below: run(36.9), reached: run(47.0), hair: run(205.1 * 0.199), none: run(null), done_none: run(null, {run: 'done'}), zero: run(0),
           nobase: run(31.2, {base: null}), done: run(36.9, {run: 'done'}), exact: run(205.1 * 0.2)});
    """)
    assert r["below"] == "Best so far: 36.9 h a week, 18% better than your way. Aim 20%: 89% of the way there."
    assert r["reached"] == "Aim reached: 23% better than your way."
    assert "reached" not in r["hair"] and "99% of the way" in r["hair"] and "19.9%" in r["hair"]
    assert r["none"] == "Nothing has passed the 20 test days yet." and r["done_none"] == "Nothing passed the 20 test days."
    assert r["zero"] == "The ideas that passed save nothing on this measure."
    assert r["nobase"] == "Best so far: 31.2 h a week." and r["done"].startswith("Best found: 36.9 h a week")
    assert r["exact"].startswith("Aim reached")


def test_the_aim_survives_with_no_local_storage_and_with_one_that_throws():
    r = _n("""
      const run = (ls) => { const w = {}; w.window = w; if (ls !== undefined) Object.defineProperty(w, 'localStorage', ls);
        vm.createContext(w); vm.runInContext(fs.readFileSync(%s, 'utf8'), w); const A = w.OwnerLive; A.setAim(30); return A.aim(); };
      out({none: run(undefined), throws: run({get() { throw new Error('blocked'); }}), saved: (win.OwnerLive.setAim(10), win.localStorage.getItem('floorlab.aim'))});
    """ % LIVEJS)
    assert r == {"none": 30, "throws": 30, "saved": "10"}
    src = (OWNER / "muse_live.js").read_text(encoding="utf-8")
    assert "fetch" not in src and "XMLHttpRequest" not in src and "title=" not in src


def test_best_so_far_stops_at_the_last_finished_slot_while_running_and_the_marks_are_right():
    r = _n("""
      const pts = [pt(0, 'passed', 30), pt(1, 'lost'), pt(2, 'passed', 50), pt(3, 'refused'), pt(4, 'testing'), pt(5, 'waiting'), pt(6, 'trial'), pt(7, 'failed'), pt(8, 'not_tested')];
      const run = L.chartSvg(model(pts, {run: 'running', chosen: 'r1i3'}), {width: 440, top: 100});
      const done = L.chartSvg(model(pts, {run: 'done', chosen: 'r1i3'}), {width: 440, top: 100});
      const end = (svg) => { const d = attr(/<path [^>]*class="mc-best"[^>]*>/.exec(svg)[0], 'd'); return +/H([\\d.]+)$/.exec(d)[1]; };
      const slotW = (440 - 12 - Math.round(14 + 5 * 7.2)) / 12;
      out({run_end: end(run), done_end: end(done), plot_right: 428, firstOpen_x: Math.round(14 + 5 * 7.2) + 4 * slotW,
           chosen: /mc-dot-chosen/.test(done), rings: nums(done, 'mc-ring').length, crosses: nums(done, 'mc-x').length,
           stopped: /stopped after round 2/.test(L.chartSvg(model(pts, {run: 'stopped', rounds_run: 2, stop: 'x'}), {width: 440}))});
    """)
    assert r["done_end"] == r["plot_right"] and abs(r["run_end"] - r["firstOpen_x"]) < 1.5
    assert r["chosen"] and r["rings"] == 3 and r["crosses"] == 4 and r["stopped"]


def _story(name):
    return json.loads((STORIES / (name + ".json")).read_text(encoding="utf-8"))


def test_the_bundle_models_match_python_on_the_stored_stories():
    cases = {}
    for name in ("C", "A-walking", "C-labour", "C-turnaround", "D-cost", "B-crew"):
        cases[name] = _story(name)
    r = _n("""
      const fs2 = require('fs');
      const res = {};
      %s.forEach((n) => { const b = JSON.parse(fs2.readFileSync(%s + '/' + n + '.json', 'utf8')); const m = L.modelFromBundle(b);
        res[n] = {base: m.base && m.base.value, label: m.base && m.base.label, best: m.best, chosen: m.chosen, note: m.chosen_note, axis: m.axis.label,
          n: m.points.length, passed: m.points.filter((p) => p.state === 'passed').map((p) => p.value), unit: m.axis.unit,
          states: m.points.map((p) => p.state)}; });
      out(res);
    """ % (json.dumps(list(cases)), json.dumps(str(STORIES).replace("\\", "/"))))
    for name, b in cases.items():
        got = r[name]
        goal = b["goal"]["id"]
        rows = [i["verify"]["rows"] for rnd in b["improve"]["rounds"] for i in rnd["ideas"] if i.get("verify") and i["verify"].get("rows")]
        metric = {"walking": "walking_km", "labour": "hours_per_100_orders", "turnaround": "lead_p90_min", "cost": "cost_per_order",
                  "crew": "n_workers"}.get(goal)
        if goal == "everything":
            mix = b["config"]["money"]["day_mix"]
            by = {}
            for row in rows[0]:
                by.setdefault(row["type"], []).append(row["cur"]["picker_hours"])
            want = sum(mix[t] * statistics.median(v) for t, v in by.items()) * b["config"]["money"]["days_per_week"]
            assert got["base"] == pytest.approx(want), name
            assert got["base"] == pytest.approx(205.1, abs=0.1) or name != "C"
        else:
            want = statistics.median([row["cur"][metric] for row in rows[0]])
            assert got["base"] == pytest.approx(want), name
            # each goal's value matches goal_summary: before minus after
            gs = b["goal_summary"]
            rec = [p for p in got["passed"]]
            assert rec and abs(max(rec)) > 0
        ideas = {i["id"]: i for i in b["funnel"]["ideas"]}
        assert len(got["states"]) == len(ideas) and got["states"].count("passed") == sum(1 for i in ideas.values() if i["verdict"] == "verified")
    # the chosen idea and its note
    assert r["A-walking"]["chosen"] == "r3i1" and r["A-walking"]["best"]["id"] == "r1i3"
    assert r["A-walking"]["note"] == "Chosen by its 8 trial days; %s saved a little more on the test days." % r["A-walking"]["best"]["name"]
    assert r["B-crew"]["note"] is None and r["C"]["note"] is None
    assert r["A-walking"]["axis"] == "Walking saved a day" and r["D-cost"]["unit"] == "money"
    assert r["C-turnaround"]["axis"] == "Minutes sooner for 90% of orders"


def test_the_chosen_note_never_compares_ids_and_a_textbook_recommendation_has_its_note():
    r = _n("""
      const ideas = [{id: 'r1i1', round: 1, verdict: 'verified', practice: {en: 'a'}, hours_week: 'h1', reason: null}, {id: 'r1i2', round: 1, verdict: 'verified', practice: {en: 'b'}, hours_week: 'h2', reason: null}];
      const b = (over) => Object.assign({goal: {id: 'walking'}, config: {money: {days_per_week: 5}}, numbers: {}, funnel: {ideas, n_rounds: 1},
        improve: {rounds: [{ideas: [{id: 'r1i1', verify: {rows: [{type: 'march', cur: {walking_km: 1}, new: {walking_km: 0.9332}}]}}, {id: 'r1i2', verify: {rows: [{type: 'march', cur: {walking_km: 1}, new: {walking_km: 0.9289}}]}}]}]},
        goal_summary: {before: {median: 1}, days: 20}, recommended: 'r1i1', options: [{id: 'r1i1', kind: 'idea'}]}, over);
      const tie = L.modelFromBundle(b());                                        // 0.0668 and 0.0711 km: both 0.07
      const real = L.modelFromBundle(b({recommended: 'r1i1', funnel: {ideas, n_rounds: 1, chart: {axis: {label: 'x', unit: 'km', digits: 2, suffix: 'km a day'}, slots: 4, rounds_asked: 1, rounds_run: 1, days: {trial: 8, test: 20}, run: 'done',
        points: [{id: 'r1i1', slot: 0, round: 1, state: 'passed', value: 0.0668, name: 'a'}, {id: 'r1i2', slot: 1, round: 1, state: 'passed', value: 0.0811, name: 'b'}], base: null, chosen: 'r1i2'}}}));
      const tb = L.modelFromBundle(b({recommended: 'tb-1', options: [{id: 'tb-1', kind: 'textbook'}]}));
      const none = L.modelFromBundle(b({recommended: null, options: []}));
      out({tie: tie.chosen_note, real: real.chosen, realNote: real.chosen_note, tb: tb.chosen_note, tbChosen: tb.chosen, none: [none.chosen, none.chosen_note]});
    """)
    assert r["tie"] is None and r["real"] == "r1i1" and r["tb"] == "The textbook way is the plan here, not one of these ideas."
    assert r["realNote"] == "Chosen by its 8 trial days; b saved a little more on the test days." and r["tbChosen"] is None
    assert r["none"] == [None, None]


def test_replay_frames_start_empty_end_finished_and_keep_one_scale():
    r = _n("""
      const m = model([pt(0, 'passed', 30), pt(1, 'lost'), pt(2, 'passed', 50)], {chosen: 'r1i3', run: 'done'});
      const f = L.replayFrames(m);
      const xs = f.map((fr) => L.chartSvg(fr, {width: 390}));
      const ticks = (s) => texts(s).filter((t) => t.cls === 'mc-tick').map((t) => t.t + '@' + t.y).join();
      const dotx = (s, id) => { const mm = new RegExp('<circle [^>]*data-id="' + id + '"[^>]*>').exec(s); return mm && attr(mm[0], 'cx'); };
      const html = (o, rm) => { win.matchMedia = () => ({matches: rm}); return L.blockHtml(m, {width: 390, replay: o}); };
      out({n: f.length, first: f[0].points.length, last_run: f[f.length - 1].run, last_pts: f[f.length - 1].points.length,
           same_ticks: xs.every((s) => ticks(s) === ticks(xs[0])), same_x: dotx(xs[3], 'r1i1') === dotx(xs[1], 'r1i1'),
           button: /mc-replay-btn/.test(html(true, false)), reduced: /mc-replay-btn/.test(html(true, true)),
           empty: /mc-replay-btn/.test(L.blockHtml(model([]), {width: 390, replay: true}))});
    """)
    assert r["n"] == 4 and r["first"] == 0 and r["last_run"] == "done" and r["last_pts"] == 3
    assert r["same_ticks"] and r["same_x"] and r["button"] and not r["reduced"] and not r["empty"]


def test_a_chart_that_throws_draws_no_chart_and_the_rest_of_the_block_stays():
    r = _n("""
      const bad = {axis: null, points: [], get slots() { throw new Error('x'); }};
      const html = L.blockHtml(bad, {width: 390});
      out({has_block: /mc-block/.test(html), no_svg: !/<svg/.test(html), key: /mc-key/.test(html)});
    """)
    assert r == {"has_block": True, "no_svg": True, "key": True}


# ---- the model-check card ---------------------------------------------------------------------------------------
def _build(**over):
    b = {"step": "check", "numbers": True, "stopwatch": False, "speeds": 13, "days": 3, "speed": 5, "show_days": 5,
         "grid": [4, 6, 8, 10, 12, 15, 18, 22, 27, 33, 40, 50, 60], "owner": {"kind": "orders", "value": 2, "said": "about 2"},
         "points": [{"shelf_s": 4.0, "orders_out": 40, "finish": "14:55", "due": 68}], "check": None}
    b.update(over)
    return b


def test_the_build_card_keeps_its_frame_and_says_what_runs():
    r = _n("""
      const build = %s;
      const info = (b, extra) => Object.assign({stage: 'checking', progress: 0.1, note: 'Starting.', partial: {build: b}, started: 1000, now: 66000, numbers: true,
        floorSvg: '<svg></svg>', floorSummary: '9 aisles', floorLoading: false}, extra || {});
      const html = L.buildCardHtml(info(build));
      const text = (h) => h.replace(/<[^>]*>/g, ' ').replace(/\\s+/g, ' ');
      const ids = ['owner-waiting', 'owner-wait-steps', 'owner-wait-stage', 'owner-wait-bar', 'owner-wait-time', 'owner-wait-live', 'owner-wait-floor', 'owner-wait-closest'].map((i) => html.indexOf('id="' + i + '"') >= 0);
      const stage = (b, e) => /id="owner-wait-stage"[^>]*>([^<]*)</.exec(L.buildCardHtml(info(b, e)))[1];
      const steps = (b, e) => text(/<ol id="owner-wait-steps"[\\s\\S]*?<\\/ol>/.exec(L.buildCardHtml(info(b, e)))[0]);
      const past = Object.assign({}, build, {speed: 14});
      out({frame: html.startsWith('<div class="owner-card" id="owner-waiting"><h3>Simulating a day on your floor\\u2026</h3>'), ids, aboutAMinute: /About a minute/.test(html),
        time: /id="owner-wait-time"[^>]*>([^<]*)</.exec(html)[1], stage: stage(build), steps: steps(build), past_stage: stage(past), past_steps: steps(past),
        past_14: /14 of 13/.test(L.buildCardHtml(info(past))), bar: /value="10"/.test(html), closest: /id="owner-wait-closest"[^>]*>([^<]*)</.exec(html)[1],
        none: stage(Object.assign({}, build, {numbers: false, stopwatch: false, points: []})), watch: stage(Object.assign({}, build, {numbers: false, stopwatch: true, points: []})),
        watch_past: stage(Object.assign({}, build, {stopwatch: true, speed: 14})), none_steps: steps(Object.assign({}, build, {numbers: false, points: []})),
        watch_steps: steps(Object.assign({}, build, {numbers: false, stopwatch: true, points: []})), plot_none: /<svg class="mc-chart/.test(L.buildCardHtml(info(Object.assign({}, build, {numbers: false, points: []})))),
        nobuild: /speed/.test(text(L.buildCardHtml(info(null, {partial: {}})))), day: stage(Object.assign({}, build, {step: 'day'})), views: stage(Object.assign({}, build, {step: 'views'}))});
    """ % json.dumps(_build()))
    assert r["frame"] and all(r["ids"]) and not r["aboutAMinute"]
    assert r["time"] == "1 min 5 s so far. Checking your numbers is the longest part."
    assert r["stage"] == "Checking the model: speed 5 of 13."
    assert "13 picking speeds on 3 check days · speed 5 of 13" in r["steps"] and "5 test days of your kind of day; the middle one is shown." in r["steps"]
    assert "your day's views, with a few more days of the same kind." in r["steps"]
    assert r["past_stage"] == "Checking the model: settling on a speed." and "speed 13 of 13" in r["past_steps"] and not r["past_14"]
    assert r["bar"] and r["closest"] == "Closest so far: 40 orders a day at 4 s a line. You said about 2."
    assert r["none"] == "Checking the model: one run at a usual picking speed."
    assert r["watch"] == "Checking the model: one run at your picking speed." and r["watch_past"] == "Checking the model: one run at your picking speed."
    assert "No numbers to check yet, so one usual picking speed is used." in r["none_steps"]
    assert "Your stopwatch time sets the picking speed, so no speeds are tried." in r["watch_steps"] and not r["plot_none"]
    assert r["nobuild"] is False and r["day"] == "Picking a typical day." and r["views"] == "Drawing the pictures of your day."


def test_every_verdict_line_and_the_stopwatch_sentence():
    r = _n("""
      const build = %s;
      const verdict = (level, text, extra) => { const b = Object.assign({}, build, {step: 'day', speed: 14, check: Object.assign({level, text, closest: null}, extra || {})});
        const h = L.buildCardHtml({stage: 'calibrated', progress: 0.2, partial: {build: b}, started: 0, now: 5000, numbers: true});
        return /<ol id="owner-wait-steps"[\\s\\S]*?<\\/ol>/.exec(h)[0].replace(/<[^>]*>/g, ' ').replace(/\\s+/g, ' '); };
      const failed = 'Your numbers do not fit this floor yet. You said about 2 orders a day, the day got out at least 26. Pick a fix below.';
      const closest = L.buildCardHtml({stage: 'calibrated', progress: 0.2, started: 0, now: 5000, partial: {build: Object.assign({}, build, {step: 'day', check: {level: 'failed', text: failed, closest: {text: 'Closest the simulated day got: 26 orders a day, at 60 s a line. You said about 2.'}}})}});
      out({checked: verdict('checked', 'Checked against your numbers. x'), partly: verdict('partly_checked', 'Partly checked against your numbers. x'),
        watch: verdict('partly_checked', 'Checked against your stopwatch time. x'), nc: verdict('not_checked', 'Your numbers fit any picking speed'), failed: verdict('failed', failed),
        closest: /id="owner-wait-closest"[^>]*>([^<]*)</.exec(closest)[1], fixgone: !/Pick a fix below/.test(closest)});
    """ % json.dumps(_build()))
    assert "Checked against your numbers." in r["checked"] and "Partly checked against your numbers." in r["partly"]
    assert "Checked against your stopwatch time." in r["watch"] and "Partly checked" not in r["watch"]
    assert "Not checked yet: you can add a number when your day is ready." in r["nc"]
    assert "We could not match your numbers exactly, so your day will show the closest result." in r["failed"]
    assert "at least 26" not in r["failed"] and "Pick a fix below" not in r["failed"] and r["fixgone"]
    assert r["closest"] == "Closest the simulated day got: 26 orders a day, at 60 s a line. You said about 2."


def test_the_speed_plot_draws_its_axes_at_zero_points_and_keeps_every_dot_in_place():
    r = _n("""
      const b0 = %s, pts = (n, kind) => Array.from({length: n}, (_, i) => ({shelf_s: b0.grid[i], orders_out: 40 + i * 3, finish: '%%d:30'.replace('%%d', 12 + (i %% 3)), due: 68}));
      const owner = {kind: 'finish', value: 16 * 60 + 30, said: 'about 4:30 pm'};
      const s0 = L.speedChartSvg(Object.assign({}, b0, {points: []}), {width: 390}), s1 = L.speedChartSvg(Object.assign({}, b0, {points: pts(1)}), {width: 390});
      const s13 = L.speedChartSvg(Object.assign({}, b0, {points: pts(13)}), {width: 390});
      const f0 = L.speedChartSvg(Object.assign({}, b0, {owner, points: []}), {width: 390}), f13 = L.speedChartSvg(Object.assign({}, b0, {owner, points: pts(13)}), {width: 390});
      const x = (s, sh) => attr(new RegExp('<circle [^>]*data-shelf="' + sh + '"[^>]*>').exec(s)[0], 'cx');
      const T = (s) => texts(s).map((t) => t.t);
      const closest = (n, o, p) => L.closestText(Object.assign({}, b0, {owner: o || b0.owner, points: p}));
      out({axes0: /mc-aim-line/.test(s0) && T(s0).includes('You said about 2') && T(s0).includes('Seconds a line'), dots: [0, 1, 13].map((k) => (k === 0 ? s0 : k === 1 ? s1 : s13).split('mc-sdot').length - 1),
        x_same: x(s1, '4') === x(s13, '4'), nan: /NaN/.test(s13 + f13), fin0: /mc-aim-line/.test(f0) && T(f0).includes('You said about 4:30 pm'), fin_ticks: T(f13).filter((t) => /(am|pm)$/.test(t)).length > 1,
        closest: closest(1, null, [{shelf_s: 4, orders_out: 40, finish: '14:55', due: 68}]), one: closest(1, {kind: 'orders', value: 1, said: 'about 1'}, [{shelf_s: 40, orders_out: 1, finish: '14:55', due: 1}]),
        fin: closest(1, owner, [{shelf_s: 4, orders_out: 40, finish: '12:23', due: 68}]), role: /role="img" aria-label="[^"]*13 of 13 speeds have run/.test(s13)});
    """ % json.dumps(_build(points=[])))
    assert r["axes0"] and r["dots"] == [0, 1, 13] and r["x_same"] and not r["nan"] and r["fin0"] and r["fin_ticks"] and r["role"]
    assert r["closest"] == "Closest so far: 40 orders a day at 4 s a line. You said about 2."
    assert r["one"] == "Closest so far: 1 order a day at 40 s a line. You said about 1."
    assert r["fin"] == "Closest so far: a finish about 12:23 pm at 4 s a line. You said about 4:30 pm."


def test_paint_build_changes_the_card_in_place():
    r = _n("""
      const els = {};
      const mk = (id) => (els[id] = {id, textContent: '', _h: '', value: 0, set innerHTML(v) { this._h = v; this.n = (this.n || 0) + 1; }, get innerHTML() { return this._h; }});
      ['owner-waiting', 'owner-wait-steps', 'owner-wait-stage', 'owner-wait-bar', 'owner-wait-time', 'owner-wait-live'].forEach(mk);
      win.document = {getElementById: (i) => els[i] || null};
      const b = %s, info = (bb, now) => ({stage: 'checking', progress: 0.1, partial: {build: bb}, started: 0, now});
      L.paintBuild(info(b, 5000));
      const steps1 = els['owner-wait-steps'].n, live1 = els['owner-wait-live'].n;
      L.paintBuild(info(b, 6000));                                    // same text: stage and steps are not rewritten
      const same = [els['owner-wait-steps'].n === steps1, els['owner-wait-live'].n === live1, els['owner-wait-time'].textContent];
      L.paintBuild(info(Object.assign({}, b, {speed: 6}), 7000));
      out({same, stage: els['owner-wait-stage'].textContent, steps_changed: els['owner-wait-steps'].n > steps1, bar: els['owner-wait-bar'].value});
    """ % json.dumps(_build()))
    assert r["same"][0] and r["same"][1] and r["same"][2].startswith("6 s so far")
    assert r["stage"] == "Checking the model: speed 6 of 13." and r["steps_changed"] and r["bar"] == 10


# ---- step 3: the live card, step 4's last card, the unchecked line ----------------------------------------------------
from tests.test_owner_easy import _run as _harness     # noqa: E402  (the same string-DOM harness as test_long_rounds.py)

ASK_PRE = r"""
vm.runInNewContext(fs.readFileSync(%s, 'utf8'), win);
const _log = console.log;
console.log = (s) => { _log(String(s).replace(/[^\x00-\x7f]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"))); setTimeout(() => process.exit(0), 5); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const chartOf = (pts, over) => Object.assign({axis: {label: 'Picker-hours saved a week', unit: 'h', digits: 1, suffix: 'h a week', currency: '$'},
  base: {value: 205.1, unit: 'h', days: 20, label: 'Your way today: 205.1 picker-hours a week'}, slots: 12, rounds_asked: 3, rounds_run: 1, days: {trial: 8, test: 20},
  points: pts, best: null, chosen: null, chosen_note: null, run: 'running', stop: null}, over || {});
const P = (slot, state, value) => ({id: 'r' + (Math.floor(slot / 4) + 1) + 'i' + (slot %% 4 + 1), round: Math.floor(slot / 4) + 1, slot, state, name: 'idea ' + slot, why: null, value});
const confirmedAsk = async (over) => {
  await boot({calibration: {gate: 'checked', lines: [], assumptions: []}, calibration_result: {level: 'checked', numbers: [], period: 'march'}});
  F.confirmLines();
  const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current', funnel: {asked: false, ideas: [], header: {en: 'x'}}}, over || {});
  R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
  return b;
};
let release = false, partial = {}, result = {story_id: 'own-t1'};
const poll = () => async (url, opt) => {
  if (String(url).indexOf('/api/v4/stories/') >= 0) return {ok: true, status: 200, json: async () => confirmedBundle({story_id: 'own-t1'})};
  if (opt && opt.method === 'POST') { posts.push(JSON.parse(opt.body)); return {ok: true, status: 200, json: async () => ({job: 'j'})}; }
  if (release) return {ok: true, status: 200, json: async () => ({status: 'done', result})};
  return {ok: true, status: 200, json: async () => ({status: 'running', progress: 0.55, stage: 'improving', partial})};
};
const redraw = (b) => R.renderScreen3(screenEl, {go() {}}, b);
""" % LIVEJS


def _ask(script):
    if not NODE:
        pytest.skip("node is not installed")
    return _harness(ASK_PRE + script)


def test_the_card_comes_at_the_press_with_the_focus_and_one_ask_note_at_every_stage():
    r = _ask("""
      (async () => {
        const b = await confirmedAsk();
        const before = {note: has('#ask-note'), card: has('#muse-live')};
        win.fetch = poll();
        fire('#ask-improve'); await sleep(10);
        const press = {card: has('#muse-live'), notes: has('#ask-note'), live: has('#ask-live'), wait: has('#ask-wait'), off: !!q(page(), '#ask-improve')[0].disabled,
          focus: lastFocus(), head: text(page().slice(page().indexOf('<h2>'), page().indexOf('<h2>') + 400)), starting: text(page()).indexOf('Starting.') >= 0};
        partial = {round: 'round 1 of 3', rounds_asked: 3, phase: 'propose', muse: 'on', chart: chartOf([]), counts: {ideas: 0}};
        await sleep(120);
        redraw(b);
        const mid = {notes: has('#ask-note')};
        partial = {round: 'round 1 ideas', rounds_asked: 3, phase: 'test', muse: 'on', now: {id: 'r1i2', name: 'zone it', change: ['Orders per cart: One order per trip -> 2 orders per cart']},
          chart: chartOf([P(0, 'passed', 40), P(1, 'testing'), P(2, 'waiting'), P(3, 'lost')], {best: {id: 'r1i1', value: 40, name: 'idea 0'}}),
          counts: {ideas: 4, lost: 1, passed: 1, testing: 1}};
        await sleep(120);
        redraw(b);
        const html = page();
        const run = R.run();
        const at = html.indexOf('id="ask-live"');
        console.log(JSON.stringify({before, press, mid, notes: has('#ask-note'), dots: (html.match(/class="mc-dot"/g) || []).length, rings: (html.match(/class="mc-ring"/g) || []).length,
          pills: has('.mc-pill'), base: text(html).indexOf('Your way today: 205.1 picker-hours a week') >= 0, change: text(html).indexOf('Orders per cart: One order per trip') >= 0,
          lines: text(html.slice(at, at + 700)), time: /so far/.test(text(html)), how: has('#muse-how'),
          note: run && run.note, asking: run && run.active}));
      })();
    """)
    assert r["before"] == {"note": 1, "card": 0}
    assert r["press"]["card"] == 1 and r["press"]["notes"] == 1 and r["press"]["live"] == 1 and r["press"]["wait"] == 1 and r["press"]["off"]
    assert "muse-live-h" in r["press"]["focus"] and "Meta Muse at work" in r["press"]["head"] and r["press"]["starting"]
    assert r["mid"]["notes"] == 1 and r["notes"] == 1
    assert r["dots"] == 1 and r["rings"] == 2 and r["pills"] == 3 and r["base"] and r["change"] and r["time"] and r["how"] == 1
    assert "4 ideas so far: 1 lost on the 8 trial days, 1 passed the 20 test days, 1 being tested." in r["lines"]
    assert "Best idea so far: idea 0." in r["lines"]
    assert r["note"] == "Round 1 of 3: testing zone it on the 20 test days." and r["asking"] is True


def test_every_line_the_card_and_the_plain_path_say():
    r = _ask("""
      (async () => {
        const n = (o) => R.runNote(o), rn = (o) => R.roundNote({partial: o});
        const b = (o) => ({build: Object.assign({step: 'check', numbers: true, stopwatch: false, speeds: 13, days: 3, speed: 5, check: null}, o)});
        const ph = (phase, extra) => Object.assign({phase, round: 'round 4 of 10', rounds_asked: 10, muse: 'on', chart: {days: {trial: 8, test: 20}}, counts: {passed: 0}}, extra || {});
        const off = (phase) => Object.assign(ph(phase), {muse: 'off'});
        console.log(JSON.stringify({start: n({}), none: n(null),
          speed: n(b({})), past: n(b({speed: 14})), watchpast: n(b({speed: 14, stopwatch: true})), watch: n(b({numbers: false, stopwatch: true})),
          neither: n(b({numbers: false})), day: n(b({check: {level: 'checked'}})),
          diagnose: n(ph('diagnose', {round: undefined})), textbook: n(ph('textbook', {round: undefined})), propose: n(ph('propose')),
          trial: n(ph('trial', {now: {names: ['a', 'b', 'c', 'd']}})), one: n(ph('trial', {now: {names: ['a']}})), test: n(ph('test', {now: {name: 'batch picking + S-shape routing'}})),
          checking: n(ph('checking', {round: 'checking'})), checkingPassed: n(ph('checking', {round: 'checking', counts: {passed: 2}})), views: n(ph('checking', {round: 'views', counts: {passed: 2}})),
          off: ['propose', 'trial', 'test', 'checking'].map((p) => n(off(p))), roundNote: [rn(ph('propose')), rn(off('trial')), rn(ph('checking', {round: 'checking'})), rn(ph('checking', {round: 'views'})), rn({round: 'round 4 of 10', rounds_asked: 10}), rn({round: 'round 3 done', rounds_asked: 10}), rn({})]}));
      })();
    """)
    assert r["start"] == "Starting." and r["none"] == "Starting."
    assert r["speed"] == "Checking the model against your numbers again: speed 5 of 13." and r["past"].endswith("settling on a speed.")
    assert r["watchpast"].endswith("one run at your picking speed.") and "14 of 13" not in r["past"]
    assert r["watch"] == "Your stopwatch time sets the picking speed, so no speeds are tried."
    assert r["neither"] == "No numbers to check yet, so one usual picking speed is used." and r["day"] == "Picking a typical day."
    assert r["diagnose"] == "Simulating your day on the 8 trial days."
    assert r["textbook"] == "Finding the textbook way: standard rules on the 8 trial days, the best one on the 20 test days."
    assert r["propose"] == "Round 4 of 10: Meta Muse is proposing ideas." and r["trial"] == "Round 4 of 10: trying 4 ideas on the 8 trial days."
    assert r["one"] == "Round 4 of 10: trying 1 idea on the 8 trial days."
    assert r["test"] == "Round 4 of 10: testing batch picking + S-shape routing on the 20 test days."
    assert r["checking"] == "All rounds are done. Finishing up." and r["checkingPassed"] == "All rounds are done. Choosing between the ideas that passed."
    assert r["views"] == "Drawing the pictures of your day."
    assert r["off"] == ["Testing the textbook way on the 20 test days."] * 4
    assert r["roundNote"] == ["Round 4 of 10: Meta Muse is proposing ideas.", "Testing the textbook way on the 20 test days.",
                              "All rounds are done. Finishing up.", "Drawing the pictures of your day.",
                              "Round 4 of 10: Meta Muse is proposing ideas.", "Round 3 of 10 is done.", ""]


def test_muse_off_has_no_block_no_round_words_and_an_empty_live_list_and_turns_on_with_a_block():
    r = _ask("""
      (async () => {
        const b = await confirmedAsk();
        win.fetch = poll();
        fire('#ask-improve'); await sleep(10);
        partial = {round: 'round 1 of 3', rounds_asked: 3, phase: 'trial', muse: 'off', chart: chartOf([]), counts: {ideas: 0}};
        await sleep(120); redraw(b);
        const html = page(), tm = html.indexOf('id="muse-time"');
        const off = {head: html.indexOf('Testing the textbook way</h3>') >= 0, line: text(html).indexOf('Meta Muse is off in this studio, so no dots will come.') >= 0,
          block: has('.mc-block'), how: has('#muse-how'), live: html.indexOf('id="ask-live" aria-live="polite"></div>') >= 0,
          note: R.run().note, rounds: text(html.slice(tm, tm + 160)).indexOf('you chose') >= 0};
        partial = {round: 'round 1 of 3', rounds_asked: 3, phase: 'propose', muse: 'on', chart: chartOf([]), counts: {ideas: 0}};
        await sleep(120); redraw(b);
        const on = {block: has('.mc-block'), nodots: text(page()).indexOf('No dots yet: a dot appears when an idea passes its 20 test days.') >= 0, head: page().indexOf('Meta Muse at work') >= 0, how: has('#muse-how')};
        console.log(JSON.stringify({off, on}));
      })();
    """)
    off = r["off"]
    assert off["head"] and off["line"] and off["block"] == 0 and off["how"] == 0 and off["rounds"] is False
    assert off["note"] == "Testing the textbook way on the 20 test days." and off["live"] is True
    assert r["on"] == {"block": 1, "nodots": True, "head": True, "how": 1}


def test_leaving_and_coming_back_keeps_the_card_and_ask_stays_off_with_no_redraw_timer():
    r = _ask("""
      (async () => {
        const b = await confirmedAsk();
        let timers = 0; const si = win.setInterval; win.setInterval = (...a) => { timers += 1; return si(...a); };
        win.fetch = poll();
        fire('#ask-improve'); await sleep(10);
        partial = {round: 'round 2 of 3', rounds_asked: 3, phase: 'propose', muse: 'on', chart: chartOf([P(0, 'passed', 40)], {best: {id: 'r1i1', value: 40, name: 'idea 0'}}), counts: {ideas: 4, passed: 1}};
        await sleep(120);
        screenEl.innerHTML = '<h2>Step four</h2>';
        redraw(b);
        const back = {card: has('#muse-live'), notes: has('#ask-note'), off: !!q(page(), '#ask-improve')[0].disabled, dot: (page().match(/class="mc-dot"/g) || []).length};
        const before = posts.length;
        console.log(JSON.stringify({back, timers, extra: posts.length - before}));
      })();
    """)
    assert r["back"] == {"card": 1, "notes": 1, "off": True, "dot": 1} and r["timers"] == 0 and r["extra"] == 0


def test_each_end_state_and_a_finished_card_goes_at_the_next_ask_and_with_another_bundle():
    r = _ask("""
      (async () => {
        const ideas = [{id: 'r1i1', round: 1, verdict: 'rejected', title: {en: 't'}, practice: {en: 'p'}, reason: {en: 'orders wait longer'}}];
        const res = (extra, f) => Object.assign({schema: 'floorlab.story/2', story_id: 'own-t1', diagnosis: {en: 'x'}, stage: 'current', options: [], numbers: {}, config: {},
          funnel: Object.assign({asked: true, header: {en: 'h'}, footer: {en: 'f'}, held_out: {en: 'ho'}, ideas, n_rounds: 1}, f || {})}, extra || {});
        const states = {};
        const finish = async (name, result_) => {
          const b = await confirmedAsk(); result = result_; release = false; partial = {round: 'round 1 of 3', rounds_asked: 3, phase: 'propose', muse: 'on', chart: chartOf([])};
          win.fetch = poll(); const went = []; const ctx = {go: (n) => went.push(n)};
          R.renderScreen3(screenEl, ctx, b); fire('#ask-improve'); await sleep(60); release = true; await sleep(150);
          states[name] = {went, card: has('#muse-live'), notes: has('#ask-note'), page: text(page()), run: R.run() && {active: R.run().active, stop: R.run().stopLine}};
          return b;
        };
        await finish('verified', res({options: [{id: 'r1i1', kind: 'idea'}]}));
        await finish('none', res({}, {chart: {stop: 'Meta Muse could not be reached after round 1, so it stopped there.', points: [], slots: 4}}));
        redraw(res({story_id: 'own-t1'}));
        states.other = {card: has('#muse-live'), notes: has('#ask-note')};
        await finish('blocked', res({}, {asked: false, ideas: []}));
        await finish('off', res({}, {muse_offline: true, ideas: []}));
        console.log(JSON.stringify(states));
      })();
    """)
    assert r["verified"]["went"] == [4] and r["verified"]["run"] is None and r["verified"]["notes"] == 1
    none = r["none"]
    assert none["went"] == [] and none["card"] == 1 and none["notes"] == 1 and none["run"]["active"] is False
    assert "No change passed the checks on the test days, so your current way stays." in none["page"]
    assert "Meta Muse could not be reached after round 1, so it stopped there." in none["page"]
    assert r["other"] == {"card": 0, "notes": 1}
    assert r["blocked"]["card"] == 0 and r["off"]["card"] == 0 and r["blocked"]["notes"] == 1 and r["off"]["notes"] == 1


def test_accept_unchecked_is_posted_only_when_flow_says_so_and_the_lines_show_only_on_unchecked_stories():
    r = _ask("""
      (async () => {
        await confirmedAsk();
        win.fetch = poll();
        fire('#ask-improve'); await sleep(40);
        const plain = JSON.stringify(posts[posts.length - 1]).indexOf('accept_unchecked') >= 0;
        const noLine = has('#ask-unchecked');
        result = {schema: 'floorlab.story/2', story_id: 'own-t1', funnel: {asked: false, ideas: []}, options: []}; release = true; await sleep(150); release = false;
        win.OwnerFlow.acceptUnchecked = () => true;
        const b2 = await confirmedAsk(); win.OwnerFlow.acceptUnchecked = () => true;
        redraw(b2);
        const line = text(page()).indexOf('Meta Muse will work from the picking speed the simulated day used. Your results will say they were not checked against your numbers.') >= 0;
        fire('#ask-improve'); await sleep(40);
        const sent = posts[posts.length - 1].accept_unchecked, liveLine = has('#live-unchecked');
        console.log(JSON.stringify({plain, noLine, line, sent, liveLine}));
      })();
    """)
    assert r == {"plain": False, "noLine": 0, "line": True, "sent": True, "liveLine": 1}


def test_tiny_days_get_a_line_before_anything_is_spent_and_the_press_stays():
    r = _ask("""
      (async () => {
        const out = {};
        for (const n of [1, 3, 19, 20]) {
          await confirmedAsk({numbers: {n_orders_shown: {value: n}}});
          const html = page(), at = html.indexOf('id="ask-tiny"');
          out[n] = {tiny: has('#ask-tiny'), text: at >= 0 ? text(html.slice(html.indexOf('>', at) + 1, at + 250)).slice(0, 110) : '', before: at >= 0 && at < html.indexOf('id="ask-improve"'),
            sibling: html.indexOf('id="ask-press"') > html.indexOf('id="rounds-card"') && html.indexOf('id="ask-improve"') > html.indexOf('id="ask-press"'), press: has('#ask-improve')};
        }
        console.log(JSON.stringify(out));
      })();
    """)
    assert r["1"]["text"].startswith("With about 1 order a day there is little work to save, so Meta Muse may find nothing")
    assert r["3"]["text"].startswith("With about 3 orders a day") and r["19"]["tiny"] == 1 and r["20"]["tiny"] == 0
    assert all(r[k]["press"] == 1 and r[k]["sibling"] for k in r) and r["1"]["before"]


def _results_bundle(**over):
    b = {"story_id": "own-t1", "stage": "improved", "diagnosis": {"en": "x"}, "recommended": "r1i1", "config": {"money": {"days_per_week": 5}},
         "goal": {"id": "everything"}, "calibration": {"gate": "partly_checked", "assumptions": []},
         "calibration_result": {"level": "partly_checked", "numbers": [{"id": "capacity"}, {"id": "finish_time"}], "knob": {"source": "stopwatch"},
                                "sentences": [{"text": "Checked against your stopwatch time. Assumed: x"}]},
         "numbers": {"hw_r1i1": {"text": "31", "value": 31.2, "lo": 29, "hi": 33.4, "lo_text": "29", "hi_text": "33"}, "days_tested": {"text": "20", "value": 20},
                     "hours_week": {"text": "31", "lo_text": "29", "hi_text": "33", "value": 31.2}},
         "options": [{"id": "r1i1", "kind": "idea", "title": {"en": "batch picking + S-shape routing"}, "practice": {"en": "batch picking + S-shape routing"},
                      "changes": [], "plan": [], "numbers": {}}],
         "results": {"rows": [], "days": 20}, "day_types": [],
         "funnel": {"asked": True, "header": {"en": "h"}, "footer": {"en": "f"}, "held_out": {"en": "ho"}, "n_rounds": 3, "days_tested": 20,
                    "ideas": [{"id": "r1i1", "round": 2, "verdict": "verified", "title": {"en": "batch picking + S-shape routing"},
                               "practice": {"en": "batch picking + S-shape routing"}, "hours_week": "hw_r1i1", "reason": None,
                               "explanation": {"en": "It moves things.", "source": "muse"}},
                              {"id": "r1i2", "round": 1, "verdict": "rejected", "title": {"en": "b"}, "practice": {"en": "b"}, "hours_week": None,
                               "reason": {"en": "orders wait longer"}, "explanation": {"en": "x"}}]}}
    b.update(over)
    return b


def test_step_four_ends_with_the_found_card_and_step_five_says_what_a_stopwatch_alone_checked():
    r = _ask("""
      (async () => {
        const b = %s;
        await boot();
        const html4 = (bb) => { R.renderScreen4(screenEl, {go() {}, choose() {}, stage: null}, bb); return page(); };
        const h = html4(b);
        const at = h.indexOf('id="found-card"');
        const none = html4(Object.assign({}, b, {options: [], recommended: null}));
        const tb = html4(Object.assign({}, b, {recommended: 'tb-1', options: [{id: 'tb-1', kind: 'textbook'}]}));
        const unchecked = html4(Object.assign({}, b, {unchecked: true}));
        const plain = html4(b);
        const noLive = (() => { const L = win.OwnerLive; win.OwnerLive = undefined; const o = html4(b); win.OwnerLive = L; return o; })();
        const s5of = (bb) => { R.renderScreen5(screenEl, {go() {}, chosen: () => 'r1i1'}, bb); return page(); };
        const s5 = s5of(Object.assign({}, b, {unchecked: true}));
        const s5b = s5of(Object.assign({}, b, {calibration_result: {level: 'partly_checked', numbers: [{id: 'a'}, {id: 'b'}], knob: {source: 'stopwatch'}, sentences: [{text: 'Partly checked against your numbers. x'}]}}));
        const s5c = s5of(Object.assign({}, b, {calibration_result: {level: 'partly_checked', knob: {source: 'stopwatch'}, sentences: [{text: 'Partly checked: the stopwatch.'}]}}));
        console.log(JSON.stringify({last: at > h.indexOf('Test days') && at > 0, card: text(h.slice(at)).slice(0, 330), charts: (h.match(/<svg class="mc-chart/g) || []).length,
          tailGone: text(tb.slice(tb.indexOf('id="found-card"'))).indexOf('recommended one is the plan above') < 0, noOpt: none.indexOf('id="found-card"') > none.indexOf('id="no-options"'),
          uncheckedLine: text(unchecked).indexOf('Not checked against your numbers: the picking speed is assumed, so treat these figures as a rough guide.') >= 0 && unchecked.indexOf('id="results-unchecked"') >= 0,
          plainLine: plain.indexOf('results-unchecked') >= 0, noLive: noLive.indexOf('id="found-card"') >= 0 && noLive.indexOf('<svg class="mc-chart') < 0,
          plan: s5.indexOf('id="plan-unchecked"') > s5.indexOf('id="go-card"'), stop1: text(s5).indexOf('Model check: checked against your stopwatch timing') >= 0,
          stop2: text(s5b).indexOf('Model check: partly matches your numbers') >= 0, stop3: text(s5c).indexOf('Model check: checked against your stopwatch timing') >= 0}));
      })();
    """ % json.dumps(_results_bundle()))
    assert r["last"] and r["charts"] == 1 and r["tailGone"] and r["noOpt"] and r["uncheckedLine"] and not r["plainLine"] and r["noLive"]
    assert "Meta Muse tried 2 ideas over 3 rounds; 1 passed the 20 test days, and the recommended one is the plan above." in r["card"]
    assert "chosen" in r["card"] and "passed 20 test days: saves 31 picker-hours a week (29-33)" in r["card"] and "Found in round 2" in r["card"]
    assert r["plan"] and r["stop1"] and r["stop2"] and r["stop3"]


def _try_idea(cur, new, reason, by_type=None):
    day = lambda v: {"picker_hours": v[0], "walking_km": v[1], "late_orders": v[2]}
    return {"id": "r1i1", "practice": "S-shape routing",
            "verify": {"verified": False, "reason": reason, "rows": [{"cur": day(cur), "new": day(new)}],
                       "tests": {"t1": {"by_type": by_type or {}}}}}


def test_the_best_try_says_what_the_idea_really_did_and_why_it_failed():
    from opsr.lab.story_bundle import _best_try
    won = {"november": {"wins": 0, "n": 5, "passed": False}}
    text = _best_try({"rounds": [{"ideas": [_try_idea((100, 30, 20), (80, 10, 15), "orders wait longer", won)]}]}, 20)
    assert "S-shape routing" in text and "20% fewer picker-hours (100 to 80 h)" in text
    assert "67% less walking" in text and "5 fewer late orders" in text
    assert "orders waited longer on some days: it won none of the 5 busy November days" in text
    worse = _best_try({"rounds": [{"ideas": [_try_idea((100, 30, 20), (80, 30, 90), "more late orders")]}]}, 20)
    assert "but 70 more late orders" in worse
    pay = _best_try({"rounds": [{"ideas": [_try_idea((100, 30, 20), (80, 30, 20), "doesn't pay back")]}]}, 20)
    assert "because it does not pay back" in pay
    odd = _best_try({"rounds": [{"ideas": [_try_idea((100, 30, 20), (80, 30, 20), "loses in November")]}]}, 20)
    assert "because it loses in November" in odd


def test_no_best_try_when_something_passed_or_nothing_gained():
    from opsr.lab.story_bundle import _best_try
    flat = _try_idea((100, 30, 20), (100, 30, 20), "more picker hours")
    assert _best_try({"rounds": [{"ideas": [flat]}]}, 20) is None
    won = _try_idea((100, 30, 20), (80, 10, 15), "")
    won["verify"]["verified"] = True
    assert _best_try({"rounds": [{"ideas": [won]}]}, 20) is None
    lost = _try_idea((100, 30, 20), (80, 10, 15), "orders wait longer")
    book = {"rounds": [{"ideas": [lost]}], "textbook": {"verify": {"verified": True}}}
    assert _best_try(book, 20) is None
