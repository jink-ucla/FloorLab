/* Compare tab: your way and the new way side by side, one clock. Classic IIFE. */
(function (global) {
"use strict";
var NAMES = { A: "Small shelving room", B: "Two-block cart floor",
  C: "Pallet-rack DC", D: "Parts and kitting store" };
var LEVERS = { storage: "Where items live", cart: "Orders per cart", walk: "Walking order",
  zones: "Who works where", release: "When work is released", pickup: "Truck pickup times",
  crew: "Crew size" };
var GOALS = [
  { id: "everything", label: "Improve the whole process", detail: "balance hours, lateness and turnaround",
    levers: ["storage", "cart", "walk", "zones", "release", "pickup"] },
  { id: "walking", label: "Shorter walks", detail: "how far your people move (movement radius)",
    levers: ["storage", "walk", "zones", "cart"] },
  { id: "labour", label: "Fewer labour hours", detail: "time efficiency: picker-hours per order shipped",
    levers: ["storage", "cart", "walk", "zones", "release"] },
  { id: "turnaround", label: "Faster turnaround", detail: "orders ready sooner and fewer late",
    levers: ["release", "cart", "walk", "zones", "pickup"] },
  { id: "cost", label: "Lower cost per order", detail: "labour, overtime and late-order cost per order",
    levers: ["storage", "cart", "walk", "zones", "release", "pickup", "crew"] },
  { id: "crew", label: "Same work with fewer people", detail: "how many pickers and packers you need",
    levers: ["crew", "storage", "cart", "walk", "zones"] }
];
var UNCHECKED_LINE = "Not checked against your numbers: the picking speed is assumed, so treat these figures as a rough guide.";
var MUSE_OFF_TEXT = "Muse is off in this studio: Ask still tests the textbook rule on your floor, but no new ideas " +
  "are suggested. For whoever runs FloorLab: start the studio with MODEL_API_KEY set, or with FLOORLAB_MUSE=mock to " +
  "try canned example ideas.";
/* the speed slider reads OwnerStage's list of stops (x1 to x1800): one list for every screen with a speed control */
var FILL = 0.875;
var NEW_WAY_LABEL = "Updated by Meta Muse";
var KEY_LINE = "Figures are the crew (pickers and packers); the bright one is the person we follow. " +
  "Squares on the shelves are stock (star = best sellers); a shelf keeps its stock all day and the one " +
  "unit that is picked is the one that moves. The cart beside a picker holds one tote per order, with one " +
  "coloured square per item picked (a number shows when a tote holds more than six). At PACK the items " +
  "move to the bench and into a box; boxes wait in the lane of their truck at the dock and ride the truck " +
  "when it leaves. A box that no truck takes waits at the dock and turns red at the end of the day. " +
  "Lines are the paths walked so far today (hidden while zoomed). Use Follow an order, then Zoom on the " +
  "order or Zoom on the dock, to see single items; click a floor to show it full width.";
var S = { storyId: null, bundle: null, demoIds: ["A", "B", "C", "D"], allIds: [],
  t: 0, speed: 300, playing: false, raf: 0, last: 0, end: 0, clock0: 480,
  ctlCur: null, ctlNew: null, focus: null, bound: false, loading: false, loadingId: null, reqSeq: 0, view: null, gen: 0, ready: false };

function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function en(x) { return (x && x.en !== undefined && x.en !== null) ? String(x.en) : ""; }
/* a bundle figure with fixed decimals and thousands separators (same shape as opsr.lab.fmt) */
function fx(v, nd) {
  var n = Number(v);
  if (v === null || v === undefined || v === "" || !isFinite(n)) return String(v);
  return n.toLocaleString("en-US", { minimumFractionDigits: nd, maximumFractionDigits: nd });
}
function daysTestedText(b) {
  var n = b && b.numbers && b.numbers.days_tested;
  if (n && n.text) return String(n.text);
  var d = b && b.funnel && b.funnel.days_tested;
  return d ? fx(d, 0) : "";
}
function fmtClock(mins) {
  var total = Math.round(parseFloat(mins));
  if (isNaN(total)) return "day start";
  total = ((total % 1440) + 1440) % 1440;
  var h = Math.floor(total / 60), m = total % 60;
  var suf = h < 12 ? "am" : "pm";
  var h12 = h % 12;
  if (h12 === 0) h12 = 12;
  var mm = m < 10 ? "0" + m : String(m);
  return h12 + ":" + mm + " " + suf;
}
function parseHash() {
  var h = location.hash || "#compare";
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
function root() { return document.getElementById("compare-root"); }
function stopLoop() {
  S.playing = false;
  if (S.raf) { try { cancelAnimationFrame(S.raf); } catch (e) { /* ignore */ } S.raf = 0; }
}
function destroyCtrls() {
  stopLoop();
  if (S.barObs) { try { S.barObs.disconnect(); } catch (e) { /* ignore */ } S.barObs = null; }
  S.gen++;
  S.ready = false;
  if (S.ctlCur) { try { S.ctlCur.destroy(); } catch (e) { /* ignore */ } S.ctlCur = null; }
  if (S.ctlNew) { try { S.ctlNew.destroy(); } catch (e) { /* ignore */ } S.ctlNew = null; }
}
function setPlaying(on) {
  var btn = document.getElementById("cmp-play");
  S.playing = !!on;
  if (S.playing) {
    S.last = 0;
    S.raf = requestAnimationFrame(frame);
    if (btn) btn.textContent = "Pause";
  } else {
    if (S.raf) { try { cancelAnimationFrame(S.raf); } catch (e) { /* ignore */ } S.raf = 0; }
    if (btn) btn.textContent = "Play";
  }
}
function frame(ts) {
  if ((location.hash || "").indexOf("#compare") !== 0) { setPlaying(false); return; }
  if (!S.playing) return;
  if (!S.last) S.last = ts;
  var dt = (ts - S.last) / 1000;
  S.last = ts;
  if (dt > 0.25) dt = 0.25;
  if (dt < 0) dt = 0;
  seekTo(Math.min(S.end, S.t + dt * S.speed / 60));
  if (S.t >= S.end) { setPlaying(false); showDone(); return; }
  S.raf = requestAnimationFrame(frame);
}
function showDone() {
  var el = document.getElementById("cmp-status");
  if (el) el.textContent = "Day finished";
}
function clearDone() {
  var el = document.getElementById("cmp-status");
  if (el) el.textContent = "";
}
function seekTo(t) {
  S.t = Math.max(0, Math.min(S.end, t));
  try { if (S.ctlCur) S.ctlCur.seek(S.t); } catch (e) { /* ignore */ }
  try { if (S.ctlNew) S.ctlNew.seek(S.t); } catch (e) { /* ignore */ }
  update();
}
/* digits and unit words of each table row: the digits are the ones the bundle rounded to */
var CELL = { picker_hours_day: [1, " h"], late_orders_day: [0, ""], lead_p90_min: [0, " min"], km_day: [1, " km"] };
function cellText(entry, key) {
  if (entry === null || entry === undefined) return "n/a";
  if (typeof entry === "object") {
    var d = CELL[key] || [1, ""];
    return fx(entry.median, d[0]) + d[1] + " (" + fx(entry.lo, d[0]) + "-" + fx(entry.hi, d[0]) + ")";
  }
  return String(entry);
}
/* the km tile at the end of the day shows the bundle's figure for that day, not the running count */
function kmTileText(side, counted, atEnd) {
  var nums = (S.bundle && S.bundle.numbers) || {};
  if (atEnd) {
    if (side === "cur" && nums.km_today && nums.km_today.text) return String(nums.km_today.text);
    if (side === "new") {
      if (nums.km_new_today && nums.km_new_today.text) return String(nums.km_new_today.text);
      if (nums.km_today && nums.km_change_today && nums.km_today.value !== null &&
          nums.km_change_today.value !== null) {
        return fx(Number(nums.km_today.value) + Number(nums.km_change_today.value), 1);
      }
    }
  }
  return counted.toFixed(1);
}
function keepRows(rows) { var hasP = rows.some(function (r) { return r && r.way === "proposal"; }); return rows.filter(function (r) { return r && (r.way === "current" || r.way === "proposal" || (r.way === "textbook" && !hasP)); }); }
function metricRow(label, key) {
  var rows = keepRows((S.bundle && S.bundle.results && S.bundle.results.rows) || []);
  var tds = rows.map(function (r) { return "<td>" + esc(cellText(r[key], key)) + "</td>"; }).join("");
  return "<tr><th scope=\"row\">" + esc(label) + "</th>" + tds + "</tr>";
}
function update() {
  var scrub = document.getElementById("cmp-scrub");
  if (scrub && document.activeElement !== scrub) scrub.value = String(Math.round(S.t));
  if (scrub) scrub.style.setProperty("--f", (S.end ? S.t / S.end : 0).toFixed(4));
  var clk = document.getElementById("cmp-clock");
  /* the bar's clock floors the exact time to the minute, as the stage's own clock does, so the two never differ */
  if (clk) clk.textContent = fmtClock(Math.floor(S.clock0 + S.t));
  if (S.t < S.end) clearDone(); else showDone();
  var cur = null, nw = null;
  try { cur = S.ctlCur ? S.ctlCur.counters() : null; } catch (e) { /* ignore */ }
  try { nw = S.ctlNew ? S.ctlNew.counters() : null; } catch (e) { /* ignore */ }
  if (!cur) return;
  updateItemUI("cur", S.ctlCur);
  updateItemUI("new", S.ctlNew);
  setTile("cur", "on", cur.on + " of " + cur.due);
  setTile("cur", "left", String(cur.left));
  setTile("cur", "trips", String(cur.trips));
  var atEnd = S.t >= S.end;
  setTile("cur", "km", kmTileText("cur", cur.km, atEnd));
  if (nw) {
    setTile("new", "on", nw.on + " of " + nw.due);
    setTile("new", "left", String(nw.left));
    setTile("new", "trips", String(nw.trips));
    setTile("new", "km", kmTileText("new", nw.km, atEnd));
    markBetter("on", cur.on, nw.on, true);
    markBetter("left", cur.left, nw.left, false);
    markBetter("km", cur.km, nw.km, false);
  }
}
function setTile(side, name, text) {
  var el = document.getElementById("cmp-" + side + "-" + name);
  if (el) el.textContent = text;
}
function markBetter(name, cv, nv, highWins) {
  var ct = document.getElementById("cmp-cur-" + name + "-tile");
  var nt = document.getElementById("cmp-new-" + name + "-tile");
  if (!ct || !nt) return;
  ct.classList.remove("cmp-good", "cmp-bad");
  nt.classList.remove("cmp-good", "cmp-bad");
  if (cv === nv) return;
  var curWins = highWins ? cv > nv : cv < nv;
  ct.classList.add(curWins ? "cmp-good" : "cmp-bad");
  nt.classList.add(curWins ? "cmp-bad" : "cmp-good");
}
function recOption() {
  var b = S.bundle;
  if (!b || !b.recommended || !b.options) return null;
  for (var i = 0; i < b.options.length; i++) {
    if (b.options[i].id === b.recommended) return b.options[i];
  }
  return null;
}
function recChangesCrew() {
  var o = recOption();
  var cs = (o && o.changes) || [];
  for (var i = 0; i < cs.length; i++) {
    if (cs[i] && (cs[i].kind === "crew" || cs[i].rule === "crew")) return true;
  }
  return false;
}
function hasNew() {
  return !!(S.bundle && S.bundle.runs && S.bundle.runs.new);
}
function storyButtonsHTML(active) {
  return S.demoIds.map(function (id) {
    var cls = id === String(active).charAt(0) ? "cmp-story active" : "cmp-story";
    return "<button class=\"" + cls + "\" data-story=\"" + esc(id) + "\">" +
      esc(id + " \u00B7 " + (NAMES[id] || id)) + "</button>";
  }).join("");
}
function goalById(gid) {
  for (var i = 0; i < GOALS.length; i++) if (GOALS[i].id === gid) return GOALS[i];
  return null;
}
function goalChipsHTML(active) {
  var letter = String(active).charAt(0);
  var found = {};
  S.allIds.forEach(function (sid) {
    var m = /^([A-Z])-([a-z]+)$/.exec(sid);
    if (m && m[1] === letter) found[m[2]] = true;
  });
  var chips = [{ sid: letter, label: GOALS[0].label }];
  GOALS.slice(1).forEach(function (g) {
    if (found[g.id]) { chips.push({ sid: letter + "-" + g.id, label: g.label }); delete found[g.id]; }
  });
  Object.keys(found).sort().forEach(function (sfx) {
    chips.push({ sid: letter + "-" + sfx, label: sfx });
  });
  if (chips.length < 2) return "";
  return "<div class=\"cmp-goals\" id=\"cmp-goals\"><span class=\"cmp-goals-lead\">Goal:</span>" +
    chips.map(function (c) {
      return "<button class=\"cmp-goal" + (c.sid === active ? " active" : "") +
        "\" data-story=\"" + esc(c.sid) + "\">" + esc(c.label) + "</button>";
    }).join("") + "</div>";
}
function levLabels(list) {
  return (list || []).map(function (l) { return l && l.label ? String(l.label) : String(l); }).join(", ");
}
var GUARD_UNIT = { "90% of orders ready within": " min", "Picker-hours a day": " h" };
var UNIT_WORDS = { min: " min", h: " h", km: " km" };
function guardLineHTML(g) {
  var b0 = String(g.before), a0 = String(g.after);
  var us = g.unit !== undefined ? (UNIT_WORDS[g.unit] || "") : (GUARD_UNIT[String(g.label)] || "");
  var b = b0 + us, a = a0 + us;
  var na = parseFloat(a0), nb = parseFloat(b0);
  var noWorse = g.ok !== false && isFinite(na) && isFinite(nb) ? na <= nb : false;
  var cls, head, mark;
  if (g.ok === false) { cls = "bad"; head = "Worse"; mark = "✗"; }
  else if (noWorse) { cls = "ok"; head = "No worse"; mark = "✓"; }
  else { cls = "warn"; head = "Within the allowed margin"; mark = "✓"; }
  return "<li class=\"cmp-guard cmp-guard-" + cls + "\">" + esc(head + ": " + g.label + " " + b +
    " → " + a + " " + mark) + "</li>";
}
/* one compact line above the floors: the story's own claim, then each guard as a small tick */
function guardTickHTML(g) {
  var us = g.unit !== undefined ? (UNIT_WORDS[g.unit] || "") : (GUARD_UNIT[String(g.label)] || "");
  var na = parseFloat(g.after), nb = parseFloat(g.before);
  var cls = g.ok === false ? "bad" : (isFinite(na) && isFinite(nb) && na <= nb ? "ok" : "warn");
  return "<li class=\"cmp-tick cmp-tick-" + cls + "\">" + (g.ok === false ? "\u2717 " : "\u2713 ") +
    esc(g.label + " " + g.before + us + " → " + g.after + us) + "</li>";
}
function hasNum(x) { return x !== null && x !== undefined && x !== "" && isFinite(Number(x)); }
/* the goal's figure in plain words, for the headline ("-39% picker-hours a day") */
var METRIC_WORDS = { "Picker-hours a day": "picker-hours a day", "Walked a day": "distance walked a day",
  "Picker-hours per 100 orders shipped": "picker-hours per 100 orders", "90% of orders ready within": "time to get 90% of orders ready",
  "Cost per order": "cost per order", "People on shift": "people on shift" };
var GUARD_WORDS = { "Late orders a day": "late orders", "90% of orders ready within": "turnaround", "Picker-hours a day": "picker-hours" };
function metricWords(label) {
  var l = String(label || "");
  if (METRIC_WORDS[l]) return METRIC_WORDS[l];
  return /^[A-Z][a-z]/.test(l) ? l.charAt(0).toLowerCase() + l.slice(1) : l;
}
function guardWords(g) { return GUARD_WORDS[String(g.label)] || String(g.label).toLowerCase(); }
function listWords(a) { return a.length < 2 ? (a[0] || "") : a.slice(0, -1).join(", ") + " or " + a[a.length - 1]; }
function figureText(v, unit) {
  var n = Number(v);
  if (unit === "h" || unit === "km") return fx(n, 1);
  if (unit === "money") return "$" + fx(n, n < 100 ? 2 : 0);
  return fx(n, 0);
}
/* the change the headline prints: worked out from the two medians the plain line prints (rounded once, the way the claim
 * and the hero chip round it), else change_pct, which story_bundle has already rounded to 1 decimal */
function pctOf(gs) {
  var bm = Number(gs.before && gs.before.median), am = Number(gs.after && gs.after.median);
  if (isFinite(bm) && isFinite(am) && bm !== 0) return (am - bm) / Math.abs(bm) * 100;
  return Number(gs.change_pct);
}
function pctText(p) {
  var n = Number(p);
  if (Math.abs(n) < 0.5) return n < 0 ? "Under 1% less" : "Under 1% more";
  return (n < 0 ? "\u2212" : "+") + Math.round(Math.abs(n)) + "%";
}
/* the unit and what it is "per" after the two figures: "h a day", "km a day", "min", "per order" */
function unitWords(gs) {
  var l = String(gs.metric_label || ""), u = String(gs.unit || "");
  var suf = u === "h" || u === "km" || u === "min" ? " " + u : "";
  if (/ a day$/.test(l)) return suf + (u === "h" || u === "km" ? " a day" : "");
  if (/per 100 orders shipped$/.test(l)) return suf + " per 100 orders";
  if (/per order$/.test(l)) return suf + " per order";
  if (/^People on shift/.test(l)) return " people";
  return suf;
}
/* the checks in one quiet line: what held, what stayed within the margin, and (said first, never hidden) what got worse */
function checksSummary(guards) {
  var okNo = [], warn = [], bad = [];
  guards.forEach(function (g) {
    var na = parseFloat(g.after), nb = parseFloat(g.before);
    if (g.ok === false) bad.push(guardWords(g));
    else if (isFinite(na) && isFinite(nb) && na <= nb) okNo.push(guardWords(g));
    else warn.push(guardWords(g));
  });
  var parts = [];
  if (okNo.length) parts.push("no worse on " + listWords(okNo));
  if (warn.length) parts.push("within the allowed margin on " + listWords(warn));
  if (bad.length) return { cls: "bad", text: "Worse on " + listWords(bad) + (parts.length ? "; " + parts.join("; ") : "") };
  return { cls: warn.length ? "warn" : "ok", text: "Also " + parts.join("; ") };
}
/* the story's own claim, as it was before: used for older stories that carry no numbers */
function claimFallbackHTML(gs) {
  var claim = String(gs.claim), cut = claim.indexOf("; ");
  var main = cut > 0 ? claim.slice(0, cut) : claim, tail = cut > 0 ? claim.slice(cut) : "";
  return "<div class=\"cmp-claimbar\" id=\"cmp-claimbar\"><span class=\"cmp-goal-claim\" id=\"cmp-goal-claim\">" +
    "<span class=\"cmp-claim-main\">" + esc(main) + "</span>" +
    (tail ? "<span class=\"cmp-claim-tail\">" + esc(tail) + "</span>" : "") + "</span>" +
    (gs.guards && gs.guards.length ? "<ul class=\"cmp-guards cmp-ticks\" id=\"cmp-ticks\">" +
      gs.guards.map(guardTickHTML).join("") + "</ul>" : "") + "</div>";
}
/* one calm banner above the floors: a headline (the change), one plain line (the figures), and the checks folded into
 * one quiet line that opens with a press to show the numbers behind it */
function claimLineHTML() {
  var b = S.bundle || {};
  var gs = b.goal_summary || null;
  if (!gs || !gs.claim) return "";
  var haveNums = gs.before && gs.after && hasNum(gs.before.median) && hasNum(gs.after.median) && hasNum(gs.change_pct) &&
    hasNum(gs.better_days) && hasNum(gs.days) && Number(gs.days) > 0;
  if (!haveNums) return claimFallbackHTML(gs);
  var unit = String(gs.unit || "");
  var line = figureText(gs.before.median, unit) + " \u2192 " + figureText(gs.after.median, unit) + unitWords(gs) +
    " \u00B7 better on " + fx(gs.better_days, 0) + " of " + fx(gs.days, 0) + " test days";
  var html = "<div class=\"cmp-claimbar cmp-claimbar-calm\" id=\"cmp-claimbar\"><div class=\"cmp-goal-claim\" id=\"cmp-goal-claim\">" +
    "<span class=\"cmp-claim-head\"><b class=\"cmp-claim-pct\">" + esc(pctText(pctOf(gs))) + "</b> " +
    "<span class=\"cmp-claim-what\">" + esc(metricWords(gs.metric_label)) + "</span></span>" +
    "<span class=\"cmp-claim-line\">" + esc(line) + "</span></div>";
  if (gs.guards && gs.guards.length) {
    var cs = checksSummary(gs.guards);
    html += "<div class=\"cmp-guards cmp-checkswrap\" id=\"cmp-guards\"><details class=\"cmp-checks cmp-checks-" + cs.cls +
      "\" id=\"cmp-checks\"><summary><span class=\"cmp-checks-text\">" + esc(cs.text) + "</span>" +
      "<span class=\"cmp-checks-more cmp-checks-show\">Show the numbers</span>" +
      "<span class=\"cmp-checks-more cmp-checks-hide\">Hide the numbers</span></summary>" +
      "<ul class=\"cmp-ticks\" id=\"cmp-ticks\">" + gs.guards.map(guardTickHTML).join("") + "</ul></details></div>";
  }
  return html + "</div>";
}
function goalBandHTML() {
  var b = S.bundle || {};
  var g = b.goal || null;
  var def = g ? null : GOALS[0];
  var label = g ? en(g.label) || String(g.label) : def.label;
  var detail = g ? String(g.detail || "") : def.detail;
  var html = "<div class=\"cmp-goalband\" id=\"cmp-goalband\"><div class=\"cmp-goal-head\">Goal: " +
    esc(label) + (detail ? " (" + esc(detail) + ")" : "") + "</div>";
  if (g) {
    html += "<div class=\"cmp-goal-lev\">Muse may change: " + esc(levLabels(g.levers)) + "</div>";
    if (g.locked && g.locked.length) {
      html += "<div class=\"cmp-goal-lev\">Not touched: " + esc(levLabels(g.locked)) + "</div>";
    }
  }
  var gs = b.goal_summary || null;
  if (g && gs) {
    var basis = gs.basis || (gs.days ? "Before and after are medians of the " + fx(gs.days, 0) + " test days." : "");
    if (basis) html += "<div class=\"cmp-goal-basis\" id=\"cmp-goal-basis\">" + esc(String(basis)) + "</div>";
    if (gs.guards && gs.guards.length) {
      html += "<ul class=\"cmp-guardlist\">" + gs.guards.map(guardLineHTML).join("") + "</ul>";
    }
  }
  return html + "</div>";
}
function bindStories(el) {
  var btns = el.querySelectorAll("[data-story]");
  for (var i = 0; i < btns.length; i++) {
    (function (b) {
      b.addEventListener("click", function () {
        location.hash = "#compare?story=" + encodeURIComponent(b.getAttribute("data-story"));
      });
    })(btns[i]);
  }
}
/* the speed slider: a native range over OwnerStage's stops, with its label ("x300 . 1 hour in 12 s") beside it */
function speedBoxHTML() {
  var OS = global.OwnerStage;
  if (!OS || !OS.speedInputHtml) return "";
  return "<span id=\"cmp-speeds\" class=\"cmp-speeds\" role=\"group\" aria-label=\"Playback speed\">" +
    "<span class=\"cmp-speedlead\" aria-hidden=\"true\">Speed</span>" +
    OS.speedInputHtml("cmp-speedrange", "Playback speed").replace("<input ", "<input id=\"cmp-speed\" ") +
    "<span class=\"cmp-speedlabel\" id=\"cmp-speedlabel\"></span></span>";
}
/* a new speed, from the slider or a script: both floors take it at once and a playing day goes on at it */
function applySpeed(rate) {
  S.speed = rate;
  try { if (S.ctlCur) S.ctlCur.setSpeed(S.speed); } catch (e) { /* ignore */ }
  try { if (S.ctlNew) S.ctlNew.setSpeed(S.speed); } catch (e) { /* ignore */ }
  update();
}
function controlBarHTML() {
  var views = [["", "Whole floor"], ["order", "Zoom on the order"], ["dock", "Zoom on the dock"]].map(function (v) {
    return "<button class=\"cmp-view" + (v[0] === (S.view || "") ? " active" : "") + "\" data-view=\"" + v[0] +
      "\">" + v[1] + "</button>";
  }).join("");
  return "<div class=\"cmp-controls\" id=\"cmp-controls\" role=\"group\" aria-label=\"Playback controls\">" +
    "<div class=\"cmp-row cmp-row-main\">" +
    "<button id=\"cmp-play\" class=\"cmp-playbtn\" disabled>Loading\u2026</button>" +
    "<span id=\"cmp-clock\" class=\"cmp-clock\"></span>" +
    "<div class=\"cmp-timeline\" id=\"cmp-timeline\">" +
      "<div class=\"cmp-tl-marks\" id=\"cmp-tl-marks\">" + timelineMarksHTML() + "</div>" +
      "<input id=\"cmp-scrub\" type=\"range\" min=\"0\" max=\"" + Math.round(S.end) +
        "\" step=\"1\" value=\"0\" aria-label=\"Time scrubber\"></div>" +
    speedBoxHTML() + "</div>" +
    "<div class=\"cmp-row cmp-row-sub\">" +
    "<button id=\"cmp-back\">-10 min</button>" +
    "<button id=\"cmp-fwd\">+10 min</button>" +
    "<button id=\"cmp-end\">Skip to end of day</button>" +
    "<label class=\"cmp-follow\"><input type=\"checkbox\" id=\"cmp-follow\"> Follow an order</label>" +
    "<span class=\"cmp-views\" id=\"cmp-views\">" + views + "</span>" +
    "<span id=\"cmp-status\" class=\"cmp-status\" role=\"status\"></span></div>" +
    "</div>";
}
/* clock labels under the timeline and one mark where each truck leaves */
function timelineMarksHTML() {
  var end = S.end || 560, c0 = S.clock0 || 480, html = "", h;
  var runs = (S.bundle && S.bundle.runs) || {};
  var run = runs.current || runs.new || null;
  function pos(m) { return "calc(8px + (100% - 16px) * " + (Math.max(0, Math.min(end, m)) / end).toFixed(5) + ")"; }
  var first = Math.ceil(c0 / 60);
  for (h = first; h * 60 <= c0 + end; h++) {
    html += "<span class=\"cmp-tl-hour\" style=\"left:" + pos(h * 60 - c0) + "\">" +
      esc(fmtClock(h * 60).replace(":00 ", " ")) + "</span>";
  }
  ((run && run.trucks) || []).forEach(function (tk) {
    var d = Number(tk && tk.departs);
    if (!isFinite(d) || d < 0 || d > end) return;
    html += "<span class=\"cmp-tl-truck\" style=\"left:" + pos(d) + "\" aria-label=\"" +
      esc(String(tk.carrier || tk.id || "Truck") + " truck leaves at " + fmtClock(c0 + d)) + "\"><i></i>" +
      esc(fmtClock(c0 + d).replace(" ", "")) + "</span>";
  });
  return html;
}
/* where items are: the stage's own marks, in plain words, with a live count */
var LEGEND_UNIT = ["items", "items", "items", "items", "boxes", "boxes", "boxes"];
function legendHTML(side) {
  var OS = global.OpsStory;
  var items = OS && OS.legendItems ? OS.legendItems() : [];
  if (!items.length) return "";
  if (!S.marks) {
    S.marks = items.map(function (it) {
      try { return OS.markDataURL(it.state, 18); } catch (e) { return ""; }
    });
  }
  return "<div class=\"cmp-legend\" id=\"cmp-legend-" + side + "\" role=\"list\" aria-label=\"Where items are\">" +
    items.map(function (it, i) {
      return "<span class=\"cmp-lg\" role=\"listitem\">" +
        (S.marks[i] ? "<img width=\"18\" height=\"18\" alt=\"\" src=\"" + S.marks[i] + "\">" : "") +
        "<span class=\"cmp-lgl\">" + esc(it.label) + "</span>" +
        "<b class=\"cmp-lgn\" id=\"cmp-lgn-" + side + "-" + i + "\" data-unit=\"" + LEGEND_UNIT[i] + "\"></b>" +
        "<span class=\"cmp-lgu\" id=\"cmp-lgu-" + side + "-" + i + "\">" + LEGEND_UNIT[i] + "</span></span>";
    }).join("") + "</div>";
}
/* the sentence about the followed order sits above the floor, where the player bar never covers it */
function followLineHTML(side) {
  return "<p class=\"cmp-follow-line\" id=\"cmp-follow-" + side + "\" role=\"status\" hidden></p>";
}
function updateItemUI(side, ctl) {
  if (!ctl) return;
  var c = null;
  try { c = ctl.itemCounts(); } catch (e) { /* ignore */ }
  if (c) {
    var vals = [c.items[0], c.items[1], c.items[2], c.items[3], c.boxes.staged, c.boxes.truck, c.boxes.left];
    for (var i = 0; i < vals.length; i++) {
      var el = document.getElementById("cmp-lgn-" + side + "-" + i);
      var txt = fx(vals[i], 0);
      if (el && el.textContent !== txt) el.textContent = txt;
      var ul = document.getElementById("cmp-lgu-" + side + "-" + i);
      var uw = LEGEND_UNIT[i] === "boxes" ? (Number(vals[i]) === 1 ? "box" : "boxes") : (Number(vals[i]) === 1 ? "item" : "items");
      if (ul && ul.textContent !== uw) ul.textContent = uw;
    }
  }
  var fl = document.getElementById("cmp-follow-" + side);
  if (fl) {
    if (S.followRow === null || S.followRow === undefined) {
      if (!fl.hidden) { fl.hidden = true; fl.textContent = ""; }
    } else {
      var line = "";
      try { line = ctl.followText(); } catch (e) { /* ignore */ }
      fl.hidden = !line;
      if (fl.textContent !== line) fl.textContent = line;
    }
  }
}
/* follow one order: the first order of the typical worker's first tour, the same order on both sides */
function setFollowOrder(on) {
  S.followRow = null;
  if (on && S.ctlCur) {
    try { S.followRow = S.ctlCur.defaultFollowRow(); } catch (e) { S.followRow = null; }
  }
  try { if (S.ctlCur) S.ctlCur.setFollow(S.followRow); } catch (e) { /* ignore */ }
  try { if (S.ctlNew) S.ctlNew.setFollow(S.followRow); } catch (e) { /* ignore */ }
  update();
}
function tilesHTML(side) {
  var defs = [["on", "On the truck"], ["left", "Left behind"],
    ["trips", "Trips"], ["km", "Walked (km)"]];
  return "<div class=\"cmp-tiles\">" + defs.map(function (d) {
    return "<div class=\"cmp-tile\" id=\"cmp-" + side + "-" + d[0] + "-tile\">" +
      "<div class=\"cmp-val\" id=\"cmp-" + side + "-" + d[0] + "\">0</div>" +
      "<div class=\"cmp-cap\">" + d[1] + "</div></div>";
  }).join("") + "</div>";
}
function bindControls() {
  var play = document.getElementById("cmp-play");
  if (play) play.addEventListener("click", function () {
    if (!S.ready) return;
    /* at the end of the day Play starts the day again */
    if (!S.playing && S.t >= S.end - 1e-6) seekTo(0);
    setPlaying(!S.playing);
  });
  var back = document.getElementById("cmp-back");
  if (back) back.addEventListener("click", function () { setPlaying(false); seekTo(S.t - 10); });
  var fwd = document.getElementById("cmp-fwd");
  if (fwd) fwd.addEventListener("click", function () { setPlaying(false); seekTo(S.t + 10); });
  var scrub = document.getElementById("cmp-scrub");
  if (scrub) scrub.addEventListener("input", function () {
    setPlaying(false);
    seekTo(parseFloat(scrub.value) || 0);
  });
  var end = document.getElementById("cmp-end");
  if (end) end.addEventListener("click", function () { setPlaying(false); seekTo(S.end); });
  var spIn = document.getElementById("cmp-speed");
  S.speedCtl = null;
  if (spIn && global.OwnerStage && global.OwnerStage.wireSpeed) {
    S.speedCtl = global.OwnerStage.wireSpeed(spIn, document.getElementById("cmp-speedlabel"),
      function () { return S.speed; }, applySpeed);
  }
  var fol = document.getElementById("cmp-follow");
  if (fol) fol.addEventListener("change", function () {
    setFollowOrder(!!fol.checked);
    if (!fol.checked && S.view === "order") setView(null);
  });
  var vws = document.querySelectorAll("#cmp-views [data-view]");
  for (var vi = 0; vi < vws.length; vi++) {
    (function (b) {
      b.addEventListener("click", function () { setView(b.getAttribute("data-view") || null); });
    })(vws[vi]);
  }
  var cvs = document.querySelectorAll("#cmp-panels .cmp-mount");
  for (var ci = 0; ci < cvs.length; ci++) {
    (function (m) {
      m.addEventListener("click", function () {
        if (!hasNew()) return;
        toggleFocus(m.id === "cmp-mount-new" ? "new" : "cur");
      });
    })(cvs[ci]);
  }
  var fcur = document.getElementById("cmp-focus-cur");
  if (fcur) fcur.addEventListener("click", function () { toggleFocus("cur"); });
  var fnew = document.getElementById("cmp-focus-new");
  if (fnew) fnew.addEventListener("click", function () { toggleFocus("new"); });
}
/* a zoomed floor is a landscape window: the page crops the canvas to it */
function applyZoomBox() {
  var ms = document.querySelectorAll("#cmp-panels .cmp-mount");
  var vh = (global.OpsStory && global.OpsStory.ZOOM_VIEW_H) || 800;
  for (var i = 0; i < ms.length; i++) {
    ms[i].classList.toggle("cmp-zoomed", !!S.view);
    ms[i].style.aspectRatio = S.view ? "1280 / " + vh : "";
  }
}
/* what the floors show: the whole floor, the area around the followed order, or the dock */
function setView(v) {
  S.view = v || null;
  if (S.view === "order") {
    var fol = document.getElementById("cmp-follow");
    if (fol && !fol.checked) { fol.checked = true; setFollowOrder(true); }
  }
  try { if (S.ctlCur) S.ctlCur.setZoom(S.view); } catch (e) { /* ignore */ }
  try { if (S.ctlNew) S.ctlNew.setZoom(S.view); } catch (e) { /* ignore */ }
  applyZoomBox();
  var vws = document.querySelectorAll("#cmp-views [data-view]");
  for (var i = 0; i < vws.length; i++) {
    vws[i].classList.toggle("active", (vws[i].getAttribute("data-view") || "") === (S.view || ""));
  }
  update();
}
function toggleFocus(side) {
  S.focus = (S.focus === side) ? null : side;
  var panels = document.getElementById("cmp-panels");
  if (panels) {
    panels.classList.toggle("cmp-focus-cur", S.focus === "cur");
    panels.classList.toggle("cmp-focus-new", S.focus === "new");
  }
  var fcur = document.getElementById("cmp-focus-cur");
  var fnew = document.getElementById("cmp-focus-new");
  if (fcur) fcur.textContent = S.focus === "cur" ? "Show both" : "Focus";
  if (fnew) fnew.textContent = S.focus === "new" ? "Show both" : "Focus";
}
function mountCtrls() {
  var gen = S.gen;
  S.ready = false;
  var b = S.bundle;
  S.clock0 = (b.runs && b.runs.current && b.runs.current.clock0 !== undefined) ? b.runs.current.clock0 : 480;
  /* the first floor in one frame, the second in the next, so the page paints between them */
  var step = function (fn) {
    try { requestAnimationFrame(function () { if (gen === S.gen) fn(); }); } catch (e) { fn(); }
  };
  step(function () {
    mountSide("cur");
    step(function () {
      mountSide("new");
      step(function () { finishMount(gen); });
    });
  });
}
function mountSide(which) {
  var b = S.bundle;
  var curMount = document.getElementById("cmp-mount-cur");
  var newMount = document.getElementById("cmp-mount-new");
  var runs = b.runs || {};
  var model = b.views || null;
  var hgt = canvasHeight();
  function cssW(el) {
    try { return Math.max(280, el.clientWidth || 620); } catch (e) { return 620; }
  }
  if (which === "cur" && curMount && !S.ctlCur) {
    S.ctlCur = global.OpsStory.mount(curMount,
      { cur: runs.current, new: runs.new || null, model: model },
      { t: 0, speed: S.speed, play: false, way: "cur", focus: "auto",
        clock: "auto", dpr: 1, lang: "en", cssWidth: cssW(curMount),
        side: "none", people: "all", freeze: false, height: hgt, legend: false, scenes: false });
  }
  if (which === "new" && newMount && hasNew() && !S.ctlNew) {
    S.ctlNew = global.OpsStory.mount(newMount,
      { cur: runs.current, new: runs.new || null, model: model },
      { t: 0, speed: S.speed, play: false, way: "new", focus: "auto",
        clock: "auto", dpr: 1, lang: "en", cssWidth: cssW(newMount),
        side: "none", people: "all", freeze: false, height: hgt, legend: false, scenes: false });
  }
}
/* the legends sit just above the sticky player bar (css reads --cmp-bar-h), so the bar never covers them */
function syncBarHeight() {
  var el = root();
  var bar = document.getElementById("cmp-controls");
  if (!el || !bar) return;
  var h = 0;
  try {
    h = bar.getBoundingClientRect().height;
    if (!h) {
      /* phone: the playback row is the bar */
      var row = bar.querySelector(".cmp-row-main");
      h = row ? row.getBoundingClientRect().height : 0;
    }
  } catch (e) { h = 0; }
  if (h > 0) el.style.setProperty("--cmp-bar-h", Math.round(h) + "px");
  if (!S.barObs && global.ResizeObserver) {
    try {
      S.barObs = new global.ResizeObserver(function () { syncBarHeight(); });
      S.barObs.observe(bar);
      var row2 = bar.querySelector(".cmp-row-main");
      if (row2) S.barObs.observe(row2);
    } catch (e2) { S.barObs = null; }
  }
}
function finishMount(gen) {
  if (gen !== S.gen) return;
  try {
    S.end = S.ctlCur ? S.ctlCur.endMin() : 0;
  } catch (e) { S.end = 0; }
  if (!S.end || !isFinite(S.end)) S.end = 560;
  var scrub = document.getElementById("cmp-scrub");
  if (scrub) scrub.max = String(Math.round(S.end));
  var marks = document.getElementById("cmp-tl-marks");
  if (marks) marks.innerHTML = timelineMarksHTML();
  S.t = 0;
  S.followRow = null;
  try { if (S.ctlCur) S.ctlCur.seek(0); } catch (e) { /* ignore */ }
  try { if (S.ctlNew) S.ctlNew.seek(0); } catch (e) { /* ignore */ }
  if (S.view) {
    try { if (S.ctlCur) S.ctlCur.setZoom(S.view); } catch (e) { /* ignore */ }
    try { if (S.ctlNew) S.ctlNew.setZoom(S.view); } catch (e) { /* ignore */ }
    applyZoomBox();
  }
  setPlaying(false);
  update();
  syncBarHeight();
  /* both floors are drawn: Play is ready */
  S.ready = true;
  var pb = document.getElementById("cmp-play");
  if (pb) { pb.disabled = false; pb.textContent = "Play"; }
}
function canvasHeight() {
  var runs = (S.bundle && S.bundle.runs) || {};
  var xs = [], ys = [];
  [runs.current, runs.new].forEach(function (run) {
    var slots = (run && run.layout && run.layout.slots) || [];
    for (var i = 0; i < slots.length; i++) { xs.push(slots[i][3]); ys.push(slots[i][4]); }
  });
  if (!xs.length) return 720;
  var fw = Math.max(1e-6, Math.max.apply(null, xs) - Math.min.apply(null, xs) + 2);
  var fh = Math.max(1e-6, Math.max.apply(null, ys) - Math.min.apply(null, ys) + 2);
  /* same fit as the renderer: the floor fills FILL of the 1280 width; 227 = apron + band */
  var sc = (1280 * FILL) / fw;
  return Math.max(720, Math.min(1600, Math.ceil(sc * fh + 24 + 227)));
}
function ruleLabel(rule) {
  var lines = (S.bundle && S.bundle.current_way && S.bundle.current_way.lines) || [];
  for (var i = 0; i < lines.length; i++) {
    if (lines[i].id === rule) return en(lines[i].label) || String(rule);
  }
  /* a lever with no line in the current way (a pickup change) is named like the owner screens name it */
  if (LEVERS[rule]) return LEVERS[rule];
  return String(rule);
}
function changesHTML(rec) {
  var changes = rec && rec.changes ? rec.changes.filter(function (c) {
    return en(c.from_short) !== en(c.to_short);
  }) : [];
  if (!rec || !hasNew() || !changes.length) return "";
  return "<div class=\"cmp-changes\" id=\"cmp-changes\"><h3>What Meta Muse changed</h3><ul>" +
    changes.map(function (c) {
      return "<li><span class=\"cmp-rule\">" + esc(ruleLabel(c.rule)) + ":</span> <s>" +
        esc(en(c.from_short)) + "</s> <span class=\"cmp-arrow\">&#8594;</span> <b>" +
        esc(en(c.to_short)) + "</b></li>";
    }).join("") + "</ul></div>";
}
var REASON_PLAIN = {
  "already tested": "repeated an idea already tested",
  "invalid change": "not a valid setting for this floor",
  "not allowed": "changes something that may not be changed",
  "too many changes": "too many changes at once"
};
/* label and reason of an invalid idea; older bundles only keep them in improve.rounds */
function invalidFacts(b, idea) {
  var label = en(idea.practice) || en(idea["ti"+"tle"]);
  var reason = en(idea.reason);
  if (label === String(idea.id)) label = "";
  try {
    ((b && b.improve && b.improve.rounds) || []).forEach(function (rnd) {
      ((rnd && rnd.ideas) || []).forEach(function (old) {
        if (old && old.id === idea.id) {
          if (!label) label = String(old.muse_label || old.lever || "");
          if (!reason) reason = en(old.reason);
        }
      });
    });
  } catch (e) { /* ignore */ }
  var m = /i(\d+)$/.exec(String(idea.id));
  return { label: label || ("Idea " + (m ? m[1] : String(idea.id))),
           reason: REASON_PLAIN[reason] || reason || "could not be built as a way of working" };
}
function ideaName(idea) {
  var n = en(idea.practice) || en(idea.title);
  if ((!n || n === idea.id) && idea.verdict === "invalid") return invalidFacts(S.bundle, idea).label;
  if (!n || n === idea.id) {
    var m = /i(\d+)$/.exec(String(idea.id));
    return "Idea " + (m ? m[1] : String(idea.id));
  }
  return n;
}
function ideaHours(idea) {
  var nums = (S.bundle && S.bundle.numbers) || {};
  return idea.hours_week ? nums[idea.hours_week] : null;
}
/* the chart's own model: the same one step 4 and the live card draw from; null with no muse_live.js */
function foundModel() {
  if (!global.OwnerLive) return null;
  if (S.model && S.model.b === S.bundle) return S.model.m;
  var m = null;
  try { m = global.OwnerLive.modelFromBundle(S.bundle); } catch (e) { m = null; }
  S.model = { b: S.bundle, m: m };
  return m;
}
function ideaPoint(id) {
  var m = foundModel(), found = null;
  if (m) (m.points || []).forEach(function (p) { if (p.id === id) found = p; });
  return found;
}
function ideaOutcome(idea) {
  var v = idea.verdict;
  if (v === "verified") {
    var dtt = daysTestedText(S.bundle);
    var txt = "passed the " + (dtt ? dtt + " " : "") + "test days";
    var m = foundModel(), pt = ideaPoint(idea.id);
    if (m && m.axis && m.axis.suffix !== "h a week" && pt && pt.state === "passed") {
      /* a goal story: the saving is the goal's own measure, from the dot */
      var vt = global.OwnerLive.valueText(m, pt.value);
      return { cls: "ok", text: txt + ": " + (m.axis.unit === "min" || m.axis.unit === "count" ? "" : "saves ") + vt };
    }
    var h = ideaHours(idea);
    if (h && h.text !== undefined && h.text !== null) {
      txt += ": saves " + h.text + " picker-hours a week";
      if (h.lo_text !== undefined && h.hi_text !== undefined) {
        txt += " (" + h.lo_text + "-" + h.hi_text + ")";
      }
    }
    return { cls: "ok", text: txt };
  }
  if (v === "rejected") {
    var why = en(idea.reason);
    return { cls: "warn", text: "did not pass the test days" + (why ? ": " + why : "") };
  }
  if (v === "screened_out") {
    return { cls: "warn", text: en(idea.reason) === "not tested" ? "could not be tested" : "lost on the trial days" };
  }
  return { cls: "off", text: "could not run: " + invalidFacts(S.bundle, idea).reason };
}
/* best-so-far chart of the ideas in the order they were proposed; it keeps its marks readable from 3 rounds to 20 */
function foundChartHTML(ideas, recId) {
  var m = foundModel();
  if (!m) return "";
  /* a chart bug draws no chart and leaves the rest of the page */
  try {
    return global.OwnerLive.blockHtml(m, { width: global.OwnerLive.widthOf(root(), 440), replay: true, cls: "cmp-chart" });
  } catch (e) { return ""; }
}
function wireFound() {
  var m = foundModel(), el = document.getElementById("cmp-found");
  if (!m || !el) return;
  try { global.OwnerLive.wireBlock(el, m, { width: global.OwnerLive.widthOf(root(), 440), replay: true, cls: "cmp-chart" }); } catch (e) { /* ignore */ }
}
function plural(n, one, many) { return fx(n, 0) + " " + (Number(n) === 1 ? one : many); }
/* the number of rounds Muse ran: the story's own count when it carries one, else the highest idea round, else 3 */
function roundCount(b, ideas) {
  var f = (b && b.funnel) || {};
  var n = Number(f.n_rounds);
  if (isFinite(n) && n >= 1) return Math.floor(n);
  var mx = 0;
  ideas.forEach(function (idea) {
    var r = Number(idea.round);
    if (isFinite(r) && r > mx) mx = r;
  });
  return mx >= 1 ? Math.floor(mx) : 3;
}
/* the one sentence that opens the section, with the real numbers */
function foundSentence(b, ideas, chosen) {
  var passed = ideas.filter(function (idea) { return idea.verdict === "verified"; }).length;
  var days = daysTestedText(b) || "20";
  var s = "Meta Muse tried " + plural(ideas.length, "idea", "ideas") + " over " + plural(roundCount(b, ideas), "round", "rounds") + "; ";
  if (!passed) return s + "none passed the " + days + " test days.";
  return s + fx(passed, 0) + " passed the " + days + " test days" + (chosen && hasNew() ? ", and the recommended one is the way shown above." : ".");
}
/* Muse's own sentence is called Muse's explanation; a code sentence says what it is */
function ideaWhyHTML(idea) {
  var ex = en(idea.explanation).replace(/^\s*Muse[\u2019']s explanation:\s*/i, "");
  if (idea.verdict !== "verified" || !ex) return "";
  var exMuse = !!(idea.explanation && typeof idea.explanation === "object" && idea.explanation.source === "muse");
  return "<div class=\"cmp-idea-why\">" + (exMuse ? "Muse\u2019s explanation: " : "What this change does: ") + esc(ex) + "</div>";
}
/* in the round list a row stays two short lines; Muse's sentence opens with one press */
function ideaMoreHTML(idea) {
  var why = ideaWhyHTML(idea);
  return why ? "<details class=\"cmp-rmore\"><summary>Why</summary>" + why + "</details>" : "";
}
/* the chosen idea, as the one highlighted card */
function chosenCardHTML(idea) {
  var o = ideaOutcome(idea);
  return "<div class=\"cmp-idea cmp-" + o.cls + " cmp-chosen\" id=\"cmp-chosen-card\" data-idea=\"" + esc(idea.id) + "\">" +
    "<span class=\"cmp-chosen-tag\">chosen</span>" +
    "<div class=\"cmp-idea-name\">" + esc(ideaName(idea)) + "</div>" +
    "<div class=\"cmp-idea-out\">" + esc(o.text) + "</div>" +
    ideaWhyHTML(idea) +
    (isFinite(Number(idea.round)) ? "<div class=\"cmp-idea-where\">Found in round " + esc(String(Number(idea.round))) + "</div>" : "") +
    "</div>";
}
/* one compact row per idea: its name and how it did */
function ideaRowHTML(idea, recId) {
  var o = ideaOutcome(idea);
  var chosen = idea.id === recId;
  return "<div class=\"cmp-rrow cmp-" + o.cls + (chosen ? " cmp-rrow-chosen" : "") + "\" data-idea=\"" + esc(idea.id) + "\">" +
    "<span class=\"cmp-rname\">" + esc(ideaName(idea)) + (chosen ? " <span class=\"cmp-rtag\">chosen</span>" : "") + "</span>" +
    "<span class=\"cmp-rout\">" + esc(o.text) + "</span>" +
    (chosen ? "" : ideaMoreHTML(idea)) + "</div>";
}
function foundHTML() {
  var b = S.bundle;
  var ideas = (b.funnel && b.funnel.ideas) || [];
  var html = "<div class=\"cmp-found\" id=\"cmp-found\"><h3>How Meta Muse found this way</h3>";
  if (!ideas.length) {
    if (b.funnel && b.funnel.asked === false) {
      return html + "<p class=\"cmp-found-none\">Muse has not been asked yet for this floor, " +
        "so nothing has been updated yet.</p></div>";
    }
    if (b.funnel && b.funnel.muse_offline) {
      return html + "<p class=\"cmp-found-none\">" + esc(MUSE_OFF_TEXT) + "</p></div>";
    }
    return html + "<p class=\"cmp-found-none\">Muse sent no usable ideas for this floor, " +
      "so nothing has been updated yet.</p></div>";
  }
  var cm = foundModel();
  var ctitle = "Chart: " + (cm && cm.axis ? String(cm.axis.label).toLowerCase() : "picker-hours saved a week") + " by each verified idea";
  var recId = b.recommended || null;
  var chosen = null;
  ideas.forEach(function (idea) { if (recId && idea.id === recId) chosen = idea; });
  /* the rounds Muse ran, in order (any number of them) */
  var seen = {}, rds = [];
  ideas.forEach(function (idea) {
    var r = Number(idea.round);
    if (!isFinite(r)) r = 1;
    if (!seen[r]) { seen[r] = true; rds.push(r); }
  });
  rds.sort(function (x, y) { return x - y; });
  html += "<p class=\"cmp-found-line\" id=\"cmp-found-line\">" + esc(foundSentence(b, ideas, chosen)) + "</p>" +
    "<div class=\"cmp-found-grid\"><div class=\"cmp-found-main\">" + (chosen ? chosenCardHTML(chosen) : "") + "</div>" +
    "<div class=\"cmp-chart-box\"><p class=\"cmp-chart-title\" id=\"cmp-chart-title\">" + esc(ctitle) + "</p>" +
    foundChartHTML(ideas, recId) + "</div></div>";
  /* the round-by-round list opens with one press, so twenty rounds do not make the page long */
  html += "<details class=\"cmp-rounds-details\" id=\"cmp-rounds-details\"><summary>See every idea, round by round (" +
    esc(plural(ideas.length, "idea", "ideas")) + ")</summary><div class=\"cmp-rounds\">";
  rds.forEach(function (rd) {
    html += "<div class=\"cmp-round\" data-round=\"" + rd + "\"><h4>Round " + rd + "</h4>";
    ideas.forEach(function (idea) {
      var r = Number(idea.round);
      if (!isFinite(r)) r = 1;
      if (r === rd) html += ideaRowHTML(idea, recId);
    });
    html += "</div>";
  });
  return html + "</div></details></div>";
}
function render() {
  var el = root();
  if (!el) return;
  var b = S.bundle;
  var id = S.storyId;
  var rec = recOption();
  var dayLine = en(b.day && b.day.label) || "a test day";
  var owner = (b.site && b.site.owner_name) ? String(b.site.owner_name) : "";
  var disc = en(b.disclosure);
  /* the floors come first; the day shown and the disclaimer sit right under them, the rest of the goal text in Details */
  var detailsHtml = "<details class=\"cmp-details\" id=\"cmp-details\"><summary>Details</summary>" +
    "<div class=\"cmp-details-body\">" + goalBandHTML() +
    "<p class=\"cmp-head\">" + (recChangesCrew() ? "Same orders, same day. " : "Same orders, same people, same day. ") +
      (recChangesCrew() ? "The way of working and the crew change." : "Only the way of working changes.") + "</p>";
  var subHtml = "<p class=\"cmp-sub\">" + esc(dayLine) + (owner ? " \u00B7 " + esc(owner) : "") +
    (disc ? " \u00B7 <span class=\"cmp-disc\">" + esc(disc) + "</span>" : "") + "</p>";
  if (b.goal_summary) {
    var nums = b.numbers || {};
    var nOrd = nums.n_orders_shown && nums.n_orders_shown.text;
    detailsHtml += "<p class=\"cmp-basis\" id=\"cmp-basis\">The tiles on the floors follow the one day shown (" + esc(dayLine) +
      (nOrd ? ", " + esc(String(nOrd)) + " orders" : "") + "). The goal figures in the claim line are medians of the " +
      esc(fx(b.goal_summary.days || 0, 0)) + " test days.</p>";
  }
  detailsHtml += "</div></details>";
  var html = "<div class=\"cmp-wrap\">" +
    "<div class=\"cmp-top\"><div class=\"cmp-stories\">" + storyButtonsHTML(id) + "</div>" +
    goalChipsHTML(id) + "</div>" + (b.unchecked === true ? "<p class=\"cmp-unchecked mc-unchecked\" id=\"cmp-unchecked\">" + UNCHECKED_LINE + "</p>" : "") +
    claimLineHTML() + "<div class=\"cmp-stage\" id=\"cmp-stage\">";
  if (!hasNew()) {
    var vline = en(b.verdict && b.verdict.line);
    var fun = b.funnel || {};
    var noNew;
    if (fun.asked === false) {
      /* Muse was never asked: nothing was tested, so there is no verdict on the test days */
      noNew = "Muse has not been asked yet for this floor, so there is no updated way to show.";
      vline = "";
    } else if (fun.muse_offline) {
      noNew = "Muse is off in this studio, so there is no updated way to show.";
      vline = "";
    } else {
      noNew = "No change passed the checks on this floor\u2019s test days, so there is no updated way to show.";
    }
    html += "<div id=\"cmp-panels\" class=\"cmp-panels cmp-single\">" +
      "<div class=\"cmp-panel cmp-cur\" id=\"cmp-panel-cur\">" +
      "<div class=\"cmp-panel-head\"><span class=\"cmp-accent\"></span>Your way</div>" +
      tilesHTML("cur") + followLineHTML("cur") +
      "<div class=\"cmp-mount\" id=\"cmp-mount-cur\"></div>" + legendHTML("cur") + "</div></div>" +
      controlBarHTML() + "</div>" +
      "<p class=\"cmp-note\" id=\"cmp-no-new\">" + esc(noNew) +
      (vline ? " " + esc(vline) + "." : "") + "</p>";
  } else {
    var prac = en(rec && rec.practice);
    html += "<div id=\"cmp-panels\" class=\"cmp-panels\">" +
      "<div class=\"cmp-panel cmp-cur\" id=\"cmp-panel-cur\">" +
      "<div class=\"cmp-panel-head\"><span class=\"cmp-accent\"></span><span class=\"cmp-head-text\">Your way</span>" +
      "<button id=\"cmp-focus-cur\">Focus</button></div>" +
      tilesHTML("cur") + followLineHTML("cur") +
      "<div class=\"cmp-mount\" id=\"cmp-mount-cur\"></div>" + legendHTML("cur") + "</div>" +
      "<div class=\"cmp-panel cmp-new\" id=\"cmp-panel-new\">" +
      "<div class=\"cmp-panel-head\"><span class=\"cmp-accent\"></span><span class=\"cmp-head-text\">" + NEW_WAY_LABEL +
      (prac ? "<span class=\"cmp-head-prac\">" + esc(prac) + "</span>" : "") + "</span>" +
      "<button id=\"cmp-focus-new\">Focus</button></div>" +
      tilesHTML("new") + followLineHTML("new") +
      "<div class=\"cmp-mount\" id=\"cmp-mount-new\"></div>" + legendHTML("new") + "</div></div>" +
      controlBarHTML() + "</div>";
  }
  html += subHtml + detailsHtml;
  html += foundHTML();
  html += changesHTML(rec);
  if (hasNew() && b.results && b.results.rows && b.results.rows.length) {
    var rows = keepRows(b.results.rows);
    var head = "<tr><th></th>" + rows.map(function (r) {
      return "<th>" + esc(r.way === "current" ? "Your way" : NEW_WAY_LABEL) + "</th>";
    }).join("") + "</tr>";
    html += "<div class=\"cmp-below\"><h3>Medians over " + esc(fx(b.results.days, 0)) + " test days</h3>" +
      "<div class=\"table-scroll\"><table id=\"cmp-table\">" + head +
      metricRow("Picker-hours a day", "picker_hours_day") +
      metricRow("Late orders a day", "late_orders_day") +
      metricRow("Walked a day", "km_day") +
      metricRow("90% of orders ready within", "lead_p90_min") +
      "</table></div>";
    if (b.verdict && en(b.verdict.line)) {
      html += "<p class=\"cmp-verdict\">" + esc(en(b.verdict.line)) + "</p>";
    }
    var hw = b.numbers && b.numbers.hours_week;
    var my = b.numbers && b.numbers.money_year;
    var moneyOk = !(b.goal && b.goal.money_applies === false);
    if (hw && hw.text && !moneyOk) {
      html += "<p class=\"cmp-frees\">Frees about " + esc(String(hw.text)) + " picker-hours a week.</p>";
    } else if (hw && my && hw.text && my.text) {
      html += "<p class=\"cmp-frees\">Frees about " + esc(String(hw.text)) +
        " picker-hours a week, worth " + esc(String(my.text)) +
        " a year at your wage (time, not cash).</p>";
    }
    html += "<p><a href=\"#owner?story=" + encodeURIComponent(id) +
      "&amp;screen=5\">See the full plan</a></p></div>";
  }
  html += "<p class=\"cmp-key\">" + esc(KEY_LINE) + "</p></div>";
  el.innerHTML = html;
  wireFound();
  bindStories(el);
  bindControls();
  mountCtrls();
}
function fetchJSON(url) {
  return fetch(url).then(function (r) {
    if (!r.ok) throw new Error("GET " + url + ": " + r.status);
    return r.json();
  });
}
function loadStory(id, isDefault) {
  /* the same story already on its way: nothing to do; another story: the latest request wins */
  if (S.loading && S.loadingId === id) return;
  var req = ++S.reqSeq;
  S.loading = true;
  S.loadingId = id;
  destroyCtrls();
  S.focus = null;
  var el = root();
  if (el) el.innerHTML = "<p class=\"cmp-loading\">Loading floor " + esc(id) + "\u2026</p>";
  fetchJSON("/api/v4/stories/index").then(function (idx) {
    S.allIds = ((idx && idx.stories) || []).map(String);
    var ids = S.allIds.filter(function (s) { return /^[A-Z]$/.test(s); });
    if (ids.length) S.demoIds = ids;
    return fetchJSON("/api/v4/stories/" + encodeURIComponent(id));
  }).then(function (b) {
    if (req !== S.reqSeq) return null;
    if (isDefault && (!b.runs || !b.runs.new)) {
      var next = null;
      for (var i = 0; i < S.demoIds.length; i++) {
        if (S.demoIds[i] !== id) { next = S.demoIds[i]; break; }
      }
      if (next) {
        return fetchJSON("/api/v4/stories/" + encodeURIComponent(next)).then(function (b2) {
          if (b2.runs && b2.runs.new) return { bundle: b2, id: next };
          return { bundle: b, id: id };
        });
      }
    }
    return { bundle: b, id: id };
  }).then(function (found) {
    if (req !== S.reqSeq || !found) return;
    S.loading = false;
    S.loadingId = null;
    S.bundle = found.bundle;
    S.storyId = found.id;
    S.speed = 300;
    render();
  }).catch(function (err) {
    if (req !== S.reqSeq) return;
    S.loading = false;
    S.loadingId = null;
    if (el) el.innerHTML = "<p class=\"cmp-loading\">Could not load floor " +
      esc(id) + ".</p>";
  });
}
var FloorCompare = {
  /* a script sets the speed: the floors take it and the slider moves to the nearest stop */
  setSpeed: function (rate) {
    var r = Number(rate);
    if (!isFinite(r) || r <= 0) return;
    applySpeed(r);
    if (S.speedCtl) S.speedCtl.show(r);
  },
  getSpeed: function () { return S.speed; },
  onShow: function () {
    var p = parseHash();
    if (p.base !== "compare") return;
    if (!S.bound) {
      S.bound = true;
      global.addEventListener("resize", syncBarHeight);
      document.addEventListener("keydown", function (ev) {
        var q = parseHash();
        if (q.base !== "compare") return;
        if (ev.key === " ") { ev.preventDefault(); setPlaying(!S.playing); }
      });
    }
    var id = p.q.story || null;
    if (!id) {
      if (S.storyId && S.bundle) { update(); return; }
      loadStory("A", true);
      return;
    }
    if (S.storyId !== id || (!S.ctlCur && !S.loading)) {
      loadStory(id);
    } else {
      update();
    }
  }
};
global.FloorCompare = FloorCompare;
})(window);
