/* The live plot for Meta Muse's ideas and for the model check. Classic IIFE, global.OwnerLive.
   One chart function draws the plot while a job runs and in the results (step 4, Compare). */
(function (global) {
"use strict";
var AIMS = [10, 20, 30];
var MS = { aim: 20 };
try {
  var stored = Number(global.localStorage && global.localStorage.getItem("floorlab.aim"));
  if (AIMS.indexOf(stored) >= 0) MS.aim = stored;
} catch (e) { /* the page works without it */ }
var AXES = {
  everything: { label: "Picker-hours saved a week", unit: "h", digits: 1, suffix: "h a week" },
  walking: { label: "Walking saved a day", unit: "km", digits: 2, suffix: "km a day" },
  labour: { label: "Picker-hours saved per 100 orders", unit: "h", digits: 2, suffix: "h per 100 orders" },
  turnaround: { label: "Minutes sooner for 90% of orders", unit: "min", digits: 0, suffix: "min sooner" },
  cost: { label: "Cost saved per order", unit: "money", digits: 2, suffix: "an order" },
  crew: { label: "People fewer on shift", unit: "count", digits: 0, suffix: "fewer on shift" }
};
var METRIC = { walking: "walking_km", labour: "hours_per_100_orders", turnaround: "lead_p90_min", cost: "cost_per_order", crew: "n_workers" };
var DECIDED = { passed: 1, failed: 1, not_tested: 1, lost: 1, refused: 1 };
var MARK_NONE = { refused: 1, lost: 1, failed: 1, not_tested: 1 };

function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
function en(x) { return x && typeof x === "object" && x.en !== undefined ? String(x.en) : (x === null || x === undefined ? "" : String(x)); }
function fx(v, nd) {
  var n = Number(v);
  if (v === null || v === undefined || v === "" || !isFinite(n)) return String(v);
  return n.toLocaleString("en-US", { minimumFractionDigits: nd, maximumFractionDigits: nd });
}
function r1(n) { return Math.round(n * 10) / 10; }
function med(arr) {
  var a = (arr || []).map(Number).filter(function (x) { return isFinite(x); }).sort(function (x, y) { return x - y; });
  if (!a.length) return null;
  var m = a.length >> 1;
  return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2;
}
function reduced() {
  try { return !!(global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches); } catch (e) { return false; }
}

/* ---------------- the aim (display only) ---------------- */
function aim() { return MS.aim; }
function setAim(n) {
  n = Number(n);
  if (AIMS.indexOf(n) < 0) return MS.aim;
  MS.aim = n;
  try { global.localStorage.setItem("floorlab.aim", String(n)); } catch (e) { /* per-viewer convenience */ }
  return MS.aim;
}

/* ---------------- words ---------------- */
function axisOf(m) {
  var a = (m && m.axis) || {};
  var d = AXES.everything;
  return { label: a.label || d.label, unit: a.unit || d.unit, digits: a.digits === undefined ? d.digits : a.digits,
    suffix: a.suffix || d.suffix, currency: a.currency || "$" };
}
function valueText(m, v) {
  var a = axisOf(m), n = Number(v);
  if (!isFinite(n)) return String(v);
  if (a.unit === "money") return (n < 0 ? "-" : "") + a.currency + fx(Math.abs(n), a.digits) + " " + a.suffix;
  return fx(n, a.digits) + " " + a.suffix;
}
function baseOf(m) { return m && m.base && Number(m.base.value) > 0 ? m.base : null; }
function daysTest(m) { return (m && m.days && m.days.test) || 20; }
function bestOf(m) {
  var best = null;
  ((m && m.points) || []).forEach(function (p) {
    if (p.state === "passed" && isFinite(Number(p.value)) && (!best || Number(p.value) > best.value)) {
      best = { id: p.id, value: Number(p.value), name: p.name };
    }
  });
  return (m && m.best && best) ? m.best : best;
}
function aimSentence(m) {
  var running = !m || m.run === "running" || !m.run;
  var best = bestOf(m), base = baseOf(m), n = daysTest(m);
  if (!best) return running ? "Nothing has passed the " + n + " test days yet." : "Nothing passed the " + n + " test days.";
  var lead = running ? "Best so far" : "Best found";
  if (!(best.value > 0)) return "The ideas that passed save nothing on this measure.";
  if (!base) return lead + ": " + valueText(m, best.value) + ".";
  var a = MS.aim;
  var pct = best.value / base.value * 100;
  if (pct >= a) return "Aim reached: " + fx(Math.round(pct), 0) + "% better than your way.";
  var shown = Math.round(pct) >= a ? fx(Math.floor(pct * 10) / 10, 1) : fx(Math.round(pct), 0);
  var share = Math.min(99, Math.floor(pct / a * 100));
  return lead + ": " + valueText(m, best.value) + ", " + shown + "% better than your way. Aim " + a + "%: " + share + "% of the way there.";
}
function keyLine(m) {
  return "● passed the " + daysTest(m) + " test days · ○ being tested · × did not pass" + (baseOf(m) ? " · dashed line: your aim" : "");
}

/* ---------------- geometry helpers ---------------- */
function niceStep(x) {
  if (!(x > 0)) return 1;
  var p = Math.pow(10, Math.floor(Math.log(x) / Math.LN10));
  var f = x / p;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p;
}
function decimalsOf(step) {
  var s = Math.round(step * 1000) / 1000;
  if (s % 1 === 0) return 0;
  return (s * 10) % 1 === 0 ? 1 : 2;
}
/* the least top the scale needs: the best dot with some air, and room for the highest aim (30%) and its words */
function topOf(m) {
  var hi = 0;
  ((m && m.points) || []).forEach(function (p) { if (p.state === "passed" && Number(p.value) > hi) hi = Number(p.value); });
  var base = baseOf(m);
  var need = Math.max(hi * 1.15, base ? base.value * 0.30 * 1.25 : 0);
  if (!(need > 0)) need = base ? base.value * 0.375 : 1;
  return need;
}
function lowOf(m) {
  var lo = 0;
  ((m && m.points) || []).forEach(function (p) { if (p.state === "passed" && Number(p.value) < lo) lo = Number(p.value); });
  return lo;
}
function T(x, y, txt, cls, size, anchor) {
  return "<text x=\"" + x.toFixed(1) + "\" y=\"" + y.toFixed(1) + "\" class=\"" + cls + "\" font-size=\"" + size + "\"" +
    (anchor ? " text-anchor=\"" + anchor + "\"" : "") + ">" + esc(txt) + "</text>";
}

/* ---------------- the chart ---------------- */
function chartSvg(model, opts) {
  opts = opts || {};
  model = model || {};
  var W = Math.round(Math.max(300, Math.min(720, Number(opts.width) || 440)));
  var axis = axisOf(model);
  var slots = Math.max(1, Math.floor(Number(model.slots)) || 12);
  var asked = Math.max(1, Math.floor(Number(model.rounds_asked)) || Math.ceil(slots / 4));
  var pts = (model.points || []).filter(function (p) { return p && isFinite(Number(p.slot)) && p.slot >= 0 && p.slot < slots; });
  var base = baseOf(model);
  var topRaw = Math.max(Number(opts.top) || 0, Number(model.top) || 0, topOf(model));
  var yLo = lowOf(model);
  var step = niceStep((topRaw - Math.min(0, yLo)) / 4);
  var top = Math.ceil(topRaw / step - 1e-9) * step;
  var yMin = yLo < 0 ? Math.floor(yLo / step) * step : 0;
  var dec = decimalsOf(step);
  var ticks = [];
  for (var tv = yMin; tv <= top + step * 1e-6; tv += step) ticks.push(Math.round(tv / step) * step);
  /* the left margin never changes while the top grows, so a dot never moves sideways (room for "1,000.5") */
  var maxTick = 5;
  ticks.forEach(function (t) { maxTick = Math.max(maxTick, fx(t, dec).length); });
  var L = Math.round(14 + maxTick * 7.2), R = 12, TOP = 30;
  var plotH = W < 460 ? 190 : 230;
  var H = TOP + plotH + 70;
  var x0 = L, x1 = W - R, slotW = (x1 - x0) / slots;
  function X(s) { return x0 + (s + 0.5) * slotW; }
  function Y(v) { return TOP + plotH * (1 - (v - yMin) / (top - yMin)); }
  var y0 = Y(0);
  var dotR = Math.max(2, Math.min(6, slotW * 0.38));
  var s = "";
  s += T(4, 18, axis.label, "mc-axl", 14);
  ticks.forEach(function (t) {
    var y = Y(t);
    s += "<line x1=\"" + x0 + "\" x2=\"" + x1 + "\" y1=\"" + y.toFixed(1) + "\" y2=\"" + y.toFixed(1) + "\" class=\"mc-grid\"/>" +
      T(x0 - 6, y + 4, fx(t, dec), "mc-tick", 12, "end");
  });
  /* light solid lines between rounds, "Round 3" when it fits, else the number on every k-th round */
  var roundW = 4 * slotW, full = roundW >= 64, stride = full ? 1 : Math.max(1, Math.ceil(26 / roundW));
  for (var r = 0; r < asked; r++) {
    var rx = x0 + 4 * r * slotW;
    if (r > 0 && rx < x1 - 1) s += "<line x1=\"" + rx.toFixed(1) + "\" x2=\"" + rx.toFixed(1) + "\" y1=\"" + TOP + "\" y2=\"" + (TOP + plotH + 22) + "\" class=\"mc-round\"/>";
    if (r % stride === 0 && rx < x1) {
      var cx = Math.min(x1 - 4, rx + roundW / 2);
      s += T(cx, TOP + plotH + 38, (full ? "Round " : "") + (r + 1), "mc-tick", 12, "middle");
    }
  }
  s += "<line x1=\"" + x0 + "\" x2=\"" + x1 + "\" y1=\"" + y0.toFixed(1) + "\" y2=\"" + y0.toFixed(1) + "\" class=\"mc-zero\"/>";
  s += T(x0 + 6, y0 - 8, "Your way today", "mc-zl", 14);
  /* best so far: a blue step line */
  var bySlot = {}, maxSlot = -1;
  pts.forEach(function (p) { bySlot[p.slot] = p; if (p.slot > maxSlot) maxSlot = p.slot; });
  var firstOpen = -1;
  for (var q = 0; q <= maxSlot; q++) { if (bySlot[q] && !DECIDED[bySlot[q].state]) { firstOpen = q; break; } }
  var running = model.run === "running" || !model.run;
  var endX = !running ? x1 : x0 + (firstOpen >= 0 ? firstOpen : maxSlot + 1) * slotW;
  var bestV = 0, path = "", levels = [{ x: x0, y: y0 }], ordered = pts.filter(function (p) { return p.state === "passed"; }).sort(function (a, b) { return a.slot - b.slot; });
  ordered.forEach(function (p) {
    var v = Number(p.value);
    var sx = x0 + p.slot * slotW;
    if (v > bestV && sx <= endX + 0.01) { path += (path ? "" : "M" + x0 + "," + y0.toFixed(1)) + " H" + sx.toFixed(1) + " V" + Y(v).toFixed(1); bestV = v; levels.push({ x: sx, y: Y(v) }); }
  });
  var yB = null;
  if (path && bestV > 0) { path += " H" + Math.max(endX, x0).toFixed(1); yB = Y(bestV); }
  /* where the blue line runs between two x positions: its highest and lowest y (the steps connect the levels) */
  function hull(xa, xb) {
    if (yB === null || xa > endX) return null;
    var lo = 1e9, hi = -1e9, cur = levels[0].y;
    levels.forEach(function (lv) { if (lv.x <= xa) cur = lv.y; });
    lo = hi = cur;
    levels.forEach(function (lv) { if (lv.x > xa && lv.x <= Math.min(xb, endX)) { lo = Math.min(lo, lv.y); hi = Math.max(hi, lv.y); } });
    return [lo, hi];
  }
  function clash(a, b) { return a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1; }
  /* the aim: one dashed line; the best-so-far words go on the blue line's right end, the aim words where nothing is */
  var yA = base ? Y(base.value * MS.aim / 100) : null;
  var avoid = [{ x0: x0 + 6, x1: x0 + 116, y0: y0 - 24, y1: y0 - 6 }];
  if (yB !== null) {
    var wB = 82, lx = Math.min(x1 - 4, endX - 4), anchor = "end";
    if (lx - wB < x0) { lx = x0 + 4; anchor = "start"; }
    var ly = yB - 7;
    if (ly - 13 < TOP || (yA !== null && yA >= ly - 15 && yA <= ly + 4)) ly = yB + 17;
    var bx0 = anchor === "end" ? lx - wB : lx;
    avoid.push({ x0: bx0, x1: bx0 + wB, y0: ly - 13, y1: ly + 4 });
    s += "<path d=\"" + path + "\" class=\"mc-best\"/>";
    s += T(lx, ly, "best so far", "mc-bestl", 14, anchor);
  }
  if (yA !== null) {
    s += "<line x1=\"" + x0 + "\" x2=\"" + x1 + "\" y1=\"" + yA.toFixed(1) + "\" y2=\"" + yA.toFixed(1) + "\" class=\"mc-aim-line\" stroke-dasharray=\"7 5\"/>";
    var aimTxt = "Aim: " + MS.aim + "% better than your way", wA = aimTxt.length * 7.4;
    var cands = [[x0 + 6, yA - 7], [x0 + 6, yA + 17], [x1 - 6 - wA, yA - 7], [x1 - 6 - wA, yA + 17]], pick = null;
    cands.forEach(function (c) {
      if (pick) return;
      var box = { x0: c[0], x1: c[0] + wA, y0: c[1] - 13, y1: c[1] + 4 }, hl = hull(box.x0, box.x1);
      if (box.y0 < TOP - 14 || box.y1 > TOP + plotH + 2) return;
      if (hl && hl[0] <= box.y1 + 2 && hl[1] >= box.y0 - 2) return;
      for (var k = 0; k < avoid.length; k++) if (clash(box, avoid[k])) return;
      pick = c;
    });
    if (!pick) pick = cands[1];
    s += T(pick[0], pick[1], aimTxt, "mc-aiml", 14);
  }
  /* marks */
  var cross = Math.max(2, Math.min(4.5, slotW * 0.25)), sy = TOP + plotH + 11;
  var chosenId = model.chosen || null;
  pts.forEach(function (p) {
    var cxp = X(p.slot), st = p.state, id = esc(p.id);
    if (st === "passed" && isFinite(Number(p.value))) {
      var ch = chosenId && chosenId === p.id;
      s += "<circle cx=\"" + cxp.toFixed(1) + "\" cy=\"" + Y(Number(p.value)).toFixed(1) + "\" r=\"" + (ch ? dotR + 2.5 : dotR).toFixed(1) +
        "\" class=\"mc-dot" + (ch ? " mc-dot-chosen" : "") + "\" data-id=\"" + id + "\" data-state=\"passed\"/>";
    } else if (st === "testing" || st === "waiting") {
      s += "<circle cx=\"" + cxp.toFixed(1) + "\" cy=\"" + y0.toFixed(1) + "\" r=\"" + Math.max(2, dotR * 0.85).toFixed(1) +
        "\" class=\"mc-ring\" data-id=\"" + id + "\" data-state=\"" + st + "\"/>";
    } else if (st === "trial") {
      s += "<circle cx=\"" + cxp.toFixed(1) + "\" cy=\"" + y0.toFixed(1) + "\" r=\"" + Math.max(1.5, dotR * 0.5).toFixed(1) +
        "\" class=\"mc-ring mc-ring-s\" data-id=\"" + id + "\" data-state=\"trial\"/>";
    } else if (MARK_NONE[st]) {
      s += "<path d=\"M" + (cxp - cross).toFixed(1) + "," + (sy - cross).toFixed(1) + " L" + (cxp + cross).toFixed(1) + "," + (sy + cross).toFixed(1) +
        " M" + (cxp + cross).toFixed(1) + "," + (sy - cross).toFixed(1) + " L" + (cxp - cross).toFixed(1) + "," + (sy + cross).toFixed(1) +
        "\" class=\"mc-x\" data-id=\"" + id + "\" data-state=\"" + st + "\"/>";
    }
  });
  if (model.run === "stopped" && Number(model.rounds_run) < asked) {
    var sx2 = x0 + 4 * Number(model.rounds_run) * slotW;
    s += "<line x1=\"" + sx2.toFixed(1) + "\" x2=\"" + sx2.toFixed(1) + "\" y1=\"" + TOP + "\" y2=\"" + (TOP + plotH + 22) + "\" class=\"mc-round\"/>";
    s += T(Math.min(sx2 + 6, x1 - 150), y0 - 28, "stopped after round " + Number(model.rounds_run), "mc-stopl", 14);
  }
  s += T(x0 + (x1 - x0) / 2, H - 6, W >= 440 ? "Ideas in the order Meta Muse proposed them (× = did not pass)" : "Ideas by round (× = did not pass)", "mc-axl", 14, "middle");
  var nIdeas = pts.length, nPass = ordered.length, best = bestOf(model);
  var label = axis.label + " by each idea: " + nIdeas + (nIdeas === 1 ? " idea, " : " ideas, ") + nPass + " passed the " + daysTest(model) + " test days" +
    (best ? "; best so far " + valueText(model, best.value) : "");
  return "<svg class=\"mc-chart" + (opts.cls ? " " + esc(opts.cls) : "") + "\" viewBox=\"0 0 " + W + " " + H + "\" role=\"img\" aria-label=\"" + esc(label) + "\">" + s + "</svg>";
}

/* ---------------- one block for every chart ---------------- */
function pillsHtml() {
  var h = "<div class=\"mc-aim\" role=\"radiogroup\" aria-label=\"Aim\"><span class=\"mc-aim-l\" aria-hidden=\"true\">Aim:</span>";
  AIMS.forEach(function (n) {
    var on = n === MS.aim;
    h += "<button type=\"button\" class=\"mc-pill" + (on ? " mc-on" : "") + "\" role=\"radio\" aria-checked=\"" + (on ? "true" : "false") + "\" data-aim=\"" + n + "\">" + n + "%</button>";
  });
  return h + "</div>";
}
function safeChart(model, o) { try { return chartSvg(model, o); } catch (e) { return ""; } }
function widthOf(el, cap) {
  var w = 0;
  try {
    if (el && el.clientWidth > 0) {
      w = el.clientWidth;
      var cs = global.getComputedStyle ? global.getComputedStyle(el) : null;
      if (cs) w -= (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
    }
  } catch (e) { w = 0; }
  if (!(w > 0)) return 440;
  return Math.max(300, Math.min(cap || 440, Math.round(w)));
}
function blockHtml(model, opts) {
  opts = opts || {};
  var base = baseOf(model);
  var h = "<div class=\"mc-block\">";
  if (base) h += pillsHtml();
  h += "<div class=\"mc-plot\">" + safeChart(model, { width: opts.width, top: opts.top, cls: opts.cls }) + "</div>";
  h += "<p class=\"mc-key\">" + esc(keyLine(model)) + "</p>";
  if (base && base.label) h += "<p class=\"mc-base\">" + esc(base.label) + "</p>";
  if (opts.words !== false) h += "<p class=\"mc-words\">" + esc(aimSentence(model)) + "</p>";
  if (model && model.chosen_note) h += "<p class=\"mc-note\">" + esc(model.chosen_note) + "</p>";
  if (opts.replay && !reduced() && model && (model.points || []).length) {
    h += "<div class=\"mc-replay\"><button type=\"button\" class=\"mc-replay-btn\">Replay how it was found</button></div>";
  }
  return h + "</div>";
}
function blockOf(el) {
  if (!el) return null;
  try { if (el.classList && el.classList.contains("mc-block")) return el; } catch (e) { /* ignore */ }
  return el.querySelector ? el.querySelector(".mc-block") : null;
}
/* redraw the plot (and the sentence) of a wired block in place */
function paintBlock(blk, model, o) {
  var st = blk && blk.__mc;
  if (!st) return;
  o = o || {};
  if (o.top !== undefined) st.top = o.top;
  var plot = blk.querySelector(".mc-plot");
  if (plot) plot.innerHTML = safeChart(model, { width: st.width, top: st.top, cls: st.opts.cls });
  var key = blk.querySelector(".mc-key");
  if (key) key.textContent = keyLine(model);
  var words = blk.querySelector(".mc-words");
  if (words) words.textContent = aimSentence(model);
  st.shown = model;
}
function wireBlock(el, model, opts) {
  var blk = blockOf(el);
  if (!blk) return null;
  opts = opts || {};
  var plot = blk.querySelector(".mc-plot");
  var st = { model: model, opts: opts, width: Math.round(Number(opts.width)) || 440, top: opts.top, shown: model, timer: null };
  blk.__mc = st;
  var pills = blk.querySelectorAll ? blk.querySelectorAll(".mc-pill") : [];
  Array.prototype.forEach.call(pills || [], function (p) {
    p.addEventListener("click", function () {
      setAim(p.getAttribute("data-aim"));
      Array.prototype.forEach.call(pills, function (q) {
        var on = Number(q.getAttribute("data-aim")) === MS.aim;
        q.setAttribute("aria-checked", on ? "true" : "false");
        try { q.classList.toggle("mc-on", on); } catch (e) { /* ignore */ }
      });
      paintBlock(blk, st.shown, {});
    });
  });
  var real = plot && Number(plot.clientWidth);
  if (real > 0 && Math.abs(real - st.width) > 1) {
    st.width = Math.round(real);
    paintBlock(blk, model, {});
  }
  var btn = blk.querySelector(".mc-replay-btn");
  if (btn) btn.addEventListener("click", function () {
    if (st.timer || btn.disabled) return;
    var frames = replayFrames(st.model);
    var topKeep = frames[0].top;
    var i = 0, gap = Math.max(80, Math.round(15000 / Math.max(1, frames.length - 1)));
    btn.disabled = true;
    btn.textContent = "Replaying…";
    function done() {
      st.timer = null;
      btn.disabled = false;
      btn.textContent = "Replay how it was found";
      if (blk.isConnected !== false) paintBlock(blk, st.model, { top: topKeep });
    }
    function tick() {
      if (blk.isConnected === false) { st.timer = null; return; }
      paintBlock(blk, frames[i], { top: topKeep });
      i += 1;
      if (i >= frames.length) { done(); return; }
      st.timer = global.setTimeout(tick, gap);
    }
    st.timer = global.setTimeout(function () {}, 0);
    tick();
  });
  return blk;
}
function replayFrames(model) {
  var pts = ((model && model.points) || []).slice().sort(function (a, b) { return a.slot - b.slot; });
  var top = topOf(model);
  var frames = [];
  for (var i = 0; i <= pts.length; i++) {
    var f = {};
    Object.keys(model).forEach(function (k) { f[k] = model[k]; });
    f.points = pts.slice(0, i);
    f.top = top;
    if (i < pts.length) { f.run = "running"; f.chosen = null; f.chosen_note = null; f.best = null; f.rounds_run = Math.min(model.rounds_run || 0, Math.floor((i ? pts[i - 1].slot : 0) / 4) + 1); }
    frames.push(f);
  }
  return frames;
}

/* ---------------- models ---------------- */
function modelFromJob(partial) {
  var c = partial && partial.chart;
  return c && typeof c === "object" && Array.isArray(c.points) ? c : null;
}
function slotOf(id) {
  var m = /^r(\d+)i(\d+)$/.exec(String(id));
  return m ? (Number(m[1]) - 1) * 4 + Number(m[2]) - 1 : null;
}
function baseLabel(goal, v, cur) {
  if (goal === "everything") return "Your way today: " + fx(v, 1) + " picker-hours a week";
  if (goal === "walking") return "Your way today: " + fx(v, 2) + " km a day";
  if (goal === "labour") return "Your way today: " + fx(v, 2) + " h per 100 orders";
  if (goal === "turnaround") return "Your way today: 90% of orders ready within " + fx(v, 0) + " min";
  if (goal === "cost") return "Your way today: " + cur + fx(v, 2) + " an order";
  return "Your way today: " + (Math.abs(v - Math.round(v)) < 0.05 ? fx(Math.round(v), 0) : fx(v, 1)) + " people on shift";
}
function rowsOfIdea(b, id) {
  var out = null;
  try {
    ((b.improve && b.improve.rounds) || []).forEach(function (rnd) {
      ((rnd && rnd.ideas) || []).forEach(function (i) { if (i && i.id === id && i.verify && i.verify.rows && i.verify.rows.length) out = i.verify.rows; });
    });
  } catch (e) { /* ignore */ }
  return out;
}
function baseFromBundle(b, goal, cur) {
  var money = (b.config && b.config.money) || {};
  var dpw = Number(money.days_per_week) || 5;
  var rows = null;
  try {
    ((b.improve && b.improve.rounds) || []).forEach(function (rnd) {
      ((rnd && rnd.ideas) || []).forEach(function (i) { if (!rows && i && i.verify && i.verify.rows && i.verify.rows.length) rows = i.verify.rows; });
    });
  } catch (e) { rows = null; }
  var v = null, days = 20;
  if (rows) {
    days = rows.length;
    if (goal === "everything") {
      var mix = money.day_mix && Object.keys(money.day_mix).length ? money.day_mix : { march: 0.67, november: 0.08, off_sick: 0.05, monday_backlog: 0.2 };
      var by = {};
      rows.forEach(function (r) { var t = String(r.type || ""); (by[t] = by[t] || []).push(r.cur && r.cur.picker_hours); });
      var sum = 0;
      Object.keys(mix).forEach(function (t) { var m = med(by[t]); if (m !== null) sum += Number(mix[t]) * m; });
      v = sum * dpw;
    } else {
      v = med(rows.map(function (r) { return r.cur && r.cur[METRIC[goal]]; }));
    }
  } else if (b.goal_summary && b.goal_summary.before && isFinite(Number(b.goal_summary.before.median))) {
    v = Number(b.goal_summary.before.median) * (goal === "everything" ? dpw : 1);
    days = Number(b.goal_summary.days) || 20;
  }
  if (!(v > 0)) return null;
  return { value: v, unit: AXES[goal].unit, days: days, label: baseLabel(goal, v, cur) };
}
function modelFromStored(b) {
  var f = b.funnel || {}, ideas = f.ideas || [];
  var goal = (b.goal && AXES[b.goal.id]) ? b.goal.id : "everything";
  var cur = (b.config && b.config.money && b.config.money.currency) || "$";
  var nums = b.numbers || {};
  var topRound = 0;
  ideas.forEach(function (d) { topRound = Math.max(topRound, Number(d.round) || 0); });
  var asked = Math.max(Number(f.rounds_asked) || 0, Number(f.n_rounds) || 0, topRound, 3);
  var pts = [];
  ideas.forEach(function (d) {
    var slot = slotOf(d.id);
    if (slot === null) return;
    var p = { id: d.id, round: Number(d.round) || Math.floor(slot / 4) + 1, slot: slot, name: en(d.practice) || en(d.title) || String(d.id), why: null };
    if (d.verdict === "verified") {
      p.state = "passed";
      if (goal === "everything") {
        var n = d.hours_week ? nums[d.hours_week] : null;
        p.value = n && isFinite(Number(n.value)) ? Number(n.value) : 0;
        if (n && isFinite(Number(n.lo))) { p.lo = Number(n.lo); p.hi = Number(n.hi); }
      } else {
        var rows = rowsOfIdea(b, d.id) || [];
        var m = METRIC[goal];
        var c0 = med(rows.map(function (r) { return r.cur && r.cur[m]; })), n0 = med(rows.map(function (r) { return r["new"] && r["new"][m]; }));
        p.value = c0 !== null && n0 !== null ? c0 - n0 : 0;
      }
    } else if (d.verdict === "rejected") { p.state = "failed"; p.why = en(d.reason) || null; }
    else if (d.verdict === "screened_out") { var rs = en(d.reason); p.state = rs === "not tested" ? "not_tested" : "lost"; p.why = rs || null; }
    else { p.state = "refused"; p.why = en(d.reason) || null; }
    pts.push(p);
  });
  var best = null;
  pts.forEach(function (p) { if (p.state === "passed" && (!best || p.value > best.value)) best = { id: p.id, value: p.value, name: p.name }; });
  var stop = f.stop_note ? en(f.stop_note) : null;
  var ran = Math.max(Number(f.n_rounds) || 0, topRound) || asked;
  return { axis: { label: AXES[goal].label, unit: AXES[goal].unit, digits: AXES[goal].digits, suffix: AXES[goal].suffix, currency: cur },
    base: baseFromBundle(b, goal, cur), slots: 4 * asked, rounds_asked: asked, rounds_run: Math.min(asked, ran),
    days: { trial: Number(nums.train_days && nums.train_days.value) || 8, test: Number(nums.days_tested && nums.days_tested.value) || Number(f.days_tested) || 20 },
    points: pts, best: best, chosen: null, chosen_note: null, run: stop ? "stopped" : "done", stop: stop };
}
function modelFromBundle(b) {
  if (!b || !b.funnel || !(b.funnel.ideas || []).length) return null;
  var m;
  if (b.funnel.chart && Array.isArray(b.funnel.chart.points)) m = JSON.parse(JSON.stringify(b.funnel.chart));
  else m = modelFromStored(b);
  m.chosen = null;
  m.chosen_note = null;
  var rec = b.recommended || null;
  if (rec) {
    var one = null;
    m.points.forEach(function (p) { if (p.id === rec) one = p; });
    if (one) {
      m.chosen = rec;
      var best = bestOf(m), dg = axisOf(m).digits;
      if (best && one.state === "passed" && Number(fx(best.value, dg).replace(/,/g, "")) > Number(fx(one.value, dg).replace(/,/g, ""))) {
        var days = (m.days && m.days.trial) || (b.numbers && b.numbers.train_days && b.numbers.train_days.value) || 8;
        m.chosen_note = "Chosen by its " + days + " trial days; " + best.name + " saved a little more on the test days.";
      }
    } else if (((b.options) || []).some(function (o) { return o && o.id === rec && o.kind === "textbook"; })) {
      m.chosen_note = "The textbook way is the plan here, not one of these ideas.";
    }
  }
  return m;
}

/* ---------------- the model check: its plot and its card ---------------- */
var SW = { key: null, top: 0, width: 0 };
function clockMin(s) {
  var m = /^\s*(\d{1,2}):(\d{2})/.exec(String(s));
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}
function clockText(min) {
  var t = ((Math.round(min) % 1440) + 1440) % 1440, h = Math.floor(t / 60), mm = t % 60, h12 = h % 12 || 12;
  return h12 + (mm ? ":" + (mm < 10 ? "0" : "") + mm : "") + " " + (h < 12 ? "am" : "pm");
}
function secText(x) { return String(Math.round(Number(x) * 10) / 10); }
function pointY(build, p) {
  var o = build && build.owner;
  if (o && o.kind === "finish") return clockMin(p.finish);
  var n = Number(p.orders_out);
  return isFinite(n) ? n : null;
}
function speedTopOf(build) {
  var o = build && build.owner, hi = 0;
  if (o && isFinite(Number(o.value))) hi = Number(o.value);
  ((build && build.points) || []).forEach(function (p) { var y = pointY(build, p); if (y !== null && y > hi) hi = y; });
  return hi > 0 ? hi * 1.12 : 10;
}
function speedChartSvg(build, opts) {
  opts = opts || {};
  build = build || {};
  var W = Math.round(Math.max(300, Math.min(720, Number(opts.width) || 440)));
  var grid = (build.grid && build.grid.length ? build.grid : [4, 6, 8, 10, 12, 15, 18, 22, 27, 33, 40, 50, 60]).map(Number);
  var o = build.owner || null, fin = !!(o && o.kind === "finish");
  var pts = build.points || [];
  var topRaw = Math.max(Number(opts.top) || 0, speedTopOf(build));
  var yMin = 0, top;
  if (fin) {
    yMin = Math.max(0, Math.floor((Number(o.value) - 360) / 60) * 60);
    top = Math.ceil((topRaw + 30) / 60) * 60;
    if (top <= yMin) top = yMin + 120;
  } else {
    var st = niceStep(topRaw / 4);
    top = Math.ceil(topRaw / st - 1e-9) * st;
  }
  var step = fin ? 60 : niceStep(top / 4), ticks = [];
  for (var t = yMin; t <= top + 1e-6; t += step) ticks.push(t);
  var dec = decimalsOf(step);
  var maxTick = fin ? 8 : 5;
  ticks.forEach(function (tv) { maxTick = Math.max(maxTick, (fin ? clockText(tv) : fx(tv, dec)).length); });
  var L = Math.round(14 + maxTick * 7.2), R = 12, TOP = 30, plotH = W < 460 ? 190 : 230, H = TOP + plotH + 62;
  var x0 = L, x1 = W - R, colW = (x1 - x0) / grid.length;
  function X(i) { return x0 + (i + 0.5) * colW; }
  function Y(v) { return TOP + plotH * (1 - (Math.max(yMin, Math.min(top, v)) - yMin) / (top - yMin)); }
  var s = T(4, 18, fin ? "Time the simulated day gets out" : "Orders out in the simulated day", "mc-axl", 14);
  ticks.forEach(function (tv) {
    var y = Y(tv);
    s += "<line x1=\"" + x0 + "\" x2=\"" + x1 + "\" y1=\"" + y.toFixed(1) + "\" y2=\"" + y.toFixed(1) + "\" class=\"mc-grid\"/>" +
      T(x0 - 6, y + 4, fin ? clockText(tv) : fx(tv, dec), "mc-tick", 12, "end");
  });
  var every = colW >= 22 ? 1 : 2;
  grid.forEach(function (g, i) { if (i % every === 0) s += T(X(i), TOP + plotH + 18, secText(g), "mc-tick", 12, "middle"); });
  if (o && isFinite(Number(o.value))) {
    var yo = Y(Number(o.value));
    s += "<line x1=\"" + x0 + "\" x2=\"" + x1 + "\" y1=\"" + yo.toFixed(1) + "\" y2=\"" + yo.toFixed(1) + "\" class=\"mc-aim-line\" stroke-dasharray=\"7 5\"/>";
    s += T(x0 + 6, yo - 7 < TOP + 12 ? yo + 17 : yo - 7, "You said " + (o.said || secText(o.value)), "mc-aiml", 14);
  }
  var n = 0;
  pts.forEach(function (p) {
    var gi = -1, bd = 1e9;
    grid.forEach(function (g, i) { var d = Math.abs(g - Number(p.shelf_s)); if (d < bd) { bd = d; gi = i; } });
    var y = pointY(build, p);
    if (gi < 0 || y === null) return;
    n += 1;
    s += "<circle cx=\"" + X(gi).toFixed(1) + "\" cy=\"" + Y(y).toFixed(1) + "\" r=\"5\" class=\"mc-sdot\" data-shelf=\"" + esc(secText(p.shelf_s)) + "\"/>";
  });
  s += T(x0 + (x1 - x0) / 2, H - 6, "Seconds a line", "mc-axl", 14, "middle");
  var label = (fin ? "Time the simulated day gets out" : "Orders out in the simulated day") + " at each picking speed: " + n + " of " + grid.length + " speeds have run";
  return "<svg class=\"mc-chart mc-speed" + (opts.cls ? " " + esc(opts.cls) : "") + "\" viewBox=\"0 0 " + W + " " + H + "\" role=\"img\" aria-label=\"" + esc(label) + "\">" + s + "</svg>";
}
function plural1(n, one, many) { return fx(n, 0) + " " + (Number(n) === 1 ? one : many); }
function closestText(build) {
  var o = build && build.owner, pts = (build && build.points) || [];
  if (!o || !pts.length) return "";
  var fin = o.kind === "finish", best = null, bd = 1e12;
  pts.forEach(function (p) {
    var y = pointY(build, p);
    if (y === null) return;
    var d = Math.abs(y - Number(o.value));
    if (d < bd) { bd = d; best = p; }
  });
  if (!best) return "";
  var at = " at " + secText(best.shelf_s) + " s a line. You said " + (o.said || "") + ".";
  if (fin) return "Closest so far: a finish " + "about " + clockText(clockMin(best.finish)) + at;
  return "Closest so far: " + plural1(best.orders_out, "order", "orders") + " a day" + at;
}
function stepsOf(info) {
  var part = (info && info.partial) || {}, b = part.build || null;
  var stage = String((info && info.stage) || "");
  var step = b ? b.step : (stage === "views" ? "views" : (stage === "show day" || stage === "calibrated") ? "day" : "check");
  var numbers = b ? !!b.numbers : null, watch = b ? !!b.stopwatch : false;
  return { b: b, step: step, numbers: numbers, watch: watch };
}
function verdictOf(check) {
  var text = String((check && check.text) || ""), level = String((check && check.level) || "");
  if (/^Checked against your stopwatch/.test(text)) return { line: "Checked against your stopwatch time.", more: "" };
  if (level === "checked") return { line: "Checked against your numbers.", more: "" };
  if (level === "partly_checked") return { line: "Partly checked against your numbers.", more: "" };
  if (level === "failed") {
    return { line: "We could not match your numbers exactly, so your day will show the closest result.", more: "" };
  }
  return { line: "Not checked yet: you can add a number when your day is ready.", more: "" };
}
function stepsHtml(info) {
  var z = stepsOf(info), b = z.b, order = { check: 0, day: 1, views: 2 }, at = order[z.step] === undefined ? 0 : order[z.step];
  function li(i, title, sub, more) {
    var st = i < at ? "done" : i === at ? "now" : "next";
    return "<li class=\"mc-step mc-step-" + st + "\"" + (st === "now" ? " aria-current=\"step\"" : "") + "><span class=\"mc-step-mark\" aria-hidden=\"true\">" +
      (st === "done" ? "✓" : st === "now" ? "●" : String(i + 1)) + "</span><span class=\"mc-step-body\"><strong>" + esc(title) + "</strong>" +
      (sub ? "<span class=\"mc-step-sub\">" + esc(sub) + "</span>" : "") + (more ? "<span class=\"mc-step-more muted\">" + esc(more) + "</span>" : "") +
      "</span></li>";
  }
  var sub1 = "", more1 = "";
  if (b && b.check && at >= 1) { var v = verdictOf(b.check); sub1 = v.line; more1 = v.more; }
  else if (b && b.numbers) {
    sub1 = b.speeds + " picking speeds on " + b.days + " check days" + (z.step === "check" ? " · speed " + Math.min(b.speed, b.speeds) + " of " + b.speeds : "");
  } else if (b && b.stopwatch) sub1 = "Your stopwatch time sets the picking speed, so no speeds are tried.";
  else if (b) sub1 = "No numbers to check yet, so one usual picking speed is used.";
  var sub2 = b && b.show_days ? b.show_days + " test days of your kind of day; the middle one is shown." : "";
  return li(0, "Check the model against your numbers", sub1, more1) + li(1, "Pick a typical day", sub2, "") +
    li(2, "Draw the pictures", "your day's views, with a few more days of the same kind.", "");
}
function stageText(info) {
  var z = stepsOf(info), b = z.b;
  if (z.step === "day") return "Picking a typical day.";
  if (z.step === "views") return "Drawing the pictures of your day.";
  if (!b) return String((info && info.note) || "Starting.");
  var past = b.speed > b.speeds;
  if (b.numbers && !past) return "Checking the model: speed " + b.speed + " of " + b.speeds + ".";
  if (b.stopwatch) return "Checking the model: one run at your picking speed.";
  if (b.numbers) return "Checking the model: settling on a speed.";
  return "Checking the model: one run at a usual picking speed.";
}
function timeText(info) {
  var secs = info && typeof info.started === "number" ? Math.max(0, Math.round(((typeof info.now === "number" ? info.now : Date.now()) - info.started) / 1000)) : 0;
  var t = secs < 60 ? secs + " s so far." : Math.floor(secs / 60) + " min " + (secs % 60) + " s so far.";
  var z = stepsOf(info);
  if (z.b && z.b.numbers && z.step === "check") t += " Checking your numbers is the longest part.";
  return t;
}
function liveHtml(info) {
  var z = stepsOf(info), b = z.b;
  if (!b || !b.numbers) return "";
  var key = info && info.started;
  if (SW.key !== key) { SW.key = key; SW.top = 0; }
  SW.top = Math.max(SW.top, speedTopOf(b));
  var words = b.check && b.check.closest && b.check.closest.text ? String(b.check.closest.text) : closestText(b);
  var plot = "";
  try { plot = speedChartSvg(b, { width: SW.width || Number(info && info.width) || 440, top: SW.top }); } catch (e) { plot = ""; }
  return "<div id=\"owner-wait-plot\">" + plot + "</div><p id=\"owner-wait-closest\">" + esc(words) + "</p>";
}
function buildCardHtml(info) {
  info = info || {};
  var pct = Math.round(Math.max(0, Math.min(1, Number(info.progress) || 0)) * 100);
  return "<div class=\"owner-card\" id=\"owner-waiting\"><h3>Simulating a day on your floor…</h3>" +
    "<ol id=\"owner-wait-steps\" class=\"mc-steps\">" + stepsHtml(info) + "</ol>" +
    "<p id=\"owner-wait-stage\" role=\"status\">" + esc(stageText(info)) + "</p>" +
    "<progress id=\"owner-wait-bar\" max=\"100\" value=\"" + pct + "\" aria-label=\"How far the simulation is\">" + pct + "%</progress>" +
    "<p id=\"owner-wait-time\" class=\"muted\">" + esc(timeText(info)) + "</p>" +
    "<div id=\"owner-wait-live\" aria-live=\"polite\">" + liveHtml(info) + "</div>" +
    "<div id=\"owner-wait-floor\">" + (info.floorSvg || (info.floorLoading ? "<p class=\"muted\">Drawing your floor.</p>" : "")) + "</div>" +
    (info.floorSummary ? "<p class=\"muted\">" + esc(info.floorSummary) + "</p>" : "") + "</div>";
}
var LAST = { steps: "", stage: "", live: "" };
function paintBuild(info) {
  var doc = global.document;
  try {
    var card = doc && doc.getElementById("owner-waiting");
    if (!card) return false;
    var steps = doc.getElementById("owner-wait-steps");
    var sh = stepsHtml(info);
    if (steps && sh !== LAST.steps) { steps.innerHTML = sh; LAST.steps = sh; }
    var st = doc.getElementById("owner-wait-stage");
    var stx = stageText(info);
    if (st && st.textContent !== stx) st.textContent = stx;
    var bar = doc.getElementById("owner-wait-bar");
    if (bar) bar.value = Math.round(Math.max(0, Math.min(1, Number(info.progress) || 0)) * 100);
    var tm = doc.getElementById("owner-wait-time");
    if (tm) tm.textContent = timeText(info);
    var live = doc.getElementById("owner-wait-live");
    if (live) {
      /* the plot is drawn at its box's real width, so its text keeps its true size */
      var box = doc.getElementById("owner-wait-plot"), w = box && Number(box.clientWidth);
      if (w > 0 && Math.abs(w - (SW.width || 440)) > 1) { SW.width = Math.round(Math.min(720, w)); LAST.live = ""; }
      var lh = liveHtml(info);
      if (lh !== LAST.live) { live.innerHTML = lh; LAST.live = lh; }
    }
    return true;
  } catch (e) { return false; }
}

global.OwnerLive = { chartSvg: chartSvg, topOf: topOf, aim: aim, setAim: setAim, aimSentence: aimSentence, keyLine: keyLine,
  valueText: valueText, blockHtml: blockHtml, wireBlock: wireBlock, paintBlock: paintBlock, widthOf: widthOf,
  modelFromJob: modelFromJob, modelFromBundle: modelFromBundle, replayFrames: replayFrames, speedChartSvg: speedChartSvg,
  buildCardHtml: buildCardHtml, paintBuild: paintBuild, closestText: closestText, speedTopOf: speedTopOf };
})(window);
