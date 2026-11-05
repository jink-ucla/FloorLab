/* Presentation mode: one adaptive track, played deterministically from tau (UI4).
   Classic IIFE, no dependencies except window.OwnerStage / window.OpsStory. */
(function (global) {
"use strict";
var TRACK_URL = "/owner/tracks/story.json";
var EFFECT_PAD_EXPLAIN = "rest effects run first, then rest cards in 3 s slots";
void EFFECT_PAD_EXPLAIN;

function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function numText(bundle, key) {
  try {
    var n = bundle.numbers[key];
    if (n && n.text) return n.text;
    if (n && n.value !== null && n.value !== undefined) return String(n.value);
  } catch (e) { /* ignore */ }
  return "";
}
/* a bundle figure with fixed decimals (same shape as opsr.lab.fmt) */
function fx(v, nd) {
  var n = Number(v);
  if (v === null || v === undefined || v === "" || !isFinite(n)) return String(v);
  return n.toLocaleString("en-US", { minimumFractionDigits: nd, maximumFractionDigits: nd });
}
/* the one-off work as the plan screens say it: one total, then the parts that add up to it */
function oneOffText(b, opt) {
  var n = (opt && opt.numbers) || {};
  var tot = n.one_off_h || (b.numbers && b.numbers.one_off_h) || null;
  if (!tot || tot.value === null || tot.value === undefined) return "";
  var t = "One-off work: about " + (tot.text !== undefined ? tot.text : fx(tot.value, 1)) + " hours in total";
  var mv = n.one_off_move_h, ln = n.one_off_learn_h, it = n.one_off_items;
  if (mv && ln) {
    var parts = [];
    if (it && Number(it.value) > 0) parts.push("moving " + it.text + " items, about " + mv.text + " hours");
    parts.push("getting everyone onto the new rules, about " + ln.text + " hours");
    t += " (" + parts.join("; ") + ")";
  }
  return t + ".";
}
function fillSlots(text, bundle) {
  var numbers = (bundle && bundle.numbers) || {};
  var site = (bundle && bundle.site) || {};
  return String(text).replace(/\{([^}]*)\}/g, function (m, name) {
    if (name === "site.owner_name") return String(site.owner_name || "");
    var base = name.split(".")[0];
    var sub = name.indexOf(".") >= 0 ? name.split(".")[1] : "";
    var entry = numbers[base];
    if (entry === undefined || entry === null) return "";
    if (typeof entry !== "object") return String(entry);
    if (sub === "lo") return String(entry.lo_text !== undefined ? entry.lo_text : entry.lo);
    if (sub === "hi") return String(entry.hi_text !== undefined ? entry.hi_text : entry.hi);
    return String(entry.text !== undefined ? entry.text : entry.value);
  });
}
function flagOn(bundle, when) {
  if (when === null || when === undefined) return true;
  var conds = (typeof when === "string") ? [when] : when;
  var flags = (bundle && bundle.flags) || {};
  for (var i = 0; i < conds.length; i++) {
    var c = conds[i];
    var neg = c.charAt(0) === "!";
    var flag = neg ? c.slice(1) : c;
    var val = !!flags[flag];
    if (neg && val) return false;
    if (!neg && !val) return false;
  }
  return true;
}
/* a card whose number is not checked against the owner's own figures is not shown */
function cardChecked(c, bundle) {
  var numbers = (bundle && bundle.numbers) || {};
  var texts = [c.value, c.range, c.caption];
  for (var i = 0; i < texts.length; i++) {
    var t = texts[i] && texts[i].en;
    if (!t) continue;
    var re = /\{([^}]*)\}/g, m;
    while ((m = re.exec(String(t))) !== null) {
      var e = numbers[m[1].split(".")[0]];
      if (e && typeof e === "object" && e.checked === false) return false;
    }
  }
  return true;
}
function getPath(bundle, path) {
  var node = bundle;
  var parts = String(path).split(".");
  for (var i = 0; i < parts.length; i++) {
    node = node[parts[i]];
    if (node === undefined || node === null) throw new Error("bad path " + path);
  }
  return node;
}
function rateOf(stage, bundle) {
  var r = stage.rate;
  if (typeof r === "string") return parseFloat(getPath(bundle, r));
  return parseFloat(r) || 0;
}
function fmtClock(mins) {
  var total = Math.round(parseFloat(mins));
  if (isNaN(total)) return "day start";
  total = ((total % 1440) + 1440) % 1440;
  var h = Math.floor(total / 60), m = total % 60;
  var suf = h < 12 ? "am" : "pm";
  var h12 = h % 12;
  if (h12 === 0) h12 = 12;
  return h12 + ":" + (m < 10 ? "0" + m : m) + " " + suf;
}
/* Mirror of opsr.studio.track_schema.resolve_track (same durations). */
function resolveTrack(track, bundle) {
  var maxS = track.max_s || 240;
  var beats = [];
  (track.beats || []).forEach(function (b) {
    if (flagOn(bundle, b.when)) beats.push(b);
  });
  var cardsBy = {};
  (track.cards || []).forEach(function (c) {
    if (!flagOn(bundle, c.when)) return;
    if (!cardChecked(c, bundle)) return;
    if (!cardsBy[c.beat]) cardsBy[c.beat] = [];
    cardsBy[c.beat].push(c);
  });
  var items = [];
  var tau = 0;
  var prevTo = null;
  beats.forEach(function (beat) {
    var bid = beat.id;
    var stage = beat.stage;
    var simFrom = null, simTo = null, rate = 0;
    if (stage) {
      try {
        if (stage.from) simFrom = parseFloat(getPath(bundle, stage.from));
        if (stage.to) simTo = parseFloat(getPath(bundle, stage.to));
      } catch (e) { simFrom = simTo = null; }
      rate = rateOf(stage, bundle) || 0;
    }
    if (stage && simFrom !== null && prevTo !== null) {
      if (simFrom < prevTo - 1e-9) {
        items.push({ id: bid + "__back", kind: "transition", beat: bid,
          t0: tau, t1: tau + 1, text: "back to " + fmtClock(simFrom) });
        tau += 1;
      } else if (simFrom - prevTo > 30) {
        items.push({ id: bid + "__ff", kind: "transition", beat: bid,
          t0: tau, t1: tau + 1, text: "fast-forward" });
        tau += 1;
      }
    }
    var cards = cardsBy[bid] || [];
    var nRest = cards.filter(function (c) { return c.at === "rest"; }).length;
    var restFx = stage && stage.effects ? stage.effects.filter(function (e) { return e.at === "rest"; }) : [];
    var rest = 0;
    if (nRest || restFx.length) {
      var fxDur = 0;
      restFx.forEach(function (e) { fxDur += parseFloat(e.dur || 3); });
      rest = nRest ? fxDur + Math.max(3, 3 * nRest) : fxDur;
    }
    var dur = 0, hold = null;
    if (stage && rate > 0 && simFrom !== null && simTo !== null) {
      var simDur = Math.max(0, (simTo - simFrom) * 60 / rate);
      var extra = 0;
      if (stage.freeze) {
        var cutoff = parseFloat(bundle.day && bundle.day.cutoff_min);
        if (!isNaN(cutoff) && simFrom < cutoff && cutoff <= simTo) {
          extra = 3;
          var hat = tau + (cutoff - simFrom) * 60 / rate;
          hold = [hat, hat + 3];
        }
      }
      dur = simDur + extra + rest;
    } else if (stage && stage.flip) {
      dur = 6 + rest;
    } else {
      dur = parseFloat(beat.dur || 0);
    }
    var t0 = tau, t1 = tau + dur;
    var text = beat.caption && beat.caption.en ? fillSlots(beat.caption.en, bundle) : "";
    items.push({ id: bid, kind: "beat", beat: bid, t0: t0, t1: t1, text: text });
    if (hold) items.push({ id: bid + "__hold", kind: "effect", beat: bid,
      t0: hold[0], t1: hold[1], text: "freeze" });
    var restCursor = t1 - rest;
    ((stage && stage.effects) || []).forEach(function (e) {
      var ed = parseFloat(e.dur || 3);
      var s = (e.at === "rest") ? restCursor : t0 + parseFloat(e.at || 0);
      if (e.at === "rest") restCursor += ed;
      items.push({ id: bid + "__fx_" + e.name, kind: "effect", beat: bid,
        t0: s, t1: s + ed, text: e.name });
    });
    var cardCursor = restCursor;
    cards.forEach(function (c) {
      var cd = parseFloat(c.dur || 3);
      var s = (c.at === "rest") ? cardCursor : t0 + parseFloat(c.at || 0);
      if (c.at === "rest") cardCursor += Math.max(3, cd);
      var value = fillSlots(c.value.en, bundle);
      var cap = fillSlots(c.caption.en, bundle);
      var rng = c.range && c.range.en ? fillSlots(c.range.en, bundle) : "";
      items.push({ id: c.id, kind: "card", beat: bid, t0: s, t1: s + cd,
        text: value + " | " + cap + (rng ? " | " + rng : ""),
        value: value, caption: cap, range: rng });
    });
    tau = t1;
    if (stage && simTo !== null) prevTo = simTo;
  });
  items.sort(function (a, b) { return (a.t0 - b.t0) || (a.t1 - b.t1); });
  return { total_s: tau, items: items };
}
function beatAt(resolved, tau) {
  var cur = null;
  for (var i = 0; i < resolved.items.length; i++) {
    var it = resolved.items[i];
    if (it.kind === "beat" && tau >= it.t0 && tau < it.t1) return it;
    if (it.kind === "beat" && tau >= it.t1) cur = it;
  }
  return cur;
}
function cardsAt(resolved, tau) {
  return resolved.items.filter(function (it) {
    return it.kind === "card" && tau >= it.t0 && tau < it.t1;
  });
}
function fxAt(resolved, tau) {
  return resolved.items.filter(function (it) {
    return it.kind === "effect" && tau >= it.t0 && tau < it.t1;
  });
}
function holdsAt(resolved, tau) {
  return resolved.items.filter(function (it) {
    return it.kind === "effect" && /__hold$/.test(it.id) && tau >= it.t0 && tau < it.t1;
  });
}
var S = {
  root: null, storyId: null, bundle: null, track: null, resolved: null,
  tau: 0, playing: false, started: false, done: false, timer: null,
  stage: null, stageEl: null, panelEl: null, cardEl: null, capEl: null,
  topEl: null, stageBeat: null, dbg: null, record: false, bound: false
};
function trackBeat(id) {
  var beats = (S.track && S.track.beats) || [];
  for (var i = 0; i < beats.length; i++) if (beats[i].id === id) return beats[i];
  return null;
}
function beatItem(id) {
  var items = (S.resolved && S.resolved.items) || [];
  for (var i = 0; i < items.length; i++) {
    if (items[i].kind === "beat" && items[i].id === id) return items[i];
  }
  return null;
}
function parseHash() {
  var h = location.hash || "";
  var qi = h.indexOf("?");
  var base = qi >= 0 ? h.slice(1, qi) : h.slice(1);
  var q = {};
  if (qi >= 0) {
    try {
      new URLSearchParams(h.slice(qi + 1)).forEach(function (v, k) { q[k] = v; });
    } catch (e) { /* ignore */ }
  }
  return { base: base, q: q };
}
function recommended() {
  var b = S.bundle;
  if (!b || !b.options) return null;
  for (var i = 0; i < b.options.length; i++) {
    if (b.options[i].recommended) return b.options[i];
  }
  return b.options[0] || null;
}
/* The track and the bundle's day speak in clock minutes (day.start_min is the clock when the shift
 * starts); the stage plays payload minutes counted from the start of the shift. */
function dayStartMin() {
  var v = parseFloat(S.bundle && S.bundle.day && S.bundle.day.start_min);
  return isNaN(v) ? 0 : v;
}
/* the shown day's end in payload minutes: the views' end_min, which the stage and Compare's tiles use */
function dayEndPayload() {
  var v = parseFloat(S.bundle && S.bundle.views && S.bundle.views.end_min);
  if (!isNaN(v) && v > 0) return v;
  var d = S.bundle && S.bundle.day;
  var e = d ? parseFloat(d.end_min) - dayStartMin() : NaN;
  return isNaN(e) ? null : e;
}
/* a track time (clock minutes, named by its bundle path) as the stage's payload minute; the end of the
 * day is the exact end the stage counts to, so a whole-day picture reads the end-of-day numbers */
function payloadMin(clockMin, path) {
  if (path === "day.end_min") {
    var e = dayEndPayload();
    if (e !== null) return e;
  }
  return clockMin - dayStartMin();
}
function simMinFor(beat, bit, tau) {
  if (!beat || !beat.stage) return 0;
  var stage = beat.stage;
  var rate = rateOf(stage, S.bundle) || 0;
  if (!(rate > 0)) {
    try { return payloadMin(parseFloat(getPath(S.bundle, stage.from)), stage.from); } catch (e) { return 0; }
  }
  var simFrom = parseFloat(getPath(S.bundle, stage.from));
  var simTo = parseFloat(getPath(S.bundle, stage.to));
  var holds = (S.resolved.items || []).filter(function (it) {
    return it.beat === beat.id && /__hold$/.test(it.id);
  });
  for (var i = 0; i < holds.length; i++) {
    if (tau >= holds[i].t0 && tau < holds[i].t1) {
      return parseFloat(S.bundle.day.cutoff_min) - dayStartMin();
    }
  }
  var off = tau - bit.t0;
  holds.forEach(function (h) { if (tau >= h.t1) off -= (h.t1 - h.t0); });
  var sim = simFrom + Math.max(0, off) * rate / 60;
  if (sim >= simTo) return payloadMin(simTo, stage.to);
  return payloadMin(sim, null);
}
function focusName(beat) {
  var f = beat.stage && beat.stage.focus;
  if (!f || f === "auto") return "auto";
  try { return String(getPath(S.bundle, f)); } catch (e) { return "auto"; }
}
function chipsFor(beat) {
  if (!beat.stage || beat.stage.chips !== "new_rules") return null;
  var opt = recommended();
  if (!opt || !opt.changes) return null;
  return opt.changes.slice(0, 3).map(function (c) {
    try { return c.to_short.en; } catch (e) { return ""; }
  }).filter(function (s) { return !!s; });
}
function pickupText(c, t) {
  var who = "";
  try { who = c.carrier.en; } catch (e) { who = ""; }
  return "Truck pickup times: " + (who ? who + " " : "") + t;
}
function panelHtml(beat) {
  var b = S.bundle;
  var name = beat.panel && beat.panel.name;
  if (name === "photo") {
    var n = 0;
    try { n = parseInt(numText(b, "n_orders_today").replace(/[^0-9]/g, ""), 10) || 0; } catch (e) { n = 0; }
    var asks = ((b.intake && b.intake.ask) || []).map(function (a) {
      return "<li>done: " + esc(a.text ? a.text.en : a.id) + "</li>";
    }).join("");
    return "<h2>Your sketch, as a model</h2><p>" + n + " orders a day</p><ul>" + asks + "</ul>";
  }
  if (name === "rulecard") {
    var lines = ((b.current_way && b.current_way.lines) || []).filter(function (l) { return l.story; }).slice(0, 3);
    return "<h2>How you work today</h2><ul>" + lines.map(function (l) {
      return "<li class=\"present-rule\">" + esc(l.label.en) + ": " + esc(l.short.en) + "</li>";
    }).join("") + "</ul>";
  }
  if (name === "newrules") {
    var opt = recommended();
    var chs = (opt && opt.changes) || [];
    return "<h2>New rules</h2><ul>" + chs.map(function (c) {
      var from = "", to = "";
      try { from = c.from_short.en; } catch (e) { from = ""; }
      try { to = c.to_short.en; } catch (e) { to = ""; }
      if (c.rule === "pickup") { from = pickupText(c, from); to = pickupText(c, to); }
      return "<li class=\"present-rule\"><span class=\"present-old\">" + esc(from) +
        "</span> becomes <span class=\"present-new\">" + esc(to) + "</span></li>";
    }).join("") + "</ul>";
  }
  if (name === "funnel") {
    var ideas = ((b.funnel && b.funnel.ideas) || []);
    var ok = ideas.filter(function (x) { return x.verdict === "verified"; });
    var no = ideas.filter(function (x) { return x.verdict === "rejected" || x.verdict === "screened_out"; });
    var bad = ideas.filter(function (x) { return x.verdict === "invalid"; });
    var nWords = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"];
    var nIdeas = ideas.length;
    var h = "<h2>" + (nIdeas < nWords.length ? nWords[nIdeas] : String(nIdeas)) +
      (nIdeas === 1 ? " idea tested" : " ideas tested") + "</h2>";
    h += ok.map(function (x) {
      return "<div class=\"present-funnel-ok\">pass: " + esc(x.title.en) + "</div>";
    }).join("");
    h += "<div>" + no.map(function (x) {
      var r = "";
      try { r = x.reason.en; } catch (e) { r = ""; }
      return "<span class=\"present-funnel-no\">no: " + esc(x.title.en) + " (" + esc(r) + ")</span>";
    }).join("") + "</div>";
    if (bad.length) h += "<p>" + bad.length + " ideas need work.</p>";
    return h;
  }
  if (name === "grid") {
    var rows = (b.day_types || []);
    var mark = { pass: "pass", near: "near", fail: "fail" };
    void mark;
    return "<h2>Four test days</h2><div class=\"present-grid\">" + rows.map(function (r) {
      var sym = r.mark === "pass" ? "pass" : (r.mark === "near" ? "near" : "fail");
      return "<div>" + esc(r.label.en) + " ... " + sym + "</div>";
    }).join("") + "</div>";
  }
  if (name === "gocard") {
    var opt2 = recommended();
    var hours = numText(b, "hours_week");
    var worth = numText(b, "money_net");
    var moneyOk = !(b.goal && b.goal.money_applies === false);
    var notCash = "";
    try { notCash = b.plan_common.not_cash.en; } catch (e) { notCash = ""; }
    var oneOff = oneOffText(b, opt2);
    var chHtml = ((opt2 && opt2.changes) || []).map(function (c) {
      var t = "";
      try { t = c.to_short.en; } catch (e) { t = ""; }
      if (c.rule === "pickup") t = pickupText(c, t);
      /* with one total for the one-off work, a change carries no hours of its own */
      return "<li>" + esc(t) + (oneOff || c.effort_h === undefined || c.effort_h === null ? "" :
        " (" + esc(fx(c.effort_h, 1)) + " h)") + "</li>";
    }).join("");
    return "<h2>Your plan</h2><div class=\"present-go\">" + esc(hours) + " h</div>" +
      "<div class=\"present-go-sub\">picker-hours a week" +
      (moneyOk && worth ? ", worth about " + esc(worth) + " in year one" : "") + "</div>" +
      "<ul>" + chHtml + "</ul>" + (oneOff ? "<p>" + esc(oneOff) + "</p>" : "") +
      (notCash ? "<p>" + esc(notCash) + "</p>" : "");
  }
  var diag = "";
  try { diag = fillSlots(b.diagnosis.en, b); } catch (e) { diag = ""; }
  return "<h2>Keep watching</h2><p>" + esc(diag) + " Keep the current way for now.</p>";
}
function ensureDom() {
  var root = document.getElementById("present-root");
  if (!root) return false;
  if (S.root === root && S.topEl) return true;
  S.root = root;
  root.innerHTML = "";
  var wrap = document.createElement("div");
  wrap.className = "present-wrap";
  var top = document.createElement("div");
  top.className = "present-top";
  top.innerHTML = "<button data-p=\"back\">Back</button>" +
    "<button data-p=\"start\">Play</button><button data-p=\"pause\">Pause</button>" +
    "<span data-p=\"pos\"></span>";
  wrap.appendChild(top);
  var stage = document.createElement("div");
  stage.className = "present-stage";
  wrap.appendChild(stage);
  var cap = document.createElement("div");
  cap.className = "present-cap";
  wrap.appendChild(cap);
  var card = document.createElement("div");
  card.className = "present-cardline";
  wrap.appendChild(card);
  root.appendChild(wrap);
  S.topEl = top;
  S.stageEl = stage;
  S.capEl = cap;
  S.cardEl = card;
  S.panelEl = null;
  top.addEventListener("click", function (ev) {
    var k = ev.target && ev.target.getAttribute ? ev.target.getAttribute("data-p") : null;
    if (k === "back") { location.hash = "#owner?story=" + encodeURIComponent(S.storyId || "fixture"); }
    else if (k === "start") { FloorPresent.start(); }
    else if (k === "pause") { FloorPresent.pause(); }
  });
  return true;
}
function showStartCard() {
  if (!ensureDom()) return;
  var b = S.bundle || {};
  var title = "", disc = "";
  try { title = b.title.en; } catch (e) { title = "Your warehouse"; }
  try { disc = b.disclosure.en; } catch (e) { disc = ""; }
  S.stageEl.innerHTML = "<div class=\"present-start\"><h2>" + esc(title) +
    "</h2><p>" + esc(disc) + "</p><p>Press Space to play.</p></div>";
  S.capEl.textContent = "";
  S.cardEl.textContent = "";
}
function showEndCard() {
  var b = S.bundle || {};
  var disc = "";
  try { disc = b.disclosure.en; } catch (e) { disc = ""; }
  S.stageEl.innerHTML = "<div class=\"present-end\"><h2>Done</h2><p>" + esc(disc) +
    "</p><p>Rehearse the change before you make it.</p></div>";
  S.capEl.textContent = "";
  S.cardEl.textContent = "";
}
function renderFrame() {
  if (!S.bundle || !S.resolved || !ensureDom()) return;
  var tau = S.tau;
  var total = S.resolved.total_s;
  if (tau >= total) {
    if (!S.done) { S.done = true; S.playing = false; showEndCard(); }
    updatePos();
    return;
  }
  var beat = beatAt(S.resolved, tau);
  var trans = (S.resolved.items || []).filter(function (it) {
    return it.kind === "transition" && tau >= it.t0 && tau < it.t1;
  })[0] || null;
  if (!beat && trans) {
    S.capEl.textContent = trans.text;
    updatePos();
    return;
  }
  if (!beat) { updatePos(); return; }
  var spec = trackBeat(beat.beat);
  if (!spec) { updatePos(); return; }
  var isPanel = !spec.stage || (spec.kind === "panel" && spec.id !== "intake");
  var card = cardsAt(S.resolved, tau)[0] || null;
  var hold = holdsAt(S.resolved, tau)[0] || null;
  if (card) {
    S.cardEl.textContent = card.value + " | " + card.caption + (card.range ? " | " + card.range : "");
  } else {
    S.cardEl.textContent = "";
  }
  S.capEl.textContent = beat.text || "";
  if (isPanel) {
    if (S.stage) { try { S.stage.destroy(); } catch (e) { /* ignore */ } S.stage = null; S.stageBeat = null; }
    S.stageEl.innerHTML = "<div class=\"present-panel\" data-panel=\"" +
      esc(spec.panel.name) + "\">" + panelHtml(spec) + "</div>";
    S.panelEl = S.stageEl.firstChild;
    S.dbg = { t: tau, speed: 0, card: card, caption: beat.text };
    updatePos();
    return;
  }
  // Stage beat: mount once, switch way/view per beat.
  var way = spec.stage.way || "cur";
  var view = spec.stage.view || null;
  var st = spec.stage.state || undefined;
  if (!S.stage) {
    S.stageEl.innerHTML = "";
    try {
      S.stage = global.OwnerStage.create(S.stageEl, S.bundle, { way: way, view: view, cssWidth: 960 });
    } catch (e) { S.stage = null; }
    S.stageBeat = null;
  }
  if (S.stage && S.stageBeat !== spec.id) {
    try { S.stage.setWay(way); } catch (e) { /* ignore */ }
    try { S.stage.setView(view, st); } catch (e) { /* ignore */ }
    S.stageBeat = spec.id;
  }
  if (spec.id === "intake") {
    S.stageEl.innerHTML = "";
  }
  var sim = simMinFor(spec, beat, tau);
  var rate = rateOf(spec.stage, S.bundle) || 0;
  var speed = rate > 0 ? rate : 30;
  var opts = {
    way: way, speed: speed, view: view, state: st, focus: focusName(spec),
    caption: beat.text || null, insetLeft: spec.stage.inset || 0,
    card: card ? { value: card.value, caption: card.caption, range: card.range } : null,
    side: spec.stage.side || "crew", chips: chipsFor(spec),
    badge: hold ? "paused" : (trans ? "fast-forward" : undefined),
    trailFrom: (spec.stage.view === "follow") ? sim : undefined
  };
  if (spec.id === "intake" && S.panelEl) { void 0; }
  if (S.stage) {
    try { S.dbg = S.stage.renderAt(sim, opts) || S.dbg; }
    catch (e) { /* keep old dbg */ }
    if (!S.dbg || !S.dbg.card) S.dbg = { t: sim, speed: speed, card: card, caption: beat.text };
  } else {
    S.dbg = { t: sim, speed: speed, card: card, caption: beat.text };
  }
  if (trans && trans.text === "fast-forward") {
    try { S.capEl.textContent = "fast-forward"; } catch (e) { /* ignore */ }
  }
  updatePos();
}
function updatePos() {
  if (!S.topEl) return;
  var pos = S.topEl.querySelector("[data-p=\"pos\"]");
  if (!pos) return;
  var beat = beatAt(S.resolved || { items: [] }, S.tau);
  pos.textContent = (beat ? beat.beat : "-") + " " + S.tau.toFixed(1) + "s / " +
    (S.resolved ? S.resolved.total_s.toFixed(1) + "s" : "?");
}
function tick() {
  if (!S.playing) return;
  S.tau += 0.25;
  if (S.tau >= (S.resolved ? S.resolved.total_s : 0)) {
    S.tau = S.resolved ? S.resolved.total_s : S.tau;
    renderFrame();
    S.playing = false;
    return;
  }
  renderFrame();
}
function setTabMode() {
  var p = parseHash();
  var on = p.base === "present";
  try {
    if (on) document.body.classList.add("presenting");
    else document.body.classList.remove("presenting");
  } catch (e) { /* ignore */ }
  return p;
}
var FloorPresent = {
  init: function () {
    if (S.bound) return;
    S.bound = true;
    document.addEventListener("keydown", function (ev) {
      var p = parseHash();
      if (p.base !== "present" || !S.bundle) return;
      if (ev.key === " ") { ev.preventDefault(); if (S.playing) FloorPresent.pause(); else FloorPresent.start(); }
      else if (ev.key === "ArrowRight") { FloorPresent.seek(S.tau + 5); }
      else if (ev.key === "ArrowLeft") { FloorPresent.seek(Math.max(0, S.tau - 5)); }
      else if (ev.key === "Escape") { location.hash = "#owner?story=" + encodeURIComponent(S.storyId || "fixture"); }
    });
    global.addEventListener("hashchange", function () { FloorPresent.onShow(); });
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", function () { FloorPresent.onShow(); });
    } else {
      FloorPresent.onShow();
    }
  },
  onShow: function () {
    var p = setTabMode();
    if (p.base !== "present") return;
    /* Present is a dark page. This runs on the hash change before the studio's router switches the stage's theme, so
     * the stage is set dark here, before its first frame (a paused start would otherwise keep the last page's light look) */
    if (global.OpsStory && typeof OpsStory.setTheme === "function" &&
        (typeof OpsStory.getTheme !== "function" || OpsStory.getTheme() !== "dark")) OpsStory.setTheme("dark");
    var id = p.q.story || S.storyId || "fixture_live";
    var wantTau = p.q.tau !== undefined ? parseFloat(p.q.tau) : null;
    S.record = p.q.record === "1";
    if (S.topEl && S.record) {
      try { S.topEl.style.display = "none"; } catch (e) { /* ignore */ }
    }
    if (!S.bundle || S.storyId !== id) {
      FloorPresent.load(id).then(function () {
        if (wantTau !== null && !isNaN(wantTau)) FloorPresent.seek(wantTau);
        else if (p.q.pause === "1") { FloorPresent.seek(S.tau); }
        else renderFrame();
      });
    } else if (wantTau !== null && !isNaN(wantTau)) {
      FloorPresent.seek(wantTau);
      if (p.q.pause !== "1" && !S.started) FloorPresent.start();
    } else {
      renderFrame();
    }
  },
  load: function (id) {
    S.storyId = id || "fixture_live";
    var bUrl = (S.storyId === "fixture" || S.storyId === "fixture_live")
      ? "/owner/" + S.storyId + ".json" : "/api/v4/stories/" + encodeURIComponent(S.storyId);
    return fetch(bUrl).then(function (r) {
      if (!r.ok) throw new Error("story not found");
      return r.json();
    }).then(function (b) {
      S.bundle = b;
      return fetch(TRACK_URL).then(function (r) {
        if (!r.ok) throw new Error("track not found");
        return r.json();
      });
    }).then(function (t) {
      S.track = t;
      S.resolved = resolveTrack(t, S.bundle);
      S.tau = 0; S.playing = false; S.started = false; S.done = false;
      S.stageBeat = null;
      if (S.stage) { try { S.stage.destroy(); } catch (e) { /* ignore */ } S.stage = null; }
      ensureDom();
      if (S.topEl) S.topEl.style.display = S.record ? "none" : "";
      try {
        document.body.classList.add("presenting");
      } catch (e) { /* ignore */ }
      showStartCard();
      updatePos();
      return S.resolved;
    });
  },
  start: function () {
    if (!S.bundle) return;
    ensureDom();
    S.started = true;
    if (S.done) { S.tau = 0; S.done = false; S.stageBeat = null; }
    if (S.stage) { try { S.stage.destroy(); } catch (e) { /* ignore */ } S.stage = null; S.stageBeat = null; }
    S.playing = true;
    if (!S.timer) S.timer = setInterval(tick, 250);
    renderFrame();
  },
  pause: function () { S.playing = false; renderFrame(); },
  resume: function () { FloorPresent.start(); },
  seek: function (tau) {
    if (!S.resolved) return;
    S.tau = Math.max(0, Math.min(parseFloat(tau) || 0, S.resolved.total_s));
    S.started = true;
    S.done = S.tau >= S.resolved.total_s;
    if (S.done) { showEndCard(); updatePos(); return; }
    renderFrame();
  },
  state: function () {
    var beat = beatAt(S.resolved || { items: [] }, S.tau);
    return { ready: !!(S.bundle && S.resolved), playing: S.playing,
      beat: beat ? beat.beat : null, tau: S.tau,
      duration: S.resolved ? S.resolved.total_s : 0, done: S.done };
  },
  resolved: function () { return S.resolved; },
  debug: function () { return S.dbg; }
};
global.FloorPresent = FloorPresent;
global.FloorPresentResolve = resolveTrack;
FloorPresent.init();
})(window);
