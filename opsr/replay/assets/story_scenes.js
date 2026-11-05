/* FloorLab v4 scenes: trucks, boxes, pile, freeze, fairness, intro.
 * One OpsStory painter (z 80). Classic IIFE, no deps, file:// safe. */
(function (global) {
"use strict";
var OpsStory = global.OpsStory;
if (!OpsStory) return;
var PAL = OpsStory.PAL;

function wayCol(way) {
  return way === "new" ? PAL.strong : PAL.yours;
}
function fmtClock(min) { return OpsStory.fmtClock(min); }
function fmtInt(n) { return OpsStory.fmtInt(n); }
function stepOf(speed) {
  return speed >= 1800 ? 15 : speed >= 300 ? 5 : 1;
}
function stepT(t, speed) {
  var s = stepOf(speed);
  return Math.floor(t / s) * s;
}
/* Dock x mirrors the base apron painter: station/dock world x to screen. */
function dockScreenX(F, dockI) {
  var S = F.S;
  var lay = (F.P.raw.layout || {});
  var docks = lay.docks || [];
  var dk = docks[dockI || 0];
  var x = 200 + (dockI || 0) * 220;
  if (dk) x = S.toScreen(dk[1], dk[2])[0];
  return Math.max(30, Math.min(950, x));
}
function benchScreen(F) {
  var S = F.S;
  var lay = (F.P.raw.layout || {});
  var sts = lay.stations || [];
  if (sts.length) return S.toScreen(sts[0][1], sts[0][2]);
  var depot = lay.depot || [0, 0];
  return S.toScreen(depot[0] + 4, depot[1]);
}
function laneScreen(F, dockI) {
  var S = F.S;
  var x = dockScreenX(F, dockI);
  var y = S.frame.apronRect.y + 4 + 42 + 13;
  return [x, y];
}
function truckBay(F, dockI) {
  var S = F.S;
  var x = dockScreenX(F, dockI);
  var y = S.frame.apronRect.y + 4 + 72;
  return { x: x, y: y, w: 56, h: 64 };
}
function lifeOf(F) { return F.P.raw.olife || []; }
function ordersOf(F) { return F.P.raw.orders || []; }
function clock0(F) { return F.P.clock0 || 480; }
/* Orders promised to truck ti: raw order row col 3 equals ti. */
function promisedRows(F, ti) {
  var ord = ordersOf(F);
  var out = [];
  for (var r = 0; r < ord.length; r++) {
    if (ord[r][3] === ti) out.push(r);
  }
  return out;
}
function stagedAt(F, r, t) {
  var lf = lifeOf(F)[r];
  if (!lf) return false;
  return lf[4] >= 0 && lf[4] <= t;
}
function shippedCount(F, ti, t) {
  var rows = promisedRows(F, ti);
  var n = 0;
  for (var k = 0; k < rows.length; k++) {
    if (stagedAt(F, rows[k], t)) n++;
  }
  return n;
}
function outstandingRows(F, ti, t) {
  var ord = ordersOf(F);
  var lf = lifeOf(F);
  var out = [];
  var rows = promisedRows(F, ti);
  for (var k = 0; k < rows.length; k++) {
    var r = rows[k];
    var o = ord[r];
    var L = lf[r];
    if (!o || !L) continue;
    var arrived = o[1] <= t;
    var staged = L[4] >= 0 && L[4] <= t;
    if (arrived && !staged) out.push(r);
  }
  return out;
}
/* Left behind: promised to ti, never on time once ti has left. */
function pileCount(F, ti, t) {
  var trucks = F.P.trucks || [];
  var tk = trucks[ti];
  if (!tk || t < tk.departs) return 0;
  var ord = ordersOf(F);
  var lf = lifeOf(F);
  var rows = promisedRows(F, ti);
  var n = 0;
  for (var k = 0; k < rows.length; k++) {
    var L = lf[rows[k]];
    if (!L) continue;
    if (!L[7]) n++;
  }
  void ord;
  return n;
}
function prevDepartsAtDock(F, ti) {
  var trucks = F.P.trucks || [];
  var tk = trucks[ti];
  if (!tk) return -1e18;
  var prev = -1e18;
  for (var i = 0; i < trucks.length; i++) {
    if (i !== ti && trucks[i].dock === tk.dock && trucks[i].departs <= tk.departs) {
      if (trucks[i].departs > prev) prev = trucks[i].departs;
    }
  }
  return prev;
}
/* how long (in day minutes) a departing truck takes to drive off: one second of real time at the speed the viewer
 * chose (the light theme pins F.speed to x300 for the drawing and keeps the chosen speed in F.speedShown); a still
 * frame keeps F.speed, so the same moment draws the same at every speed */
function realSpan(F) {
  return (F.still ? F.speed : (F.speedShown || F.speed)) / 60;
}
function dockedAt(F, ti, t) {
  var trucks = F.P.trucks || [];
  var tk = trucks[ti];
  if (!tk) return false;
  var span = realSpan(F);
  if (span <= 0) span = 0.5;
  return t >= prevDepartsAtDock(F, ti) && t < tk.departs + span;
}
function driveOffset(F, ti, t) {
  var tk = (F.P.trucks || [])[ti];
  if (!tk) return 0;
  if (t < tk.departs) return 0;
  var span = realSpan(F);
  if (span <= 0) span = 0.5;
  var p = (t - tk.departs) / span;
  if (p > 1) p = 1;
  return p * 80;
}
function countDown(tk, t, speed) {
  var ts = stepT(t, speed);
  var left = Math.max(0, tk.departs - ts);
  var h = Math.floor(left / 60);
  var m = Math.floor(left - h * 60);
  var ms = m < 10 ? "0" + m : "" + m;
  return h + ":" + ms;
}

function drawTrucks(ctx, F, t) {
  var trucks = F.P.trucks || [];
  var due = ordersOf(F).length;
  F._rvTrucks = [];
  for (var i = 0; i < trucks.length; i++) {
    (function (ti) {
      var tk = trucks[ti];
      var bay = truckBay(F, tk.dock || 0);
      var prev = prevDepartsAtDock(F, ti);
      if (t < prev || !dockedAt(F, ti, t)) {
        F._rvTrucks.push({ ti: ti, shown: false });
        return;
      }
      var gone = false;
      var span = realSpan(F);
      if (span <= 0) span = 0.5;
      if (t >= tk.departs + span) {
        F._rvTrucks.push({ ti: ti, shown: false });
        return;
      }
      var dx = driveOffset(F, ti, t);
      var bx = bay.x + dx, by = bay.y;
      ctx.save();
      ctx.fillStyle = PAL.truck;
      ctx.fillRect(bx - 28, by, 56, 64);
      ctx.fillStyle = PAL.textDim;
      ctx.fillRect(bx - 28, by, 56, 10);
      /* slot grid 8 x 6 inside the body */
      var shipped = shippedCount(F, ti, t);
      var pile = pileCount(F, ti, t);
      var per = Math.max(1, Math.ceil((shipped + pile) / 48));
      var staged = shipped;
      var filled = Math.floor(staged / per);
      var out = Math.ceil(outstandingRows(F, ti, t).length / per);
      var cols = 8, rowsN = 6;
      var cw = 6, ch = 7;
      var gx = bx - 24, gy = by + 14;
      for (var c = 0; c < cols * rowsN; c++) {
        var cx = gx + (c % cols) * cw, cy = gy + Math.floor(c / cols) * ch;
        if (c < filled) {
          ctx.fillStyle = wayCol(F.way);
          ctx.fillRect(cx, cy, cw - 1, ch - 1);
        } else if (c < filled + out) {
          ctx.strokeStyle = PAL.textDim;
          ctx.lineWidth = 1;
          ctx.strokeRect(cx + 0.5, cy + 0.5, cw - 1, ch - 1);
        }
      }
      ctx.restore();
      /* one plate per dock: truck name + departure on two short lines.
       * Evidence plates so the declutter keeps them over name tags.
       * Counters live in the side column, so no other floor text here. */
      var lx = Math.max(4, Math.min(860, bay.x - 78));
      var ly = by - 64;
      if (ly < F.S.frame.apronRect.y + 4) ly = F.S.frame.apronRect.y + 4;
      OpsStory.text(F, ctx, String(tk.carrier || ("truck " + (ti + 1))), lx, ly, "evidence");
      var clk = fmtClock(clock0(F) + tk.departs);
      OpsStory.text(F, ctx, "leaves " + clk, lx, ly + 28, "evidence");
      F._rvTrucks.push({ ti: ti, shown: !gone, loaded: staged, due: due,
        per: per, filled: filled, outlined: out });
    })(i);
  }
}

function drawBoxes(ctx, F, t) {
  var lf = lifeOf(F);
  var ord = ordersOf(F);
  var bench = benchScreen(F);
  var fast = F.speed >= 300;
  var laneN = 0, queue = 0;
  var packShown = 0;
  F._rvBoxPos = [];
  /* pack queue: picked, not yet packed */
  var waiting = [];
  for (var r = 0; r < lf.length; r++) {
    var L = lf[r];
    if (!L) continue;
    if (L[1] >= 0 && L[1] <= t && (L[3] < 0 || L[3] > t)) waiting.push(r);
  }
  queue = waiting.length;
  if (!fast) {
    var nShow = Math.min(20, waiting.length);
    for (var k = 0; k < nShow; k++) {
      var px = bench[0] - 60 + (k % 10) * 12;
      var py = bench[1] + 18 + Math.floor(k / 10) * 12;
      ctx.save();
      ctx.fillStyle = PAL.deep;
      ctx.fillRect(px, py, 10, 10);
      ctx.strokeStyle = PAL.textDim;
      ctx.strokeRect(px + 0.5, py + 0.5, 9, 9);
      ctx.restore();
      packShown++;
    }
  }
  /* pack queue glyphs only; the count lives in the side column,
   * so no floor text here (keeps the dock zone to plates only). */
  void queue;
  /* riding boxes */
  for (var r2 = 0; r2 < lf.length; r2++) {
    (function (ri) {
      var L2 = lf[ri];
      if (!L2) return;
      var pa1 = L2[3], staged = L2[4], ti = L2[5];
      if (!(pa1 >= 0)) return;
      var dockI = 0;
      var tk = (F.P.trucks || [])[ti];
      if (tk) dockI = tk.dock || 0;
      var lane = laneScreen(F, dockI);
      var age = t - pa1;
      if (pa1 <= t && staged >= 0 && t < staged) {
        var p = staged > pa1 ? (t - pa1) / (staged - pa1) : 1;
        if (p < 0) p = 0;
        if (p > 1) p = 1;
        var qx = bench[0] + (lane[0] - bench[0]) * p;
        var qy = bench[1] + (lane[1] - bench[1]) * p;
        laneN++;
        if (fast) return;
        ctx.save();
        if (F.freeze && F.freeze.ti === ti) {
          ctx.strokeStyle = PAL.waste;
          ctx.lineWidth = 3;
          ctx.strokeRect(qx - 8, qy - 8, 16, 16);
        }
        OpsStory.drawGlyph(ctx, "parcel", qx, qy, 12, PAL.text);
        ctx.restore();
        F._rvBoxPos.push([qx, qy]);
      } else if (staged >= 0 && t >= staged && !dockedAt(F, ti, t)) {
        /* waiting in the lane for its truck */
        var li = laneN % 12;
        var wx = lane[0] - 36 + (li % 6) * 12;
        var wy = lane[1] - 8 + Math.floor(li / 6) * 12;
        laneN++;
        if (fast) return;
        ctx.save();
        if (F.freeze && F.freeze.ti === ti) {
          ctx.strokeStyle = PAL.waste;
          ctx.lineWidth = 3;
          ctx.strokeRect(wx - 8, wy - 8, 16, 16);
        }
        OpsStory.drawGlyph(ctx, "parcel", wx, wy, 12, PAL.text);
        ctx.restore();
        F._rvBoxPos.push([wx, wy]);
      }
      void age; void ord;
    })(r2);
  }
  F._rvBoxes = { lane: laneN, queue: queue, shown: packShown,
    bench: benchScreen(F),
    lanes: (function () {
      var lay = (F.P.raw.layout || {});
      var docks = lay.docks || [];
      var out = [];
      for (var d = 0; d < Math.max(1, docks.length); d++) out.push(laneScreen(F, d));
      return out;
    })() };
}

function drawPile(ctx, F, t) {
  var trucks = F.P.trucks || [];
  F._rvPile = [];
  for (var i = 0; i < trucks.length; i++) {
    (function (ti) {
      var tk = trucks[ti];
      var n = pileCount(F, ti, t);
      F._rvPile.push({ ti: ti, n: n });
      if (!(t >= tk.departs) || n <= 0) return;
      var bay = truckBay(F, tk.dock || 0);
      var nD = Math.min(30, n);
      ctx.save();
      ctx.fillStyle = PAL.waste;
      for (var j = 0; j < nD; j++) {
        var jx = bay.x + 32 + (j % 5) * 8;
        var jy = bay.y + 48 - Math.floor(j / 5) * 8;
        ctx.fillRect(jx, jy, 7, 7);
      }
      ctx.restore();
      /* 'N missed this truck' plate directly beside its red pile; no clock
       * sign here (departure time lives on the dock plate above). It counts the orders promised to
       * this truck that were not on it when it left, which is not the Left behind tile (boxes that no
       * truck takes), so it does not use the tile's words. */
      var px = bay.x + 78, py = bay.y + 24;
      if (py > 590) py = 590;
      if (px > 940) px = 940;
      OpsStory.text(F, ctx, fmtInt(n), px, py, "evidence");
      OpsStory.text(F, ctx, "missed this truck", px, py + 26, "tag");
    })(i);
  }
}

function drawFreeze(ctx, F, t) {
  F._rvFreeze = { n: 0, ti: null };
  if (!F.freeze || F.freeze.ti === undefined || F.freeze.ti === null) return;
  var ti = F.freeze.ti;
  var rows = outstandingRows(F, ti, t);
  F._rvFreeze = { n: rows.length, ti: ti };
  var lf = lifeOf(F);
  var bench = benchScreen(F);
  var lane = laneScreen(F, ((F.P.trucks || [])[ti] || {}).dock || 0);
  var boardX = F.S.frame.apronRect.x + 8 + 60;
  var boardY = F.S.frame.apronRect.y + 4 + 18;
  ctx.save();
  ctx.strokeStyle = PAL.waste;
  ctx.lineWidth = 3;
  var shown = Math.min(12, rows.length);
  for (var k = 0; k < shown; k++) {
    var L = lf[rows[k]];
    var at = [boardX + (k % 6) * 10, boardY];
    if (L && L[1] >= 0 && L[1] <= t && (L[3] < 0 || L[3] > t)) {
      if (L[0] < 0 || L[0] > t) at = [boardX + (k % 6) * 10, boardY];
      else at = [bench[0] - 60 + (k % 10) * 12, bench[1] + 18];
    } else {
      at = [lane[0] - 36 + (k % 6) * 12, lane[1] - 8];
    }
    ctx.strokeRect(at[0] - 7, at[1] - 7, 15, 15);
  }
  ctx.restore();
  var tk = (F.P.trucks || [])[ti];
  var clk = tk ? fmtClock(clock0(F) + tk.cutoff) : "";
  var R = F.S.frame.sideRect;
  OpsStory.text(F, ctx, "not ready " + clk + ": " + fmtInt(rows.length), R.x + 12, R.y + 430, "evidence");
}

function drawFairness(ctx, F) {
  F._rvFair = null;
  if (F.effects && F.effects.fairness === undefined) return;
  if (!F.model || !F.ways || !F.ways.new) return;
  var fair = F.model.fairness;
  if (!fair) return;
  var chips = fair.chips || [];
  var y = F.S.frame.interiorRect.y + 40;
  var x = F.S.frame.interiorRect.x + 12;
  F._rvFair = [];
  if (!fair.ok) {
    var bad = [];
    for (var b = 0; b < chips.length; b++) {
      if (!chips[b].ok) bad.push(chips[b].id);
    }
    var s = "Not a fair comparison: " + bad.join(", ") + " differ";
    OpsStory.text(F, ctx, s, x, y, "evidence");
    F._rvFair.push(s);
    return;
  }
  for (var k = 0; k < Math.min(3, chips.length); k++) {
    OpsStory.text(F, ctx, String(chips[k].text), x, y + k * 26, "evidence");
    F._rvFair.push(String(chips[k].text));
  }
}

function focusScreen(F) {
  var poses = F.poses || [];
  var q = poses[F.focus];
  if (!q) return [200, 200];
  return F.S.toScreen(q.x, q.y);
}
function nextSlotScreen(F) {
  var tours = F.P.tours || [];
  for (var i = 0; i < tours.length; i++) {
    var tr = tours[i];
    if (tr.wi !== F.focus) continue;
    for (var j = 0; j < tr.lines.length; j++) {
      if (tr.lines[j].t >= F.t) {
        return slotXY(F, tr.lines[j].slot);
      }
    }
  }
  if (tours.length && tours[0].lines.length) return slotXY(F, tours[0].lines[0].slot);
  return null;
}
function slotXY(F, si) {
  var lay = (F.P.raw.layout || {});
  var sl = (lay.slots || [])[si];
  if (!sl) return null;
  var axl = (lay.aisle_x || [])[sl[1]];
  var ax = axl !== undefined ? axl : sl[3];
  return F.S.toScreen(ax, sl[4]);
}
function bestSlotScreen(F) {
  var lay = (F.P.raw.layout || {});
  var slots = lay.slots || [];
  var lines = F.P.raw.pick_lines || [];
  var cnt = {};
  for (var i = 0; i < lines.length; i++) {
    var si = lines[i][2];
    cnt[si] = (cnt[si] || 0) + 1;
  }
  var best = -1, bn = -1;
  for (var k in cnt) {
    if (cnt[k] > bn) { bn = cnt[k]; best = Number(k); }
  }
  if (best < 0 || !slots[best]) return null;
  return slotXY(F, best);
}
function laneBoxScreen(F) {
  var lf = lifeOf(F);
  for (var r = 0; r < lf.length; r++) {
    var L = lf[r];
    if (!L) continue;
    if (L[3] >= 0 && L[3] <= F.t && L[4] >= 0 && F.t < L[4] + 30) {
      var dockI = 0;
      var tk = (F.P.trucks || [])[L[5]];
      if (tk) dockI = tk.dock || 0;
      return laneScreen(F, dockI);
    }
  }
  return null;
}
function dockedTruckScreen(F) {
  var trucks = F.P.trucks || [];
  for (var i = 0; i < trucks.length; i++) {
    if (dockedAt(F, i, F.t)) {
      var bay = truckBay(F, trucks[i].dock || 0);
      return { p: [bay.x, bay.y], tk: trucks[i] };
    }
  }
  return null;
}
function drawIntro(ctx, F) {
  F._rvIntro = null;
  if (!F.effects || F.effects.intro === undefined) return;
  var p = F.effects.intro;
  if (typeof p !== "number") p = 1;
  var marks = [0, 0.15, 0.3, 0.45, 0.6, 0.75];
  /* cart size of the focus tour */
  var k = 1;
  var tours = F.P.tours || [];
  for (var i = 0; i < tours.length; i++) {
    if (tours[i].wi === F.focus && F.t >= tours[i].start && F.t <= tours[i].end) {
      k = Math.max(1, tours[i].rows.length);
    }
  }
  var docked = dockedTruckScreen(F);
  var labels = [
    { s: "picker", at: focusScreen(F) },
    { s: k >= 2 ? "cart " + k + " orders" : "cart 1 order", at: focusScreen(F) },
    { s: "item", at: nextSlotScreen(F) },
    { s: "\u2605 top sellers", at: bestSlotScreen(F) },
    { s: "packed box", at: laneBoxScreen(F) },
    { s: docked ? "truck leaves " + fmtClock(clock0(F) + docked.tk.departs) : "truck", at: docked ? docked.p : null }
  ];
  var idx = 0;
  for (var m = 0; m < marks.length; m++) {
    if (p >= marks[m]) idx = m;
  }
  /* skip the packed-box beat when there is no box yet */
  if (idx === 4 && !labels[4].at) idx = 5;
  var cur = labels[idx];
  if (!cur || !cur.at) return;
  var x = Math.max(4, Math.min(980, cur.at[0] + 14));
  var y = Math.max(4, Math.min(600, cur.at[1] - 30));
  OpsStory.text(F, ctx, cur.s, x, y, "evidence");
  F._rvIntro = { label: cur.s, idx: idx };
}

OpsStory.registerPainter({ name: "scenes", z: 80, draw: function (ctx, F) {
  var t = F.t;
  var p = F.effects && F.effects.build_floor !== undefined ? F.effects.build_floor : 1;
  if (p < 1) return;
  if (!F.P || !F.P.tours) return;
  drawTrucks(ctx, F, t);
  drawBoxes(ctx, F, t);
  drawPile(ctx, F, t);
  drawFreeze(ctx, F, t);
  drawFairness(ctx, F);
  drawIntro(ctx, F);
}});
})(typeof window !== "undefined" ? window : this);
