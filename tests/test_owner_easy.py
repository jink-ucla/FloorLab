"""EASY1: every dead end on the owner screens has its fix, one press away.

Node tests in the style of test_owner_path.py's _flow1 harness, with a small string-DOM so buttons can be found in the
drawn html, pressed, and checked for the door they open, the field that gets the focus and the job they start.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OWNER = ROOT / "opsr" / "studio" / "static" / "owner"

HARNESS = r"""
const vm = require('vm'); const fs = require('fs');
const win = {}; win.window = win;
vm.runInNewContext(fs.readFileSync(__OWNER__, 'utf8'), win);
vm.runInNewContext(fs.readFileSync(__RESULTS__, 'utf8'), win);
const F = win.OwnerFlow, R = win.OwnerResults;
let reloads = 0;
win.location = {hash: '#owner?story=own-t1&screen=2', reload() { reloads += 1; }};
win.addEventListener = () => {};
win.URLSearchParams = URLSearchParams;
win.setTimeout = (f, ms) => setTimeout(f, Math.min(ms || 0, 5));
win.clearTimeout = clearTimeout;
win.setInterval = (fn, ms) => { const t = setInterval(fn, ms); t.unref && t.unref(); return t; };
win.clearInterval = clearInterval;
win.scrollTo = () => {};
const clone = (o) => JSON.parse(JSON.stringify(o));
const handlers = {}, proxies = {}, focusLog = [], scrollLog = [];
function parseAttrs(s) { const a = {}; const re = /([\w:-]+)(?:\s*=\s*"([^"]*)")?/g; let m; while ((m = re.exec(s || ''))) a[m[1]] = m[2] === undefined ? '' : m[2]; return a; }
function parseTags(html) {
  const out = []; const re = /<([a-zA-Z][a-zA-Z0-9]*)((?:\s[^>]*)?)>/g; let m;
  while ((m = re.exec(html))) out.push({tag: m[1].toLowerCase(), raw: m[0], attrs: parseAttrs(m[2]), pos: m.index});
  return out;
}
function matchPart(t, part) {
  let notChecked = false;
  if (part.endsWith(':not(:checked)')) { notChecked = true; part = part.slice(0, -14); }
  const m = /^([a-zA-Z][\w-]*)?/.exec(part); let rest = part.slice(m[0].length);
  if (m[1] && t.tag !== m[1]) return false;
  while (rest) {
    let mm;
    if ((mm = /^#([\w-]+)/.exec(rest))) { if (t.attrs.id !== mm[1]) return false; }
    else if ((mm = /^\.([\w-]+)/.exec(rest))) { if (!(t.attrs['class'] || '').split(/\s+/).includes(mm[1])) return false; }
    else if ((mm = /^\[([\w-]+)(?:="([^"]*)")?\]/.exec(rest))) {
      if (!(mm[1] in t.attrs)) return false;
      if (mm[2] !== undefined && t.attrs[mm[1]] !== mm[2]) return false;
    } else throw new Error('selector ' + part);
    rest = rest.slice(mm[0].length);
  }
  return !(notChecked && 'checked' in t.attrs);
}
function proxy(t) {
  const key = t.raw;
  if (!proxies[key]) {
    proxies[key] = {_key: key, tagName: t.tag.toUpperCase(), textContent: '', innerHTML: '', outerHTML: '', children: [],
      getAttribute: (n) => (n in t.attrs ? t.attrs[n] : null), setAttribute(n, v) { t.attrs[n] = v; }, hasAttribute: (n) => n in t.attrs,
      addEventListener(ev, fn) { handlers[key + '|' + ev] = fn; },
      click() { const h = handlers[key + '|click']; if (h) h({}); },
      focus() { focusLog.push(key); }, scrollIntoView() { scrollLog.push(key); }, appendChild(c) { this.children.push(c); },
      closest: () => ({querySelector: () => null}), querySelector: (s) => q(full(), s)[0] || null, querySelectorAll: (s) => q(full(), s)};
  }
  proxies[key].checked = 'checked' in t.attrs;
  proxies[key].disabled = 'disabled' in t.attrs;
  return proxies[key];
}
function q(html, sel) {
  const tags = parseTags(html); const out = [];
  sel.split(',').map((s) => s.trim()).forEach((one) => {
    const parts = one.split(/\s+/);
    if (parts.length === 1) tags.forEach((t) => { if (matchPart(t, parts[0])) out.push(t); });
    else {
      const first = tags.find((t) => matchPart(t, parts[0]));
      if (first) tags.forEach((t) => { if (t.pos > first.pos && matchPart(t, parts[1])) out.push(t); });
    }
  });
  return out.map(proxy);
}
function mkEl(tag) {
  const el = {tagName: String(tag).toUpperCase(), className: '', id: '', textContent: '', innerHTML: '', children: [], _a: {},
    appendChild(c) { this.children.push(c); }, setAttribute(k, v) { this._a[k] = v; }, getAttribute(k) { return this._a[k] === undefined ? null : this._a[k]; },
    focus() { focusLog.push('created:' + this.tagName + '#' + this.id); }, scrollIntoView() { scrollLog.push('created:' + this.tagName); },
    querySelector(s) { return q(this.innerHTML, s)[0] || null; }, querySelectorAll(s) { return q(this.innerHTML, s); },
    hasAttribute(k) { return this._a[k] !== undefined; }};
  return el;
}
const screenEl = {innerHTML: '', textContent: '', children: [], appendChild() {},
  querySelector: (s) => q(screenEl.innerHTML, s)[0] || null, querySelectorAll: (s) => q(screenEl.innerHTML, s)};
const root = {innerHTML: '', querySelector: (s) => (s === '#owner-screen' ? screenEl : (q(full(), s)[0] || null)),
  querySelectorAll: (s) => q(full(), s)};
function full() { return root.innerHTML.replace('<div id="owner-screen"></div>', '<div id="owner-screen">' + screenEl.innerHTML + '</div>'); }
win.document = {getElementById: (id) => (id === 'owner-root' ? root : (q(full(), '#' + id)[0] || null)),
  createElement: mkEl, querySelector: (s) => q(full(), s)[0] || null, querySelectorAll: (s) => q(full(), s), head: {appendChild() {}}};
const fire = (sel, nth, ev) => {
  const el = q(full(), sel)[nth || 0];
  if (!el) throw new Error('no element ' + sel + ' in ' + full().slice(0, 300));
  const h = handlers[el._key + '|' + (ev || 'click')];
  if (!h) throw new Error('no handler on ' + sel);
  return h({target: el});
};
const has = (sel) => q(full(), sel).length;
const page = () => full();
const lastFocus = () => focusLog[focusLog.length - 1] || '';
const cfg0 = {schema: 'floorlab-config-2', title: 'A', preset: 'A', day: {ref: 'march:1'}, layout: {n_aisles: 10},
  money: {wage_per_hour: 20, days_per_week: 5, day_mix: {march: 1}},
  rules: {cart: {method: 'one', params: {}, from: 'default', confirmed: false},
          walk: {method: 's_shape', params: {}, from: 'owner', confirmed: false}}};
const line = (id, opts) => ({id: id, label: {en: id}, text: {en: 'Text of ' + id}, badge: {en: 'you said'},
  value: opts[0], confirmed: false, options: opts.map((v) => ({value: v, text: {en: 'Pick ' + v}}))});
const bundle0 = {story_id: 'own-t1', config: clone(cfg0), calibration: {gate: 'checked', lines: [], assumptions: []},
  calibration_result: {level: 'checked', numbers: []}, site: {currency: '$'},
  numbers: {wage: {text: '$20.00', value: 20, unit: 'money'}},
  current_way: {lines: [line('cart', ['one']), line('walk', ['s_shape'])], info: [],
    money: [{id: 'wage', label: {en: 'Wage'}, unit: 'money', value: 20}]}};
const confirmedBundle = (over) => {
  const b = Object.assign(clone(bundle0), over || {});
  b.current_way.lines.forEach((ln) => { ln.confirmed = true; });
  Object.keys(b.config.rules).forEach((k) => { b.config.rules[k].confirmed = true; });
  return b;
};
const ITEM = (i, s, by) => ({item: i, status: s, by: by, group: i});
const posts = [];
let pollResult = null, pollStatus = 'done';
win.fetch = async (url, opt) => {
  if (String(url).indexOf('/api/v4/stories/') >= 0) return {ok: true, status: 200, json: async () => Object.assign(clone(bundle0), {story_id: 'own-t1'})};
  if (opt && opt.method === 'POST') { posts.push(JSON.parse(opt.body)); return {ok: true, status: 200, json: async () => ({job: 'j'})}; }
  return {ok: true, status: 200, json: async () => (pollStatus === 'error' ? {status: 'error', error: pollResult}
    : {status: 'done', result: pollResult || {story_id: 'own-t1'}})};
};
// A door that records what it was given: its ctx and a page with one field.
const doorLog = {};
function stubDoor(id) {
  F.registerDoor(id, {mount(host, ctx) {
    doorLog[id] = ctx;
    host.innerHTML = '<h3>' + id + ' door</h3>' + (ctx.focus && ctx.focus !== 'file' ? '<input data-qkey="' + ctx.focus + '">' : '<input data-qkey="first">') + '<input type="file">';
  }});
}
['questions', 'photo', 'layout', 'orders'].forEach(stubDoor);
async function bootExample(id) {
  win.location.hash = '#owner?story=' + id + '&screen=2';
  const b = Object.assign(clone(bundle0), {story_id: id});
  win.fetch = async () => ({ok: true, status: 200, json: async () => clone(b)});
  await F.init();
  return b;
}
async function boot(over, cfg) {
  const b = Object.assign(clone(bundle0), over || {});
  const prev = win.fetch;
  win.fetch = async () => ({ok: true, status: 200, json: async () => clone(b)});
  await F.init();
  win.fetch = prev;
  F.update({config: clone(cfg || cfg0), checklist: [ITEM('floor', 'done', 'floor editor')]});
  F.adoptBuild(clone(b));
  return b;
}
const hashScreen = () => Number((/screen=(\d)/.exec(win.location.hash) || [0, 0])[1]);
const text = (html) => html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ');
"""


def _run(script):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    pre = (HARNESS.replace("__OWNER__", json.dumps(str(OWNER / "owner.js")))
           .replace("__RESULTS__", json.dumps(str(OWNER / "owner_results.js"))))
    proc = subprocess.run([node, "-e", pre + "\n" + script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr[-2500:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


NOT_CHECKED = {"calibration": {"gate": "not_checked", "lines": [], "assumptions": []},
               "calibration_result": {"level": "not_checked", "numbers": [], "sentences": []}}


# --- E1 and E5: the gate's two buttons open the exact field, and the door keeps its focus -----------------------
def test_a_capacity_number_that_fits_any_speed_asks_when_picking_finishes():
    out = _run("""
      (async () => {
        await boot({calibration: {gate: 'not_checked', lines: [], assumptions: []},
          calibration_result: {level: 'not_checked', numbers: [], sentences: [{id: 'gate_not_checked', text: 'Your numbers fit any picking speed'}]}});
        F.update({extras: {calibration: {period: 'march', capacity: {metric: 'orders_per_day', value: 400, kind: 'rough'}}}});
        F.go(2);
        const html = page();
        fire('[data-act="cal-finish"]');
        console.log(JSON.stringify({html: text(html), door: !!doorLog.questions, screen: hashScreen(),
          editor: (q(full(), '#owner-fix-here')[0] || {}).innerHTML || '', plain: html.indexOf('>Type how many orders you finish a day<') >= 0}));
      })();
    """)
    assert "Tell us when picking usually finishes" in out["html"] and out["plain"] is False
    # the finish time is typed on the card: the editor opens with its field, no door and no trip to step 1
    assert out["door"] is False and out["screen"] == 2 and 'id="owner-fix-finish"' in out["editor"]


def test_a_door_keeps_the_focus_when_the_screen_is_drawn_again_and_checklist_rows_pass_their_group():
    out = _run("""
      (async () => {
        await boot();
        F.go(1);
        fire('[data-check-group="trucks"]');
        const first = {group: doorLog.questions.group, focus: doorLog.questions.focus, scrolled: scrollLog.length, f: lastFocus()};
        const n = focusLog.length;
        F.go(1);   // the address change draws the screen again: the door is put back and asks for the focus again
        const again = focusLog.length > n;
        fire('[data-check-group="orders"]');
        const orders = {ctx: doorLog.orders && doorLog.orders.focus, f: lastFocus()};
        console.log(JSON.stringify({first, again, orders}));
      })();
    """)
    assert out["first"]["group"] == "trucks" and out["first"]["focus"] is None and out["first"]["scrolled"] >= 1
    assert "<h3>" in out["first"]["f"] or out["first"]["f"].startswith("created:") or "data-qkey" in out["first"]["f"]
    assert out["again"] is True
    assert out["orders"]["ctx"] == "file" and "type=\"file\"" in out["orders"]["f"]


def test_step_two_money_change_opens_the_wage_field():
    out = _run("""
      (async () => {
        await boot();
        F.go(2);
        fire('#owner-money-change');
        console.log(JSON.stringify({focus: doorLog.questions.focus, group: doorLog.questions.group, f: lastFocus()}));
      })();
    """)
    assert out["group"] == "crew_money" and out["focus"] == "wage_per_hour" and "wage_per_hour" in out["f"]


def test_the_recheck_button_follows_the_stale_card_and_one_flag_keeps_two_jobs_apart():
    out = _run("""
      (async () => {
        await boot();
        F.go(2);
        F.setRule('cart', 'k');
        F.go(2);
        const html = page();
        const stale = /<div class="owner-card" id="owner-stale" role="status"><p>([^<]*)<\\/p><\\/div>/.exec(html);
        const blocker = text(html).indexOf('Check the model again with your changes') >= 0 && text(html).indexOf('(about a minute)') < 0;
        const n = has('#owner-recheck');
        const before = posts.length;
        const a = F.recheck(), b = F.recheck();
        F.go(2);
        const during = page().indexOf('id="owner-recheck" class="owner-recheck" data-act="recheck" disabled') >= 0;
        await Promise.all([a, b]);
        console.log(JSON.stringify({stale: stale && stale[1], n, blocker, jobs: posts.length - before, during,
          after: has('#owner-stale'), text: F.STR.en.stale}));
      })();
    """)
    assert out["stale"] == out["text"] and out["n"] == 1 and out["blocker"] is True
    assert out["jobs"] == 1 and out["during"] is True and out["after"] == 0


def test_step_one_says_when_the_changes_are_not_in_the_model_yet():
    out = _run("""
      (async () => {
        await boot();
        F.setRule('cart', 'k');
        F.go(1);
        console.log(JSON.stringify({html: text(page())}));
      })();
    """)
    assert "Your changes are not in the model yet." in out["html"]


# --- E7: the lines ----------------------------------------------------------------------------------------------
def test_one_press_says_all_lines_are_how_the_owner_works_and_nothing_is_ticked_before_it():
    out = _run("""
      (async () => {
        await boot();
        F.go(2);
        const before = page();
        const lines0 = clone(F.bundle().current_way.lines.map((l) => l.confirmed));
        fire('[data-act="lines-focus"]');
        const focusBox = lastFocus();
        fire('[data-act="confirm-all"]');
        const lines1 = F.bundle().current_way.lines.map((l) => l.confirmed);
        const cfgFlags = [F.state().config.rules.cart.confirmed, F.state().config.rules.walk.confirmed, F.bundle().config.rules.cart.confirmed];
        F.go(2);
        console.log(JSON.stringify({button: text(before).indexOf('All 2 lines below are how we work today') >= 0, lines0, lines1, cfgFlags,
          focusBox, gone: has('#owner-confirm-all'), changes: has('.owner-line-change'), stale: has('#owner-stale'),
          boxes: q(page(), 'input[data-confirm]').length}));
      })();
    """)
    assert out["button"] and out["lines0"] == [False, False]
    assert 'data-confirm="cart"' in out["focusBox"]
    assert out["lines1"] == [True, True] and out["cfgFlags"] == [True, True, True]
    assert out["gone"] == 0 and out["stale"] == 0  # confirming never makes the build stale
    assert out["changes"] == 2 and out["boxes"] == 2


def test_the_all_lines_press_is_not_offered_on_an_example_floor():
    out = _run("""
      (async () => {
        await bootExample('A');
        F.go(2);
        console.log(JSON.stringify({all: has('#owner-confirm-all'), change: has('.owner-line-change'), ticked: F.confirmLines()}));
      })();
    """)
    assert out == {"all": 0, "change": 0, "ticked": 0}


def test_a_subset_can_be_confirmed_and_each_box_can_be_unticked():
    out = _run("""
      (async () => {
        await boot();
        F.go(2);
        const ticked = F.confirmLines(['cart']);
        const flags = F.bundle().current_way.lines.map((l) => l.confirmed);
        const box = q(page(), 'input[data-confirm="cart"]')[0];
        box.checked = false;
        fire('input[data-confirm="cart"]', 0, 'change');   // the owner unticks it again
        console.log(JSON.stringify({ticked, flags, after: F.bundle().current_way.lines.map((l) => l.confirmed),
          cfg: F.state().config.rules.cart.confirmed}));
      })();
    """)
    assert out == {"ticked": 1, "flags": [True, False], "after": [False, False], "cfg": False}


def test_a_line_has_a_change_button_that_opens_its_question_and_asks_for_the_check():
    out = _run("""
      (async () => {
        await boot();
        F.go(2);
        const got = {};
        for (const id of ['storage', 'cart', 'walk', 'zones', 'release']) {
          if (!has('[data-act="line-change"][data-arg="' + id + '"]')) continue;
          fire('[data-act="line-change"][data-arg="' + id + '"]');
          got[id] = [doorLog.questions.group, doorLog.questions.focus, doorLog.questions.after];
          F.go(2);
        }
        console.log(JSON.stringify(got));
      })();
    """)
    assert out["cart"] == ["current_way", "cart_method", "check"]
    assert out["walk"] == ["current_way", "print_order", "check"]


def test_when_nothing_is_left_to_do_the_way_on_sits_under_the_current_way_card():
    out = _run("""
      (async () => {
        await boot();
        F.go(2);
        fire('[data-better-goal="walking"]');   // two lines open: the blocker is the box
        const focusBox = lastFocus();
        F.go(2);
        const before = has('#owner-current-go-btn');
        F.confirmLines();
        F.go(2);
        const html = page();
        const after = has('#owner-current-go-btn');
        fire('#owner-current-go-btn');
        console.log(JSON.stringify({before, after, words: text(html).indexOf('Go on to step 3 with Shorter walks') >= 0,
          screen: hashScreen(), goal: R.goal(), focusBox}));
      })();
    """)
    assert out["before"] == 0 and out["after"] == 1 and out["words"] and out["screen"] == 3
    assert out["goal"] == "walking" and 'data-confirm="cart"' in out["focusBox"]


def test_step_three_lists_the_open_lines_and_ask_waits_for_one_press_or_a_change():
    out = _run("""
      (async () => {
        await boot();
        F.go(2);
        const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current', funnel: {asked: false, ideas: [], header: {en: 'Muse has not been asked yet'}}});
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        const html = page();
        const panel = {list: text(html).indexOf('Text of cart') >= 0 && text(html).indexOf('Text of walk') >= 0,
          confirm: text(html).indexOf('These 2 lines are how we work') >= 0, change: text(html).indexOf('Change a line first') >= 0,
          askOff: /id="ask-improve" disabled/.test(html)};
        fire('#lines-change');
        const changeScreen = hashScreen();
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        fire('#lines-confirm');
        console.log(JSON.stringify({panel, changeScreen, lines: F.bundle().current_way.lines.map((l) => l.confirmed),
          askOn: !/id="ask-improve" disabled/.test(page()), gone: has('#lines-panel')}));
      })();
    """)
    assert out["panel"] == {"list": True, "confirm": True, "change": True, "askOff": True}
    assert out["changeScreen"] == 2
    assert out["lines"] == [True, True] and out["askOn"] and out["gone"] == 0


def test_a_refused_ask_shows_the_lines_panel_and_not_the_servers_sentence():
    out = _run("""
      (async () => {
        await boot();
        F.confirmLines();
        win.fetch = async (url, opt) => {
          if (opt && opt.method === 'POST') {
            const r = {ok: false, status: 409, json: async () => ({message: 'Confirm each line of your current way first'})};
            r.clone = () => r;
            return r;
          }
          return {ok: true, status: 200, json: async () => ({})};
        };
        const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current', funnel: {asked: false, ideas: [], header: {en: 'x'}}});
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        fire('#ask-improve');
        await new Promise((r) => setTimeout(r, 100));
        const html = page();
        console.log(JSON.stringify({panel: has('#lines-panel'), note: text(html).indexOf('Confirm each line of your current way first') >= 0,
          words: text(html).indexOf('The studio says a line of how you work today is not confirmed yet') >= 0}));
      })();
    """)
    assert out["panel"] == 1 and out["note"] is False and out["words"] is True


# --- E8 and E19: no floor yet, floor built ---------------------------------------------------------------------
def test_step_one_without_a_floor_offers_set_up_my_floor_and_a_photo_and_the_editor_says_it_is_standard():
    out = _run("""
      (async () => {
        await boot();
        F.update({config: {}, method: 'floor editor', checklist: [ITEM('floor', 'todo', 'floor editor')]});
        F.go(1);
        const html = page();
        const dead = has('#owner-build');
        fire('[data-act="setup-floor"]');
        const slot = q(page(), '#owner-door-host')[0];
        const note = slot.children[0];
        const layout = {mounted: !!doorLog.layout, note: note && note.textContent};
        fire('[data-act="floor-photo"]');
        console.log(JSON.stringify({set: text(html).indexOf('Set up my floor') >= 0, photoWords: text(html).indexOf('Use a photo or sketch instead') >= 0,
          dead, layout, photo: !!doorLog.photo, enabled: has('#owner-setup-floor[disabled]')}));
      })();
    """)
    assert out["set"] and out["photoWords"] and out["dead"] == 0 and out["enabled"] == 0
    assert out["layout"]["mounted"] is True
    assert out["layout"]["note"] == ("Here is a standard floor: change it to match yours, then press Use this floor "
                                     "(it saves and simulates a day).")
    assert out["photo"] is True


def test_step_two_without_a_floor_has_three_door_buttons_next_to_go_to_step_one():
    out = _run("""
      (async () => {
        await bootExample('A');
        F.update({config: {}});
        F.go(2);
        const html = page();
        const got = {};
        fire('[data-act="floor-layout"]'); got.layout = !!doorLog.layout;
        F.go(2); fire('[data-act="floor-photo"]'); got.photo = !!doorLog.photo;
        F.go(2); fire('[data-act="floor-questions"]'); got.group = doorLog.questions.group;
        F.go(2); fire('#owner-to-step1');
        got.screen = hashScreen();
        console.log(JSON.stringify({got, html: text(html)}));
      })();
    """)
    assert out["got"] == {"layout": True, "photo": True, "group": "floor", "screen": 1}
    assert "Describe your floor on step 1 first: a photo, Edit your floor or the questions." in out["html"]
    assert "your order file" not in out["html"]


def test_a_built_floor_offers_see_your_day_and_not_a_dead_simulate_button():
    out = _run("""
      (async () => {
        await boot();
        F.go(1);
        const html = page();
        const built = has('#owner-build');
        fire('#owner-see-day');
        console.log(JSON.stringify({built, see: text(html).indexOf('See your day') >= 0, hint: text(html).indexOf('Change an answer to simulate again.') >= 0,
          screen: hashScreen(), old: html.indexOf('Your floor is built. Change an answer to build again.') >= 0}));
      })();
    """)
    assert out["built"] == 0 and out["see"] and out["hint"] and out["screen"] == 2 and out["old"] is False


# --- E9: locked steps -------------------------------------------------------------------------------------------
def test_a_locked_step_after_a_change_offers_the_recheck_button():
    out = _run("""
      (async () => {
        await boot();
        F.setRule('cart', 'k');
        win.location.hash = '#owner?story=own-t1&screen=3';
        F.go(3);
        const line = has('#owner-blocked'), btn = has('#owner-blocked-acts [data-act="recheck"]');
        const before = posts.length;
        fire('#owner-blocked-acts [data-act="recheck"]');
        await new Promise((r) => setTimeout(r, 100));
        console.log(JSON.stringify({line, btn, jobs: posts.length - before, screen: hashScreen(), goOn: has('#owner-go-on'),
          words: text(page()).indexOf('Go on to step 3') >= 0}));
      })();
    """)
    assert out["line"] == 1 and out["btn"] >= 1 and out["jobs"] == 1
    # the re-check keeps the owner on step 2 and offers the way on; it never jumps to step 3 by itself
    assert out["screen"] == 2 and out["goOn"] == 1 and out["words"] is True


def test_a_failed_model_check_sentence_has_no_code_words():
    out = _run("""
      (async () => {
        await boot({calibration: {gate: 'failed', lines: [], assumptions: []},
          calibration_result: {level: 'failed', numbers: [], sentences: [{id: 'gate_failed_capacity',
            text: 'Calibration failed on capacity. Check crew and shift times.'}]}});
        F.go(2);
        console.log(JSON.stringify({all: text(page()), best: has('#owner-best')}));
      })();
    """)
    # the stored sentence is not shown: the closest result is, even on an older bundle that has no closest line
    assert "alibration" not in out["all"] and "Check crew" not in out["all"]
    assert "This is the closest we could get to your numbers." in out["all"]


FAILED = {"calibration": {"gate": "failed", "lines": [], "assumptions": []},
          "calibration_result": {"level": "failed", "numbers": [], "sentences": [
              {"id": "gate_failed_capacity", "text": "Your number for orders a day does not fit this floor yet."}]}}


def test_a_failed_check_with_a_stopwatch_checks_with_the_stopwatch_alone_in_one_press():
    out = _run("""
      (async () => {
        await boot(%s);
        F.update({given: {capacity_value: 2, finish_time: '16:30', measured_s: 490, n_picks: 20},
          extras: {calibration: {period: 'april', capacity: {metric: 'orders_per_day', value: 2, kind: 'rough'},
            finish_time: {value: 990, kind: 'rough'}}},
          stopwatch: {measured_s_per_pick: 24.5, n_picks: 20, shelf_s_per_line: 8, units_per_line: 5.5}});
        F.adoptBuild(F.bundle());
        F.go(2);
        const html = page();
        const card = q(html, '#owner-model-card button').map((b) => b.getAttribute('id') + '|' + b.getAttribute('data-act'))
          .filter((s) => s.indexOf('|cal-') > 0);
        const words = {badge: text(html).indexOf('closest we could get') >= 0, failed: />failed</.test(html),
          label: html.indexOf('>Check with my stopwatch time only<') >= 0, change: html.indexOf('>Change my orders a day<') >= 0};
        const acts = F.blockerButtons(true).map((a) => a.act);
        const before = posts.length;
        fire('#owner-fix-stopwatch-only');
        await new Promise((r) => setTimeout(r, 100));
        const st = F.state();
        console.log(JSON.stringify({card, words, acts, jobs: posts.length - before, sent: posts[posts.length - 1] || null,
          given: st.given, answers: st.answers, stopwatch: !!st.stopwatch, screen: hashScreen()}));
      })();
    """ % json.dumps(FAILED))
    assert out["card"] == ["owner-fix-stopwatch-only|cal-stopwatch-only", "owner-fix-numbers|cal-capacity"]
    assert out["words"] == {"badge": True, "failed": False, "label": True, "change": True}
    assert out["acts"] == []
    # one press: the day numbers are set aside, the stopwatch and the period stay, and the day is simulated again
    assert out["jobs"] == 1 and out["screen"] == 2
    assert out["sent"]["answers"]["capacity"]["value"] is None and out["sent"]["answers"]["finish_time"]["value"] is None
    assert out["sent"]["answers"]["period"] == "april" and out["sent"]["stopwatch"]["measured_s_per_pick"] == 24.5
    assert out["given"] == {"measured_s": 490, "n_picks": 20} and out["stopwatch"] is True
    assert out["answers"]["period"] == "april"


def test_a_failed_check_without_a_stopwatch_opens_the_number_that_is_furthest_off():
    failed = json.loads(json.dumps(FAILED))
    failed["calibration_result"]["sentences"][0]["id"] = "gate_failed_finish_time"
    out = _run("""
      (async () => {
        await boot(%s);
        F.go(2);
        const html = page();
        const card = q(html, '#owner-model-card button').map((b) => b.getAttribute('id') + '|' + b.getAttribute('data-act'))
          .filter((s) => s.indexOf('|cal-') > 0);
        const labels = ['Change my finish time', 'Time 20 picks instead (about 15 min)'].map((l) => html.indexOf('>' + l + '<') >= 0);
        fire('#owner-fix-numbers');
        console.log(JSON.stringify({card, labels, door: !!doorLog.questions, screen: hashScreen(),
          editor: (q(full(), '#owner-fix-here')[0] || {}).innerHTML || ''}));
      })();
    """ % json.dumps(failed))
    assert out["card"] == ["owner-fix-numbers|cal-finish", "owner-fix-finish-aside|cal-finish-aside",
                           "owner-fix-stopwatch|cal-stopwatch-instead"]
    assert out["labels"] == [True, False] or out["labels"][0] is True
    # the finish time is opened on the card, in its own field, with no trip to step 1
    assert out["door"] is False and out["screen"] == 2 and 'id="owner-fix-finish"' in out["editor"]


# A failed check on the owner's numbers, as the questions door saves them.
def day_numbers(cap):
    return ("{given: {capacity_value: %s, finish_time: '16:30'}, extras: {calibration: {period: 'march', "
            "capacity: {metric: 'orders_per_day', value: %s, kind: 'rough'}, finish_time: {value: '16:30', kind: 'rough'}}}}"
            % (cap, cap))


DAY_NUMBERS = day_numbers(2)
# 24.5 s a pick less 3 s x 5.5 units leaves 8 s at the shelf: a time the model can follow.
SW_FITS = "{measured_s_per_pick: 24.5, n_picks: 20, shelf_s_per_line: 8, units_per_line: 5.5}"
# 10 s a pick is shorter than the 16.5 s of handling plus 2 s at the shelf: the model cannot use it.
SW_SHORT = "{measured_s_per_pick: 10, n_picks: 20, shelf_s_per_line: 2, units_per_line: 5.5, floored: true}"
CARD_BUTTONS = """q(page(), '#owner-model-card button').map((b) => b.getAttribute('id') + '|' + b.getAttribute('data-act'))
          .filter((s) => /[|](cal-|load-orders)/.test(s))"""


def failed_as(sid):
    out = json.loads(json.dumps(FAILED))
    out["calibration_result"]["sentences"][0]["id"] = sid
    return out


def test_setting_the_numbers_aside_closes_the_questions_door_and_keeps_any_other_door():
    def run(door):
        return _run("""
          (async () => {
            await boot(%s);
            F.update(%s);
            F.update({stopwatch: %s});
            F.adoptBuild(F.bundle());
            F.go(1);
            F.openDoor('%s', {group: 'calibration'});
            const slot = () => q(full(), '#owner-door-host')[0];
            let n = slot().children.length;
            F.go(1);
            const openBefore = slot().children.length > n;
            F.go(2);
            fire('#owner-fix-stopwatch-only');
            await new Promise((r) => setTimeout(r, 100));
            F.go(1);
            n = slot().children.length;
            F.go(1);
            console.log(JSON.stringify({openBefore, openAfter: slot().children.length > n, given: F.state().given}));
          })();
        """ % (json.dumps(FAILED), DAY_NUMBERS, SW_FITS, door))
    q_door, l_door = run("questions"), run("layout")
    # the questions door keeps its own copy of the day numbers: it closes, so its next save cannot send them back
    assert q_door["openBefore"] is True and q_door["openAfter"] is False
    assert "capacity_value" not in q_door["given"] and "finish_time" not in q_door["given"]
    # the floor editor holds no day numbers: it stays open with whatever the owner was doing there
    assert l_door["openBefore"] is True and l_door["openAfter"] is True


def test_a_stopwatch_the_model_cannot_follow_is_said_plainly_and_never_offered_as_the_way_out():
    out = _run("""
      (async () => {
        await boot(%s);
        F.update(%s);
        F.update({stopwatch: %s});
        F.adoptBuild(F.bundle());
        F.go(2);
        const card = %s;
        const short = text(page()).indexOf('Your stopwatch time, about 10 s a pick, is shorter than a pick of 5.5 units a ' +
          'line takes in the model (about 18.5 s: 3 s for each unit and at least 2 s at the shelf), so the model cannot use ' +
          'it. Load your order file so the units a line are yours.') >= 0;
        const acts = F.blockerButtons(true).map((a) => a.act);
        // with the order file in, the units a line are the owner's: the timing is what to redo
        F.update({config: Object.assign(JSON.parse(JSON.stringify(F.state().config)), {orders: {source: 'csv', units_per_line: 5.5}})});
        F.adoptBuild(F.bundle());
        F.go(2);
        const card2 = %s;
        console.log(JSON.stringify({card, short, acts, card2, again: page().indexOf('>Time 20 picks again<') >= 0,
          check: text(page()).indexOf('Check the timing: start when the picker stops at the shelf') >= 0}));
      })();
    """ % (json.dumps(FAILED), day_numbers(40), SW_SHORT, CARD_BUTTONS, CARD_BUTTONS))
    assert out["card"] == ["owner-fix-orders|load-orders", "owner-fix-numbers|cal-capacity"]
    assert out["short"] is True and out["acts"] == []
    assert out["card2"] == ["owner-fix-numbers|cal-capacity", "owner-fix-stopwatch|cal-stopwatch"]
    assert out["again"] is True and out["check"] is True


def test_a_shop_the_order_file_door_would_refuse_is_never_sent_there():
    out = _run("""
      (async () => {
        await boot(%s);
        F.update(%s);
        F.update({stopwatch: %s});
        F.adoptBuild(F.bundle());
        F.go(2);
        console.log(JSON.stringify({card: %s, file: text(page()).indexOf('Load your order file') >= 0}));
      })();
    """ % (json.dumps(FAILED), DAY_NUMBERS, SW_SHORT, CARD_BUTTONS))
    # about 2 orders a day: the order file door refuses a typical day of 5 orders or fewer
    assert out == {"card": ["owner-fix-numbers|cal-capacity", "owner-fix-stopwatch|cal-stopwatch"], "file": False}


def test_a_checked_floor_with_a_stopwatch_the_model_cannot_follow_says_so_and_offers_the_order_file():
    out = _run("""
      (async () => {
        await boot({calibration: {gate: 'partly_checked', lines: [], assumptions: []},
          calibration_result: {level: 'partly_checked', numbers: [], sentences: [{id: 'gate_partly',
            text: 'Partly checked against your numbers.'}]}});
        F.update({stopwatch: %s});
        F.adoptBuild(F.bundle());
        F.go(2);
        console.log(JSON.stringify({short: has('#owner-sw-short'), file: has('#owner-fix-orders'), fix: has('#owner-fix-numbers')}));
      })();
    """ % SW_SHORT)
    assert out == {"short": 1, "file": 1, "fix": 0}


def test_an_example_floor_never_shows_the_owners_stopwatch_warning():
    out = _run("""
      (async () => {
        await bootExample('A');
        F.update({stopwatch: %s});
        F.go(2);
        console.log(JSON.stringify({short: has('#owner-sw-short')}));
      })();
    """ % SW_SHORT)
    assert out == {"short": 0}


def test_a_number_the_simulated_day_can_never_reach_is_set_aside_in_one_press():
    out = _run("""
      (async () => {
        await boot(%s);
        F.update(%s);
        F.update({stopwatch: %s});
        F.adoptBuild(F.bundle());
        F.go(2);
        const card = %s;
        const label = page().indexOf('>Set my orders a day aside<') >= 0;
        const before = posts.length;
        fire('#owner-fix-aside');
        await new Promise((r) => setTimeout(r, 100));
        const sent = posts[posts.length - 1] || null;
        console.log(JSON.stringify({card, label, jobs: posts.length - before, cap: sent && sent.answers.capacity.value,
          fin: sent && sent.answers.finish_time.value, sw: !!(sent && sent.stopwatch), given: F.state().given}));
      })();
    """ % (json.dumps(failed_as("gate_failed_capacity_small")), DAY_NUMBERS, SW_SHORT, CARD_BUTTONS))
    assert out["card"] == ["owner-fix-per-day|cal-per-day", "owner-fix-numbers|cal-capacity", "owner-fix-aside|cal-capacity-aside"] and out["label"]
    # only the orders a day goes: the finish time and the stopwatch are checked again
    assert out["jobs"] == 1 and out["cap"] is None and out["fin"] == "16:30" and out["sw"] is True
    assert out["given"] == {"finish_time": "16:30"}


def test_a_number_over_what_the_day_can_ship_becomes_the_simulated_day_in_one_press():
    out = _run("""
      (async () => {
        await boot(%s, Object.assign(clone(cfg0), {orders: {source: 'synthetic', per_day: 68}}));
        F.update(%s);
        F.adoptBuild(F.bundle());
        F.go(2);
        const card = %s;
        const label = page().indexOf('>Use 400 orders on a usual day<') >= 0;
        const before = posts.length;
        fire('#owner-fix-per-day');
        await new Promise((r) => setTimeout(r, 100));
        const sent = posts[posts.length - 1] || null;
        console.log(JSON.stringify({card, label, jobs: posts.length - before, perDay: sent && sent.config.orders.per_day,
          cap: sent && sent.answers.capacity.value}));
      })();
    """ % (json.dumps(failed_as("gate_failed_capacity_day")), day_numbers(400), CARD_BUTTONS))
    assert out["card"] == ["owner-fix-per-day|cal-per-day", "owner-fix-numbers|cal-capacity", "owner-fix-orders|load-orders",
                           "owner-fix-stopwatch|cal-stopwatch-instead"] and out["label"]
    assert out["jobs"] == 1 and out["perDay"] == 400 and out["cap"] == 400


def _timing_instead(cap, sw):
    return _run("""
      (async () => {
        await boot(%s);
        F.update(%s);
        F.adoptBuild(F.bundle());
        F.go(2);
        const card = %s;
        fire('#owner-fix-stopwatch');
        const d = doorLog.questions;
        const door = {group: d.group, focus: d.focus, after: d.after};
        // the door opened after the numbers were set aside, so its save carries none of them
        const asideAtOnce = {given: JSON.parse(JSON.stringify(F.state().given)), cap: F.state().answers.capacity.value};
        const before = posts.length;
        F.update({given: {measured_s: 20 * %s.measured_s_per_pick, n_picks: 20}, stopwatch: %s, simulate_now: true});
        await new Promise((r) => setTimeout(r, 100));
        const sent = posts[posts.length - 1] || null;
        console.log(JSON.stringify({card, door, asideAtOnce, jobs: posts.length - before,
          cap: sent && sent.answers.capacity.value, fin: sent && sent.answers.finish_time.value, sw: sent && sent.stopwatch}));
      })();
    """ % (json.dumps(FAILED), day_numbers(cap), CARD_BUTTONS, sw, sw))


def test_time_20_picks_instead_sets_the_day_numbers_aside_before_the_door_opens():
    out = _timing_instead(40, SW_FITS)
    assert out["card"] == ["owner-fix-numbers|cal-capacity", "owner-fix-orders|load-orders",
                           "owner-fix-stopwatch|cal-stopwatch-instead"]
    assert out["door"] == {"group": "stopwatch", "focus": "measured_s", "after": "check"}
    assert out["asideAtOnce"] == {"given": {}, "cap": None}
    assert out["jobs"] == 1 and out["cap"] is None and out["fin"] is None and out["sw"]["measured_s_per_pick"] == 24.5


def test_time_20_picks_instead_never_brings_the_numbers_back_whatever_the_timing():
    out = _timing_instead(2, SW_SHORT)
    # a timing the model cannot follow is sent as it is; the check then says plainly that nothing was checked
    assert out["card"] == ["owner-fix-numbers|cal-capacity", "owner-fix-stopwatch|cal-stopwatch-instead"]
    assert out["jobs"] == 1 and out["cap"] is None and out["fin"] is None and out["sw"]["floored"] is True


def test_a_page_opened_by_link_works_on_the_owners_floor_and_numbers():
    out = _run("""
      (async () => {
        const own = Object.assign(clone(bundle0), {story_id: 'own-t1', config: Object.assign(clone(cfg0), {layout: {n_aisles: 14}}),
          intake: {checklist: [{item: 'floor', status: 'done', by: 'owner'}], method: 'preset'},
          calibration: {gate: 'failed', lines: [], assumptions: []},
          calibration_result: {level: 'failed', period: 'april', sentences: [{id: 'gate_failed_capacity', text: 'x'}],
            knob: {shelf_s_per_line: 8, source: 'stopwatch'},
            numbers: [{id: 'capacity', owner: 40, kind: 'rough', metric: 'orders_per_day'}, {id: 'finish_time', owner: '16:30', kind: 'rough'}]}});
        win.fetch = async () => ({ok: true, status: 200, json: async () => clone(own)});
        await F.init();
        F.go(2);
        const st = F.state();
        const seeded = {aisles: st.config.layout.n_aisles, given: st.given, cap: st.answers.capacity.value,
          period: st.answers.period, sw: st.stopwatch, floor: (st.checklist || []).some((c) => c.item === 'floor' && c.status === 'done'),
          blockers: F.museBlockers().map((b) => b.id)};
        fire('#owner-fix-numbers');
        // the editor shows the seeded numbers; the stopwatch door builds on the owner's floor
        const editor = (q(full(), '#owner-fix-here')[0] || {}).innerHTML || '';
        F.go(2);
        F.runAct('cal-stopwatch');
        const d = doorLog.questions;
        console.log(JSON.stringify({seeded, editor, doorAisles: d.state.config.layout.n_aisles, doorGiven: d.state.given}));
      })();
    """)
    s = out["seeded"]
    assert s["aisles"] == 14 and s["given"] == {"capacity_value": 40, "finish_time": "16:30"}
    assert s["cap"] == 40 and s["period"] == "april" and s["sw"] == {"shelf_s_per_line": 8} and s["floor"] is True
    # the page is what the story was built from: no "out of date", and the door builds on the owner's floor
    assert 'value="40"' in out["editor"] and 'value="16:30"' in out["editor"]
    assert "stale" not in s["blockers"] and out["doorAisles"] == 14 and out["doorGiven"]["capacity_value"] == 40


def test_a_not_checked_card_whose_stopwatch_line_suggests_the_order_file_has_that_press():
    out = _run("""
      (async () => {
        await boot({calibration: {gate: 'not_checked', lines: [], assumptions: []},
          calibration_result: {level: 'not_checked', numbers: [], sentences: [{id: 'gate_not_checked', text: 'x'}]}});
        F.update({stopwatch: %s});
        F.adoptBuild(F.bundle());
        F.go(2);
        console.log(JSON.stringify({card: %s}));
      })();
    """ % (SW_SHORT, CARD_BUTTONS))
    assert out["card"] == ["owner-fix-numbers|cal-capacity", "owner-fix-stopwatch|cal-stopwatch", "owner-fix-orders|load-orders"]


def test_the_stopwatch_line_never_names_a_shelf_time_the_model_will_not_use():
    js = (OWNER / "doors.js").read_text(encoding="utf-8")
    assert "if (sw.floored) {" in js and "so the model cannot use it." in js

def test_ask_on_a_story_opened_by_link_sends_the_stopwatch_shelf_time_its_check_used():
    out = _run("""
      (async () => {
        await boot({calibration: {gate: 'partly_checked', lines: [], assumptions: []},
          calibration_result: {level: 'partly_checked', numbers: [], period: 'march',
            sentences: [{id: 'gate_partly', text: 'Checked against your stopwatch timing.'}],
            knob: {shelf_s_per_line: 8, setup_s: 30, walk_m_per_s: 1, source: 'stopwatch'}}});
        F.confirmLines();
        const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current', funnel: {asked: false, ideas: [], header: {en: 'x'}}});
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        const before = posts.length;
        fire('#ask-improve');
        await new Promise((r) => setTimeout(r, 50));
        const sent = posts[posts.length - 1] || null;
        console.log(JSON.stringify({jobs: posts.length - before, stopwatch: sent && sent.stopwatch}));
      })();
    """)
    assert out["jobs"] == 1 and out["stopwatch"]["shelf_s_per_line"] == 8


def test_step_five_says_what_a_stopwatch_alone_checked():
    js = (OWNER / "owner_results.js").read_text(encoding="utf-8")
    assert 'gate = "checked against your stopwatch timing"' in js


def test_step_three_header_names_the_reason_in_plain_words():
    out = _run("""
      (async () => {
        await boot();
        F.confirmLines();
        const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current',
          funnel: {asked: false, ideas: [], header: {en: 'Muse was not asked: Calibration gate is not_checked.'}}});
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        console.log(JSON.stringify({html: text(page())}));
      })();
    """)
    assert "Muse was not asked: The model check has not passed yet." in out["html"]
    assert "not_checked" not in out["html"]


# --- E10, E11: steps 3 to 5 --------------------------------------------------------------------------------------
def test_steps_four_and_five_with_no_plan_carry_ask_now_with_the_goal_named_and_ask_once():
    out = _run("""
      (async () => {
        await boot();
        F.confirmLines();
        const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current', options: [],
          funnel: {asked: false, ideas: [], header: {en: 'Muse has not been asked yet'}}});
        pollStatus = 'error'; pollResult = 'the job stopped';
        const gone = [];
        const ctx = {bundle: b, go: (n) => { gone.push(n); R.renderScreen3(screenEl, ctx, b); }};
        R.renderScreen4(screenEl, ctx, b);
        const four = text(page());
        fire('#no-ask-now');
        await new Promise((r) => setTimeout(r, 120));
        const asked = posts.filter((p) => p.improve === true);
        R.renderScreen5(screenEl, ctx, b);
        const five = text(page());
        R.setGoal('walking');
        R.renderScreen4(screenEl, ctx, b);
        fire('#no-pick-goal');
        console.log(JSON.stringify({four, five, gone, asked: asked.length, goal: asked[0] && asked[0].goal,
          arrived: focusLog.filter((k) => k.indexOf('id="goal-card"') >= 0).length}));
      })();
    """)
    assert "No plan yet: Muse has not been asked." in out["four"]
    assert "Ask Muse now: Improve the whole process" in out["four"] and "Pick a different goal first" in out["four"]
    assert "pick a goal below" not in out["four"] and "No plan yet" in out["five"]
    assert out["gone"][0] == 3 and out["asked"] == 1 and out["goal"] == "everything"
    assert out["gone"][-1] == 3 and out["arrived"] >= 1


def test_a_plan_on_the_owners_floor_still_has_a_goal_card_and_ask_again_and_examples_keep_their_gate():
    out = _run("""
      (async () => {
        await boot();
        const mk = (sid) => ({story_id: sid, diagnosis: {en: 'x'}, stage: 'improved', goal: {id: 'everything'},
          funnel: {asked: true, header: {en: 'x'}, footer: {en: 'f'}, held_out: {en: 'h'}, days_tested: 20,
            ideas: [{id: 'i1', round: 1, verdict: 'verified', title: {en: 'Idea one'}, practice: {en: 'Idea one'}}]}});
        const own = mk('own-t1');
        R.renderScreen3(screenEl, {bundle: own, go: F.go}, own);
        const a = page();
        R.setGoal('walking');
        R.renderScreen3(screenEl, {bundle: own, go: F.go}, own);
        const b = page();
        const ex = mk('A');
        R.renderScreen3(screenEl, {bundle: ex, go: F.go}, ex);
        console.log(JSON.stringify({a: text(a), goalCard: (a.match(/id="goal-card"/g) || []).length, pinnedFirst: b.indexOf('id="goal-card"') < b.indexOf('What Muse tried'),
          lateFirst: a.indexOf('id="goal-card"') > a.indexOf('What Muse tried'), example: has('#ask-improve') + ':' + text(page()).indexOf('Ask Muse')}));
      })();
    """)
    assert "Ask Muse again with this goal" in out["a"] and "This replaces the plan on steps 4 and 5." in out["a"]
    assert out["goalCard"] == 1 and out["pinnedFirst"] is True and out["lateFirst"] is True
    assert out["example"] == "0:-1"


# --- E20, E16: standard assumptions, the order file --------------------------------------------------------------
def test_standard_lines_carry_a_load_my_order_file_button_and_the_confirm_card_rows_a_change_button():
    out = _run("""
      (async () => {
        await boot();
        F.update({config: Object.assign(clone(cfg0), {people: [{role: 'picker'}], carriers: [{name: 'Truck', pickup: '16:00'}],
          shift: {start: '07:00', end: '15:00'}, orders: {per_day: 68}}), method: 'floor editor',
          checklist: [ITEM('floor', 'done', 'floor editor'), ITEM('orders', 'todo', '')]});
        F.go(1);
        const html = page();
        const rows = q(html, '#owner-confirm-assume button').slice(0, 4).map((b) => b.getAttribute('data-act') + ':' + (b.getAttribute('data-arg') || ''));
        fire('#owner-build-hint [data-act="load-orders"]');
        console.log(JSON.stringify({rows, hint: text(html).indexOf('No order file yet: we will use a standard day of about 68 orders.') >= 0,
          door: doorLog.orders && doorLog.orders.focus, f: lastFocus()}));
      })();
    """)
    assert out["hint"] and out["door"] == "file" and 'type="file"' in out["f"]
    assert out["rows"] == ["load-orders:", "assume-change:crew", "assume-change:shift", "assume-change:trucks"]


def test_the_standard_row_buttons_open_the_exact_field():
    out = _run("""
      (async () => {
        await boot();
        const got = {};
        for (const [arg, key] of [['crew', 'n_pickers'], ['shift', 'shift_start'], ['trucks', 'pickup']]) {
          F.runAct('assume-change', arg);
          got[arg] = [doorLog.questions.group, doorLog.questions.focus];
        }
        F.go(4);
        F.runAct('load-orders');
        got.orders = [doorLog.orders.focus, hashScreen()];
        console.log(JSON.stringify(got));
      })();
    """)
    assert out == {"crew": ["crew_money", "n_pickers"], "shift": ["crew_money", "shift_start"],
                   "trucks": ["trucks", "pickup"], "orders": ["file", 1]}


def test_step_five_gives_the_tagged_standard_day_line_a_load_my_order_file_button():
    out = _run("""
      (async () => {
        await boot();
        const b = Object.assign(F.bundle(), {options: [{id: 'o1', title: {en: 'Plan'}, practice: {en: 'Plan'}, kind: 'muse', changes: [], numbers: {}, plan: []}],
          recommended: 'o1', calibration: {gate: 'checked', lines: [],
            assumptions: [{en: 'A standard day sized to your floor: it has room for 10 products. Load your order file for your real days.', action: 'orders'}, {en: 'Another line'}]}});
        R.renderScreen5(screenEl, {bundle: b, go: F.go}, b);
        const n = q(page(), '.assume-orders').length;
        fire('.assume-orders');
        console.log(JSON.stringify({n, door: doorLog.orders.focus, screen: hashScreen()}));
      })();
    """)
    assert out == {"n": 1, "door": "file", "screen": 1}


# --- E25: a failed build keeps its fixes ----------------------------------------------------------------------------
def test_a_floor_too_small_shows_its_fixes_and_try_again_on_every_screen_that_prints_the_error():
    out = _run("""
      (async () => {
        win.LayoutEditor = {fitFixes: (layout, need, have) => [{label: 'Use 16 aisles (room for 3,840)', set: {n_aisles: 16}}]};
        await boot();
        F.setRule('cart', 'k');
        pollStatus = 'error'; pollResult = 'not enough bins: need 3826, have 2640';
        await F.simulate({early: true});
        const step2 = page();
        F.go(1);
        const step1 = page();
        pollStatus = 'done'; pollResult = null;
        const before = posts.length;
        fire('[data-fit-fix="0"]');
        await new Promise((r) => setTimeout(r, 100));
        console.log(JSON.stringify({s2: text(step2), s1: text(step1), fixId: step1.indexOf('id="owner-fit-fixes"') + step2.indexOf('id="owner-fit-fixes"'),
          again1: q(step1, '[data-act="try-again"]').length, fixes2: q(step2, '.owner-fit-fixes button').length,
          aisles: F.state().config.layout.n_aisles, jobs: posts.length - before}));
      })();
    """)
    assert "Your floor has room for 2,640 products, but your orders use 3,826." in out["s2"]
    assert "Use 16 aisles (room for 3,840)" in out["s2"] and "Use 16 aisles (room for 3,840)" in out["s1"]
    assert out["fixId"] == -2 and out["again1"] == 1 and out["fixes2"] >= 1
    assert out["aisles"] == 16 and out["jobs"] == 1


def test_a_stopped_simulation_hides_the_cards_that_would_only_run_it_again():
    out = _run("""
      (async () => {
        await boot();
        F.setRule('cart', 'k');
        pollStatus = 'error'; pollResult = 'no show day could be simulated';
        await F.simulate({early: true});
        F.go(2);
        const stuck = {stale: has('#owner-stale'), recheck: has('#owner-recheck'), failedCard: has('#owner-sim-failed'),
          errors: (page().match(/We could not run a normal day/g) || []).length,
          blocker: text(page()).indexOf('See what stopped the last simulation') >= 0};
        // a network error is different: running again can work, so the stale card stays
        pollResult = 'failed to fetch';
        await F.simulate({early: true});
        F.go(2);
        const net = {stale: has('#owner-stale'), recheck: has('#owner-recheck')};
        console.log(JSON.stringify({stuck, net}));
      })();
    """)
    assert out["stuck"] == {"stale": 0, "recheck": 0, "failedCard": 1, "errors": 1, "blocker": True}
    assert out["net"] == {"stale": 1, "recheck": 1}


# --- E27, E31: Muse off, the goal card -----------------------------------------------------------------------------
def test_muse_off_is_said_in_the_owners_words_with_the_environment_line_apart():
    out = _run("""
      (async () => {
        await boot();
        F.confirmLines();
        const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current',
          funnel: {asked: true, ideas: [], muse_offline: true, header: {en: 'x'}, footer: {en: 'f'}, held_out: {en: 'h'}}});
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        const three = text(page());
        const b2 = Object.assign(clone(b), {options: []});
        R.renderScreen4(screenEl, {bundle: b2, go: F.go}, b2);
        console.log(JSON.stringify({three, four: text(page())}));
      })();
    """)
    for key in ("three", "four"):
        assert "Muse is off in this studio: Ask still tests the textbook rule on your floor, but no new ideas are suggested." in out[key]
        assert "For whoever runs FloorLab: start the studio with MODEL_API_KEY set" in out[key]
        assert "Muse is not connected" not in out[key]


def test_the_default_goal_lists_its_six_levers_and_the_last_chip_answers_a_press():
    out = _run("""
      (async () => {
        await boot();
        F.confirmLines();
        const b = Object.assign(F.bundle(), {diagnosis: {en: 'x'}, stage: 'current', funnel: {asked: false, ideas: [], header: {en: 'x'}}});
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        const everything = {list: q(page(), '.goal-lever-list li').length, chips: has('.goal-chip'), words: text(page()).indexOf('This goal lets Muse change all six. To choose fewer, pick another goal.') >= 0};
        R.setGoal('crew');
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        const chips = q(page(), '.goal-chip');
        const disabled = chips.filter((c) => c.disabled).length;
        // switch off all but one chip, then press the last one that is on
        for (const c of chips.slice(0, chips.length - 1)) { fire('.goal-chip[data-lever="' + c.getAttribute('data-lever') + '"]'); R.renderScreen3(screenEl, {bundle: b, go: F.go}, b); }
        const last = q(page(), '.goal-chip[aria-pressed="true"]');
        fire('.goal-chip[aria-pressed="true"]');
        R.renderScreen3(screenEl, {bundle: b, go: F.go}, b);
        console.log(JSON.stringify({everything, disabled, on: last.length, note: text(page()).indexOf('Muse needs at least one thing it may change.') >= 0,
          lastDisabled: q(page(), '.goal-chip[aria-pressed="true"]').filter((c) => c.disabled).length}));
      })();
    """)
    assert out["everything"] == {"list": 6, "chips": 0, "words": True}
    assert out["disabled"] == 0 and out["on"] == 1 and out["note"] is True and out["lastDisabled"] == 0


# --- E30: the view tabs ---------------------------------------------------------------------------------------------
def test_the_view_tabs_stay_on_and_a_press_before_the_end_skips_to_the_end_and_sets_the_view():
    out = _run("""
      (async () => {
        const log = {skip: 0, views: [], handlers: {}};
        win.OwnerStage = {create: () => ({on(ev, fn) { log.handlers[ev] = fn; }, skipToEnd() { log.skip += 1; if (log.handlers.end) log.handlers.end(); },
          setView(v) { log.views.push(v); }, play() {}, timeline: () => null, destroy() {}, ctl: {}})};
        await boot();
        F.go(2);
        const tabs = q(page(), '.owner-view-tab');
        const disabled = tabs.filter((t) => t.disabled).length;
        fire('[data-view="2"]');
        fire('[data-view="3"]');
        console.log(JSON.stringify({n: tabs.length, disabled, skip: log.skip, views: log.views, ended: F.status().day_ended}));
      })();
    """)
    assert out == {"n": 4, "disabled": 0, "skip": 1, "views": ["daybars", "floormap"], "ended": True}


def test_without_a_drawing_the_views_card_says_so_and_offers_the_reload():
    js = (OWNER / "owner.js").read_text(encoding="utf-8")
    assert "The day could not be drawn." in js and '"Reload the page"' in js and "if (!S.stage)" in js
    out = _run("""
      (async () => {
        await boot();
        F.go(2);
        F.runAct('reload');
        console.log(JSON.stringify({reloads, tabs: has('.owner-view-tab[disabled]')}));
      })();
    """)
    assert out == {"reloads": 1, "tabs": 0}


def test_new_buttons_use_owner_words_and_no_title_attributes():
    out = _run("""
      (async () => {
        await boot(%s);
        const seen = [];
        F.go(2); seen.push(page());
        F.go(1); seen.push(page());
        F.update({config: {}, method: 'floor editor', checklist: [ITEM('floor', 'todo', 'floor editor')]});
        F.go(1); seen.push(page());
        win.location.hash = '#owner?story=own-t1&screen=3'; F.go(3); seen.push(page());
        console.log(JSON.stringify(seen));
      })();
    """ % json.dumps(NOT_CHECKED))
    for html in out:
        words = re.sub(r"<[^>]*>", " ", html).lower()
        for bad in ("template", "bundle", "job", "calibration", "answers.period", "bad clock"):
            assert not re.search(r"\b%s\b" % re.escape(bad), words), (bad, words[:200])
        assert "title=" not in html and ":hover" not in html
    css = (OWNER / "owner.css").read_text(encoding="utf-8") + (OWNER / "owner_results.css").read_text(encoding="utf-8")
    assert ":hover" not in css
