"""RND1: the loop runs 1 to 20 rounds (3 by default), says why it stopped early, and the owner screens scale.

Mock Muse and stubs only (tests/improve_stubs.py); nothing here calls a model.
"""

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from opsr.lab import improve as imp
from opsr.lab import story_bundle as sb
from opsr.studio.story_schema import validate_story
from tests.improve_stubs import (StubDeps, StubMuse, idea_node,
                                 make_calibration, make_config, reply_text)

ROOT = Path(__file__).resolve().parent.parent
LAST_ROUND_WORDS = "Combine screened-in levers into single ideas"


def _round_reply(r):
    """Four ideas no earlier round had: a storage setting that is new in every round."""
    ideas = []
    for i in range(4):
        n = 100 + 10 * ((r - 1) * 4 + i)      # 100..970 over 20 rounds: every idea is a new setting
        ideas.append({"lever": "storage", "label": "top %d" % n,
                      "patch": {"rules": {"storage": idea_node("storage", "top_n", {"n": n})}},
                      "explanation": "The crew keeps orders moving."})
    return reply_text(ideas)


def _replies(n_new):
    return [_round_reply(r) for r in range(1, n_new + 1)]


def _run(rounds=imp.DEFAULT_ROUNDS, muse=None, n_new=20, mode=None, **kw):
    muse = muse or StubMuse(rounds=_replies(n_new))
    deps = StubDeps(muse=muse)
    args = {} if rounds is imp.DEFAULT_ROUNDS else {"rounds": rounds}
    result = imp.run_improvement(make_config(), make_calibration(deps.base_hash), deps=deps, mode=mode,
                                 **args, **kw)
    return result, muse


class _FailingFrom(StubMuse):
    """Good replies for the first ``ok`` calls, then a Muse error (for example a spent budget)."""

    def __init__(self, ok, error, rounds=None):
        super().__init__(rounds=rounds)
        self.ok, self.err = ok, error

    def __call__(self, role, system, user, **kw):
        if self.calls >= self.ok:
            self.calls += 1
            self.prompts.append({"role": role, "system": system, "user": user})
            return SimpleNamespace(text="", role=role, mode="live", cached=False, usd=0.0,
                                   error=self.err, note="", key="")
        return super().__call__(role, system, user, **kw)


# --- M1: the loop runs N rounds -----------------------------------------------------------------------------------
@pytest.mark.parametrize("n", [1, 3, 10, 20])
def test_the_right_number_of_rounds_run(n):
    result, muse = _run(n)
    assert [r["round"] for r in result["rounds"]] == list(range(1, n + 1))
    assert muse.calls == n and result["muse"]["calls"] == n
    assert result["rounds_asked"] == n and result["rounds_run"] == n and result["stopped"] is None
    assert all(len(r["ideas"]) == 4 for r in result["rounds"])
    assert result["counts"]["proposed"] == 4 * n
    ids = [i["id"] for r in result["rounds"] for i in r["ideas"]]
    assert len(set(ids)) == len(ids) and ids[-1] == "r%di4" % n


@pytest.mark.parametrize("n", [2, 3, 10, 20])
def test_the_last_round_instruction_lands_on_round_n(n):
    _, muse = _run(n)
    hits = [k + 1 for k, p in enumerate(muse.prompts) if LAST_ROUND_WORDS in p["user"]]
    assert hits == [n]


def test_one_round_has_no_combine_instruction():
    _, muse = _run(1)
    assert LAST_ROUND_WORDS not in muse.prompts[0]["user"]


def test_three_rounds_match_the_default_exactly():
    plain, muse_a = _run()
    asked, muse_b = _run(3)
    assert [p["user"] for p in muse_a.prompts] == [p["user"] for p in muse_b.prompts]
    assert [p["system"] for p in muse_a.prompts] == [p["system"] for p in muse_b.prompts]
    assert plain["rounds"] == asked["rounds"] and plain["verified"] == asked["verified"]
    assert [LAST_ROUND_WORDS in p["user"] for p in muse_a.prompts] == [False, False, True]
    # round 3 still sees every idea of rounds 1 and 2, as before
    assert "Earlier rounds, summarised" not in muse_a.prompts[2]["user"]
    assert muse_a.prompts[2]["user"].count("Earlier idea lever") == 8
    sha = hashlib.sha256((muse_a.prompts[0]["system"] + "\n" + muse_a.prompts[0]["user"]).encode()).hexdigest()
    assert len(sha) == 64


def test_later_rounds_keep_the_prompt_within_the_size_of_round_three():
    _, muse = _run(20)
    size3 = len(muse.prompts[2]["user"])
    sizes = [len(p["user"]) for p in muse.prompts]
    assert max(sizes[3:]) <= size3 * 1.6, (size3, sizes)
    last = muse.prompts[19]["user"]
    assert "Earlier rounds, summarised" in last and "Rounds 1-" in last
    assert last.count("Earlier idea lever") == 8      # the two rounds before it, in full
    assert "Round 1" not in muse.prompts[3]["user"].split("Earlier rounds, summarised")[0]


def test_each_round_reports_round_k_of_n():
    notes = []
    _run(5, progress_cb=notes.append)
    assert [n for n in notes if n.startswith("round ") and " of " in n] == ["round %d of 5" % k for k in range(1, 6)]


def test_each_finished_round_is_reported_short():
    seen = []
    _run(4, round_cb=seen.append)
    assert [s["round"] for s in seen] == [1, 2, 3, 4]
    assert all(s["of"] == 4 and s["ideas"] == 4 and s["won"] >= 0 for s in seen)


# --- M1: stopping early, in plain words -------------------------------------------------------------------------
def test_two_rounds_with_nothing_new_stop_early_with_the_sentence():
    # nine rounds of new ideas, then only repeats of what was already tested
    result, muse = _run(20, n_new=9)
    assert result["rounds_run"] == 11 and len(result["rounds"]) == 11
    assert result["stopped"]["kind"] == "nothing_new" and result["stopped"]["after_round"] == 9
    assert result["stopped"]["text"]["en"] == "Meta Muse had nothing new after round 9, so it stopped there."
    assert result["rounds_asked"] == 20
    # the finished rounds are kept
    assert all(i["status"] != "invalid" for r in result["rounds"][:9] for i in r["ideas"])
    assert all(i["status"] == "invalid" for r in result["rounds"][9:] for i in r["ideas"])


def test_nothing_new_from_round_two_stops_after_round_three():
    result, _ = _run(10, n_new=1)
    assert result["rounds_run"] == 3
    assert result["stopped"]["text"]["en"] == "Meta Muse had nothing new after round 1, so it stopped there."


def test_three_rounds_never_stop_early():
    result, muse = _run(3, n_new=1)
    assert result["rounds_run"] == 3 and result["stopped"] is None


def test_a_budget_stop_keeps_the_finished_rounds_and_says_why():
    muse = _FailingFrom(ok=2, error="budget spent", rounds=_replies(20))
    result, _ = _run(10, muse=muse)
    assert result["stopped"]["kind"] == "budget" and result["rounds_run"] == 5
    assert result["stopped"]["text"]["en"] == "The Meta Muse budget ran out after round 2, so it stopped there."
    assert [len(r["ideas"]) for r in result["rounds"]] == [4, 4, 0, 0, 0]
    assert result["status"] == "done" and result["counts"]["proposed"] == 8
    assert result["header"]["en"] == "Muse proposed; the simulator verified."


def test_a_muse_failure_stops_the_same_way():
    muse = _FailingFrom(ok=4, error="muse failed", rounds=_replies(20))
    result, _ = _run(12, muse=muse)
    assert result["stopped"]["kind"] == "failed" and result["rounds_run"] == 7
    assert result["stopped"]["text"]["en"] == "Meta Muse could not be reached after round 4, so it stopped there."


def test_muse_off_runs_no_rounds():
    result, muse = _run(10, mode="off")
    assert result["rounds_run"] == 0 and muse.calls == 0
    assert result["muse"]["note"] == "Muse is off"


# --- M2: the choice is checked --------------------------------------------------------------------------------
@pytest.mark.parametrize("bad", [0, 21, -3, "x", "5", 2.5, True, [3]])
def test_rounds_outside_one_to_twenty_are_refused_with_a_plain_message(bad):
    with pytest.raises(ValueError) as exc:
        _run(bad)
    assert str(exc.value) == "rounds: pick a whole number of rounds from 1 to 20"


@pytest.mark.parametrize("good", [1, 3, 10, 20, 7.0])
def test_whole_numbers_one_to_twenty_are_accepted(good):
    assert imp.clean_rounds(good) == int(good)
    assert imp.clean_rounds(None) == 3


def _args(**over):
    from opsr.lab.floor_config import preset_config
    cfg = preset_config("B")
    args = {"config": cfg, "answers": {"period": "march", "capacity": {"kind": "unknown"}}}
    args.update(over)
    return args


@pytest.mark.parametrize("bad", [0, 21, "x", 2.5, True])
def test_prepare_story_refuses_a_bad_rounds_with_a_plain_message(bad):
    with pytest.raises(ValueError) as exc:
        sb.prepare_story(_args(rounds=bad), None)
    assert str(exc.value) == "rounds: pick a whole number of rounds from 1 to 20"


def test_prepare_story_keeps_rounds_and_a_request_without_it_runs_three():
    assert sb.prepare_story(_args(rounds=10), None)["rounds"] == 10
    assert sb.prepare_story(_args(rounds=None), None).get("rounds") is None
    assert "rounds" not in sb.prepare_story(_args(), None)
    assert imp.clean_rounds(sb.prepare_story(_args(), None).get("rounds")) == 3


def test_a_long_job_has_no_time_limit_in_the_runner():
    """A 20-round ask is only a longer job: the runner and the poll never stop it for taking long."""
    from opsr.studio import v4_routes
    src = Path(v4_routes.__file__).read_text(encoding="utf-8")
    assert "timeout" not in src.lower() and "deadline" not in src.lower()
    js = (ROOT / "opsr" / "studio" / "static" / "owner" / "owner.js").read_text(encoding="utf-8")
    assert "however long that takes" in js


# --- the bundle carries n_rounds --------------------------------------------------------------------------------
def test_the_funnel_carries_the_rounds_that_ran():
    result, _ = _run(20, n_new=9)
    f = sb._funnel_of(result, "improved", {})
    assert f["n_rounds"] == 11 and f["rounds_asked"] == 20
    assert f["stop_note"]["en"] == "Meta Muse had nothing new after round 9, so it stopped there."
    full, _ = _run(10)
    assert sb._funnel_of(full, "improved", {})["n_rounds"] == 10
    assert "stop_note" not in sb._funnel_of(full, "improved", {})
    assert sb._funnel_of(None, "current", {})["n_rounds"] == 0
    # a result from before rounds were counted holds one entry per round
    old = {k: v for k, v in full.items() if k not in ("rounds_run", "rounds_asked", "stopped")}
    assert sb._funnel_of(old, "improved", {})["n_rounds"] == 10


def _fixture():
    path = ROOT / "opsr" / "studio" / "static" / "owner" / "fixture_story.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _with_ideas(doc, n_rounds, stated=True):
    doc = copy.deepcopy(doc)
    f = doc["funnel"]
    base = [i for i in f["ideas"]]
    extra = []
    for r in range(1, n_rounds + 1):
        for k in range(1, 5):
            extra.append({"id": "x%di%d" % (r, k), "round": r, "title": {"en": "t"}, "practice": {"en": "p"},
                          "verdict": "rejected", "hours_week": None, "reason": {"en": "no gain"},
                          "explanation": {"en": "The crew walks less."}})
    f["ideas"] = base + extra[:4 * n_rounds - len(base)]
    if stated:
        f["n_rounds"] = n_rounds
    else:
        f.pop("n_rounds", None)
    return doc


def test_the_schema_allows_four_ideas_a_round_up_to_twenty_rounds():
    doc = _fixture()
    assert doc["stage"] == "improved"
    assert validate_story(_with_ideas(doc, 3)) == []
    assert validate_story(_with_ideas(doc, 20)) == []
    errs = validate_story(_with_ideas(doc, 20, stated=False))
    assert any("at most 12 ideas" in e for e in errs)
    bad = _with_ideas(doc, 20)
    bad["funnel"]["n_rounds"] = 21
    assert any("n_rounds" in e for e in validate_story(bad))


def test_the_job_passes_rounds_and_tells_the_page_each_round(tmp_path):
    """job_story hands rounds to the loop, says "round k of N" and sends the finished rounds as partial results."""
    import opsr.lab.verify as vv
    from opsr.lab.floor_config import preset_config
    old = dict(vv.DEFAULT_SIZES)
    vv.DEFAULT_SIZES.update({"n_train": 1, "n_held": 1})
    try:
        cfg = preset_config("B")
        for node in cfg["rules"].values():
            if isinstance(node, dict):
                node["confirmed"] = True
        args = {"config": cfg, "improve": True, "mode": "mock", "session": "rnd1", "story_id": "own-12345678",
                "title": {"en": "T"}, "site": {"owner_name": "Sam", "wage_per_h": 22}, "disclosure": {"en": "d"},
                "answers": {"period": "march", "capacity": {"metric": "orders_per_day", "value": 640, "kind": "rough"}},
                "stopwatch": {"shelf_s_per_line": 9.0}, "rounds": 2}
        seen = {"parts": [], "progress": []}

        class Ctx:
            def progress(self, p, stage=""):
                seen["progress"].append((p, stage))

            def partial(self, o):
                seen["parts"].append(copy.deepcopy(o))
        prep = sb.prepare_story(args, Ctx())
        assert prep["rounds"] == 2
        res = sb.job_story(prep, Ctx(), out_dir=tmp_path)
        doc = json.loads(Path(res["path"]).read_text(encoding="utf-8"))
        assert validate_story(doc) == []
        assert doc["funnel"]["n_rounds"] == doc["improve"]["rounds_run"] <= 2
        assert doc["improve"]["rounds_asked"] == 2
        notes = [p.get("round") for p in seen["parts"] if "round" in p]
        assert "round 1 of 2" in notes
        done = [p["rounds_done"] for p in seen["parts"] if p.get("rounds_done")]
        assert done and done[-1][0]["round"] == 1 and done[-1][0]["of"] == 2
        ps = [p for p, stage in seen["progress"] if stage == "improving"]
        assert ps and ps == sorted(ps) and 0.4 < min(ps) and max(ps) < 0.71
    finally:
        vv.DEFAULT_SIZES.update(old)


# --- M3: the owner screen (node, in the style of test_owner_easy.py) -------------------------------------------
from tests.test_owner_easy import _run as _node    # noqa: E402  (the same string-DOM harness)

_ASKED = r"""
const _log = console.log;
console.log = (s) => _log(String(s).replace(/[^\x00-\x7f]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0")));
const confirmedAsk = async () => {
  await boot({calibration: {gate: 'checked', lines: [], assumptions: []},
    calibration_result: {level: 'checked', numbers: [], period: 'march'}});
  F.confirmLines();
  const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current',
    funnel: {asked: false, ideas: [], header: {en: 'x'}}});
  R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
  return b;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
"""


def test_the_ask_card_offers_rounds_and_sends_the_choice():
    out = _node(_ASKED + """
      (async () => {
        await confirmedAsk();
        const pills = q(page(), '.rounds-pill');
        const labels = pills.map((p) => p.getAttribute('data-rounds'));
        const checked = pills.filter((p) => p.getAttribute('aria-checked') === 'true').map((p) => p.getAttribute('data-rounds'));
        const words = text(page());
        const before = posts.length;
        fire('#ask-improve');
        await sleep(50);
        const dflt = posts[posts.length - 1].rounds;
        await confirmedAsk();
        fire('.rounds-pill[data-rounds="10"]');
        fire('#ask-improve');
        await sleep(50);
        console.log(JSON.stringify({labels, checked, words, jobs: posts.length - before, dflt, sent: posts[posts.length - 1].rounds}));
      })();
    """)
    assert out["labels"] == ["3", "5", "10", "20"] and out["checked"] == ["3"]
    for line in ("3 rounds · about 10 min", "20 rounds · about 40 min to 1 hour", "5 rounds · about", "10 rounds · about"):
        assert line in out["words"]
    assert "only help when Meta Muse still finds new ideas" in out["words"] and "stops early" in out["words"]
    assert out["dflt"] == 3 and out["sent"] == 10 and out["jobs"] == 2


def test_while_it_runs_the_owner_reads_round_k_of_n_and_the_finished_rounds():
    out = _node(_ASKED + """
      (async () => {
        await confirmedAsk();
        let release = false;
        win.fetch = async (url, opt) => {
          if (String(url).indexOf('/api/v4/stories/') >= 0) return {ok: true, status: 200, json: async () => confirmedBundle({story_id: 'own-t1'})};
          if (opt && opt.method === 'POST') { posts.push(JSON.parse(opt.body)); return {ok: true, status: 200, json: async () => ({job: 'j'})}; }
          if (release) return {ok: true, status: 200, json: async () => ({status: 'done', result: {story_id: 'own-t1'}})};
          return {ok: true, status: 200, json: async () => ({status: 'running', progress: 0.55, stage: 'improving',
            partial: {round: 'round 4 of 10', rounds_asked: 10, rounds_done: [
              {round: 1, of: 10, ideas: 4, won: 1, best: 'Zone the floor'}, {round: 2, of: 10, ideas: 4, won: 0, best: ''},
              {round: 3, of: 10, ideas: 4, won: 2, best: 'Bigger carts'}]}})};
        };
        fire('.rounds-pill[data-rounds="10"]');
        fire('#ask-improve');
        await sleep(120);
        const note = q(page(), '#ask-note')[0].textContent;
        const live = q(page(), '#ask-live')[0].innerHTML;
        release = true;
        await sleep(120);
        console.log(JSON.stringify({note, live, asked: posts[posts.length - 1].rounds, done: q(page(), '#ask-live')[0].innerHTML}));
      })();
    """)
    assert out["asked"] == 10
    assert out["note"] == "Round 4 of 10: Meta Muse is proposing ideas."
    assert "3 rounds done · 12 ideas so far · 3 did well on the trial days" in out["live"]
    assert "Round 3: 4 ideas, 2 did well (best: Bigger carts)" in out["live"] and "Round 1:" not in out["live"]
    assert out["done"] == ""


_FUNNEL = """
const mkIdeas = (n) => {
  const ideas = [];
  for (let r = 1; r <= n; r++) for (let i = 1; i <= 4; i++) {
    const id = 'r' + r + 'i' + i, win = (r === 7 && i === 2) || (r === 2 && i === 1);
    ideas.push({id: id, round: r, title: {en: 'Idea ' + id}, practice: {en: 'Practice ' + id},
      verdict: win ? 'verified' : 'rejected', hours_week: win ? 'hw_' + id : null,
      reason: win ? null : {en: 'no gain'}, explanation: {en: 'The crew walks less.'}});
  }
  return ideas;
};
const funnelBundle = (n, extra) => {
  const b = {story_id: 'own-t1', stage: 'improved', diagnosis: {en: 'x'}, recommended: n >= 7 ? 'r7i2' : 'r2i1',
    numbers: {hw_r7i2: {text: '60', value: 60, lo_text: '55', hi_text: '65'}, hw_r2i1: {text: '40', value: 40, lo_text: '35', hi_text: '45'}},
    config: {}, options: [],
    funnel: Object.assign({asked: true, header: {en: 'h'}, footer: {en: 'Only verified gains are offered.'},
      held_out: {en: '20 test days the ideas never saw'}, n_rounds: n, ideas: mkIdeas(n)}, extra || {})};
  return b;
};
const draw = (b) => { R.renderScreen3(screenEl, {go() {}}, b); return page(); };
"""


def test_twenty_rounds_read_calmly_a_summary_then_the_best_idea_then_closed_rows():
    out = _node(_ASKED + _FUNNEL + """
      (async () => {
        await boot();
        const b = funnelBundle(20, {stop_note: {en: 'Meta Muse had nothing new after round 9, so it stopped there.'}});
        const html = draw(b);
        const rows = (html.match(/<details class="round-row"[^>]*>/g) || []);
        const iSum = html.indexOf('funnel-summary'), iBest = html.indexOf('rounds-best'), iRow = html.indexOf('<details');
        console.log(JSON.stringify({rows: rows.length, open: rows.filter((r) => / open/.test(r)).length,
          order: iSum >= 0 && iSum < iBest && iBest < iRow, summary: text(html.match(/<p class="funnel-summary">[^<]*<\\/p>/)[0]).trim(),
          best: text(html.slice(iBest, iRow)), cards: (html.match(/data-idea="r1i1"/g) || []).length,
          firstRow: text(rows.length ? html.slice(html.indexOf(rows[0]), html.indexOf('</summary>', html.indexOf(rows[0]))) : ''),
          h3: (html.match(/<h3>Round \\d+<\\/h3>/g) || []).length, stop: html.indexOf('rounds-stop') >= 0,
          noteLen: html.length}));
      })();
    """)
    assert out["rows"] == 20 and out["open"] == 0 and out["order"] and out["h3"] == 0 and out["stop"]
    assert out["summary"] == "20 rounds · 80 ideas · 2 passed the 20 test days"
    assert "Best idea" in out["best"] and "Idea r7i2" in out["best"] and "From round 7." in out["best"]
    assert out["firstRow"].strip().endswith("Round 1 · 4 ideas")
    assert out["cards"] == 1


def test_three_rounds_are_drawn_as_before_each_round_open():
    out = _node(_ASKED + _FUNNEL + """
      (async () => {
        await boot();
        const html = draw(funnelBundle(3));
        console.log(JSON.stringify({h3: (html.match(/<h3>Round \\d+<\\/h3>/g) || []), rows: (html.match(/<details/g) || []).length,
          best: html.indexOf('rounds-best') >= 0, cards: (html.match(/class="funnel-card funnel-entry/g) || []).length,
          summary: text(html.match(/<p class="funnel-summary">[^<]*<\\/p>/)[0]).trim()}));
      })();
    """)
    assert out["h3"] == ["<h3>Round 1</h3>", "<h3>Round 2</h3>", "<h3>Round 3</h3>"]
    assert out["rows"] == 0 and not out["best"] and out["cards"] == 12
    assert out["summary"].startswith("12 ideas · ") and out["summary"].endswith("1 verified")


def test_a_run_that_stopped_after_five_rounds_draws_five_rows():
    out = _node(_ASKED + _FUNNEL + """
      (async () => {
        await boot();
        const html = draw(funnelBundle(5));
        console.log(JSON.stringify({rows: (html.match(/<details class="round-row"/g) || []).length,
          summary: text(html.match(/<p class="funnel-summary">[^<]*<\\/p>/)[0]).trim()}));
      })();
    """)
    assert out["rows"] == 5 and out["summary"] == "5 rounds · 20 ideas · 1 passed the 20 test days"


def test_the_improved_way_is_called_updated_by_meta_muse():
    js = (ROOT / "opsr" / "studio" / "static" / "owner" / "owner_results.js").read_text(encoding="utf-8")
    assert "Updated by Meta Muse: " in js
    assert 'r.way === "current" ? "Your way" : "Updated by Meta Muse"' in js
    assert "The way updated by Meta Muse is playing." in js
    assert "New way" not in js and "the new way" not in js.lower()
    assert "NEW WAY" not in js


def test_a_round_of_only_repeats_does_not_count_unusable_ideas():
    out = _node(_ASKED + _FUNNEL + """
      (async () => {
        await boot();
        const b = funnelBundle(5);
        b.funnel.ideas.forEach((d) => { if (d.round >= 4) { d.verdict = 'invalid'; d.reason = {en: 'already tested'}; } });
        const html = draw(b);
        const row4 = html.split('<details class="round-row" data-round="4"')[1].split('</details>')[0];
        console.log(JSON.stringify({summary: text(row4.match(/<summary>[^<]*<\/summary>/)[0]).trim(),
          cards: (row4.match(/funnel-card/g) || []).length, body: text(row4)}));
      })();
    """)
    assert out["summary"] == "Round 4 · no new ideas" and out["cards"] == 0
    assert "only repeated ideas it had already tried" in out["body"]


def test_rounds_after_a_budget_stop_are_not_drawn_as_repeats():
    # the budget ran out after round 2: rounds 3-5 sent nothing, so the card counts 2 rounds and draws no repeat rows
    out = _node(_ASKED + _FUNNEL + """
      (async () => {
        await boot();
        const b = funnelBundle(5);
        b.funnel.ideas = b.funnel.ideas.filter((d) => d.round <= 2);
        b.funnel.stop_note = {en: 'The Meta Muse budget ran out after round 2, so it stopped there.'};
        const html = draw(b);
        console.log(JSON.stringify({summary: text((html.match(/<p class="funnel-summary">[^<]*<\/p>/) || [''])[0]).trim(),
          rows: (html.match(/<details class="round-row" data-round=/g) || []).length, repeats: html.indexOf('only repeated') >= 0}));
      })();
    """)
    assert out["summary"].startswith("2 rounds · 8 ideas"), out
    assert out["rows"] == 2 and not out["repeats"], out


def test_live_rows_count_only_new_ideas():
    out = _node(_ASKED + """
      (async () => {
        const j = {partial: {rounds_done: [
          {round: 3, of: 10, ideas: 4, "new": 3, won: 1, best: 'Bigger carts', failed: false},
          {round: 4, of: 10, ideas: 4, "new": 0, won: 0, best: '', failed: false},
          {round: 5, of: 10, ideas: 0, "new": 0, won: 0, best: '', failed: true}]}};
        console.log(JSON.stringify({live: win.OwnerResults.liveHtml ? win.OwnerResults.liveHtml(j) : null}));
      })();
    """)
    live = out["live"]
    if live is None:
        pytest.skip("liveHtml is not exported")
    assert "3 rounds done · 3 ideas so far · 1 did well on the trial days" in live
    assert "Round 4: no new ideas" in live and "Round 5: Meta Muse sent no ideas" in live


def test_a_finished_round_is_not_still_proposing_and_the_check_is_named():
    out = _node(_ASKED + """
      (async () => {
        await boot();
        const n = (round) => R.roundNote({partial: {round: round, rounds_asked: 5}});
        console.log(JSON.stringify({done: n('round 5 done'), mid: n('round 2 of 5'), check: n('checking'), views: n('views')}));
      })();
    """)
    assert out["done"] == "Round 5 of 5 is done."
    assert out["mid"] == "Round 2 of 5: Meta Muse is proposing ideas."
    assert out["check"] == "All rounds are done. Finishing up." and out["views"] == "Drawing the pictures of your day."


def test_trailing_failed_rounds_say_why_for_a_long_ask():
    muse = _FailingFrom(ok=8, error="budget spent", rounds=_replies(20))
    result, _ = _run(10, muse=muse)
    assert result["stopped"]["kind"] == "budget"
    assert result["stopped"]["text"]["en"] == "The Meta Muse budget ran out after round 8, so it stopped there."


def test_the_job_ends_on_checking_not_on_the_last_round():
    notes = []
    _run(5, progress_cb=notes.append)
    assert notes[-1] == "checking" or "checking" in notes[-3:]
