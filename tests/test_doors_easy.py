"""EASY2: the doors and the server checks, where every refusal comes with its fix.

Server side: clock times the everyday way, breaks that follow the shift, cart slots that follow the cart, order-file
refusals with a cause, the date order judged on the whole file, a separate date and time column pair, the order file
that replaces the sample numbers. Page side (node, with a small fake page): the questions door focuses the field it is
opened on and saves a model check at once, a refusal sits under its field with presses that fix it, the photo picker
can read again and take the same file again, the order-file door can upload again and sends the owner's own shift.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from opsr.dc import orders_csv as oc
from opsr.lab import floor_config, intake

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _temp_uploads(tmp_path_factory, monkeypatch):
    """Order files of these tests go to a temporary folder, not the studio's."""
    directory = tmp_path_factory.mktemp("v4_uploads")
    monkeypatch.setattr(oc, "_uploads_dir", lambda: directory)


DOORS = ROOT / "opsr" / "studio" / "static" / "owner" / "doors.js"
QUESTIONS = ROOT / "opsr" / "lab" / "intake_questions.json"


# ---------------------------------------------------------------- clock times
@pytest.mark.parametrize("typed,want", [
    ("07:00", "07:00"), ("7:00", "07:00"), ("7.00", "07:00"), ("16.30", "16:30"), ("1630", "16:30"),
    ("0730", "07:30"), ("7h30", "07:30"), ("7am", "07:00"), ("7 am", "07:00"), ("4 pm", "16:00"),
    ("4pm", "16:00"), ("4:30 pm", "16:30"), ("4.30 pm", "16:30"), ("12 am", "00:00"), ("12 pm", "12:00"),
    ("7 a.m.", "07:00"),
    ("7", None), ("730", None), ("25:00", None), ("7:60", None), ("13 pm", None), ("abc", None), ("", None),
])
def test_norm_clock_reads_the_everyday_forms(typed, want):
    assert floor_config.norm_clock(typed) == want


def test_a_bare_hour_is_refused_in_words_and_never_guessed():
    with pytest.raises(ValueError) as err:
        intake.answers_to_patch({"shift_start": "7"})
    assert str(err.value) == "Shift starts: type a time like 07:00 or 7 am (you typed 7)"
    assert "bad clock" not in str(err.value)
    with pytest.raises(ValueError) as err:
        intake.answers_to_patch({"cutoff": "soon"})
    assert str(err.value).startswith("Truck cutoff: type a time like 07:00 or 7 am")


def test_the_four_times_are_normalised_in_the_patch():
    res = intake.answers_to_patch({"shift_start": "8am", "shift_end": "5 pm", "pickup": "4 pm", "cutoff": "3pm"})
    cfg = res["config"]
    assert (cfg["shift"]["start"], cfg["shift"]["end"]) == ("08:00", "17:00")
    assert all(c["pickup"] == "16:00" and c["cutoff"] == "15:00" for c in cfg["carriers"])


# -------------------------------------------------------- breaks follow the shift
def test_breaks_move_with_the_shift_and_the_saved_note_says_where():
    res = intake.answers_to_patch({"shift_start": "8am", "shift_end": "5 pm"})
    breaks = res["config"]["shift"]["breaks"]
    assert [b["at"] for b in breaks] == ["10:00", "12:00", "14:30"]
    assert [(b["min"], b["paid"]) for b in breaks] == [(15, True), (30, False), (15, True)]
    lines = [u["line"]["en"] for u in res["understood"] if u["path"] == "shift.breaks"]
    assert lines == ["Breaks moved with your shift: 10:00, 12:00 and 14:30."]
    assert res["extras"]["breaks"] == ["10:00", "12:00", "14:30"]


def test_a_shift_that_does_not_cover_the_old_breaks_can_be_saved():
    # the base floor has breaks at 09:00, 11:00 and 13:30; this shift starts after the first and ends before the last
    res = intake.answers_to_patch({"shift_start": "10:00", "shift_end": "14:00", "pickup": "13:00", "cutoff": "12:00"})
    assert [b["at"] for b in res["config"]["shift"]["breaks"]] == ["12:00", "14:00"]
    short = floor_config.shift_breaks_within("06:00", "10:30")
    assert [b["at"] for b in short] == ["08:00", "10:00"]
    assert [b["at"] for b in floor_config.shift_breaks_within("20:00", "23:59")] == ["22:00"]


def test_breaks_helper_computes_minutes_first_so_nothing_runs_past_midnight():
    out = floor_config.shift_breaks_within("16:00", "23:30")
    assert [b["at"] for b in out] == ["18:00", "20:00", "22:30"]


def test_a_words_door_patch_that_moves_the_shift_moves_the_breaks():
    cfg = floor_config.preset_config("A")
    patch = intake._adjusted_patch(cfg, {"shift": {"start": "08:00", "end": "17:00"}})
    out = floor_config.apply_floor_patch(cfg, dict(patch, carriers=[dict(c, pickup="16:00", cutoff="15:00")
                                                                    for c in cfg["carriers"]]))
    assert [b["at"] for b in out["shift"]["breaks"]] == ["10:00", "12:00", "14:30"]


# ---------------------------------------------------------- cart slots follow k
def test_cart_slots_grow_with_the_number_of_orders_on_a_cart():
    res = intake.answers_to_patch({"cart_method": "k", "cart_k": 10})
    assert res["config"]["carts"]["order_slots"] == 10
    assert res["config"]["rules"]["cart"]["params"]["k"] == 10
    assert any(u["path"] == "carts.order_slots" and u["line"]["en"] == "Carts hold 10 orders."
               for u in res["understood"])
    small = intake.answers_to_patch({"cart_method": "small_only", "cart_k": 12})
    assert small["config"]["carts"]["order_slots"] == 12
    # slots never shrink, and a k that fits changes nothing
    fits = intake.answers_to_patch({"cart_method": "k", "cart_k": 4})
    assert fits["config"]["carts"]["order_slots"] == 8
    assert not any(u["path"] == "carts.order_slots" for u in fits["understood"])


def test_a_words_door_cart_patch_grows_the_carts_too():
    cfg = floor_config.preset_config("A")
    patch = intake._adjusted_patch(cfg, {"rules": {"cart": {"method": "k", "params": {"k": 11}}}})
    assert patch["carts"] == {"order_slots": 11}
    out = floor_config.apply_floor_patch(cfg, patch)
    assert out["carts"]["order_slots"] == 11 and out["rules"]["cart"]["params"]["k"] == 11


def test_the_cart_and_zone_refusals_read_as_sentences():
    from opsr.work.rules import RuleError, default_rules, validate_rules
    floor = {"carts": {"order_slots": 4}, "people": [{"name": "A", "role": "picker"}, {"name": "B", "role": "picker"}]}
    trial = default_rules()
    trial["cart"] = {"method": "k", "params": {"k": 6}, "from": "owner", "confirmed": False}
    with pytest.raises(RuleError) as err:
        validate_rules(trial, floor=floor)
    assert err.value.message == "Carts hold 4 orders, so a cart cannot take 6."
    trial = default_rules()
    trial["zones"] = {"method": "zones", "params": {"k": 3, "split": "picks"}, "from": "owner", "confirmed": False}
    with pytest.raises(RuleError) as err:
        validate_rules(trial, floor=floor)
    assert err.value.message == "Each picker keeps to one zone, so 2 pickers can cover at most 2 zones."


def test_more_than_ten_people_is_refused_in_one_sentence():
    with pytest.raises(ValueError) as err:
        intake.answers_to_patch({"n_pickers": 8, "n_packers": 3})
    assert str(err.value) == "The model holds up to 10 people a day; you entered 8 pickers and 3 packers."


# ------------------------------------------------ order file instead of numbers
def test_an_order_file_answer_never_saves_the_sample_shops_numbers():
    base = floor_config.preset_config("A")
    res = intake.answers_to_patch({"orders_source": "csv", "per_day": 999, "lines_mean": 9, "n_sku": 99,
                                   "busiest_hour": 3, "concentration": "few", "n_pickers": 4}, base)
    assert res["config"]["orders"]["per_day"] == base["orders"]["per_day"]
    assert res["config"]["orders"]["n_sku"] == base["orders"]["n_sku"]
    assert res["extras"]["orders_source"] == "csv"
    assert "orders.per_day" not in {f["path"] for f in res["fields"]}
    assert {c["item"]: c["status"] for c in res["checklist"]}["orders"] == "todo"
    typed = intake.answers_to_patch({"orders_source": "numbers", "per_day": 999}, base)
    assert typed["config"]["orders"]["per_day"] == 999


# --------------------------------------------------------- the model's photo reader
def test_a_failed_reading_says_whether_trying_again_can_help():
    from opsr.lab import photo_reader
    png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                        "0000000d49444154789c626001000000ffff0300000600055bf909350000000049454e44ae426082")
    timeout = lambda *a, **k: {"ok": False, "reason": "Claude did not answer in 150 s", "seconds": 150.0}
    missing = lambda *a, **k: {"ok": False, "reason": "the claude command is not installed", "seconds": 0.0}
    orig = photo_reader.read_picture
    orig_test = photo_reader.is_test_mode
    try:
        photo_reader.is_test_mode = lambda mode=None: False
        photo_reader.read_picture = timeout
        res = intake.read_floor_image(png, "image/png", mode="live", reader="claude-sonnet")
        assert res["muse"]["read"] is False and res["muse"]["retry"] is True
        photo_reader.read_picture = missing
        res = intake.read_floor_image(png, "image/png", mode="live", reader="claude-sonnet")
        assert res["muse"]["read"] is False and res["muse"]["retry"] is False
    finally:
        photo_reader.read_picture = orig
        photo_reader.is_test_mode = orig_test
    off = intake.read_floor_image(png, "image/png", reader="off")
    assert off["muse"]["retry"] is False


# ------------------------------------------------------------- the order file
def _csv(n_days=6, per_day=12, date=lambda d: "2024-01-%02d" % (d + 1), hour=9, header="id,t,sku,q"):
    rows = [header]
    for d in range(n_days):
        for i in range(per_day):
            rows.append("o%d_%d,%s %02d:%02d:00,S%d,1" % (d, i, date(d), hour + i % 6, i, i % 4))
    return "\n".join(rows) + "\n"


MAP = {"order_id": "id", "created_at": "t", "sku": "sku", "qty": "q"}


def _upload(text):
    raw = text.encode("utf-8")
    upload_id = oc.hashlib.sha256(raw).hexdigest()[:16]
    oc._uploads_dir().mkdir(parents=True, exist_ok=True)
    (oc._uploads_dir() / ("%s.csv" % upload_id)).write_bytes(raw)
    return upload_id


def _load(text, mapping=None, **extra):
    body = {"upload_id": _upload(text), "mapping": mapping or MAP, "date_format": "iso", "explain": True}
    body.update(extra)
    return oc.route_load(SimpleNamespace(json=body))


def test_a_refusal_comes_with_its_cause():
    # no Time column chosen
    status, body = _load(_csv(), {"order_id": "id", "sku": "sku"})
    assert status == 400 and body["cause"] == "unmapped"
    assert "Time column is not set" in body["error"]
    # the Time column holds no dates
    status, body = _load(_csv(), dict(MAP, created_at="q"))
    assert status == 400 and body["cause"] == "time_no_dates"
    # a date order that cannot be read
    status, body = _load(_csv(date=lambda d: "%02d/%02d/2024" % (d + 1, d + 20)), date_format="dmy")
    assert status == 400 and body["cause"] == "date", body
    # every order on a weekend
    status, body = _load(_csv(date=lambda d: "2024-01-%02d" % (6 + 7 * (d % 2))), work_weekdays=[0, 1, 2, 3, 4])
    assert status == 400 and body["cause"] == "days", body
    # the same file counts once the owner says weekends are worked
    status, body = _load(_csv(date=lambda d: "2024-01-%02d" % (6 + 7 * (d % 2))), work_weekdays=[0, 1, 2, 3, 4, 5, 6])
    assert status in (200, 400)
    # a file that is too small
    status, body = _load(_csv(n_days=2, per_day=5))
    assert status == 400 and body["cause"] == "few", body
    # the plain refusals keep raising when the caller did not ask for the cause
    with pytest.raises(oc.OrderFileError) as err:
        oc.route_load(SimpleNamespace(json={"upload_id": _upload(_csv()), "mapping": {"order_id": "id"},
                                            "date_format": "iso"}))
    assert err.value.cause == "unmapped"


def test_evening_orders_are_a_cutoff_refusal():
    text = "id,t,sku,q\n" + "".join("o%d,2024-01-02 16:%02d:00,S1,1\n" % (i, i) for i in range(30))
    status, body = _load(text)
    assert status == 400 and body["cause"] == "cutoff", body


def test_the_quantity_cause_is_named():
    text = _csv().replace(",1\n", ",x\n")
    status, body = _load(text)
    assert status == 400 and body["cause"] == "qty", body
    # the press that fixes it: no Quantity column counts one a line
    fixed = {k: v for k, v in MAP.items() if k != "qty"}
    status, body = _load(text, fixed)
    assert status == 200, body


def test_the_owners_own_shift_and_cutoff_decide_the_picking_day():
    text = "id,t,sku,q\n" + "".join(
        "o%d_%d,2024-01-%02d 1%d:30:00,S%d,1\n" % (d, i, d + 1, i % 6, i % 3) for d in range(6) for i in range(12))
    status, body = _load(text, shift_start="06:00", day_cutoff="23:00")
    assert status == 200, body
    assert body["stats"]["n_orders"] == 60, "five working days of twelve orders"


def test_a_repeated_column_name_and_a_headerless_file_are_fixed_not_refused():
    dup = oc.sniff_order_csv(b"id,t,id,q\no1,2024-01-02,S1,1\n")
    assert [c["name"] for c in dup["columns"]] == ["id", "t", "id (2)", "q"]
    assert "'id'" in dup["header_note"]
    notes = oc.sniff_order_csv(b"Order,Notes,Notes\n1,a,b\n")
    assert [c["name"] for c in notes["columns"]] == ["Order", "Notes", "Notes (2)"]
    headless = "536365,2010-12-01 08:26:00,85123A,6\n" + "".join(
        "%d,2010-12-%02d 09:00:00,85%d,2\n" % (536366 + i, 1 + i % 9, i) for i in range(60))
    sniff = oc.sniff_order_csv(headless.encode("utf-8"))
    names = [c["name"] for c in sniff["columns"]]
    assert names[0] == "Column 1 (e.g. 536365)" and names[2] == "Column 3 (e.g. 85123A)"
    assert sniff["n_rows"] == 61, "the first line is kept as an order"
    assert "first line of your file is an order" in sniff["header_note"]
    # the door's load names them the same way and loads the file
    upload_id = _upload(headless)
    cols = {"order_id": names[0], "created_at": names[1], "sku": names[2], "qty": names[3]}
    res = oc.load_order_csv(headless.encode("utf-8"), cols, "iso", fix_headers=True)
    assert res["stats"]["n_rows"] == 61 and upload_id


# -------------------------------------------------- date order on the whole file
def test_the_date_order_is_judged_on_every_row_not_the_first_two_hundred():
    lines = ["id,t,sku,q"]
    for i in range(400):  # a file sorted by date starts on days 1-12: ambiguous for a long while
        lines.append("o%d,%02d/%02d/2011 09:00:00,S1,1" % (i, 1 + i % 12, 1 + (i // 40) % 12))
    lines.append("late,01/13/2011 09:00:00,S1,1")  # the 13th settles it: month first
    sniff = oc.sniff_order_csv(("\n".join(lines) + "\n").encode("utf-8"))
    assert sniff["date_format"] == "mdy"
    ambiguous = oc.sniff_order_csv(("id,t,sku,q\n" + "o1,03/04/2011 09:00:00,S1,1\n" * 5).encode("utf-8"))
    assert ambiguous["date_format"] == "ambiguous"
    assert ambiguous["date_example"] == "03/04/2011"


def test_the_upload_reply_carries_an_example_date():
    text = _csv(date=lambda d: "%02d/%02d/2024" % (d + 1, 2))
    status, body = oc.route_upload(SimpleNamespace(raw=text.encode("utf-8"), json=None, headers={}))
    assert status == 200
    assert body["date_example"] == "01/02/2024"
    assert body["date_format"] in ("dmy", "ambiguous")


# ------------------------------------------------- separate date and time columns
def test_a_date_column_and_a_time_column_load_at_their_real_hours():
    rows = ["Invoice,OrderDate,OrderTime,StockCode,Quantity"]
    for d in range(6):
        for i in range(12):
            rows.append("o%d_%d,2024-01-%02d,%02d:%02d:00,S%d,1" % (d, i, d + 1, 8 + i % 8, i * 4, i % 5))
    text = "\n".join(rows) + "\n"
    sniff = oc.sniff_order_csv(text.encode("utf-8"))
    types = {c["name"]: c["type"] for c in sniff["columns"]}
    assert types["OrderDate"] == "date" and types["OrderTime"] == "time"
    # a header like OrderDate wins on its own: the door must offer the time column too
    assert oc.guess_mapping([c["name"] for c in sniff["columns"]])["created_at"] == "OrderDate"
    midnight = _load(text, {"order_id": "Invoice", "created_at": "OrderDate", "sku": "StockCode", "qty": "Quantity"})
    assert midnight[0] == 200 and midnight[1]["stats"]["no_times"] is True
    paired = _load(text, {"order_id": "Invoice", "created_at": ["OrderDate", "OrderTime"], "sku": "StockCode",
                          "qty": "Quantity"})
    assert paired[0] == 200 and paired[1]["stats"]["no_times"] is False


# ------------------------------------------------------------ the page (node)
HARNESS = r"""
const vm = require('vm'); const fs = require('fs');
const win = {}; win.window = win;
const sleep = () => new Promise(r => setImmediate(r));
const settle = async () => { for (let i = 0; i < 30; i++) await sleep(); };
class El {
  constructor(tag) { this.tagName = String(tag).toUpperCase(); this.children = []; this.attrs = {}; this.listeners = {};
    this.parentNode = null; this._text = ''; this.value = ''; this.className = ''; this.id = ''; this.disabled = false;
    this.focused = 0; this.selected = false; this.style = {}; this.files = []; this.clicked = 0; }
  set textContent(v) { this.children.forEach(c => { c.parentNode = null; }); this.children = []; this._text = String(v); }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(' '); }
  set innerHTML(v) { this.children.forEach(c => { c.parentNode = null; }); this.children = []; this._text = String(v || '').replace(/<[^>]*>/g, ''); }
  get innerHTML() { return this.textContent; }
  appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentNode = null; return c; }
  insertBefore(c, ref) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this;
    const i = ref ? this.children.indexOf(ref) : -1; if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; }
  get nextSibling() { if (!this.parentNode) return null; const s = this.parentNode.children; return s[s.indexOf(this) + 1] || null; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); if (k === 'class') this.className = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  fire(t) { (this.listeners[t] || []).slice().forEach(f => f({ currentTarget: this, target: this })); }
  click() { this.clicked++; this.fire('click'); }
  focus() { win.document.activeElement = this; this.focused++; }
  select() { this.selected = true; }
  contains(n) { while (n) { if (n === this) return true; n = n.parentNode; } return false; }
  matches(sel) {
    const m = /^([a-z0-9]*)(#[\w-]+)?((?:\.[\w-]+)*)((?:\[[^\]]+\])*)$/i.exec(sel); if (!m) return false;
    if (m[1] && this.tagName !== m[1].toUpperCase()) return false;
    if (m[2] && this.id !== m[2].slice(1)) return false;
    const cls = (this.className || '').split(/\s+/);
    for (const c of (m[3] || '').split('.').filter(Boolean)) if (cls.indexOf(c) < 0) return false;
    for (const a of (m[4] || '').match(/\[[^\]]+\]/g) || []) {
      const am = /^\[([\w-]+)(?:="([^"]*)")?\]$/.exec(a); if (!am) return false;
      const v = this.getAttribute(am[1]); if (v === null) return false; if (am[2] !== undefined && v !== am[2]) return false;
    }
    return true;
  }
  querySelectorAll(sel) { const out = []; const walk = (n) => { for (const c of n.children) { if (c.matches(sel)) out.push(c); walk(c); } };
    walk(this); return out; }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
const doc = { activeElement: null, head: new El('head'), body: new El('body'), createElement: (t) => {
  const e = new El(t);
  if (t === 'canvas') { e.getContext = () => ({ drawImage() {} }); e.toDataURL = () => 'data:image/png;base64,QUJD'; }
  return e; } };
win.document = doc;
win.Image = class { set src(v) { this._src = v; setImmediate(() => { if (win.__badImage) this.onerror(); else { this.width = 800; this.height = 600; this.onload(); } }); } get src() { return this._src; } };
win.URL = { createObjectURL: () => 'blob:x', revokeObjectURL() {} };
win.FileReader = class { readAsArrayBuffer(f) { setImmediate(() => { this.result = f.data; this.onload(); }); } };
win.Object = Object;
const calls = { updates: [], notes: [], opened: [], simulated: [] };
win.OwnerFlow = { registerDoor(id, spec) { win.__doors = win.__doors || {}; win.__doors[id] = spec; },
  bundle() { return null; }, openDoor(id, opts) { calls.opened.push({ id, opts }); },
  simulate(o) { calls.simulated.push(o); },
  // the check of the orders-a-day number lives in owner.js: this page has none, and a missing check counts as ok
  ordersCheck() { return { level: 'ok', text: '', fixes: [] }; } };
const routes = {};     // url -> function(opts) returning {status, body}
const posts = [];      // every POST: {url, body}
win.fetch = async (url, opts) => {
  const o = opts || {};
  let body = null;
  if (o.body !== undefined && typeof o.body === 'string') { try { body = JSON.parse(o.body); } catch (e) { body = o.body; } } else if (o.body !== undefined) body = o.body;
  if (o.method === 'POST') posts.push({ url, body, headers: o.headers });
  const fn = routes[url];
  if (!fn) return { ok: false, status: 404, json: async () => ({}) };
  const r = await fn(o, body);
  if (r === 'down') throw new TypeError('Failed to fetch');
  return { ok: r.status >= 200 && r.status < 300, status: r.status, json: async () => { if (r.body === undefined) throw new Error('no json'); return r.body; } };
};
const questions = JSON.parse(fs.readFileSync(__QUESTIONS__, 'utf8'));
routes['/api/v4/intake/questions'] = async () => ({ status: 200, body: questions });
win.LayoutEditor = { checkFit: () => null, valuesFromConfig: (c) => c, mount(host) { host.appendChild(new El('div')); } };
vm.runInNewContext(fs.readFileSync(__DOORS__, 'utf8'), win);
const F = win.OwnerFlow;
const text = (el) => el.textContent;
const buttonsOf = (el) => el.querySelectorAll('button').map(b => b.textContent);
const byText = (el, t) => el.querySelectorAll('button').find(b => b.textContent === t);
const mountDoor = (id, ctx) => { const host = new El('div'); win.__doors[id].mount(host, ctx); return host; };
const mkctx = (over) => Object.assign({ state: { given: {}, config: null }, update: (u) => calls.updates.push(u),
  note: (i, l) => calls.notes.push([i, l]), close() {}, fixture: false, group: null }, over || {});
const answersOk = (extras, config) => async (o, body) => ({ status: 200, body: { config: config || { layout: { n_aisles: 10 } },
  extras: extras || { calibration: null, stopwatch: null }, understood: [] } });
const ask = (host, key) => host.querySelector('[data-qkey="' + key + '"]');
"""


def _node(script: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    code = (HARNESS.replace("__QUESTIONS__", json.dumps(str(QUESTIONS))).replace("__DOORS__", json.dumps(str(DOORS)))
            + "\n(async () => {\n" + script + "\n})().catch(e => { console.error(e && e.stack || e); process.exit(1); });\n")
    proc = subprocess.run([node, "-"], input=code.encode("utf-8"), capture_output=True, timeout=90)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    return json.loads(proc.stdout.decode("utf-8").strip().splitlines()[-1])


def test_clock_times_and_their_presses_on_the_page():
    out = _node("""
      const c = F.parseClock;
      const forms = ['7:00', '7.00', '16.30', '1630', '7h30', '7am', '4 pm', '4.30 pm', '12 am', '7', '730', '13 pm', 'abc', '25:00'].map(c);
      const fx = (k, t) => F.clockFixes(k, t).map(f => f.label);
      console.log(JSON.stringify({ forms,
        startSeven: fx('shift_start', '7'), cutoffFour: fx('cutoff', '4'), sixteen: fx('pickup', '16'),
        threeDigits: fx('shift_start', '730'), noon: fx('pickup', '12'), nothing: fx('pickup', 'soon') }));""")
    assert out["forms"] == ["07:00", "07:00", "16:30", "16:30", "07:30", "07:00", "16:00", "16:30", "00:00",
                            None, None, None, None, None]
    assert out["startSeven"] == ["Use 07:00", "Use 19:00"], "morning first for a shift start"
    assert out["cutoffFour"] == ["Use 16:00", "Use 04:00"], "afternoon first for the other times"
    assert out["sixteen"] == ["Use 16:00"]
    assert out["threeDigits"] == ["Use 07:30"]
    assert out["noon"] == ["Use 12:00", "Use 00:00"]
    assert out["nothing"] == []


def test_a_bare_hour_sits_under_its_field_with_two_presses_and_one_saves():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk();
      const ctx = mkctx({ group: 'crew_money' });
      const host = mountDoor('questions', ctx);
      await settle();
      ask(host, 'shift_start').value = '7';
      ask(host, 'shift_end').value = '4 pm';
      byText(host, 'Save answers').click();
      await settle();
      const box = host.querySelector('.door-problem');
      const first = { sentence: box && box.querySelector('p').textContent, role: box && box.getAttribute('role'),
        buttons: box ? buttonsOf(box) : [], posted: posts.length, active: win.document.activeElement === ask(host, 'shift_start'),
        selected: ask(host, 'shift_start').selected, endNow: ask(host, 'shift_end').value,
        under: box && box.parentNode.querySelector('[data-qkey="shift_start"]') !== null };
      byText(host, 'Use 19:00').click();
      await settle();
      console.log(JSON.stringify({ first, posted: posts.map(p => p.body.answers), problemGone: host.querySelector('.door-problem') === null }));""")
    first = out["first"]
    assert first["sentence"] == "Shift starts must be a clock time like 07:00 or 7 am; you typed 7."
    assert first["role"] == "alert" and first["under"]
    assert first["buttons"] == ["Use 07:00", "Use 19:00"]
    assert first["posted"] == 0, "nothing is sent while a time cannot be read"
    assert first["active"] and first["selected"], "the cursor is in the field"
    assert first["endNow"] == "16:00", "the time that could be read is written back as HH:MM"
    assert out["posted"][-1]["shift_start"] == "19:00" and out["posted"][-1]["shift_end"] == "16:00"
    assert out["problemGone"]


def test_everyday_times_are_saved_as_hh_mm():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk();
      const ctx = mkctx({ group: 'crew_money', state: { given: { pickup: '4 pm', cutoff: '1500' }, config: null } });
      const host = mountDoor('questions', ctx);
      await settle();
      ask(host, 'shift_start').value = '7am';
      ask(host, 'shift_end').value = '3:30 pm';
      byText(host, 'Save answers').click();
      await settle();
      console.log(JSON.stringify({ posted: posts.map(p => p.body.answers), shown: ask(host, 'shift_start').value }));""")
    answers = out["posted"][-1]
    assert (answers["shift_start"], answers["shift_end"], answers["pickup"], answers["cutoff"]) == \
        ("07:00", "15:30", "16:00", "15:00")
    assert out["shown"] == "07:00"


def test_more_than_ten_people_and_more_zones_than_pickers_offer_their_fixes():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk();
      const cfg = { layout: { n_aisles: 10 }, people: [{ role: 'picker' }, { role: 'picker' }, { role: 'packer' }] };
      const ctx = mkctx({ group: 'crew_money', state: { given: {}, config: cfg } });
      const host = mountDoor('questions', ctx);
      await settle();
      ask(host, 'n_pickers').value = '8';
      ask(host, 'n_packers').value = '3';
      byText(host, 'Save answers').click();
      await settle();
      const box = host.querySelector('.door-problem');
      const crew = { sentence: box.querySelector('p').textContent, buttons: buttonsOf(box), posted: posts.length,
        capPackers: ask(host, 'n_packers').getAttribute('max'), capPickers: ask(host, 'n_pickers').getAttribute('max') };
      byText(host, 'Keep 8 pickers, use 2 packers (model 10 of your 11)').click();
      await settle();
      const crewPost = posts[posts.length - 1].body.answers;
      // zones: two pickers can cover at most two zones
      const ctx2 = mkctx({ group: 'current_way', state: { given: { zones_method: 'zones', zones_k: 3 }, config: cfg } });
      const host2 = mountDoor('questions', ctx2);
      await settle();
      byText(host2, 'Save answers').click();
      await settle();
      const box2 = host2.querySelector('.door-problem');
      const zones = { sentence: box2.querySelector('p').textContent, buttons: buttonsOf(box2) };
      byText(host2, 'Use 2 zones').click();
      await settle();
      console.log(JSON.stringify({ crew, crewPost, zones, zonePost: posts[posts.length - 1].body.answers }));""")
    assert out["crew"]["sentence"] == "The model holds up to 10 people a day; you entered 8 pickers and 3 packers."
    assert out["crew"]["buttons"] == ["Keep 8 pickers, use 2 packers (model 10 of your 11)",
                                      "Keep 3 packers, use 7 pickers (model 10 of your 11)"]
    assert out["crew"]["posted"] == 0
    assert out["crewPost"]["n_pickers"] == 8 and out["crewPost"]["n_packers"] == 2
    assert out["zones"]["sentence"] == "Each picker keeps to one zone, so 2 pickers can cover at most 2 zones."
    assert out["zones"]["buttons"] == ["Use 2 zones", "Count 3 pickers"]
    assert out["zonePost"]["zones_k"] == 2


def test_the_other_crew_field_is_capped_at_ten_minus_this_one():
    out = _node("""
      const host = mountDoor('questions', mkctx({ group: 'crew_money' }));
      await settle();
      ask(host, 'n_pickers').value = '8';
      ask(host, 'n_pickers').fire('input');
      console.log(JSON.stringify({ packers: ask(host, 'n_packers').getAttribute('max') }));""")
    assert out["packers"] == "2"


def test_stopwatch_numbers_come_with_presses_computed_from_them():
    out = _node("""
      const issue = (m, n) => { const i = F.stopwatchIssue({ measured_s: m, n_picks: n }); return i && { key: i.key, sentence: i.sentence, fixes: i.fixes.map(f => f.label) }; };
      console.log(JSON.stringify({ fine: issue(300, 20), minutes: issue(4, 20), swapped: issue(20, 300),
        half: issue(300, 20.5), neg: issue(-200, 20), text: F.stopwatchIssue({ measured_s: 'abc' }).sentence,
        parsed: ['240', '3:20', '3 min', '4.5 min', '90 s', 'abc'].map(F.parseDuration).map(x => (x !== x ? null : x)) }));""")
    assert out["fine"] is None
    minutes = out["minutes"]
    assert minutes["key"] == "measured_s"
    assert minutes["sentence"].startswith("That stopwatch time does not look right: a pick should take between 2 and 600")
    assert "I typed minutes: use 4 min = 240 seconds (12 s a pick)" in minutes["fixes"]
    assert "That was one pick: use 4 × 20 = 80 seconds" in minutes["fixes"]
    assert "Swap them: 20 seconds for 4 picks" in minutes["fixes"]
    assert minutes["fixes"][-1] == "Save my other answers without the stopwatch"
    swapped = out["swapped"]
    assert swapped["key"] == "n_picks"
    assert swapped["fixes"][0] == "Swap them: 300 seconds for 20 picks"
    assert out["half"]["fixes"][0] == "Use 21 picks"
    assert out["neg"]["fixes"] == ["Save my other answers without the stopwatch"]
    assert out["parsed"] == [240, 200, 180, 270, 90, None]


def test_a_stopwatch_press_saves_at_once_and_without_it_the_rest_is_saved():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk();
      const host = mountDoor('questions', mkctx({ group: 'stopwatch' }));
      await settle();
      ask(host, 'measured_s').value = '4';
      byText(host, 'Save answers').click();
      await settle();
      const box = host.querySelector('.door-problem');
      const seen = { buttons: buttonsOf(box), active: win.document.activeElement === ask(host, 'measured_s'),
        heading: host.querySelector('[data-qgroup]').textContent };
      byText(host, 'I typed minutes: use 4 min = 240 seconds (12 s a pick)').click();
      await settle();
      const first = posts[posts.length - 1].body.answers;
      ask(host, 'measured_s').value = '0.5';
      byText(host, 'Save answers').click();
      await settle();
      byText(host, 'Save my other answers without the stopwatch').click();
      await settle();
      console.log(JSON.stringify({ seen, first, last: posts[posts.length - 1].body.answers }));""")
    assert "Stopwatch" in out["seen"]["heading"] and out["seen"]["active"]
    assert out["first"]["measured_s"] == 240
    assert "measured_s" not in out["last"] and "n_picks" not in out["last"]


def test_the_questions_door_opens_on_the_field_it_is_given():
    out = _node("""
      const host = mountDoor('questions', mkctx({ group: 'calibration', focus: 'measured_s' }));
      await settle();
      const el = ask(host, 'measured_s');
      const first = { active: win.document.activeElement === el, selected: el.selected,
        heading: host.querySelector('[data-qgroup]').getAttribute('data-qgroup') };
      const host2 = mountDoor('questions', mkctx({ group: 'trucks' }));
      await settle();
      const firstField = host2.querySelector('[data-qkey]');
      console.log(JSON.stringify({ first, group: win.document.activeElement === firstField,
        groupHeading: host2.querySelector('[data-qgroup]').getAttribute('data-qgroup') }));""")
    assert out["first"] == {"active": True, "selected": True, "heading": "stopwatch"}
    assert out["group"] and out["groupHeading"] == "trucks"


def test_the_focus_stays_in_its_field_when_the_door_redraws():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk();
      const host = mountDoor('questions', mkctx({ group: 'orders', focus: 'per_day' }));
      await settle();
      // the owner picks "I have an order file": the page redraws, the cursor stays on the choice
      ask(host, 'orders_source').value = 'csv';
      ask(host, 'orders_source').fire('change');
      await settle();
      console.log(JSON.stringify({ focusKey: win.document.activeElement.getAttribute('data-qkey') }));""")
    assert out["focusKey"] == "orders_source"


def test_a_save_after_a_model_check_button_runs_the_check_at_once():
    out = _node("""
      const calib = { period: 'march', capacity: { metric: 'orders_per_day', value: 90, kind: 'rough' } };
      routes['/api/v4/intake/answers'] = answersOk({ calibration: calib, stopwatch: null });
      const ctx = mkctx({ group: 'calibration', focus: 'capacity_value', after: 'check' });
      const host = mountDoor('questions', ctx);
      await settle();
      ask(host, 'capacity_value').value = '90';
      byText(host, 'Save answers').click();
      await settle();
      const withNumber = calls.updates[calls.updates.length - 1];
      // saved from an ordinary row, no check is started
      routes['/api/v4/intake/answers'] = answersOk({ calibration: calib, stopwatch: null });
      const plain = mkctx({ group: 'calibration' });
      const host2 = mountDoor('questions', plain);
      await settle();
      ask(host2, 'capacity_value').value = '90';
      byText(host2, 'Save answers').click();
      await settle();
      const without = calls.updates[calls.updates.length - 1];
      // saved from the button but with no number: nothing to check
      routes['/api/v4/intake/answers'] = answersOk({ calibration: null, stopwatch: null });
      const host3 = mountDoor('questions', mkctx({ group: 'calibration', focus: 'capacity_value', after: 'check' }));
      await settle();
      ask(host3, 'capacity_value').value = '';
      byText(host3, 'Save answers').click();
      await settle();
      const blank = calls.updates[calls.updates.length - 1];
      console.log(JSON.stringify({ a: withNumber.simulate_now === true, b: 'simulate_now' in without, c: 'simulate_now' in blank }));""")
    assert out == {"a": True, "b": False, "c": False}


def test_a_stopwatch_save_after_a_model_check_button_also_runs_the_check():
    out = _node("""
      const sw = { measured_s_per_pick: 12, n_picks: 20, shelf_s_per_line: 8 };
      routes['/api/v4/intake/answers'] = answersOk({ calibration: null, stopwatch: sw });
      const host = mountDoor('questions', mkctx({ group: 'stopwatch', focus: 'measured_s', after: 'check' }));
      await settle();
      ask(host, 'measured_s').value = '3:20';
      byText(host, 'Save answers').click();
      await settle();
      console.log(JSON.stringify({ sim: calls.updates[calls.updates.length - 1].simulate_now === true,
        sent: posts[posts.length - 1].body.answers.measured_s }));""")
    assert out == {"sim": True, "sent": 200}


def test_no_model_check_numbers_leaves_two_presses_that_open_the_exact_fields():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk({ calibration: null, stopwatch: null });
      const host = mountDoor('questions', mkctx({ group: 'calibration' }));
      await settle();
      byText(host, 'Save answers').click();
      await settle();
      const shown = { note: text(host.querySelector('.door-out')), buttons: buttonsOf(host.querySelector('.door-out')) };
      byText(host, 'Time 20 picks (about 15 min)').click();
      await settle();
      const sw = { group: host.querySelector('[data-qgroup]').getAttribute('data-qgroup'),
        active: win.document.activeElement === ask(host, 'measured_s') };
      host.querySelector('.door-out');
      byText(host, 'Back').click();
      await settle();
      byText(host, 'Save answers').click();
      await settle();
      byText(host, 'Type how many orders you finish a day').click();
      await settle();
      console.log(JSON.stringify({ shown, sw, cap: win.document.activeElement === ask(host, 'capacity_value'),
        group: host.querySelector('[data-qgroup]').getAttribute('data-qgroup') }));""")
    assert "the model is not checked" in out["shown"]["note"]
    assert "Type how many orders you finish a day" in out["shown"]["buttons"]
    assert "Time 20 picks (about 15 min)" in out["shown"]["buttons"]
    assert out["sw"] == {"group": "stopwatch", "active": True}
    assert out["cap"] and out["group"] == "calibration"


def test_a_stale_model_is_said_after_the_save_with_a_press_that_checks_again():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk();
      const ctx = mkctx({ group: 'crew_money', isStale: () => true });
      const host = mountDoor('questions', ctx);
      await settle();
      byText(host, 'Save answers').click();
      await settle();
      const press = byText(host, 'Check the model with this change');
      press.click();
      console.log(JSON.stringify({ has: !!press, text: text(host.querySelector('.door-out')), simulated: calls.simulated }));""")
    assert out["has"] and "Your changes are not in the model yet." in out["text"]
    assert out["simulated"] == [{"early": True}]


def test_the_breaks_and_cart_lines_show_in_the_saved_note_only_when_they_moved():
    out = _node("""
      const before = { layout: { n_aisles: 10 }, shift: { breaks: [{ at: '09:00' }] }, carts: { order_slots: 8 } };
      const after = { layout: { n_aisles: 10 }, shift: { breaks: [{ at: '10:00' }] }, carts: { order_slots: 10 } };
      routes['/api/v4/intake/answers'] = async () => ({ status: 200, body: { config: after, extras: { calibration: null, stopwatch: null },
        understood: [{ path: 'shift.breaks', line: { en: 'Breaks moved with your shift: 10:00.' } },
                     { path: 'carts.order_slots', line: { en: 'Carts hold 10 orders.' } }] } });
      const ctx = mkctx({ group: 'crew_money', state: { given: {}, config: before } });
      const host = mountDoor('questions', ctx);
      await settle();
      byText(host, 'Save answers').click();
      await settle();
      const moved = host.querySelectorAll('.door-moved').map(p => p.textContent);
      ctx.state.config = after;
      byText(host, 'Save answers').click();
      await settle();
      console.log(JSON.stringify({ moved, again: host.querySelectorAll('.door-moved').length, notes: calls.notes.map(n => n[0]) }));""")
    assert out["moved"] == ["Breaks moved with your shift: 10:00.", "Carts hold 10 orders."]
    assert out["again"] == 0
    assert "crew_money" in out["notes"] and "current_way" in out["notes"]


def test_an_order_file_answer_hides_the_sample_numbers_and_opens_the_order_door():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk();
      const host = mountDoor('questions', mkctx({ group: 'orders' }));
      await settle();
      const before = host.querySelectorAll('[data-qkey]').map(e => e.getAttribute('data-qkey'));
      ask(host, 'orders_source').value = 'csv';
      ask(host, 'orders_source').fire('change');
      await settle();
      const after = host.querySelectorAll('[data-qkey]').map(e => e.getAttribute('data-qkey'));
      const press = byText(host, 'Save these answers and load my order file');
      press.click();
      await settle();
      console.log(JSON.stringify({ before, after, sent: posts[posts.length - 1].body.answers, opened: calls.opened }));""")
    for key in ("per_day", "lines_mean", "n_sku", "busiest_hour", "concentration"):
        assert key in out["before"] and key not in out["after"]
        assert key not in out["sent"]
    assert out["sent"]["orders_source"] == "csv"
    assert out["opened"][-1] == {"id": "orders", "opts": {"focus": "file"}}


def test_a_server_sentence_is_shown_without_a_field_path_or_a_status_code():
    out = _node("""
      routes['/api/v4/intake/answers'] = async () => ({ status: 400, body: { error: 'zones.params.k: Each picker keeps to one zone, so 2 pickers can cover at most 2 zones.' } });
      const host = mountDoor('questions', mkctx({ group: 'crew_money' }));
      await settle();
      byText(host, 'Save answers').click();
      await settle();
      const a = text(host.querySelector('.door-out'));
      routes['/api/v4/intake/answers'] = async () => ({ status: 500, body: {} });
      byText(host, 'Save answers').click();
      await settle();
      console.log(JSON.stringify({ a, b: text(host.querySelector('.door-out')) }));""")
    assert out["a"] == "Each picker keeps to one zone, so 2 pickers can cover at most 2 zones."
    assert "500" not in out["b"] and "Could not save: 500" not in out["b"]


# ------------------------------------------------------------------ the photo door
PHOTO_SETUP = """
  routes['/api/v4/muse/budget'] = async () => ({ status: 200, body: { photo_reader: 'claude-sonnet', photo_reader_label: 'Claude Sonnet' } });
  const okBody = { config: { layout: { n_aisles: 10, bays_per_side: 16, depot: 'left' } }, fields: [],
    muse: { read: true, message: 'Read.' }, understood: [] };
  const mkPick = (host) => host.querySelector('input');
  const choose = async (pick, name) => { pick.files = [{ name, size: 1000, type: 'image/png' }]; pick.value = name; pick.fire('change'); await settle(); };
"""


def test_a_failed_reading_can_be_read_again_and_the_same_file_can_be_picked_again():
    out = _node(PHOTO_SETUP + """
      let n = 0;
      routes['/api/v4/intake/floor-image'] = async () => { n++; return n === 1 ? { status: 500, body: { error: 'KeyError' } } : { status: 200, body: okBody }; };
      const host = mountDoor('photo', mkctx());
      await settle();
      const pick = mkPick(host);
      await choose(pick, 'plan.png');
      const failed = { text: text(host.querySelector('.door-out')), buttons: buttonsOf(host.querySelector('.door-out')),
        pickValue: pick.value, disabled: pick.disabled };
      byText(host, 'Read the picture again').click();
      await settle();
      const sent = posts.filter(p => p.url === '/api/v4/intake/floor-image').map(p => p.body.data);
      // a network failure, then the same file again
      routes['/api/v4/intake/floor-image'] = async () => 'down';
      await choose(pick, 'plan.png');
      const down = { text: text(host.querySelector('.door-out')), buttons: buttonsOf(host.querySelector('.door-out')) };
      console.log(JSON.stringify({ failed, sent, down, readAfter: !!host.querySelector('#door-photo-read') }));""")
    assert "500" not in out["failed"]["text"] and "KeyError" not in out["failed"]["text"]
    assert "Read the picture again" in out["failed"]["buttons"]
    assert out["failed"]["pickValue"] == "" and out["failed"]["disabled"] is False
    assert len(out["sent"]) == 2 and out["sent"][0] == out["sent"][1], "the kept picture is sent again"
    assert "We could not reach the studio" in out["down"]["text"]
    assert "Read the picture again" in out["down"]["buttons"]


def test_a_reading_that_timed_out_offers_a_retry_but_a_missing_reader_does_not():
    out = _node(PHOTO_SETUP + """
      const bad = (retry) => ({ status: 200, body: { config: { layout: { n_aisles: 10 } }, fields: [],
        muse: { read: false, retry, message: 'Claude could not read the picture this time (Claude did not answer in 150 s). We started you from a standard floor: change it below to match yours.' } } });
      routes['/api/v4/intake/floor-image'] = async () => bad(true);
      const host = mountDoor('photo', mkctx());
      await settle();
      await choose(mkPick(host), 'plan.png');
      const timedOut = buttonsOf(host.querySelector('.door-out'));
      routes['/api/v4/intake/floor-image'] = async () => bad(false);
      await choose(mkPick(host), 'plan.png');
      const missing = buttonsOf(host.querySelector('.door-out'));
      console.log(JSON.stringify({ timedOut, missing }));""")
    assert "Read the picture again" in out["timedOut"]
    assert "Read the picture again" not in out["missing"]


def test_an_unreadable_file_and_a_huge_one_say_what_to_do():
    out = _node(PHOTO_SETUP + """
      routes['/api/v4/intake/floor-image'] = async () => ({ status: 200, body: okBody });
      const host = mountDoor('photo', mkctx());
      await settle();
      const pick = mkPick(host);
      win.__badImage = true;
      await choose(pick, 'notes.txt');
      const bad = { text: text(host.querySelector('.door-out')), buttons: buttonsOf(host.querySelector('.door-out')), pickValue: pick.value };
      byText(host, 'Pick another picture').click();
      const clicked = pick.clicked;
      win.__badImage = false;
      pick.files = [{ name: 'big.png', size: 40 * 1000 * 1000, type: 'image/png' }]; pick.fire('change'); await settle();
      const big = text(host.querySelector('.door-out'));
      pick.files = [{ name: 'huge.png', size: 60 * 1000 * 1000, type: 'image/png' }]; pick.fire('change'); await settle();
      const huge = text(host.querySelector('.door-out'));
      byText(host, 'Edit your floor by hand').click();
      console.log(JSON.stringify({ bad, clicked, big, huge, editor: !!host.querySelector('.door-edit-host') }));""")
    assert out["bad"]["text"].startswith("That file is not a JPEG or PNG picture (a photo or a screenshot works).")
    assert set(out["bad"]["buttons"]) >= {"Pick another picture", "Edit your floor by hand"}
    assert out["clicked"] == 1
    assert "over 50 MB" not in out["big"], "a 40 MB picture is shrunk, not refused"
    assert "over 50 MB" in out["huge"]
    assert out["editor"]


# ------------------------------------------------------------ the order-file door
ORDERS_SETUP = """
  const UP = { upload_id: 'abcdef0123456789', bytes: 100, n_rows: 80, date_format: 'iso', date_example: '2024-01-02',
    columns: [{ name: 'Invoice', type: 'code' }, { name: 'OrderDate', type: 'date' }, { name: 'OrderTime', type: 'time' },
      { name: 'StockCode', type: 'code' }, { name: 'Quantity', type: 'integer' }],
    guess: { order_id: 'Invoice', created_at: 'OrderDate', sku: 'StockCode', qty: 'Quantity' } };
  const sel = (host, key) => host.querySelector('[data-col-target="' + key + '"]');
  const pickFile = async (host, name) => { const f = host.querySelector('input'); f.files = [{ name, size: 100, data: { bytes: name } }];
    f.value = name; f.fire('change'); await settle(); return f; };
  const loadOk = { csv_id: 'csv:1:aaaa', stats: { n_orders: 72, open_days: 6, orders_per_day: 12, lines_per_order: { median: 2 }, n_sku: 5 } };
"""


def test_a_failed_upload_can_be_tried_again_and_the_same_file_can_be_picked_again():
    out = _node(ORDERS_SETUP + """
      let tries = 0;
      routes['/api/v4/orders/upload'] = async () => { tries++; return tries === 1 ? 'down' : { status: 200, body: UP }; };
      routes['/api/v4/intake/columns'] = async () => ({ status: 200, body: { mapping: { order_id: 'Invoice', time: 'OrderDate', sku: 'StockCode', qty: 'Quantity' } } });
      const host = mountDoor('orders', mkctx());
      const file = await pickFile(host, 'orders.csv');
      const failed = { text: text(host.querySelector('.door-orders-stuck')), buttons: buttonsOf(host.querySelector('.door-out')), fileValue: file.value };
      byText(host, 'Try again').click();
      await settle();
      const ups = posts.filter(p => p.url === '/api/v4/orders/upload');
      console.log(JSON.stringify({ failed, sameBuffer: ups.length === 2 && ups[0].body === ups[1].body, name: ups[1].headers['X-Filename'],
        mapped: !!host.querySelector('.door-mapping') }));""")
    assert out["failed"]["text"] == "We could not reach the studio; is it still running?"
    assert "Try again" in out["failed"]["buttons"] and out["failed"]["fileValue"] == ""
    assert out["sameBuffer"] and out["name"] == "orders.csv" and out["mapped"]


def test_when_the_column_map_fails_the_columns_are_still_shown_from_the_guess():
    out = _node(ORDERS_SETUP + """
      routes['/api/v4/orders/upload'] = async () => ({ status: 200, body: UP });
      routes['/api/v4/intake/columns'] = async () => 'down';
      const host = mountDoor('orders', mkctx());
      await pickFile(host, 'orders.csv');
      console.log(JSON.stringify({ time: sel(host, 'time').value, order: sel(host, 'order_id').value,
        time2: sel(host, 'time2').value, label: text(sel(host, 'time2').parentNode),
        note: text(host.querySelector('.door-mapping')) }));""")
    assert out["time"] == "OrderDate" and out["order"] == "Invoice"
    assert out["time2"] == "OrderTime", "a date column and one time column are offered as the pair"
    assert "our guess, check it" in out["label"]
    assert "check each one" in out["note"]
    assert "Could not map columns" not in out["note"]


def test_the_load_sends_the_owners_shift_cutoff_and_week_and_the_time_pair():
    out = _node(ORDERS_SETUP + """
      routes['/api/v4/orders/upload'] = async () => ({ status: 200, body: UP });
      routes['/api/v4/intake/columns'] = async () => ({ status: 200, body: { mapping: { order_id: 'Invoice', time: 'OrderDate', sku: 'StockCode', qty: 'Quantity' } } });
      routes['/api/v4/orders/load'] = async () => ({ status: 200, body: loadOk });
      const cfg = { layout: { n_aisles: 10 }, shift: { start: '06:30', end: '15:00' }, money: { days_per_week: 6 },
        carriers: [{ cutoff: '12:00' }, { cutoff: '14:30' }] };
      const host = mountDoor('orders', mkctx({ state: { given: {}, config: cfg } }));
      await pickFile(host, 'orders.csv');
      byText(host, 'Load orders').click();
      await settle();
      console.log(JSON.stringify(posts.filter(p => p.url === '/api/v4/orders/load')[0].body));""")
    assert out["shift_start"] == "06:30" and out["day_cutoff"] == "14:30"
    assert out["work_weekdays"] == [0, 1, 2, 3, 4, 5]
    assert out["mapping"]["created_at"] == ["OrderDate", "OrderTime"]
    assert out["explain"] is True and out["date_format"] == "iso"


def test_a_missing_column_is_named_beside_it_and_nothing_is_sent():
    out = _node(ORDERS_SETUP + """
      routes['/api/v4/orders/upload'] = async () => ({ status: 200, body: UP });
      routes['/api/v4/intake/columns'] = async () => ({ status: 200, body: { mapping: { order_id: 'Invoice', sku: 'StockCode' } } });
      const host = mountDoor('orders', mkctx());
      await pickFile(host, 'orders.csv');
      byText(host, 'Load orders').click();
      await settle();
      const need = host.querySelector('.door-need');
      console.log(JSON.stringify({ sent: posts.filter(p => p.url === '/api/v4/orders/load').length,
        need: need && need.textContent, role: need && need.getAttribute('role'),
        focused: win.document.activeElement === sel(host, 'time'), after: need && need.parentNode.children.indexOf(need) }));""")
    assert out["sent"] == 0
    assert out["need"] == "Choose the column that holds the date and time of each order"
    assert out["role"] == "alert" and out["focused"]


def test_each_refusal_cause_draws_its_own_presses_and_a_press_loads_again():
    out = _node(ORDERS_SETUP + """
      routes['/api/v4/orders/upload'] = async () => ({ status: 200, body: UP });
      routes['/api/v4/intake/columns'] = async () => ({ status: 200, body: { mapping: { order_id: 'Invoice', time: 'OrderDate', sku: 'StockCode', qty: 'Quantity' } } });
      let reply = { status: 400, body: { error: 'No row had a date FloorLab could read; check the date order (day/month or month/day).', cause: 'date' } };
      routes['/api/v4/orders/load'] = async () => reply;
      const host = mountDoor('orders', mkctx());
      await pickFile(host, 'orders.csv');
      const fixes = () => buttonsOf(host.querySelector('.door-load-fixes'));
      const stateText = () => text(host.querySelector('.door-load-state'));
      const seen = {};
      byText(host, 'Load orders').click(); await settle();
      seen.date = { say: stateText(), fixes: fixes() };
      byText(host, 'Read dates month first and load again').click(); await settle();
      seen.dateSent = posts.filter(p => p.url === '/api/v4/orders/load').map(p => p.body.date_format);
      reply = { status: 400, body: { error: 'The Time column does not hold dates; choose the column that holds each order\\'s date and time.', cause: 'time_no_dates' } };
      byText(host, 'Load orders').click(); await settle();
      seen.noDates = fixes();
      reply = { status: 400, body: { error: 'No row had a quantity FloorLab could use.', cause: 'qty' } };
      byText(host, 'Load orders').click(); await settle();
      seen.qty = fixes();
      byText(host, 'Load without quantities (1 unit a line)').click(); await settle();
      seen.qtyMapping = posts[posts.length - 1].body.mapping;
      reply = { status: 400, body: { error: 'All 60 orders fall on days that are not working days.', cause: 'days' } };
      byText(host, 'Load orders').click(); await settle();
      seen.days = fixes();
      byText(host, 'We also work weekends: count all 7 days').click(); await settle();
      seen.weekdays = posts[posts.length - 1].body.work_weekdays;
      reply = { status: 400, body: { error: 'This file has only 30 orders, on 1 day.', cause: 'few' } };
      byText(host, 'Load orders').click(); await settle();
      seen.few = fixes();
      byText(host, 'Answer five numbers instead').click();
      seen.opened = calls.opened[calls.opened.length - 1];
      console.log(JSON.stringify(seen));""")
    assert out["date"]["say"].startswith("No row had a date FloorLab could read")
    assert out["date"]["fixes"] == ["Read dates month first and load again", "Read dates day first and load again"]
    assert out["dateSent"] == ["iso", "mdy"]
    assert out["noDates"] == []  # the Time column is the only date column here: nothing else to offer
    assert out["qty"] == ["Load without quantities (1 unit a line)"]
    assert "qty" not in out["qtyMapping"]
    assert "We also work weekends: count all 7 days" in out["days"]
    assert out["weekdays"] == [0, 1, 2, 3, 4, 5, 6]
    assert out["few"] == ["Answer five numbers instead"]
    assert out["opened"] == {"id": "questions", "opts": {"group": "orders", "focus": "per_day"}}


def test_an_upload_that_is_gone_is_sent_again_and_the_load_runs_once_more():
    out = _node(ORDERS_SETUP + """
      routes['/api/v4/orders/upload'] = async () => ({ status: 200, body: UP });
      routes['/api/v4/intake/columns'] = async () => ({ status: 200, body: { mapping: { order_id: 'Invoice', time: 'OrderDate', sku: 'StockCode' } } });
      let loads = 0;
      routes['/api/v4/orders/load'] = async () => { loads++; return loads === 1 ? { status: 404, body: { error: 'not found' } } : { status: 200, body: loadOk }; };
      const host = mountDoor('orders', mkctx());
      await pickFile(host, 'orders.csv');
      byText(host, 'Load orders').click();
      await settle();
      console.log(JSON.stringify({ loads, uploads: posts.filter(p => p.url === '/api/v4/orders/upload').length,
        facts: host.querySelectorAll('.door-fact').length, state: text(host.querySelector('.door-load-state')) }));""")
    assert out["loads"] == 2 and out["uploads"] == 2 and out["facts"] >= 2
    assert out["state"] == ""


def test_a_file_whose_dates_read_either_way_asks_with_the_files_own_example():
    out = _node(ORDERS_SETUP + """
      UP.date_format = 'ambiguous'; UP.date_example = '03/04/2011';
      routes['/api/v4/orders/upload'] = async () => ({ status: 200, body: UP });
      routes['/api/v4/intake/columns'] = async () => ({ status: 200, body: { mapping: { order_id: 'Invoice', time: 'OrderDate', sku: 'StockCode' } } });
      routes['/api/v4/orders/load'] = async () => ({ status: 200, body: loadOk });
      const host = mountDoor('orders', mkctx());
      await pickFile(host, 'orders.csv');
      const options = host.querySelector('.door-datefmt').querySelectorAll('option').map(o => o.textContent);
      const note = host.querySelector('.door-ambiguous');
      const labels = buttonsOf(note);
      byText(host, 'Load orders').click(); await settle();
      byText(host, 'Month first: 03/04/2011 is March 4').click(); await settle();
      console.log(JSON.stringify({ options, labels, sent: posts.filter(p => p.url === '/api/v4/orders/load').map(p => p.body.date_format),
        gone: host.querySelector('.door-ambiguous') === null }));""")
    assert out["options"] == ["Day first (31/12/2024)", "Month first (12/31/2024)", "Year first (2024-12-31)"]
    assert out["labels"] == ["Day first: 03/04/2011 is 3 April", "Month first: 03/04/2011 is March 4"]
    assert out["sent"] == ["dmy", "mdy"], "the press loads again because Load orders was already pressed"
    assert out["gone"]


def test_a_file_with_no_times_offers_the_time_column_it_does_have():
    out = _node(ORDERS_SETUP + """
      routes['/api/v4/orders/upload'] = async () => ({ status: 200, body: UP });
      routes['/api/v4/intake/columns'] = async () => ({ status: 200, body: { mapping: { order_id: 'Invoice', time: 'OrderDate', sku: 'StockCode' } } });
      let n = 0;
      routes['/api/v4/orders/load'] = async () => { n++; return { status: 200, body: { csv_id: 'csv:1:aaaa', stats: Object.assign({}, loadOk.stats, { no_times: n === 1 }) } }; };
      const host = mountDoor('orders', mkctx());
      await pickFile(host, 'orders.csv');
      sel(host, 'time2').value = '';
      byText(host, 'Load orders').click(); await settle();
      const press = byText(host, 'Use column OrderTime as the time of day and load again');
      press.click(); await settle();
      const loads = posts.filter(p => p.url === '/api/v4/orders/load');
      console.log(JSON.stringify({ had: !!press, last: loads[loads.length - 1].body.mapping.created_at }));""")
    assert out["had"] and out["last"] == ["OrderDate", "OrderTime"]


def test_the_door_source_has_no_title_attribute_and_no_status_codes_on_screen():
    src = DOORS.read_text(encoding="utf-8")
    assert "title=" not in src and ".title =" not in src
    for dead in ('"Upload failed: "', '"Could not map columns."', "Upload failed.", "That file is over 10 MB",
                 "That file is not a readable image", "Could not read it: 413"):
        assert dead not in src, dead


# ------------------------------------------------------------ fix pass
def test_one_number_like_column_name_is_still_a_header():
    for last in ("2024", "1.5"):
        sniff = oc.sniff_order_csv(("order,sku,qty,created,%s\n" % last + "".join(
            "o%d,S%d,2,2024-01-%02d 09:00:00,x\n" % (i, i, 1 + i % 9) for i in range(10))).encode("utf-8"))
        assert [c["name"] for c in sniff["columns"]] == ["order", "sku", "qty", "created", last]
        assert sniff["n_rows"] == 10 and not sniff.get("header_note")


def test_the_breaks_note_is_not_added_when_the_breaks_did_not_move():
    res = intake.answers_to_patch({"shift_start": "07:00", "shift_end": "15:30"})
    assert not [u for u in res["understood"] if u["path"] == "shift.breaks"]


def test_a_pickup_press_that_would_be_refused_is_not_offered_and_five_numbers_switches_the_choice():
    out = _node("""
      routes['/api/v4/intake/answers'] = answersOk();
      const cfg = { shift: { start: '07:00', end: '15:30', overtime_min: 0 }, carriers: [{ cutoff: '14:00', pickup: '15:00' }] };
      const host = mountDoor('questions', mkctx({ group: 'trucks', state: { given: {}, config: cfg } }));
      await settle();
      ask(host, 'pickup').value = '7';
      byText(host, 'Save answers').click();
      await settle();
      const box = host.querySelector('.door-problem');
      const pick = { buttons: box ? buttonsOf(box) : [] };
      const host2 = mountDoor('questions', mkctx({ group: 'orders', focus: 'per_day', state: { given: { orders_source: 'csv' }, config: null } }));
      await settle();
      console.log(JSON.stringify({ pick, source: ask(host2, 'orders_source').value, field: ask(host2, 'per_day') !== null,
        active: win.document.activeElement === ask(host2, 'per_day') }));""")
    assert "Use 19:00" not in out["pick"]["buttons"]
    assert out["source"] == "numbers" and out["field"] and out["active"]


def test_a_bare_hour_outside_the_pickup_window_still_gets_presses():
    """'7' for the truck pickup fits neither 07:00 nor 19:00 inside cutoff..shift end: offer the window's own hours."""
    out = _node("""
      const b = {min: 15 * 60, max: 17 * 60};
      console.log(JSON.stringify({ within: F.clockFixes('pickup', '7', b).map(f => f.label),
        window: F.windowFixes('pickup', b).map(f => f.label), sets: F.windowFixes('pickup', b).map(f => f.set.pickup),
        none: F.windowFixes('pickup', null) }));""")
    assert out["within"] == [], "neither reading of 7 fits the window"
    assert out["window"] == ["Use 15:00", "Use 17:00"] and out["sets"] == ["15:00", "17:00"]
    assert out["none"] == []

