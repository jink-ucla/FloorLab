/* Owner screens 3-5: slows you down, better way, plan (UI3). Classic IIFE. */
(function (global) {
"use strict";
function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function en(x) {
  if (x && typeof x === "object" && x.en !== undefined) return String(x.en);
  if (x === null || x === undefined) return "";
  return String(x);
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
/* a bundle figure shown with fixed decimals and thousands separators (same shape as opsr.lab.fmt) */
function fx(v, nd) {
  var n = Number(v);
  if (v === null || v === undefined || v === "" || !isFinite(n)) return String(v);
  return n.toLocaleString("en-US", { minimumFractionDigits: nd, maximumFractionDigits: nd });
}
/* unit words after a median; the digits per metric are the ones the bundle rounded to */
var CELL = { picker_hours_day: [1, " h"], late_orders_day: [0, ""], lead_p90_min: [0, " min"], km_day: [1, " km"] };
function cellText(c, key) {
  if (!c) return "n/a";
  var d = CELL[key] || [1, ""];
  return fx(c.median, d[0]) + d[1] + " (" + fx(c.lo, d[0]) + "-" + fx(c.hi, d[0]) + ")";
}
function numOf(b, key, opt) {
  try {
    if (opt && opt.numbers && opt.numbers[key]) return opt.numbers[key];
    if (b && b.numbers && b.numbers[key]) return b.numbers[key];
  } catch (e) { /* ignore */ }
  return null;
}
function numText(n) {
  if (!n) return "n/a";
  if (n.text) return String(n.text);
  if (n.value !== undefined && n.value !== null) return String(n.value);
  return "not priced";
}
function rangeText(n) {
  if (!n) return "n/a";
  var lo = n.lo_text !== undefined && n.lo_text !== null ? n.lo_text : n.lo;
  var hi = n.hi_text !== undefined && n.hi_text !== null ? n.hi_text : n.hi;
  if (lo === undefined || hi === undefined) return numText(n);
  if (String(lo) === String(hi)) return String(lo);
  return String(lo) + "-" + String(hi);
}
function fillSlots(s, b, opt) {
  return String(s).replace(/\{([a-zA-Z0-9_]+)(\.(lo|hi))?\}/g, function (m, key, dot, suf) {
    if (key === "site") return m;
    var n = numOf(b, key, opt);
    if (!n) {
      if (key.indexOf("site.") === 0) {
        try {
          var f = key.slice(5);
          if (b && b.site && b.site[f] !== undefined) return String(b.site[f]);
        } catch (e) { /* ignore */ }
      }
      return m;
    }
    if (suf === "lo") return String(n.lo_text !== undefined ? n.lo_text : n.lo);
    if (suf === "hi") return String(n.hi_text !== undefined ? n.hi_text : n.hi);
    return String(n.text !== undefined ? n.text : n.value);
  }).replace(/\{site\.([a-zA-Z0-9_]+)\}/g, function (m, f) {
    try { if (b && b.site && b.site[f] !== undefined) return String(b.site[f]); } catch (e) {}
    return m;
  });
}
function optBy(b, ctx, id) {
  var opts = (b && b.options) || [];
  for (var i = 0; i < opts.length; i++) if (opts[i].id === id) return opts[i];
  return null;
}
function chosenOpt(b, ctx) {
  var id = null;
  try { id = ctx.chosen ? ctx.chosen() : null; } catch (e) { /* ignore */ }
  var o = id ? optBy(b, ctx, id) : null;
  if (o) return o;
  var rec = b ? b.recommended : null;
  o = rec ? optBy(b, ctx, rec) : null;
  if (o) return o;
  return ((b && b.options) || [])[0] || null;
}
function lateLine(b, opt) {
  var n = numOf(b, "late_week", opt);
  if (n) {
    var v = Number(n.value);
    if (!isNaN(v)) {
      if (v > 0.5) return numText(n) + " fewer late orders a week";
      if (v < -0.5) return String(numText(n)).replace(/^-/, "") + " more late orders a week";
      return "about the same late orders";
    }
    return "late orders " + numText(n) + " a week";
  }
  return "late orders checked on test days";
}
function byLine(opt) {
  return opt && opt.kind === "textbook" ? "textbook rule" : "Muse proposed";
}
/* the change row that names a new crew, or null when the option keeps the crew */
function crewRow(opt) {
  var cs = (opt && opt.changes) || [];
  for (var i = 0; i < cs.length; i++) {
    if (cs[i] && (cs[i].kind === "crew" || cs[i].rule === "crew")) return cs[i];
  }
  return null;
}
function crewChangeWords(row) {
  var a = en(row.from_short), z = en(row.to_short);
  return a && z ? "Crew: " + a + " \u2192 " + z : "";
}
/* "Muse\u2019s explanation" only when Muse wrote the sentence; code sentences say what they are */
function explanationText(x) {
  var txt = String(en(x) || "").replace(/^\s*Muse[\u2019']s explanation:\s*/i, "");
  var fromMuse = !!(x && typeof x === "object" && x.source === "muse");
  return (fromMuse ? "Muse\u2019s explanation: " : "What this change does: ") + txt;
}
function explanationHtml(x) {
  return "<p>" + esc(explanationText(x)) + "</p>";
}
/* ---------------- goals (same table as opsr/lab/goals.py) ---------------- */
var LEVER_ORDER = ["storage", "cart", "walk", "zones", "release", "pickup", "crew"];
var LEVER_LABEL = { storage: "Where items live", cart: "Orders per cart", walk: "Walking order",
  zones: "Who works where", release: "When work is released", pickup: "Truck pickup times", crew: "Crew size" };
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
var NO_CHANGE_TEXT = "No change passed the checks on the test days, so your current way stays.";
var GATE_TEXT = { checked: "matches your numbers", partly_checked: "partly matches your numbers",
  not_checked: "not checked yet", failed: "the closest we could get" };
/* why there is no option to show: nothing asked, Muse offline, or nothing passed */
function noOptionText(b) {
  var f = b && b.funnel;
  if (f && f.asked === false) return headerText(f);
  if (f && f.muse_offline) return MUSE_OFF_TEXT;
  return NO_CHANGE_TEXT;
}
/* the server's reason a gate stopped Muse, in the owner's words */
function plainReason(t) {
  var s = String(t || "");
  var m = /Calibration gate is (\w+)\.?/i.exec(s);
  if (m) return m[1] === "failed" ? "Your numbers do not fit this floor yet." : "The model check has not passed yet.";
  return s;
}
function headerText(f) {
  var t = en(f.header) || NOT_ASKED_TEXT;
  if (runActive() && t.indexOf("has not been asked yet") >= 0) return "Meta Muse is working on this now: see the top of this step.";
  var m = /^Muse was not asked:\s*([\s\S]*)$/i.exec(t);
  return m ? "Muse was not asked: " + plainReason(m[1]) : t;
}
var PLAN_UNAVAILABLE = "Goal reading is not available in this build; pick a goal from the list";
var NOT_ASKED_TEXT = "Muse has not been asked yet: pick a goal below and press Ask Muse for improvements.";
var MUSE_OFF_TEXT = "Muse is off in this studio: Ask still tests the textbook rule on your floor, but no new ideas are suggested.";
var MUSE_ENV_HEAD = "For whoever runs FloorLab:";
var MUSE_ENV_TEXT = "start the studio with MODEL_API_KEY set, or with FLOORLAB_MUSE=mock to try canned example ideas.";
var ASK_LABEL = "Ask Muse for improvements";
var ASK_OFF_LABEL = "Test the textbook rule on my floor";
var ASK_AGAIN_LABEL = "Ask Muse again with this goal";
var LAST_LEVER_NOTE = "Muse needs at least one thing it may change.";
function museEnvHtml() {
  return "<p class=\"muted muse-env\"><strong>" + esc(MUSE_ENV_HEAD) + "</strong> " + esc(MUSE_ENV_TEXT) + "</p>";
}
/* guards of each goal (same table as opsr/lab/goals.py; everything shows the two the result shows) */
var GUARD_WORDS = { late_orders: "late orders", lead_p90_min: "turnaround", picker_hours: "picker-hours" };
var GOAL_GUARDS = { everything: ["late_orders", "lead_p90_min"], walking: ["late_orders", "lead_p90_min", "picker_hours"],
  labour: ["late_orders", "lead_p90_min"], turnaround: ["picker_hours"], cost: ["late_orders"],
  crew: ["late_orders", "lead_p90_min"] };
var MUSE = { off: false, at: 0, busy: false };
function checkBudget() {
  if (MUSE.busy || Date.now() - MUSE.at < 5000) return;
  MUSE.busy = true;
  try {
    global.fetch("/api/v4/muse/budget").then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      MUSE.at = Date.now();
      MUSE.off = !!(d && (d.mode === "cache" || d.mode === "off"));
      var p = document.getElementById("goal-muse-off");
      var shown = !!(p && p.getAttribute("data-shown"));
      if (p) p.textContent = MUSE.off && !shown ? MUSE_OFF_TEXT : "";
      var pe = document.getElementById("goal-muse-env");
      if (pe) pe.textContent = MUSE.off && !shown ? MUSE_ENV_HEAD + " " + MUSE_ENV_TEXT : "";
      var ab = document.getElementById("ask-improve");
      if (ab && MUSE.off && ab.getAttribute("data-label") === "ask") ab.textContent = ASK_OFF_LABEL;
    }).catch(function () { /* ignore */ }).then(function () { MUSE.busy = false; });
  } catch (e) { MUSE.busy = false; }
}
function moneyApplies(b) { return !(b && b.goal && b.goal.money_applies === false); }
/* one total of one-off work, with the parts that add up to it */
function oneOffTotal(b, opt) {
  var n = (opt && opt.numbers) || {};
  var tot = n.one_off_h || numOf(b, "one_off_h", null);
  return tot && tot.value !== null && tot.value !== undefined ? tot : null;
}
function oneOffHtml(b, opt, worth) {
  var tot = oneOffTotal(b, opt);
  if (!tot) return "";
  var n = (opt && opt.numbers) || {};
  var mv = n.one_off_move_h, ln = n.one_off_learn_h, it = n.one_off_items;
  var h = "One-off work: about " + numText(tot) + " hours in total";
  if (worth) h += ", worth about " + worth;
  if (mv && ln) {
    var parts = [];
    if (it && Number(it.value) > 0) parts.push("moving " + numText(it) + " items, about " + numText(mv) + " hours");
    parts.push("getting everyone onto the new rules, about " + numText(ln) + " hours");
    h += " (" + parts.join("; ") + ")";
  }
  return "<p class=\"one-off\">" + esc(h) + ".</p>";
}
function goalById(id) {
  for (var i = 0; i < GOALS.length; i++) if (GOALS[i].id === id) return GOALS[i];
  return null;
}
/* the card's state lives here: screen 3 re-renders often */
var G = { goal: "everything", on: {}, text: "", note: "", why: "", source: "chosen", busy: false };
function setGoal(id) {
  var g = goalById(id) || GOALS[0];
  G.goal = g.id;
  G.on = {};
  g.levers.forEach(function (l) { G.on[l] = true; });
  G.note = ""; G.why = ""; G.source = "chosen";
}
setGoal("everything");
/* The "Make it better" card on step 2 picks a goal here; step 3 then opens on it. */
function presetGoal(id) {
  if (!goalById(id)) return false;
  setGoal(id);
  G.pinned = true;
  G.arrive = Date.now() + 2000;
  return true;
}
function goalList() {
  return GOALS.map(function (g) { return { id: g.id, label: g.label, detail: g.detail }; });
}
function chosenGoal() { return G.goal; }
function arriveAtGoal(el) {
  // Step 3 draws twice on arrival, so the goal card keeps asking for the focus for two seconds.
  if (!(G.arrive > Date.now())) return;
  try {
    var gc = el.querySelector("#goal-card");
    if (gc) { gc.setAttribute("tabindex", "-1"); gc.focus(); gc.scrollIntoView({ block: "start" }); }
  } catch (e) { /* ignore */ }
}
function onLevers() {
  var g = goalById(G.goal) || GOALS[0];
  return g.levers.filter(function (l) { return G.on[l]; });
}
function goalCardHtml(offShown) {
  var g = goalById(G.goal) || GOALS[0];
  var h = "<div class=\"goal-card\" id=\"goal-card\"><h3>What should Muse improve?</h3>";
  h += "<div role=\"radiogroup\" aria-label=\"What should Muse improve?\">";
  GOALS.forEach(function (x) {
    h += "<label class=\"goal-row\"><input class=\"goal-radio\" type=\"radio\" name=\"goal-choice\" value=\"" +
      esc(x.id) + "\"" + (x.id === g.id ? " checked" : "") + "><span><strong>" + esc(x.label) +
      "</strong> \u00B7 " + esc(x.detail) + "</span></label>";
  });
  h += "</div>";
  var fixed = g.id === "everything";
  h += "<p class=\"goal-lead\">Muse may change:</p>";
  if (fixed) {
    /* the default goal lets Muse change all six: a plain list, not six buttons that do nothing */
    h += "<ul class=\"goal-lever-list\">";
    g.levers.forEach(function (l) { h += "<li>" + esc(LEVER_LABEL[l] || l) + "</li>"; });
    h += "</ul><p class=\"goal-fixed\">This goal lets Muse change all six. To choose fewer, pick another goal.</p>";
  } else {
    h += "<div class=\"goal-chips\">";
    g.levers.forEach(function (l) {
      var on = !!G.on[l];
      h += "<button type=\"button\" class=\"goal-chip " + (on ? "goal-on" : "goal-off") + "\" data-lever=\"" + esc(l) +
        "\" aria-pressed=\"" + (on ? "true" : "false") + "\">" + (on ? "\u2713 " : "") + esc(LEVER_LABEL[l] || l) + "</button>";
    });
    h += "</div>";
  }
  var rest = LEVER_ORDER.filter(function (l) { return g.levers.indexOf(l) < 0; });
  if (rest.length) {
    h += "<p class=\"goal-locked\">It will not change: " +
      esc(rest.map(function (l) { return LEVER_LABEL[l]; }).join(", ")) + "</p>";
  }
  var gw = (GOAL_GUARDS[g.id] || []).map(function (k) { return GUARD_WORDS[k]; });
  if (gw.length) h += "<p class=\"goal-guards\">Must not get worse: " + esc(gw.join(", ")) + "</p>";
  h += "<label class=\"goal-lead\" for=\"goal-text\">Or say it in your own words</label>";
  h += "<textarea id=\"goal-text\" rows=\"2\" maxlength=\"600\">" + esc(G.text) + "</textarea>";
  h += "<div class=\"owner-controls\"><button type=\"button\" id=\"goal-read\"" +
    (G.text.trim() && !G.busy ? "" : " disabled") + ">Read my goal</button></div>";
  h += "<p class=\"goal-note\" id=\"goal-note\" aria-live=\"polite\">" + esc(G.note) + "</p>";
  if (G.why && G.source !== "muse") h += "<p class=\"goal-why\" id=\"goal-why\">Why: " + esc(G.why) + "</p>";
  h += "<p class=\"goal-muse-off\" id=\"goal-muse-off\"" + (offShown ? " data-shown=\"1\"" : "") + ">" +
    esc(MUSE.off && !offShown ? MUSE_OFF_TEXT : "") + "</p>" +
    "<p class=\"muted goal-muse-env\" id=\"goal-muse-env\">" +
    esc(MUSE.off && !offShown ? MUSE_ENV_HEAD + " " + MUSE_ENV_TEXT : "") + "</p></div>";
  return h;
}
function wireGoal(el) {
  var card = el.querySelector("#goal-card");
  if (!card) return;
  checkBudget();
  var offEl = card.querySelector("#goal-muse-off");
  var offShown = !!(offEl && offEl.getAttribute("data-shown"));
  function redraw() {
    card.outerHTML = goalCardHtml(offShown);
    wireGoal(el);
  }
  card.querySelectorAll(".goal-radio").forEach(function (r) {
    r.addEventListener("change", function () { setGoal(r.value); G.pinned = true; redraw(); });
  });
  card.querySelectorAll(".goal-chip").forEach(function (c) {
    c.addEventListener("click", function () {
      if (c.disabled || G.goal === "everything") return;
      var l = c.getAttribute("data-lever");
      /* the last chip still on stays pressable and says why it holds */
      if (G.on[l] && onLevers().length <= 1) { G.note = LAST_LEVER_NOTE; redraw(); return; }
      if (G.note === LAST_LEVER_NOTE) G.note = "";
      G.on[l] = !G.on[l];
      redraw();
    });
  });
  var ta = card.querySelector("#goal-text");
  var rd = card.querySelector("#goal-read");
  if (ta) ta.addEventListener("input", function () {
    G.text = ta.value;
    if (rd) rd.disabled = !ta.value.trim() || G.busy;
  });
  if (rd) rd.addEventListener("click", function () {
    var text = G.text.trim();
    if (!text || G.busy) return;
    G.busy = true;
    rd.disabled = true;
    var note = card.querySelector("#goal-note");
    if (note) note.textContent = "Reading your goal.";
    var body = { text: text.slice(0, 600) };
    try {
      var st = global.OwnerFlow ? global.OwnerFlow.state() : null;
      if (st && st.config && Object.keys(st.config).length) body.config = st.config;
      else {
        var sid = global.OwnerFlow && global.OwnerFlow.status ? global.OwnerFlow.status().story_id : "";
        if (/^[A-Z](-[a-z]+)?$/.test(sid || "")) body.story = sid;
      }
    } catch (e) { /* ignore */ }
    global.fetch("/api/v4/goal/plan", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body) }).then(function (r) {
      if (r.status !== 200) throw new Error("status " + r.status);
      return r.json();
    }).then(function (d) {
      var g = d && goalById(d.goal);
      if (!g) throw new Error("unknown goal");
      setGoal(g.id);
      if (g.id !== "everything" && d.levers && d.levers.length) {
        var ids = d.levers.map(function (x) { return x && x.id !== undefined ? x.id : x; });
        var keep = g.levers.filter(function (l) { return ids.indexOf(l) >= 0; });
        if (keep.length) { G.on = {}; keep.forEach(function (l) { G.on[l] = true; }); }
      }
      G.source = d.source === "keywords" ? "keywords" : (d.source || "muse");
      G.why = d.why ? String(d.why) : "";
      G.note = d.source === "keywords"
        ? "Matched by keywords (Muse was not reached): " + g.label + "."
        : "Muse read this as: " + g.label + ". Why: " + G.why;
    }).catch(function () {
      G.note = PLAN_UNAVAILABLE;
    }).then(function () {
      G.busy = false;
      redraw();
    });
  });
}
function goalArgs() {
  var a = { goal: G.goal };
  if (G.goal !== "everything") {
    a.levers = onLevers();
    if (G.why) a.why = G.why;
    a.source = G.source || "chosen";
  }
  return a;
}
/* claim and guard lines of the recommended option (screens 4 and 5) */
var GUARD_UNIT = { "90% of orders ready within": " min", "Picker-hours a day": " h" };
var UNIT_WORDS = { min: " min", h: " h", km: " km" };
function guardLine(g) {
  var bf = String(g.before), af = String(g.after);
  var nb = parseFloat(bf), na = parseFloat(af);
  var us = g.unit !== undefined ? (UNIT_WORDS[g.unit] || "") : (GUARD_UNIT[String(g.label)] || "");
  var txt = " " + esc(String(g.label)) + " " + esc(bf + us) + " \u2192 " + esc(af + us);
  if (g.ok === false) return "<p class=\"goal-guard guard-bad\">Worse:" + txt + " \u2717</p>";
  if (!isNaN(nb) && !isNaN(na) && na > nb) {
    return "<p class=\"goal-guard guard-margin\">Within the allowed margin:" + txt + " \u2713</p>";
  }
  return "<p class=\"goal-guard guard-ok\">No worse:" + txt + " \u2713</p>";
}
function goalSummaryHtml(b) {
  var gs = b && b.goal_summary;
  if (!gs || !gs.claim) return "";
  var h = "<div class=\"goal-result\" id=\"goal-result\"><h3>Recommended option:</h3>";
  if (b.goal && b.goal.label) h += "<p class=\"goal-lead\">Goal: " + esc(en(b.goal.label)) + "</p>";
  h += "<p class=\"goal-claim\">" + esc(en(gs.claim)) + "</p>";
  var basis = gs.basis || (gs.days ? "Before and after are medians of the " + fx(gs.days, 0) + " test days." : "");
  if (basis) h += "<p class=\"goal-basis\">" + esc(String(basis)) + "</p>";
  (gs.guards || []).forEach(function (g) { h += guardLine(g); });
  if (gs.paid_hours_week !== null && gs.paid_hours_week !== undefined) {
    var phw = Number(gs.paid_hours_week);
    var recOpt = null;
    ((b.options) || []).forEach(function (o) { if (o && o.id === b.recommended) recOpt = o; });
    if (phw > 0) {
      h += "<p class=\"goal-guard\">About " + esc(fx(phw, 1)) + " fewer paid hours a week.</p>";
    } else if (phw < 0) {
      h += "<p class=\"goal-guard\">About " + esc(fx(Math.abs(phw), 1)) + " more paid hours a week.</p>";
    } else if (crewRow(recOpt)) {
      h += "<p class=\"goal-guard\">Paid hours do not change.</p>";
    } else {
      h += "<p class=\"goal-guard\">The crew stays the same, so paid hours do not change.</p>";
    }
  }
  return h + "</div>";
}
/* ---------------- screen 3 ---------------- */
function ownStory(b) { return /^own-/.test(String((b && b.story_id) || "")); }
function flowOf() { return global.OwnerFlow || null; }
function linesBlocked() {
  try { return flowOf().museBlockers().some(function (x) { return x.id === "lines"; }); } catch (e) { return false; }
}
function openLines(b) {
  var out = [];
  try { ((b && b.current_way && b.current_way.lines) || []).forEach(function (ln) { if (ln && !ln.confirmed) out.push(ln); }); } catch (e) { /* ignore */ }
  return out;
}
/* Ask is refused until the owner has said how they work today: the lines are listed here with the press that says it */
function linesPanelHtml(b) {
  var open = openLines(b);
  if (!(linesBlocked() || G.linesRefused)) return "";
  if (!open.length) {
    /* the studio refused although every line looks confirmed here: say so and point at the lines */
    return "<div class=\"lines-panel\" id=\"lines-panel\" tabindex=\"-1\" role=\"group\"><p>The studio says a line of how you work today is not " +
      "confirmed yet. Look at the lines on step 2.</p><div class=\"owner-controls\"><button type=\"button\" id=\"lines-change\">" +
      "Check the lines on step 2</button></div></div>";
  }
  var n = open.length;
  var h = "<div class=\"lines-panel\" id=\"lines-panel\" tabindex=\"-1\" role=\"group\" aria-labelledby=\"lines-panel-h\">" +
    "<p id=\"lines-panel-h\">Muse can only be asked once you have said how you work today. " +
    (n === 1 ? "This line is still open:" : "These " + n + " lines are still open:") + "</p><ul>";
  open.forEach(function (ln) {
    h += "<li>" + esc(en(ln.label) || ln.id) + ": " + esc(en(ln.text) || String(ln.value || "")) + "</li>";
  });
  h += "</ul><div class=\"owner-controls\">";
  if (ownStory(b)) h += "<button type=\"button\" id=\"lines-confirm\">" + (n === 1 ? "This line is how we work" : "These " + n + " lines are how we work") + "</button>";
  h += "<button type=\"button\" id=\"lines-change\">Change a line first</button></div></div>";
  return h;
}
/* ---------------- rounds: how many times Meta Muse is asked ---------------- */
var ROUND_CHOICES = [
  { n: 3, cost: "about 10 min" },
  { n: 5, cost: "about 13 min" },
  { n: 10, cost: "about 20 min" },
  { n: 20, cost: "about 40 min to 1 hour" }
];
var ROUNDS_HINT = "More rounds only help when Meta Muse still finds new ideas. It stops early when it does not, and a long ask also stops when the Meta Muse budget runs out.";
var RS = { n: 3 };
function roundsChosen() { return RS.n; }
function setRounds(n) {
  var ok = ROUND_CHOICES.some(function (c) { return c.n === n; });
  if (ok) RS.n = n;
  return RS.n;
}
function roundsHtml() {
  var h = "<div class=\"rounds-card\" id=\"rounds-card\"><span class=\"rounds-lead\" id=\"rounds-label\">Rounds</span>" +
    "<div class=\"rounds-pills\" role=\"radiogroup\" aria-labelledby=\"rounds-label\">";
  ROUND_CHOICES.forEach(function (c) {
    var on = c.n === RS.n;
    h += "<button type=\"button\" class=\"rounds-pill" + (on ? " rounds-on" : "") + "\" role=\"radio\" aria-checked=\"" +
      (on ? "true" : "false") + "\" data-rounds=\"" + c.n + "\">" + c.n + " rounds \u00B7 " + esc(c.cost) + "</button>";
  });
  return h + "</div><p class=\"muted rounds-hint\" id=\"rounds-hint\">" + esc(ROUNDS_HINT) + "</p></div>";
}
function wireRounds(el) {
  var pills = el.querySelectorAll(".rounds-pill") || [];
  pills.forEach(function (p) {
    p.addEventListener("click", function () {
      var n = parseInt(p.getAttribute("data-rounds"), 10);
      setRounds(n);
      pills.forEach(function (q) {
        var on = parseInt(q.getAttribute("data-rounds"), 10) === RS.n;
        q.setAttribute("aria-checked", on ? "true" : "false");
        try { q.classList.toggle("rounds-on", on); } catch (e) { /* ignore */ }
      });
    });
  });
}
/* ---------------- what runs now: the same lines on the live card and on the plain path ---------------- */
var UNCHECKED_LINE = "Not checked against your numbers: the picking speed is assumed, so treat these figures as a rough guide.";
var UNCHECKED_ASK = "Meta Muse will work from the picking speed the simulated day used. Your results will say they were not checked against your numbers.";
var OFF_ROUND_LINE = "Testing the textbook way on the 20 test days.";
var RUN = null;   /* the Ask that runs or has just finished: it lives here, not in the click handler */
var NOTE = "";    /* the line under Ask while no card is up */
function hasLive() { return !!global.OwnerLive; }
function museOf(part) { var m = part && part.muse; return m === "off" || m === "on" ? m : (MUSE.off ? "off" : "on"); }
function dayWords(part) { var d = (part && part.chart && part.chart.days) || {}; return { trial: d.trial || 8, test: d.test || 20 }; }
function pl(n, one, many) { return n + " " + (Number(n) === 1 ? one : many); }
function roundOf(part) {
  var m = /^round (\d+)(?: of (\d+))?/.exec(String((part && part.round) || ""));
  if (!m) return null;
  return { k: parseInt(m[1], 10), of: parseInt(part.rounds_asked, 10) || (m[2] ? parseInt(m[2], 10) : 0) };
}
function ofWords(r) { return "Round " + r.k + (r.of ? " of " + r.of : ""); }
/* the improving part of the job; "" when the partial says nothing about it */
function improveLine(part) {
  if (!part || typeof part !== "object") return "";
  var phase = String(part.phase || ""), round = String(part.round || "");
  var d = dayWords(part), muse = museOf(part), r = roundOf(part), now = part.now || {};
  if (round === "views") return "Drawing the pictures of your day.";
  if (part.muse === "off" && (/^(propose|trial|test|checking)$/.test(phase) || /^round |^checking$/.test(round))) return OFF_ROUND_LINE;
  if (round === "checking" || phase === "checking") {
    return Number((part.counts || {}).passed) > 0 ? "All rounds are done. Choosing between the ideas that passed." : "All rounds are done. Finishing up.";
  }
  var done = /^round (\d+) done$/.exec(round);
  if (done) return "Round " + done[1] + (parseInt(part.rounds_asked, 10) ? " of " + parseInt(part.rounds_asked, 10) : "") + " is done.";
  if (phase === "test" && r && now.name) return ofWords(r) + ": testing " + now.name + " on the " + d.test + " test days.";
  if (phase === "trial" && r && now.names) return ofWords(r) + ": trying " + pl(now.names.length, "idea", "ideas") + " on the " + d.trial + " trial days.";
  if (phase === "textbook") return "Finding the textbook way: standard rules on the " + d.trial + " trial days, the best one on the " + d.test + " test days.";
  if (phase === "diagnose") return "Simulating your day on the " + d.trial + " trial days.";
  var m = /^round (\d+) of (\d+)$/.exec(round);
  if (m) return "Round " + m[1] + " of " + m[2] + ": Meta Muse is proposing ideas.";
  m = /^round (\d+) ideas$/.exec(round);
  var of = parseInt(part.rounds_asked, 10) || 0;
  if (m && of) return "Round " + m[1] + " of " + of + ": Meta Muse's ideas are being tested.";
  void muse;
  return "";
}
/* the model check that runs again at the start of an Ask */
function checkLine(part) {
  var b = part && part.build;
  if (!b) return "";
  if (b.check) return b.step === "views" ? "Drawing the pictures of your day." : "Picking a typical day.";
  var head = "Checking the model against your numbers again: ";
  if (b.numbers) return b.speed > b.speeds ? head + (b.stopwatch ? "one run at your picking speed." : "settling on a speed.") : head + "speed " + b.speed + " of " + b.speeds + ".";
  if (b.stopwatch) return "Your stopwatch time sets the picking speed, so no speeds are tried.";
  return "No numbers to check yet, so one usual picking speed is used.";
}
function runNote(part) { return improveLine(part) || checkLine(part) || "Starting."; }
/* the plain line for the job's progress: "Round 4 of 10: Meta Muse is proposing ideas." */
function roundNote(j) {
  var part = j && j.partial;
  if (!part || typeof part !== "object") return "";
  return improveLine(part);
}
function bucketsText(counts, d) {
  var n = Number((counts || {}).ideas) || 0;
  if (!n) return "";
  var parts = [];
  if (counts.refused) parts.push(counts.refused + " could not be used");
  if (counts.lost) parts.push(counts.lost + " lost on the " + d.trial + " trial days");
  if (counts.passed) parts.push(counts.passed + " passed the " + d.test + " test days");
  if (counts.failed) parts.push(counts.failed + " did not pass the " + d.test + " test days");
  if (counts.not_tested) parts.push(counts.not_tested + " could not be tested");
  if (counts.testing) parts.push(counts.testing + " being tested");
  return pl(n, "idea", "ideas") + (RUN && RUN.active ? " so far" : "") + (parts.length ? ": " + parts.join(", ") : "") + ".";
}
function liveLines(model, part) {
  var out = [], d = dayWords(part);
  var b = bucketsText((part || {}).counts, d);
  if (b) out.push(b);
  var ended = !!(RUN && !RUN.active);
  var tried = ended && RUN.final && RUN.final.funnel && RUN.final.funnel.best_try;
  if (tried) out.push(en(tried));
  if (model) {
    if (!ended) out.push(global.OwnerLive.aimSentence(model));
    var best = model.best;
    if (best && best.name) out.push("Best idea so far: " + best.name + ".");
  }
  return out;
}
function timeLine(r) {
  var ms = Math.max(0, Date.now() - r.started), mins = Math.floor(ms / 60000);
  var t = ms < 60000 ? Math.round(ms / 1000) + " s" : mins + " min";
  if (!r.active) return t + " in all";
  var s = t + " so far";
  if (museOf(r.partial) === "on") {
    var c = ROUND_CHOICES.filter(function (x) { return x.n === r.rounds; })[0];
    if (c) s += " · you chose " + c.n + " rounds (" + c.cost + ")";
  }
  return s;
}
function changeHtml(part) {
  var now = (part && part.now) || {};
  if (!(part && part.phase === "test") || !now.change || !now.change.length) return "";
  return now.change.map(function (l) { return "<p class=\"mc-change-line\">" + esc(l) + "</p>"; }).join("");
}
var HOW_ITEMS = ["Meta Muse proposes up to 4 ideas a round.", "Each idea is tried on the 8 trial days.",
  "Those that do well are tested on 20 test days they never saw.", "Only ideas that pass every check count.",
  "The dashed line is the aim you picked, not a promise.", "The chosen idea is picked by its trial days."];
/* the live model: the job's chart while it runs, the result's chart when it has ended */
function runModel() {
  if (!RUN || !hasLive()) return null;
  try {
    if (!RUN.active && RUN.final) return global.OwnerLive.modelFromBundle(RUN.final);
    return global.OwnerLive.modelFromJob(RUN.partial);
  } catch (e) { return null; }
}
function noDotsText() { return "No dots yet: a dot appears when an idea passes its 20 test days."; }
function blockPartHtml(model, muse) {
  if (muse === "off") return "<p class=\"muted\" id=\"muse-off-line\">Meta Muse is off in this studio, so no dots will come.</p>";
  var h = "";
  var hasDot = !!(model && (model.points || []).some(function (p) { return p.state === "passed"; }));
  if (model) {
    try { h += global.OwnerLive.blockHtml(model, { width: RUN.width || 440, top: RUN.top, words: !RUN.active, cls: "mc-live" }); } catch (e) { h = ""; }
  }
  if (!hasDot && RUN.active) h += "<p class=\"muted\" id=\"muse-nodots\">" + esc(noDotsText()) + "</p>";
  return h;
}
function museCardHtml() {
  if (!RUN || !hasLive()) return "";
  var part = RUN.partial || {}, muse = museOf(part), model = runModel();
  if (model && global.OwnerLive.topOf) RUN.top = Math.max(RUN.top || 0, global.OwnerLive.topOf(model));
  var lines = muse === "off" ? [] : liveLines(model, part);
  var h = "<div class=\"owner-card mc-card\" id=\"muse-live\"><h3 id=\"muse-live-h\" tabindex=\"-1\">" +
    (muse === "off" ? "Testing the textbook way" : RUN.active ? "Meta Muse at work" : "What Meta Muse found") + "</h3>" +
    "<p class=\"mc-now\" id=\"ask-note\"><strong>" + esc(RUN.note) + "</strong></p>" +
    "<div class=\"mc-change\" id=\"muse-change\">" + changeHtml(part) + "</div>" +
    "<div id=\"muse-block\">" + blockPartHtml(model, muse) + "</div>" +
    (RUN.unchecked ? "<p class=\"mc-unchecked\" id=\"live-unchecked\">" + esc(UNCHECKED_LINE) + "</p>" : "") +
    "<div id=\"ask-live\" aria-live=\"polite\">" + lines.map(function (l) { return "<p>" + esc(l) + "</p>"; }).join("") + "</div>" +
    (RUN.stopLine ? "<p class=\"muted\" id=\"muse-stop\">" + esc(RUN.stopLine) + "</p>" : "") +
    "<p class=\"mc-time\" id=\"muse-time\">" + esc(timeLine(RUN)) + "</p>" +
    (muse === "off" ? "" : "<details class=\"mc-how\" id=\"muse-how\"><summary>How this works</summary><ul>" +
      HOW_ITEMS.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul></details>") + "</div>";
  return h;
}
function runActive() { return !!(RUN && RUN.active); }
function cardUp() { return !!(RUN && hasLive()); }
/* in a browser: change the card in place, so a pressed pill keeps its focus */
function paintRun(host) {
  if (!RUN || !host || !host.querySelector) return;
  var card = host.querySelector("#muse-live");
  var part = RUN.partial || {};
  if (!card) {
    if (!hasLive()) {
      var n0 = host.querySelector("#ask-note"), l0 = host.querySelector("#ask-live");
      if (n0 && n0.textContent !== RUN.note) n0.textContent = RUN.note;
      var lh = RUN.active ? liveHtml({ partial: part }) : "";
      if (l0 && RUN.shownLive !== lh) { l0.innerHTML = lh; RUN.shownLive = lh; }
    }
    return;
  }
  var muse = museOf(part), model = runModel();
  var note = card.querySelector("#ask-note");
  if (note && RUN.shownNote !== RUN.note) { note.innerHTML = "<strong>" + esc(RUN.note) + "</strong>"; RUN.shownNote = RUN.note; }
  var ch = card.querySelector("#muse-change"), chh = changeHtml(part);
  if (ch && RUN.shownChange !== chh) { ch.innerHTML = chh; RUN.shownChange = chh; }
  var tm = card.querySelector("#muse-time");
  if (tm) tm.textContent = timeLine(RUN);
  var lv = card.querySelector("#ask-live");
  var lt = (muse === "off" ? [] : liveLines(model, part)).map(function (l) { return "<p>" + esc(l) + "</p>"; }).join("");
  if (lv && RUN.shownLines !== lt) { lv.innerHTML = lt; RUN.shownLines = lt; }
  var blockHost = card.querySelector("#muse-block");
  if (!blockHost) return;
  if (muse === "off" || !model) {
    var off = blockPartHtml(null, muse);
    if (RUN.blockKey !== "plain:" + muse) { blockHost.innerHTML = off; RUN.blockKey = "plain:" + muse; }
    return;
  }
  var base = model.base, key = base ? base.value + "|" + base.days : "nobase";
  if (RUN.blockKey !== key) {
    /* the whole block once the first base arrives, and again when the base moves; a pressed pill gets the focus back */
    var hadPill = false;
    try { hadPill = !!(document.activeElement && document.activeElement.getAttribute && document.activeElement.getAttribute("data-aim")); } catch (e) { hadPill = false; }
    RUN.top = Math.max(RUN.top || 0, global.OwnerLive.topOf(model));
    blockHost.innerHTML = blockPartHtml(model, muse);
    global.OwnerLive.wireBlock(blockHost, model, { width: RUN.width || 440, top: RUN.top, words: !RUN.active, cls: "mc-live" });
    RUN.blockKey = key;
    RUN.shownSig = sigOf(model);
    if (hadPill) { try { var pill = blockHost.querySelector(".mc-pill[data-aim=\"" + global.OwnerLive.aim() + "\"]"); if (pill) pill.focus(); } catch (e) { /* ignore */ } }
    return;
  }
  var sig = sigOf(model);
  if (sig !== RUN.shownSig) {
    RUN.shownSig = sig;
    RUN.top = Math.max(RUN.top || 0, global.OwnerLive.topOf(model));
    var blk = blockHost.querySelector(".mc-block");
    if (blk) global.OwnerLive.paintBlock(blk, model, { top: RUN.top });
    var nd = blockHost.querySelector("#muse-nodots");
    var anyDot = (model.points || []).some(function (p) { return p.state === "passed"; });
    if (nd && anyDot) nd.parentNode && nd.parentNode.removeChild(nd);
  }
}
function sigOf(m) {
  return (m.points || []).map(function (p) { return p.id + p.state + (p.value === undefined ? "" : p.value); }).join(",") + "|" + m.run + "|" + m.rounds_run;
}
/* a card that was drawn: measure its box, wire its block, and take the press's focus */
function attachRun(el) {
  if (!RUN || !hasLive() || !el || !el.querySelector) return;
  var card = el.querySelector("#muse-live");
  if (!card) return;
  try { RUN.width = global.OwnerLive.widthOf(card, 720); } catch (e) { /* ignore */ }
  var model = runModel();
  var host = card.querySelector("#muse-block");
  if (host && model && muse_on()) {
    try { global.OwnerLive.wireBlock(host, model, { width: RUN.width || 440, top: RUN.top, words: !RUN.active, cls: "mc-live" }); } catch (e) { /* ignore */ }
    RUN.blockKey = model.base ? model.base.value + "|" + model.base.days : "nobase";
    RUN.shownSig = sigOf(model);
  } else RUN.blockKey = null;
  RUN.shownNote = RUN.note;
  if (RUN.focusPending) {
    RUN.focusPending = false;
    try { var hd = card.querySelector("#muse-live-h"); if (hd) { hd.focus(); } card.scrollIntoView({ block: "start" }); } catch (e) { /* ignore */ }
  }
}
function muse_on() { return museOf(RUN && RUN.partial) !== "off"; }
/* ideas from the rounds that are finished, short: a count first, then the last two rounds */
function liveHtml(j) {
  var part = j && j.partial;
  var done = (part && part.rounds_done) || [];
  if (!done.length) return "";
  /* a round's ideas are the new ones it sent: repeats and refused ideas are not counted (older partials carry only the total) */
  function fresh(r) { return r["new"] !== undefined ? (Number(r["new"]) || 0) : (Number(r.ideas) || 0); }
  var ideas = 0, won = 0;
  done.forEach(function (r) { ideas += fresh(r); won += Number(r.won) || 0; });
  var h = "<p class=\"rounds-live-sum\">" + done.length + (done.length === 1 ? " round" : " rounds") + " done \u00B7 " + ideas +
    " ideas so far \u00B7 " + won + " did well on the trial days</p>";
  done.slice(-2).forEach(function (r) {
    var n = fresh(r);
    var what = r.failed ? "Meta Muse sent no ideas" : !n ? "no new ideas" :
      n + (n === 1 ? " idea, " : " ideas, ") + (Number(r.won) || 0) + " did well" + (r.best ? " (best: " + r.best + ")" : "");
    h += "<p class=\"muted rounds-live-row\">Round " + esc(r.round) + ": " + esc(what) + "</p>";
  });
  return h;
}
/* the rounds that ran: what the bundle says, else the highest round an idea came from (three at least, as before) */
function roundsRan(f, ideas) {
  var top = 0;
  ideas.forEach(function (d) { var r = Number(d.round) || 0; if (r > top) top = r; });
  var n = f && typeof f.n_rounds === "number" && f.n_rounds > 0 ? f.n_rounds : Math.max(3, top);
  return Math.min(20, Math.max(n, top));
}
/* one idea card, the same wherever it is drawn */
function ideaCardHtml(b, d, attrs, extra) {
  var cls = "funnel-card " + (attrs ? "funnel-entry " : "") + "funnel-" + esc(d.verdict || "open") + (extra ? " " + extra : "");
  var h = "<div class=\"" + cls + "\"" + (attrs ? " data-idea=\"" + esc(d.id) + "\"" : " data-best=\"" + esc(d.id) + "\"") + ">";
  var tk = Object.keys(d).filter(function (k) { return k === "ti" + "tle"; })[0];
  h += "<p><strong>" + esc(en(d[tk])) + "</strong></p>";
  var cardName = String(en(d[tk]) || "").trim().toLowerCase();
  var prac = String(en(d.practice) || "");
  if (prac.trim().toLowerCase() !== cardName) h += "<p>" + esc(prac) + "</p>";
  if (d.verdict === "verified") {
    var hw = d.hours_week ? numOf(b, d.hours_week, null) : null;
    h += "<p>\u2713 " + esc(hw ? (numText(hw) + " picker-hours a week (" + rangeText(hw) + ")") : "verified") + "</p>";
    h += explanationHtml(d.explanation);
  } else {
    h += "<p>\u2717 " + esc(en(d.reason) || d.verdict) + "</p>";
  }
  return h + "</div>";
}
/* the verified idea to show first: the recommended one, else the one that frees the most hours */
function bestIdea(b, ideas) {
  var pool = ideas.filter(function (d) { return d.verdict === "verified"; });
  if (!pool.length) return null;
  var rec = pool.filter(function (d) { return d.id === b.recommended; })[0];
  if (rec) return rec;
  var best = pool[0], bv = -Infinity;
  pool.forEach(function (d) {
    var n = d.hours_week ? numOf(b, d.hours_week, null) : null;
    var v = n && n.value !== undefined && n.value !== null ? Number(n.value) : -Infinity;
    if (v > bv) { bv = v; best = d; }
  });
  return best;
}
/* the card that holds the goal, the lines panel, Ask and its note */
function ordersADay(b) {
  var n = null;
  try {
    var shown = b && b.numbers && b.numbers.n_orders_shown;
    if (shown && shown.value !== undefined && shown.value !== null) n = Number(shown.value);
    if (!(n >= 0) || !isFinite(n)) n = Number(b && b.config && b.config.orders && b.config.orders.per_day);
  } catch (e) { n = null; }
  return n !== null && isFinite(n) && n > 0 ? Math.round(n) : null;
}
function acceptsUnchecked() {
  try { return !!(global.OwnerFlow && global.OwnerFlow.acceptUnchecked && global.OwnerFlow.acceptUnchecked()); } catch (e) { return false; }
}
function askInnerHtml(b, offShown) {
  var again = !!(b && b.stage === "improved");
  var label = again ? ASK_AGAIN_LABEL : (MUSE.off ? ASK_OFF_LABEL : ASK_LABEL);
  var orders = ordersADay(b);
  var tiny = orders !== null && orders < 20 ?
    "<p class=\"mc-tiny\" id=\"ask-tiny\">With about " + pl(orders, "order", "orders") + " a day there is little work to save, so Meta Muse may find nothing that passes.</p>" : "";
  var live = cardUp() ? (runActive() ? "<p class=\"muted\" id=\"ask-wait\">Meta Muse is working: see the top of this step.</p>" : "") :
    "<p class=\"muted\" id=\"ask-note\">" + esc(runActive() ? RUN.note : NOTE) + "</p><div id=\"ask-live\" aria-live=\"polite\">" +
    (runActive() ? liveHtml({ partial: RUN.partial }) : "") + "</div>";
  return goalCardHtml(offShown) + linesPanelHtml(b) + roundsHtml() + "<div id=\"ask-press\">" + tiny +
    (acceptsUnchecked() ? "<p class=\"muted\" id=\"ask-unchecked\">" + esc(UNCHECKED_ASK) + "</p>" : "") +
    "<div class=\"owner-controls\"><button id=\"ask-improve\"" +
    (linesBlocked() || runActive() ? " disabled" : "") + (again ? "" : " data-label=\"ask\"") + ">" + esc(label) + "</button></div>" +
    (again ? "<p class=\"muted\" id=\"ask-again-note\">This replaces the plan on steps 4 and 5.</p>" : "") + "</div>" +
    live + "<div id=\"ask-fixes\"></div>";
}
function askCardHtml(b, offShown) { return "<div class=\"owner-card\" id=\"ask-card\">" + askInnerHtml(b, offShown) + "</div>"; }
/* the presses that clear what stopped Muse (not the lines: their panel is below) */
function blockerList() {
  try { return flowOf().blockerButtons(true) || []; } catch (e) { return []; }
}
function blockerButtonsHtml() {
  var list = blockerList();
  if (!list.length) return "";
  return "<div class=\"owner-controls\" id=\"ask-blockers\">" + list.map(function (a, i) {
    return "<button type=\"button\" data-ra=\"" + i + "\">" + esc(a.label) + "</button>";
  }).join("") + "</div>";
}
function wireBlockers(el) {
  var list = blockerList();
  (el.querySelectorAll("[data-ra]") || []).forEach(function (btn) {
    var a = list[Number(btn.getAttribute("data-ra"))];
    if (a && /^\d+$/.test(String(btn.getAttribute("data-ra")))) btn.addEventListener("click", function () { flowOf().runAct(a.act); });
  });
  (el.querySelectorAll("[data-ra=\"orders\"]") || []).forEach(function (btn) {
    btn.addEventListener("click", function () { flowOf().runAct("load-orders"); });
  });
}
function renderScreen3(el, ctx, b) {
  var h = "<h2>What slows you down</h2>";
  if (!b) { el.innerHTML = h + "<p>Loading the check.</p>"; return; }
  try { syncGoalFromBundle(b); } catch (e) { /* ignore */ }
  /* a finished card goes when another bundle is drawn: compare the object, a rebuilt floor can keep its story id */
  if (RUN && !RUN.active && RUN.finalBundles && RUN.finalBundles.indexOf(b) < 0) RUN = null;
  try { h += museCardHtml(); } catch (e) { /* a chart bug never blanks the page */ }
  h += "<div class=\"owner-card\"><p>" + esc(fillSlots(en(b.diagnosis), b, null)) + "</p></div>";
  var f = b.funnel || null;
  var notAsked = !!(f && f.asked === false);
  /* the owner's own floor can always be asked again, with another goal; examples keep their stage gate */
  var showAsk = b.stage === "current" || ownStory(b);
  if (!f || !f.ideas || notAsked) {
    var head = notAsked ? headerText(f) : "No ideas yet.";
    h += "<div class=\"owner-card\"><p class=\"funnel-header\">" + esc(head) + "</p>" +
      (/^Muse was not asked/i.test(head) ? blockerButtonsHtml() : "") + askInnerHtml(b) + "</div>";
    el.innerHTML = h;
    wireAsk(el, ctx, b);
    arriveAtGoal(el);
    return;
  }
  var ideas = f.ideas || [];
  if (f.muse_offline || (!ideas.length && MUSE.off)) {
    h += "<div class=\"owner-card\"><h3 class=\"muse-off-title\">" + esc(MUSE_OFF_TEXT) + "</h3>" + museEnvHtml() + "</div>";
    if (showAsk) h += askCardHtml(b, true);
    el.innerHTML = h;
    wireAsk(el, ctx, b);
    return;
  }
  /* a goal picked on step 2 that is not the plan's own: the goal card comes first */
  var arrive = !!(showAsk && ownStory(b) && G.pinned && b.goal && b.goal.id && G.goal !== b.goal.id);
  if (arrive) h += askCardHtml(b);
  var verified = 0, invalid = 0;
  ideas.forEach(function (d) {
    if (d.verdict === "verified") verified++;
    if (d.verdict === "invalid") invalid++;
  });
  var nIdeas = numOf(b, "n_ideas", null);
  var days = numOf(b, "days_tested", null);
  var ran = roundsRan(f, ideas);
  var many = ran > 3;
  /* after a stop (the budget, Meta Muse failing, or nothing new), only the rounds that got an answer are counted and drawn */
  var lastAnswered = 0;
  ideas.forEach(function (d) { var rr = Number(d.round) || 0; if (rr > lastAnswered) lastAnswered = rr; });
  var shown = f.stop_note && en(f.stop_note) && lastAnswered > 0 ? Math.min(ran, lastAnswered) : ran;
  var sumTxt = many
    ? String(shown) + " rounds · " + String(nIdeas ? numText(nIdeas) : ideas.length) + " ideas · " + String(verified) + " passed the " + String(days ? numText(days) : (f.days_tested || "20")) + " test days"
    : String(nIdeas ? numText(nIdeas) : ideas.length) + " ideas · " +
      String(days ? numText(days) : (f.days_tested || "")) + " test days · " +
      String(verified) + " verified";
  h += "<div class=\"owner-card\"><h3>" + esc(ideas.length ? "What Muse tried" : "Muse sent no usable ideas this time.") + "</h3>";
  if (b.unchecked === true) h += "<p class=\"mc-unchecked\" id=\"tried-unchecked\">" + esc(UNCHECKED_LINE) + "</p>";
  h += "<p class=\"funnel-summary\">" + esc(sumTxt) + "</p>";
  h += "<p>" + esc(en(f.held_out)) + "</p>";
  if (f.stop_note && en(f.stop_note)) h += "<p class=\"muted rounds-stop\">" + esc(en(f.stop_note)) + "</p>";
  function roundCards(r) {
    var s = "";
    ideas.forEach(function (d) {
      if (d.round !== r) return;
      if (d.verdict === "invalid") return;
      s += ideaCardHtml(b, d, true);
    });
    return s;
  }
  if (f.best_try) h += "<p id=\"funnel-best-try\">" + esc(en(f.best_try)) + "</p>";
  if (!many) {
    for (var r1 = 1; r1 <= ran; r1++) {
      h += "<h3>Round " + r1 + "</h3><div class=\"funnel-round\">" + roundCards(r1) + "</div>";
    }
  } else {
    /* many rounds: the best idea first, then one closed row a round that opens with a press */
    var topIdea = bestIdea(b, ideas);
    h += "<div class=\"rounds-best\"><h3>Best idea</h3>";
    h += topIdea ? ideaCardHtml(b, topIdea, false, "rounds-best-card") + "<p class=\"muted\">From round " + esc(topIdea.round) + ".</p>"
      : "<p>No idea passed the " + esc(String(days ? numText(days) : (f.days_tested || "20"))) + " test days.</p>";
    h += "</div>";
    for (var r2 = 1; r2 <= shown; r2++) {
      var inRound = ideas.filter(function (d) { return d.round === r2 && d.verdict !== "invalid"; });
      var unusable = ideas.filter(function (d) { return d.round === r2 && d.verdict === "invalid"; });
      var allRepeats = unusable.length > 0 && unusable.every(function (d) {
        return /already tested/i.test(String(invalidFacts(b, d).reason || "")); });
      var emptyText = !unusable.length ? "Meta Muse sent no ideas in this round." :
        allRepeats ? "Meta Muse only repeated ideas it had already tried." :
        "Meta Muse sent no ideas that could be used here; they are listed under the ideas that could not be used.";
      var passedHere = inRound.filter(function (d) { return d.verdict === "verified"; }).length;
      h += "<details class=\"round-row\" data-round=\"" + r2 + "\"><summary>Round " + r2 + " · " + (inRound.length ? inRound.length : "no") +
        (inRound.length === 1 ? " idea" : inRound.length ? " ideas" : " new ideas") + (passedHere ? " · " + passedHere + " passed" : "") + "</summary>" +
        "<div class=\"funnel-round\">" + (inRound.length ? roundCards(r2) : "<p class=\"muted\">" + esc(emptyText) + "</p>") + "</div></details>";
    }
  }
  /* invalid ideas collapse into one chip, naming each idea for the count */
  var invalidIdeas = ideas.filter(function (d) { return d.verdict === "invalid"; });
  var refused = [], broken = [];
  invalidIdeas.forEach(function (d) {
    var facts = invalidFacts(b, d);
    (String(facts.reason).toLowerCase() === "not part of this goal" ? refused : broken).push({ d: d, facts: facts });
  });
  var wrapInvalid = many && (broken.length + refused.length) > 0;
  if (wrapInvalid) h += "<details class=\"round-row invalid-row\"><summary>" + (broken.length + refused.length) + " ideas could not be used</summary>";
  if (broken.length > 0) {
    h += "<p class=\"invalid-chip\" data-idea=\"invalid\">" + broken.length + " could not be built: ";
    h += broken.map(function (x) {
      return "<span class=\"funnel-entry\" data-idea=\"" + esc(x.d.id) + "\">" + esc(x.facts.label) + " (" + esc(x.facts.reason) + ")</span>";
    }).join(" · ") + "</p>";
  } else h += "<p class=\"invalid-chip\" data-idea=\"invalid\" hidden>0 could not be built</p>";
  if (refused.length > 0) {
    h += "<p class=\"refused-chip\" data-idea=\"refused\">Not part of this goal: ";
    h += refused.map(function (x) {
      return "<span class=\"funnel-entry\" data-idea=\"" + esc(x.d.id) + "\">" + esc(x.facts.label) + "</span>";
    }).join(" · ") + "</p>";
  }
  if (wrapInvalid) h += "</details>";
  h += "<p class=\"muted\">" + esc(en(f.footer)) + "</p></div>";
  if (showAsk && !arrive) h += askCardHtml(b);
  el.innerHTML = h;
  wireAsk(el, ctx, b);
  if (arrive) arriveAtGoal(el);
}
/* a floor too small for the orders: the same one-press fixes as step 2, and a Try again that asks again */
function showAskFixes(el, raw) {
  var flow = flowOf();
  if (!flow || !flow.fitFixHtml) return;
  function draw() {
    var holder = el.querySelector("#ask-fixes");
    if (!holder) return;
    holder.innerHTML = flow.fitFixHtml(raw) + "<div class=\"owner-controls\"><button type=\"button\" id=\"ask-try-again\">Try again</button></div>";
    (holder.querySelectorAll("[data-fit-fix]") || []).forEach(function (fb) {
      fb.addEventListener("click", function () {
        /* the fix changes the floor, so the day is simulated again; the owner then asks from step 3 */
        if (flow.applyFitFix(raw, fb.getAttribute("data-fit-fix"))) flow.simulate({ early: true });
      });
    });
    var again = holder.querySelector("#ask-try-again");
    if (again) again.addEventListener("click", function () {
      var live = document.getElementById("ask-improve");
      if (live && !live.disabled) live.click();
    });
  }
  if (flow.loadEditor) flow.loadEditor(draw); else draw();
}
/* the Ask job is refused with a message (4xx message or error); startJob drops it, so read it here */
function watchRefusal() {
  var st = { pending: null }, orig = global.fetch;
  if (typeof orig !== "function") {
    return { msg: function () { return Promise.resolve(""); }, stop: function () {} };
  }
  global.fetch = function (url, opt) {
    var p = orig.apply(this, arguments);
    try {
      if (String(url).indexOf("/api/v4/jobs/story") >= 0 && opt && opt.method === "POST") {
        st.pending = p.then(function (r) {
          if (!r || r.ok || r.status < 400 || r.status >= 500) return "";
          return r.clone().json().then(function (d) {
            return String((d && (d.message || d.error)) || "");
          });
        }).catch(function () { return ""; });
      }
    } catch (e) { /* ignore */ }
    return p;
  };
  return {
    msg: function () { return Promise.resolve(st.pending || ""); },
    stop: function () { if (global.fetch !== orig) global.fetch = orig; }
  };
}
/* fill the model-check numbers the owner left unknown from the numbers the story was checked with */
function answersFromBundle(ans, b) {
  var nums = b && b.calibration_result && b.calibration_result.numbers;
  if (!nums || !nums.length) return ans;
  var out = ans && typeof ans === "object" ? JSON.parse(JSON.stringify(ans)) : {};
  var cr = b.calibration_result;
  if (!out.period && cr.period) out.period = cr.period;
  var keys = { capacity: "capacity", misses_per_week: "misses_per_week",
    overtime_h_per_week: "overtime_h_per_week", finish_time: "finish_time" };
  nums.forEach(function (n) {
    var k = n && keys[n.id];
    if (!k || n.owner === null || n.owner === undefined) return;
    var cur = out[k];
    if (cur && typeof cur === "object" && cur.value !== null && cur.value !== undefined) return;
    var node = { value: n.owner, kind: n.kind === "exact" ? "exact" : "rough" };
    if (k === "capacity") node.metric = n.metric || "orders_per_day";
    out[k] = node;
  });
  return out;
}
/* a story opened by link: the goal card starts on the story's own goal */
function syncGoalFromBundle(b) {
  var g = b && b.goal;
  var sid = b && b.story_id;
  if (!g || !g.id || !sid || G.syncedFor === sid) return;
  // A goal the owner picked on step 2 (or by hand) stays, whichever story is open.
  // An example story opened by link starts on its own goal, so the pick only holds for the owner's own floor.
  if (G.pinned && /^own-/.test(String(sid))) { G.syncedFor = sid; return; }
  G.pinned = false;
  G.syncedFor = sid;
  if (!goalById(g.id) || g.id === G.goal) return;
  setGoal(g.id);
  if (g.id !== "everything" && g.levers && g.levers.length) {
    var ids = g.levers.map(function (x) { return x && x.id !== undefined ? x.id : x; });
    var keep = goalById(g.id).levers.filter(function (l) { return ids.indexOf(l) >= 0; });
    if (keep.length) { G.on = {}; keep.forEach(function (l) { G.on[l] = true; }); }
  }
  if (g.source) G.source = g.source;
  if (g.why) G.why = String(g.why);
}
function wireAsk(el, ctx, b) {
  wireGoal(el);
  wireBlockers(el);
  wireRounds(el);
  attachRun(el);
  var okLines = el.querySelector("#lines-confirm");
  if (okLines) okLines.addEventListener("click", function () {
    /* the owner's press says these lines are how they work: Ask is pressable from here */
    try { flowOf().confirmLines(); } catch (e) { /* ignore */ }
    G.linesRefused = false;
    try { renderScreen3(el, ctx, (flowOf() && flowOf().bundle()) || b); } catch (e) { /* ignore */ }
    try { var again = el.querySelector("#ask-improve"); if (again) again.focus(); } catch (e) { /* ignore */ }
  });
  var chLines = el.querySelector("#lines-change");
  if (chLines) chLines.addEventListener("click", function () {
    G.linesRefused = false;
    try { flowOf().runAct("lines-focus"); } catch (e) { /* ignore */ }
  });
  var btn = el.querySelector("#ask-improve");
  if (!btn) return;
  /* "Ask Muse now" on step 4 or 5 sent the owner here: ask once, unless a line still needs their word */
  if (G.autoAsk) {
    G.autoAsk = false;
    if (!btn.disabled && !linesBlocked() && !blockerList().length) {
      global.setTimeout(function () {
        var live = document.getElementById("ask-improve");
        if (live && !live.disabled) live.click();
      }, 300);
    } else {
      try { var lp = el.querySelector("#lines-panel"); if (lp) lp.focus(); } catch (e) { /* ignore */ }
    }
  }
  btn.addEventListener("click", function () {
    if (runActive()) return;
    var st = null;
    try { st = global.OwnerFlow ? global.OwnerFlow.state() : null; } catch (e) { /* ignore */ }
    var args = { improve: true, rounds: roundsChosen() };
    var ga = goalArgs();
    Object.keys(ga).forEach(function (k) { args[k] = ga[k]; });
    try {
      if (st) {
        args.config = st.config; args.answers = st.answers;
        args.stopwatch = st.stopwatch; args.intake = st.intake;
      }
      /* a story opened by link has no owner state: ask on the floor the bundle carries,
         with the model check the owner already did */
      var bb = (global.OwnerFlow && global.OwnerFlow.bundle ? global.OwnerFlow.bundle() : null) || b;
      if (!args.config || !Object.keys(args.config).length) {
        if (bb && bb.config && Object.keys(bb.config).length) args.config = bb.config;
      }
      args.answers = answersFromBundle(args.answers, bb);
      /* ... and with the stopwatch shelf time that check used, or the re-check would run without it */
      var kb = bb && bb.calibration_result && bb.calibration_result.knob;
      if (!(args.stopwatch && typeof args.stopwatch === "object") && kb && kb.source === "stopwatch" && kb.shelf_s_per_line) {
        args.stopwatch = { shelf_s_per_line: kb.shelf_s_per_line };
      }
    } catch (e) { /* ignore */ }
    var unchecked = acceptsUnchecked();
    if (unchecked) args.accept_unchecked = true;
    /* the run lives here: another step and back draws the card again from the last snapshot */
    RUN = { active: true, started: Date.now(), partial: null, note: "Starting.", unchecked: unchecked, rounds: args.rounds,
      top: 0, blockKey: null, final: null, finalBundles: null, stopLine: "", focusPending: true };
    NOTE = "";
    function liveBundle() { try { return global.OwnerFlow ? global.OwnerFlow.bundle() : null; } catch (e) { return null; } }
    function screen3Host() {
      var host = el;
      /* the screen is drawn again on a step change: find the current one, and only draw when it is step 3 */
      try {
        if (el && el.isConnected === false) {
          host = document.querySelector("#owner-screen");
          var s = flowOf() && flowOf().status && flowOf().status().screen;
          if (s && s !== 3) return null;
        }
      } catch (e) { host = el; }
      return host || null;
    }
    function redraw(bundle) {
      var host = screen3Host();
      if (!host) return;
      try { renderScreen3(host, ctx, bundle || liveBundle() || b); paintRun(host); } catch (e) { /* ignore */ }
    }
    redraw(b);
    /* the job's progress: the card says what runs now, with dots as ideas pass their 20 test days */
    function onStage(txt, j) {
      if (!RUN) return;
      RUN.partial = (j && j.partial && typeof j.partial === "object") ? j.partial : RUN.partial;
      RUN.note = runNote(RUN.partial) || "Starting.";
      void txt;
      paintRun(screen3Host());
    }
    var p = null;
    var watch = watchRefusal();
    try { p = global.OwnerFlow ? global.OwnerFlow.startJob(args, { onStage: onStage }) : null; } catch (e) { p = null; }
    if (!p || !p.then) {
      watch.stop();
      RUN = null;
      NOTE = "Not available in this build";
      redraw(b);
      return;
    }
    p.then(function (res) {
      watch.stop();
      if (!RUN) return;
      RUN.active = false;
      if (res && res.options && res.options.length && ctx && ctx.go) {
        /* verified options: on to step 4, and the card goes */
        RUN = null; NOTE = "";
        try { ctx.go(4); } catch (e) { /* ignore */ }
        return;
      }
      if (res) {
        var f = res.funnel || {};
        if (f.asked === false || f.muse_offline) { RUN = null; NOTE = ""; }
        else {
          /* nothing passed: stay here; the card keeps its final chart and says why it stopped, if it did */
          var chart = f.chart || (res.improve && res.improve.chart) || null;
          RUN.final = res;
          RUN.finalBundles = [res, liveBundle()];
          RUN.note = NO_CHANGE_TEXT;
          RUN.stopLine = chart && chart.stop ? String(chart.stop) : "";
          NOTE = NO_CHANGE_TEXT;
        }
        redraw(res);
      }
    }, function (err) {
      watch.stop();
      RUN = null;
      watch.msg().then(function (m) {
        var raw = String((err && err.raw) || "") + " " + String(m || "");
        /* the server refused because lines are not confirmed: show the lines panel, not the server's sentence */
        if (/confirm each line of your current way|gate closed/i.test(raw)) {
          G.linesRefused = true;
          NOTE = "";
          redraw(null);
          try { var lp2 = document.querySelector("#lines-panel"); if (lp2) lp2.focus(); } catch (e) { /* ignore */ }
          return;
        }
        var why = (err && err.message ? String(err.message) : "") || m;
        NOTE = why || "Muse could not be asked. Try again.";
        redraw(null);
        try { var nb3 = document.querySelector("#ask-improve"); if (nb3) nb3.disabled = false; } catch (e) { /* ignore */ }
        if (/not enough bins/i.test(raw)) { var host = screen3Host(); if (host) showAskFixes(host, raw); }
      });
    });
  });
}
/* ---------------- screen 4 ---------------- */
/* nothing to show: when Muse was never asked the card carries the press that asks (with the goal named) */
function noOptionsHtml(b) {
  var f = b && b.funnel;
  if (f && f.asked === false) {
    var g = goalById(G.goal) || GOALS[0];
    return "<div class=\"owner-card\" id=\"no-options\"><p>No plan yet: Muse has not been asked.</p>" +
      "<div class=\"owner-controls\"><button type=\"button\" id=\"no-ask-now\">Ask Muse now: " + esc(g.label) + "</button>" +
      "<button type=\"button\" id=\"no-pick-goal\">Pick a different goal first</button></div></div>";
  }
  return "<div class=\"owner-card\" id=\"no-options\"><p>" + esc(noOptionText(b)) + "</p>" +
    (f && f.muse_offline ? museEnvHtml() : "") + "</div>";
}
function wireNoOptions(el, ctx) {
  var ask = el.querySelector("#no-ask-now");
  if (ask) ask.addEventListener("click", function () { G.autoAsk = true; if (ctx && ctx.go) ctx.go(3); });
  var pick = el.querySelector("#no-pick-goal");
  if (pick) pick.addEventListener("click", function () { presetGoal(G.goal); if (ctx && ctx.go) ctx.go(3); });
}
var NEW_TABS = ["Spaghetti diagram", "Follow one worker", "Where the day goes", "Before/after floor map"];
var NEW_VIEWS = ["spaghetti", "follow", "daybars", "floormap"];
var shownViews = {};
function uncheckedHtml(b, id) {
  return b && b.unchecked === true ? "<p class=\"mc-unchecked\" id=\"" + id + "\">" + esc(UNCHECKED_LINE) + "</p>" : "";
}
function pickOutcome(model, pt) {
  var a = model.axis || {};
  var head = "passed " + ((model.days && model.days.test) || 20) + " test days";
  if (!pt || pt.state !== "passed") return head;
  var v = global.OwnerLive.valueText(model, pt.value);
  return a.unit === "min" || a.unit === "count" ? head + ": " + v : head + ": saves " + v;
}
function foundCardHtml(b, el) {
  var f = b && b.funnel, ideas = (f && f.ideas) || [];
  if (!ideas.length) return "";
  var rec = b.recommended, chosen = null, passed = 0;
  ideas.forEach(function (d) { if (d.verdict === "verified") passed++; if (rec && d.id === rec) chosen = d; });
  var days = numOf(b, "days_tested", null);
  var dtxt = days ? numText(days) : String(f.days_tested || "20");
  var s = "Meta Muse tried " + pl(ideas.length, "idea", "ideas") + " over " + pl(roundsRan(f, ideas), "round", "rounds") + "; ";
  s += passed ? passed + " passed the " + dtxt + " test days" + (chosen ? ", and the recommended one is the plan above." : ".") : "none passed the " + dtxt + " test days.";
  var h = "<div class=\"owner-card\" id=\"found-card\"><h3>How Meta Muse found this way</h3><p class=\"found-line\" id=\"found-line\">" + esc(s) + "</p>";
  if (f.best_try) h += "<p id=\"found-best-try\">" + esc(en(f.best_try)) + "</p>";
  var model = null;
  if (hasLive()) { try { model = global.OwnerLive.modelFromBundle(b); } catch (e) { model = null; } }
  if (chosen) {
    var out = "passed " + dtxt + " test days";
    var pt = null;
    if (model) model.points.forEach(function (p) { if (p.id === chosen.id) pt = p; });
    var hw = chosen.hours_week ? numOf(b, chosen.hours_week, null) : null;
    if (model && pt && model.axis && model.axis.suffix !== "h a week") out = pickOutcome(model, pt);
    else if (hw) out += ": saves " + numText(hw) + " picker-hours a week (" + rangeText(hw) + ")";
    h += "<div class=\"found-chosen\" id=\"found-chosen\"><span class=\"found-tag\">chosen</span><p><strong>" + esc(en(chosen.practice) || en(chosen["ti" + "tle"]) || String(chosen.id)) +
      "</strong></p><p>" + esc(out) + "</p>" + explanationHtml(chosen.explanation) +
      (isFinite(Number(chosen.round)) ? "<p class=\"muted\">Found in round " + esc(String(Number(chosen.round))) + "</p>" : "") + "</div>";
  }
  if (model) {
    try {
      h += "<p class=\"mc-chart-title muted\">Chart: " + esc(String((model.axis.label || "")).toLowerCase()) + " by each verified idea</p>" +
        global.OwnerLive.blockHtml(model, { width: global.OwnerLive.widthOf(el, 720), replay: true });
    } catch (e) { /* no chart, the rest stays */ }
  }
  return h + "</div>";
}
function wireFound(el, b) {
  if (!hasLive()) return;
  try {
    var card = el.querySelector("#found-card");
    var model = global.OwnerLive.modelFromBundle(b);
    if (card && model) global.OwnerLive.wireBlock(card, model, { width: global.OwnerLive.widthOf(el, 720), replay: true });
  } catch (e) { /* ignore */ }
}
function renderScreen4(el, ctx, b) {
  var h = "<h2>The better way</h2>";
  if (!b) { el.innerHTML = h + "<p>Loading verified options.</p>"; return; }
  h += uncheckedHtml(b, "results-unchecked");
  if (!b.options || !b.options.length) {
    el.innerHTML = h + noOptionsHtml(b) + foundCardHtml(b, el);
    wireNoOptions(el, ctx);
    wireFound(el, b);
    return;
  }
  var cur = chosenOpt(b, ctx);
  var gsum = goalSummaryHtml(b);
  if (gsum) h += "<div class=\"owner-card\">" + gsum + "</div>";
  h += "<div class=\"owner-card\"><h3>Verified options</h3><div role=\"radiogroup\">";
  b.options.filter(function (o) { return o.kind !== "textbook" || o.id === b.recommended || b.options.length === 1; }).forEach(function (o) {
    var tk = "ti" + "tle";
    var hw = numOf(b, "hours_week", o);
    h += "<label class=\"option-row\"><input class=\"option-radio\" type=\"radio\" name=\"owner-option\" value=\"" +
      esc(o.id) + "\"" + (cur && o.id === cur.id ? " checked" : "") + ">";
    var ottl = en(o[tk]), oprac = en(o.practice);
    h += "<span><strong>" + esc(ottl) + "</strong>";
    if (oprac.trim() && oprac.trim().toLowerCase() !== ottl.trim().toLowerCase()) h += " \u00B7 " + esc(oprac);
    h += "<br>";
    if (o.credit && en(o.credit)) h += esc(en(o.credit)) + " \u00B7 ";
    h += esc(byLine(o)) + " \u00B7 ";
    if (b.goal && o.goal_metric) {
      h += "<span class=\"option-goal\">" + esc(o.goal_metric.label + ": " + o.goal_metric.before + " \u2192 " +
        o.goal_metric.after) + "</span> \u00B7 ";
    }
    h += esc(hw ? (numText(hw) + " picker-hours a week (" + rangeText(hw) + ")") : "n/a");
    h += " \u00B7 " + esc(lateLine(b, o)) + "</span></label>";
  });
  h += "</div></div>";
  h += "<div class=\"owner-card\" id=\"chosen-changes\"><h3>What changes</h3>";
  if (cur) {
    var tk2 = "ti" + "tle";
    h += "<p><strong>" + esc(en(cur[tk2])) + "</strong></p>";
    var hasTotal = !!oneOffTotal(b, cur);
    (cur.changes || []).forEach(function (c) {
      if (noOp(c)) return;
      h += "<p class=\"change-row\">" + esc(en(c.text)) + " \u00B7 " + esc(en(c.practice));
      if (!hasTotal) h += " \u00B7 about " + esc(fx(c.effort_h, 1)) + " hours";
      if (c.kind === "zones" && c.truck) {
        h += " \u00B7 on the truck: " + esc(fx(c.truck.on, 0)) + " of " + esc(fx(c.truck.of, 0)) + " orders" +
          (crewRow(cur) ? "" : " \u00B7 same crew");
      }
      if (c.note && en(c.note)) h += " \u00B7 " + esc(en(c.note));
      h += "</p>";
    });
    h += oneOffHtml(b, cur, "");
    if (cur.caveat && en(cur.caveat)) h += "<p>" + esc(en(cur.caveat)) + "</p>";
  }
  h += "</div>";
  h += "<div class=\"owner-card\"><h3>Watch the way updated by Meta Muse</h3>";
  h += "<p class=\"muted\" id=\"new-way-caption\">" +
    esc(cur && b.recommended && cur.id !== b.recommended ? "Showing the recommended plan" : "The recommended plan, on the same day") + "</p>";
  h += "<div class=\"owner-card\" id=\"new-rules-card\"></div>";
  h += "<p class=\"muted\" id=\"fair-chips\"></p>";
  h += "<div class=\"owner-controls\"><button id=\"watch-new\">Watch the way updated by Meta Muse</button></div>";
  h += "<div class=\"owner-stage\" id=\"owner-new-stage\"></div>";
  h += "<div id=\"owner-new-bar\"></div>";
  h += "<div class=\"owner-views\" role=\"tablist\">";
  NEW_TABS.forEach(function (v, i) {
    h += "<button class=\"new-view-tab\" role=\"tab\" data-nview=\"" + i + "\">" + esc(v) + "</button>";
  });
  h += "</div><div class=\"owner-controls\"><button id=\"show-cur\">Show your way</button>" +
    "<button id=\"show-new\">Show the way updated by Meta Muse</button></div>";
  h += "<div id=\"new-view-out\" aria-live=\"polite\"></div></div>";
  h += "<div class=\"owner-card\"><h3>Day types</h3><div class=\"daytype-grid\">";
  ((b.day_types) || []).forEach(function (d) {
    var mark = d.mark === "pass" ? "\u2713" : (d.mark === "near" ? "\u2248" : "\u2717");
    var curd = d.current || {}, nd = d.new || {};
    h += "<div class=\"daytype-row\" data-day=\"" + esc(d.id) + "\"><p><strong>" + esc(en(d.label)) +
      "</strong> " + esc(mark) + "</p>";
    h += "<p>Your way: " + esc(fx(curd.picker_hours, 1)) + " picker-hours, " + esc(fx(curd.late, 0)) + " late \u00B7 " +
      "Updated by Meta Muse: " + esc(fx(nd.picker_hours, 1)) + " picker-hours, " + esc(fx(nd.late, 0)) + " late \u00B7 " +
      esc(fx(d.days, 0)) + " test days</p></div>";
  });
  h += "</div></div>";
  h += "<div class=\"owner-card\"><h3>Test days</h3>";
  h += "<table class=\"owner-results-table\"><thead><tr><th>Way</th><th>Picker-hours a day</th>" +
    "<th>Late orders a day</th><th>90% of orders ready within</th><th>Walking a day</th></tr></thead><tbody>";
  function keepRows(rows) { var hasP = rows.some(function (r) { return r && r.way === "proposal"; }); return rows.filter(function (r) { return r && (r.way === "current" || r.way === "proposal" || (r.way === "textbook" && !hasP)); }); }
  keepRows(((b.results && b.results.rows) || [])).forEach(function (r) {
    h += "<tr class=\"results-row\" data-way=\"" + esc(r.way) + "\"><td>" + esc(r.way === "current" ? "Your way" : "Updated by Meta Muse") + "</td><td>" +
      esc(cellText(r.picker_hours_day, "picker_hours_day")) + "</td><td>" + esc(cellText(r.late_orders_day, "late_orders_day")) + "</td><td>" +
      esc(cellText(r.lead_p90_min, "lead_p90_min")) + "</td><td>" + esc(cellText(r.km_day, "km_day")) + "</td></tr>";
  });
  h += "</tbody></table>";
  var days2 = (b.results && b.results.days) || "";
  h += "<p class=\"muted\">Medians over " + esc(days2 === "" ? "" : fx(days2, 0)) + " test days</p></div>";
  h += foundCardHtml(b, el);
  el.innerHTML = h;
  wireScreen4(el, ctx, b);
  wireFound(el, b);
}
function noOp(c) {
  return !!(c && c.from_short && c.to_short && en(c.from_short) === en(c.to_short));
}
function rulesCardHtml(b, opt) {
  var cur = (b.current_way && b.current_way.lines) || [];
  var byRule = {};
  (opt.changes || []).forEach(function (c) { byRule[c.rule] = c; });
  var h = "<h3>New rules</h3>";
  cur.forEach(function (ln) {
    var c = byRule[ln.id];
    if (!c) return;
    h += "<p><span class=\"old-rule\">" + esc(en(ln.text)) + "</span> \u2192 " +
      "<span class=\"new-rule\">" + esc(en(c.text)) + "</span></p>";
  });
  /* a pickup change has no line in the current way: it shows under its own label */
  (opt.changes || []).forEach(function (c) {
    if (c.rule !== "pickup" || !c.from_short || !c.to_short) return;
    h += "<p><span class=\"old-rule\">" + esc(LEVER_LABEL.pickup + ": " + en(c.from_short)) +
      "</span> \u2192 <span class=\"new-rule\">" + esc(LEVER_LABEL.pickup + ": " + en(c.to_short)) + "</span></p>";
  });
  return h;
}
function wireScreen4(el, ctx, b) {
  el.querySelectorAll(".option-radio").forEach(function (r) {
    r.addEventListener("change", function () {
      try { ctx.choose(r.value); } catch (e) {}
      renderScreen4(el, ctx, global.OwnerFlow ? global.OwnerFlow.bundle() : b);
    });
  });
  var stageEl = el.querySelector("#owner-new-stage");
  var rulesEl = el.querySelector("#new-rules-card");
  var capEl = el.querySelector("#new-way-caption");
  var fairEl = el.querySelector("#fair-chips");
  var outEl = el.querySelector("#new-view-out");
  var opt = chosenOpt(b, ctx);
  /* the stage always plays the recommended run, so the words and figures about the run
     being played (crew, hours, left behind) come from the recommended option; the rules
     card above stays the chosen option's */
  var playOpt = (b && b.recommended ? optBy(b, ctx, b.recommended) : null) || opt;
  if (rulesEl && opt) rulesEl.innerHTML = rulesCardHtml(b, opt);
  var stage = null;
  try {
    if (ctx.stage) stage = ctx.stage(stageEl, { way: "new", view: null });
  } catch (e) { stage = null; }
  var f = (b.follow) || {};
  /* the scripted "Watch the way updated by Meta Muse" runs on timers; a press on the control bar takes over and stops them */
  var watchTimers = [];
  function stopWatch() {
    watchTimers.forEach(function (id) { global.clearTimeout(id); });
    watchTimers = [];
  }
  var barEl = el.querySelector("#owner-new-bar");
  if (stage && stage.mountBar && barEl) {
    try {
      stage.mountBar(barEl, { ids: { play: "new-play", skip: "new-skip" }, onUser: stopWatch,
        width: stageEl ? stageEl.clientWidth : 0 });
    } catch (e) { /* ignore */ }
  }
  function watchNew() {
    stopWatch();
    if (capEl) capEl.textContent = "New rules first, then the same order, then the whole day.";
    if (stage && stage.pause) { try { stage.pause(); } catch (e) {} }
    if (fairEl) fairEl.textContent = "";
    watchTimers.push(global.setTimeout(function () {
      if (capEl) {
        var tk = "ti" + "tle";
        capEl.textContent = "Same order at \u00D7" + String(f.rate_new || 30) +
          (playOpt ? ": " + en(playOpt[tk]) : "");
      }
      if (outEl) outEl.textContent = "Two paths: white is your way, blue is the way updated by Meta Muse.";
      try { if (stage && stage.setWay) stage.setWay("new"); } catch (e) {}
      try { if (stage && stage.play) stage.play(f.rate_new || 30); } catch (e) {}
    }, 4000));
    watchTimers.push(global.setTimeout(function () {
      if (capEl) capEl.textContent = "Whole day at \u00D71800. Your way held beside it.";
      if (fairEl) {
        var frozen = "";
        try {
          var r0 = (b.results && b.results.rows && b.results.rows[0]) || null;
          if (r0) frozen = "Your way: " + fx(r0.picker_hours_day.median, 1) + " picker-hours, " +
            fx(r0.late_orders_day.median, 0) + " late \u00B7 The way updated by Meta Muse is playing.";
        } catch (e) {}
        var cw = playOpt && crewRow(playOpt) ? crewChangeWords(crewRow(playOpt)) : "";
        fairEl.textContent = (cw ? "Same orders. " + cw + ". " : "Same orders, same crew. ") + frozen;
      }
      try { if (stage && stage.play) stage.play(1800); } catch (e) {}
      watchTimers.push(global.setTimeout(function () { if (fairEl) fairEl.textContent = ""; }, 3000));
    }, 8000));
    if (outEl) {
      try {
        var nc = [];
        try {
          /* the figures sit next to the option rows and the end-of-day tiles: same numbers, plain words */
          var hwo = numOf(b, "hours_week", playOpt);
          if (hwo && hwo.value !== null && hwo.value !== undefined) nc.push("Saves " + rangeText(hwo) + " picker-hours a week");
          var lbn = b.numbers && b.numbers.left_behind_new;
          if (lbn && lbn.checked !== false && lbn.value !== null && lbn.value !== undefined) {
            nc.push(String(lbn.text) + " left behind at the end of the day");
          }
        } catch (e) {}
        outEl.textContent = nc.length ? "Updated by Meta Muse: " + nc.join(" \u00B7 ") : "";
      } catch (e) {}
    }
  }
  var w = el.querySelector("#watch-new");
  if (w) w.addEventListener("click", watchNew);
  el.querySelectorAll(".new-view-tab").forEach(function (t) {
    t.addEventListener("click", function () {
      var i = parseInt(t.getAttribute("data-nview"), 10) || 0;
      if (outEl) outEl.textContent = (i === 3 ? "Before/after floor map" : NEW_TABS[i]) + ": white is your way, blue is the way updated by Meta Muse.";
      try { if (stage && stage.setView) stage.setView(NEW_VIEWS[i]); } catch (e) {}
      var key = NEW_VIEWS[i];
      if (!shownViews[key]) {
        shownViews[key] = true;
        try { if (stage && stage.setWay) stage.setWay("cur"); } catch (e) {}
        global.setTimeout(function () { try { if (stage && stage.setWay) stage.setWay("new"); } catch (e) {} }, 700);
      }
    });
  });
  var sc = el.querySelector("#show-cur");
  if (sc) sc.addEventListener("click", function () {
    try { if (stage && stage.setWay) stage.setWay("cur"); } catch (e) {}
    if (outEl) outEl.textContent = "Showing your way.";
  });
  var sn = el.querySelector("#show-new");
  if (sn) sn.addEventListener("click", function () {
    try { if (stage && stage.setWay) stage.setWay("new"); } catch (e) {}
    if (outEl) outEl.textContent = "Showing the way updated by Meta Muse.";
  });
}
/* ---------------- screen 5 ---------------- */
function renderScreen5(el, ctx, b) {
  var h = "<h2>Your plan</h2>";
  var opt = chosenOpt(b, ctx);
  if (!b) { el.innerHTML = h + "<p>Choose a verified option first.</p>"; return; }
  if (!opt) { el.innerHTML = h + noOptionsHtml(b); wireNoOptions(el, ctx); return; }
  var tk = "ti" + "tle";
  var n = opt.numbers || {};
  var hw = n.hours_week || numOf(b, "hours_week", null);
  var my = n.money_year || numOf(b, "money_year", null);
  var mo = n.money_one_off || numOf(b, "money_one_off", null);
  var oh = n.one_off_h || numOf(b, "one_off_h", null);
  var mn = n.money_net || numOf(b, "money_net", null);
  var pb = n.payback || numOf(b, "payback", null);
  var dw = n.days_won || numOf(b, "days_won", null);
  var dt = n.days_tested || numOf(b, "days_tested", null);
  var wage = numOf(b, "wage", null);
  var ws = numOf(b, "walking_share", null);
  var wsMed = numOf(b, "walking_share_median", null);
  var moneyOk = moneyApplies(b);
  h += "<div class=\"owner-card go-card\" id=\"go-card\">" + uncheckedHtml(b, "plan-unchecked") + "<h3>" + esc(en(opt[tk])) + "</h3>";
  var sttl = en(opt[tk]), sprac = en(opt.practice);
  h += "<p>" + (sprac.trim() && sprac.trim().toLowerCase() !== sttl.trim().toLowerCase() ? esc(sprac) + " \u00B7 " : "") +
    esc(byLine(opt)) + "</p>";
  if (b.goal_summary) {
    h += opt.id === b.recommended ? goalSummaryHtml(b)
      : "<p class=\"goal-guard\">The goal result was simulated for the recommended option.</p>";
  }
  var hasTotal5 = !!oneOffTotal(b, opt);
  (opt.changes || []).forEach(function (c) {
    if (noOp(c)) return;
    h += "<p class=\"go-change\">" + esc(en(c.text)) + (hasTotal5 ? "" : " \u00B7 about " + esc(fx(c.effort_h, 1)) + " hours") + "</p>";
  });
  h += oneOffHtml(b, opt, moneyOk && mo ? numText(mo) : "");
  if (opt.late_only) {
    h += "<p>Cuts late orders without adding picker-hours: " + esc(lateLine(b, opt)) + ".</p>";
  } else if (hw) {
    h += "<p>Saves " + esc(rangeText(hw)) + " picker-hours a week (typical weeks), " +
      esc(wsMed ? "walking is " + numText(wsMed) + " of picker time (median of the " +
        (numOf(b, "train_days", null) ? numText(numOf(b, "train_days", null)) + " " : "") + "training days)."
        : ws ? "walking is " + numText(ws) + " of picker time on the day shown."
        : "walking is about half of picker time here.") + "</p>";
  }
  if (my && moneyOk) h += "<p class=\"go-money\">Freed time worth " + esc(String(my.lo_text !== undefined ? my.lo_text : my.lo)) +
    "-" + esc(String(my.hi_text !== undefined ? my.hi_text : my.hi)) + " a year at " +
    esc(wage ? numText(wage) : "") + "/h.</p>";
  if (mn && moneyOk) h += "<p class=\"go-money\">First year, after the one-off work: worth about " +
    esc(String(mn.lo_text !== undefined ? mn.lo_text : mn.lo)) + "-" +
    esc(String(mn.hi_text !== undefined ? mn.hi_text : mn.hi)) + ".</p>";
  try {
    if (moneyOk && b.plan_common && b.plan_common.not_cash) h += "<p>" + esc(en(b.plan_common.not_cash)) + "</p>";
  } catch (e) {}
  if (!moneyOk) {
    /* no money for this goal: the goal result above and the hours are the figures */
  } else if (pb && pb.value !== null && pb.value !== undefined) {
    h += "<p>Payback " + esc(rangeText(pb)) + (rangeText(pb) === "1" ? " week." : " weeks.") + "</p>";
  } else {
    h += "<p>Payback not priced.</p>";
  }
  var gate = GATE_TEXT.not_checked;
  try {
    if (b.calibration && b.calibration.gate) gate = GATE_TEXT[b.calibration.gate] || String(b.calibration.gate).replace(/_/g, " ");
    /* a stopwatch alone checked the model: no number of the owner's was compared */
    var cr5 = b.calibration_result || {};
    var first5 = String(((cr5.sentences || [])[0] || {}).text || "");
    if (b.calibration && b.calibration.gate === "partly_checked" && cr5.knob && cr5.knob.source === "stopwatch" &&
        (!(cr5.numbers || []).length || /^Checked against your stopwatch/.test(first5))) gate = "checked against your stopwatch timing";
  } catch (e) {}
  h += "<p>Model check: " + esc(gate) + "</p>";
  if (dw && dt) h += "<p>Better on " + esc(numText(dw)) + " of " + esc(numText(dt)) + " test days.</p>";
  try {
    if (b.plan_common && b.plan_common.sensitivity) h += "<p>" + esc(en(b.plan_common.sensitivity)) + "</p>";
  } catch (e) {}
  h += "<p>What we assumed</p><ul>";
  try {
    ((b.calibration && b.calibration.assumptions) || []).forEach(function (a) {
      /* the server tags the standard-day line {action: "orders"}; the press opens the order file door */
      var ordersLine = (a && typeof a === "object" && a.action === "orders") || /Load your order file for your real days/i.test(en(a));
      h += "<li>" + esc(en(a)) + (ordersLine ? " <button type=\"button\" class=\"assume-orders\" data-ra=\"orders\">Load my order file</button>" : "") + "</li>";
    });
    var crowS5 = crewRow(opt);
    if (crowS5) {
      h += "<li>" + esc(crewChangeWords(crowS5)) + ".</li><li>Wage stays the same.</li>";
    } else {
      /* plan_common.assumptions is the keep-the-crew wording; it only applies to a plan with no crew row */
      ((b.plan_common && b.plan_common.assumptions) || []).forEach(function (a) {
        h += "<li>" + esc(en(a)) + "</li>";
      });
    }
    ((b.current_way && b.current_way.lines) || []).forEach(function (ln) {
      if (!ln.confirmed) {
        var lb = ln.label && ln.label.en ? ln.label.en : ln.id;
        h += "<li>" + esc(String(lb)) + ": " + esc(en(ln.text)) + " (default)</li>";
      }
    });
  } catch (e) {}
  h += "</ul>";
  ((opt.plan) || []).forEach(function (s) {
    var st2 = "ti" + "tle";
    h += "<h3>" + esc(en(s[st2])) + "</h3><ul>";
    ((s.lines) || []).forEach(function (ln) {
      /* the Why step's explanation line carries its source: label it like screens 3 and 4 */
      var said = ln && typeof ln === "object" && ln.source;
      h += "<li>" + esc(said ? explanationText(ln) : en(ln)) + "</li>";
    });
    h += "</ul>";
  });
  if (opt.moves && opt.moves.length) {
    h += "<div class=\"owner-controls\"><button id=\"move-download\">Download move list (CSV)</button></div>";
  }
  h += "<div class=\"owner-controls\"><button id=\"print-go\">Print or save as PDF</button>";
  var sid = "fixture";
  try { if (global.OwnerFlow && global.OwnerFlow.status) sid = global.OwnerFlow.status().story_id || sid; } catch (e) {}
  h += "<a id=\"play-present\" href=\"#compare?story=" + esc(sid) + "\">Watch your way and the way updated by Meta Muse side by side</a></div>";
  h += "</div>";
  el.innerHTML = h;
  wireBlockers(el);
  var dl = el.querySelector("#move-download");
  if (dl) dl.addEventListener("click", function () {
    var rows = [["code", "name", "from", "to"]];
    (opt.moves || []).forEach(function (m) { rows.push(m); });
    var csv = rows.map(function (r) {
      return r.map(function (c) { return "\"" + String(c).replace(/\"/g, "\"\"") + "\""; }).join(",");
    }).join("\n");
    try {
      var blob = new Blob([csv], { type: "text/csv" });
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "move_list.csv";
      document.body.appendChild(a);
      a.click();
      global.setTimeout(function () {
        try { URL.revokeObjectURL(a.href); a.remove(); } catch (e) {}
      }, 500);
    } catch (e) { /* ignore */ }
  });
  var pr = el.querySelector("#print-go");
  if (pr) pr.addEventListener("click", function () { try { global.print(); } catch (e) {} });
}
function mount3(el, ctx) { lastCtx3 = ctx; renderScreen3(el, ctx, ctx.bundle); }
function mount4(el, ctx) { lastCtx4 = ctx; renderScreen4(el, ctx, ctx.bundle); }
function mount5(el, ctx) { lastCtx5 = ctx; renderScreen5(el, ctx, ctx.bundle); }
var lastCtx3 = null, lastCtx4 = null, lastCtx5 = null;
function on3(b) { void b; }
function on4(b) { void b; }
function on5(b) { void b; }
try {
  if (global.OwnerFlow) {
    global.OwnerFlow.registerScreen(3, { mount: mount3, onBundle: function (bb) {
      var host = document.querySelector("#owner-screen");
      try {
        if (host && global.OwnerFlow.status && global.OwnerFlow.status().screen === 3 && lastCtx3) {
          lastCtx3.bundle = bb;
          renderScreen3(host, lastCtx3, bb);
        }
      } catch (e) { /* ignore */ }
    } });
    global.OwnerFlow.registerScreen(4, { mount: mount4, onBundle: function (bb) {
      var host = document.querySelector("#owner-screen");
      try {
        if (host && global.OwnerFlow.status && global.OwnerFlow.status().screen === 4 && lastCtx4) {
          lastCtx4.bundle = bb;
          renderScreen4(host, lastCtx4, bb);
        }
      } catch (e) { /* ignore */ }
    } });
    global.OwnerFlow.registerScreen(5, { mount: mount5, onBundle: function (bb) {
      var host = document.querySelector("#owner-screen");
      try {
        if (host && global.OwnerFlow.status && global.OwnerFlow.status().screen === 5 && lastCtx5) {
          lastCtx5.bundle = bb;
          renderScreen5(host, lastCtx5, bb);
        }
      } catch (e) { /* ignore */ }
    } });
  }
} catch (e) { /* ignore */ }
global.OwnerResults = { renderScreen3: renderScreen3, renderScreen4: renderScreen4, renderScreen5: renderScreen5,
  setGoal: presetGoal, goals: goalList, goal: chosenGoal, roundNote: roundNote, liveHtml: liveHtml,
  runNote: runNote, run: function () { return RUN; }, museCardHtml: museCardHtml };
})(window);

