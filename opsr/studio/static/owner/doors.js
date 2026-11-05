/* FloorLab v4 intake doors (UI2). Classic IIFE, no dependencies.
 * Doors on the OwnerFlow door API: questions, photo, orders, words and the floor editor (layout).
 * No hover-only content: plain labels, no title attributes. */
(function (global) {
"use strict";
function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function enText(t, fallback) {
  if (t && typeof t === "object" && t.en) return String(t.en);
  if (typeof t === "string") return t;
  return fallback || "";
}
function bundleOf() {
  try {
    if (global.OwnerFlow && global.OwnerFlow.bundle) return global.OwnerFlow.bundle();
  } catch (e) { /* ignore */ }
  return null;
}
function fixtureDoors() {
  try {
    var b = bundleOf();
    if (b && b.intake && b.intake.fixture_doors) return b.intake.fixture_doors;
  } catch (e) { /* ignore */ }
  return null;
}
// The owner's floor so far, sent as the base so a door adds to it and never replaces it.
function baseOf(ctx) {
  var cfg = ctx && ctx.state && ctx.state.config;
  return (cfg && cfg.layout) ? cfg : null;
}
// null when the floor can be built, else {text, fixes}: why not (it cannot hold the owner's products) and the
// changes that would make it fit, ready to apply with one press.
async function floorFitProblem(cfg) {
  if (!cfg || !cfg.layout) return null;
  var ed = await new Promise(function (resolve) { withEditor(resolve); });
  if (!ed || !ed.checkFit) return null;
  return ed.checkFit(cfg);
}
// The problem and its fixes as buttons under it; onFix(fix) applies one.
function showFitFix(out, problem, onFix) {
  out.innerHTML = "";
  var p = document.createElement("p");
  p.textContent = problem.text;
  out.appendChild(p);
  if (!problem.fixes || !problem.fixes.length) return;
  var row = document.createElement("div");
  row.className = "door-row";
  problem.fixes.forEach(function (fix) {
    var b = document.createElement("button");
    b.setAttribute("type", "button");
    b.className = "door-fit-fix";
    b.textContent = fix.label;
    b.addEventListener("click", function () { onFix(fix); });
    row.appendChild(b);
  });
  out.appendChild(row);
}
function failedRoute(status) { return status === 404 || status === 503; }
function round1(x) { return Math.round(Number(x) * 10) / 10; }
function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
function pad2(n) { return (n < 10 ? "0" : "") + n; }
// A number the way an owner reads it: no long tail of decimals.
function fmt(n) { return String(Math.round(Number(n) * 100) / 100); }
// One pick at the shelf takes this many seconds, or the timing was mistyped.
var PICK_S_MIN = 2;
var PICK_S_MAX = 600;
var MAX_PICKS = 100;
// The total of a timing typed the everyday way: 240, 4:00, 4 min, 4.5 min or 240 s. NaN when it is none of those.
function parseDuration(v) {
  var t = String(v === undefined || v === null ? "" : v).trim().toLowerCase();
  var m = /^(\d+):(\d{1,2})$/.exec(t);
  if (m) return parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
  m = /^(-?\d+(?:\.\d+)?|-?\.\d+)\s*(?:min|mins|minute|minutes|m)$/.exec(t);
  if (m) return parseFloat(m[1]) * 60;
  m = /^(-?\d+(?:\.\d+)?|-?\.\d+)\s*(?:s|sec|secs|second|seconds)?$/.exec(t);
  if (m) return parseFloat(m[1]);
  return NaN;
}
// null when the stopwatch numbers can be right, else {key, sentence, fixes}: the field to jump to, what is wrong, and
// the presses that put it right. A fix is {label, set, drop}: it sets those answers, drops those, and saves.
function stopwatchIssue(answers) {
  var m = answers.measured_s;
  if (m === undefined || m === null) return null;
  var n = (answers.n_picks === undefined || answers.n_picks === null) ? 20 : answers.n_picks;
  var without = { label: "Save my other answers without the stopwatch", drop: ["measured_s", "n_picks"] };
  function fits(total, picks) { var per = total / picks; return per >= PICK_S_MIN && per <= PICK_S_MAX; }
  if (typeof m !== "number" || !isFinite(m)) {
    return { key: "measured_s", fixes: [without],
      sentence: "The stopwatch total must be a number of seconds, like 240 or 4:00." };
  }
  var fixes = [];
  var swap = function () {
    if (typeof n === "number" && isFinite(n) && n > 0 && Math.floor(m) === m && m >= 1 && m <= MAX_PICKS && fits(n, m)) {
      fixes.push({ label: "Swap them: " + fmt(n) + " seconds for " + m + " picks", set: { measured_s: n, n_picks: m } });
    }
  };
  if (typeof n !== "number" || !isFinite(n) || n < 1 || n > MAX_PICKS || Math.floor(n) !== n) {
    if (typeof n === "number" && isFinite(n)) {
      var r = Math.round(n);
      if (r >= 1 && r <= MAX_PICKS && fits(m, r)) fixes.push({ label: "Use " + r + " picks", set: { n_picks: r } });
    }
    swap();
    fixes.push(without);
    return { key: "n_picks", fixes: fixes,
      sentence: "Enter how many picks you timed, a whole number from 1 to " + MAX_PICKS + "." };
  }
  var per = m / n;
  if (per >= PICK_S_MIN && per <= PICK_S_MAX) return null;
  if (m > 0 && fits(m * 60, n)) {
    fixes.push({ label: "I typed minutes: use " + fmt(m) + " min = " + fmt(m * 60) + " seconds (" +
      fmt(round1(m * 60 / n)) + " s a pick)", set: { measured_s: m * 60 } });
  }
  if (m >= PICK_S_MIN && m <= PICK_S_MAX) {
    fixes.push({ label: "That was one pick: use " + fmt(m) + " × " + n + " = " + fmt(m * n) + " seconds",
      set: { measured_s: m * n } });
  }
  swap();
  fixes.push(without);
  return { key: "measured_s", fixes: fixes,
    sentence: "That stopwatch time does not look right: a pick should take between " + PICK_S_MIN + " and " + PICK_S_MAX +
      " seconds, and yours came to " + round1(per) + ". Nothing was saved." };
}
function clockText(h, mi) { return (h <= 23 && mi <= 59) ? pad2(h) + ":" + pad2(mi) : null; }
// A clock time the everyday way: 16:30, 16.30, 1630, 4:30 pm, 4.30 pm, 4 pm, 4pm or 7h30. Returns "HH:MM" or null.
// A bare hour (7) or three digits (730) is never guessed here: clockFixes offers them as presses.
function parseClock(v) {
  var t = String(v === undefined || v === null ? "" : v).trim().toLowerCase().replace(/a\.m\./g, "am").replace(/p\.m\./g, "pm");
  var m = /^(\d{2})(\d{2})$/.exec(t);
  if (m) return clockText(parseInt(m[1], 10), parseInt(m[2], 10));
  m = /^(\d{1,2})(?:[:.h](\d{2}))?\s*(am|pm)?$/.exec(t);
  if (!m) return null;
  var h = parseInt(m[1], 10), mi = m[2] === undefined ? 0 : parseInt(m[2], 10);
  if (mi > 59) return null;
  if (m[3]) {
    if (h < 1 || h > 12) return null;
    h = (h % 12) + (m[3] === "pm" ? 12 : 0);
  } else if (m[2] === undefined || h > 23) {
    return null;
  }
  return clockText(h, mi);
}
// The times an owner types, and what the sentence calls each.
var CLOCK_KEYS = ["shift_start", "shift_end", "pickup", "cutoff", "finish_time"];
var CLOCK_NAMES = { shift_start: "Shift starts", shift_end: "Shift ends", pickup: "Truck pickup",
  cutoff: "Truck cutoff", finish_time: "Finish time" };
// The presses for a time that could not be read: a bare hour is offered both ways, three digits as hours and minutes.
function clockMinutes(v) {
  var m = /^(\d{2}):(\d{2})$/.exec(String(v === undefined || v === null ? "" : v));
  return m ? parseInt(m[1], 10) * 60 + parseInt(m[2], 10) : null;
}
// bounds {min, max} in minutes (either may be null): a press that would be refused on saving is not offered.
function clockFixes(key, typed, bounds) {
  var t = String(typed).trim();
  var out = [];
  function use(v) {
    var mins = clockMinutes(v);
    if (bounds && mins !== null && ((bounds.min !== null && bounds.min !== undefined && mins < bounds.min) ||
        (bounds.max !== null && bounds.max !== undefined && mins > bounds.max))) return;
    var s = {}; s[key] = v; out.push({ label: "Use " + v, set: s });
  }
  var m = /^(\d{1,2})$/.exec(t);
  if (m) {
    var h = parseInt(m[1], 10);
    if (h === 12) { use("12:00"); use("00:00"); }
    else if (h >= 1 && h <= 11) {
      var am = pad2(h) + ":00", pm = pad2(h + 12) + ":00";
      if (key === "shift_start") { use(am); use(pm); } else { use(pm); use(am); }
    } else if (h >= 13 && h <= 23) use(pad2(h) + ":00");
    return out;
  }
  m = /^(\d)(\d{2})$/.exec(t);
  if (m && parseInt(m[2], 10) <= 59) use(pad2(parseInt(m[1], 10)) + ":" + m[2]);
  return out;
}
// When none of the readings of what was typed fits the allowed window, offer the window's own whole hours instead.
function windowFixes(key, bounds) {
  var out = [];
  if (!bounds || bounds.min === null || bounds.min === undefined || bounds.max === null || bounds.max === undefined) return out;
  function hhmm(mins) { return pad2(Math.floor(mins / 60) % 24) + ":" + pad2(mins % 60); }
  var first = Math.ceil(bounds.min / 60) * 60, last = Math.floor(bounds.max / 60) * 60;
  [first, last].forEach(function (mins, i) {
    if (mins < bounds.min || mins > bounds.max || mins >= 24 * 60 || (i === 1 && mins === first)) return;
    var s = {}; s[key] = hhmm(mins);
    out.push({ label: "Use " + hhmm(mins), set: s });
  });
  return out;
}
// The sentence the owner reads when the finish time is not a clock time; "" when it is (or none was given).
function finishProblem(answers) {
  var f = answers.finish_time;
  if (f === undefined || f === null || (typeof f === "string" && !f.trim())) return "";
  if (parseClock(f) === null) return "The finish time must be a clock time, like 16:30 or 4:30 pm, and nothing was saved.";
  return "";
}
// "1 unit", "5.5 units": a count of units the way a person says it.
function unitsText(n) { var v = round1(n); return v + (v === 1 ? " unit" : " units"); }
// The stopwatch result in words, ending with the shelf time the model will use.
function stopwatchLine(sw) {
  var t = "Stopwatch: about " + round1(sw.measured_s_per_pick) + " s per pick (" + sw.n_picks + " picks). ";
  // shorter than a pick's handling plus the 2 s a shelf takes at least: the model cannot use it, so no shelf time is named
  if (sw.floored) {
    return t + "That is shorter than a pick of " + unitsText(sw.units_per_line || 5.5) + " a line takes in the model, " +
      "so the model cannot use it.";
  }
  if (sw.units_per_line) t += "After handling " + unitsText(sw.units_per_line) + " a line, ";
  return t + "the shelf time it will use is about " + round1(sw.shelf_s_per_line) + " s per line.";
}
// The shelf time again, once the order file has told us how many units a line holds.
function restopwatch(sw, cfg) {
  if (!sw || !sw.measured_s_per_pick || !cfg || !cfg.orders || !cfg.orders.units_per_line) return null;
  var unit = 3;
  try { if (typeof cfg.handling.pick_unit_s === "number") unit = cfg.handling.pick_unit_s; } catch (e) { /* default */ }
  var units = Number(cfg.orders.units_per_line);
  var raw = Number(sw.measured_s_per_pick) - unit * units;
  var shelf = Math.max(2, raw);
  return Object.assign({}, sw, { shelf_s_per_line: Math.round(shelf * 100) / 100, units_per_line: Math.round(units * 100) / 100,
    floored: raw < 2 });
}
function unavailable(host, msg) {
  host.innerHTML = "";
  var p = document.createElement("p");
  p.className = "door-note";
  p.textContent = msg || "Not available in this build";
  host.appendChild(p);
}
async function fetchJson(url, opts) {
  var r = await fetch(url, opts);
  var body = null;
  try { body = await r.json(); } catch (e) { body = null; }
  return { status: r.status, ok: r.ok, body: body };
}
function numberInput(field, val) {
  var inp = document.createElement("input");
  inp.setAttribute("type", "number");
  inp.setAttribute("data-qkey", field.key);
  if (field.bounds && field.bounds.length === 2) {
    inp.setAttribute("min", field.bounds[0]);
    inp.setAttribute("max", field.bounds[1]);
  }
  inp.value = (val !== undefined && val !== null && val !== "") ? val : (field.default !== null ? field.default : "");
  return inp;
}
/* ---------------- questions door ---------------- */
var GROUP_ORDER = ["floor", "orders", "items", "current_way", "crew_money", "trucks", "calibration"];
// Plain words for every field and every choice of the question list; the values sent to the server stay the raw ones.
var FIELD_LABELS = {
  family: "Closest floor", n_aisles: "Number of aisles", bays_per_side: "Bays along each side of an aisle",
  n_blocks: "Blocks of aisles", door_wall: "Wall with the doors", pack_position: "Where PACK sits on that wall",
  orders_source: "Where your order numbers come from", per_day: "Orders on a usual day",
  lines_mean: "Lines in a usual order", n_sku: "Different items you store",
  busiest_hour: "Busiest hour (a whole hour from 0 to 23, like 12 for noon)",
  concentration: "How concentrated the picks are", storage: "How items are placed on the shelves",
  cart_method: "Orders on one cart trip", cart_k: "Orders on a cart, when it is a set number",
  print_order: "Pick list is printed in order of", follow_list: "Pickers follow the list order",
  zones_method: "Who works where", zones_k: "Number of zones", release: "When work is released",
  n_pickers: "Pickers on a usual day", n_packers: "Packers on a usual day",
  shift_start: "Shift starts (like 07:00 or 7 am)", shift_end: "Shift ends (like 15:30 or 3:30 pm)",
  wage_per_hour: "Picker wage for one hour", days_per_week: "Days worked in a week",
  pickup: "When the truck collects (like 16:00 or 4 pm)", cutoff: "Last time orders can make the truck (like 15:00 or 3 pm)",
  capacity_value: "Orders you get out in a usual day", finish_time: "Time you finish (like 16:30 or 4:30 pm)",
  measured_s: "Seconds for the whole timing (a number, or like 3:20)", n_picks: "Picks timed"
};
var OPTION_LABELS = {
  family: { A: "A \u00B7 Small shelving room", B: "B \u00B7 Two-block cart floor", C: "C \u00B7 Pallet-rack DC",
    D: "D \u00B7 Parts and kitting store" },
  door_wall: { bottom: "Bottom wall", top: "Top wall", left: "Left wall", right: "Right wall" },
  pack_position: { left: "Left", center: "Middle", right: "Right" },
  orders_source: { numbers: "I will type a few numbers", csv: "I have an order file" },
  concentration: { few: "A few items get most picks", somewhat: "Somewhat concentrated", even: "Picks are spread evenly" },
  storage: { by_arrival: "In the order they arrive", by_category: "By category", popularity: "Popular items nearest PACK",
    abc: "Fast, medium and slow classes", top_n: "Top sellers in the best spots" },
  cart_method: { one: "One order at a time", k: "A set number of orders", small_only: "Only small orders together" },
  print_order: { item_code: "Item code", address: "Shelf address" },
  zones_method: { free: "Anyone works anywhere", zones: "Each picker keeps to a zone" },
  release: { on_arrival: "As each order arrives", waves: "In waves", by_truck: "By truck pickup time" },
  follow_list: { yes: "Yes", no: "No" }
};
function currencySymbol() {
  try {
    var b = bundleOf();
    var c = b && b.site && b.site.currency;
    if (c) return String(c);
  } catch (e) { /* ignore */ }
  return "$";
}
function plainKey(key) {
  var t = String(key || "").replace(/_/g, " ").trim();
  return t ? t.charAt(0).toUpperCase() + t.slice(1) : "";
}
function fieldLabel(f) {
  var t = FIELD_LABELS[f.key] || plainKey(f.key);
  if (f.unit === "money") t += " (in " + currencySymbol() + ")";
  return t;
}
function optionLabel(key, value) {
  var map = OPTION_LABELS[key];
  if (map && map[value] !== undefined) return map[value];
  return plainKey(value);
}
function groupLabel(g) {
  var names = { floor: "Your floor", orders: "Orders", items: "Where items live",
    current_way: "Current way", crew_money: "Crew and money", trucks: "Trucks",
    calibration: "Model check numbers", stopwatch: "Stopwatch" };
  return names[g] || plainKey(g);
}
function prefillFor(key, state) {
  try {
    var cfg = state.config || {};
    var map = { n_aisles: cfg.layout && cfg.layout.n_aisles,
      bays_per_side: cfg.layout && cfg.layout.bays_per_side,
      n_blocks: cfg.layout && cfg.layout.n_blocks,
      pack_position: cfg.layout && cfg.layout.depot,
      per_day: cfg.orders && cfg.orders.per_day,
      n_sku: cfg.orders && cfg.orders.n_sku };
    if (map[key] !== undefined) return map[key];
  } catch (e) { /* ignore */ }
  return undefined;
}
// The five order numbers on the Orders page: the sample shop's, hidden and never sent when the owner has an order file.
var ORDER_NUMBER_KEYS = ["per_day", "lines_mean", "n_sku", "busiest_hour", "concentration", "units_per_line"];
// An error from the server as one sentence for the owner: plain sentences stay, a field path in front is dropped.
function saveError(why) {
  var t = String(why === undefined || why === null ? "" : why).trim();
  if (!t) return "We could not save your answers; press Save answers to try again.";
  if (/stopwatch|\bpicks?\b/i.test(t) && !/^[\w.\[\]]+: /.test(t)) return t;
  var m = /^[\w.\[\]]+: ([A-Z].*)$/.exec(t);
  if (m) return m[1];
  if (/^(Shift starts|Shift ends|Truck pickup|Truck cutoff|Finish time|The model holds)/.test(t)) return t;
  return "Could not save: " + t;
}
function mountQuestions(host, ctx) {
  host.innerHTML = "";
  var wrap = document.createElement("div");
  wrap.className = "door-questions";
  wrap.innerHTML = "<p>Loading questions.</p>";
  host.appendChild(wrap);
  var groups = [];
  var doc = null;
  // Start from what the owner saved before, so reopening shows it and saving again keeps it.
  var answers = {};
  try { answers = JSON.parse(JSON.stringify((ctx.state && ctx.state.given) || {})); } catch (e0) { answers = {}; }
  var touched = {};
  // FIT1: what each field showed when the door opened, and which of the two orders numbers the owner changed last.
  var baseline = {};
  var myDayAsked = false;
  var lastChanged = null;
  var gi = 0;
  // A refusal shown under its field, with the presses that fix it: {key, sentence, fixes}. It stays until the next save.
  var problem = null;
  var saveBtn = null;
  // Opened from a model-check button: a save that carries a number runs the check at once.
  var afterCheck = ctx.after === "check";
  function groupOfKey(key) {
    var found = null;
    ((doc && doc.stopwatch) || []).forEach(function (q) {
      (q.fields || []).forEach(function (f) { if (f.key === key) found = "stopwatch"; });
    });
    if (found) return found;
    ((doc && doc.questions) || []).forEach(function (q) {
      (q.fields || []).forEach(function (f) { if (f.key === key && !found) found = q.group; });
    });
    return found;
  }
  function fieldEl(key) { return wrap.querySelector('[data-qkey="' + key + '"]'); }
  function focusField(key, selectIt) {
    var el = key ? fieldEl(key) : null;
    if (!el) return false;
    try {
      el.focus();
      if (selectIt && el.select && /^(text|number)$/.test(el.getAttribute("type") || "")) el.select();
    } catch (e) { /* ignore */ }
    return true;
  }
  function button(label, fn, cls) {
    var b = document.createElement("button");
    b.setAttribute("type", "button");
    b.textContent = label;
    if (cls) b.className = cls;
    b.addEventListener("click", fn);
    return b;
  }
  function peopleNow(role) {
    try {
      var n = ctx.state.config.people.filter(function (p) { return p && p.role === role; }).length;
      return n > 0 ? n : null;
    } catch (e) { return null; }
  }
  function numberOr(v, a, b) {
    if (typeof v === "number" && isFinite(v)) return Math.round(v);
    return a !== null && a !== undefined ? a : b;
  }
  // Pickers and packers together are at most 10; null when they fit.
  function crewIssue() {
    if (answers.n_pickers === undefined && answers.n_packers === undefined) return null;
    var pk = numberOr(answers.n_pickers, peopleNow("picker"), 3);
    var pc = numberOr(answers.n_packers, peopleNow("packer"), 1);
    if (pk + pc <= 10) return null;
    var tail = " (model 10 of your " + (pk + pc) + ")";
    var fixes = [];
    if (pk >= 1 && pk <= 9) fixes.push({ label: "Keep " + plural(pk, "picker", "pickers") + ", use " + plural(10 - pk, "packer", "packers") + tail,
      set: { n_pickers: pk, n_packers: 10 - pk } });
    if (pc >= 1 && pc <= 9) fixes.push({ label: "Keep " + plural(pc, "packer", "packers") + ", use " + plural(10 - pc, "picker", "pickers") + tail,
      set: { n_pickers: 10 - pc, n_packers: pc } });
    return { key: "n_pickers", fixes: fixes,
      sentence: "The model holds up to 10 people a day; you entered " + plural(pk, "picker", "pickers") + " and " +
        plural(pc, "packer", "packers") + "." };
  }
  // Each picker keeps to one zone, so there are at most as many zones as pickers; null when they fit.
  function zonesIssue() {
    if (answers.zones_method !== "zones") return null;
    var zk = numberOr(answers.zones_k, null, 2);
    var pk = numberOr(answers.n_pickers, peopleNow("picker"), 3);
    var pc = numberOr(answers.n_packers, peopleNow("packer"), 1);
    if (zk <= pk) return null;
    var fixes = [];
    if (pk >= 2) fixes.push({ label: "Use " + pk + " zones", set: { zones_k: pk } });
    else fixes.push({ label: "Anyone works anywhere", set: { zones_method: "free" }, drop: ["zones_k"] });
    if (zk <= 9 && zk + pc <= 10) fixes.push({ label: "Count " + plural(zk, "picker", "pickers"), set: { n_pickers: zk } });
    return { key: "zones_k", fixes: fixes,
      sentence: "Each picker keeps to one zone, so " + plural(pk, "picker", "pickers") + " can cover at most " +
        plural(pk, "zone", "zones") + "." };
  }
  // The refusal, drawn under its field: the sentence and a press for each way to put it right.
  function problemBox() { return refusalBox(problem.sentence, problem.fixes); }
  function refusalBox(sentence, fixes) {
    var box = document.createElement("div");
    box.className = "door-problem";
    box.setAttribute("role", "alert");
    var p = document.createElement("p");
    p.textContent = sentence;
    box.appendChild(p);
    if (fixes && fixes.length) {
      var row = document.createElement("div");
      row.className = "door-row";
      fixes.forEach(function (fix) {
        row.appendChild(button(fix.label, function () { applyFix(fix); }, "door-fix"));
      });
      box.appendChild(row);
    }
    return box;
  }
  // The value a field holds as the door keeps it (undefined when blank).
  function fieldValue(el) {
    var k = el.getAttribute("data-qkey");
    var v = el.value;
    if (typeof v === "string" && !v.trim()) return undefined;
    if (k === "measured_s") {
      var secs = parseDuration(v);
      return isNaN(secs) ? String(v).trim() : secs;
    }
    if (el.getAttribute("type") === "number") v = parseFloat(v);
    if (v === "yes") v = true;
    if (v === "no") v = false;
    return v;
  }
  function sameVal(a, b) {
    var x = (a === undefined || a === null) ? "" : String(a).trim(), y = (b === undefined || b === null) ? "" : String(b).trim();
    if (x === y) return true;
    var nx = Number(x), ny = Number(y);
    return x !== "" && y !== "" && isFinite(nx) && isFinite(ny) && nx === ny;
  }
  // Another answer differs from what the door opened with, so the last check no longer describes this floor.
  function dirtyOther() {
    return Object.keys(baseline).some(function (k) { return k !== "capacity_value" && !sameVal(answers[k], baseline[k]); });
  }
  function hasOrderFile() {
    var o = ((ctx.state && ctx.state.config) || {}).orders || {};
    return o.source === "csv" || answers.orders_source === "csv";
  }
  // A timing the model can use is left to check with.
  function stopwatchUsable() {
    var m = answers.measured_s;
    if (typeof m !== "number" || !isFinite(m)) return false;
    var n = (typeof answers.n_picks === "number" && answers.n_picks > 0) ? answers.n_picks : 20;
    var cfg = (ctx.state && ctx.state.config) || {};
    var unit = 3;
    try { if (typeof cfg.handling.pick_unit_s === "number") unit = cfg.handling.pick_unit_s; } catch (e0) { /* default */ }
    var units = Number(answers.units_per_line || (cfg.orders && cfg.orders.units_per_line) || 5.5);
    return m / n - unit * units >= 2 - 1e-9;
  }
  function ordersOpts() {
    var cfgOrders = ((ctx.state && ctx.state.config) || {}).orders || {};
    var o = { keepDay: !!answers.keep_day, dirty: dirtyOther(),
      perDay: answers.per_day !== undefined ? answers.per_day : cfgOrders.per_day,
      finishLeft: answers.finish_time !== undefined && String(answers.finish_time).trim() !== "",
      stopwatchLeft: stopwatchUsable() };
    if (lastChanged === "per_day") o.noResize = true;
    return o;
  }
  // The check of the orders-a-day number (owner.js); a missing check counts as ok.
  function ordersResult(raw) {
    var fl = global.OwnerFlow;
    if (!fl || typeof fl.ordersCheck !== "function") return { level: "ok", text: "", fixes: [] };
    try { return fl.ordersCheck(raw, ordersOpts()) || { level: "ok", text: "", fixes: [] }; }
    catch (e0) { return { level: "ok", text: "", fixes: [] }; }
  }
  // The check, drawn under the field without drawing the page again, so the cursor stays where it is.
  function drawOrdersCheck() {
    var slot = wrap.querySelector('[data-qcheck="capacity_value"]');
    if (!slot) return;
    slot.innerHTML = "";
    if (problem && problem.key === "capacity_value") return;
    var el = fieldEl("capacity_value");
    var raw = el ? el.value : answers.capacity_value;
    if (raw === undefined || raw === null || !String(raw).trim()) {
      var o = ((ctx.state && ctx.state.config) || {}).orders || {};
      // Taking the number back takes back only the number: the day stays as it was sized.
      if (o.source === "synthetic" && isFinite(Number(o.per_day))) {
        var bn = document.createElement("p");
        bn.className = "door-note door-ordersnote";
        bn.setAttribute("role", "status");
        bn.textContent = "Your simulated day stays at " + fmtCount(o.per_day) + " orders.";
        slot.appendChild(bn);
      }
      return;
    }
    var res = ordersResult(raw);
    if (res.level === "stop") { slot.appendChild(refusalBox(res.text, res.fixes)); return; }
    if (res.level !== "note") return;
    var p = document.createElement("p");
    p.className = "door-note door-ordersnote";
    p.setAttribute("role", "status");
    p.textContent = res.text;
    slot.appendChild(p);
    if (res.fixes && res.fixes.length) {
      var row = document.createElement("div");
      row.className = "door-row";
      res.fixes.forEach(function (fix) { row.appendChild(button(fix.label, function () { applyFix(fix); }, "door-fix")); });
      slot.appendChild(row);
    }
  }
  function baselineHad(key) { return Object.prototype.hasOwnProperty.call(baseline, key); }
  // The number in a field differs from what the door opened with (even if no input event fired).
  function changedHere(key) { return baselineHad(key) && !sameVal(answers[key], baseline[key]); }
  function fmtCount(n) { return String(Math.round(Number(n))).replace(/\B(?=(\d{3})+(?!\d))/g, ","); }
  // The words under "Orders on a usual day": what saving it does to the simulated day.
  function perDayNoteText(raw) {
    var o = ((ctx.state && ctx.state.config) || {}).orders || {};
    if (o.source === "csv" || hasOrderFile()) return "";
    var sample = o.source === "uci_sam";
    if (sample && sameVal(raw, o.per_day)) {
      return "Left as it is, your simulated day uses a sample shop's orders. Type your number to size it.";
    }
    return "This is the size of your simulated day.";
  }
  // The orders-a-day number changed in this door, checked before the save; a stop is handed to its field.
  function capacityProblem() {
    if (answers.capacity_value === undefined || !changedHere("capacity_value")) return null;
    var res = ordersResult(answers.capacity_value);
    return res.level === "stop" ? res : null;
  }
  // A press from the check: the plain answer, then the check is drawn again (keep and my-day), or the save runs.
  function applyOrdersFix(fix) {
    collect();
    var hadBox = !!problem;
    problem = null;
    if (fix.act === "keep-day") { answers.keep_day = true; }
    else if (fix.act === "my-day") { delete answers.keep_day; lastChanged = "capacity_value"; myDayAsked = true; }
    else if (fix.act === "aside") {
      delete answers.capacity_value;
      if (checkAnswers()) { paint(); submit(saveBtn); }
      return;
    } else if (fix.act === "finish-aside") {
      delete answers.finish_time;
      if (checkAnswers()) { paint(); submit(saveBtn); }
      return;
    } else if (fix.act === "time-picks") {
      // Instead: the number goes, and the stopwatch page opens on the seconds.
      delete answers.capacity_value;
      gi = Math.max(0, groups.indexOf("stopwatch"));
      paint("measured_s");
      return;
    }
    if (hadBox) paint("capacity_value"); else drawOrdersCheck();
  }
  // Show the page that holds the field, say what is wrong under it, and put the cursor in it.
  function fieldProblem(key, sentence, fixes) {
    var g = groupOfKey(key);
    if (g === null || groups.indexOf(g) < 0) { wrap.querySelector(".door-out").textContent = sentence; return; }
    gi = groups.indexOf(g);
    problem = { key: key, sentence: sentence, fixes: fixes || [] };
    paint(key);
  }
  // One press: set the answers the fix names, drop the ones it drops, check again, and save.
  function applyFix(fix) {
    if (fix.act) { applyOrdersFix(fix); return; }
    Object.keys(fix.set || {}).forEach(function (k) { answers[k] = fix.set[k]; });
    (fix.drop || []).forEach(function (k) { delete answers[k]; });
    problem = null;
    if (checkAnswers()) { paint(); submit(saveBtn); }
  }
  // The truck pickup has to fall between the cutoff and the end of the shift plus overtime.
  function pickupBounds() {
    var cfg = (ctx.state && ctx.state.config) || {};
    var sh = cfg.shift || {};
    var car = (cfg.carriers && cfg.carriers[0]) || {};
    var endM = clockMinutes(parseClock(answers.shift_end !== undefined ? answers.shift_end : sh.end));
    var cutM = clockMinutes(parseClock(answers.cutoff !== undefined ? answers.cutoff : car.cutoff));
    return { min: cutM, max: endM === null ? null : endM + (Number(sh.overtime_min) || 0) };
  }
  // The typed answers that cannot be right, each handed to fieldProblem; true when all can be saved.
  function checkAnswers() {
    problem = null;
    // A box from the last try goes as soon as the owner saves again; a new one is drawn if something is still wrong.
    Array.prototype.forEach.call(wrap.querySelectorAll(".door-problem"), function (b) { b.parentNode.removeChild(b); });
    // Every time that can be read is written back as HH:MM first; then the first one that cannot is named.
    var unreadable = null;
    for (var i = 0; i < CLOCK_KEYS.length; i++) {
      var key = CLOCK_KEYS[i];
      var v = answers[key];
      if (v === undefined || v === null || (typeof v === "string" && !v.trim())) continue;
      var got = parseClock(v);
      if (got === null) { if (!unreadable) unreadable = key; continue; }
      answers[key] = got;
      var el = fieldEl(key);
      if (el) el.value = got;
    }
    if (unreadable) {
      fieldProblem(unreadable, CLOCK_NAMES[unreadable] + " must be a clock time like 07:00 or 7 am; you typed " +
        String(answers[unreadable]).trim() + "." + (unreadable === "pickup" ? " It also has to fall between the truck cutoff and the end of your shift." : ""),
        (function () {
          var b = unreadable === "pickup" ? pickupBounds() : null;
          var fx = clockFixes(unreadable, answers[unreadable], b);
          return fx.length ? fx : windowFixes(unreadable, b);
        })());
      return false;
    }
    var more = crewIssue() || zonesIssue() || stopwatchIssue(answers);
    if (more) { fieldProblem(more.key, more.sentence, more.fixes); return false; }
    // The orders-a-day number, only when it changed in this door, so a save on the crew page is never held up by a
    // number left alone. Only a stop blocks.
    var stop = capacityProblem();
    if (stop) { fieldProblem("capacity_value", stop.text, stop.fixes); return false; }
    return true;
  }
  function paint(focusKey) {
    var keep = null, inside = false;
    try {
      var ae = document.activeElement;
      if (ae && wrap.contains && wrap.contains(ae)) { inside = true; keep = ae.getAttribute("data-qkey"); }
    } catch (e0) { keep = null; }
    wrap.innerHTML = "";
    var h = document.createElement("h3");
    h.textContent = "Answer questions";
    wrap.appendChild(h);
    if (!groups.length) { wrap.appendChild(note("No questions loaded.")); return; }
    gi = Math.max(0, Math.min(gi, groups.length - 1));
    var g = groups[gi];
    var gh = document.createElement("h4");
    gh.setAttribute("data-qgroup", g);
    gh.textContent = groupLabel(g) + " (" + (gi + 1) + " of " + groups.length + ")";
    wrap.appendChild(gh);
    var qs = doc.questions.filter(function (q) { return q.group === g; });
    if (g === "stopwatch") qs = doc.stopwatch || [];
    if (g === "floor") {
      var hand = document.createElement("div");
      hand.className = "door-row";
      var handBtn = document.createElement("button");
      handBtn.setAttribute("type", "button");
      handBtn.id = "door-floor-edit";
      handBtn.textContent = "Edit your floor";
      handBtn.addEventListener("click", function () { global.OwnerFlow.openDoor("layout", {}); });
      hand.appendChild(handBtn);
      var handNote = document.createElement("span");
      handNote.className = "door-note";
      handNote.textContent = "Draw it yourself: aisles, bays, packing benches, docks and more, with a picture that redraws.";
      hand.appendChild(handNote);
      wrap.appendChild(hand);
    }
    // An order file instead of numbers: the sample shop's five numbers are hidden and never saved as the owner's.
    var csvMode = g === "orders" && answers.orders_source === "csv";
    qs.forEach(function (q) {
      var keys = (q.fields || []).map(function (f) { return f.key; });
      if (csvMode && keys.length && keys.every(function (k) { return ORDER_NUMBER_KEYS.indexOf(k) >= 0; })) return;
      var box = document.createElement("div");
      box.className = "door-q";
      var p = document.createElement("p");
      p.textContent = enText(q.text, q.id);
      box.appendChild(p);
      (q.fields || []).forEach(function (f) {
        var lab = document.createElement("label");
        lab.className = "door-field";
        var span = document.createElement("span");
        span.textContent = fieldLabel(f);
        lab.appendChild(span);
        var cur = answers[f.key] !== undefined ? answers[f.key] : prefillFor(f.key, ctx.state);
        var inp;
        if (f.kind === "choice" && f.options) {
          inp = document.createElement("select");
          inp.setAttribute("data-qkey", f.key);
          f.options.forEach(function (o) {
            var op = document.createElement("option");
            op.value = o; op.textContent = optionLabel(f.key, o);
            inp.appendChild(op);
          });
          inp.value = (cur !== undefined && cur !== null) ? cur : f.default;
          if (f.key === "orders_source") {
            inp.addEventListener("change", function () {
              collect();
              if (answers.orders_source === "csv") ORDER_NUMBER_KEYS.forEach(function (k) { delete answers[k]; });
              paint("orders_source");
            });
          }
        } else if (f.kind === "yesno") {
          inp = document.createElement("select");
          inp.setAttribute("data-qkey", f.key);
          ["yes", "no"].forEach(function (o) {
            var op = document.createElement("option");
            op.value = o; op.textContent = optionLabel("follow_list", o);
            inp.appendChild(op);
          });
          inp.value = cur === false || cur === "no" ? "no" : "yes";
        } else {
          inp = numberInput(f, (cur !== undefined && cur !== null) ? cur : f.default);
          if (f.kind === "time" || CLOCK_KEYS.indexOf(f.key) >= 0 || f.key === "measured_s") {
            // A number input drops "16:00" (and "3:20") when it is set, so set it again as text.
            var shown = (cur !== undefined && cur !== null) ? cur : f.default;
            inp.setAttribute("type", "text");
            if (f.key === "measured_s") { inp.removeAttribute("min"); inp.removeAttribute("max"); }
            inp.value = (shown !== undefined && shown !== null) ? shown : "";
          }
        }
        lab.appendChild(inp);
        box.appendChild(lab);
        // What the field showed when it was first drawn: the door tells a changed number from one left alone.
        if (!Object.prototype.hasOwnProperty.call(baseline, f.key)) baseline[f.key] = fieldValue(inp);
        if (f.key === "per_day") {
          var pdNote = document.createElement("p");
          pdNote.className = "door-note";
          pdNote.setAttribute("data-qnote", "per_day");
          pdNote.textContent = perDayNoteText(inp.value);
          box.appendChild(pdNote);
          inp.addEventListener("input", function () {
            lastChanged = "per_day";
            var pv = fieldValue(inp);
            if (pv === undefined) delete answers.per_day; else answers.per_day = pv;
            pdNote.textContent = perDayNoteText(inp.value);
            drawOrdersCheck();
          });
        }
        if (problem && problem.key === f.key) box.appendChild(problemBox());
        if (f.key === "capacity_value") {
          var checkSlot = document.createElement("div");
          checkSlot.className = "door-check";
          checkSlot.setAttribute("data-qcheck", "capacity_value");
          box.appendChild(checkSlot);
          inp.addEventListener("input", function () {
            lastChanged = "capacity_value";
            var cv = fieldValue(inp);
            if (cv === undefined) delete answers.capacity_value; else answers.capacity_value = cv;
            drawOrdersCheck();
          });
        }
        if (f.key === "orders_source" && csvMode) {
          var csvRow = document.createElement("div");
          csvRow.className = "door-row";
          csvRow.appendChild(button("Save these answers and load my order file", function (ev) {
            collect();
            ORDER_NUMBER_KEYS.forEach(function (k) { delete answers[k]; });
            if (!checkAnswers()) return;
            submit(ev.currentTarget || saveBtn, function () { global.OwnerFlow.openDoor("orders", { focus: "file" }); });
          }, "door-load-file"));
          box.appendChild(csvRow);
        }
      });
      wrap.appendChild(box);
    });
    // A number changed before the page was drawn again keeps its check.
    if (changedHere("capacity_value")) drawOrdersCheck();
    var nav = document.createElement("div");
    nav.className = "door-row";
    if (gi > 0) {
      var back = document.createElement("button");
      back.textContent = "Back";
      back.addEventListener("click", function () { collect(); gi -= 1; paint(); });
      nav.appendChild(back);
    }
    if (gi < groups.length - 1) {
      var next = document.createElement("button");
      next.textContent = "Next";
      next.addEventListener("click", function () { collect(); gi += 1; paint(); });
      nav.appendChild(next);
    }
    var save = document.createElement("button");
    save.textContent = "Save answers";
    save.addEventListener("click", function () {
      collect();
      if (!checkAnswers()) return;
      submit(save);
    });
    saveBtn = save;
    nav.appendChild(save);
    wrap.appendChild(nav);
    var out = document.createElement("div");
    out.className = "door-out";
    wrap.appendChild(out);
    capCrew();
    var want = focusKey;
    if (want === "*") {
      var first = wrap.querySelector("[data-qkey]");
      want = first ? first.getAttribute("data-qkey") : null;
    }
    if (want) focusField(want, true);
    else if (keep) focusField(keep, false);
    else if (inside) {
      // Next or Back was pressed with the keyboard: carry on in the new page's first field, not at the top of the page.
      var firstField = wrap.querySelector("[data-qkey]");
      if (firstField) focusField(firstField.getAttribute("data-qkey"), false);
    }
  }
  // While typing, each of pickers and packers can be at most 10 minus the other.
  function capCrew() {
    var a = fieldEl("n_pickers"), b = fieldEl("n_packers");
    if (!a || !b) return;
    function cap() {
      var av = parseInt(a.value, 10), bv = parseInt(b.value, 10);
      b.setAttribute("max", String(Math.max(1, Math.min(9, 10 - (isFinite(av) ? av : 0)))));
      a.setAttribute("max", String(Math.max(1, Math.min(9, 10 - (isFinite(bv) ? bv : 0)))));
    }
    a.addEventListener("input", cap);
    b.addEventListener("input", cap);
    cap();
  }
  function note(t) { var p = document.createElement("p"); p.className = "door-note"; p.textContent = t; return p; }
  function collect() {
    if (groups.length) touched[groups[Math.max(0, Math.min(gi, groups.length - 1))]] = true;
    wrap.querySelectorAll("[data-qkey]").forEach(function (el) {
      var k = el.getAttribute("data-qkey");
      // A blank or whitespace answer is "not given": it is never sent.
      var v = fieldValue(el);
      if (v === undefined) { delete answers[k]; return; }
      answers[k] = v;
    });
    if (answers.orders_source === "csv") ORDER_NUMBER_KEYS.forEach(function (k) { delete answers[k]; });
  }
  // The two ways to give the model a number to check against, as presses that open the exact field.
  function modelCheckButtons(out) {
    var row = document.createElement("div");
    row.className = "door-row";
    function go(group, key) { collect(); gi = Math.max(0, groups.indexOf(group)); paint(key); }
    row.appendChild(button("Type how many orders you finish a day", function () { go("calibration", "capacity_value"); }, "door-check-fix"));
    row.appendChild(button("Time 20 picks (about 15 min)", function () { go("stopwatch", "measured_s"); }, "door-check-fix"));
    out.appendChild(row);
  }
  // "How many items are in a usual pick?": a press sets the answer and saves.
  function itemsQuestion() {
    var box = document.createElement("div");
    box.className = "door-pick-items";
    box.setAttribute("role", "group");
    box.setAttribute("aria-labelledby", "door-pick-items-h");
    var q = document.createElement("p");
    q.id = "door-pick-items-h";
    q.textContent = "How many items are in a usual pick?";
    box.appendChild(q);
    var row = document.createElement("div");
    row.className = "door-row";
    function use(n) {
      if (!isFinite(n) || n < 1 || n > 12) { msg.textContent = "Type a number of items from 1 to 12."; return; }
      answers.units_per_line = n;
      submit(saveBtn);
    }
    [1, 2, 3, 5].forEach(function (n) { row.appendChild(button(String(n), function () { use(n); }, "door-pick-item")); });
    var lab = document.createElement("label");
    lab.className = "door-field";
    var span = document.createElement("span");
    span.textContent = "or another number from 1 to 12";
    lab.appendChild(span);
    var inp = document.createElement("input");
    inp.setAttribute("type", "number");
    inp.setAttribute("min", "1");
    inp.setAttribute("max", "12");
    lab.appendChild(inp);
    row.appendChild(lab);
    row.appendChild(button("Use this number", function () { use(parseFloat(inp.value)); }, "door-pick-items-use"));
    box.appendChild(row);
    var msg = document.createElement("p");
    msg.className = "door-note";
    msg.setAttribute("role", "status");
    box.appendChild(msg);
    return box;
  }
  // What goes to the server: the keep-the-day choice stays here, and the orders-a-day number sizes the simulated day when it is
  // the one of the two orders numbers changed last (no order file, and the day is not kept).
  function payloadAnswers() {
    var send = Object.assign({}, answers);
    delete send.keep_day;
    var cap = answers.capacity_value;
    if (!hasOrderFile() && !answers.keep_day && typeof cap === "number" && isFinite(cap) &&
        (changedHere("capacity_value") || myDayAsked) && lastChanged !== "per_day") {
      var n = Math.round(cap);
      if (n >= 1 && n <= 5000) send.per_day = n;
    }
    return send;
  }
  async function submit(btn, then) {
    btn.disabled = true;
    var out = wrap.querySelector(".door-out");
    out.textContent = "Saving.";
    try {
      var sendAnswers = payloadAnswers();
      var res = await fetchJson("/api/v4/intake/answers", { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ answers: sendAnswers, base: ctx.state.config }) });
      if (failedRoute(res.status)) { unavailable(host); return; }
      if (!res.ok) {
        if (/cutoff <= pickup <= shift end/.test(String(res.body && res.body.error || ""))) {
          var pb = pickupBounds();
          var pfix = [];
          function hhmm(m) { return pad2(Math.floor(m / 60)) + ":" + pad2(m % 60); }
          if (pb.max !== null && pb.max < 1440) pfix.push({ label: "Use " + hhmm(pb.max) + " (the last minute your shift allows)", set: { pickup: hhmm(pb.max) } });
          if (pb.min !== null && (pb.max === null || pb.min <= pb.max)) pfix.push({ label: "Use " + hhmm(pb.min) + " (the truck cutoff)", set: { pickup: hhmm(pb.min) } });
          btn.disabled = false;
          out.textContent = "";
          fieldProblem("pickup", "Truck pickup has to come after the truck cutoff" + (pb.min !== null ? " (" + hhmm(pb.min) + ")" : "") +
            " and by the end of your shift" + (pb.max !== null ? " (" + hhmm(pb.max) + ")" : "") + ". Change the pickup, the cutoff or the shift.", pfix);
          return;
        }
        out.textContent = saveError(res.body && res.body.error);
        btn.disabled = false;
        return;
      }
      var problem2 = await floorFitProblem(res.body && res.body.config);
      if (problem2) {
        // One press sets the floor numbers the fix names and saves again.
        showFitFix(out, problem2, function (fix) {
          Object.keys(fix.set).forEach(function (k) { answers[k] = fix.set[k]; });
          submit(btn, then);
        });
        btn.disabled = false;
        return;
      }
      var sw = res.body && res.body.extras && res.body.extras.stopwatch;
      var calib = res.body && res.body.extras && res.body.extras.calibration;
      var given = {};
      try { given = JSON.parse(JSON.stringify(Object.assign({}, answers, sendAnswers.per_day !== undefined ? { per_day: sendAnswers.per_day } : {}))); } catch (e1) { given = {}; }
      // Saved: what the door shows now is what it opens with from here on, the day it just sized included.
      if (sendAnswers.per_day !== undefined) {
        answers.per_day = sendAnswers.per_day;
        var dayField = fieldEl("per_day");
        if (dayField) dayField.value = String(sendAnswers.per_day);
      }
      Object.keys(baseline).forEach(function (k) { baseline[k] = answers[k]; });
      lastChanged = null;
      myDayAsked = false;
      var before = (ctx.state && ctx.state.config) || {};
      // A group the owner visited and left blank means "take the old number back".
      var upd = Object.assign({}, res.body, { given: given,
        reset_calibration: !!(touched.calibration && !calib),
        reset_stopwatch: !!(touched.stopwatch && !sw) });
      // Saved from a model-check button with a number in it: the check runs at once.
      var runCheck = afterCheck && !!(calib || sw);
      if (runCheck) { upd.simulate_now = true; afterCheck = false; }
      ctx.update(upd);
      out.innerHTML = "";
      var done = document.createElement("p");
      done.textContent = "Saved.";
      out.appendChild(done);
      var msgs = {};
      Object.keys(touched).forEach(function (g) {
        msgs[g === "stopwatch" ? "calibration" : g] = ["Saved."];
      });
      // What moved by itself with the answers: the breaks follow the shift, the carts take the orders asked of them.
      var after = (res.body && res.body.config) || {};
      var movedLines = [];
      ((res.body && res.body.understood) || []).forEach(function (u) {
        var item = null;
        try {
          if (u.path === "shift.breaks" && JSON.stringify((before.shift || {}).breaks) !== JSON.stringify((after.shift || {}).breaks)) item = "crew_money";
          if (u.path === "carts.order_slots" && JSON.stringify((before.carts || {}).order_slots) !== JSON.stringify((after.carts || {}).order_slots)) item = "current_way";
          if (u.path === "orders.per_day") item = "orders";
        } catch (e2) { item = null; }
        var line = enText(u.line, "");
        if (!item || !line) return;
        var mp = document.createElement("p");
        mp.className = "door-moved";
        mp.textContent = line;
        out.appendChild(mp);
        msgs[item] = (msgs[item] || ["Saved."]).concat([line]);
        movedLines.push(line);
      });
      if (touched.calibration && !calib) {
        var gone = (sw && sw.measured_s_per_pick)
          ? "Saved. No model-check numbers given, so only your stopwatch checks the model."
          : "Saved. No model-check numbers given yet, so the model is not checked.";
        msgs.calibration = [gone];
        if (!(sw && sw.measured_s_per_pick)) {
          out.appendChild(note("No model-check numbers given yet, so the model is not checked."));
          modelCheckButtons(out);
        }
      }
      if (sw && sw.measured_s_per_pick) {
        var conv = document.createElement("p");
        conv.className = "door-stopwatch-value";
        conv.textContent = stopwatchLine(sw);
        out.appendChild(conv);
        msgs.calibration = (msgs.calibration || ["Saved."]).concat([conv.textContent]);
        // Too short for a pick of this many items: ask how many a usual pick has instead of throwing the timing away.
        var fileNow = answers.orders_source === "csv" || (((res.body && res.body.config) || {}).orders || {}).source === "csv";
        if (sw.floored && !fileNow) out.appendChild(itemsQuestion());
      }
      // The floor was changed since the model was last checked: say so and offer the press.
      var stale = false;
      try { stale = !runCheck && typeof ctx.isStale === "function" && !!ctx.isStale(); } catch (e3) { stale = false; }
      if (stale) {
        out.appendChild(note("Your changes are not in the model yet."));
        var srow = document.createElement("div");
        srow.className = "door-row";
        srow.appendChild(button("Check the model with this change", function () {
          if (global.OwnerFlow && global.OwnerFlow.simulate) global.OwnerFlow.simulate({ early: true });
          else ctx.update({ simulate_now: true });
        }, "door-stale-check"));
        out.appendChild(srow);
      }
      Object.keys(msgs).forEach(function (item) { if (ctx.note) ctx.note(item, msgs[item]); });
      btn.disabled = false;
      if (then) then(res);
    } catch (e) { out.textContent = "We could not save your answers; press Save answers to try again."; btn.disabled = false; }
  }
  fetch("/api/v4/intake/questions").then(function (r) {
    if (failedRoute(r.status)) throw { unavailable: true };
    return r.json();
  }).then(function (d) {
    doc = d;
    var seen = [];
    (doc.questions || []).forEach(function (q) { if (seen.indexOf(q.group) < 0) seen.push(q.group); });
    groups = GROUP_ORDER.filter(function (g) { return seen.indexOf(g) >= 0; });
    if (doc.stopwatch && doc.stopwatch.length) groups.push("stopwatch");
    // Opened on a page, or on one field: show that page and put the cursor in the field.
    var focusKey = null;
    // Asked to land on one of the five order numbers: they show only under "I will type a few numbers", so choose that.
    if (ctx.focus && ORDER_NUMBER_KEYS.indexOf(ctx.focus) >= 0 && answers.orders_source === "csv") answers.orders_source = "numbers";
    var fg = ctx.focus ? groupOfKey(ctx.focus) : null;
    if (fg && groups.indexOf(fg) >= 0) { gi = groups.indexOf(fg); focusKey = ctx.focus; }
    else if (ctx.group && groups.indexOf(ctx.group) >= 0) { gi = groups.indexOf(ctx.group); focusKey = "*"; }
    paint(focusKey);
  }).catch(function (e) {
    if (e && e.unavailable) { unavailable(host); return; }
    wrap.textContent = "Could not load questions.";
  });
}
function mountQuestionsDoor(host, ctx) {
  if (ctx.fixture) {
    var canned = fixtureDoors();
    if (canned && canned.questions && canned.questions.ok) {
      /* Fixture mode: still serve the live question list (static, never 404s). */
    }
  }
  mountQuestions(host, ctx);
}
global.OwnerFlow = global.OwnerFlow || {};
global.OwnerFlow.parseClock = parseClock;
global.OwnerFlow.clockFixes = clockFixes;
global.OwnerFlow.windowFixes = windowFixes;
global.OwnerFlow.parseDuration = parseDuration;
global.OwnerFlow.restopwatch = restopwatch;
global.OwnerFlow.stopwatchIssue = stopwatchIssue;
global.OwnerFlow.stopwatchLine = stopwatchLine;
global.OwnerFlow.finishProblem = finishProblem;
global.OwnerFlow.questionLabels = { field: fieldLabel, option: optionLabel, group: groupLabel,
  maps: { fields: FIELD_LABELS, options: OPTION_LABELS } };
if (global.OwnerFlow.registerDoor) global.OwnerFlow.registerDoor("questions", { label: "Answer questions", mount: mountQuestionsDoor });

/* ---------------- floor editor loader + photo door ---------------- */
// layout_editor.js loads the first time a floor door needs it (a page that lists it in a script tag has it already).
var editorWaiting = null;
function withEditor(cb) {
  if (global.LayoutEditor) { cb(global.LayoutEditor); return; }
  if (editorWaiting) { editorWaiting.push(cb); return; }
  editorWaiting = [cb];
  function finish(ed) {
    var list = editorWaiting || [];
    editorWaiting = null;
    list.forEach(function (fn) { try { fn(ed); } catch (e) { /* ignore */ } });
  }
  try {
    var s = document.createElement("script");
    s.src = "/owner/layout_editor.js";
    s.onload = function () { finish(global.LayoutEditor || null); };
    s.onerror = function () { finish(null); };
    document.head.appendChild(s);
  } catch (e) { finish(null); }
}
// The editor inside a host element: the config to start from and what Undo goes back to.
function mountEditorIn(host, ctx, opts) {
  withEditor(function (ed) {
    if (!ed) {
      host.innerHTML = "";
      var p = document.createElement("p");
      p.className = "door-note";
      p.textContent = "The floor editor could not be loaded, so use Answer questions to set your floor.";
      host.appendChild(p);
      return;
    }
    opts = opts || {};
    var mountOpts = { originName: opts.originName, heading: opts.heading };
    if (opts.fromConfig) mountOpts.values = ed.valuesFromConfig(opts.fromConfig);
    ed.mount(host, ctx, mountOpts);
  });
}
var PHOTO_HINT = "A plan or sketch seen from above works best: write the aisle numbers, DOOR and PACK on it.";
var HAND_NOTE = "No picture, or it was not read well? Set your floor by hand.";
function mountPhoto(host, ctx) {
  host.innerHTML = "";
  var wrap = document.createElement("div");
  wrap.className = "door-photo";
  host.appendChild(wrap);
  var h = document.createElement("h3");
  h.textContent = "Photo or sketch of your floor";
  wrap.appendChild(h);
  var hint = document.createElement("p");
  hint.className = "door-note";
  hint.id = "door-photo-hint";
  hint.textContent = PHOTO_HINT;
  wrap.appendChild(hint);
  /* Who reads the picture, from the studio itself (never chosen by the page). */
  var readerInfo = { reader: "", label: "" };
  var readerLine = document.createElement("p");
  readerLine.className = "door-note";
  readerLine.id = "door-photo-reader";
  wrap.appendChild(readerLine);
  if (!ctx.fixture) {
    try {
      fetch("/api/v4/muse/budget").then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
        if (!d) return;
        readerInfo = { reader: String(d.photo_reader || ""), label: String(d.photo_reader_label || "") };
        readerLine.textContent = d.photo_hint ? String(d.photo_hint) : "";
      }).catch(function () { /* the line stays empty */ });
    } catch (e) { /* ignore */ }
  }
  var pick = document.createElement("input");
  pick.setAttribute("type", "file");
  pick.setAttribute("accept", "image/jpeg,image/png");
  wrap.appendChild(pick);
  var out = document.createElement("div");
  out.className = "door-out";
  wrap.appendChild(out);
  // The floor editor on its own, from the standard floor (or the saved one).
  function byHand() {
    out.innerHTML = "";
    var eh = document.createElement("div");
    eh.className = "door-edit-host";
    out.appendChild(eh);
    mountEditorIn(eh, ctx, {});
  }
  var canned = ctx.fixture ? fixtureDoors() : null;
  var cannedPhoto = canned && canned.photo ? canned.photo : null;
  if (ctx.fixture && cannedPhoto) {
    var note = document.createElement("p");
    note.className = "door-note";
    note.textContent = "Fixture demo: the floor check below uses saved sample data.";
    wrap.appendChild(note);
    renderPhotoResult(wrap, out, {
      photo_url: "/owner/fixture_sketch.svg",
      config: { layout: { n_aisles: 10, bays_per_side: 16, depot: "left" } },
      muse: { read: true, message: "Fixture demo: these values are saved sample data, not read from a picture." },
      fields: demoPhotoFields()
    }, ctx, true);
  } else {
    var by = document.createElement("div");
    by.className = "door-row";
    var byBtn = document.createElement("button");
    byBtn.setAttribute("type", "button");
    byBtn.id = "door-photo-by-hand";
    byBtn.textContent = "Edit your floor by hand";
    by.appendChild(byBtn);
    var byNote = document.createElement("span");
    byNote.className = "door-note";
    byNote.textContent = HAND_NOTE;
    by.appendChild(byNote);
    wrap.insertBefore(by, out);
    byBtn.addEventListener("click", byHand);
  }
  // The picture that was last sent, resized, so a failed read can be tried again without picking the file again.
  var keptUrl = null;
  function pickFree() { pick.disabled = false; pick.value = ""; }
  function addButton(row, label, id, fn) {
    var b = document.createElement("button");
    b.setAttribute("type", "button");
    if (id) b.id = id;
    b.textContent = label;
    b.addEventListener("click", fn);
    row.appendChild(b);
    return b;
  }
  // A sentence, and the presses that go on from it.
  function photoStuck(text, buttons) {
    out.innerHTML = "";
    var p = document.createElement("p");
    p.className = "door-note door-photo-stuck";
    p.setAttribute("role", "status");
    p.textContent = text;
    out.appendChild(p);
    var row = document.createElement("div");
    row.className = "door-row";
    buttons.forEach(function (b) { addButton(row, b[0], b[1], b[2]); });
    out.appendChild(row);
  }
  function readAgain() { if (keptUrl) readPicture(keptUrl); }
  function pickAnother() { pick.value = ""; pick.click(); }
  function notReadable(text) {
    photoStuck(text, [["Pick another picture", "door-photo-another", pickAnother],
      ["Edit your floor by hand", "door-photo-by-hand-2", byHand]]);
  }
  function readPicture(url) {
    keptUrl = url;
    var claudeReader = /^claude-/.test(readerInfo.reader);
    out.textContent = claudeReader
      ? "Reading your picture with " + (readerInfo.label || "Claude") + " (about 20 seconds)…"
      : "Reading the photo.";
    /* The picker waits until the answer arrives. */
    pick.disabled = true;
    fetch("/api/v4/intake/floor-image", { method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ data: url, base: baseOf(ctx) }) }).then(function (r) {
      if (failedRoute(r.status)) throw { unavailable: true };
      return r.json().then(function (b) { return { status: r.status, ok: r.ok, body: b }; },
        function () { return { status: r.status, ok: r.ok, body: null }; });
    }).then(function (res) {
      pickFree();
      if (!res.ok) {
        if (res.status === 413) {
          notReadable("That picture is still too large after we shrank it. Pick a smaller one, or set your floor by hand.");
        } else if (res.status === 415) {
          notReadable("That file is not a JPEG or PNG picture (a photo or a screenshot works).");
        } else {
          photoStuck("We could not read the picture this time.", [["Read the picture again", "door-photo-retry", readAgain],
            ["Edit your floor by hand", "door-photo-by-hand-2", byHand]]);
        }
        return;
      }
      // No card here: the owner checks the reading in the editor below, and its Use this floor saves and simulates.
      ctx.update(Object.assign({}, res.body, { hold_confirm: true }));
      renderPhotoResult(wrap, out, { photo_url: url, config: res.body.config, muse: res.body.muse,
        fields: res.body.fields }, ctx, false, readAgain);
      if (ctx.note) ctx.note("floor", [photoSentence(res.body)]);
    }).catch(function (e) {
      pickFree();
      if (e && e.unavailable) { unavailable(host); return; }
      photoStuck("We could not reach the studio; is it still running?", [["Read the picture again", "door-photo-retry", readAgain],
        ["Edit your floor by hand", "door-photo-by-hand-2", byHand]]);
    });
  }
  pick.addEventListener("change", function () {
    var f = pick.files && pick.files[0];
    if (!f) return;
    if (f.size > 50 * 1000 * 1000) { pickFree(); notReadable("That file is over 50 MB."); return; }
    var img = new Image();
    var objUrl = URL.createObjectURL(f);
    img.onload = function () {
      try { URL.revokeObjectURL(objUrl); } catch (e) { /* ignore */ }
      var scale = Math.min(1, 1600 / Math.max(img.width, img.height));
      var cv = document.createElement("canvas");
      cv.width = Math.max(1, Math.round(img.width * scale));
      cv.height = Math.max(1, Math.round(img.height * scale));
      cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height);
      var url = cv.toDataURL(f.type === "image/png" ? "image/png" : "image/jpeg", 0.85);
      readPicture(url);
    };
    img.onerror = function () {
      try { URL.revokeObjectURL(objUrl); } catch (e) { /* ignore */ }
      pickFree();
      notReadable("That file is not a JPEG or PNG picture (a photo or a screenshot works).");
    };
    img.src = objUrl;
  });
}
// What the reader did, in one plain sentence: it was not read, or which fields are from the picture.
function photoSentence(body) {
  var m = body && body.muse;
  if (m && m.message) return String(m.message);
  var u = body && body.understood && body.understood[0];
  if (u) return enText(u.line, "");
  return "We started you from a standard floor: change it to match yours.";
}
function demoPhotoFields() {
  return [
    { path: "layout.n_aisles", label: { en: "Aisles" }, value: 10, needs: "slider",
      bounds: [4, 40], amber: false, question: null, at: null, confirmed: false },
    { path: "layout.bays_per_side", label: { en: "Bays" }, value: 16, needs: "slider",
      bounds: [8, 60], amber: false, question: null, at: null, confirmed: false },
    { path: "preset", label: { en: "Floor" }, value: "A", needs: "yesno", amber: true,
      question: { en: "Is this a small shelving room (floor A)?" }, at: [0.25, 0.3, 0.05], confirmed: false },
    { path: "layout.depot", label: { en: "PACK" }, value: "left", needs: "yesno", amber: true,
      question: { en: "Is PACK on the left?" }, at: [0.7, 0.75, 0.05], confirmed: false }
  ];
}
function renderPhotoResult(wrap, out, res, ctx, isDemo, onRetry) {
  out.innerHTML = "";
  var sample = !!isDemo || !!(res.muse && res.muse.mode === "mock");
  var read = !(res.muse && res.muse.read === false);
  var kept = !!(res.muse && res.muse.base_kept);
  var fields = read ? (res.fields || []) : [];
  var say = document.createElement("p");
  say.className = "door-photo-read door-note";
  say.id = "door-photo-read";
  say.setAttribute("data-read", read ? "yes" : "no");
  say.textContent = (res.muse && res.muse.message) ||
    (read ? "" : kept ? "The picture was not read. We kept your saved floor: change it below to match yours."
      : "The picture was not read. We started you from a standard floor: change it below to match yours.");
  out.appendChild(say);
  // A reading that failed for a passing cause (a timeout, an answer that could not be used) can be tried again.
  if (onRetry && !read && res.muse && res.muse.retry) {
    var again = document.createElement("div");
    again.className = "door-row";
    var ab = document.createElement("button");
    ab.setAttribute("type", "button");
    ab.id = "door-photo-retry";
    ab.textContent = "Read the picture again";
    ab.addEventListener("click", onRetry);
    again.appendChild(ab);
    out.appendChild(again);
  }
  var check = document.createElement("div");
  check.className = "door-floorcheck";
  var left = document.createElement("div");
  left.className = "door-photo-left";
  var img = document.createElement("img");
  img.className = "photo-img";
  img.setAttribute("alt", "Your floor photo");
  img.src = res.photo_url || "";
  left.appendChild(img);
  /* Amber dots sit on the picture where the reader was unsure. */
  var overlay = document.createElement("div");
  overlay.className = "door-overlay";
  fields.forEach(function (f) {
    if (!f.amber || !f.at) return;
    var dot = document.createElement("span");
    dot.className = "door-circle";
    dot.textContent = "!";
    dot.style.left = (f.at[0] * 100) + "%";
    dot.style.top = (f.at[1] * 100) + "%";
    overlay.appendChild(dot);
  });
  left.appendChild(overlay);
  var right = document.createElement("div");
  right.className = "door-edit-host";
  check.appendChild(left);
  check.appendChild(right);
  out.appendChild(check);
  mountEditorIn(right, ctx, { originName: read ? "the photo's values" : kept ? "your saved floor" : "the standard floor",
    fromConfig: res.config || { layout: {} }, heading: true });
  var list = document.createElement("div");
  list.className = "door-fields";
  /* What was read, as plain lines: the drawing and the numbers in the editor are where the owner checks and fixes it,
     and the editor's Use this floor saves it and simulates a day, so nothing here asks "is this right?" again. */
  fields.forEach(function (f) {
    var row = document.createElement("div");
    row.className = "door-field-row" + (f.amber ? " unsure" : "");
    var lab = document.createElement("span");
    var word = (res.muse && res.muse.source_word) || (sample ? "the sample answer" : "your picture");
    if (isDemo) word = "the sample answer";
    /* A position row carries its own words ("50% and 94% along the front wall"); a turn is a whole sentence. */
    if (f.sentence && f.display) lab.textContent = String(f.display);
    else lab.textContent = enText(f.label, f.path) + ": " + (f.display ? f.display : f.value) + " (from " + word + ")";
    row.appendChild(lab);
    list.appendChild(row);
  });
  if (fields.length) {
    out.appendChild(list);
    var next = document.createElement("p");
    next.className = "door-note";
    next.id = "door-photo-next";
    next.textContent = "Check the drawing and the numbers, change anything that is wrong, then press Use this floor: " +
      "it saves your floor and simulates a day on it.";
    out.appendChild(next);
  }
}
/* ---------------- the floor editor as its own door ---------------- */
function mountLayoutDoor(host, ctx) {
  host.innerHTML = "";
  var wrap = document.createElement("div");
  wrap.className = "door-layout";
  host.appendChild(wrap);
  var h = document.createElement("h3");
  h.textContent = "Edit your floor";
  wrap.appendChild(h);
  var eh = document.createElement("div");
  eh.className = "door-edit-host";
  wrap.appendChild(eh);
  mountEditorIn(eh, ctx, { heading: false });
}

/* ---------------- orders (CSV) door ---------------- */
var CSV_TARGETS = [
  { key: "order_id", label: "Order id" },
  { key: "time", label: "Time" },
  { key: "time2", label: "Time of day (if it is in its own column)" },
  { key: "sku", label: "SKU" },
  { key: "qty", label: "Quantity" },
  { key: "description", label: "Description" },
  { key: "ignore", label: "Ignore" }
];
var MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
  "November", "December"];
var STUDIO_DOWN = "We could not reach the studio; is it still running?";
// A reply as {status, ok, body}; a body that is not JSON comes back null.
function readReply(r) {
  return r.json().then(function (b) { return { status: r.status, ok: r.ok, body: b }; },
    function () { return { status: r.status, ok: r.ok, body: null }; });
}
function mountOrders(host, ctx) {
  host.innerHTML = "";
  var wrap = document.createElement("div");
  wrap.className = "door-orders";
  host.appendChild(wrap);
  var h = document.createElement("h3");
  h.textContent = "Order file (CSV)";
  wrap.appendChild(h);
  var sub = document.createElement("p");
  sub.className = "door-note";
  sub.textContent = "CSV up to 25 MB. After you load it we tell you which days are kept for testing.";
  wrap.appendChild(sub);
  if (ctx.fixture) {
    var canned = fixtureDoors();
    if (canned && canned.columns) renderCsvFacts(wrap, canned.columns, canned.load, ctx, true);
  }
  var file = document.createElement("input");
  file.setAttribute("type", "file");
  file.setAttribute("accept", ".csv,text/csv");
  wrap.appendChild(file);
  var out = document.createElement("div");
  out.className = "door-out";
  wrap.appendChild(out);
  var nofile = document.createElement("button");
  nofile.textContent = "No file? Answer five numbers instead";
  nofile.addEventListener("click", function () {
    global.OwnerFlow.openDoor("questions", { group: "orders", focus: "per_day" });
  });
  wrap.appendChild(nofile);
  file.setAttribute("data-qkey", "file");
  // The door is not in the page yet while it is being mounted, so the focus is given once it is.
  if (ctx.focus === "file") {
    var giveFocus = function () { try { if (file.isConnected !== false) file.focus(); } catch (e0) { /* ignore */ } };
    giveFocus();
    [0, 60, 250].forEach(function (ms) {
      setTimeout(function () { if (document.activeElement !== file && (!document.activeElement || document.activeElement === document.body || ms === 0)) giveFocus(); }, ms);
    });
  }
  var upload = null;
  // The file as it was read, kept so a failed upload (or an upload that is gone) can be sent again.
  var buf = null;
  var fname = "";
  function stuck(text, buttons) {
    out.innerHTML = "";
    var p = document.createElement("p");
    p.className = "door-note door-orders-stuck";
    p.setAttribute("role", "status");
    p.textContent = text;
    out.appendChild(p);
    var row = document.createElement("div");
    row.className = "door-row";
    buttons.forEach(function (b) {
      var bt = document.createElement("button");
      bt.setAttribute("type", "button");
      bt.textContent = b[0];
      bt.addEventListener("click", b[1]);
      row.appendChild(bt);
    });
    out.appendChild(row);
  }
  function postUpload() {
    return fetch("/api/v4/orders/upload", { method: "POST",
      headers: { "Content-Type": "text/csv", "X-Filename": fname },
      body: buf }).then(function (r) {
      if (failedRoute(r.status)) throw { unavailable: true };
      return readReply(r);
    });
  }
  function sendUpload() {
    out.textContent = "Uploading.";
    postUpload().then(function (res) {
      if (!res.ok) {
        stuck((res.body && res.body.error) ? String(res.body.error) : "The studio could not read that file.",
          [["Pick another file", function () { file.value = ""; file.click(); }]]);
        return;
      }
      upload = res.body;
      paintMapping(host, wrap, out, upload, ctx, function () {
        return postUpload().then(function (res3) {
          if (!res3.ok) throw new Error("upload");
          upload = res3.body;
          return upload;
        });
      });
    }).catch(function (e) {
      if (e && e.unavailable) { unavailable(host); return; }
      stuck(STUDIO_DOWN, [["Try again", sendUpload]]);
    });
  }
  file.addEventListener("change", function () {
    var f = file.files && file.files[0];
    if (!f) return;
    if (f.size > 25 * 1000 * 1000) { file.value = ""; out.textContent = "That file is over 25 MB."; return; }
    out.textContent = "Uploading.";
    fname = f.name;
    var rd = new FileReader();
    rd.onload = function () {
      buf = rd.result;
      // Picking the same file again must start it again.
      file.value = "";
      sendUpload();
    };
    rd.onerror = function () { file.value = ""; out.textContent = "We could not read that file; pick it again."; };
    rd.readAsArrayBuffer(f);
  });
}
var LOAD_FAILED = "We could not load orders from that file, so check that the columns are matched right and press Load orders again.";
// The file's own guess at the columns, in this door's words (the order-file guesser calls two targets by other names).
function guessMap(g) {
  var m = Object.assign({}, g || {});
  if (m.created_at && !m.time) { m.time = m.created_at; delete m.created_at; }
  if (m.name && !m.description) { m.description = m.name; delete m.name; }
  return m;
}
// What the owner has already told us about the shift, the truck and the working week, sent with every load.
function loadFacts(ctx, weekdays) {
  var out = {};
  var cfg = ctx && ctx.state && ctx.state.config;
  try {
    var s = cfg.shift.start;
    if (typeof s === "string" && parseClock(s)) out.shift_start = s;
  } catch (e1) { /* the studio's default */ }
  try {
    var latest = "";
    cfg.carriers.forEach(function (c) { if (c && typeof c.cutoff === "string" && parseClock(c.cutoff) && c.cutoff > latest) latest = c.cutoff; });
    if (latest) out.day_cutoff = latest;
  } catch (e2) { /* the studio's default */ }
  try {
    var d = Number(cfg.money.days_per_week);
    if (d === 5 || d === 6 || d === 7) out.work_weekdays = [0, 1, 2, 3, 4, 5, 6].slice(0, d);
  } catch (e3) { /* the studio's default */ }
  if (weekdays) out.work_weekdays = weekdays;
  return out;
}
function paintMapping(host, wrap, out, upload, ctx, reupload) {
  out.innerHTML = "";
  var cols = upload.columns || [];
  var headers = cols.map(function (c) { return c.name; });
  var types = cols.map(function (c) { return c.type; });
  function typeOf(name) {
    for (var i = 0; i < cols.length; i++) if (cols[i].name === name) return cols[i].type;
    return "";
  }
  function build(cm, guessed) {
    var box = document.createElement("div");
    box.className = "door-mapping";
    var mh = document.createElement("h4");
    mh.textContent = "Match your columns";
    box.appendChild(mh);
    if (upload.header_note) {
      var hn = document.createElement("p");
      hn.className = "door-note door-header-note";
      hn.textContent = String(upload.header_note);
      box.appendChild(hn);
    }
    if (guessed) {
      var gn = document.createElement("p");
      gn.className = "door-note";
      gn.textContent = "We matched the columns from their names only: check each one.";
      box.appendChild(gn);
    }
    var mapping = {};
    try { mapping = Object.assign({}, (cm && cm.mapping) || guessMap(upload.guess)); } catch (e) { mapping = {}; }
    // A [date, time] pair is two selects; a date column with exactly one unused time column is offered as the pair.
    var timeCur = mapping.time;
    var time2Cur = null;
    var time2Guess = false;
    if (timeCur instanceof Array) { time2Cur = timeCur[1]; timeCur = timeCur[0]; }
    if (!time2Cur && timeCur && typeOf(timeCur) === "date") {
      var taken = [];
      Object.keys(mapping).forEach(function (k) { taken = taken.concat(mapping[k] instanceof Array ? mapping[k] : [mapping[k]]); });
      var spare = cols.filter(function (c) { return c.type === "time" && taken.indexOf(c.name) < 0; });
      if (spare.length === 1) { time2Cur = spare[0].name; time2Guess = true; }
    }
    var selects = {};
    var labs = {};
    CSV_TARGETS.forEach(function (t) {
      if (t.key === "ignore") return;
      var lab = document.createElement("label");
      lab.className = "door-field";
      var span = document.createElement("span");
      span.textContent = t.label + (t.key === "time2" && time2Guess ? " - our guess, check it" : "");
      lab.appendChild(span);
      var sel = document.createElement("select");
      sel.setAttribute("data-col-target", t.key);
      var empty = document.createElement("option");
      empty.value = ""; empty.textContent = "—";
      sel.appendChild(empty);
      headers.forEach(function (hh) {
        var op = document.createElement("option");
        op.value = hh; op.textContent = hh;
        sel.appendChild(op);
      });
      var cur = t.key === "time" ? timeCur : t.key === "time2" ? time2Cur : mapping[t.key];
      if (cur instanceof Array) cur = cur[0];
      if (cur && headers.indexOf(cur) >= 0) sel.value = cur;
      selects[t.key] = sel;
      labs[t.key] = lab;
      lab.appendChild(sel);
      box.appendChild(lab);
    });
    var df = String(upload.date_format || "iso");
    var dlab = document.createElement("label");
    dlab.className = "door-field";
    var dspan = document.createElement("span");
    dspan.textContent = "Date order";
    dlab.appendChild(dspan);
    var dsel = document.createElement("select");
    dsel.className = "door-datefmt";
    [["dmy", "Day first (31/12/2024)"], ["mdy", "Month first (12/31/2024)"], ["iso", "Year first (2024-12-31)"]].forEach(function (o) {
      var op = document.createElement("option");
      op.value = o[0]; op.textContent = o[1];
      dsel.appendChild(op);
    });
    dsel.value = ["dmy", "mdy", "iso"].indexOf(df) >= 0 ? df : "dmy";
    dlab.appendChild(dsel);
    box.appendChild(dlab);
    var loadedOnce = false;
    var weekdays = null;
    var reuploaded = false;
    var load = document.createElement("button");
    load.textContent = "Load orders";
    var loadState = document.createElement("p");
    loadState.className = "door-note door-load-state";
    loadState.setAttribute("role", "status");
    var fixRow = document.createElement("div");
    fixRow.className = "door-row door-load-fixes";
    function fixButton(label, fn) {
      var b = document.createElement("button");
      b.setAttribute("type", "button");
      b.textContent = label;
      b.addEventListener("click", fn);
      fixRow.appendChild(b);
    }
    // Dates that read either way: say so with the file's own example, and let the owner press the right one.
    var ambiguous = null;
    if (df === "ambiguous") {
      var ex = String(upload.date_example || "03/04/2011");
      var parts = /^(\d{1,2})[\/.-](\d{1,2})[\/.-](\d{2,4})$/.exec(ex);
      if (!parts || parseInt(parts[1], 10) > 12 || parseInt(parts[2], 10) > 12) { ex = "03/04/2011"; parts = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(ex); }
      var da = parseInt(parts[1], 10), db = parseInt(parts[2], 10);
      ambiguous = document.createElement("div");
      ambiguous.className = "door-ambiguous";
      var ap = document.createElement("p");
      ap.className = "door-note";
      ap.textContent = "Dates like " + ex + " could be read either way: press the one that matches your file.";
      ambiguous.appendChild(ap);
      var arow = document.createElement("div");
      arow.className = "door-row";
      [["dmy", "Day first: " + ex + " is " + da + " " + MONTH_NAMES[db - 1]],
       ["mdy", "Month first: " + ex + " is " + MONTH_NAMES[da - 1] + " " + db]].forEach(function (o) {
        var b = document.createElement("button");
        b.setAttribute("type", "button");
        b.textContent = o[1];
        b.addEventListener("click", function () {
          dsel.value = o[0];
          if (ambiguous.parentNode) ambiguous.parentNode.removeChild(ambiguous);
          if (loadedOnce) doLoad();
        });
        arow.appendChild(b);
      });
      ambiguous.appendChild(arow);
      box.appendChild(ambiguous);
    }
    function clearNeeds() {
      wrap.querySelectorAll(".door-need").forEach(function (n) { if (n.parentNode) n.parentNode.removeChild(n); });
    }
    // The presses that go on from a refusal, by its cause.
    function showFixes(cause) {
      fixRow.innerHTML = "";
      function order(fmtId, label) {
        if (dsel.value !== fmtId) fixButton(label, function () { dsel.value = fmtId; doLoad(); });
      }
      if (cause === "date" || (cause === "days" && dsel.value !== "iso")) {
        order("mdy", "Read dates month first and load again");
        order("dmy", "Read dates day first and load again");
      }
      if (cause === "time_no_dates") {
        cols.filter(function (c) { return (c.type === "date" || c.type === "datetime") && c.name !== selects.time.value; })
          .forEach(function (c) {
            fixButton("Use column " + c.name + " for Time", function () {
              selects.time.value = c.name;
              if (selects.time2.value === c.name) selects.time2.value = "";
              doLoad();
            });
          });
      }
      if (cause === "qty") {
        fixButton("Load without quantities (1 unit a line)", function () { selects.qty.value = ""; doLoad(); });
      }
      if (cause === "days") {
        fixButton("We also work weekends: count all 7 days", function () { weekdays = [0, 1, 2, 3, 4, 5, 6]; doLoad(); });
      }
      if (cause === "cutoff" || cause === "few" || cause === "empty") {
        fixButton("Answer five numbers instead", function () {
          global.OwnerFlow.openDoor("questions", { group: "orders", focus: "per_day" });
        });
      }
    }
    function doLoad() {
      clearNeeds();
      fixRow.innerHTML = "";
      var m2 = {};
      Object.keys(selects).forEach(function (k) {
        if (selects[k].value) m2[k] = selects[k].value;
      });
      // A column the load cannot do without: say which, beside it, and send nothing.
      var needs = [["order_id", "Choose the column that holds the order number"],
        ["time", "Choose the column that holds the date and time of each order"],
        ["sku", "Choose the column that holds the item code"]];
      for (var i = 0; i < needs.length; i++) {
        if (m2[needs[i][0]]) continue;
        var np = document.createElement("p");
        np.className = "door-note door-need";
        np.setAttribute("role", "alert");
        np.textContent = needs[i][1];
        var lab = labs[needs[i][0]];
        if (lab.parentNode) lab.parentNode.insertBefore(np, lab.nextSibling);
        loadState.textContent = "";
        try { selects[needs[i][0]].focus(); } catch (e4) { /* ignore */ }
        return;
      }
      loadedOnce = true;
      var payload = Object.assign({ upload_id: upload.upload_id, mapping: toLoadMapping(m2),
        date_format: dsel.value, explain: true }, loadFacts(ctx, weekdays));
      loadState.textContent = "Loading orders.";
      fetch("/api/v4/orders/load", { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload) }).then(readReply).then(function (res2) {
        if (res2.status === 404 && !reuploaded && reupload) {
          // The studio no longer has the upload (it restarted): send the file we still hold, then load once more.
          reuploaded = true;
          return reupload().then(function (up) { upload = up; doLoad(); });
        }
        reuploaded = false;
        if (!res2.ok) {
          loadState.textContent = (res2.body && res2.body.error) ? String(res2.body.error) : LOAD_FAILED;
          showFixes(res2.body && res2.body.cause);
          return;
        }
        loadState.textContent = "";
        var stats = res2.body.stats || {};
        renderCsvFacts(wrap, cm, { orders: stats.n_orders, days: stats.open_days }, ctx, false, stats, res2.body.csv_id,
          res2.body.warning);
        // The file has no times of day, but another column holds them: one press uses it.
        if (stats.no_times && !m2.time2) {
          var spare = cols.filter(function (c) {
            return c.type === "time" && c.name !== m2.time && c.name !== m2.order_id && c.name !== m2.sku && c.name !== m2.qty;
          });
          var factsBox = wrap.querySelector(".door-facts");
          if (spare.length && factsBox) {
            var trow = document.createElement("div");
            trow.className = "door-row";
            var tb = document.createElement("button");
            tb.setAttribute("type", "button");
            tb.textContent = "Use column " + spare[0].name + " as the time of day and load again";
            tb.addEventListener("click", function () { selects.time2.value = spare[0].name; doLoad(); });
            trow.appendChild(tb);
            factsBox.appendChild(trow);
          }
        }
        baseConfig(ctx).then(function (cfg) {
          cfg.orders = cfg.orders || {};
          cfg.orders.source = "csv";
          cfg.orders.csv_id = res2.body.csv_id;
          // The file's own units per line, so the stopwatch takes the right handling off a pick.
          var upl = Number(stats.units_per_line);
          if (isFinite(upl) && upl > 0) cfg.orders.units_per_line = Math.min(12, Math.max(1, Math.round(upl * 100) / 100));
          // The file's own orders a day, so a Monday backlog adds to the file's days and not to the sample shop's 68.
          var opd = Number(stats.orders_per_day);
          if (isFinite(opd) && opd > 0) cfg.orders.per_day = Math.min(5000, Math.max(1, Math.round(opd)));
          var update = { config: cfg,
            checklist: [{ item: "orders", status: "done", by: "order file", group: "orders" }] };
          var sw = restopwatch(ctx.state && ctx.state.stopwatch, cfg);
          if (sw) update.stopwatch = sw;
          ctx.update(update);
          if (sw && ctx.note) ctx.note("calibration", ["Your order file changed the shelf time. " + stopwatchLine(sw)]);
        }).catch(function () { /* ignore */ });
      }).catch(function () {
        loadState.textContent = STUDIO_DOWN;
        fixRow.innerHTML = "";
        fixButton("Try again", doLoad);
      });
    }
    load.addEventListener("click", doLoad);
    out.appendChild(box);
    out.appendChild(load);
    out.appendChild(loadState);
    out.appendChild(fixRow);
  }
  var headersBody = JSON.stringify({ headers: headers, types: types });
  fetch("/api/v4/intake/columns", { method: "POST",
    headers: { "Content-Type": "application/json" },
    body: headersBody }).then(function (r) {
    if (failedRoute(r.status)) throw { unavailable: true };
    if (!r.ok) throw { failed: true };
    return r.json();
  }).then(function (cm) {
    build(cm, false);
  }, function (e) {
    if (e && e.unavailable) { unavailable(host); return; }
    // The suggestion is gone but the columns are not: show them from their names, and the owner checks each one.
    build(null, true);
  });
}
/* The config to build on: the owner's own, or the default floor when no door has run yet. */
function baseConfig(ctx) {
  var cur = ctx.state && ctx.state.config;
  if (cur && cur.layout) return Promise.resolve(cur);
  return fetch("/api/v4/intake/answers", { method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ answers: {}, base: null }) }).then(function (r) {
    return r.json();
  }).then(function (b) {
    var cfg = (b && b.config) || cur || {};
    if (cur && cur.orders) cfg.orders = Object.assign({}, cfg.orders || {}, cur.orders);
    return cfg;
  });
}
function toLoadMapping(m) {
  var out = {};
  if (m.order_id) out.order_id = m.order_id;
  if (m.time) out.created_at = m.time2 ? [m.time, m.time2] : m.time;
  if (m.sku) out.sku = m.sku;
  if (m.qty) out.qty = m.qty;
  if (m.description) out.name = m.description;
  return out;
}
// The window the held-out test days really come from, in words (the late pool of the file).
function testDaysFact(stats) {
  var late = Number(stats.n_late), all = Number(stats.open_days);
  if (stats.held_out_kind === "resampled_late" && isFinite(late) && late > 0) {
    return "Test days come from your latest " + (late === 1 ? "day" : late + " days");
  }
  if (stats.held_out_kind === "resampled_same" && isFinite(all) && all > 0) {
    return "The file is short, so test days come from all " + (all === 1 ? "1 day" : all + " days") +
      " of it, the latest included";
  }
  return "Test days come from the later part of your file";
}
function renderCsvFacts(wrap, cm, load, ctx, isDemo, stats, csvId, warning) {
  var box = wrap.querySelector(".door-facts");
  if (box) box.innerHTML = "";
  else { box = document.createElement("div"); box.className = "door-facts"; wrap.appendChild(box); }
  var h = document.createElement("h4");
  h.textContent = "What we found";
  box.appendChild(h);
  var texts = [];
  function fact(t) {
    var p = document.createElement("p");
    p.className = "door-fact";
    p.textContent = t;
    box.appendChild(p);
    texts.push(t);
  }
  if (stats) {
    var med = stats.lines_per_order && stats.lines_per_order.median;
    if (med !== undefined) fact("Median order: " + plural(Math.round(Number(med)), "item", "items"));
    if (stats.orders_per_day) fact("About " + plural(Math.round(Number(stats.orders_per_day)), "order", "orders") + " a day");
    if (stats.open_days) fact(testDaysFact(stats));
    if (stats.n_sku) fact("About " + plural(Math.round(Number(stats.n_sku)), "different item", "different items"));
    if (stats.no_times) {
      var nt = document.createElement("p");
      nt.className = "door-notimes";
      nt.textContent = "check: your file has no order times, so rush hours are assumed";
      box.appendChild(nt);
      texts.push(nt.textContent);
    }
    if (csvId) fact("Loaded file id " + String(csvId).slice(0, 8) + " (csv id set).");
    if (warning) {
      var wp = document.createElement("p");
      wp.className = "door-warning";
      wp.setAttribute("role", "status");
      wp.textContent = String(warning);
      box.appendChild(wp);
      texts.push(String(warning));
    }
    if (ctx && ctx.note) ctx.note("orders", texts);
  } else {
    var n = (load && (load.orders || load.n_orders)) || 1300;
    var d = (load && (load.days || load.open_days)) || 20;
    fact("Median order: 15 items");
    fact("Test days come from the later part of your file (" + n + " orders over " + d + " days)");
    var demo = document.createElement("p");
    demo.className = "door-note";
    demo.textContent = "Fixture demo facts.";
    box.appendChild(demo);
  }
  if (cm && cm.mapping) {
    var mp = document.createElement("p");
    mp.className = "door-note";
    var parts = [];
    ["order_id", "time", "sku", "qty"].forEach(function (k) {
      if (cm.mapping[k]) parts.push(k + " = " + cm.mapping[k]);
    });
    mp.textContent = "Column map: " + parts.join(", ");
    box.appendChild(mp);
  }
}

/* ---------------- words door ---------------- */
function mountWords(host, ctx) {
  host.innerHTML = "";
  var wrap = document.createElement("div");
  wrap.className = "door-words";
  host.appendChild(wrap);
  var h = document.createElement("h3");
  h.textContent = "Tell us in your own words";
  wrap.appendChild(h);
  if (ctx.fixture) {
    var canned = fixtureDoors();
    if (canned) renderWordsUnderstood(wrap, {
      understood: [{ path: "rules.cart", line: { en: "Four small orders ride on one cart." } }],
      clarify: { path: "rules.walk",
        question: { en: "Do pickers walk the aisles in a snake, or in their own order?" },
        options: [{ label: { en: "Snake through the aisles" }, patch: {} }] }
    }, ctx, true);
  }
  var area = document.createElement("textarea");
  area.className = "door-text";
  area.setAttribute("rows", "5");
  area.setAttribute("maxlength", "4000");
  area.setAttribute("aria-label", "Describe your floor in your own words");
  wrap.appendChild(area);
  var photos = document.createElement("input");
  photos.setAttribute("type", "file");
  photos.setAttribute("accept", "image/jpeg,image/png");
  photos.multiple = true;
  wrap.appendChild(photos);
  var send = document.createElement("button");
  send.textContent = "Understand this";
  wrap.appendChild(send);
  var out = document.createElement("div");
  out.className = "door-out";
  wrap.appendChild(out);
  var tries = 0;
  send.addEventListener("click", function () {
    var text = area.value || "";
    if (text.length > 4000) { out.textContent = "Keep it under 4000 characters."; return; }
    var files = photos.files ? Array.prototype.slice.call(photos.files, 0, 2) : [];
    if ((photos.files && photos.files.length > 2)) {
      out.textContent = "At most 2 photos.";
      return;
    }
    out.textContent = "Reading.";
    readFiles(files).then(function (urls) {
      return fetch("/api/v4/intake/words", { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: text, images: urls, base: baseOf(ctx) }) }).then(function (r) {
        if (failedRoute(r.status)) throw { unavailable: true };
        return r.json().then(function (b) { return { status: r.status, ok: r.ok, body: b }; });
      }).then(function (res) {
        if (!res.ok) { out.textContent = "Could not read it: " + ((res.body && res.body.error) || res.status); return; }
        tries += 1;
        renderWordsUnderstood(wrap, res.body, ctx, false, tries, text, urls);
      });
    }).catch(function (e) {
      if (e && e.unavailable) { unavailable(host); return; }
      out.textContent = "Could not read it.";
    });
  });
}
function readFiles(files) {
  var jobs = (files || []).slice(0, 2).map(function (f) {
    return new Promise(function (resolve, reject) {
      var rd = new FileReader();
      rd.onload = function () { resolve(rd.result); };
      rd.onerror = reject;
      rd.readAsDataURL(f);
    });
  });
  return Promise.all(jobs);
}
function renderWordsUnderstood(wrap, res, ctx, isDemo, tries, text, urls) {
  var old = wrap.querySelector(".door-understood");
  if (old) old.innerHTML = "";
  else { old = document.createElement("div"); old.className = "door-understood"; wrap.appendChild(old); }
  var h = document.createElement("h4");
  h.textContent = "Here is what I understood";
  old.appendChild(h);
  var ul = document.createElement("ul");
  (res.understood || []).forEach(function (u) {
    var li = document.createElement("li");
    li.textContent = enText(u.line, u.path);
    ul.appendChild(li);
  });
  if (!(res.understood || []).length) {
    var li0 = document.createElement("li");
    li0.textContent = "Nothing yet; describe carts, aisles or packing.";
    ul.appendChild(li0);
  }
  old.appendChild(ul);
  var row = document.createElement("div");
  row.className = "door-row";
  var yes = document.createElement("button");
  yes.textContent = "Yes, that's right";
  yes.addEventListener("click", function () {
    if (!isDemo) ctx.update(res);
    ctx.close();
    if (!isDemo && ctx.note) {
      var said = (res.understood || []).map(function (u) { return "Understood: " + enText(u.line, u.path); });
      ctx.note("current_way", said.length ? said : ["Saved."]);
    }
  });
  var no = document.createElement("button");
  no.textContent = "Not quite";
  no.addEventListener("click", function () {
    if ((tries || 0) >= 3) {
      var p = document.createElement("p");
      p.className = "door-note";
      p.textContent = "Three tries used; keeping what we have.";
      old.appendChild(p);
      return;
    }
    var box = old.querySelector(".door-retry");
    if (box) return;
    var rb = document.createElement("div");
    rb.className = "door-retry";
    var ta = document.createElement("textarea");
    ta.setAttribute("rows", "3");
    ta.setAttribute("aria-label", "Say it another way");
    rb.appendChild(ta);
    var again = document.createElement("button");
    again.textContent = "Try again";
    again.addEventListener("click", function () {
      var payload = { text: ta.value || text || "", images: urls || [], base: baseOf(ctx) };
      fetch("/api/v4/intake/words", { method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload) }).then(function (r) { return r.json(); }).then(function (b2) {
        renderWordsUnderstood(wrap, b2, ctx, false, (tries || 0) + 1, ta.value, urls);
      }).catch(function () { /* keep what we have */ });
    });
    rb.appendChild(again);
    old.appendChild(rb);
  });
  row.appendChild(yes);
  row.appendChild(no);
  old.appendChild(row);
  if (res.clarify && res.clarify.question) {
    var cl = document.createElement("div");
    cl.className = "door-clarify";
    var q = document.createElement("p");
    q.textContent = enText(res.clarify.question, "Which did you mean?");
    cl.appendChild(q);
    (res.clarify.options || []).slice(0, 2).forEach(function (o) {
      var b = document.createElement("button");
      b.textContent = enText(o.label, "This one");
      b.addEventListener("click", function () {
        if (isDemo) { ctx.close(); return; }
        fetch("/api/v4/intake/words", { method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: text || "", images: urls || [], answer: o.patch, base: baseOf(ctx) }) }).then(function (r) {
          return r.json();
        }).then(function (b2) {
          ctx.update(b2);
          renderWordsUnderstood(wrap, b2, ctx, false, tries, text, urls);
        }).catch(function () { /* keep */ });
      });
      cl.appendChild(b);
    });
    old.appendChild(cl);
  }
}

if (global.OwnerFlow.registerDoor) {
  global.OwnerFlow.registerDoor("layout", { label: "Edit your floor", mount: mountLayoutDoor });
  global.OwnerFlow.registerDoor("photo", { label: "Photo or sketch of your floor", mount: mountPhoto });
  global.OwnerFlow.registerDoor("orders", { label: "Order file (CSV)", mount: mountOrders });
  global.OwnerFlow.registerDoor("words", { label: "Tell us in your own words", mount: mountWords });
}
})(window);

