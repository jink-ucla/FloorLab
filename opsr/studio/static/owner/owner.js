/* Owner flow shell + screens 1-2 (UI1b). Classic IIFE, no dependencies. */
(function (global) {
"use strict";
var STR = { en: {
  s1_note: "About 20-50 minutes, no WMS needed.",
  build: "Simulate my floor",
  recheck: "Check the model again now",
  recheck_changes: "Check the model again with your changes",
  outofdate: "out of date",
  blocked: "Model check first: the model must match your floor before Muse suggests changes.",
  blocked_stale: "Steps 3 to 5 are locked until you build again.",
  stale: "Your answers changed since the last build. Build again to check the model.",
  money_stale: "You changed the wage, the working days or the day mix after the build: money lines use the old numbers until you press Simulate my floor again.",
  ribbon: "FIXTURE DATA - not a simulation",
  unavailable: "Not available in this build",
  watch: "Watch your day",
  skip: "Skip to end of day"
} };
var CHECK_ITEMS = ["Floor", "Orders", "Where items live", "Current way", "Crew and money", "Trucks", "Model check numbers"];
var CHECK_IDS = ["floor", "orders", "items", "current_way", "crew_money", "trucks", "calibration"];
var GATE_WORDS = { checked: "checked", partly_checked: "partly checked", not_checked: "not checked", failed: "closest we could get" };
var GRID_LO = 4;
var DOORS = [
  { id: "questions", label: "Answer questions" },
  { id: "photo", label: "Photo or sketch of your floor" },
  { id: "layout", label: "Edit your floor" },
  { id: "orders", label: "Order file (CSV)" },
  { id: "words", label: "Tell us in your own words" }
];
var TILES = [
  { id: "A", label: "A \u00B7 Small shelving room" },
  { id: "B", label: "B \u00B7 Two-block cart floor" },
  { id: "C", label: "C \u00B7 Pallet-rack DC" },
  { id: "D", label: "D \u00B7 Parts and kitting store" }
];
var STEPS = ["1 Your warehouse", "2 Your floor today", "3 What slows you down", "4 The better way", "5 Your plan"];
var VIEW_TABS = ["Spaghetti diagram", "Follow one worker", "Where the day goes", "Floor map"];
var doors = {};
var screens = {};
var S = {
  inited: false, root: null, screen: 1, storyId: "A",
  bundle: null, gate: "not_checked", edited: false, dayEnded: false,
  state: { config: {}, answers: defaultAnswers(), stopwatch: null, intake: { method: "preset" }, checklist: [], given: {} },
  chosen: null, view: null, way: "current", stage: null,
  own: false, example: false, doorHost: null, messages: {}, buildError: "", buildErrorRaw: "", builtSig: "", builtModelSig: "", builtMoney: "", builtStopwatch: null,
  ruleOrig: {}, building: false, jobNote: "", jobProgress: 0, buildStart: 0, waitTimer: null, jobPartial: null, jobStage: "",
  doorHere: false, doorUndo: null, fixHere: null, asideCap: null, asideFinish: null, pickMsg: "",
  builtFloorSig: "", builtFloorNoOrders: "",
  confirm: false, confirmFocus: 0, floorSig: "", editorTried: false, pickedGoal: "",
  doorFocus: null, doorNote: "", rechecking: false, wantScreen: 0, focusReq: null, simFailed: false
};
// The model-check answers exactly as prepare_story accepts them; unknown numbers carry value null.
function unknownNum() { return { value: null, kind: "unknown" }; }
function defaultAnswers() {
  return { period: "march", capacity: { metric: "orders_per_day", value: null, kind: "unknown" },
    misses_per_week: unknownNum(), overtime_h_per_week: unknownNum(), finish_time: unknownNum() };
}
function cleanValue(v) {
  if (v === undefined || v === null) return null;
  if (typeof v === "string") {
    var t = v.trim();
    if (!t) return null;
    if (/^-?\d+(\.\d+)?$/.test(t)) return parseFloat(t);
    return t;
  }
  if (typeof v === "number" && !isFinite(v)) return null;
  return v;
}
function cleanNode(node, extra) {
  var out = extra || {};
  var v = cleanValue(node && typeof node === "object" ? node.value : null);
  var kind = node && typeof node === "object" ? node.kind : "unknown";
  out.value = v;
  out.kind = (v !== null && (kind === "exact" || kind === "rough")) ? kind : "unknown";
  if (v === null) out.kind = "unknown";
  return out;
}
function normAnswers(a) {
  if (!a || typeof a !== "object") return null;
  var period = String(a.period || "march");
  var cap = a.capacity && typeof a.capacity === "object" ? a.capacity : {};
  return { period: period,
    capacity: cleanNode(cap, { metric: cap.metric || "orders_per_day" }),
    misses_per_week: cleanNode(a.misses_per_week),
    overtime_h_per_week: cleanNode(a.overtime_h_per_week),
    finish_time: cleanNode(a.finish_time) };
}
function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function numText(b, key) {
  try {
    var n = b.numbers[key];
    if (n && n.text) return n.text;
    if (n && n.value !== undefined && n.value !== null) return String(n.value);
  } catch (e) { /* ignore */ }
  return "n/a";
}
function parseHash() {
  var h = location.hash || "#owner";
  var q = {};
  var qi = h.indexOf("?");
  var base = qi >= 0 ? h.slice(1, qi) : h.slice(1);
  if (qi >= 0) {
    try {
      new URLSearchParams(h.slice(qi + 1)).forEach(function (v, k) { q[k] = v; });
    } catch (e) { /* ignore */ }
  }
  return { base: base, q: q };
}
function isFixture() { return S.storyId === "fixture" || S.storyId === "fixture_live"; }
function gateOk() {
  return ((S.gate === "checked" || S.gate === "partly_checked") || acceptUnchecked()) && !needBuild() && !builtStale();
}
// The model check never stops the owner: on a model that did not pass the day shows the closest result, Ask may be used, and
// the results say they were not checked. A model that is out of date is simulated first.
function acceptUnchecked() {
  if (!isOwnBundle() || needBuild() || builtStale()) return false;
  return S.gate === "not_checked" || S.gate === "failed";
}
// The built bundle is stale when the build inputs now differ from the ones it was built from.
function builtStale() {
  return isOwnBundle() && !!S.builtModelSig && S.builtModelSig !== modelSig();
}
async function loadBundle(id) {
  var url = null;
  if (id === "fixture") url = "/owner/fixture_story.json";
  else if (id === "fixture_live") url = "/owner/fixture_live.json";
  else url = "/api/v4/stories/" + encodeURIComponent(id);
  var r = await fetch(url);
  if (!r.ok) throw new Error("story not built: " + r.status);
  var b = await r.json();
  S.bundle = b;
  S.storyId = id;
  try {
    if (b.calibration && b.calibration.gate) S.gate = b.calibration.gate;
    else if (b.calibration_result && b.calibration_result.level) S.gate = b.calibration_result.level;
  } catch (e) { /* ignore */ }
  seedFromBundle(b);
  S.edited = false;
  return b;
}
// A page opened by link or reloaded has no owner state. The owner's own story carries what it was built from, so the
// doors, the fixes and Ask work on the owner's floor and numbers instead of a standard floor.
function seedFromBundle(b) {
  if (!b || !/^own-/.test(String(S.storyId || "")) || !b.config || typeof b.config !== "object") return;
  if (S.state.config && Object.keys(S.state.config).length) return;
  S.state.config = copyJson(b.config) || {};
  try { if (b.intake && Array.isArray(b.intake.checklist)) mergeChecklist(b.intake.checklist, b.intake.method); } catch (e) { /* ignore */ }
  var cr = b.calibration_result || {};
  var ans = defaultAnswers();
  if (cr.period) ans.period = String(cr.period);
  if (!S.state.given || typeof S.state.given !== "object") S.state.given = {};
  (Array.isArray(cr.numbers) ? cr.numbers : []).forEach(function (n) {
    if (!n || n.owner === null || n.owner === undefined || !ans[n.id]) return;
    var node = { value: n.owner, kind: n.kind === "exact" ? "exact" : "rough" };
    if (n.id === "capacity") { node.metric = n.metric || "orders_per_day"; S.state.given.capacity_value = n.owner; }
    if (n.id === "finish_time") S.state.given.finish_time = n.owner;
    ans[n.id] = node;
  });
  S.state.answers = ans;
  var kb = cr.knob;
  if (kb && kb.source === "stopwatch" && kb.shelf_s_per_line) S.state.stopwatch = { shelf_s_per_line: kb.shelf_s_per_line };
  S.floorSig = floorSig();
  var snap = snapshot();
  S.builtSig = snap.sig; S.builtModelSig = snap.msig; S.builtMoney = snap.money; S.builtStopwatch = snap.stopwatch;
  S.builtFloorSig = snap.floor; S.builtFloorNoOrders = snap.floorNo;
}
function status() {
  return { ready: !!S.bundle, story_id: S.storyId, screen: S.screen,
    gate: S.gate, day_ended: S.dayEnded, edited: S.edited };
}
function state() { return S.state; }
function bundle() { return S.bundle; }
// The latest door result sets each item's status. A source label ("order file", "template", ...) stays
// with the door that set it, a specific source (order file) is never hidden by the generic "template" label,
// and only that door can take a done item back to to do.
function mergeChecklist(list, method) {
  var by = {};
  (S.state.checklist || []).forEach(function (c) { if (c && c.item) by[c.item] = c; });
  (list || []).forEach(function (c) {
    if (!c || !c.item) return;
    var old = by[c.item];
    if (old && old.status === "done") {
      if (c.status === "done") {
        // The questions door only gives the generic "template" label; it never hides a more specific source.
        var keep = old.by && old.by !== "template" && (!c.by || c.by === "template");
        by[c.item] = Object.assign({}, c, { by: keep ? old.by : (c.by || old.by) }); return;
      }
      if (!method || old.by !== method) return;
    }
    by[c.item] = c;
  });
  S.state.checklist = Object.keys(by).map(function (k) { return by[k]; });
}
// The ticks on screen 2 follow the config: a rule the owner changed lost its flag in the config.
function syncConfirmed() {
  var cfg = S.state.config;
  if (!S.bundle || !isOwnBundle() || !cfg || !cfg.rules) return;
  try {
    ((S.bundle.current_way && S.bundle.current_way.lines) || []).forEach(function (ln) {
      var rule = cfg.rules[ln.id];
      if (rule && typeof rule === "object") ln.confirmed = !!rule.confirmed;
    });
    if (S.bundle.config && S.bundle.config.rules) {
      Object.keys(S.bundle.config.rules).forEach(function (k) {
        var mine = cfg.rules[k];
        var theirs = S.bundle.config.rules[k];
        if (mine && typeof mine === "object" && theirs && typeof theirs === "object") theirs.confirmed = !!mine.confirmed;
      });
    }
  } catch (e) { /* ignore */ }
}
function update(res) {
  if (!res) return;
  var wasFloor = ownDone("floor");
  S.own = true;
  S.example = false;
  S.buildError = "";
  S.buildErrorRaw = "";
  var ex = (res.extras && typeof res.extras === "object") ? res.extras : {};
  if (res.config) { S.state.config = res.config; S.ruleOrig = {}; }
  var ans = null;
  if (ex.calibration && typeof ex.calibration === "object") ans = normAnswers(ex.calibration);
  else if (res.answers && typeof res.answers === "object" && res.answers.capacity) ans = normAnswers(res.answers);
  if (ans) S.state.answers = ans;
  // The questions door says when the owner took a number back (blanked it): forget the old one.
  else if (res.reset_calibration) S.state.answers = defaultAnswers();
  var sw = (res.stopwatch && typeof res.stopwatch === "object") ? res.stopwatch :
    ((ex.stopwatch && typeof ex.stopwatch === "object") ? ex.stopwatch : null);
  if (sw) S.state.stopwatch = sw;
  else if (res.reset_stopwatch) S.state.stopwatch = null;
  // What the owner typed into the questions door, so reopening it shows it.
  if (res.given && typeof res.given === "object") S.state.given = res.given;
  if (res.intake && typeof res.intake === "object") S.state.intake = res.intake;
  if (res.checklist) mergeChecklist(res.checklist, res.method);
  syncConfirmed();
  // A door with no drawing of its own saved a new or changed floor: say so and offer the day ("Your floor is saved").
  // Answers sent again unchanged (a stopwatch save repeats them) are not a new floor.
  // The photo door holds the card until the owner has checked the reading and pressed That's my floor.
  var sig = floorSig();
  var nowFloor = ownDone("floor");
  var changed = sig !== S.floorSig;
  S.floorSig = sig;
  // Another door (the editor, a photo, typed words) changed the floor: the questions door forgets the floor answers it
  // kept, so a later save there (a stopwatch time, say) never sends the old floor back. Reopened, it shows this floor.
  if (changed && res.config && !res.given && S.state.given && typeof S.state.given === "object") {
    ["family", "n_aisles", "bays_per_side", "n_blocks", "door_wall", "pack_position"].forEach(function (k) {
      delete S.state.given[k];
    });
  }
  if (res.simulate_now && nowFloor) {
    S.confirm = false;
    simulate({ early: true });
    return;
  }
  if (!nowFloor) S.confirm = false;
  else if (!res.hold_confirm && (!wasFloor || changed)) {
    S.confirm = true; S.confirmFocus = Date.now() + 2000;
  }
  // A save that leaves the door open and shows no confirm card keeps the keyboard focus in the door.
  if (S.doorHost && !S.confirm) S.doorFocus = { key: null, until: Date.now() + 2000 };
  render();
}
function floorSig() {
  try { return stableJson((S.state.config || {}).layout || {}); } catch (e) { return ""; }
}
// The owner pressed That's my floor on the photo door: the same card as any other door.
function confirmFloor() {
  if (!ownDone("floor")) return;
  S.confirm = true;
  S.confirmFocus = Date.now() + 2000;
  S.floorSig = floorSig();
  if (S.screen !== 1) go(1); else render();
}
// A door keeps its result under its checklist row, whatever happens to the door itself.
function note(item, lines) {
  if (!item) return;
  if (typeof lines === "string") lines = [lines];
  S.messages[item] = (lines || []).map(String).filter(function (t) { return t; });
  if (S.doorHost && !S.confirm) S.doorFocus = { key: null, until: Date.now() + 2000 };
  render();
}
function isOwnBundle() { return !!(S.bundle && /^own-/.test(String(S.storyId || ""))); }
function isGalleryBundle() { return !!S.bundle && !isFixture() && !isOwnBundle(); }
// After the owner used a door, a gallery story is never shown as the owner's floor.
function needBuild() { return S.own && !S.example && isGalleryBundle(); }
function registerDoor(id, spec) { doors[id] = spec; }
var STANDARD_FLOOR_NOTE = "Here is a standard floor: change it to match yours, then press Use this floor (it saves and simulates a day).";
function doorNoteEl() {
  var p = document.createElement("p");
  p.className = "muted";
  p.id = "owner-door-note";
  p.textContent = S.doorNote;
  return p;
}
// The key is a question key (data-qkey) or "file" for the order file input; without a match the door's heading takes the focus.
function focusDoor(host) {
  try {
    var key = S.doorFocus && S.doorFocus.key;
    var t = null;
    if (key) {
      t = host.querySelector('[data-qkey="' + key + '"]');
      if (!t && key === "file") t = host.querySelector('input[type="file"]');
    }
    if (!t) {
      t = host.querySelector("h3") || host;
      t.setAttribute("tabindex", "-1");
    }
    t.focus();
  } catch (e) { /* ignore */ }
}
function openDoor(id, opts) {
  opts = opts || {};
  var d = doors[id];
  var host = document.createElement("div");
  host.className = "owner-card";
  if (!d) {
    host.textContent = STR.en.unavailable;
  } else {
    var ctx = { state: S.state, update: update, note: note, confirmFloor: confirmFloor,
      close: function () { S.doorHost = null; S.doorNote = ""; S.doorId = null; S.doorHere = false; render(); },
      fixture: isFixture(),
      group: opts.group || null, focus: opts.focus || null, after: opts.after || null,
      isStale: function () { return builtStale(); } };
    try { d.mount(host, ctx); } catch (e) { host.textContent = STR.en.unavailable; }
  }
  S.doorHost = host;
  S.doorId = id;
  S.doorNote = opts.note || "";
  S.doorFocus = { key: opts.focus || null, until: Date.now() + 2000 };
  var slot = S.root ? S.root.querySelector("#owner-door-host") : null;
  if (slot) {
    slot.innerHTML = "";
    if (S.doorNote) slot.appendChild(doorNoteEl());
    slot.appendChild(host);
    try { (S.doorNote ? slot : host).scrollIntoView({ block: "start" }); } catch (e) { /* ignore */ }
    focusDoor(host);
  }
  return host;
}
function registerScreen(n, spec) { screens[n] = spec; }
function chosen() { return S.chosen; }
// The job's own stage names, in words the owner knows.
var JOB_STAGES = { "checking": "the model check is running",
  "calibrated": "the model check is done and a typical day is being picked",
  "show day": "a typical day is picked", "improving": "Meta Muse's ideas are being tested",
  "improved": "the ideas are tested", "views": "the pictures are being drawn" };
var JOB_LOST = "We lost contact with the studio while it was working, so check that it is still running and try again.";
var JOB_UNKNOWN = "The studio no longer has this job, which usually means it was restarted, so try again.";
var JOB_FAILED = "The job stopped with an error, so try again.";
var JOB_GENERAL = "The studio could not finish this job, so try again; if it keeps happening, check your answers on step 1.";
// One plain sentence for whatever the server (or the network) said; the raw text stays in err.raw.
function plainJobError(raw) {
  var t = String(raw || "").trim();
  if (t === JOB_LOST || t === JOB_UNKNOWN || t === JOB_FAILED) return t;
  if (/confirm each line of your current way|gate closed/i.test(t)) {
    return "Confirm each line of your current way on step 2 first, then ask again.";
  }
  var nb = /not enough bins: need (\d+), have (\d+)/i.exec(t);
  if (nb) {
    return "Your floor has room for " + Number(nb[2]).toLocaleString("en-US") + " products, but your orders use " +
      Number(nb[1]).toLocaleString("en-US") + ". Pick a fix below and we simulate the day again.";
  }
  if (/no show day could be simulated/i.test(t)) {
    return "We could not run a normal day on your floor, so check the stopwatch time, the crew, the shift hours and the truck times on step 1.";
  }
  if (/answers\.period/i.test(t)) {
    return "The kind of day for the model check is missing, so open the model-check numbers on step 1 and save them again.";
  }
  if (/answers\.|stopwatch/i.test(t)) {
    return "Your model-check numbers or your stopwatch time could not be read, so check them on step 1 and save again.";
  }
  if (/^config|config:|schema:/i.test(t)) {
    return "A number in your floor setup is out of range, so check the aisles, the crew, the shift hours and the truck times on step 1.";
  }
  if (/^(goal|levers):/i.test(t)) return "That goal could not be used, so pick the goal again and ask again.";
  if (/job timeout|job lost/i.test(t)) return "The job took too long or was lost, so try again.";
  if (/story not built/i.test(t)) return "Your floor was built but could not be opened, so try again.";
  if (/not built yet/i.test(t)) return "This part of the studio is not in this build, so use a build that includes it.";
  if (/status \d+|failed to fetch|networkerror|load failed|body too large|body must be json/i.test(t)) {
    return "We could not reach the studio, so check that it is still running and try again.";
  }
  return JOB_GENERAL;
}
function jobError(raw) {
  var e = new Error(plainJobError(raw));
  e.raw = String(raw === undefined || raw === null ? "" : raw);
  return e;
}
var JOB_POLL_MS = 500;
var JOB_MAX_FAILS = 6;
function jobStageText(j) {
  var pct = (typeof j.progress === "number" && isFinite(j.progress)) ? Math.round(j.progress * 100) : null;
  var what = JOB_STAGES[String(j.stage || "")] || "";
  var t = "Still working";
  if (what) t += ": " + what;
  if (pct !== null && pct > 0 && pct < 100) t += " (" + pct + "%)";
  return t + ".";
}
// Polls while the server says the job runs, however long that takes (a live Ask can take 10 minutes or more).
// It ends on done, an error, a job the server does not know, or several failed polls in a row.
async function startJob(args, opts) {
  opts = opts || {};
  args = Object.assign({}, args || {});
  args.answers = normAnswers(args.answers) || defaultAnswers();
  if ((!args.config || !Object.keys(args.config).length) && S.bundle && S.bundle.config) args.config = S.bundle.config;
  var r;
  try {
    r = await fetch("/api/v4/jobs/story", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(args || {}) });
  } catch (e0) {
    throw jobError(e0 && e0.message ? e0.message : "failed to fetch");
  }
  if (!r.ok) {
    var t = "";
    try {
      var eb = await r.json();
      t = eb.message || eb.error || ("status " + r.status);
    } catch (e) { t = "status " + r.status; }
    throw jobError(t);
  }
  var id = (await r.json()).job;
  var fails = 0;
  for (;;) {
    await new Promise(function (res) { setTimeout(res, JOB_POLL_MS); });
    var g = null, j = null;
    try {
      g = await fetch("/api/v4/jobs/" + encodeURIComponent(id));
      if (g.status === 404) throw jobError(JOB_UNKNOWN);
      if (g.ok) j = await g.json();
    } catch (e) {
      if (e && e.message === JOB_UNKNOWN) throw e;
      j = null;
    }
    if (!j || typeof j !== "object") {
      fails += 1;
      if (fails >= JOB_MAX_FAILS) throw jobError(JOB_LOST);
      continue;
    }
    fails = 0;
    if (j.status === "done") {
      var res = j.result;
      // A job run with newer money settings prices the money lines at them, so the old-numbers banner is over.
      try {
        if (isOwnBundle() && args.config && S.builtModelSig === modelSig()) S.builtMoney = stableJson(args.config.money || {});
      } catch (eM) { /* ignore */ }
      if (res && res.story_id && !res.schema) {
        try { return await loadBundle(res.story_id); } catch (e3) { throw jobError(e3 && e3.message ? e3.message : "story not built"); }
      }
      return res;
    }
    if (j.status === "error") throw jobError(String(j.error || JOB_FAILED));
    if (j.status !== "running") throw jobError(JOB_UNKNOWN);
    var stageSink = opts.onStage;
    if (typeof stageSink !== "function") {
      // No caller sink (the Ask on screen 3): show the stage in the Ask note so a long wait is not silent.
      stageSink = function (txt) {
        var note = document.getElementById("ask-note");
        if (note) note.textContent = txt;
      };
    }
    try { stageSink(jobStageText(j), j); } catch (e2) { /* ignore */ }
  }
}
function stepperHtml() {
  var h = '<div class="owner-stepper" role="navigation" aria-label="Owner steps">';
  for (var i = 0; i < 5; i++) {
    var n = i + 1;
    var dis = (n >= 3 && !gateOk()) ? ' aria-disabled="true"' : ' aria-disabled="false"';
    var cls = "owner-step" + (S.screen === n ? " active" : "");
    h += '<button class="' + cls + '" data-screen="' + n + '"' + dis + ">" + esc(STEPS[i]) + "</button>";
  }
  return h + "</div>";
}
function disclosureHtml() {
  var b = S.bundle;
  // Before the owner's own floor is built, nothing of a gallery story (Sam) is shown as theirs.
  if (needBuild()) return "";
  if (isGalleryBundle() && !needBuild()) {
    var ex = '<div class="owner-example" id="owner-example-label">Example floor ' + esc(S.storyId) +
      " from the gallery. It is not your warehouse.</div>";
    if (b && b.disclosure && b.disclosure.en) {
      return ex + '<div class="owner-disclosure">' + esc(b.disclosure.en) + "</div>";
    }
    return ex;
  }
  if (b && b.disclosure && b.disclosure.en) {
    return '<div class="owner-disclosure">' + esc(b.disclosure.en) + "</div>";
  }
  if (isFixture()) return '<div class="owner-disclosure">Demo bundle with made-up numbers.</div>';
  return "";
}
function ribbonHtml() {
  if (isFixture()) return '<div class="owner-ribbon">' + esc(STR.en.ribbon) + "</div>";
  return "";
}
function checklistState() {
  var have = {};
  var exampleMode = S.example && isGalleryBundle();
  function take(list, latest) {
    (list || []).forEach(function (c) {
      if (!c || !c.item) return;
      if (!latest && have[c.item] && have[c.item].status === "done" && c.status !== "done") return;
      have[c.item] = c;
    });
  }
  try {
    if (S.bundle && (exampleMode || isFixture() || isOwnBundle())) {
      take(S.bundle.intake && S.bundle.intake.checklist ? S.bundle.intake.checklist : []);
    }
  } catch (e) { /* ignore */ }
  // What the doors said last wins over the checklist stored in the built bundle.
  if (!exampleMode) take(S.state.checklist, true);
  if (exampleMode) derivedChecklist(have);
  return have;
}
function ownDone(item) {
  var d = false;
  (S.state.checklist || []).forEach(function (c) { if (c && c.item === item && c.status === "done") d = true; });
  return d;
}
function configSig(cfg) {
  var c = JSON.parse(JSON.stringify(cfg || {}));
  try {
    Object.keys(c.rules || {}).forEach(function (k) { if (c.rules[k] && typeof c.rules[k] === "object") delete c.rules[k].confirmed; });
  } catch (e) { /* ignore */ }
  return c;
}
function buildArgs() {
  return { config: S.state.config, answers: normAnswers(S.state.answers) || defaultAnswers(),
    stopwatch: S.state.stopwatch, intake: S.state.intake, improve: false };
}
function buildSig() {
  try {
    var a = buildArgs();
    return stableJson([configSig(a.config), a.answers, a.stopwatch]);
  } catch (e) { return ""; }
}
// What the build depends on: the floor inputs floor_config.model_hash covers (no title, preset, money, day,
// and no rule "from" or "confirmed"), the model-check answers and the stopwatch.
function modelConfig(cfg) {
  var c = JSON.parse(JSON.stringify(cfg || {}));
  ["title", "preset", "money", "day"].forEach(function (k) { delete c[k]; });
  try {
    Object.keys(c.rules || {}).forEach(function (k) {
      if (c.rules[k] && typeof c.rules[k] === "object") { delete c.rules[k].from; delete c.rules[k].confirmed; }
    });
  } catch (e) { /* ignore */ }
  return c;
}
function modelSig() {
  try {
    var a = buildArgs();
    return stableJson([modelConfig(a.config), a.answers, a.stopwatch]);
  } catch (e) { return ""; }
}
function stableJson(v) {
  if (Array.isArray(v)) return "[" + v.map(stableJson).join(",") + "]";
  if (v && typeof v === "object") {
    return "{" + Object.keys(v).sort().map(function (k) { return JSON.stringify(k) + ":" + stableJson(v[k]); }).join(",") + "}";
  }
  return JSON.stringify(v === undefined ? null : v);
}
// The money settings (wage, days a week, weeks a year, day mix): they price the result, the model never reads them.
function moneySig() {
  try { return stableJson((S.state.config || {}).money || {}); } catch (e) { return ""; }
}
function copyJson(v) {
  try { return v === undefined ? null : JSON.parse(JSON.stringify(v)); } catch (e) { return null; }
}
// Only money settings changed since the build: the model is still right, the money lines are not.
function moneyOnlyStale() {
  return isOwnBundle() && !!S.builtSig && !!S.builtModelSig && S.builtModelSig === modelSig() &&
    S.builtSig !== buildSig() && S.builtMoney !== moneySig();
}
// What the build is made from, taken before the job starts so a change made during the wait still counts.
function snapshot() {
  return { sig: buildSig(), msig: modelSig(), money: moneySig(), stopwatch: copyJson(S.state.stopwatch),
    floor: floorModelSig(true), floorNo: floorModelSig(false) };
}
// The floor as the model reads it, with and without its orders: what the last check was run on. The owner's own numbers
// are left out (modelSig holds them), so a change of number alone does not make the ranges of the last check untrue.
function floorModelSig(withOrders) {
  try {
    var c = modelConfig(S.state.config);
    if (!withOrders) delete c.orders;
    return stableJson(c);
  } catch (e) { return ""; }
}
function floorSame(withOrders) {
  if (!isOwnBundle() || needBuild()) return false;
  var built = withOrders ? S.builtFloorSig : S.builtFloorNoOrders;
  return !!built && built === floorModelSig(withOrders);
}
function adoptBuild(res, snap) {
  snap = snap || snapshot();
  S.bundle = res;
  S.example = false;
  S.edited = false;
  S.ruleOrig = {};
  S.builtSig = snap.sig;
  S.builtModelSig = snap.msig;
  S.builtMoney = snap.money;
  S.builtStopwatch = snap.stopwatch;
  S.builtFloorSig = snap.floor;
  S.builtFloorNoOrders = snap.floorNo;
  try { S.gate = res.calibration.gate; } catch (e) { /* ignore */ }
}
// A current-way rule the owner picked on screen 2: written to the config as the doors write it.
function setRule(id, method) {
  var cfg = S.state.config;
  if (!isOwnBundle() || !cfg || typeof cfg !== "object") return false;
  if (!cfg.rules || typeof cfg.rules !== "object") cfg.rules = {};
  var cur = cfg.rules[id];
  if (!S.ruleOrig[id] && cur && typeof cur === "object") S.ruleOrig[id] = copyJson(cur);
  var orig = S.ruleOrig[id];
  if (orig && orig.method === method) cfg.rules[id] = copyJson(orig);
  else cfg.rules[id] = { method: method, params: {}, from: "owner", confirmed: false };
  try {
    ((S.bundle.current_way && S.bundle.current_way.lines) || []).forEach(function (ln) {
      if (ln.id === id) { ln.value = method; ln.confirmed = !!cfg.rules[id].confirmed; }
    });
  } catch (e) { /* ignore */ }
  render();
  return true;
}
// Example (gallery) stories fill the items intake.checklist lacks from the bundle itself.
function derivedChecklist(have) {
  var b = S.bundle;
  if (!b || isFixture() || !/^[A-Z]$/.test(S.storyId)) return;
  var lines = (b.current_way && b.current_way.lines) || [];
  var cfg = b.config || {};
  var lvl = b.calibration_result && b.calibration_result.level;
  var storage = lines.filter(function (l) { return l && l.id === "storage"; })[0];
  var rules = {
    floor: !!cfg.layout,
    orders: !!(b.runs && b.runs.current),
    items: !!(storage && storage.confirmed),
    current_way: lines.length > 0 && lines.every(function (l) { return l && l.confirmed; }),
    crew_money: !!(cfg.people && (Array.isArray(cfg.people) ? cfg.people.length : Object.keys(cfg.people).length) &&
      b.site && b.site.wage_per_h),
    trucks: !!(cfg.carriers && (Array.isArray(cfg.carriers) ? cfg.carriers.length : Object.keys(cfg.carriers).length)),
    calibration: lvl === "checked" || lvl === "partly_checked"
  };
  Object.keys(rules).forEach(function (k) {
    if (have[k]) return;
    if (rules[k]) have[k] = { item: k, status: "done", by: "from the story" };
    else if (k === "calibration" && lvl === "failed") have[k] = { item: k, status: "check", by: "from the story" };
  });
}
function setBuildError(text, raw) {
  S.buildError = text || "";
  S.buildErrorRaw = text ? (raw || "") : "";
  // The fixes for a floor that is too small come from the editor, so it loads as soon as that error is set.
  if (S.buildErrorRaw && /not enough bins/i.test(S.buildErrorRaw) && !global.LayoutEditor) {
    loadEditor(function (ed) { if (ed) render(); });
  }
}
// A failed build in one plain sentence; the raw server text is kept in a data attribute, never printed on screen.
function plainBuildError(raw) {
  var t = String(raw || "").trim();
  return { text: plainJobError(t), raw: (t === plainJobError(t) ? "" : t) };
}
// layout_editor.js loads the first time a drawing needs it, the way doors.js does.
var editorWaiting = null;
function loadEditor(cb) {
  if (global.LayoutEditor) { cb(global.LayoutEditor); return; }
  if (editorWaiting) { editorWaiting.push(cb); return; }
  editorWaiting = [cb];
  function finish(ed) {
    var list = editorWaiting || [];
    editorWaiting = null;
    list.forEach(function (fn) { try { fn(ed); } catch (e) { /* ignore */ } });
  }
  try {
    var sc = document.createElement("script");
    sc.src = "/owner/layout_editor.js";
    sc.onload = function () { finish(global.LayoutEditor || null); };
    sc.onerror = function () { finish(null); };
    document.head.appendChild(sc);
  } catch (e) { finish(null); }
}
// The top-down drawing and the one-sentence summary of the floor in the config; empty parts while the editor loads.
function floorDrawing() {
  var out = { svg: "", summary: "", loading: false };
  var ed = global.LayoutEditor;
  if (!ed) {
    out.loading = true;
    if (!S.editorTried) {
      S.editorTried = true;
      loadEditor(function (e2) { if (e2) render(); });
    }
    return out;
  }
  try {
    var cfg = S.state.config || {};
    var vals = ed.valuesFromConfig(cfg);
    var dims = ed.dimsOf(cfg.layout);
    out.svg = ed.previewSvg(vals, { dims: dims, still: true });
    out.summary = ed.summary(vals, dims);
  } catch (e) { /* ignore */ }
  return out;
}
// The orders a standard day holds (the config's own generated days).
function standardOrders() {
  try {
    var o = S.state.config.orders || {};
    // Real days from the standard set have their own size, so the config's count is not said for them.
    if (o.source === "uci_sam") return null;
    var n = Number(o.per_day);
    return isFinite(n) && n > 0 ? Math.round(n) : null;
  } catch (e) { return null; }
}
function standardDayText() {
  var n = standardOrders();
  return n === null ? "a standard day of a sample shop's real orders" : "a standard day of about " + n + " orders";
}
function standardLine() {
  return ownDone("orders") ? "" : "No order file yet: we will use " + standardDayText() + ".";
}
function assumptionRows() {
  var cfg = S.state.config || {};
  var rows = [];
  var crew = ownDone("crew_money") ? "yours" : "standard";
  var n = standardOrders();
  if (ownDone("orders") && hasOrderFile()) rows.push(["Orders a day: " + (n === null ? "" : n + " orders, ") + "from your order file", "yours"]);
  else if (ownDone("orders") && n !== null) {
    rows.push(["Orders a day: your usual day of " + n + " orders. Load your order file for your real days.", "yours", "load-orders"]);
  } else rows.push(["Orders a day: " + standardDayText() + ". Load your order file for your real days.", "standard", "load-orders"]);
  var upl = Number(S.state.given && S.state.given.units_per_line);
  if (isFinite(upl) && upl >= 1 && !hasOrderFile()) rows.push(["Items in a usual pick: " + fmtSec(upl), "yours"]);
  var pickers = 0, packers = 0;
  // A usual day: people tied to a special day (a November temp) are not counted.
  (Array.isArray(cfg.people) ? cfg.people : []).forEach(function (p) {
    if (p && p.only_on) return;
    if (p && p.role === "picker") pickers += 1;
    else if (p && p.role === "packer") packers += 1;
  });
  rows.push(["Crew: " + pickers + (pickers === 1 ? " picker" : " pickers") + " and " + packers +
    (packers === 1 ? " packer" : " packers"), crew, "assume-change", "crew"]);
  var sh = cfg.shift || {};
  rows.push(["Shift hours: " + (sh.start || "?") + " to " + (sh.end || "?"), crew, "assume-change", "shift"]);
  var tr = (Array.isArray(cfg.carriers) ? cfg.carriers : []).map(function (c) {
    return (c && c.name ? c.name : "Truck") + (c && c.pickup ? " leaves at " + c.pickup : "");
  });
  rows.push(["Truck times: " + (tr.length ? tr.join(", ") : "none given"), ownDone("trucks") ? "yours" : "standard",
    "assume-change", "trucks"]);
  return rows;
}
function confirmCardHtml() {
  var d = floorDrawing();
  var h = '<div class="owner-card owner-confirm" id="owner-confirm-card" tabindex="-1" role="group" aria-labelledby="owner-confirm-h">' +
    '<h3 id="owner-confirm-h">Your floor is saved</h3>';
  h += '<div id="owner-confirm-draw">' + (d.svg || '<p class="muted">' + (d.loading ? "Drawing your floor." : "The drawing could not be loaded.") + "</p>") + "</div>";
  h += '<p id="owner-confirm-summary" role="status">' + esc(d.summary) + "</p>";
  h += "<h4>What we will assume</h4><ul id=\"owner-confirm-assume\">";
  assumptionRows().forEach(function (r) {
    h += "<li>" + esc(r[0]) + ' <span class="owner-badge">' + esc(r[1]) + "</span>";
    if ((r[1] === "standard" || r[2] === "load-orders") && r[2]) h += " " + actBtn(r[2], r[2] === "load-orders" ? "Load my order file" : "Change", r[3]);
    h += "</li>";
  });
  h += "</ul>";
  h += '<div class="owner-controls"><button id="owner-confirm-yes"' + (S.building ? " disabled" : "") + ">Simulate a day on it</button>" +
    '<button id="owner-confirm-no">Keep editing</button></div></div>';
  return h;
}
function buildStatusText() {
  return "Building your floor." + (S.jobNote ? " " + S.jobNote : "");
}
function renderScreen1(host) {
  var have = checklistState();
  var h = "";
  if (S.confirm && ownDone("floor")) h += confirmCardHtml();
  h += "<p>" + esc(STR.en.s1_note) + "</p>";
  h += '<div id="owner-door-host"></div>';
  h += '<div class="owner-card"><h3>Doors</h3><div class="owner-doors">';
  DOORS.forEach(function (d) {
    h += '<div class="owner-door" data-door="' + esc(d.id) + '"><div>' + esc(d.label) + "</div>";
    if (doors[d.id]) h += '<button data-open-door="' + esc(d.id) + '">Open</button>';
    else h += '<p class="muted">' + esc(STR.en.unavailable) + "</p>";
    h += "</div>";
  });
  h += "</div></div>";
  h += '<div class="owner-card"><h3>Checklist</h3>';
  if (S.example && isGalleryBundle()) {
    h += '<p class="muted" id="owner-example-note">These ticks describe the example floor ' + esc(S.storyId) +
      ", not your warehouse.</p>";
  }
  h += '<ul class="owner-check-list">';
  for (var i = 0; i < 7; i++) {
    var c = have[CHECK_IDS[i]];
    var txt, cls = "";
    if (c && c.status === "done") txt = "done \u00B7 " + (!c.by || c.by === "template" ? "your answers" : c.by);
    else if (c && c.status === "check") { txt = "check"; cls = " amber-check"; }
    else txt = "to do";
    h += '<li><button class="row' + cls + '" data-check-group="' + esc(CHECK_IDS[i]) + '">' +
      esc(CHECK_ITEMS[i]) + " \u2014 " + esc(txt) + "</button>";
    var msgs = S.messages[CHECK_IDS[i]] || [];
    if (msgs.length) {
      h += '<div class="owner-door-msg" data-msg="' + esc(CHECK_IDS[i]) + '">';
      msgs.forEach(function (m) { h += "<p>" + esc(m) + "</p>"; });
      h += "</div>";
    }
    h += "</li>";
  }
  h += "</ul></div>";
  h += '<div class="owner-card"><h3>Example floors</h3><div class="owner-gallery">';
  TILES.forEach(function (t) {
    h += '<div class="owner-tile" data-tile="' + esc(t.id) + '"><div>' + esc(t.label) + " (example)</div>" +
      '<div class="owner-controls"><button data-open-tile="' + esc(t.id) + '">Open</button>' +
      '<a href="#compare?story=' + esc(t.id) + '">Watch side by side</a></div></div>';
  });
  h += "</div></div>";
  var ready = ownDone("floor");
  var fresh = isOwnBundle() && S.builtSig && S.builtSig === buildSig();
  var canBuild = ready && !S.building && !S.rechecking && !fresh;
  h += '<div class="owner-controls">';
  if (!ready && !S.building) {
    h += actBtn("setup-floor", "Set up my floor", null, 'id="owner-setup-floor"') +
      actBtn("floor-photo", "Use a photo or sketch instead");
  } else if (fresh && !S.building) {
    h += actBtn("go2", "See your day", null, 'id="owner-see-day"');
  } else {
    h += '<button id="owner-build"' + (canBuild ? "" : " disabled") + ">" + esc(STR.en.build) + "</button>";
  }
  if (S.building) h += '<span id="owner-build-status" role="status">' + esc(buildStatusText()) + "</span>";
  else if (ready && fresh) h += '<span class="muted" id="owner-build-hint">Change an answer to simulate again.</span>';
  else if (ready) {
    var staleHint = isOwnBundle() && builtStale();
    if (staleHint) h += '<span class="muted" id="owner-build-hint">Your changes are not in the model yet.</span>';
    if (!ownDone("orders")) {
      h += '<span class="muted"' + (staleHint ? ' id="owner-build-standard"' : ' id="owner-build-hint"') + ">" + esc(standardLine()) + "</span>" +
        actBtn("load-orders", "Load my order file");
    }
  }
  if (S.buildError) {
    h += '<p id="owner-build-error" role="alert"' + (S.buildErrorRaw ? ' data-raw="' + esc(S.buildErrorRaw) + '"' : "") + ">" +
      esc(S.buildError) + "</p>" + fitFixHtml() + actBtn("try-again", "Try again", null, S.building ? "disabled" : "");
  }
  h += "</div>";
  host.innerHTML = h;
  var slot = host.querySelector("#owner-door-host");
  if (slot && S.doorHost && !S.doorHere) {
    if (S.doorNote) slot.appendChild(doorNoteEl());
    slot.appendChild(S.doorHost);
    // The door is drawn again a moment after it opens, so it keeps asking for the focus for two seconds.
    if (S.doorFocus && S.doorFocus.until > Date.now()) focusDoor(S.doorHost);
  }
  wireFitFix(host);
  host.querySelectorAll("[data-open-door]").forEach(function (b) {
    b.addEventListener("click", function () { openDoor(b.getAttribute("data-open-door"), {}); });
  });
  host.querySelectorAll("[data-check-group]").forEach(function (b) {
    b.addEventListener("click", function () {
      var g = b.getAttribute("data-check-group");
      // The Orders row opens the order file door, which also offers five numbers instead of a file.
      if (g === "orders" && doors.orders) openDoor("orders", { focus: "file" });
      else openDoor("questions", { group: g });
    });
  });
  host.querySelectorAll("[data-open-tile]").forEach(function (b) {
    b.addEventListener("click", async function () {
      var id = b.getAttribute("data-open-tile");
      try {
        await loadBundle(id);
        S.example = true;
      } catch (e) {
        setBuildError("That example floor is not built yet.", "");
        render();
        return;
      }
      go(2);
    });
  });
  var build = host.querySelector("#owner-build");
  if (build && !build.disabled) {
    build.addEventListener("click", function () { return simulate({ early: true }); });
  }
  var yes = host.querySelector("#owner-confirm-yes");
  if (yes) yes.addEventListener("click", function () { return confirmYes(); });
  var no = host.querySelector("#owner-confirm-no");
  if (no) no.addEventListener("click", function () { S.confirm = false; render(); });
  var card = host.querySelector("#owner-confirm-card");
  // The door re-draws this page a moment after it saves, so the card keeps asking for the focus for two seconds.
  var doorHasFocus = S.doorHost && S.doorFocus && S.doorFocus.until > Date.now();
  if (card && S.confirmFocus > Date.now() && !doorHasFocus) {
    try { card.focus(); card.scrollIntoView({ block: "start" }); } catch (e) { /* ignore */ }
  }
}
// The one build both buttons start: early puts the owner on step 2 at once, where the day is shown as it is made.
async function simulate(opts) {
  opts = opts || {};
  if (S.building || S.rechecking) return;
  var args = buildArgs();
  var snap = snapshot();
  S.building = true;
  S.jobNote = "";
  S.jobProgress = 0;
  S.buildStart = Date.now();
  S.jobPartial = null;
  S.jobStage = "";
  // What was open on the model card goes with the job; the copy of what a press set aside is not needed any more.
  if (S.doorHere) { S.doorHost = null; S.doorNote = ""; S.doorId = null; S.doorHere = false; }
  S.fixHere = null;
  S.doorUndo = null;
  S.betterWhy = "";
  S.pickMsg = "";
  S.confirm = false;
  setBuildError("", "");
  startWaitTimer();
  if (opts.early) { go(2); try { global.scrollTo(0, 0); } catch (e0) { /* ignore */ } } else render();
  var res = null;
  try {
    res = await startJob(args, { onStage: function (t, j) {
      S.jobNote = t;
      if (j && typeof j.progress === "number" && isFinite(j.progress)) S.jobProgress = j.progress;
      if (j && j.partial && typeof j.partial === "object") S.jobPartial = j.partial;
      if (j && j.stage) S.jobStage = String(j.stage);
      var el = document.getElementById("owner-build-status");
      if (el) el.textContent = buildStatusText();
      paintWaiting();
    } });
    if (!res || !res.current_way) throw new Error("the server sent back no floor");
  } catch (e) {
    S.building = false;
    stopWaitTimer();
    var pe = plainBuildError(e && (e.raw || e.message) ? (e.raw || e.message) : "");
    setBuildError(pe.text, pe.raw);
    S.simFailed = true;
    render();
    return;
  }
  S.building = false;
  S.simFailed = false;
  stopWaitTimer();
  adoptBuild(res, snap);
  if (sizeAfterFailed()) return simulate(opts);
  afterBuildFocus();
  go(2);
}
// An orders number far under what the day gets out, with no order file and the day not kept: the simulated day takes the owner's
// number by itself, in one more run on this machine (no Meta Muse call). A day that already is that size is left alone.
function sizeAfterFailed() {
  if (S.gate !== "failed" || keepDayNow() || hasOrderFile()) return false;
  if (worstFailing() !== "capacity_small") return false;
  var n = ownerCapacity();
  if (!perDayOk(n) || dayIs(n)) return false;
  return sizeDay(n);
}
// Yes on the card: if the floor is already simulated as it is, just show it.
function confirmYes() {
  if (S.building) return;
  var fresh = isOwnBundle() && S.builtSig && S.builtSig === buildSig();
  S.confirm = false;
  if (fresh) { go(2); return; }
  return simulate({ early: true });
}
function stopWaitTimer() {
  if (S.waitTimer) { try { clearInterval(S.waitTimer); } catch (e) { /* ignore */ } }
  S.waitTimer = null;
}
function startWaitTimer() {
  stopWaitTimer();
  if (typeof global.setInterval !== "function") return;
  try { S.waitTimer = global.setInterval(paintWaiting, 1000); } catch (e) { S.waitTimer = null; }
}
// The waiting card changes in place while the job runs.
function paintWaiting() {
  var L = global.OwnerLive;
  if (L && typeof L.paintBuild === "function") {
    try { L.paintBuild(buildInfo(false)); return; } catch (e0) { /* the plain painting below */ }
  }
  try {
    var st = document.getElementById("owner-wait-stage");
    if (st) st.textContent = S.jobNote || "Starting.";
    var bar = document.getElementById("owner-wait-bar");
    if (bar) bar.value = Math.round(Math.max(0, Math.min(1, S.jobProgress || 0)) * 100);
    var tm = document.getElementById("owner-wait-time");
    if (tm) tm.textContent = waitTimeText();
  } catch (e) { /* ignore */ }
}
function waitTimeText() {
  var secs = S.buildStart ? Math.max(0, Math.round((Date.now() - S.buildStart) / 1000)) : 0;
  if (secs < 60) return secs + (secs === 1 ? " second" : " seconds") + " so far.";
  return Math.floor(secs / 60) + " min " + (secs % 60) + " s so far.";
}
function gateWord() { return builtStale() ? STR.en.outofdate : (GATE_WORDS[S.gate] || S.gate); }
function fmtSec(x) { return String(Math.round(Number(x) * 10) / 10); }
// "Your numbers fit X-Y s per line" only when the interval says something.
function fitLine(b) {
  var cr = (b && b.calibration_result) || {};
  var iv = cr.interval;
  if (!iv || typeof iv.lo !== "number" || typeof iv.hi !== "number") return "";
  var open = !!cr.slow_unbounded;
  if (open && iv.lo <= GRID_LO) return "";
  if (!(iv.hi > iv.lo)) return open ? "" : "Your numbers point to about " + fmtSec(iv.lo) + " s per line.";
  return "Your numbers fit " + fmtSec(iv.lo) + "-" + fmtSec(iv.hi) + " s per line" + (open ? " or slower" : "") + ".";
}
var NUM_LABELS = { capacity: "Orders a day", finish_time: "Finish time", misses_per_week: "Missed orders a week",
  overtime_h_per_week: "Overtime hours a week" };
// The badge on a current-way line follows its tick: a line that is not confirmed never says "confirmed".
var CONFIRMED_TAIL = /\s*\u00B7\s*confirmed\s*$/i;
function badgeText(ln) {
  var base = String((ln.badge && ln.badge.en) || "").replace(CONFIRMED_TAIL, "");
  if (ln.confirmed) return (/^default\s*-\s*confirm$/i.test(base) ? "default" : base) + " \u00B7 confirmed";
  return base === "default" ? "default - confirm" : base;
}
// A wage, a week or a year as the owner says it, with the money the app's own number text carries.
function moneyRowText(b, m) {
  if (m.value === null || m.value === undefined) return "not priced";
  var v = Number(m.value);
  if (m.unit === "money") {
    var t = numText(b, m.id);
    if (t === "not priced") return t;
    if (t === "n/a") {
      var cur = (b && b.site && b.site.currency) || "$";
      t = cur + (isFinite(v) ? String(Math.round(v * 100) / 100) : String(m.value));
    }
    return t + (m.id === "wage" ? " an hour" : "");
  }
  if (m.id === "days_per_week") return String(m.value) + (v === 1 ? " day a week" : " days a week");
  if (m.id === "weeks_per_year") return String(m.value) + (v === 1 ? " week a year" : " weeks a year");
  return String(m.value);
}
function moneyHelp(money) {
  var ids = (money || []).map(function (m) { return String(m.id); });
  var parts = [];
  if (ids.indexOf("wage") >= 0) parts.push("Wage is what one picker costs for an hour.");
  return parts.join(" ");
}
// Older bundles carry no formatted lines: their raw numbers read in the same one line format,
// with the same rules as opsr.lab.fmt (counts rounded and grouped, hours with one decimal, clock as "1:42 pm").
var LEGACY_LABELS = { capacity: "Orders a day", misses_per_week: "Missed orders", overtime_h_per_week: "Overtime",
  finish_time: "Finish time", orders_per_person_day: "Orders per person a day", lines_per_picker_hour: "Lines per picker-hour" };
var LEGACY_UNIT_TEXT = { misses_per_week: " a week", overtime_h_per_week: " h a week" };
function legacyRound(x, d) {
  var m = Math.pow(10, d);
  return (x < 0 ? -1 : 1) * Math.floor(Math.abs(x) * m + 0.5) / m;
}
function legacyClockMin(v) {
  if (typeof v === "number" && isFinite(v)) return v;
  var m = /^\s*(\d{1,2}):(\d{2})/.exec(String(v));
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}
function legacyNum(v, id) {
  if (v === null || v === undefined) return "n/a";
  if (id === "finish_time") {
    var mins = legacyClockMin(v);
    if (mins === null) return String(v);
    var t = ((Math.round(mins) % 1440) + 1440) % 1440, h24 = Math.floor(t / 60), mm = t % 60;
    var h12 = h24 % 12 || 12;
    return h12 + (mm ? ":" + (mm < 10 ? "0" : "") + mm : "") + (h24 < 12 ? " am" : " pm");
  }
  if (typeof v !== "number" || !isFinite(v)) return String(v);
  var out;
  if (id === "overtime_h_per_week") {
    var r = legacyRound(v, 1);
    out = r === 0 ? "0.0" : (r < 0 ? "−" : "") + Math.abs(r).toFixed(1);
  } else {
    var n = legacyRound(v, 0), a = String(Math.abs(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    out = (n < 0 ? "−" : "") + a;
  }
  return out + (LEGACY_UNIT_TEXT[id] || "");
}
function fixDoor(id, group, opts) {
  S.doorHere = false;
  S.fixHere = null;
  go(1);
  openDoor(id, Object.assign({ group: group }, opts || {}));
}
// One real button that runs a named action (runAct); arg and attrs are optional.
function actBtn(act, label, arg, attrs) {
  return '<button data-act="' + esc(act) + '"' + (arg ? ' data-arg="' + esc(arg) + '"' : "") + (attrs ? " " + attrs : "") + ">" +
    esc(label) + "</button>";
}
function wireActs(scope) {
  var list = scope && scope.querySelectorAll ? scope.querySelectorAll("[data-act]") : [];
  (list || []).forEach(function (b) {
    if (b._owActs) return;
    b._owActs = true;
    b.addEventListener("click", function () { runAct(b.getAttribute("data-act"), b.getAttribute("data-arg")); });
  });
}
// A focus request holds for two seconds, because a screen is drawn again a moment after the press that asked for it.
function requestFocus(sel) {
  S.focusReq = { sel: sel, until: Date.now() + 2000 };
  applyFocusReq();
}
function applyFocusReq() {
  var r = S.focusReq;
  if (!r || r.until <= Date.now() || !S.root) return;
  try {
    var el = S.root.querySelector(r.sel);
    if (el) {
      el.focus();
      if (el.scrollIntoView) el.scrollIntoView({ block: "center" });
    }
  } catch (e) { /* ignore */ }
}
function afterBuildFocus() {
  try { if (S.pickedGoal && !museBlockers().length) requestFocus("#owner-better-go"); } catch (e) { /* ignore */ }
}
var LINE_FIELDS = { storage: ["items", "storage"], cart: ["current_way", "cart_method"], walk: ["current_way", "print_order"],
  zones: ["current_way", "zones_method"], release: ["current_way", "release"] };
function lineChange(id) {
  var m = LINE_FIELDS[id];
  if (m) fixDoor("questions", m[0], { focus: m[1], after: "check" });
}
function assumeChange(what) {
  if (what === "crew") fixDoor("questions", "crew_money", { focus: "n_pickers" });
  else if (what === "shift") fixDoor("questions", "crew_money", { focus: "shift_start" });
  else if (what === "trucks") fixDoor("questions", "trucks", { focus: "pickup" });
}
function loadOrders() {
  if (!doors.orders) { fixDoor("questions", "orders"); return; }
  if (S.screen !== 1) go(1);
  openDoor("orders", { focus: "file" });
}
function goStep3() {
  var R = global.OwnerResults;
  if (R && typeof R.setGoal === "function" && S.pickedGoal) R.setGoal(S.pickedGoal);
  go(3);
}
function focusFirstOpenLine() {
  if (S.screen !== 2) go(2);
  requestFocus("input[data-confirm]:not(:checked)");
}
function runAct(act, arg) {
  switch (act) {
  case "cal-capacity":
    if (fixHereOk()) openFixHere("capacity");
    else fixDoor("questions", "calibration", { focus: "capacity_value", after: "check" });
    break;
  case "cal-finish":
    if (fixHereOk()) openFixHere("finish");
    else fixDoor("questions", "calibration", { focus: "finish_time", after: "check" });
    break;
  case "cal-stopwatch":
    if (fixHereOk()) openDoorHere({ group: "stopwatch", focus: "measured_s", after: "check" });
    else fixDoor("questions", "stopwatch", { focus: "measured_s", after: "check" });
    break;
  case "cal-stopwatch-instead":
    // The timing replaces the day numbers that did not fit: they are set aside first, so the door opens without them
    // and its save checks the model with the timing alone. A copy is kept so Cancel can put them back.
    if (S.building || S.rechecking) break;
    S.doorUndo = takeUndo();
    setDayNumbersAside();
    if (fixHereOk()) openDoorHere({ group: "stopwatch", focus: "measured_s", after: "check", note: INSTEAD_NOTE });
    else fixDoor("questions", "stopwatch", { focus: "measured_s", after: "check", note: INSTEAD_NOTE });
    break;
  case "cal-stopwatch-only": checkWithStopwatchOnly(); break;
  case "cal-capacity-aside": setCapacityAside(); break;
  case "cal-finish-aside": setFinishAside(); break;
  case "cal-per-day": usePerDay(); break;
  case "to-items": toItems(); break;
  case "pick-items": setPickItems(arg); break;
  case "recheck": recheck(); break;
  case "to-failed": scrollToCard("owner-sim-failed"); break;
  case "lines-focus": focusFirstOpenLine(); break;
  case "confirm-all": confirmAllPressed(); break;
  case "line-change": lineChange(arg); break;
  case "assume-change": assumeChange(arg); break;
  case "go1": go(1); break;
  case "go2": go(2); break;
  case "go3": goStep3(); break;
  case "go-want": go(S.wantScreen || 3); break;
  case "simulate": case "try-again": simulate({ early: true }); break;
  case "setup-floor": case "floor-layout": fixDoor("layout", null, ownDone("floor") ? {} : { note: STANDARD_FLOOR_NOTE }); break;
  case "floor-photo": fixDoor("photo"); break;
  case "floor-questions": fixDoor("questions", "floor"); break;
  case "load-orders": loadOrders(); break;
  case "reload": try { location.reload(); } catch (e) { /* ignore */ } break;
  default: break;
  }
}
function floorDoorBtns() {
  return actBtn("floor-layout", "Edit your floor") + actBtn("floor-photo", "Use a photo or sketch") +
    actBtn("floor-questions", "Answer the floor questions");
}
// The re-check is one job at a time: every re-check button follows the same flag.
function setRecheckUi(on, text) {
  try {
    document.querySelectorAll(".owner-recheck").forEach(function (b) { b.disabled = !!on; });
    // The model card's fixes start a check too: off while one runs.
    document.querySelectorAll("#owner-model-card .owner-controls button").forEach(function (b) { b.disabled = !!on; });
    document.querySelectorAll(".owner-recheck-status").forEach(function (s) { s.textContent = text || ""; });
  } catch (e) { /* ignore */ }
}
async function recheck() {
  if (S.rechecking || S.building) return;
  S.rechecking = true;
  S.jobNote = "";
  setRecheckUi(true, "");
  var snap = snapshot();
  setBuildError("", "");
  S.simFailed = false;
  try {
    var res = await startJob(buildArgs(), { onStage: function (t) { S.jobNote = t; setRecheckUi(true, t); } });
    if (res) adoptBuild(res, snap);
  } catch (e) {
    var pe = plainBuildError(e && (e.raw || e.message) ? (e.raw || e.message) : "");
    setBuildError(pe.text, pe.raw);
    S.simFailed = true;
  }
  S.rechecking = false;
  if (!S.simFailed && sizeAfterFailed()) return simulate();
  S.jobNote = "";
  // The owner was held on step 2 from a locked step: stay on step 2 and offer "Go on to step N" (never jump by itself).
  var want = S.wantScreen;
  if (!S.simFailed && want >= 3 && gateOk()) {
    S.wantScreen = want;
    S.screen = 2;
    try { location.hash = "#owner?story=" + encodeURIComponent(S.storyId) + "&screen=2"; } catch (e) { /* ignore */ }
    requestFocus("#owner-go-on button");
    render();
    return;
  }
  if (!S.simFailed) afterBuildFocus();
  render();
}
// The model check's failure sentence comes from the server with a code name in it; the owner gets plain words.
// The same words as opsr.lab.calibrate._fail_sentence, so an older bundle reads like a new one.
var CAL_FAIL_WHAT = { capacity: "orders a day", finish_time: "finish time", misses_per_week: "missed orders a week",
  overtime_h_per_week: "overtime hours a week" };
function plainCalSentence(t) {
  var m = /^Calibration failed on (\w+)\./i.exec(String(t || ""));
  if (m) {
    return "Your number for " + (CAL_FAIL_WHAT[m[1]] || "the day") + " is far from the simulated day, so checking again " +
      "with the same numbers fails the same way. Pick a fix below.";
  }
  return String(t || "").replace(/calibration/gi, "model check").trim();
}
// What the build card shows; OwnerLive (muse_live.js) draws it when it is loaded.
function buildInfo(withFloor) {
  var info = { stage: S.jobStage, progress: S.jobProgress, note: S.jobNote, partial: S.jobPartial,
    started: S.buildStart, now: Date.now(), numbers: capacityGiven() || finishGiven() };
  if (withFloor) { var d = floorDrawing(); info.floorSvg = d.svg; info.floorSummary = d.summary; info.floorLoading = d.loading; }
  return info;
}
function waitingHtml() {
  var L = global.OwnerLive;
  if (L && typeof L.buildCardHtml === "function") {
    try { return L.buildCardHtml(buildInfo(true)); } catch (e0) { /* the plain card below */ }
  }
  var d = floorDrawing();
  var pct = Math.round(Math.max(0, Math.min(1, S.jobProgress || 0)) * 100);
  return '<div class="owner-card" id="owner-waiting"><h3>Simulating a day on your floor\u2026</h3>' +
    '<p id="owner-wait-stage" role="status">' + esc(S.jobNote || "Starting.") + "</p>" +
    '<progress id="owner-wait-bar" max="100" value="' + pct + '" aria-label="How far the simulation is">' + pct + "%</progress>" +
    '<p id="owner-wait-time" class="muted">' + esc(waitTimeText()) + "</p>" +
    '<div id="owner-wait-floor">' + (d.svg || '<p class="muted">Drawing your floor.</p>') + "</div>" +
    (d.summary ? '<p class="muted">' + esc(d.summary) + "</p>" : "") + "</div>";
}
// A day that failed because the floor cannot shelve the owner's products comes with its fixes: one press sets the
// floor numbers and simulates again (no hunting for the right control).
function fitFixesFor(raw) {
  var m = /not enough bins: need (\d+), have (\d+)/i.exec(String(arguments.length ? raw : S.buildErrorRaw || ""));
  var ed = global.LayoutEditor;
  if (!m || !ed || !ed.fitFixes) return [];
  return ed.fitFixes((S.state.config || {}).layout || {}, Number(m[1]), Number(m[2]));
}
function fitFixHtml(raw) {
  var fixes = arguments.length ? fitFixesFor(raw) : fitFixesFor();
  if (!fixes.length) return "";
  var h = '<div class="owner-controls owner-fit-fixes">';
  fixes.forEach(function (f, i) { h += '<button data-fit-fix="' + i + '">' + esc(f.label) + "</button>"; });
  return h + "</div>";
}
// Sets the floor numbers a fix names; the caller then simulates (step 1, 2) or asks again (step 3).
function applyFitFix(raw, i) {
  var f = fitFixesFor(raw)[Number(i)];
  if (!f) return false;
  var cfg = JSON.parse(JSON.stringify(S.state.config || {}));
  cfg.layout = Object.assign({}, cfg.layout || {}, f.set);
  S.state.config = cfg;
  S.floorSig = floorSig();
  return true;
}
function wireFitFix(host) {
  (host.querySelectorAll("[data-fit-fix]") || []).forEach(function (b) {
    b.addEventListener("click", function () {
      if (applyFitFix(S.buildErrorRaw, b.getAttribute("data-fit-fix"))) simulate({ early: true });
    });
  });
}
function emptyHtml() {
  var h = '<div class="owner-card" id="owner-needs-build"><h3>Your floor today</h3>';
  if (S.buildError && ownDone("floor")) {
    h += '<p id="owner-build-error" role="alert"' + (S.buildErrorRaw ? ' data-raw="' + esc(S.buildErrorRaw) + '"' : "") + ">" +
      esc(S.buildError) + "</p>" + fitFixHtml() +
      '<div class="owner-controls"><button id="owner-try-again">Try again</button></div>';
  } else if (ownDone("floor")) {
    h += '<p id="owner-empty-text" role="status">Your floor is saved. Simulate a day on it now.</p>';
    var sl = standardLine();
    if (sl) h += '<p class="muted" id="owner-empty-standard">' + esc(sl) + " " + actBtn("load-orders", "Load my order file") + "</p>";
    h += '<div class="owner-controls"><button id="owner-simulate">Simulate my floor</button></div>';
  } else {
    h += '<p id="owner-empty-text" role="status">Describe your floor on step 1 first: a photo, Edit your floor or the questions.</p>' +
      '<div class="owner-controls">' + floorDoorBtns() + '<button id="owner-to-step1">Go to step 1</button></div>';
  }
  return h + "</div>";
}
function wireEmpty(host) {
  wireFitFix(host);
  var back = host.querySelector("#owner-to-step1");
  if (back) back.addEventListener("click", function () { go(1); });
  ["#owner-simulate", "#owner-try-again"].forEach(function (id) {
    var btn = host.querySelector(id);
    if (btn) btn.addEventListener("click", function () { return simulate({ early: true }); });
  });
}
function simFailedShown() { return !!(S.simFailed && S.buildError); }
function netError() { return /could not reach the studio|lost contact with the studio|no longer has this job/i.test(S.buildError || ""); }
// The last run stopped for a reason a second run would meet again: the buttons that re-run it wait for a fix.
function stuckFailing() { return simFailedShown() && !netError(); }
function capacityGiven() {
  try { var c = S.state.answers.capacity; return !!(c && c.value !== null && c.value !== undefined); } catch (e) { return false; }
}
function finishGiven() {
  try { var f = S.state.answers.finish_time; return !!(f && f.value !== null && f.value !== undefined && f.value !== ""); } catch (e) { return false; }
}
function gateNotCheckedSentence() {
  try {
    return ((S.bundle.calibration_result.sentences) || []).some(function (s) { return s && s.id === "gate_not_checked"; });
  } catch (e) { return false; }
}
// A capacity number is in, yet the numbers fit any picking speed: the owner needs a second kind of number.
function finishVariant() { return S.gate === "not_checked" && capacityGiven() && !finishGiven() && gateNotCheckedSentence(); }
// The timing press: a usable timing is never asked for again, an unusable one is asked for again, else it is new.
function timingPress() {
  if (hasStopwatch() && stopwatchFits()) return { act: "cal-stopwatch-only", label: "Check with my stopwatch time only" };
  if (hasStopwatch()) return { act: "cal-stopwatch", label: "Time 20 picks again" };
  return { act: "cal-stopwatch-instead", label: "Time 20 picks instead (about 15 min)" };
}
// Setting the orders a day (or the finish time) aside only helps when something else is left to check with.
function asideLeft() { return finishGiven() || (hasStopwatch() && stopwatchFits()); }
// The simulated day already is this many orders (a generated day of exactly that size).
function dayIs(n) {
  try { return S.state.config.orders.source === "synthetic" && Math.round(Number(S.state.config.orders.per_day)) === Math.round(n); }
  catch (e) { return false; }
}
function sizedDayUnder25() {
  try {
    return ((S.bundle.calibration_result || {}).numbers || []).some(function (n) {
      return n && n.id === "capacity" && n.sized === true && Number(n.owner) < 25;
    });
  } catch (e) { return false; }
}
function calButtons(failed) {
  if (failed) {
    // A check that failed: only presses that can really end it, the honest way out first. The number that is
    // furthest off is always one press away, opened and selected.
    var worst = worstFailing();
    var cap = ownerCapacity();
    var timing = timingPress();
    var file = { act: "load-orders", label: "Load my order file" };
    var changeCap = { act: "cal-capacity", label: "Change my orders a day" };
    var size = cap !== null && perDayOk(cap) && !dayIs(cap);
    // Under what the simulated day gets out even at the slowest speed: that number can never fit on this floor.
    if (worst === "capacity_small") {
      var small = [];
      if (size) small.push({ act: "cal-per-day", label: "My usual day is " + fmtCount(cap) + " orders" });
      small.push(changeCap);
      if (asideLeft()) small.push({ act: "cal-capacity-aside", label: "Set my orders a day aside" }); else small.push(timing);
      if (!hasOrderFile() && cap !== null && cap > 5) small.push(file);
      return small.slice(0, 4);
    }
    // Over what the day can ship: the simulated day takes the owner's number of orders when it does not already.
    if (worst === "capacity_day") {
      var big = [];
      if (size) big.push({ act: "cal-per-day", label: "Use " + fmtCount(cap) + " orders on a usual day" });
      big.push(changeCap);
      if (!hasOrderFile()) big.push(file);
      big.push(timing);
      return big.slice(0, 4);
    }
    // A finish that cannot be reached, or that the crew leaves too many orders behind: change it, or set it aside.
    if (worst === "finish_time") {
      return [{ act: "cal-finish", label: "Change my finish time" },
        { act: "cal-finish-aside", label: "Set my finish time aside" }, timing];
    }
    var change = { act: "cal-capacity", label: /^capacity/.test(worst) ? "Change my orders a day" : "Change my numbers" };
    // The order file door refuses a typical day of 5 orders or fewer, so it is only offered when it can help.
    var fileOk = !hasOrderFile() && !(cap !== null && cap <= 5);
    // A stopwatch time the model can follow is enough for Muse on its own; a shorter one is not used at all.
    if (hasStopwatch() && stopwatchFits()) return [{ act: "cal-stopwatch-only", label: "Check with my stopwatch time only" }, change];
    if (hasStopwatch()) return fileOk ? [file, change] : [change, { act: "cal-stopwatch", label: "Time 20 picks again" }];
    var out = [change];
    if (/^capacity/.test(worst) && fileOk) out.push(file);
    out.push({ act: "cal-stopwatch-instead", label: "Time 20 picks instead (about 15 min)" });
    return out;
  }
  // Not checked: never ask again for a number that is already given.
  var swp = hasStopwatch() ? { act: "cal-stopwatch", label: "Time 20 picks again" }
    : { act: "cal-stopwatch", label: "Time 20 picks (about 15 min)" };
  if (!capacityGiven()) {
    var none = [];
    if (!asideCapActive()) none.push({ act: "cal-capacity", label: "Type how many orders you finish a day" });
    none.push(swp);
    return none;
  }
  if (finishGiven() || asideFinishActive()) return [swp];
  var first = finishVariant() ? { act: "cal-finish", label: "Tell us when picking usually finishes" }
    : { act: "cal-capacity", label: "Type how many orders you finish a day" };
  // A finish time rarely helps a day this small (5 orders end 1:38 to 2:09 pm whatever the speed): the timing first.
  return sizedDayUnder25() ? [swp, first] : [first, swp];
}
var CAL_BTN_IDS = { "cal-capacity": "owner-fix-numbers", "cal-finish": "owner-fix-numbers",
  "cal-stopwatch": "owner-fix-stopwatch", "cal-stopwatch-instead": "owner-fix-stopwatch",
  "cal-stopwatch-only": "owner-fix-stopwatch-only", "load-orders": "owner-fix-orders",
  "cal-capacity-aside": "owner-fix-aside", "cal-per-day": "owner-fix-per-day",
  "cal-finish-aside": "owner-fix-finish-aside" };
var INSTEAD_NOTE = "Your orders a day and finish time are set aside: the check uses your 20-pick timing alone. " +
  "You can type them again on the Model check page.";
// The owner's orders a day, or null.
function ownerCapacity() {
  try { var v = Number(S.state.answers.capacity.value); return isFinite(v) && v > 0 ? v : null; } catch (e) { return null; }
}
// The simulated day can take the owner's number of orders: a usual day of 1 to 5,000 (the Orders question's bounds),
// when no order file holds the real days.
function perDayOk(n) {
  var src = "";
  try { src = S.state.config.orders.source; } catch (e) { src = ""; }
  return n !== null && src !== "csv" && Math.round(n) >= 1 && Math.round(n) <= 5000;
}
function fmtCount(n) { return String(Math.round(Number(n))).replace(/\B(?=(\d{3})+(?!\d))/g, ","); }
function hasStopwatch() {
  var sw = S.state.stopwatch;
  return !!(sw && typeof sw === "object" && (sw.measured_s_per_pick || sw.shelf_s_per_line));
}
function hasOrderFile() {
  var cfg = (S.state.config && Object.keys(S.state.config).length) ? S.state.config : ((S.bundle && S.bundle.config) || {});
  try { return cfg.orders.source === "csv"; } catch (e) { return false; }
}
// The handling the model allows for one pick: pick_unit_s for each unit of a line, as opsr.lab.intake and the
// door's restopwatch take it off the stopwatch time.
function swHandling() {
  var sw = S.state.stopwatch || {}, cfg = S.state.config || {};
  var unit = 3;
  try { if (typeof cfg.handling.pick_unit_s === "number") unit = cfg.handling.pick_unit_s; } catch (e) { /* default */ }
  var units = Number(sw.units_per_line || (cfg.orders && cfg.orders.units_per_line) || 5.5);
  return { units: units, unit: unit, s: unit * units };
}
// A stopwatch time the model can follow: the pick outlasts its handling by the 2 s a shelf takes at least (as
// opsr.lab.calibrate._stopwatch_floored judges it). A shorter one sets no speed and checks nothing.
function stopwatchFits() {
  if (!hasStopwatch()) return false;
  var sw = S.state.stopwatch;
  if (sw.measured_s_per_pick) return Number(sw.measured_s_per_pick) - swHandling().s >= 2 - 1e-9;
  if (sw.floored === true || sw.floored === false) return !sw.floored;
  return Number(sw.shelf_s_per_line) > 2;
}
// Why a stopwatch time cannot be used, in plain words, or "". Only on the owner's own floor, and not twice when the
// check's own sentence already says it.
function swShortText() {
  if (!isOwnBundle() || !hasStopwatch() || stopwatchFits() || !S.state.stopwatch.measured_s_per_pick) return "";
  try { if (S.bundle.calibration_result.sentences[0].id === "gate_stopwatch_short") return ""; } catch (e) { /* none */ }
  var h = swHandling(), cap = ownerCapacity();
  var t = "Your stopwatch time, about " + fmtSec(S.state.stopwatch.measured_s_per_pick) + " s a pick, is shorter than a " +
    "pick of " + fmtSec(h.units) + " units a line takes in the model (about " + fmtSec(h.s + 2) + " s: " + fmtSec(h.unit) +
    " s for each unit and at least 2 s at the shelf), so the model cannot use it.";
  if (hasOrderFile()) return t + " Check the timing: start when the picker stops at the shelf, stop when they move on.";
  if (cap !== null && cap <= 5) return t;
  return t + " Load your order file so the units a line are yours.";
}
// The owner number the failed check names (gate_failed_<id>): capacity, finish_time, misses_per_week or overtime.
function worstFailing() {
  try {
    var id = String(((S.bundle.calibration_result || {}).sentences || [])[0].id || "");
    var m = /^gate_failed_(.+)$/.exec(id);
    return m ? m[1] : "capacity";
  } catch (e) { return "capacity"; }
}
// Set the day numbers aside (the period stays). An open questions door keeps its own copy of them and would send
// them back on its next save, so it closes; reopened, it starts from what is kept.
function setDayNumbersAside() {
  var period = (S.state.answers && S.state.answers.period) || "march";
  S.state.answers = defaultAnswers();
  S.state.answers.period = period;
  if (S.state.given && typeof S.state.given === "object") {
    ["capacity_value", "finish_time"].forEach(function (k) { delete S.state.given[k]; });
  }
  closeQuestionsDoor();
}
function closeQuestionsDoor() {
  if (S.doorHost && S.doorId === "questions") { S.doorHost = null; S.doorNote = ""; S.doorId = null; S.doorHere = false; }
}
// Check the model with the stopwatch time alone, then simulate again. Nothing changes while a check is running.
function checkWithStopwatchOnly() {
  if (S.building || S.rechecking) return;
  setDayNumbersAside();
  simulate({ early: true });
}
// Set only the orders-a-day number aside (the finish time and the stopwatch stay) and check again. It is remembered
// with the floor it could not be checked on, so the card says so and never asks for it again on that floor.
function setCapacityAside() {
  if (S.building || S.rechecking) return;
  var was = ownerCapacity();
  var a = normAnswers(S.state.answers) || defaultAnswers();
  a.capacity = { metric: "orders_per_day", value: null, kind: "unknown" };
  S.state.answers = a;
  if (S.state.given && typeof S.state.given === "object") delete S.state.given.capacity_value;
  if (was !== null) S.asideCap = { n: Math.round(was), floor: floorModelSig(true) };
  closeQuestionsDoor();
  simulate({ early: true });
}
// The same for the finish time.
function setFinishAside() {
  if (S.building || S.rechecking) return;
  var was = null;
  try { was = S.state.answers.finish_time.value; } catch (e0) { was = null; }
  var a = normAnswers(S.state.answers) || defaultAnswers();
  a.finish_time = unknownNum();
  S.state.answers = a;
  if (S.state.given && typeof S.state.given === "object") delete S.state.given.finish_time;
  if (was) S.asideFinish = { v: String(was), floor: floorModelSig(true) };
  closeQuestionsDoor();
  simulate({ early: true });
}
function asideCapActive() {
  return !!S.asideCap && !capacityGiven() && S.asideCap.floor === floorModelSig(true);
}
function asideFinishActive() {
  return !!S.asideFinish && !finishGiven() && S.asideFinish.floor === floorModelSig(true);
}
// The hours a generated day may name as its busiest: whole hours from the shift's start up to (not including) its end.
function shiftHours(cfg) {
  var sh = (cfg && cfg.shift) || {}, out = [];
  function mins(v) { var m = /^(\d{1,2}):(\d{2})$/.exec(String(v === undefined || v === null ? "" : v)); return m ? Number(m[1]) * 60 + Number(m[2]) : null; }
  var start = mins(sh.start), end = mins(sh.end);
  var len = isFinite(Number(sh.length_min)) && sh.length_min !== undefined && sh.length_min !== null ? Number(sh.length_min) : (start !== null && end !== null ? end - start : null);
  if (start === null || len === null) return out;
  for (var h = 0; h < 24; h++) if (start <= h * 60 && h * 60 < start + len) out.push(h);
  return out;
}
// A generated day refuses a busiest hour outside the shift, so it moves to the nearest whole hour inside it.
function moveBusiestIntoShift(cfg) {
  if (!cfg || !cfg.orders || typeof cfg.orders !== "object") return;
  var ok = shiftHours(cfg), h = Number(cfg.orders.busiest_hour);
  if (!ok.length || ok.indexOf(h) >= 0 || !isFinite(h)) return;
  var best = ok[0];
  ok.forEach(function (c) { if (Math.abs(c - h) < Math.abs(best - h)) best = c; });
  cfg.orders.busiest_hour = best;
}
// The owner's number is the size of the simulated day: the config, the door's memory of it, and the sample shop's real
// days (which ignore the number) give way to a generated day. An order file is never touched.
function sizeDay(n) {
  n = Math.round(Number(n));
  var cfg = S.state.config;
  if (!cfg || typeof cfg !== "object" || !isFinite(n)) return false;
  if (!cfg.orders || typeof cfg.orders !== "object") cfg.orders = {};
  if (cfg.orders.source === "csv") return false;
  cfg.orders.per_day = n;
  if (cfg.orders.source === "uci_sam") { cfg.orders.source = "synthetic"; cfg.orders.csv_id = null; }
  moveBusiestIntoShift(cfg);
  if (!S.state.given || typeof S.state.given !== "object") S.state.given = {};
  S.state.given.per_day = n;
  delete S.state.given.keep_day;
  return true;
}
// "My usual day is N orders" / "Use N orders on a usual day": the simulated day takes the owner's number, and the check
// runs again. It offers nothing when the day already is N: a bigger day cannot help when the crew cannot clear it.
function usePerDay() {
  if (S.building || S.rechecking) return;
  var n = ownerCapacity();
  if (!perDayOk(n) || dayIs(n)) return;
  sizeDay(n);
  closeQuestionsDoor();
  S.fixHere = null;
  simulate({ early: true });
}
// ---- the number is checked as it is typed, and a check that did not pass is fixed on the card ----
function clockMin(v) {
  var m = /^(\d{1,2}):(\d{2})$/.exec(String(v === undefined || v === null ? "" : v));
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}
// "16:30" as "4:30 pm", "12:00" as "12 pm": the way the server's sentences write a time.
function clockWords(v) {
  var mins = clockMin(v);
  if (mins === null) return String(v);
  var t = ((mins % 1440) + 1440) % 1440, h24 = Math.floor(t / 60), mm = t % 60, h12 = h24 % 12 || 12;
  return h12 + (mm ? ":" + (mm < 10 ? "0" : "") + mm : "") + (h24 < 12 ? " am" : " pm");
}
// "3 pickers and 1 packer": a usual day's people (a November temp is not counted).
function crewText() {
  var pk = 0, pc = 0;
  ((S.state.config && S.state.config.people) || []).forEach(function (p) {
    if (!p || p.only_on) return;
    if (p.role === "picker") pk += 1; else if (p.role === "packer") pc += 1;
  });
  return pk + (pk === 1 ? " picker" : " pickers") + " and " + pc + (pc === 1 ? " packer" : " packers");
}
function dayInfo() {
  var o = (S.state.config && S.state.config.orders) || {};
  var n = Number(o.per_day);
  return { source: String(o.source || ""), n: isFinite(n) ? Math.round(n) : null };
}
function keepDayNow() { try { return !!S.state.given.keep_day; } catch (e) { return false; } }
function okCheck() { return { level: "ok", text: "", fixes: [] }; }
// Something other than the number itself is left to check with (a finish time, or a timing the model can use).
function othersRemain(opts) {
  var fin = opts && opts.finishLeft !== undefined ? !!opts.finishLeft : finishGiven();
  var sw = opts && opts.stopwatchLeft !== undefined ? !!opts.stopwatchLeft : (hasStopwatch() && stopwatchFits());
  return fin || sw;
}
// Saving this number would make it the size of the simulated day (no order file, the day is not kept, the number differs).
function willResizeDay(raw, opts) {
  opts = opts || {};
  var t = String(raw === undefined || raw === null ? "" : raw).trim();
  var n = t === "" ? NaN : Number(t);
  if (!isFinite(n) || n < 1 || n > 5000 || Math.floor(n) !== n) return false;
  if (hasOrderFile() || opts.keepDay || opts.noResize) return false;
  var d = dayInfo();
  var shown = opts.perDay !== undefined && opts.perDay !== null && String(opts.perDay).trim() !== "" && isFinite(Number(opts.perDay))
    ? Math.round(Number(opts.perDay)) : d.n;
  return n !== shown;
}
// The number is looked at before any job or Meta Muse call, in the browser, so a number the floor cannot check
// is said at once, with the presses that fix it. Returns {level: "ok" | "note" | "stop", text, fixes: [{label, act}]}.
// opts: keepDay, perDay (the door's unsaved usual day), dirty (another answer changed in this door), noResize.
function ordersCheck(raw, opts) {
  opts = opts || {};
  var t = String(raw === undefined || raw === null ? "" : raw).trim();
  var n = t === "" ? NaN : Number(t);
  if (!isFinite(n) || n < 1 || n > 5000 || Math.floor(n) !== n) {
    return { level: "stop", text: "Type a whole number of orders from 1 to 5,000.", fixes: [] };
  }
  var cr = (S.bundle && S.bundle.calibration_result) || {};
  var rg = cr.out_range;
  var haveRange = !!rg && isFinite(Number(rg.lo)) && isFinite(Number(rg.hi)) && isFinite(Number(rg.due));
  var file = hasOrderFile();
  var day = dayInfo();
  var bcfg = (S.bundle && S.bundle.config) || {};
  var generated = !!(bcfg.orders && bcfg.orders.source === "synthetic");
  var aside = othersRemain(opts) ? { label: "Set my orders a day aside", act: "aside" } : null;
  var picks = { label: "Time 20 picks instead (about 15 min)", act: "time-picks" };
  // 2. The crew is the limit: the last day was a generated one, and the crew got out fewer than it was given.
  if (generated && !opts.dirty && haveRange && floorSame(false) && Number(rg.hi) < Number(rg.due) && 0.75 * n > Number(rg.hi)) {
    var f2 = [];
    if (aside) f2.push(aside);
    f2.push(picks);
    return { level: "stop", fixes: f2,
      text: "Your crew of " + crewText() + " got out at most " + fmtCount(rg.hi) + " orders a day even at the fastest picking speed we tried, so " +
        fmtCount(n) + " cannot be checked here." };
  }
  // 3. Saving makes this number the size of the simulated day.
  if (willResizeDay(t, opts)) {
    var sample = day.source === "uci_sam" || day.n === null;
    var first = sample ? "Your simulated day uses a sample shop's orders now."
      : "Your simulated day has " + fmtCount(opts.perDay !== undefined && opts.perDay !== null && isFinite(Number(opts.perDay)) && String(opts.perDay).trim() !== "" ? Number(opts.perDay) : day.n) + " orders now.";
    var text = first + " Saving makes it " + fmtCount(n) + ", so the check runs on your size of day. " +
      "If your crew clears them all, this number cannot tell how fast your pickers are. Timing 20 picks can (about 15 min)." +
      (n >= 1000 ? " A day this big takes some minutes to simulate." : "");
    var keptN = opts.perDay !== undefined && opts.perDay !== null && isFinite(Number(opts.perDay)) && String(opts.perDay).trim() !== "" ? Number(opts.perDay) : day.n;
    var kept = sample ? "Keep the sample shop's day" : "Keep " + fmtCount(keptN) + " orders a day";
    return { level: "note", text: text, fixes: [{ label: kept, act: "keep-day" }] };
  }
  // 4. The floor cannot fit it: the last day gets out between lo and hi at the speeds tried.
  if (!opts.dirty && haveRange && floorSame(true) && (0.75 * n > Number(rg.hi) || 1.25 * n < Number(rg.lo))) {
    var f4 = [];
    // Never the model's own number: it would be checked against itself.
    if (!file && (opts.keepDay || n !== day.n)) f4.push({ label: "My usual day is " + fmtCount(n) + " orders", act: "my-day" });
    if (aside) f4.push(aside);
    f4.push(picks);
    return { level: "stop", fixes: f4,
      text: "On this floor the simulated day gets out between " + fmtCount(rg.lo) + " and " + fmtCount(rg.hi) +
        " orders a day at the picking speeds we tried, so " + fmtCount(n) + " cannot be checked here." };
  }
  return okCheck();
}
// The finish time against the last check: never offers a model time. opts.resizing is true while the orders number beside
// it will resize the day, because the ranges are the old day's.
function finishCheck(raw, opts) {
  opts = opts || {};
  var P = global.OwnerFlow && global.OwnerFlow.parseClock;
  var t = String(raw === undefined || raw === null ? "" : raw).trim();
  var hhmm = typeof P === "function" ? P(t) : null;
  if (hhmm === null || hhmm === undefined) return { level: "stop", text: "Type a clock time, like 16:30 or 4:30 pm.", fixes: [] };
  if (opts.resizing || !floorSame(true) || builtStale()) return okCheck();
  var cr = (S.bundle && S.bundle.calibration_result) || {};
  var fr = cr.finish_range, out = cr.out_range;
  var lo = fr ? clockMin(fr.lo) : null, hi = fr ? clockMin(fr.hi) : null, m = clockMin(hhmm);
  if (lo === null || hi === null || m === null) return okCheck();
  if (m < lo - 30) {
    return { level: "stop", fixes: [{ label: "Set my finish time aside", act: "finish-aside" },
      { label: "Time 20 picks instead (about 15 min)", act: "time-picks" }],
      text: "On this floor the simulated day finishes between " + clockWords(fr.lo) + " and " + clockWords(fr.hi) +
        " at the picking speeds we tried, so " + clockWords(hhmm) + " cannot be checked here." };
  }
  if (m > hi + 30 && out && isFinite(Number(out.lo)) && isFinite(Number(out.due)) && Number(out.lo) >= Number(out.due)) {
    return { level: "note", fixes: [], text: "Your crew runs out of orders by about " + clockWords(fr.hi) + " on this floor, so a " +
      clockWords(hhmm) + " finish cannot be compared. It stays noted." };
  }
  return okCheck();
}

// The editor on the model card: the two numbers a check can fail on, changed where the owner is.
function fixHereOk() {
  return isOwnBundle() && !needBuild() && !S.building && !S.rechecking && (S.gate === "not_checked" || S.gate === "failed");
}
function focusSelect(id) {
  try {
    var el = document.getElementById(id);
    if (el) { el.focus(); if (el.select) el.select(); if (el.scrollIntoView) el.scrollIntoView({ block: "center" }); }
  } catch (e) { /* ignore */ }
}
function fixHereHtml() {
  var st = S.fixHere;
  if (!st) return "";
  var h = '<div class="owner-fix-card" role="group" aria-labelledby="owner-fix-h">';
  if (S.betterWhy) h += '<p id="owner-better-why" tabindex="-1" role="status">' + esc(S.betterWhy) + "</p>";
  h += '<h4 id="owner-fix-h">Change your numbers here</h4>';
  h += '<div class="owner-fix-field"><label for="owner-fix-orders">Orders you get out in a usual day</label>' +
    '<input type="number" id="owner-fix-orders" min="1" max="5000" step="1" inputmode="numeric" value="' + esc(st.orders) + '"></div>';
  h += '<div id="owner-fix-orders-check" class="owner-fix-check"></div>';
  h += '<div class="owner-fix-field"><label for="owner-fix-finish">Time picking usually finishes (like 16:30 or 4:30 pm)</label>' +
    '<input type="text" id="owner-fix-finish" autocomplete="off" value="' + esc(st.finish) + '"></div>';
  h += '<div id="owner-fix-finish-check" class="owner-fix-check"></div>';
  h += '<div class="owner-controls"><button type="button" id="owner-fix-save">Save and check again</button>' +
    '<button type="button" id="owner-fix-cancel">Cancel</button></div></div>';
  return h;
}
function fixCheckHtml(res, which) {
  if (!res || res.level === "ok" || !res.text) return "";
  var btns = (res.fixes || []).map(function (fx) {
    return '<button type="button" data-fix-act="' + esc(fx.act) + '" data-fix-for="' + which + '">' + esc(fx.label) + "</button>";
  }).join("");
  var row = btns ? '<div class="owner-fix-row">' + btns + "</div>" : "";
  if (res.level === "stop") return '<div class="owner-problem" role="alert"><p>' + esc(res.text) + "</p>" + row + "</div>";
  return '<p class="owner-note" role="status">' + esc(res.text) + "</p>" + row;
}
// Taking the orders number back leaves the day as it was sized.
function blankOrdersNote() {
  var d = dayInfo();
  if (d.source === "synthetic" && d.n !== null) return { level: "note", text: "Your simulated day stays at " + fmtCount(d.n) + " orders.", fixes: [] };
  return okCheck();
}
function drawFixChecks() {
  var st = S.fixHere;
  if (!st) return;
  var o = document.getElementById("owner-fix-orders"), f = document.getElementById("owner-fix-finish");
  if (o) st.orders = String(o.value);
  if (f) st.finish = String(f.value);
  var kd = keepDayNow();
  var oRes = st.orders.trim() === "" ? blankOrdersNote() : ordersCheck(st.orders, { keepDay: kd, finishLeft: st.finish.trim() !== "" });
  var fRes = st.finish.trim() === "" ? okCheck() : finishCheck(st.finish, { resizing: willResizeDay(st.orders, { keepDay: kd }) });
  [["owner-fix-orders-check", oRes, "orders"], ["owner-fix-finish-check", fRes, "finish"]].forEach(function (c) {
    var slot = document.getElementById(c[0]);
    if (!slot) return;
    slot.innerHTML = fixCheckHtml(c[1], c[2]);
    (slot.querySelectorAll("[data-fix-act]") || []).forEach(function (b) {
      b.addEventListener("click", function () { fixHerePress(b.getAttribute("data-fix-act")); });
    });
  });
  var sv = document.getElementById("owner-fix-save");
  var blocked = oRes.level === "stop" || fRes.level === "stop" || S.building || S.rechecking;
  if (sv) { sv.disabled = !!blocked; if (blocked) sv.setAttribute("disabled", ""); else if (sv.removeAttribute) sv.removeAttribute("disabled"); }
}
function fixHerePress(act) {
  if (S.building || S.rechecking) return;
  if (!S.state.given || typeof S.state.given !== "object") S.state.given = {};
  if (act === "keep-day") S.state.given.keep_day = true;
  else if (act === "my-day") delete S.state.given.keep_day;
  else if (act === "aside") { commitFixFields("orders"); setCapacityAside(); return; }
  else if (act === "finish-aside") { commitFixFields("finish"); setFinishAside(); return; }
  else if (act === "time-picks") { runAct("cal-stopwatch-instead"); return; }
  drawFixChecks();
}
function wireFixHere() {
  var st = S.fixHere;
  if (!st) return;
  var o = document.getElementById("owner-fix-orders"), f = document.getElementById("owner-fix-finish");
  var sv = document.getElementById("owner-fix-save"), cn = document.getElementById("owner-fix-cancel");
  if (o) o.addEventListener("input", drawFixChecks);
  if (f) f.addEventListener("input", drawFixChecks);
  if (sv) sv.addEventListener("click", saveFixHere);
  if (cn) cn.addEventListener("click", cancelFixHere);
  drawFixChecks();
  if (st.fresh) { st.fresh = false; focusSelect(st.focus === "finish" ? "owner-fix-finish" : "owner-fix-orders"); }
}
// The owner is on step 2 (a locked step, or the address of one, is not).
function onStep2() {
  var hs = parseInt(parseHash().q.screen || "", 10);
  return S.screen === 2 && (!hs || hs === 2);
}
function openFixHere(which) {
  if (S.building || S.rechecking) return;
  var cap = ownerCapacity();
  var fin = "";
  try { fin = S.state.answers.finish_time.value || ""; } catch (e0) { fin = ""; }
  S.fixHere = { focus: which, orders: cap === null ? "" : String(Math.round(cap)), finish: fin ? String(fin) : "", fresh: true };
  if (S.doorHere) { S.doorHost = null; S.doorNote = ""; S.doorId = null; S.doorHere = false; }
  if (!onStep2()) { go(2); return; }
  var slot = document.getElementById("owner-fix-here");
  if (!slot) { render(); return; }
  // Drawn into its slot: a redraw of the page would restart the day on the stage.
  var door = document.getElementById("owner-door-host"), cs = document.getElementById("owner-door-cancel-slot");
  if (door) door.innerHTML = "";
  if (cs) cs.innerHTML = "";
  slot.innerHTML = fixHereHtml();
  wireFixHere();
}
function cancelFixHere() {
  S.fixHere = null;
  S.betterWhy = "";
  var slot = document.getElementById("owner-fix-here");
  if (slot) slot.innerHTML = "";
}
// Writes what is typed in the editor into the owner's answers (a field that stops, or the one to skip, is left as it was).
// Each answer carries its kind, as the door writes it: a missing kind would turn the number into an unknown one.
function commitFixFields(skip) {
  var st = S.fixHere;
  if (!st) return;
  var o = document.getElementById("owner-fix-orders"), f = document.getElementById("owner-fix-finish");
  if (o) st.orders = String(o.value);
  if (f) st.finish = String(f.value);
  var kd = keepDayNow();
  var oBlank = st.orders.trim() === "", fBlank = st.finish.trim() === "";
  var a = normAnswers(S.state.answers) || defaultAnswers();
  if (!S.state.given || typeof S.state.given !== "object") S.state.given = {};
  if (skip !== "orders") {
    var oRes = oBlank ? okCheck() : ordersCheck(st.orders, { keepDay: kd, finishLeft: !fBlank });
    if (oRes.level !== "stop") {
      if (oBlank) { a.capacity = { metric: "orders_per_day", value: null, kind: "unknown" }; delete S.state.given.capacity_value; }
      else {
        var n = Math.round(Number(st.orders));
        a.capacity = { metric: "orders_per_day", value: n, kind: "rough" };
        S.state.given.capacity_value = n;
        if (willResizeDay(st.orders, { keepDay: kd })) sizeDay(n);
      }
    }
  }
  if (skip !== "finish") {
    var fRes = fBlank ? okCheck() : finishCheck(st.finish, { resizing: willResizeDay(st.orders, { keepDay: kd }) });
    if (fRes.level !== "stop") {
      if (fBlank) { a.finish_time = unknownNum(); delete S.state.given.finish_time; }
      else {
        var P = global.OwnerFlow && global.OwnerFlow.parseClock;
        var clock = typeof P === "function" ? P(st.finish) : st.finish;
        a.finish_time = { value: clock, kind: "rough" };
        S.state.given.finish_time = clock;
      }
    }
  }
  S.state.answers = a;
}
function saveFixHere() {
  if (S.building || S.rechecking || !S.fixHere) return;
  var st = S.fixHere;
  var o = document.getElementById("owner-fix-orders"), f = document.getElementById("owner-fix-finish");
  if (o) st.orders = String(o.value);
  if (f) st.finish = String(f.value);
  var kd = keepDayNow();
  var oRes = st.orders.trim() === "" ? okCheck() : ordersCheck(st.orders, { keepDay: kd, finishLeft: st.finish.trim() !== "" });
  var fRes = st.finish.trim() === "" ? okCheck() : finishCheck(st.finish, { resizing: willResizeDay(st.orders, { keepDay: kd }) });
  // A stop keeps Save off until it is cleared.
  if (oRes.level === "stop" || fRes.level === "stop") { drawFixChecks(); return; }
  commitFixFields(null);
  closeQuestionsDoor();
  S.fixHere = null;
  simulate({ early: true });
}

// The stopwatch door, mounted in the model card; Cancel closes it (and puts back what "instead" set aside).
function takeUndo() {
  var g = S.state.given || {};
  return { answers: copyJson(S.state.answers), capacity_value: g.capacity_value, finish_time: g.finish_time,
    hadCap: Object.prototype.hasOwnProperty.call(g, "capacity_value"), hadFin: Object.prototype.hasOwnProperty.call(g, "finish_time") };
}
function doorCancelHtml() {
  return '<div class="owner-controls"><button type="button" id="owner-door-cancel">Cancel</button></div>';
}
function betterWhyEl() {
  var p = document.createElement("p");
  p.id = "owner-better-why";
  p.setAttribute("tabindex", "-1");
  p.setAttribute("role", "status");
  p.textContent = S.betterWhy;
  return p;
}
function openDoorHere(opts) {
  S.fixHere = null;
  var s0 = document.getElementById("owner-fix-here");
  if (s0) s0.innerHTML = "";
  S.doorHost = null; S.doorNote = ""; S.doorId = null;
  S.doorHere = true;
  if (!onStep2()) go(2);
  openDoor("questions", opts);
  try {
    var slot = document.getElementById("owner-door-host");
    if (slot && S.betterWhy && slot.insertBefore) slot.insertBefore(betterWhyEl(), slot.firstChild);
  } catch (e0) { /* ignore */ }
  var cs = document.getElementById("owner-door-cancel-slot");
  if (cs) {
    cs.innerHTML = doorCancelHtml();
    var b = document.getElementById("owner-door-cancel");
    if (b) b.addEventListener("click", cancelDoorHere);
  }
}
function cancelDoorHere() {
  var u = S.doorUndo;
  S.doorUndo = null;
  S.doorHost = null; S.doorNote = ""; S.doorId = null; S.doorHere = false;
  S.betterWhy = "";
  if (u) {
    if (u.answers) S.state.answers = u.answers;
    if (!S.state.given || typeof S.state.given !== "object") S.state.given = {};
    if (u.hadCap) S.state.given.capacity_value = u.capacity_value; else delete S.state.given.capacity_value;
    if (u.hadFin) S.state.given.finish_time = u.finish_time; else delete S.state.given.finish_time;
  }
  var slot = document.getElementById("owner-door-host");
  if (slot) slot.innerHTML = "";
  var cs = document.getElementById("owner-door-cancel-slot");
  if (cs) cs.innerHTML = "";
  // A saved door may have drawn the page out of date; with the numbers back it is not, so it is drawn again.
  if (document.getElementById("owner-stale") && !builtStale()) render();
}

// A stopwatch shorter than a pick takes in the model asks one question instead of being thrown away.
function itemsQuestionShown() {
  if (!isOwnBundle() || !hasStopwatch() || stopwatchFits() || hasOrderFile()) return false;
  return !!S.state.stopwatch.measured_s_per_pick;
}
function itemsHtml() {
  if (!itemsQuestionShown()) return "";
  var h = '<div id="owner-pick-items" role="group" aria-labelledby="owner-pick-items-h">' +
    '<p id="owner-pick-items-h">How many items are in a usual pick?</p><div class="owner-pick-row">';
  [1, 2, 3, 5].forEach(function (n) { h += actBtn("pick-items", String(n), String(n)); });
  h += '<label class="owner-pick-field" for="owner-pick-items-n">or another number from 1 to 12</label>' +
    '<input type="number" id="owner-pick-items-n" min="1" max="12" step="1">' +
    '<button type="button" id="owner-pick-items-use">Use this number</button></div>' +
    '<p id="owner-pick-items-msg" role="status">' + esc(S.pickMsg) + "</p></div>";
  return h;
}
function pickMsg(t) {
  S.pickMsg = t;
  try { var el = document.getElementById("owner-pick-items-msg"); if (el) el.textContent = t; } catch (e) { /* ignore */ }
}
function pickUnit() {
  var unit = 3;
  try { if (typeof S.state.config.handling.pick_unit_s === "number") unit = S.state.config.handling.pick_unit_s; } catch (e) { /* default */ }
  return unit;
}
function setPickItems(arg) {
  if (S.building || S.rechecking) return;
  var t = String(arg === undefined || arg === null ? "" : arg).trim();
  var n = t === "" ? NaN : Number(t);
  if (!isFinite(n) || n < 1 || n > 12) { pickMsg("Type a number of items from 1 to 12."); return; }
  if (!hasStopwatch() || !S.state.stopwatch.measured_s_per_pick) return;
  var sw = S.state.stopwatch, per = Number(sw.measured_s_per_pick), unit = pickUnit();
  if (per - unit * n < 2 - 1e-9) {
    pickMsg("At " + fmtSec(n) + " items a pick your " + fmtSec(per) + " s is still shorter than the " + fmtSec(unit * n + 2) +
      " s the model needs (" + fmtSec(unit) + " s for each item and at least 2 s at the shelf), so it cannot be used. " +
      "Try a smaller number, or time 20 picks again.");
    return;
  }
  var cfg = S.state.config;
  if (!cfg.orders || typeof cfg.orders !== "object") cfg.orders = {};
  cfg.orders.units_per_line = n;
  if (!S.state.given || typeof S.state.given !== "object") S.state.given = {};
  S.state.given.units_per_line = n;
  var R = global.OwnerFlow && global.OwnerFlow.restopwatch;
  var sw2 = typeof R === "function" ? R(sw, cfg) : null;
  if (!sw2) {
    var shelf = Math.max(2, per - unit * n);
    sw2 = Object.assign({}, sw, { shelf_s_per_line: Math.round(shelf * 100) / 100, units_per_line: Math.round(n * 100) / 100, floored: per - unit * n < 2 });
  }
  S.state.stopwatch = sw2;
  S.pickMsg = "";
  closeQuestionsDoor();
  S.fixHere = null;
  simulate({ early: true });
}
function toItems() {
  if (!onStep2()) go(2);
  requestFocus('#owner-pick-items [data-act="pick-items"]');
}
function uncheckedHtml() {
  if (!acceptUnchecked()) return "";
  return '<div id="owner-unchecked"><p role="status">' + esc(UNCHECKED_WORDS) + '</p><div class="owner-controls">' +
    actBtn("go3", "Go on to Ask Meta Muse", null, 'id="owner-unchecked-go"') + "</div></div>";
}
// The best the day did, above the day it belongs to.
function bestHtml() {
  if (S.gate !== "failed" || builtStale()) return "";
  var cres = (S.bundle && S.bundle.calibration_result) || {};
  var best = cres.closest && cres.closest.text ? String(cres.closest.text) : "This is the closest we could get to your numbers.";
  // The day stays at a usual picking speed: a speed picked only to get near the number would hide every real gain.
  var used = Number(cres.knob && cres.knob.shelf_s_per_line), near = Number(cres.closest && cres.closest.shelf_s);
  var timed = !!cres.knob && cres.knob.source === "stopwatch";
  var pace = !timed && isFinite(used) && used > 0 && near > 0 && near !== used ? " The day below uses a usual picking speed, " + used + " s a line." : "";
  var rough = timed ? "Not checked against your numbers, so treat these figures as a rough guide." : ROUGH_WORDS;
  return '<div class="owner-card" id="owner-best" role="status"><p><span id="owner-closest">' + esc(best) + "</span>" + esc(pace) + " " + esc(rough) + "</p></div>";
}
function asideNoteHtml() {
  var h = "";
  if (asideCapActive()) h += '<p id="owner-aside-note">Your orders a day (' + esc(fmtCount(S.asideCap.n)) + ") is set aside: it could not be checked on this floor.</p>";
  if (asideFinishActive()) h += '<p id="owner-aside-finish">Your finish time (' + esc(clockWords(S.asideFinish.v)) + ") is set aside: it could not be compared on this floor.</p>";
  return h;
}
// The parts of the model card that need wiring after the page is drawn.
function wireModelCard(host) {
  var slot = host.querySelector("#owner-door-host");
  if (slot && S.doorHost && S.doorHere) {
    if (S.doorNote) slot.appendChild(doorNoteEl());
    slot.appendChild(S.doorHost);
    try { if (S.betterWhy && slot.insertBefore) slot.insertBefore(betterWhyEl(), slot.firstChild); } catch (e0) { /* ignore */ }
    if (S.doorFocus && S.doorFocus.until > Date.now()) focusDoor(S.doorHost);
  }
  var cancel = host.querySelector("#owner-door-cancel");
  if (cancel) cancel.addEventListener("click", cancelDoorHere);
  wireFixHere();
  var use = host.querySelector("#owner-pick-items-use");
  if (use) use.addEventListener("click", function () {
    var inp = host.querySelector("#owner-pick-items-n");
    setPickItems(inp ? inp.value : "");
  });
}
function openLineCount() {
  var open = 0;
  try {
    ((S.bundle.current_way && S.bundle.current_way.lines) || []).forEach(function (ln) { if (ln && !ln.confirmed) open += 1; });
  } catch (e) { /* ignore */ }
  return open;
}
// What stops Muse from being asked yet, in the order the owner can fix it.
function museBlockers() {
  var out = [];
  if (builtStale()) {
    out.push({ id: "stale", text: stuckFailing() ? "The last simulation stopped, so look at what it says first" : STR.en.recheck_changes });
    return out;
  }
  // A model that did not pass never stops Ask: only the lines of how the owner works are left to confirm.
  if (S.gate !== "checked" && S.gate !== "partly_checked" && !acceptUnchecked()) {
    out.push({ id: "gate", text: gateText(),
      why: finishVariant() ? "tell us when picking usually finishes. Type it below" : "" });
  }
  var open = openLineCount();
  if (open > 0) out.push({ id: "lines", text: "Confirm the " + open + (open === 1 ? " line" : " lines") + " of how you work today, just below" });
  return out;
}
// What the Make it better card says when a number is still missing: never asks again for one that is given.
function gateText() {
  if (itemsQuestionShown()) return "Your stopwatch time needs one more answer";
  if (capacityGiven() && finishGiven()) return "Add a stopwatch time for one pick";
  if (capacityGiven()) return "Add one number you know (a stopwatch time for one pick, or when picking usually finishes)";
  return "Add one number you know (a stopwatch time for one pick, or how many orders you finish a day)";
}
var UNCHECKED_WORDS = "Meta Muse will work from the picking speed the simulated day used. Your results will say they were not checked against your numbers.";
var ROUGH_WORDS = "Not checked against your numbers: the picking speed is assumed, so treat these figures as a rough guide.";
// The presses that clear one blocker: [{act, label}].
function blockerActs(bk) {
  if (bk.id === "stale") {
    return stuckFailing() ? [{ act: "to-failed", label: "See what stopped the last simulation" }] : [{ act: "recheck", label: bk.text }];
  }
  if (bk.id === "gate") {
    var gs = calButtons(false);
    if (itemsQuestionShown()) gs = [{ act: "to-items", label: "Answer how many items are in a usual pick" }].concat(gs);
    return gs;
  }
  if (bk.id === "lines") return [{ act: "lines-focus", label: bk.text }];
  return [];
}
function blockerBtnHtml(a) {
  var re = a.act === "recheck";
  return actBtn(a.act, a.label, null, re ? 'class="owner-recheck"' + (S.rechecking ? " disabled" : "") : "");
}
// Every press that would clear what stops Muse, for steps 3 to 5 and the locked-step line: [{act, label}].
function blockerButtons(skipLines) {
  var out = [];
  museBlockers().forEach(function (bk) {
    if (skipLines && bk.id === "lines") return;
    blockerActs(bk).forEach(function (a) { out.push(a); });
  });
  return out;
}
function fixBlocker(id) {
  var bk = museBlockers().filter(function (x) { return x.id === id; })[0];
  if (!bk) return;
  var acts = blockerActs(bk);
  var act = doorAct(bk) || (acts[0] && acts[0].act);
  if (act) runAct(act);
}
// The first press of a blocker that opens the questions door on a number. A goal press or fixBlocker uses it, so
// neither ever sets the owner's numbers aside or starts a job by itself.
var DOOR_ACTS = ["cal-capacity", "cal-finish", "cal-stopwatch", "cal-stopwatch-instead", "to-items"];
function doorAct(bk) {
  var a = blockerActs(bk).filter(function (x) { return DOOR_ACTS.indexOf(x.act) >= 0; })[0];
  return a ? a.act : null;
}
function blockedActsHtml() {
  var h = "";
  if (needBuild()) {
    h = ownDone("floor") ? actBtn("simulate", "Simulate my floor", null, 'class="owner-blocker-btn"') : floorDoorBtns();
  } else {
    blockerButtons(false).forEach(function (a) { h += blockerBtnHtml(a); });
  }
  return h ? '<div class="owner-controls" id="owner-blocked-acts">' + h + "</div>" : "";
}
function goalButtons() {
  var R = global.OwnerResults;
  return R && typeof R.goals === "function" ? R.goals() : [];
}
function betterCardHtml() {
  var blockers = museBlockers();
  var goals = goalButtons();
  var h = '<div class="owner-card" id="owner-better-card"><h3>Make it better</h3>' +
    "<p>Want to make it better? Pick what to improve:</p>";
  if (blockers.length) {
    h += '<p id="owner-better-blocked" role="status">One step before Meta Muse can start:</p>';
    blockers.forEach(function (bk) {
      var btns = blockerActs(bk).map(blockerBtnHtml).join("");
      // The model check has a line above its two buttons; the other blockers are the button's own words.
      if (bk.id === "gate") h += '<p class="owner-blocker-line">' + esc(bk.text) + '</p><div class="owner-controls">' + btns + "</div>";
      else h += '<div class="owner-controls">' + btns + "</div>";
    });
    h += '<span class="muted owner-recheck-status" role="status">' + esc(S.rechecking ? S.jobNote : "") + "</span>";
  }
  h += '<div class="owner-controls" id="owner-better-goals">';
  goals.forEach(function (g) {
    h += '<button data-better-goal="' + esc(g.id) + '" aria-pressed="' + (S.pickedGoal === g.id ? "true" : "false") + '">' + esc(g.label) + "</button>";
  });
  h += "</div>";
  if (S.pickedGoal) {
    var pg = goals.filter(function (g) { return g.id === S.pickedGoal; })[0];
    var name = pg ? pg.label : S.pickedGoal;
    h += '<p id="owner-better-picked" role="status">You picked: ' + esc(name) + "." +
      (blockers.length ? " Do the steps above first, then go on." : "") + "</p>";
    if (!blockers.length) h += '<div class="owner-controls"><button id="owner-better-go">Go on to step 3 with this goal</button></div>';
  }
  return h + "</div>";
}
function scrollToCard(id) {
  try {
    var el = document.getElementById(id);
    if (el) { el.setAttribute("tabindex", "-1"); el.focus(); el.scrollIntoView({ block: "start" }); }
  } catch (e) { /* ignore */ }
}
function pickGoal(id) {
  var R = global.OwnerResults;
  if (R && typeof R.setGoal === "function") R.setGoal(id);
  S.pickedGoal = id;
  var blockers = museBlockers();
  if (blockers.length) {
    var pg = goalButtons().filter(function (g) { return g.id === id; })[0];
    var bk = blockers[0];
    render();
    if (bk.id === "gate") {
      // The door opens on the exact field; saving runs the model check and lands the owner back on step 2.
      S.betterWhy = "You picked " + (pg ? pg.label : id) + ". Before Meta Muse can be asked: " +
        (bk.why || bk.text.charAt(0).toLowerCase() + bk.text.slice(1)) +
        ". Saving runs the model check.";
      var da = doorAct(bk);
      if (da) runAct(da);
      try { var wc = document.getElementById("owner-better-why"); if (wc) wc.scrollIntoView({ block: "start" }); } catch (e) { /* ignore */ }
    } else if (bk.id === "lines") {
      focusFirstOpenLine();
    } else {
      requestFocus('[data-act="recheck"], [data-act="to-failed"]');
    }
    return;
  }
  go(3);
}
function setConfirmed(id, val) {
  var hit = null;
  ((S.bundle && S.bundle.current_way && S.bundle.current_way.lines) || []).forEach(function (ln) {
    if (ln && (ln.id || "") === id) { ln.confirmed = !!val; hit = ln; }
  });
  // The job reads the flag from the config, so keep the config in step with the tick.
  [S.state.config, S.bundle && S.bundle.config].forEach(function (cfg) {
    if (cfg && cfg.rules && cfg.rules[id] && typeof cfg.rules[id] === "object") cfg.rules[id].confirmed = !!val;
  });
  return hit;
}
// The owner's own press says these lines are how they work; nothing is ticked without it. Returns how many were ticked.
function confirmLines(ids) {
  if (!isOwnBundle() || !S.bundle || !S.bundle.current_way) return 0;
  var n = 0;
  (S.bundle.current_way.lines || []).forEach(function (ln) {
    if (!ln || ln.confirmed) return;
    if (ids && ids.indexOf(ln.id) < 0) return;
    setConfirmed(ln.id, true);
    n += 1;
  });
  return n;
}
function lineById(id) {
  var hit = null;
  ((S.bundle && S.bundle.current_way && S.bundle.current_way.lines) || []).forEach(function (ln) { if (ln && (ln.id || "") === id) hit = ln; });
  return hit;
}
function syncLineBoxes() {
  if (!S.root) return;
  (S.root.querySelectorAll("input[data-confirm]") || []).forEach(function (c) {
    var ln = lineById(c.getAttribute("data-confirm"));
    if (!ln) return;
    c.checked = !!ln.confirmed;
    var cell = c.closest ? c.closest("td") : null;
    var bd = cell ? cell.querySelector(".owner-badge") : null;
    if (bd) bd.textContent = badgeText(ln);
  });
}
function confirmAllHtml() {
  if (!isOwnBundle()) return "";
  var n = openLineCount();
  if (n < 2) return "";
  var total = ((S.bundle.current_way && S.bundle.current_way.lines) || []).length;
  var words = n === total ? "All " + n + " lines below are how we work today" : "The " + n + " unconfirmed lines below are how we work today";
  return "<p>" + actBtn("confirm-all", words, null, 'id="owner-confirm-all"') + "</p>";
}
// Once nothing stops Muse and a goal is picked, the way on sits right under the current-way card.
function currentGoHtml() {
  if (!S.pickedGoal || museBlockers().length) return "";
  var pg = goalButtons().filter(function (g) { return g.id === S.pickedGoal; })[0];
  return '<div class="owner-controls">' + actBtn("go3", "Go on to step 3 with " + (pg ? pg.label : S.pickedGoal), null, 'id="owner-current-go-btn"') + "</div>";
}
function refreshCurrent(host, focusGo) {
  try {
    var a = host.querySelector("#owner-confirm-all-slot");
    if (a) a.innerHTML = confirmAllHtml();
    var g = host.querySelector("#owner-current-go-slot");
    if (g) {
      var before = g.innerHTML;
      g.innerHTML = currentGoHtml();
      if (focusGo && !before && g.innerHTML) { var btn = g.querySelector("button"); if (btn) btn.focus(); }
    }
    wireActs(host);
  } catch (e) { /* ignore */ }
}
function confirmAllPressed() {
  if (!confirmLines()) return;
  syncLineBoxes();
  if (S.root) { refreshBetter(S.root); refreshCurrent(S.root, true); }
}
// A tick on a line changes what is left to do before Muse can be asked.
function refreshBetter(host) {
  try {
    var card = host.querySelector("#owner-better-card");
    if (!card) return;
    card.outerHTML = betterCardHtml();
    wireBetter(host);
  } catch (e) { /* ignore */ }
}
function wireBetter(host) {
  host.querySelectorAll("[data-better-goal]").forEach(function (btn) {
    btn.addEventListener("click", function () { pickGoal(btn.getAttribute("data-better-goal")); });
  });
  var go3 = host.querySelector("#owner-better-go");
  if (go3) go3.addEventListener("click", function () { goStep3(); });
  wireActs(host);
}
var DAY_END_PROMPT = "Want to make it better? Pick what to improve \u2193";
function showDayEndPrompt() {
  try {
    var el = document.getElementById("owner-better-prompt");
    if (el) el.textContent = DAY_END_PROMPT;
  } catch (e) { /* ignore */ }
}
function calNumberById(cres, id) {
  var hit = null;
  ((cres && cres.numbers) || []).forEach(function (n) { if (n && n.id === id) hit = n; });
  return hit;
}
// A finish the simulated day never reaches: said in plain words, with no cross, so it is not read as a failure.
function calNotedHtml(n) {
  var t = n.note ? String(n.note) : "Your finish cannot be compared with the simulated day. It stays noted.";
  return '<p id="owner-cal-noted" class="owner-cal-line">' + esc(t) + "</p>";
}
// An orders-a-day number the size of the simulated day: the model agrees with itself, so it checks nothing.
function calSizedHtml(n, mv, ov, label) {
  return '<p class="owner-cal-line owner-cal-sized">Model: ' + esc(mv) + " \u00B7 You: about " + esc(ov) + " \u2014 " + esc(label) +
    " (the size of your simulated day, so it cannot check the picking speed)</p>";
}
function renderScreen2(host) {
  var b = S.bundle;
  if (S.building) { stopAuto(); host.innerHTML = waitingHtml(); paintWaiting(); return; }
  if (!b) { host.innerHTML = "<p>Loading your floor.</p>"; return; }
  if (needBuild()) {
    host.innerHTML = emptyHtml();
    wireEmpty(host);
    return;
  }
  var h = "";
  if (S.simFailed && S.buildError) {
    h += '<div class="owner-card" id="owner-sim-failed" role="alert"><h3>The simulation of your floor stopped</h3>' +
      '<p id="owner-sim-error"' + (S.buildErrorRaw ? ' data-raw="' + esc(S.buildErrorRaw) + '"' : "") + ">" +
      esc(S.buildError) + "</p>" + fitFixHtml() +
      '<p class="muted">The day below is the one simulated before.</p>' +
      '<div class="owner-controls"><button id="owner-try-again">Try again</button></div></div>';
  }
  var stale = builtStale();
  // A run that stopped for a reason a second run would meet again says so above; the stale card would only re-run it.
  if (stale && !stuckFailing()) {
    h += '<div class="owner-card" id="owner-stale" role="status"><p>' + esc(STR.en.stale) + "</p></div>";
    h += '<div class="owner-controls"><button id="owner-recheck" class="owner-recheck" data-act="recheck"' +
      (S.rechecking ? " disabled" : "") + ">" + esc(STR.en.recheck) + '</button><span class="muted owner-recheck-status" role="status">' +
      esc(S.rechecking ? S.jobNote : "") + "</span></div>";
  }
  h += bestHtml();
  h += '<div class="owner-card" id="owner-watch-card"><h3>' + esc(STR.en.watch) + "</h3>";
  h += '<p id="owner-scene" class="muted"></p><div class="owner-stage" id="owner-stage"></div>';
  h += '<div id="owner-bar-host"></div>';
  h += '<p id="owner-better-prompt" role="status">' + esc(S.dayEnded ? DAY_END_PROMPT : "") + "</p></div>";
  h += betterCardHtml();
  h += '<div class="owner-card" id="owner-current-card"><h3>Your current way</h3>';
  h += '<div id="owner-confirm-all-slot">' + confirmAllHtml() + "</div>";
  var lines = (b.current_way && b.current_way.lines) || [];
  h += '<table class="owner-lines"><tbody>';
  lines.forEach(function (ln, i) {
    var badge = badgeText(ln);
    var label = (ln.label && ln.label.en) || ln.id;
    h += "<tr><td>" + esc(label) + "</td><td>";
    if (ln.options && ln.options.length >= 2 && isOwnBundle()) {
      h += '<select data-rule="' + esc(ln.id || ("r" + i)) + '">';
      ln.options.forEach(function (o) {
        h += '<option value="' + esc(o.value) + '"' + (o.value === ln.value ? " selected" : "") + ">" +
          esc((o.text && o.text.en) || o.value) + "</option>";
      });
      h += "</select>";
    } else {
      var one = ln.options && ln.options.length === 1 ? ln.options[0] : null;
      h += esc((ln.text && ln.text.en) || (one && one.text && one.text.en) || ln.value || "");
    }
    h += ' <span class="owner-badge">' + esc(badge) + "</span>";
    h += ' <label><input type="checkbox" data-confirm="' + esc(ln.id || ("r" + i)) + '"' +
      (ln.confirmed ? " checked" : "") + "> That\u2019s how we work</label>";
    if (isOwnBundle() && LINE_FIELDS[ln.id]) h += " " + actBtn("line-change", "Change", ln.id, 'class="owner-line-change"');
    h += "</td></tr>";
  });
  var infos = (b.current_way && b.current_way.info) || [];
  infos.forEach(function (inf) {
    h += "<tr><td>" + esc((inf.label && inf.label.en) || inf.id) + "</td><td>" +
      esc((inf.text && inf.text.en) || "") + "</td></tr>";
  });
  var money = (b.current_way && b.current_way.money) || [];
  money.forEach(function (m) {
    var v = moneyRowText(b, m);
    var mlabel = (m.label && m.label.en) || m.id;
    h += "<tr><td>" + esc(mlabel) + "</td><td>" + esc(v) + "</td></tr>";
  });
  h += "</tbody></table>";
  if (money.length) h += '<div class="owner-controls"><button id="owner-money-change">Change</button></div>';
  var help = moneyHelp(money);
  if (help) h += '<p class="muted" id="owner-money-help">' + esc(help) + "</p>";
  h += "</div>";
  h += '<div id="owner-current-go-slot">' + currentGoHtml() + "</div>";
  h += '<div class="owner-card" id="owner-model-card"><h3>Model check</h3>';
  // A check that did not pass is not an alarm: it wears the calm badge, and the closest result sits above the day.
  var badgeClass = S.gate === "failed" ? "gate-not_checked" : "gate-" + S.gate;
  h += '<p><span class="gate-badge ' + esc(badgeClass) + '">' + esc(gateWord()) + "</span></p>";
  var cal = b.calibration || {};
  var cres = b.calibration_result || {};
  var sentence = "";
  try { sentence = (cres.sentences && cres.sentences[0] && cres.sentences[0].text) || ""; } catch (e) { sentence = ""; }
  // The best the day did, always there on a check that did not pass (not while the model is out of date).
  var closest = (S.gate === "not_checked" && !stale && cres.closest && cres.closest.text) ? String(cres.closest.text) : "";
  if (S.gate === "failed" && !stale) sentence = "";
  if (sentence) h += '<p id="owner-cal-sentence">' + esc(plainCalSentence(sentence)) +
    (closest ? ' <span id="owner-closest">' + esc(closest) + "</span>" : "") + "</p>";
  else if (cal.note && cal.note.en && S.gate !== "failed") h += "<p>" + esc(cal.note.en) + "</p>";
  var swShort = swShortText();
  if (swShort) h += '<p id="owner-sw-short">' + esc(swShort) + "</p>";
  h += itemsHtml();
  h += asideNoteHtml();
  // the stopwatch sentence suggests the order file: the card always has that press then
  var fileTold = swShort.indexOf("Load your order file") >= 0;
  if (S.gate === "not_checked" || S.gate === "failed") {
    var cbs = calButtons(S.gate === "failed");
    if (fileTold && !cbs.some(function (c) { return c.act === "load-orders"; })) cbs.push({ act: "load-orders", label: "Load my order file" });
    h += '<div class="owner-controls">' + cbs.map(function (c) {
      return '<button id="' + CAL_BTN_IDS[c.act] + '" data-act="' + c.act + '">' + esc(c.label) + "</button>";
    }).join("") + "</div>";
  } else if (fileTold) {
    h += '<div class="owner-controls"><button id="owner-fix-orders" data-act="load-orders">Load my order file</button></div>';
  }
  h += uncheckedHtml();
  h += '<div id="owner-fix-here">' + fixHereHtml() + "</div>";
  h += '<div id="owner-door-host"></div><div id="owner-door-cancel-slot">' + (S.doorHere ? doorCancelHtml() : "") + "</div>";
  var calLines = Array.isArray(cal.lines) ? cal.lines : [];
  var haveOwnerLines = calLines.some(function (ln) { return ln && ln.owner; });
  if (!haveOwnerLines && Array.isArray(cres.numbers)) {
    // Older bundle without formatted lines: the numbers the owner gave, next to what the model says.
    cres.numbers.forEach(function (n) {
      if (!n || n.owner === null || n.owner === undefined) return;
      var label = (n.id === "capacity" && LEGACY_LABELS[n.metric]) || LEGACY_LABELS[n.id] || NUM_LABELS[n.id] || n.id;
      // A finish the day never reaches is noted, not failed: no cross. A number the size of the day checks nothing.
      if (n.noted) { h += calNotedHtml(n); return; }
      if (n.sized && !n.binding) { h += calSizedHtml(n, legacyNum(n.model, n.id), legacyNum(n.owner, n.id), label); return; }
      var mark = n.passed ? " \u2713" : (S.gate === "failed" ? "" : " \u2717");
      var tag = (n.passed && !n.binding) ? " matches at any speed" : "";
      h += '<p class="owner-cal-line">Model: ' + esc(legacyNum(n.model, n.id)) + " \u00B7 You: about " + esc(legacyNum(n.owner, n.id)) +
        esc(mark) + esc(tag) + " \u2014 " + esc(label) + "</p>";
    });
  } else {
    // One line format: "Model: X \u00B7 You: about Y \u2713 \u2014 label"; every value is a bundle number.
    calLines.forEach(function (ln) {
      if (!ln) return;
      var label = (ln.label && ln.label.en) || ln.id;
      var mv = numText(b, ln.model);
      var ov = ln.owner ? numText(b, ln.owner) : null;
      if (mv === "n/a" && (ov === null || ov === "n/a")) return;
      // The lines of the bundle do not carry what the check noted: the check's own numbers do.
      var cnum = calNumberById(cres, ln.id === "misses" ? "misses_per_week" : ln.id);
      if (cnum && cnum.noted) { h += calNotedHtml(cnum); return; }
      if (cnum && cnum.sized && !cnum.binding) { h += calSizedHtml(cnum, mv, ov, label); return; }
      var mark = ln.passed ? " \u2713" : (S.gate === "failed" ? "" : " \u2717");
      var tag = (ln.passed && !ln.binding) ? " matches at any speed" : "";
      if (ln.owner) h += '<p class="owner-cal-line">Model: ' + esc(mv) + " \u00B7 You: about " + esc(ov) + esc(mark) + esc(tag) + " \u2014 " + esc(label) + "</p>";
      else h += '<p class="owner-cal-line">Model: ' + esc(mv) + esc(mark) + esc(tag) + " \u2014 " + esc(label) + "</p>";
    });
  }
  var fit = fitLine(b);
  if (fit) h += '<p id="owner-fit-line">' + esc(fit) + "</p>";
  // The stopwatch the build used, in the door's words; none once the inputs moved on.
  try {
    var usedSw = (!stale && isOwnBundle()) ? S.builtStopwatch : null;
    var swLine = global.OwnerFlow && global.OwnerFlow.stopwatchLine;
    if (usedSw && usedSw.measured_s_per_pick && typeof swLine === "function") {
      h += '<p id="owner-stopwatch-line">' + esc(swLine(usedSw)) + "</p>";
    }
  } catch (e) { /* ignore */ }
  try {
    if (b.numbers && b.numbers.walking_share) {
      h += "<p>Walking share: " + esc(b.numbers.walking_share.text || "") + "</p>";
    }
  } catch (e) { /* ignore */ }
  h += "<p>What we assumed</p><ul>";
  ((cal.assumptions) || []).forEach(function (a) { h += "<li>" + esc(a.en || "") + "</li>"; });
  var upl = Number(S.state.given && S.state.given.units_per_line);
  if (isFinite(upl) && upl >= 1 && !hasOrderFile()) h += "<li>Items in a usual pick: " + esc(fmtSec(upl)) + " (yours)</li>";
  h += "</ul>";
  // A stopped simulation is told once, in the card above, with its fixes.
  if (S.buildError && !simFailedShown()) {
    h += '<p id="owner-build-error" role="alert"' + (S.buildErrorRaw ? ' data-raw="' + esc(S.buildErrorRaw) + '"' : "") + ">" +
      esc(S.buildError) + "</p>" + fitFixHtml() + actBtn("try-again", "Try again");
  }
  h += "</div>";
  h += '<div class="owner-card" id="owner-views-card"><h3>Look at the day another way</h3><div class="owner-views" role="tablist">';
  VIEW_TABS.forEach(function (v, i) {
    h += '<button class="owner-view-tab" role="tab" data-view="' + i + '">' + esc(v) + "</button>";
  });
  h += "</div><div id=\"owner-view-out\" aria-live=\"polite\"></div></div>";
  host.innerHTML = h;
  wireScreen2(host);
}
// The scene card on screen 2 plays by timers; any press on the control bar cancels them.
var autoTimers = [];
function stopAuto() {
  autoTimers.forEach(function (id) { clearTimeout(id); });
  autoTimers = [];
}
function autoLater(fn, ms) { autoTimers.push(setTimeout(fn, ms)); }
function wireScreen2(host) {
  wireFitFix(host);
  wireModelCard(host);
  var again = host.querySelector("#owner-try-again");
  if (again) again.addEventListener("click", function () { return simulate({ early: true }); });
  var b = S.bundle;
  host.querySelectorAll("[data-rule]").forEach(function (sel) {
    sel.addEventListener("change", function () { setRule(sel.getAttribute("data-rule"), sel.value); });
  });
  host.querySelectorAll("[data-confirm]").forEach(function (c) {
    c.addEventListener("change", function () {
      try {
        var id = c.getAttribute("data-confirm");
        var ln = setConfirmed(id, !!c.checked);
        var cell = c.closest("td");
        var bd = cell ? cell.querySelector(".owner-badge") : null;
        if (bd && ln) bd.textContent = badgeText(ln);
      } catch (e) { /* ignore */ }
      refreshBetter(host);
      refreshCurrent(host, true);
    });
  });
  wireBetter(host);
  var moneyBtn = host.querySelector("#owner-money-change");
  if (moneyBtn) moneyBtn.addEventListener("click", function () { fixDoor("questions", "crew_money", { focus: "wage_per_hour" }); });
  var stageEl = host.querySelector("#owner-stage");
  var scene = host.querySelector("#owner-scene");
  var orders = numText(b, "n_orders_today");
  var pickers = numText(b, "n_pickers");
  var truck = numText(b, "cutoff_clock");
  var day = (b.day) || {};
  var startMin = day.start_min !== undefined ? day.start_min : 420;
  var startT = 0;
  try {
    if (global.OwnerStage) {
      if (S.stage) { try { S.stage.destroy(); } catch (e) {} }
      S.stage = global.OwnerStage.create(stageEl, b, { way: "cur", view: null });
      // The truck-cutoff pause would hold the clock for good here, so the day never reached its end.
      try { if (S.stage && S.stage.ctl) S.stage.ctl._freeze = false; } catch (e) { /* ignore */ }
    }
  } catch (e) { /* ignore */ }
  // "Back to 7 am" is minute 0 of the stage's clock: the stage counts minutes from its own clock start.
  try {
    var tl0 = S.stage && S.stage.timeline ? S.stage.timeline() : null;
    startT = tl0 ? Math.max(0, startMin - tl0.clock0) : 0;
  } catch (e) { /* ignore */ }
  // The scene card plays on its own; the first press on the control bar takes over and stops it.
  stopAuto();
  var barHost = host.querySelector("#owner-bar-host");
  if (barHost && S.stage && S.stage.mountBar) {
    try {
      S.stage.mountBar(barHost, { ids: { play: "owner-play", skip: "owner-skip" }, onUser: stopAuto,
        width: stageEl ? stageEl.clientWidth : 0 });
    } catch (e) { /* ignore */ }
  }
  function sceneCard() {
    if (scene) scene.textContent = "Your day \u00B7 " + orders + " orders \u00B7 " + pickers +
      " pickers \u00B7 ready for the truck by " + truck;
    if (S.stage && S.stage.play) S.stage.play(8);
    autoLater(function () {
      if (scene) scene.textContent = "Following one order at \u00D730";
      if (S.stage && S.stage.play) S.stage.play(30);
      autoLater(function () {
        if (scene) scene.textContent = "Back to 7 am, then the whole day at \u00D71800";
        try { if (S.stage && S.stage.seekMin) S.stage.seekMin(startT); } catch (e) {}
        if (S.stage && S.stage.play) S.stage.play(1800);
      }, 1200);
    }, 1500);
  }
  if (scene) sceneCard();
  var skip = host.querySelector("#owner-skip");
  if (skip) skip.addEventListener("click", function () {
    S.dayEnded = true;
    showDayEndPrompt();
  });
  if (S.stage && S.stage.on) {
    try {
      S.stage.on("end", function () {
        S.dayEnded = true;
        showDayEndPrompt();
      });
    } catch (e) { /* ignore */ }
  }
  // No drawing of the day: four tabs would do nothing, so say so and offer the reload.
  if (!S.stage) {
    var vc = host.querySelector("#owner-views-card");
    if (vc) vc.innerHTML = "<h3>Look at the day another way</h3><p id=\"owner-no-stage\" role=\"status\">The day could not be drawn.</p>" +
      actBtn("reload", "Reload the page");
  }
  host.querySelectorAll(".owner-view-tab").forEach(function (t) {
    t.addEventListener("click", function () {
      // A press before the day has played out skips to its end first, so the tab always shows its view at once.
      stopAuto();
      if (!S.dayEnded && S.stage && S.stage.skipToEnd) {
        try { S.stage.skipToEnd(); } catch (e) { /* ignore */ }
        S.dayEnded = true;
        showDayEndPrompt();
      }
      var names = ["spaghetti", "follow", "daybars", "floormap"];
      var idx = parseInt(t.getAttribute("data-view"), 10) || 0;
      var out = host.querySelector("#owner-view-out");
      if (out) out.textContent = "YOUR WAY \u00B7 " + VIEW_TABS[idx];
      try { if (S.stage) S.stage.setView(names[idx]); } catch (e) {}
    });
  });
}
function moneyBannerHtml() {
  return '<div class="owner-card" id="owner-money-stale" role="status"><p>' + esc(STR.en.money_stale) + "</p>" +
    '<div class="owner-controls"><button id="owner-money-to-step1">Go to step 1</button></div></div>';
}
function wireBanner() {
  var bb = S.root.querySelector("#owner-money-to-step1");
  if (bb) bb.addEventListener("click", function () { go(1); });
}
function render() {
  if (!S.root) return;
  var p = parseHash();
  var scr = parseInt(p.q.screen || "", 10);
  S.screen = (scr >= 1 && scr <= 5) ? scr : S.screen;
  if (p.q.story && !S.bundle) S.storyId = p.q.story;
  if (p.q.view) S.view = p.q.view;
  if (p.q.way) S.way = p.q.way;
  var blocked = (!gateOk() && S.screen >= 3);
  var h = stepperHtml() + ribbonHtml() + disclosureHtml();
  if (blocked) {
    // The step the owner asked for is remembered, so the way on is offered once the model check passes.
    S.wantScreen = S.screen;
    S.screen = 2;
    if (moneyOnlyStale()) h += moneyBannerHtml();
    h += '<p id="owner-blocked">' + esc(needBuild() ? "Simulate your floor on step 2 first." :
      (builtStale() ? STR.en.blocked_stale : STR.en.blocked)) + "</p>" + blockedActsHtml();
    h += '<div id="owner-screen"></div>';
    S.root.innerHTML = h;
    wireStepper();
    wireBanner();
    renderScreen2(S.root.querySelector("#owner-screen"));
    wireActs(S.root);
    applyFocusReq();
    return;
  }
  if (S.screen >= 3) S.wantScreen = 0;
  if (S.screen === 2 && S.wantScreen >= 3 && gateOk()) {
    h += '<div class="owner-controls" id="owner-go-on"><span role="status">' +
      (acceptUnchecked() ? "Meta Muse can be asked." : "The model check is done.") + "</span>" +
      actBtn("go-want", "Go on to step " + S.wantScreen) + "</div>";
  }
  // Steps 2 to 5 say so when the money lines were computed with settings the owner has since changed.
  if (S.screen >= 2 && moneyOnlyStale()) h += moneyBannerHtml();
  h += '<div id="owner-screen"></div>';
  S.root.innerHTML = h;
  wireStepper();
  wireBanner();
  var host = S.root.querySelector("#owner-screen");
  if (S.screen === 1) {
    renderScreen1(host);
  }
  else if (S.screen === 2) renderScreen2(host);
  else {
    var spec = screens[S.screen];
    if (spec && typeof spec.mount === "function") {
      try {
        spec.mount(host, { bundle: S.bundle, stage: function (el, o) {
          return global.OwnerStage ? global.OwnerStage.create(el, S.bundle, o) : null;
        }, go: go, choose: function (id) { S.chosen = id; }, chosen: chosen });
      } catch (e) { host.textContent = "Not available in this build"; }
    } else {
      host.innerHTML = '<p class="muted">Steps 3 to 5 are locked until the model check passes.</p>';
    }
    if (spec && typeof spec.onBundle === "function") {
      try { spec.onBundle(S.bundle); } catch (e) { /* ignore */ }
    }
  }
  wireActs(S.root);
  applyFocusReq();
}
function wireStepper() {
  S.root.querySelectorAll(".owner-step").forEach(function (b) {
    b.addEventListener("click", function () {
      var n = parseInt(b.getAttribute("data-screen"), 10) || 1;
      go(n);
    });
  });
}
function go(n) {
  S.screen = n;
  if (n !== 2) S.betterWhy = "";
  // Locked steps put the focus on the first press that unlocks them.
  if (n >= 3 && !gateOk()) requestFocus("#owner-blocked-acts button");
  try {
    location.hash = "#owner?story=" + encodeURIComponent(S.storyId) + "&screen=" + n;
  } catch (e) { /* ignore */ }
  render();
}
function onShow() { render(); }
async function init() {
  if (S.inited) return;
  S.inited = true;
  var root = document.getElementById("owner-root");
  if (!root) return;
  S.root = root;
  var p = parseHash();
  if (p.q.story) S.storyId = p.q.story;
  var scr = parseInt(p.q.screen || "", 10);
  S.screen = (scr >= 1 && scr <= 5) ? scr : 1;
  if (p.q.view) S.view = p.q.view;
  try {
    await loadBundle(S.storyId);
  } catch (e) {
    var loaded = false;
    try {
      var r = await fetch("/api/v4/stories/index");
      var idx = r.ok ? await r.json() : {};
      var ids = ((idx && idx.stories) || []).filter(function (s) { return /^[A-Z]$/.test(s) && s !== S.storyId; });
      if (ids.length) { await loadBundle(ids[0]); loaded = true; }
    } catch (e1) { /* ignore */ }
    if (!loaded) {
      try { await loadBundle("fixture"); } catch (e2) { /* ignore */ }
    }
  }
  render();
  global.addEventListener("hashchange", async function () {
    try {
      var p2 = parseHash();
      if (p2.base !== "owner" && p2.base !== "present") return;
      /* a link to another story (Compare's "See the full plan") loads that story, not the one already open */
      if (p2.base === "owner" && p2.q.story && p2.q.story !== S.storyId) {
        try { await loadBundle(p2.q.story); } catch (e2) { /* keep the open story */ }
      }
      var scr2 = parseInt(p2.q.screen || "", 10);
      if (p2.base === "owner" && scr2 >= 1 && scr2 <= 5) S.screen = scr2;
      render();
    } catch (e) { /* ignore */ }
  });
}
global.OwnerFlow = { note: note, init: init, onShow: onShow, go: go, status: status,
  bundle: bundle, loadBundle: loadBundle, state: state, update: update,
  registerDoor: registerDoor, openDoor: openDoor, registerScreen: registerScreen,
  startJob: startJob, setRule: setRule, confirmFloor: confirmFloor, simulate: simulate, museBlockers: museBlockers, adoptBuild: adoptBuild,
  confirmLines: confirmLines, blockerButtons: blockerButtons, fixBlocker: fixBlocker, runAct: runAct, recheck: recheck,
  fitFixHtml: fitFixHtml, applyFitFix: applyFitFix, loadEditor: loadEditor, isOwn: isOwnBundle, STR: STR, sigs: function () { return { model: modelSig(), full: buildSig() }; },
  ordersCheck: ordersCheck, finishCheck: finishCheck, acceptUnchecked: acceptUnchecked, calButtons: calButtons, sizeDay: sizeDay, sizeAfterFailed: sizeAfterFailed,
  fixPress: fixHerePress };
})(window);
