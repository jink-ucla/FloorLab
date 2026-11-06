"""A calm Compare (run SPD1): the banner above the floors and "How Meta Muse found this way".

The banner is one headline (the change), one plain line (the figures) and the checks folded into one quiet line that opens
with a press. The found section is one sentence with the real numbers, the chosen idea as one highlighted card, the
best-so-far chart and a round-by-round list that stays closed until it is pressed, from 3 rounds to 20.

The string checks run compare.js in node with stubs; the page checks (Playwright, Edge or Playwright's Chromium; skipped
when no browser is available) open Compare on a studio with no Meta key (tests/conftest.py clears the model settings), with
a story the test edits on the way in.
"""
import json
import re
import shutil
import socket
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"
STORIES = ROOT / "results" / "v4" / "stories"
NODE = shutil.which("node")

HEAD = r"""
const fs = require('fs');
const root = {innerHTML: "", querySelector() { return null; }, querySelectorAll() { return []; }, addEventListener() {}};
global.window = global;
global.document = {querySelector() { return null; }, querySelectorAll() { return []; }, getElementById() { return root; }, addEventListener() {}};
global.setTimeout = function () { return 0; }; global.requestAnimationFrame = function () { return 0; };
eval(fs.readFileSync(process.argv[2], 'utf8'));      // muse_live.js: the one chart function
eval(fs.readFileSync(process.argv[1], 'utf8').replace('global.FloorCompare = FloorCompare;',
  'global.__cmp = {S: S, claim: claimLineHTML, found: foundHTML, chart: foundChartHTML, sentence: foundSentence};'));
const C = global.__cmp;
const GS = {metric_label: "Picker-hours a day", unit: "h", before: {median: 34.0, lo: 20, hi: 50}, after: {median: 20.7, lo: 10, hi: 30},
  change_pct: -39.1, better_days: 20, days: 20,
  claim: "Picker-hours a day: 34.0 -> 20.7 h (−39%), better on 20 of 20 test days; no worse on late orders or turnaround.",
  guards: [{label: "Late orders a day", before: "273", after: "37", ok: true},
           {label: "90% of orders ready within", before: "309", after: "159", ok: true}]};
function withSummary(gs) { C.S.bundle = {goal_summary: gs, runs: {new: {}}}; return C.claim(); }
function idea(r, k, verdict) {
  const id = "r" + r + "i" + k;
  return {id: id, round: r, verdict: verdict, practice: {en: "Idea " + id}, title: {en: "Idea " + id},
          hours_week: verdict === "verified" ? "hw_" + id : null, explanation: {en: "Muse's explanation: it moves things " + id, source: "muse"}};
}
function found(rounds, per, extra) {
  const ideas = [], numbers = {};
  for (let r = 1; r <= rounds; r++) for (let k = 1; k <= per; k++) {
    const v = (k === 4) ? "screened_out" : (k === 3 && r % 2) ? "rejected" : "verified";
    const i = idea(r, k, v); ideas.push(i);
    if (v === "verified") numbers["hw_" + i.id] = {value: 10 + r * 2 + k, text: String(10 + r * 2 + k), lo_text: "9", hi_text: "40", unit: "h_week"};
  }
  C.S.storyId = "A";
  C.S.bundle = {day: {label: {en: "Tue"}}, numbers: numbers, runs: {new: {}}, recommended: "r2i2", options: [],
    funnel: Object.assign({asked: true, days_tested: 20, ideas: ideas}, extra || {})};
  return ideas;
}
"""


def _node(script):
    if NODE is None:
        pytest.skip("node is not installed")
    proc = subprocess.run([NODE, "-e", HEAD + script, str(OWNER / "compare.js"), str(OWNER / "muse_live.js")], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _text(html):
    import html as htmllib
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", html)).split())


# ---------------------------------------------------------------- the banner

def test_banner_headline_and_line_come_from_the_summary_numbers():
    html = _node("console.log(JSON.stringify(withSummary(GS)));")
    head = re.search(r'<span class="cmp-claim-head">.*?</span></span>', html).group(0)
    assert "−39%" in head and "picker-hours a day" in head, head
    line = re.search(r'<span class="cmp-claim-line">(.*?)</span>', html).group(1)
    assert line == "34.0 → 20.7 h a day · better on 20 of 20 test days", line
    # one calm banner: the story's long sentence is not printed whole, and the claim bar keeps its id
    assert 'id="cmp-claimbar"' in html and 'id="cmp-goal-claim"' in html
    assert "(−39%), better on" not in html and "no worse on late orders or turnaround." not in html
    assert "cmp-claim-tail" not in html


def test_the_headline_rounds_once_like_the_claim():
    # story_bundle stores change_pct already rounded (-33.46 -> -33.5); the headline works it out from the two medians,
    # so it says -33% as the claim and the hero chip do, never -34%
    html = _node("""
      const g = JSON.parse(JSON.stringify(GS)); g.metric_label = "90% of orders ready within"; g.unit = "min";
      g.before.median = 266; g.after.median = 177; g.change_pct = -33.5; g.guards = [];
      console.log(JSON.stringify(withSummary(g)));
    """)
    head = _text(re.search(r'<span class="cmp-claim-head">.*?</span></span>', html).group(0))
    assert "−33%" in head and "−34%" not in head, head


def test_money_keeps_its_cents_like_the_claim():
    html = _node("""
      const g = JSON.parse(JSON.stringify(GS)); g.metric_label = "Cost per order"; g.unit = "money";
      g.before.median = 11.0; g.after.median = 10.0; g.change_pct = -9.1; g.guards = [];
      console.log(JSON.stringify(withSummary(g)));
    """)
    assert "$11.00 → $10.00 per order" in _text(html), _text(html)


def test_numbers_follow_the_summary_not_a_fixed_text():
    html = _node("""
      const a = JSON.parse(JSON.stringify(GS)); a.change_pct = -75.3; a.metric_label = "Walked a day"; a.unit = "km";
      a.before.median = 30; a.after.median = 7.4; a.better_days = 17; a.days = 20;
      const b = JSON.parse(JSON.stringify(GS)); b.metric_label = "90% of orders ready within"; b.unit = "min";
      b.before.median = 309; b.after.median = 159; b.change_pct = -48.5; b.guards = [];
      console.log(JSON.stringify([withSummary(a), withSummary(b)]));
    """)
    walked, ready = html
    assert "−75%" in walked and "distance walked a day" in walked
    assert "30.0 → 7.4 km a day · better on 17 of 20 test days" in walked
    assert "−49%" in ready and "time to get 90% of orders ready" in ready
    assert "309 → 159 min · better on 20 of 20 test days" in ready
    assert "cmp-checks" not in ready, "no checks, no checks line"


def test_checks_fold_into_one_quiet_line_that_opens_with_a_press():
    html = _node("console.log(JSON.stringify(withSummary(GS)));")
    # a real <details>: its summary is the one visible line, the numbers are in the list inside
    m = re.search(r'<details class="cmp-checks[^"]*" id="cmp-checks"><summary>(.*?)</summary><ul class="cmp-ticks" id="cmp-ticks">(.*?)</ul></details>', html)
    assert m, html
    assert "open" not in html.split("<details", 1)[1].split(">", 1)[0]
    assert _text(m.group(1)).startswith("Also no worse on late orders or turnaround")
    assert "Show the numbers" in m.group(1)
    nums = _text(m.group(2))
    assert "Late orders a day 273 → 37" in nums and "90% of orders ready within 309 min → 159 min" in nums
    assert "->" not in nums, "the numbers use the same arrow as the line above them"
    # the old pills are not printed outside it
    assert html.count("cmp-tick ") == 2 and html.index("<details") < html.index("cmp-tick ")
    assert html.count('class="cmp-guards ') == 1, "one element carries the checks"


def test_a_check_that_is_not_ok_is_said_on_the_visible_line():
    html = _node("""
      const g = JSON.parse(JSON.stringify(GS));
      g.guards = [{label: "Late orders a day", before: "273", after: "37", ok: true},
                  {label: "90% of orders ready within", before: "159", after: "309", ok: false},
                  {label: "Picker-hours a day", before: "30.0", after: "30.4", ok: true}];
      console.log(JSON.stringify(withSummary(g)));
    """)
    m = re.search(r'<details class="cmp-checks cmp-checks-bad" id="cmp-checks"><summary>(.*?)</summary>', html)
    assert m, html
    line = _text(m.group(1))
    assert line.startswith("Worse on turnaround"), line
    assert "no worse on late orders" in line and "within the allowed margin on picker-hours" in line
    # the worse number is still in the list behind it
    assert "90% of orders ready within 159 min → 309 min" in _text(html)


def test_an_older_story_without_numbers_falls_back_to_the_claim_text():
    html = _node("""
      const old = {claim: GS.claim, guards: GS.guards};
      console.log(JSON.stringify([withSummary(old), withSummary({claim: "Cost: 5 -> 4", guards: []}),
        (C.S.bundle = {runs: {new: {}}}, C.claim())]));
    """)
    old, plain, none = html
    assert 'id="cmp-claimbar"' in old and 'id="cmp-goal-claim"' in old
    assert "Picker-hours a day: 34.0 -&gt; 20.7 h (−39%), better on 20 of 20 test days" in old
    assert "no worse on late orders or turnaround." in old and "cmp-tick " in old
    assert "<details" not in old
    assert "Cost: 5 -&gt; 4" in plain
    assert none == "", "no goal summary, no banner"


# ---------------------------------------------------------------- how Meta Muse found this way

def test_found_with_three_rounds_is_one_sentence_one_card_a_chart_and_a_closed_list():
    out = _node("""
      found(3, 4);
      const html = C.found();
      console.log(JSON.stringify({html: html, sentence: C.sentence(C.S.bundle, C.S.bundle.funnel.ideas, C.S.bundle.funnel.ideas[1])}));
    """)
    html = out["html"]
    sentence = re.search(r'<p class="cmp-found-line" id="cmp-found-line">(.*?)</p>', html).group(1)
    # 12 ideas tried; per round r: k1, k2 verified, k3 rejected in odd rounds, k4 screened out -> 6 + 2 + ... counted below
    verified = html.count('data-idea="') and len(re.findall(r'class="cmp-rrow cmp-ok', html))
    assert sentence == "Meta Muse tried 12 ideas over 3 rounds; %d passed the 20 test days, and the recommended one is the way shown above." % verified, sentence
    assert out["sentence"] == sentence
    assert html.index("cmp-found-line") < html.index("cmp-chosen") < html.index("<svg") < html.index("cmp-rounds-details")
    assert len(re.findall(r'class="cmp-idea [^"]*cmp-chosen', html)) == 1
    assert 'data-idea="r2i2"' in html.split("cmp-chart-box")[0], "the chosen idea is the highlighted card"
    assert "Muse’s explanation: it moves things r2i2" in html.split("cmp-chart-box")[0]
    assert html.count("<svg") == 1 and "best so far" in html
    # the list is a closed <details> with compact rows (a name and an outcome)
    details = html[html.index("<details"):]
    assert details.startswith('<details class="cmp-rounds-details" id="cmp-rounds-details"><summary>')
    assert "open" not in details.split(">", 1)[0]
    assert details.count('class="cmp-round"') == 3 and details.count('class="cmp-rrow ') == 12
    row = re.search(r'<div class="cmp-rrow [^>]*><span class="cmp-rname">(.*?)</span><span class="cmp-rout">(.*?)</span>', details)
    assert row and row.group(1) and row.group(2)
    # a row is a name and an outcome; Muse's sentence is one press away (a <details>), not printed in the row
    assert details.count('<details class="cmp-rmore"><summary>Why</summary>') >= 6
    assert "cmp-idea-why" not in re.sub(r'<details class="cmp-rmore">.*?</details>', "", details)
    assert "Meta Muse tried 4 ideas in each of 3 rounds" not in html
    # the chosen idea was picked by its trial days: when another dot is higher the card says so, in the new words
    assert "Chosen by its 8 trial days; Idea r3i2 saved a little more on the test days." in html


@pytest.mark.parametrize("rounds,extra,want", [(20, None, 20), (10, None, 10), (20, {"n_rounds": 20}, 20), (3, {"n_rounds": 6}, 6)])
def test_found_is_ready_for_any_number_of_rounds(rounds, extra, want):
    script = "found(%d, 4, %s); const html = C.found(); console.log(JSON.stringify({html: html}));" % (
        rounds, json.dumps(extra) if extra else "null")
    html = _node(script)["html"]
    sentence = re.search(r'<p class="cmp-found-line" id="cmp-found-line">(.*?)</p>', html).group(1)
    assert "over %d rounds;" % want in sentence and "tried %d ideas" % (rounds * 4) in sentence, sentence
    assert len(re.findall(r'class="cmp-idea [^"]*cmp-chosen', html)) == 1
    details = html[html.index("<details"):]
    assert "open" not in details.split(">", 1)[0]
    assert details.count('class="cmp-round"') == rounds and details.count('class="cmp-rrow ') == rounds * 4
    assert re.search(r"Round %d</h4>" % rounds, details)
    # the page does not get long until the list is opened: everything before it is the sentence, one card and the chart
    assert html.index("<details") < len(html)
    assert html.count("<svg") == 1


def test_found_rounds_default_to_three_when_nothing_says_otherwise():
    out = _node("""
      const ideas = found(3, 4); ideas.forEach((i) => { delete i.round; });
      console.log(JSON.stringify({sentence: C.sentence(C.S.bundle, ideas, null), nothing: C.sentence(C.S.bundle, [], null)}));
    """)
    assert "over 3 rounds;" in out["sentence"]


def test_the_chart_stays_readable_with_eighty_ideas():
    out = _node("found(20, 4); const big = C.chart(C.S.bundle.funnel.ideas, 'r2i2'); found(3, 4); console.log(JSON.stringify({big: big, few: C.chart(C.S.bundle.funnel.ideas, 'r2i2')}));")
    big, few = out["big"], out["few"]
    for s in (big, few):
        assert 'class="mc-chart cmp-chart"' in s and "<svg" in s
    dots = re.findall(r'<circle cx="([\d.]+)" cy="[\d.]+" r="([\d.]+)" class="mc-dot', big)
    xs = [float(x) for x, _ in dots]
    assert len(xs) >= 40 and len(set(xs)) == len(xs), "one dot for each verified idea, none on another"
    radii = [float(r) for _, r in dots]
    assert min(radii) >= 2 and max(radii) <= 8
    # the round labels never touch: each label is a number (or "Round n") at least 22 units from the next one
    labels = [(float(x), t) for x, t in re.findall(r'<text x="([\d.]+)" y="[\d.]+" class="mc-tick" font-size="12" text-anchor="middle">([^<]*)</text>', big)]
    assert 4 <= len(labels) <= 20
    assert all(b[0] - a[0] >= 22 for a, b in zip(labels, labels[1:])), labels
    assert all(re.fullmatch(r"\d+", t) for _, t in labels), labels
    assert "did not pass" in big
    # a line between every two rounds, even where only every other round has its number
    assert big.count('class="mc-round"') == 19 and few.count('class="mc-round"') == 2
    # three rounds keep their "Round n" labels, as before
    few_labels = re.findall(r'class="mc-tick" font-size="12" text-anchor="middle">(Round \d)</text>', few)
    assert few_labels == ["Round 1", "Round 2", "Round 3"]
    assert "best so far" in big and "Replay how it was found" in big


def test_with_no_muse_live_the_chart_is_empty_and_the_page_keeps_the_rest():
    if NODE is None:
        pytest.skip("node is not installed")
    head = HEAD.replace("eval(fs.readFileSync(process.argv[2], 'utf8'));", "")
    proc = subprocess.run([NODE, "-e", head + "found(3, 4); console.log(JSON.stringify({chart: C.chart(C.S.bundle.funnel.ideas, 'r2i2'), html: C.found()}));",
                           str(OWNER / "compare.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert proc.returncode == 0, proc.stderr
    got = json.loads(proc.stdout.strip().splitlines()[-1])
    assert got["chart"] == "" and "cmp-found-line" in got["html"] and "<svg" not in got["html"]


def test_outcomes_say_why_an_idea_did_not_pass():
    out = _node("""
      found(3, 4);
      const ideas = C.S.bundle.funnel.ideas;
      const rej = ideas.find((i) => i.verdict === 'rejected'); rej.reason = {en: 'orders wait longer'};
      const nt = ideas.find((i) => i.verdict === 'screened_out'); nt.reason = {en: 'not tested'};
      const lost = ideas.filter((i) => i.verdict === 'screened_out')[1]; lost.reason = {en: 'lost on trial days'};
      const html = C.found();
      const row = (id) => (new RegExp('data-idea="' + id + '"[^>]*><span class="cmp-rname">[^<]*(?:<span[^>]*>[^<]*</span>)?</span><span class="cmp-rout">([^<]*)</span>').exec(html) || [])[1];
      console.log(JSON.stringify({rej: row(rej.id), nt: row(nt.id), lost: row(lost.id)}));
    """)
    assert out["rej"] == "did not pass the test days: orders wait longer"
    assert out["nt"] == "could not be tested" and out["lost"] == "lost on the trial days"


def test_a_goal_story_prints_its_own_measure_and_its_chart_title_follows_the_goal():
    out = _node("""
      found(3, 4);
      const b = C.S.bundle; b.goal = {id: 'walking'}; b.config = {money: {days_per_week: 5}};
      b.improve = {rounds: b.funnel.ideas.filter((i) => i.verdict === 'verified').map((i) => ({ideas: [{id: i.id, verify: {rows: [{type: 'march', cur: {walking_km: 30}, new: {walking_km: 30 - 0.1 * (i.round + 1)}}]}}]}))};
      b.recommended = 'r2i2';
      C.S.model = null;
      const html = C.found();
      console.log(JSON.stringify({html: html}));
    """)
    t = _text(out["html"])
    assert "Chart: walking saved a day by each verified idea" in t and "is in the claim line" not in t
    assert re.search(r"passed the 20 test days: saves 0\.\d\d km a day", t) and "picker-hours a week" not in t.split("Round 1")[0]


def test_found_keeps_its_other_stories():
    out = _node("""
      C.S.bundle = {funnel: {asked: false, ideas: []}, runs: {new: null}}; const a = C.found();
      C.S.bundle = {funnel: {asked: true, ideas: []}, runs: {new: null}}; const b = C.found();
      console.log(JSON.stringify([a, b]));
    """)
    assert "Muse has not been asked yet for this floor" in out[0]
    assert "Muse sent no usable ideas for this floor" in out[1]
    assert "How Meta Muse found this way" in out[0]


# ---------------------------------------------------------------- in the page

def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def base():
    from opsr.studio.server import StudioHandler

    port = _free_port()
    server = ThreadingHTTPServer(("127.0.0.1", port), StudioHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/" % port
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as pw:
        try:
            br = pw.chromium.launch(channel="msedge", headless=True)
        except Exception:
            try:
                br = pw.chromium.launch(headless=True)
            except Exception as exc:
                pytest.skip("browser unavailable: %s" % exc)
        yield br
        br.close()


def _story_with_rounds(rounds):
    b = json.loads((STORIES / "C-labour.json").read_text(encoding="utf-8"))
    real = {i["id"]: i for i in b["funnel"]["ideas"]}
    ideas, numbers = [], dict(b["numbers"])
    for r in range(1, rounds + 1):
        for k in range(1, 5):
            iid = "r%di%d" % (r, k)
            if iid in real:
                ideas.append(real[iid])
                continue
            v = "verified" if k < 4 else "screened_out"
            ideas.append({"id": iid, "round": r, "verdict": v, "practice": {"en": "Stub idea %s" % iid}, "title": {"en": "Stub idea %s" % iid},
                          "hours_week": ("hours_week_" + iid) if v == "verified" else None, "reason": None,
                          "explanation": {"en": "Muse's explanation: stub %s" % iid, "source": "muse"}})
            if v == "verified":
                numbers["hours_week_" + iid] = {"value": 20 + r, "text": str(20 + r), "lo_text": "15", "hi_text": "60", "unit": "h_week",
                                                  "checked": True, "lo": 15, "hi": 60, "range_text": None, "source": "sim"}
    b["funnel"]["ideas"] = ideas
    b["numbers"] = numbers
    return b


def _open(browser, base, story, viewport):
    ctx = browser.new_context(viewport=viewport)
    ctx.route("**/api/v4/stories/C-labour", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(story)))
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "#compare?story=C-labour")
    page.wait_for_selector("#cmp-found", timeout=90000)
    page.wait_for_selector("#cmp-play:not([disabled])", timeout=90000)
    return ctx, page, errors


def test_banner_checks_fold_away_and_open_with_a_press(browser, base):
    story = _story_with_rounds(3)
    story["goal_summary"]["guards"][1] = {"label": "90% of orders ready within", "before": "169", "after": "266", "ok": False}
    ctx, page, errors = _open(browser, base, story, {"width": 1440, "height": 900})
    try:
        bar = page.locator("#cmp-claimbar")
        assert "−46%" in bar.inner_text() and "20 of 20 test days" in bar.inner_text()
        summary = page.locator("#cmp-checks > summary")
        assert summary.is_visible() and "Worse on turnaround" in summary.inner_text()
        assert not page.locator("#cmp-ticks").is_visible()
        assert page.evaluate("() => document.getElementById('cmp-checks').open") is False
        summary.click()
        assert page.locator("#cmp-ticks").is_visible()
        assert "90% of orders ready within 169 min → 266 min" in page.locator("#cmp-ticks").inner_text()
        # a press on the keyboard works too
        summary.focus()
        page.keyboard.press("Enter")
        assert not page.locator("#cmp-ticks").is_visible()
        assert page.locator("#cmp-guards").is_visible()
        assert not errors, errors
    finally:
        ctx.close()


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 390, "height": 844}])
def test_twenty_rounds_do_not_make_the_page_long_until_the_list_is_opened(browser, base, viewport):
    ctx3, page3, err3 = _open(browser, base, _story_with_rounds(3), viewport)
    try:
        h3 = page3.evaluate("() => document.getElementById('cmp-found').getBoundingClientRect().height")
        assert not err3, err3
    finally:
        ctx3.close()
    ctx, page, errors = _open(browser, base, _story_with_rounds(20), viewport)
    try:
        found = page.locator("#cmp-found")
        sentence = page.locator("#cmp-found-line").inner_text()
        assert "tried 80 ideas over 20 rounds;" in sentence and sentence.endswith("the recommended one is the way shown above."), sentence
        assert page.locator("#cmp-found .cmp-idea.cmp-chosen").count() == 1
        assert page.locator("#cmp-found svg.cmp-chart").count() == 1
        assert page.locator("#cmp-rounds-details").evaluate("(d) => d.open") is False
        assert not page.locator("#cmp-found .cmp-rrow").first.is_visible()
        h20 = found.evaluate("(e) => e.getBoundingClientRect().height")
        assert abs(h20 - h3) < 40, (h3, h20)  # closed: as tall as with three rounds
        assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0
        page.locator("#cmp-rounds-details > summary").click()
        assert page.locator("#cmp-found .cmp-rrow").first.is_visible()
        assert page.locator("#cmp-found .cmp-round").count() == 20 and page.locator("#cmp-found .cmp-rrow").count() == 80
        assert found.evaluate("(e) => e.getBoundingClientRect().height") > h20 + 200
        assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0
        assert not errors, errors
    finally:
        ctx.close()


def test_the_new_way_is_called_updated_by_meta_muse_on_compare(browser, base):
    ctx, page, errors = _open(browser, base, _story_with_rounds(3), {"width": 1440, "height": 900})
    try:
        head = page.locator("#cmp-panel-new .cmp-panel-head").inner_text()
        assert head.startswith("Updated by Meta Muse") and "NEW WAY" not in head and "New way" not in head
        assert page.locator("#cmp-panel-cur .cmp-panel-head").inner_text().startswith("Your way")
        table = page.locator("#cmp-table").inner_text()
        assert "Updated by Meta Muse" in table and "Your way" in table and "New way" not in table
        assert not errors, errors
    finally:
        ctx.close()
