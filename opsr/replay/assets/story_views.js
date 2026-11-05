/* FloorLab v4 views: spaghetti, daybars, follow extras, floormap, flip.
 * OpsStory painters + controls. Classic IIFE, no deps, file:// safe.
 * Part 1: shared helpers, spaghetti, daybars. */
(function (global) {
"use strict";
var OpsStory = global.OpsStory;
if (!OpsStory) return;
var PAL = OpsStory.PAL;
var FloorViews = {};
global.FloorViews = FloorViews;

function wayCol(way) {
  return way === "new" ? PAL.strong : PAL.yours;
}
function fmtInt(n) { return OpsStory.fmtInt(n); }
/* One decimal, plain math. */
function dec1(v) {
  var r = Math.round(Number(v) * 10) / 10;
  var neg = r < 0;
  var a = Math.abs(r);
  var w = Math.floor(a);
  var d = Math.round((a - w) * 10);
  if (d === 10) { w += 1; d = 0; }
  return (neg ? "\u2212" : "") + w + "." + d;
}
function modelOf(F) { return F.model || (F.ctl && F.ctl._model) || null; }
function numText(model, key) {
  try { return String(model.numbers[key].text); } catch (e) { return ""; }
}
function dimFloor(ctx, F) {
  var R = F.S.frame.interiorRect;
  ctx.save();
  ctx.fillStyle = OpsStory.pa(0.65);
  ctx.fillRect(R.x, R.y, R.w, R.h);
  ctx.restore();
}
/* ---- Spaghetti: focus path over heat ---- */
function segEnd(segs, i, end) {
  var s = segs[i];
  if (!s) return null;
  return end ? [s[3], s[4]] : [s[1], s[2]];
}
function drawSpaghetti(ctx, F) {
  var model = modelOf(F);
  if (!model) return;
  var way = F.way || "cur";
  var data = (model.ways || {})[way] || model.ways.cur;
  if (!data) return;
  var segs = (model.floor || {}).segments || [];
  var heat = data.heat_m || [];
  var fsegs = data.focus_seg_m || [];
  var sc = model.scale || {};
  var heatMax = sc.heat_max_m || 1;
  var fMax = sc.focus_seg_max_m || 1;
  if (heatMax <= 0) heatMax = 1;
  if (fMax <= 0) fMax = 1;
  ctx.save();
  var i;
  for (i = 0; i < segs.length && i < heat.length; i++) {
    var m = heat[i];
    if (!(m > 0)) continue;
    var a = 0.06 + 0.54 * (m / heatMax);
    if (a > 0.6) a = 0.6;
    var p0 = F.S.toScreen(segs[i][1], segs[i][2]);
    var p1 = F.S.toScreen(segs[i][3], segs[i][4]);
    ctx.strokeStyle = PAL.heat;
    ctx.globalAlpha = a;
    ctx.lineWidth = 4;
    ctx.beginPath(); ctx.moveTo(p0[0], p0[1]); ctx.lineTo(p1[0], p1[1]); ctx.stroke();
  }
  ctx.globalAlpha = 1;
  var widths = [];
  var lastPt = null;
  for (i = 0; i < fsegs.length; i++) {
    var si = fsegs[i][0], mm = fsegs[i][1];
    if (si < 0 || si >= segs.length) continue;
    var w = 1 + 7 * (mm / fMax);
    widths.push({ seg: si, m: mm, w: w });
    var q0 = F.S.toScreen(segs[si][1], segs[si][2]);
    var q1 = F.S.toScreen(segs[si][3], segs[si][4]);
    ctx.strokeStyle = wayCol(way);
    ctx.globalAlpha = 0.85;
    ctx.lineWidth = w;
    ctx.beginPath(); ctx.moveTo(q0[0], q0[1]); ctx.lineTo(q1[0], q1[1]); ctx.stroke();
    lastPt = q1;
  }
  ctx.globalAlpha = 1;
  ctx.restore();
  var nm = (data.workers || []).length ? "" : "";
  void nm;
  var focusName = "";
  try { focusName = model.focus.name || ""; } catch (e) {}
  var kmKey = way === "new" ? "spaghetti.km_new" : "spaghetti.km_cur";
  var trKey = way === "new" ? "spaghetti.trips_new" : "spaghetti.trips_cur";
  var kmT = numText(model, kmKey);
  var trT = numText(model, trKey);
  var ex = lastPt ? lastPt[0] + 8 : 60;
  var ey = lastPt ? lastPt[1] - 10 : 60;
  if (ex > 760) ex = 760;
  if (ey < 8) ey = 8;
  OpsStory.text(F, ctx, focusName + " " + kmT + " km", ex, ey, "evidence");
  OpsStory.text(F, ctx, trT + " trips", ex, ey + 28, "tag");
  var rg = "";
  try { rg = String(model.numbers[kmKey].range_text || ""); } catch (e2) {}
  if (rg && rg !== "one day only") OpsStory.text(F, ctx, rg.slice(0, 42), ex, ey + 48, "tag");
  F._rvSpag = { widths: widths, km: kmT, trips: trT };
}
/* ---- Where the day goes: paired bars ---- */
var BAR_ORDER = ["pick", "search", "walk", "setup", "wait", "idle", "other"];
function barOf(worker) {
  var b = (worker && worker.bar) || {};
  function v(k) { return Number(b[k] || 0); }
  return { pick: v("pick"), search: v("search"), walk: v("walk"),
    setup: v("setup"), wait: v("wait"), idle: v("idle"),
    other: v("break") + v("pack") };
}
function drawDaybars(ctx, F) {
  var model = modelOf(F);
  if (!model) return;
  dimFloor(ctx, F);
  var cur = model.ways.cur, nw = model.ways.new;
  if (!cur) return;
  var cw = cur.workers || [];
  var nwW = (nw && nw.workers) || [];
  var pairs = [];
  var i;
  for (i = 0; i < cw.length; i++) {
    if ((cw[i].trips || 0) > 0) pairs.push(i);
  }
  if (!pairs.length) {
    for (i = 0; i < cw.length; i++) pairs.push(i);
  }
  var focusW = 0;
  try { focusW = model.focus.worker || 0; } catch (e) {}
  var showAvg = false;
  if (pairs.length > 12) {
    /* focus pair plus a crew-average pair */
    showAvg = true;
    pairs = [focusW];
  }
  var R = F.S.frame.interiorRect;
  var x0 = R.x + 150, x1 = R.x + R.w - 160;
  var shift = Number(model.shift_end || 510);
  if (!(shift > 0)) shift = 510;
  function X(min) { return x0 + (Math.max(0, Math.min(shift, min)) / shift) * (x1 - x0); }
  var y = R.y + 66;
  var rh = showAvg ? 60 : Math.max(18, Math.min(34, 380 / Math.max(1, pairs.length * 2)));
  var gap = 6;
  F._rvBars = { pairs: [], x0: x0 };
  function drawPair(name, cb, nb, isFocus, avg) {
    if (y + rh * 2 + gap > R.y + R.h - 40) return;
    OpsStory.text(F, ctx, String(name).slice(0, 12), R.x + 8, y + rh - 8, "tag");
    var xx = x0;
    var rec = { name: name, pickX0cur: xx, pickX0new: xx, sumCur: 0, sumNew: 0 };
    var light = OpsStory.getTheme() === "light";
    var shades = light ? { cur: "#a9a4bf", nw: "#cdc8df" } : { cur: "#5b6675", nw: "#8a94a3" };
    var rows = [{ b: cb, col: shades.cur, yy: y, key: "cur" },
      { b: nb, col: shades.nw, yy: y + rh + 2, key: "new" }];
    for (var rI = 0; rI < rows.length; rI++) {
      (function (row) {
        var bx = x0;
        var tot = 0;
        for (var sI = 0; sI < BAR_ORDER.length; sI++) tot += row.b[BAR_ORDER[sI]] || 0;
        rec[row.key === "cur" ? "sumCur" : "sumNew"] = Math.round(tot * 10) / 10;
        for (var sJ = 0; sJ < BAR_ORDER.length; sJ++) {
          var st = BAR_ORDER[sJ];
          var min = row.b[st] || 0;
          var wpx = (min / shift) * (x1 - x0);
          if (wpx > 0.5) {
            ctx.save();
            ctx.fillStyle = row.col;
            /* light theme: the followed row is a stronger tint, never the ink or the blue, so the hours printed on it read */
            if (F.way === "cur" && row.key === "cur") ctx.fillStyle = light ? "#8f89b4" : PAL.yours;
            if (F.way === "new" && row.key === "new") ctx.fillStyle = light ? "#8fb0f0" : PAL.strong;
            ctx.fillRect(bx, row.yy, wpx, rh - 4);
            ctx.restore();
            if ((st === "walk" || st === "pick") && wpx >= 40) {
              var htxt = dec1(min / 60) + " h";
              OpsStory.text(F, ctx, (st === "walk" ? "walking " : "picking ") + htxt,
                bx + 3, row.yy + 2, "tag");
            }
          }
          bx += wpx;
        }
        /* overtime stub */
        var wrow = row.key === "cur" ? cb : nb;
        void wrow;
      })(rows[rI]);
    }
    /* big walk delta on the new walk segment of the focus pair */
    if (isFocus && !avg) {
      var dWalk = (cb.walk || 0) - (nb.walk || 0);
      if (dWalk > 0) {
        var wx = x0 + ((cb.pick || 0) + (cb.search || 0)) / shift * (x1 - x0);
        var wy2 = y + rh + 2;
        OpsStory.text(F, ctx, "\u2212" + dec1(dWalk / 60) + " h", wx + 4, wy2 + 2, "evidence");
      }
      var dIdle = (nb.idle || 0) - (cb.idle || 0);
      if (dIdle >= 15) {
        var ix = x0 + ((nb.pick || 0) + (nb.search || 0) + (nb.walk || 0) + (nb.setup || 0) + (nb.wait || 0)) / shift * (x1 - x0);
        OpsStory.text(F, ctx, "free: " + dec1(dIdle / 60) + " h", ix + 4, y + rh + 4, "tag");
      }
    }
    /* overtime stubs */
    var ot = [cb._ot || 0, nb._ot || 0];
    for (var oI = 0; oI < 2; oI++) {
      if (ot[oI] > 0) {
        var oy = oI === 0 ? y : y + rh + 2;
        ctx.save();
        ctx.strokeStyle = PAL.textDim;
        ctx.strokeRect(x1 + 4.5, oy + 0.5, 26, rh - 5);
        ctx.restore();
        OpsStory.text(F, ctx, "+" + fmtInt(ot[oI]) + " min overtime", x1 + 34, oy + 2, "tag");
      }
    }
    F._rvBars.pairs.push(rec);
    y += rh * 2 + gap + 8;
  }
  function withOt(wi, wayW) {
    var b = barOf(wayW[wi]);
    var otm = 0;
    try { otm = Number((wayW[wi] || {}).overtime_min || 0); } catch (e2) {}
    b._ot = otm;
    return b;
  }
  for (i = 0; i < pairs.length; i++) {
    var wi = pairs[i];
    var nm = "";
    try { nm = cw[wi].name; } catch (e3) {}
    var nbW = nwW[wi] || { bar: {}, overtime_min: 0 };
    drawPair(nm, withOt(wi, cw), withOt(wi, nwW.length ? nwW : cw.map(function () { return nbW; })), wi === focusW, false);
    void nbW;
  }
  if (showAvg) {
    /* crew-average pair */
    var acc = { c: null, n: null };
    function avgBar(list) {
      var o = { pick: 0, search: 0, walk: 0, setup: 0, wait: 0, idle: 0, other: 0, _ot: 0 };
      var n = Math.max(1, list.length);
      for (var aI = 0; aI < list.length; aI++) {
        var bb = barOf(list[aI]);
        for (var sK = 0; sK < BAR_ORDER.length; sK++) o[BAR_ORDER[sK]] += bb[BAR_ORDER[sK]];
        o._ot += Number(list[aI].overtime_min || 0);
      }
      for (var sL = 0; sL < BAR_ORDER.length; sL++) o[BAR_ORDER[sL]] /= n;
      o._ot /= n;
      return o;
    }
    drawPair("crew avg", avgBar(cw), avgBar(nwW.length ? nwW : cw), false, true);
    void acc;
  }
  var wcur = numText(model, "daybars.walk_h_cur");
  OpsStory.text(F, ctx, "walking " + wcur + " h per picker", R.x + 150, R.y + 8, "evidence");
  var wrg = "";
  try { wrg = String(model.numbers["daybars.walk_h_cur"].range_text || ""); } catch (e4) {}
  if (wrg && wrg !== "one day only") OpsStory.text(F, ctx, wrg.slice(0, 44), R.x + 150, R.y + 34, "tag");
}
FloorViews._drawSpaghetti = drawSpaghetti;
FloorViews._drawDaybars = drawDaybars;
FloorViews._dec1 = dec1;
/* ---- Follow one worker: state timeline + two paths ---- */
var STATE_COLS = ["#8a94a3", "#8a94a3", "#8a94a3", "#8a94a3",
  "#8a94a3", "#8a94a3", "#8a94a3", "#8a94a3"];
function drawFollow(ctx, F) {
  var model = (F.model || (F.ctl && F.ctl._model)) || null;
  if (!model) return;
  var R = F.S.frame.interiorRect;
  var tx0 = R.x + 12, tx1 = R.x + R.w - 12;
  var ty = R.y + R.h - 30;
  var way = F.way || "cur";
  var data = (model.ways || {})[way] || model.ways.cur;
  var states = (data && data.focus_states) || [];
  var end = Number(model.end_min || 570);
  if (!(end > 0)) end = 570;
  function X(min) { return tx0 + (Math.max(0, Math.min(end, min)) / end) * (tx1 - tx0); }
  /* Closing still (two_paths) hides this timeline: at the end it fills the
   * whole width and reads as a white band across the front aisle. */
  var hideLine = !!(F.effects && F.effects.two_paths !== undefined);
  if (!hideLine) {
  ctx.save();
  ctx.fillStyle = OpsStory.pa(0.85);
  ctx.fillRect(tx0 - 4, ty - 4, (tx1 - tx0) + 8, 26);
  ctx.restore();
  }
  var fill = 0, tot = 0;
  for (var i = 0; i < states.length; i++) {
    var a = states[i][0], b = states[i][1];
    tot += Math.max(0, b - a);
    if (a >= F.t) {
      ctx.save();
      ctx.strokeStyle = PAL.dim;
      ctx.strokeRect(X(a) + 0.5, ty + 0.5, Math.max(1, X(b) - X(a)), 17);
      ctx.restore();
      continue;
    }
    var bb = Math.min(b, F.t);
    fill += Math.max(0, bb - a);
    if (hideLine) continue;
    ctx.save();
    ctx.fillStyle = OpsStory.getTheme() === "light" ? (way === "new" ? "#8fb0f0" : "#8f89b4") : (way === "new" ? PAL.strong : PAL.yours);
    ctx.fillRect(X(a), ty, Math.max(1, X(bb) - X(a)), 18);
    ctx.restore();
    if (b > F.t) {
      ctx.save();
      ctx.strokeStyle = PAL.dim;
      ctx.strokeRect(X(F.t) + 0.5, ty + 0.5, Math.max(1, X(b) - X(F.t)), 17);
      ctx.restore();
    }
  }
  var frac = tot > 0 ? fill / tot : 0;
  F._rvFollow = { fill: Math.round(frac * 1000) / 1000, label: "" };
  var fl = ((model.views || {}).follow || {}).labels || [];
  if (fl.length) {
    OpsStory.text(F, ctx, String(fl[0].text), R.x + 12, R.y + 8, "evidence");
    F._rvFollow.label = String(fl[0].text);
  }
  /* closing still: one clear route line in its way colour + ruler +
   * the two distances at the ends of the line. */
  var p = F.effects && F.effects.two_paths;
  if (p === undefined) return;
  var fol = (model.views || {}).follow || {};
  var activeT = null;
  try {
    if ((F.way || "cur") === "new") {
      var ntt = ((F.ways.new || {}).tours || []);
      activeT = ntt[fol.tour_new] || null;
    } else {
      var ctt = ((F.ways.cur || {}).tours || []);
      activeT = ctt[fol.tour_cur] || null;
    }
  } catch (e) { activeT = null; }
  var mc = "", mn2 = "";
  try {
    mc = String(model.numbers["follow.order_m_cur"].text || "");
    mn2 = String(model.numbers["follow.order_m_new"].text || "");
  } catch (e2) {}
  var endPts = null;
  ctx.save();
  if (activeT && activeT.path && activeT.path.length) {
    ctx.strokeStyle = wayCol(F.way || "cur");
    ctx.lineWidth = 4;
    ctx.beginPath();
    for (var k = 0; k < activeT.path.length; k++) {
      var s0 = F.S.toScreen(activeT.path[k][1], activeT.path[k][2]);
      if (k === 0) ctx.moveTo(s0[0], s0[1]); else ctx.lineTo(s0[0], s0[1]);
    }
    ctx.stroke();
    endPts = [F.S.toScreen(activeT.path[0][1], activeT.path[0][2]),
      F.S.toScreen(activeT.path[activeT.path.length - 1][1],
        activeT.path[activeT.path.length - 1][2])];
  }
  /* 10-m ruler */
  var rx = R.x + R.w - 220, ry = R.y + R.h - 60;
  var rl = 10 * (F.S.k || 1);
  ctx.strokeStyle = PAL.text;
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(rx, ry); ctx.lineTo(rx + rl, ry); ctx.stroke();
  ctx.restore();
  OpsStory.text(F, ctx, "10 m", rx, ry - 24, "tag");
  if (endPts) {
    var ax = Math.max(4, Math.min(900, endPts[0][0] - 10));
    var ay = Math.max(4, Math.min(600, endPts[0][1] - 34));
    var bx2 = Math.max(4, Math.min(900, endPts[1][0] + 10));
    var by2 = Math.max(4, Math.min(600, endPts[1][1] - 34));
    OpsStory.text(F, ctx, mc + " m", ax, ay, "evidence");
    OpsStory.text(F, ctx, mn2 + " m", bx2, by2, "evidence");
  } else {
    OpsStory.text(F, ctx, mc + " m to " + mn2 + " m", R.x + 12, R.y + 36, "evidence");
  }
  F._rvFollow.twoPaths = true;
  F._rvFollow.twoLabel = mc + " m to " + mn2 + " m";
}
/* ---- Before/after floor map: shelves or ranges ---- */
function slotScreen(F, si) {
  var lay = ((F.P || {}).raw.layout || {});
  var sl = (lay.slots || [])[si];
  if (!sl) return null;
  var axl = (lay.aisle_x || [])[sl[1]];
  var ax = axl !== undefined ? axl : sl[3];
  return F.S.toScreen(ax, sl[4]);
}
function drawFloormap(ctx, F) {
  var model = (F.model || (F.ctl && F.ctl._model)) || null;
  if (!model) return;
  var state = F.state || "shelves";
  var way = F.way || "cur";
  var data = (model.ways || {})[way] || model.ways.cur;
  if (!data) return;
  var R = F.S.frame.interiorRect;
  ctx.save();
  ctx.fillStyle = OpsStory.pa(0.65);
  ctx.fillRect(R.x, R.y, R.w, R.h);
  ctx.restore();
  F._rvMap = { state: state, arrows: 0, label: "" };
  if (state === "ranges") {
    var segs = (model.floor || {}).segments || [];
    var focusW = 0;
    try { focusW = model.focus.worker || 0; } catch (e) {}
    var wrow = null;
    var wl = (data.workers || []);
    if (wl[focusW]) wrow = wl[focusW];
    var rsegs = (wrow && wrow.range_segs) || [];
    ctx.save();
    for (var i = 0; i < rsegs.length; i++) {
      var s = segs[rsegs[i]];
      if (!s) continue;
      var p0 = F.S.toScreen(s[1], s[2]);
      var p1 = F.S.toScreen(s[3], s[4]);
      ctx.strokeStyle = way === "new" ? PAL.strong : PAL.yours;
      ctx.globalAlpha = 0.25;
      ctx.lineWidth = 10;
      ctx.beginPath(); ctx.moveTo(p0[0], p0[1]); ctx.lineTo(p1[0], p1[1]); ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(p0[0], p0[1]); ctx.lineTo(p1[0], p1[1]); ctx.stroke();
    }
    ctx.restore();
    var nm = "";
    try { nm = model.focus.name || ""; } catch (e2) {}
    var pc = "", ac = "", an = "";
    try {
      pc = String(model.numbers["floormap.area_pct_cur"].text || "");
      ac = String(model.numbers["floormap.area_pct_new"].text || "");
    } catch (e3) {}
    var share = (wrow && wrow.range_share) || 0;
    var pct = dec1(share * 100) + "%";
    OpsStory.text(F, ctx, nm + " walks mostly in " + pct + " of the floor", R.x + 12, R.y + 8, "evidence");
    OpsStory.text(F, ctx, "average area per picker: " + pc + " to " + ac, R.x + 12, R.y + 36, "evidence");
    F._rvMap.label = "average area per picker: " + pc + " to " + ac;
    return;
  }
  /* shelves */
  var shelf = data.shelf_picks || [];
  var smax = (model.scale || {}).shelf_max || 1;
  if (!(smax > 0)) smax = 1;
  ctx.save();
  for (var si = 0; si < shelf.length; si++) {
    if (!(shelf[si] > 0)) continue;
    var sp = slotScreen(F, si);
    if (!sp) continue;
    ctx.fillStyle = PAL.heat;
    ctx.globalAlpha = 0.15 + 0.65 * (shelf[si] / smax);
    ctx.fillRect(sp[0] - 6, sp[1] - 6, 12, 12);
  }
  ctx.globalAlpha = 1;
  ctx.restore();
  /* star marks on top-seller slots */
  var nStar = 0;
  for (var sj = 0; sj < shelf.length; sj++) {
    if (shelf[sj] >= smax && smax > 0) {
      var qp = slotScreen(F, sj);
      if (!qp) continue;
      if (nStar < 24) OpsStory.drawGlyph(ctx, "star", qp[0], qp[1] - 12, 12, "#f5c542");
      nStar++;
    }
  }
  var arrows = [];
  try { arrows = ((model.views || {}).floormap || {}).arrows || []; } catch (e4) {}
  var distinct = false;
  try { distinct = !!(model.distinct && model.distinct.shelves); } catch (e5) {}
  if (way === "new" && distinct && arrows.length) {
    var show = arrows.slice(0, 12);
    var ix = "", lx = "";
    try {
      ix = String(model.numbers["floormap.items_frac"].text || "");
      lx = String(model.numbers["floormap.lines_share"].text || "");
    } catch (e6) {}
    OpsStory.text(F, ctx, ix + " of items = " + lx + " of picks", R.x + 12, R.y + 8, "evidence");
    F._rvMap.label = ix + " of items = " + lx + " of picks";
    ctx.save();
    ctx.strokeStyle = PAL.heat;
    ctx.lineWidth = 3;
    for (var aI = 0; aI < show.length; aI++) {
      var ax0 = R.x + 60 + (aI % 6) * 140;
      var ay0 = R.y + 90 + Math.floor(aI / 6) * 160;
      var ax1 = ax0 + 100, ay1 = ay0 - 60;
      ctx.beginPath(); ctx.moveTo(ax0, ay0); ctx.lineTo(ax1, ay1); ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(ax1, ay1);
      ctx.lineTo(ax1 - 10, ay1 + 2);
      ctx.lineTo(ax1 - 4, ay1 - 9);
      ctx.closePath(); ctx.stroke();
      var fp = F.effects && F.effects.fly_items;
      if (fp !== undefined) {
        var q = typeof fp === "number" ? fp : 1;
        if (q < 0) q = 0;
        if (q > 1) q = 1;
        var gx = ax0 + (ax1 - ax0) * q, gy = ay0 + (ay1 - ay0) * q;
        OpsStory.drawGlyph(ctx, "bag", gx, gy, 12, PAL.heat);
        F._rvMap.fly = q;
      }
    }
    ctx.restore();
    F._rvMap.arrows = show.length;
  } else {
    var top = "";
    try { top = String(model.numbers["floormap.lines_share"].text || ""); } catch (e7) {}
    OpsStory.text(F, ctx, "top items " + top + " of picks", R.x + 12, R.y + 8, "evidence");
    F._rvMap.label = "top items " + top + " of picks";
  }
}
/* ---- Flip: alternate the two ways on a stopped clock ---- */
function flipPhase(p) {
  if (p < 0.25) return "cur";
  if (p < 0.5) return "new";
  if (p < 0.75) return "cur";
  return "new";
}
function drawFlip(ctx, F) {
  if (!F.effects || F.effects.flip === undefined) return;
  var p = F.effects.flip;
  if (typeof p !== "number") p = 1;
  var phase = flipPhase(p);
  F._rvFlip = { phase: phase, p: p };
  var R = F.S.frame.interiorRect;
  var light = OpsStory.getTheme() === "light";
  var label = phase === "cur" ? (light ? "Your way" : "YOUR WAY") :
    (light ? OpsStory.NEW_WAY_LABEL : OpsStory.NEW_WAY_LABEL_CAPS);
  /* the plate is as wide as the longer label needs (never narrower than before) */
  var lw = OpsStory.textWidth ? OpsStory.textWidth(F, label, "state") : 0;
  var boxW = Math.min(R.w - 8, Math.max(260, Math.ceil(lw) + 40));
  ctx.save();
  ctx.fillStyle = light ? (phase === "cur" ? "#cfc9e6" : "#bcd0f8") : (phase === "cur" ? PAL.yours : PAL.strong);
  ctx.fillRect(R.x + R.w / 2 - boxW / 2, R.y + R.h / 2 - 60, boxW, 44);
  ctx.restore();
  var keep = F._forceFill;
  F._forceFill = light ? PAL.text : "#0b0f15";
  OpsStory.text(F, ctx, label, R.x + R.w / 2 - boxW / 2 + 20, R.y + R.h / 2 - 52, "state", { fixed: true, plate: false });
  F._forceFill = keep;
}
FloorViews._drawFollow = drawFollow;
FloorViews._drawFloormap = drawFloormap;
FloorViews._drawFlip = drawFlip;
FloorViews._flipPhase = flipPhase;
OpsStory.registerPainter({ name: "views", z: 85, draw: function (ctx, F) {
  var p = F.effects && F.effects.build_floor !== undefined ? F.effects.build_floor : 1;
  if (p < 1) return;
  drawFlip(ctx, F);
  if (!F.view) return;
  if (F.view === "spaghetti") drawSpaghetti(ctx, F);
  else if (F.view === "daybars") drawDaybars(ctx, F);
  else if (F.view === "follow") drawFollow(ctx, F);
  else if (F.view === "floormap") drawFloormap(ctx, F);
}});
OpsStory.registerControl("flip", function (ctl) {
  if (ctl.isPlaying()) return false;
  return ctl.runEffect("flip", 6);
});
OpsStory.registerControl("flyItems", function (ctl) {
  if (ctl.isPlaying()) return false;
  return ctl.runEffect("fly_items", 1.0);
});
OpsStory.registerControl("skipToEnd", function (ctl) {
  var m = ctl._model || null;
  var e = m && m.end_min ? m.end_min : (ctl._rtCur ? ctl._rtCur.endMin : 570);
  ctl.seek(e);
  return e;
});
})(typeof window !== "undefined" ? window : this);
