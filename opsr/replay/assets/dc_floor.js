/* OpsDCFloor: top-down distribution-centre animation (Canvas 2D, no deps).
 *
 * One global `OpsDCFloor` with:
 *   const ctl = OpsDCFloor.mount(container, payloads, {t: 0, play: false, speed: 15});
 *   ctl.play(); ctl.pause(); ctl.seek(m); ctl.setSpeed(v);
 *   ctl.on("time", t => ...); ctl.debugState(t, floorIdx); ctl.destroy();
 *   OpsDCFloor.debugState(t, floorIdx)  // first live mount, for automated checks
 *
 * True orientation: world +x maps to screen +x, world +y (towards the back)
 * maps to screen -y, so the front wall (depot, pack stations, conveyor,
 * docks at y ~ 0) sits at the BOTTOM and aisles run front-to-back
 * (vertically). The transform fills the plan panel, keeping aspect ratio.
 * Static geometry (racks, slots, apron, ...) is pre-rendered once per floor
 * to an offscreen canvas so 60 fps holds with 2,000+ slots and floors side
 * by side. The HUD (KPI tiles, truck cards, equipment chips) is DOM.
 */
(function (global) {
"use strict";

var KIND_COLORS = { picker: "#3b82f6", packer: "#22c55e", flex: "#a855f7" };
var SPEEDS = [1, 5, 15, 30, 60];
var W = 960, H = 500;               // logical canvas size (plan fills it)
var PLAN = { x: 8, y: 8, w: 944, h: 484 };
var FLASH_MIN = 2;                  // slot-flash duration, simulated minutes
var DRIVE_MIN = 5;                  // truck drive-off duration after departure
var Y_MIN = -8, Y_TOP_PAD = 4;      // front apron (stations/docks) + back pad

function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
function lerp(a, b, p) { return a + (b - a) * p; }
function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function ellipsize(s, n) {
  s = String(s);
  return s.length > n ? s.slice(0, n - 1) + "\u2026" : s;
}
function fmtClock(m) {
  var total = 6 * 60 + Math.floor(m);
  var h = Math.floor(total / 60) % 24, mm = total % 60;
  return (h < 10 ? "0" + h : "" + h) + ":" + (mm < 10 ? "0" + mm : "" + mm);
}
function fmtMoney(v) {
  return "$" + Math.round(v).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}
function countBefore(arr, t, key) {
  var lo = 0, hi = arr.length;
  while (lo < hi) {
    var mid = (lo + hi) >> 1;
    var v = (key === undefined) ? arr[mid] : arr[mid][key];
    if (v < t) lo = mid + 1; else hi = mid;
  }
  return lo;
}

/* ------------------------------------------------------------------ */
/* Preprocessing: turn a payload into a runtime with indexed lookups. */
/* ------------------------------------------------------------------ */

function worldTop(g) { return g.depth + Y_TOP_PAD; }

function makeTransform(g) {
  var spanY = worldTop(g) - Y_MIN;
  var k = Math.min(PLAN.w / g.width, PLAN.h / spanY);
  return {
    k: k,
    ox: PLAN.x + (PLAN.w - g.width * k) / 2,
    oy: PLAN.y + (PLAN.h - spanY * k) / 2,
    yTop: worldTop(g)
  };
}

function preprocess(p) {
  var g = p.layout;
  var tr = makeTransform(g);
  var workers = p.workers.map(function (w, i) {
    return { idx: i, id: w.id, kind: w.kind || "flex", speed: w.speed || 1 };
  });
  var stations = (p.stations || []).map(function (s, i) {
    var gp = (g.stations || [])[i] || [s.id, 0, 0];
    return { idx: i, id: s.id || gp[0], x: gp[1], y: gp[2] };
  });
  var trucks = (p.trucks || []).map(function (t, i) {
    var out = (p.trucks_out || [])[i] || [i, t.departs, 0, 0, 0, 0];
    return {
      idx: i, id: t.id, departs: t.departs, cutoff: t.cutoff,
      shipped: out[2], late: out[3], next: out[4], missed: out[5]
    };
  });

  var nOrders = (p.orders || []).length;
  var orders = new Array(nOrders);
  var i;
  for (i = 0; i < nOrders; i++) {
    var r = p.orders[i], lf = p.olife[i];
    orders[i] = {
      row: i, id: r[0], arrival: r[1], express: !!r[2], promised: r[3],
      pk0: lf[0], pk1: lf[1], pa0: lf[2], pa1: lf[3],
      staged: lf[4], truck: lf[5], tdep: lf[6], ontime: !!lf[7]
    };
  }

  var tasksByWorker = workers.map(function () { return []; });
  var breaksByWorker = workers.map(function () { return []; });
  var packsByStation = stations.map(function () { return []; });
  var picks = p.picks || [], packs = p.packs || [], repl = p.replen || [];
  for (i = 0; i < picks.length; i++) {
    var pk = picks[i];
    var task = { start: pk[1], end: pk[2], kind: "pick", orders: pk[3], path: pk[4] };
    if (pk[0] >= 0 && pk[0] < tasksByWorker.length) tasksByWorker[pk[0]].push(task);
  }
  for (i = 0; i < packs.length; i++) {
    var pa = packs[i];
    var pt = { start: pa[1], end: pa[2], kind: "pack", station: pa[3], order: pa[4], outcome: pa[5] };
    if (pa[0] >= 0 && pa[0] < tasksByWorker.length) tasksByWorker[pa[0]].push(pt);
    if (pa[3] >= 0 && pa[3] < packsByStation.length) packsByStation[pa[3]].push(pt);
  }
  for (i = 0; i < repl.length; i++) {
    var rp = repl[i];
    var rt2 = { start: rp[1], end: rp[2], kind: "replen", slot: rp[3], path: rp[4] };
    if (rp[0] >= 0 && rp[0] < tasksByWorker.length) tasksByWorker[rp[0]].push(rt2);
  }
  var brs = p.breaks || [], b;
  for (b = 0; b < brs.length; b++) {
    if (brs[b][0] >= 0 && brs[b][0] < breaksByWorker.length) {
      breaksByWorker[brs[b][0]].push({ start: brs[b][1], end: brs[b][2] });
    }
  }
  var w;
  for (w = 0; w < tasksByWorker.length; w++) {
    tasksByWorker[w].sort(function (a, b) { return a.start - b.start; });
    breaksByWorker[w].sort(function (a, b) { return a.start - b.start; });
  }
  var st;
  for (st = 0; st < packsByStation.length; st++) {
    packsByStation[st].sort(function (a, b) { return a.start - b.start; });
  }

  var lines = (p.pick_lines || []).slice().sort(function (a, b) { return a[0] - b[0]; });
  var dark = (p.slot_dark || []).slice().sort(function (a, b) { return a[1] - b[1]; });
  var equip = p.equip || {};
  var series = p.series || {};

  return {
    payload: p, geom: g, tr: tr, workers: workers, stations: stations,
    trucks: trucks, orders: orders, tasksByWorker: tasksByWorker,
    breaksByWorker: breaksByWorker, packsByStation: packsByStation,
    lines: lines, dark: dark, equip: equip, series: series,
    shiftEnd: p.shift_end, horizon: p.horizon, endTime: p.end_time
  };
}

function orderState(o, t) {
  // not_arrived | waiting | picking | packq | staged | shipped.
  if (t < o.arrival) return "not_arrived";
  if (o.pk0 < 0 || t < o.pk0) return "waiting";
  if (t < o.pk1) return "picking";
  if (o.truck >= 0 && o.tdep <= t) return "shipped";
  if (o.staged >= 0 && o.staged <= t) return "staged";
  return "packq";
}

function taskAt(tasks, t) {
  var lo = 0, hi = tasks.length - 1, ans = -1;
  while (lo <= hi) {
    var mid = (lo + hi) >> 1;
    if (tasks[mid].start <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  if (ans >= 0 && t < tasks[ans].end) return tasks[ans];
  return null;
}

function interpPath(path, t) {
  // Timed polyline [[t, x, y], ...] in world metres. Repeated points encode
  // congestion waits and pick dwells, so interpolation "pauses" correctly.
  var n = path.length;
  if (!n) return null;
  if (t <= path[0][0]) return { x: path[0][1], y: path[0][2], moving: false };
  if (t >= path[n - 1][0]) {
    var last = path[n - 1];
    return { x: last[1], y: last[2], moving: false };
  }
  var lo = 0, hi = n - 1;
  while (lo + 1 < hi) {
    var mid = (lo + hi) >> 1;
    if (path[mid][0] <= t) lo = mid; else hi = mid;
  }
  var a = path[lo], c = path[hi];
  var span = c[0] - a[0];
  if (span <= 1e-9) return { x: a[1], y: a[2], moving: false };
  var q = (t - a[0]) / span;
  return { x: lerp(a[1], c[1], q), y: lerp(a[2], c[2], q), moving: true };
}

function onNetwork(rt, x, y) {
  var g = rt.geom, i;
  for (i = 0; i < g.aisle_x.length; i++) {
    if (Math.abs(x - g.aisle_x[i]) < 0.9) return true;
  }
  for (i = 0; i < g.cross_y.length; i++) {
    if (Math.abs(y - g.cross_y[i]) < 1.7) return true;
  }
  return false;
}

function inDown(rt, eq, t) {
  var ivs = rt.equip[eq] || [];
  for (var i = 0; i < ivs.length; i++) {
    if (t >= ivs[i][0] && t < ivs[i][1]) return true;
  }
  return false;
}

function downLeft(rt, eq, t) {
  var ivs = rt.equip[eq] || [];
  for (var i = 0; i < ivs.length; i++) {
    if (t >= ivs[i][0] && t < ivs[i][1]) return ivs[i][1] - t;
  }
  return 0;
}

/* ------------------------------------------------------------------ */
/* World <-> screen: true orientation, front wall at the bottom.     */
/* ------------------------------------------------------------------ */

function SX(rt, x) { return rt.tr.ox + x * rt.tr.k; }
function SY(rt, y) { return rt.tr.oy + (rt.tr.yTop - y) * rt.tr.k; }
function SXY(rt, x, y) { return [SX(rt, x), SY(rt, y)]; }

/* ------------------------------------------------------------------ */
/* Per-frame floor state: buckets, poses, counters.                   */
/* ------------------------------------------------------------------ */

function breakSlot(rt, wi) {
  var b = rt.geom.break_room;
  return { x: b[0] + (wi % 6) * 1.1 - 0.5, y: b[1] - Math.floor(wi / 6) * 1.1 };
}
function idleSlot(rt, wi) {
  // Idle crew wait along the front cross-aisle: always on the floor and on
  // the aisle network (within the cross-aisle band), never stacked.
  var g = rt.geom;
  var x = 0.8 + ((wi * 2.7) % Math.max(1, g.width - 1.6));
  var y = g.cross_y[0] + (wi % 2 ? 0.7 : -0.7);
  return { x: x, y: y };
}

function workerPose(rt, wi, t) {
  var id = rt.workers[wi].id;
  var task = taskAt(rt.tasksByWorker[wi], t);
  if (task && (task.kind === "pick" || task.kind === "replen")) {
    var pos = interpPath(task.path, t);
    if (!pos) pos = { x: rt.geom.depot[0], y: rt.geom.depot[1], moving: false };
    return { id: id, wi: wi, mode: task.kind, x: pos.x, y: pos.y,
             moving: pos.moving, task: task, n: task.orders ? task.orders.length : 1 };
  }
  if (task && task.kind === "pack") {
    var stn = rt.stations[task.station] || { x: 0, y: 0 };
    var dur = Math.max(1e-6, task.end - task.start);
    return { id: id, wi: wi, mode: "pack", x: stn.x, y: stn.y, moving: false,
             task: task, progress: clamp((t - task.start) / dur, 0, 1), n: 1 };
  }
  if (taskAt(rt.breaksByWorker[wi], t)) {
    var bs = breakSlot(rt, wi);
    return { id: id, wi: wi, mode: "break", x: bs.x, y: bs.y,
             moving: false, task: null, n: 0 };
  }
  var is = idleSlot(rt, wi);
  return { id: id, wi: wi, mode: "idle", x: is.x, y: is.y,
           moving: false, task: null, n: 0 };
}

function floorState(rt, t) {
  var i, o, st;
  var done = 0, onTime = 0, late = 0, next = 0;
  var waiting = 0, picking = 0, packq = 0, staged = 0, atRisk = 0;
  var transit = [];
  for (i = 0; i < rt.orders.length; i++) {
    o = rt.orders[i];
    st = orderState(o, t);
    if (st === "not_arrived") continue;
    if (st === "waiting") { waiting++; }
    else if (st === "picking") { picking++; }
    else if (st === "packq") {
      packq++;
      if (o.pa1 >= 0 && t >= o.pa1 && (o.staged < 0 || t < o.staged)) {
        transit.push(o);
      }
    }
    else if (st === "staged") { staged++; }
    else {
      done++;
      if (o.promised < 0) next++;
      else if (o.ontime) onTime++;
      else late++;
    }
    if (st !== "shipped" && st !== "not_arrived" && o.promised >= 0) {
      var pdep = rt.trucks[o.promised] ? rt.trucks[o.promised].departs : 1e9;
      if (pdep - t < 60) atRisk++;
    }
  }
  var poses = [];
  for (var wi = 0; wi < rt.workers.length; wi++) poses.push(workerPose(rt, wi, t));

  // Live aisle-segment occupancy from mover positions.
  var segOcc = {};
  var g = rt.geom;
  for (var q = 0; q < poses.length; q++) {
    var pz = poses[q];
    if (pz.mode !== "pick" && pz.mode !== "replen") continue;
    for (var ai = 0; ai < g.aisle_x.length; ai++) {
      if (Math.abs(pz.x - g.aisle_x[ai]) > 1.8) continue;
      for (var b = 0; b < g.n_blocks; b++) {
        if (pz.y > g.cross_y[b] + 1.5 && pz.y < g.cross_y[b + 1] - 1.5) {
          var key = ai + ":" + b;
          segOcc[key] = (segOcc[key] || 0) + 1;
        }
      }
    }
  }

  // Slot flashes: pick lines in the trailing window.
  var flashes = [];
  var li = countBefore(rt.lines, t - FLASH_MIN, 0);
  for (var f = li; f < rt.lines.length && rt.lines[f][0] <= t; f++) {
    flashes.push({ slot: rt.lines[f][2], age: t - rt.lines[f][0] });
  }
  var darkActive = [];
  for (var d = 0; d < rt.dark.length; d++) {
    var dv = rt.dark[d];
    if (dv[1] <= t && (dv[2] < 0 || t < dv[2])) darkActive.push(dv[0]);
  }

  var m = clamp(Math.floor(t), 0, rt.horizon);
  var cost = (rt.series.cost || [])[m];
  if (cost === undefined) cost = 0;
  var stations = [];
  for (var si = 0; si < rt.stations.length; si++) {
    stations.push({ idx: si, id: rt.stations[si].id,
                    down: inDown(rt, rt.stations[si].id, t),
                    left: downLeft(rt, rt.stations[si].id, t) });
  }
  return {
    t: t, done: done, onTime: onTime, late: late, next: next,
    waiting: waiting, picking: picking, packq: packq, staged: staged,
    atRisk: atRisk, cost: cost, transit: transit,
    poses: poses, segOcc: segOcc, flashes: flashes, darkActive: darkActive,
    stations: stations, convDown: inDown(rt, "C1", t), convLeft: downLeft(rt, "C1", t)
  };
}

/* ------------------------------------------------------------------ */
/* Canvas rendering.                                                   */
/* ------------------------------------------------------------------ */

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function pill(ctx, cx, cy, text, color) {
  ctx.font = "bold 13px Verdana, sans-serif";
  var w = ctx.measureText(text).width + 12;
  ctx.fillStyle = "rgba(11,18,32,0.88)";
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.2;
  roundRect(ctx, cx - w / 2, cy - 8, w, 16, 8);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.textAlign = "center";
  ctx.fillText(text, cx, cy + 3.5);
  ctx.textAlign = "left";
  return w;
}

function renderStatic(rt) {
  var g = rt.geom, k = rt.tr.k;
  var cv = document.createElement("canvas");
  var dpr = Math.min(2, global.devicePixelRatio || 1);
  cv.width = Math.round(W * dpr);
  cv.height = Math.round(H * dpr);
  var ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#0e1730";
  ctx.fillRect(0, 0, W, H);

  function R(x0, y0, x1, y1) {
    var ax = SX(rt, x0), ay = SY(rt, y0);
    var bx = SX(rt, x1), by = SY(rt, y1);
    ctx.fillRect(Math.min(ax, bx), Math.min(ay, by),
                 Math.abs(bx - ax), Math.abs(by - ay));
  }
  var i, b;
  // Front apron band (stations / docks / trucks live here).
  ctx.fillStyle = "#101b36";
  R(0, Y_MIN, g.width, g.cross_y[0] - 1.5);
  // Cross-aisles.
  ctx.fillStyle = "#182747";
  for (i = 0; i < g.cross_y.length; i++) {
    R(0, g.cross_y[i] - 1.5, g.width, g.cross_y[i] + 1.5);
  }
  // Rack blocks (aisles run front-to-back = vertically on screen).
  ctx.fillStyle = "#1c2a4b";
  for (i = 0; i < g.aisle_x.length; i++) {
    for (b = 0; b < g.n_blocks; b++) {
      R(g.aisle_x[i] - 1.5, g.cross_y[b] + 1.5,
        g.aisle_x[i] + 1.5, g.cross_y[b + 1] - 1.5);
    }
  }
  // Slots: both faces, offset left/right of the aisle centreline.
  ctx.fillStyle = "#33507f";
  var off = Math.max(1.5, 0.55 * k);
  var sw = Math.max(2, 0.9 * k), sh = Math.max(1.2, 0.28 * k);
  for (var s = 0; s < g.slots.length; s++) {
    var sl = g.slots[s];
    var cx = SX(rt, sl[3]), cy = SY(rt, sl[4]);
    ctx.fillRect(cx - off - sw / 2, cy - sh / 2, sw, sh);
    ctx.fillRect(cx + off - sw / 2, cy - sh / 2, sw, sh);
  }
  // Aisle centrelines (vertical, dashed).
  ctx.strokeStyle = "rgba(120,144,190,0.45)";
  ctx.lineWidth = 1;
  ctx.setLineDash([4, 4]);
  for (i = 0; i < g.aisle_x.length; i++) {
    ctx.beginPath();
    ctx.moveTo(SX(rt, g.aisle_x[i]), SY(rt, g.cross_y[0]));
    ctx.lineTo(SX(rt, g.aisle_x[i]), SY(rt, g.cross_y[g.cross_y.length - 1]));
    ctx.stroke();
  }
  ctx.setLineDash([]);

  // Conveyor: pack drop along the front to the dock doors.
  var docks = g.docks || [];
  var lastDock = docks.length ? docks[docks.length - 1] : [null, g.width - 2, 0];
  ctx.strokeStyle = "#4d6488";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(SX(rt, g.pack_drop[0]), SY(rt, g.pack_drop[1]) - 6);
  ctx.lineTo(SX(rt, lastDock[1]), SY(rt, 1.0) - 6);
  ctx.stroke();
  ctx.fillStyle = "#7d94b8";
  ctx.font = "bold 13px Verdana, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("CONVEYOR", (SX(rt, g.pack_drop[0]) + SX(rt, lastDock[1])) / 2,
               SY(rt, 1.0) - 10);
  ctx.textAlign = "left";

  // Pack stations: boxes with ids on the front apron.
  ctx.font = "bold 13px Verdana, sans-serif";
  for (i = 0; i < rt.stations.length; i++) {
    var sn = rt.stations[i];
    var px = SX(rt, sn.x), py = SY(rt, sn.y);
    ctx.fillStyle = "#1a2745";
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 1.6;
    roundRect(ctx, px - 13, py - 13, 26, 26, 5);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#e7eefb";
    ctx.textAlign = "center";
    ctx.fillText(sn.id, px, py + 3.5);
    ctx.textAlign = "left";
  }
  // Docks: doors on the front wall with trucks below handled dynamically.
  for (i = 0; i < docks.length; i++) {
    var dk = docks[i];
    var qx = SX(rt, dk[1]), qy = SY(rt, 0.2);
    var dw = Math.max(26, 2.6 * k);
    ctx.fillStyle = "#1a2745";
    ctx.strokeStyle = "#5b6f93";
    ctx.lineWidth = 1.4;
    ctx.fillRect(qx - dw / 2, qy - 15, dw, 17);
    ctx.strokeRect(qx - dw / 2, qy - 15, dw, 17);
    ctx.fillStyle = "#9db0cf";
    ctx.font = "bold 13px Verdana, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(dk[0], qx, qy - 19);
    ctx.textAlign = "left";
  }

  // Zone markers: small square + pill label, staggered so pills never cover
  // each other. Front-wall pills sit in the apron in x order on two rows.
  function dot(pt, color, r) {
    var p = SXY(rt, pt[0], pt[1]);
    ctx.fillStyle = color;
    ctx.fillRect(p[0] - r, p[1] - r, r * 2, r * 2);
    ctx.fillStyle = "#0b1220";
    ctx.fillRect(p[0] - r + 2, p[1] - r + 2, r * 2 - 4, r * 2 - 4);
    ctx.fillStyle = color;
    ctx.fillRect(p[0] - 1, p[1] - 1, 2, 2);
  }
  var front = [], back = [];
  function frontPill(pt, text, color) {
    front.push({ pt: pt, text: text, color: color });
  }
  frontPill(g.depot, "DEPOT", "#34d399");
  frontPill(g.pack_drop, "PACK", "#38bdf8");
  if (g.reserve[1] <= g.cross_y[0] + 1.7) frontPill(g.reserve, "RESERVE", "#fb923c");
  else back.push({ pt: g.reserve, text: "RESERVE", color: "#fb923c" });
  if (g.receiving[1] <= g.cross_y[0] + 1.7) frontPill(g.receiving, "RCV", "#9db0cf");
  else back.push({ pt: g.receiving, text: "RCV", color: "#9db0cf" });
  // Staging marker near the dock wall.
  var stg = stagingPoint(rt);
  frontPill(stg, "STAGED", "#22c55e");
  back.push({ pt: g.break_room, text: "BREAK", color: "#c084fc" });
  front.sort(function (a, c) { return a.pt[0] - c.pt[0]; });
  var r = Math.max(2.5, 0.22 * k);
  // Pills sit above their marker (into the front cross-aisle, clear of the
  // truck row below); two staggered rows with 1-D declutter so neighbours
  // never overlap even when depot/pack/staged share the same x.
  var rowEnd = [-1e9, -1e9], HALF = 42;
  for (i = 0; i < front.length; i++) {
    var f = front[i];
    dot(f.pt, f.color, r);
    var fp = SXY(rt, f.pt[0], f.pt[1]);
    var row = i % 2, cx = clamp(fp[0], 60, W - 60);
    if (cx - HALF < rowEnd[row]) {
      var other = 1 - row;
      if (cx - HALF >= rowEnd[other]) row = other;
      else if (rowEnd[other] <= rowEnd[row]) { row = other; cx = rowEnd[row] + HALF; }
      else cx = rowEnd[row] + HALF;
      cx = clamp(cx, 60, W - 60);
    }
    rowEnd[row] = cx + HALF;
    pill(ctx, cx, fp[1] - (row === 0 ? 28 : 48), f.text, f.color);
  }
  back.sort(function (a, c) { return a.pt[0] - c.pt[0]; });
  for (i = 0; i < back.length; i++) {
    var bk = back[i];
    dot(bk.pt, bk.color, r);
    var bp = SXY(rt, bk.pt[0], bk.pt[1]);
    var above = (i % 2 === 0);
    pill(ctx, clamp(bp[0] + 44, 60, W - 60), above ? bp[1] - 16 : bp[1] + 16,
         bk.text, bk.color);
  }
  return cv;
}

function drawWorker(ctx, rt, pose, kind) {
  var sx = SX(rt, pose.x), sy = SY(rt, pose.y);
  var color = KIND_COLORS[kind] || "#a855f7";
  var R0 = 11;
  if (pose.mode === "break") {
    ctx.save();
    ctx.globalAlpha = 0.9;
    ctx.beginPath();
    ctx.arc(sx, sy, R0, 0, 6.2832);
    ctx.fillStyle = "#24334f";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#c084fc";
    ctx.stroke();
    ctx.fillStyle = "#c084fc";
    ctx.font = "bold 8px Verdana, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(pose.id, sx, sy + 3);
    ctx.textAlign = "left";
    ctx.restore();
    return;
  }
  if (pose.mode === "pack") {
    ctx.beginPath();
    ctx.arc(sx, sy, R0 + 4, -Math.PI / 2, -Math.PI / 2 + (pose.progress || 0) * 6.2832);
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#38bdf8";
    ctx.stroke();
  }
  // Halo for pickers carrying a cart so they read at a glance.
  if (pose.mode === "pick") {
    ctx.beginPath();
    ctx.arc(sx, sy, R0 + 3, 0, 6.2832);
    ctx.fillStyle = "rgba(231,238,251,0.18)";
    ctx.fill();
  }
  ctx.beginPath();
  ctx.arc(sx, sy, R0, 0, 6.2832);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = 2;
  ctx.strokeStyle = pose.moving ? "#ffffff" : "#0b1220";
  ctx.stroke();
  ctx.fillStyle = "#ffffff";
  ctx.font = "bold 8px Verdana, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(pose.id.replace(/^W0?/, ""), sx, sy + 3);
  ctx.textAlign = "left";
  if ((pose.mode === "pick" || pose.mode === "replen") && pose.n > 0) {
    // Cart badge with the live order count while picking.
    var txt = (pose.mode === "pick" ? "\u25a3" + pose.n : "R");
    ctx.font = "bold 10px Verdana, sans-serif";
    var bw = ctx.measureText(txt).width + 8;
    var bx = sx + R0 - 2, by = sy + R0 - 4;
    ctx.fillStyle = "#0b1220";
    roundRect(ctx, bx, by, bw, 15, 7);
    ctx.fill();
    ctx.fillStyle = pose.mode === "pick" ? "#fbbf24" : "#fb923c";
    ctx.textAlign = "center";
    ctx.fillText(txt, bx + bw / 2, by + 11.5);
    ctx.textAlign = "left";
  }
}

function stationOf(rt, o) {
  var packs = rt.packsByStation;
  for (var s = 0; s < packs.length; s++) {
    for (var j = 0; j < packs[s].length; j++) {
      var pa = packs[s][j];
      if (pa.order === o.row && pa.outcome !== -1 &&
          pa.start <= o.pa1 && o.pa1 <= pa.end + 1e-9) return s;
    }
  }
  return -1;
}

function stagingPoint(rt) {
  var g = rt.geom;
  return [clamp(g.pack_drop[0] + 8, 2, g.width - 2), 1.6];
}

function drawFloor(ctx, rt, fs, staticCv, nowMs) {
  var g = rt.geom, k = rt.tr.k, i;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#0e1730";
  ctx.fillRect(0, 0, W, H);
  ctx.drawImage(staticCv, 0, 0, W, H);

  function R(x0, y0, x1, y1) {
    var ax = SX(rt, x0), ay = SY(rt, y0);
    var bx = SX(rt, x1), by = SY(rt, y1);
    ctx.fillRect(Math.min(ax, bx), Math.min(ay, by),
                 Math.abs(bx - ax), Math.abs(by - ay));
  }

  // Aisle-segment congestion tint (the on-floor heat map; see legend).
  var narrow = !!g.narrow;
  for (var key in fs.segOcc) {
    var parts = key.split(":"), ai = +parts[0], b = +parts[1];
    var n = fs.segOcc[key];
    var hot = narrow ? n >= 2 : n >= 3;
    var warm = narrow ? n >= 1 : n >= 2;
    if (!warm) continue;
    ctx.fillStyle = hot ? "rgba(248,113,113,0.45)" : "rgba(251,191,36,0.28)";
    R(g.aisle_x[ai] - 1.8, g.cross_y[b] + 1.5,
      g.aisle_x[ai] + 1.8, g.cross_y[b + 1] - 1.5);
  }

  // Empty slots with waiting orders: bright red on both faces.
  ctx.fillStyle = "rgba(248,113,113,0.95)";
  var off = Math.max(1.5, 0.55 * k);
  var sw = Math.max(2, 0.9 * k), sh = Math.max(1.2, 0.28 * k);
  for (i = 0; i < fs.darkActive.length; i++) {
    var sl = g.slots[fs.darkActive[i]];
    if (!sl) continue;
    var cx = SX(rt, sl[3]), cy = SY(rt, sl[4]);
    ctx.fillRect(cx - off - sw / 2 - 0.5, cy - sh / 2 - 0.5, sw + 1, sh + 1);
    ctx.fillRect(cx + off - sw / 2 - 0.5, cy - sh / 2 - 0.5, sw + 1, sh + 1);
  }
  // Pick flashes: big pulsing green diamonds, impossible to miss.
  var pulse = 0.5 + 0.5 * Math.sin(nowMs / 220);
  for (i = 0; i < fs.flashes.length; i++) {
    var fl = fs.flashes[i], s2 = g.slots[fl.slot];
    if (!s2) continue;
    var fx = SX(rt, s2[3]), fy = SY(rt, s2[4]);
    var fade = 1 - fl.age / FLASH_MIN;
    var rr = Math.max(6, 0.55 * k) * (0.7 + 0.5 * fade * pulse);
    ctx.fillStyle = "rgba(52,211,153," + (0.35 + 0.55 * fade).toFixed(3) + ")";
    ctx.beginPath();
    ctx.moveTo(fx, fy - rr);
    ctx.lineTo(fx + rr, fy);
    ctx.lineTo(fx, fy + rr);
    ctx.lineTo(fx - rr, fy);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "rgba(6,20,12,0.9)";
    ctx.fillRect(fx - 1.5, fy - 1.5, 3, 3);
  }

  // Orders riding the conveyor (packed, not yet staged).
  var stagePt = stagingPoint(rt);
  for (i = 0; i < fs.transit.length; i++) {
    var o = fs.transit[i];
    var span = Math.max(1e-6, o.staged - o.pa1);
    var q = clamp((fs.t - o.pa1) / span, 0, 1);
    var stn = rt.stations[stationOf(rt, o)] || { x: stagePt[0], y: stagePt[1] };
    var dx = lerp(stn.x, stagePt[0], q), dy = lerp(stn.y, stagePt[1], q);
    ctx.beginPath();
    ctx.arc(SX(rt, dx), SY(rt, dy) - 6, 3.5, 0, 6.2832);
    ctx.fillStyle = "#34d399";
    ctx.fill();
    ctx.lineWidth = 1;
    ctx.strokeStyle = "#0b1220";
    ctx.stroke();
  }

  // Trucks at the docks (countdown, then drive off with counts).
  var docks = g.docks || [];
  for (i = 0; i < rt.trucks.length && i < docks.length; i++) {
    drawTruck(ctx, rt, fs, i, docks[i]);
  }

  // Failed equipment flashes red around its station box.
  if (pulse > 0.4) {
    ctx.strokeStyle = "#f87171";
    ctx.lineWidth = 3;
    for (i = 0; i < fs.stations.length; i++) {
      if (!fs.stations[i].down) continue;
      var sn = rt.stations[i];
      var ex = SX(rt, sn.x), ey = SY(rt, sn.y);
      ctx.strokeRect(ex - 15, ey - 15, 30, 30);
    }
    if (fs.convDown) {
      ctx.strokeStyle = "#f87171";
      ctx.lineWidth = 3;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      ctx.moveTo(SX(rt, g.pack_drop[0]), SY(rt, g.pack_drop[1]) - 6);
      ctx.lineTo(SX(rt, g.width - 2), SY(rt, 1.0) - 6);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }

  // Workers move above everything else.
  for (i = 0; i < fs.poses.length; i++) {
    drawWorker(ctx, rt, fs.poses[i], rt.workers[i].kind);
  }

  if (fs.t >= rt.shiftEnd) {
    ctx.fillStyle = "rgba(234,88,12,0.05)";
    ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = "#fb923c";
    ctx.lineWidth = 3;
    ctx.strokeRect(2, 2, W - 4, H - 4);
  }
}

function drawTruck(ctx, rt, fs, ti, dock) {
  var tr = rt.trucks[ti];
  var k = rt.tr.k;
  var bx = SX(rt, dock[1]), by = SY(rt, -4.0);
  var dt = fs.t - tr.departs;
  ctx.textAlign = "center";
  var tw = Math.max(44, 5.2 * k), th = 20;
  if (dt < 0) {
    // Parked at the door: countdown.
    var mins = Math.ceil(-dt);
    var urgent = mins <= 20;
    ctx.fillStyle = urgent ? "#3a2408" : "#1c2a4b";
    ctx.strokeStyle = urgent ? "#fbbf24" : "#5b6f93";
    ctx.lineWidth = urgent ? 2.2 : 1.4;
    roundRect(ctx, bx - tw / 2, by - th / 2, tw, th, 5);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#e7eefb";
    ctx.font = "bold 11px Verdana, sans-serif";
    ctx.fillText(tr.id, bx, by + 4);
    ctx.fillStyle = urgent ? "#fbbf24" : "#9db0cf";
    ctx.font = "bold 11px Verdana, sans-serif";
    ctx.fillText(mins + "m", bx, by + 30);
  } else if (dt < DRIVE_MIN) {
    // Driving off (downwards, off the apron) with the manifest.
    var off = dt * 30, alpha = 1 - dt / DRIVE_MIN;
    ctx.save();
    ctx.globalAlpha = Math.max(0.2, alpha);
    ctx.fillStyle = "#0f2c1f";
    ctx.strokeStyle = "#34d399";
    ctx.lineWidth = 2;
    roundRect(ctx, bx - tw / 2, by - th / 2 + off, tw, th, 5);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = "#e7eefb";
    ctx.font = "bold 11px Verdana, sans-serif";
    ctx.fillText(tr.id + " +" + tr.shipped, bx, by + 4 + off);
    ctx.restore();
    ctx.fillStyle = "#5b6f93";
    ctx.font = "10px Verdana, sans-serif";
    ctx.fillText("+" + tr.shipped + (tr.late ? " \u00b7 " + tr.late + " late" : ""), bx, by + 30);
  } else {
    ctx.fillStyle = "#5b6f93";
    ctx.font = "10px Verdana, sans-serif";
    ctx.fillText(tr.id + " +" + tr.shipped + (tr.late ? " \u00b7 " + tr.late + " late" : ""), bx, by + 30);
  }
  ctx.textAlign = "left";
}

/* ------------------------------------------------------------------ */
/* Mount: toolbar, floors, HUD, timeline, main loop.                 */
/* ------------------------------------------------------------------ */

function toggleLabFocus(container, fi) {
  // One floor full width; clicking again (or Esc) returns to side by side.
  if (typeof container === "string") container = document.querySelector(container);
  var floorsDiv = container.querySelector(".op-floors");
  if (!floorsDiv) return;
  var cur = floorsDiv.getAttribute("data-focus");
  var want = "f" + fi;
  if (cur === want) {
    floorsDiv.removeAttribute("data-focus");
  } else {
    floorsDiv.setAttribute("data-focus", want);
  }
  syncLabFocusButtons(floorsDiv);
  var only = floorsDiv.getAttribute("data-focus");
  Array.prototype.forEach.call(
    floorsDiv.querySelectorAll(".op-floor"), function (box, i) {
      box.style.display = (!only || only === "f" + i) ? "" : "none";
    });
}

function syncLabFocusButtons(floorsDiv) {
  var only = floorsDiv.getAttribute("data-focus");
  Array.prototype.forEach.call(
    floorsDiv.querySelectorAll(".op-focus-btn"), function (btn, i) {
      var active = !!only && only === "f" + i;
      btn.textContent = active ? "Side by side" : "Focus";
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
}

function clearLabFocus(container) {
  if (typeof container === "string") container = document.querySelector(container);
  var floorsDiv = container && container.querySelector(".op-floors");
  if (!floorsDiv || !floorsDiv.getAttribute("data-focus")) return false;
  floorsDiv.removeAttribute("data-focus");
  syncLabFocusButtons(floorsDiv);
  Array.prototype.forEach.call(
    floorsDiv.querySelectorAll(".op-floor"), function (box) {
      box.style.display = "";
    });
  return true;
}

var mounts = [];
var FLOOR_COLORS = ["#38bdf8", "#fb923c", "#34d399"];

function el(tag, cls, html) {
  var e = document.createElement(tag);
  if (cls) e.className = cls;
  if (html !== undefined) e.innerHTML = html;
  return e;
}

function setupCanvas(canvas, lw, lh) {
  var dpr = Math.min(2, global.devicePixelRatio || 1);
  canvas.width = Math.round(lw * dpr);
  canvas.height = Math.round(lh * dpr);
  var ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return ctx;
}

function mount(container, payloads, opts) {
  opts = opts || {};
  if (typeof container === "string") container = document.querySelector(container);
  var rts = payloads.map(preprocess);
  var horizon = 0, shiftEnd = 510;
  var ri;
  for (ri = 0; ri < rts.length; ri++) {
    horizon = Math.max(horizon, rts[ri].horizon);
    shiftEnd = rts[ri].shiftEnd;
  }
  var speed = +opts.speed || 15;
  if (SPEEDS.indexOf(speed) < 0) speed = 15;
  var S = {
    t: clamp(+opts.t || 0, 0, horizon),
    playing: !!opts.play,
    speed: speed,
    listeners: [],
    destroyed: false,
    lastHud: []
  };

  container.innerHTML = "";
  var root = el("div", "op-root");
  if (opts.lab) root.className += " lab-mode";
  container.appendChild(root);

  var bar = el("div", "op-toolbar");
  root.appendChild(bar);
  var playBtn = el("button", null, "Pause");
  playBtn.type = "button";
  bar.appendChild(playBtn);
  var backBtn = el("button", null, "\u22121 min"); backBtn.type = "button";
  var fwdBtn = el("button", null, "+1 min"); fwdBtn.type = "button";
  bar.appendChild(backBtn); bar.appendChild(fwdBtn);
  var scrubWrap = el("div", "op-scrub-wrap");
  var scrub = document.createElement("input");
  scrub.type = "range"; scrub.min = "0"; scrub.max = String(horizon); scrub.step = "0.5";
  scrub.value = String(S.t);
  scrub.setAttribute("aria-label", "time scrubber (simulated minutes)");
  scrubWrap.appendChild(scrub);
  bar.appendChild(scrubWrap);
  var clock = el("span", "op-clock", fmtClock(S.t) + "  (t=" + S.t.toFixed(1) + ")");
  bar.appendChild(clock);
  bar.appendChild(el("span", "op-note", "speed"));
  var spdBtns = SPEEDS.map(function (v) {
    var b = el("button", null, String(v));
    b.type = "button";
    b.setAttribute("aria-pressed", v === S.speed ? "true" : "false");
    b.title = v + " simulated minutes per second";
    b.addEventListener("click", function () { setSpeed(v); });
    bar.appendChild(b);
    return b;
  });
  function setSpeed(v) {
    S.speed = v;
    spdBtns.forEach(function (b, i) {
      b.setAttribute("aria-pressed", SPEEDS[i] === v ? "true" : "false");
    });
  }

  var floorsDiv = el("div", "op-floors");
  root.appendChild(floorsDiv);
  var floors = rts.map(function (rt, fi) {
    var box = el("div", "op-floor");
    floorsDiv.appendChild(box);
    var head = el("div", "op-floor-head");
    box.appendChild(head);
    var h3 = el("h3", null, esc(rt.payload.label || ("floor " + (fi + 1))));
    h3.style.borderLeft = "4px solid " + FLOOR_COLORS[fi % FLOOR_COLORS.length];
    h3.style.paddingLeft = "6px";
    head.appendChild(h3);
    var lead = el("span", "op-lead", "");
    lead.style.display = "none";
    head.appendChild(lead);
    if (opts.lab) {
      // FloorLab focus: one floor full width, Esc (or the button) restores.
      var focusBtn = el("button", "op-focus-btn", "Focus");
      focusBtn.type = "button";
      focusBtn.title = "Show this floor full width (Esc returns to side by side)";
      focusBtn.setAttribute("aria-label", "Focus this floor full width");
      (function (btn, idx) {
        btn.addEventListener("click", function () { toggleLabFocus(container, idx); });
      })(focusBtn, fi);
      head.appendChild(focusBtn);
    }

    // Scoreboard directly under the floor title, live with the clock.
    // FloorLab shows one board per floor (On time / Late / Waiting /
    // Walking km / Cost per order); every other caller keeps the v2 tiles.
    var tiles = el("div", "op-tiles");
    box.appendChild(tiles);
    var vOn, vLate, vRisk, vStaged, vCost, labTiles = null;
    if (opts.lab) {
      labTiles = {};
      [["on", "ON TIME"], ["late", "LATE"], ["wait", "WAITING"],
       ["walk", "WALKING km"], ["cpo", "COST/ORDER"]].forEach(function (def) {
        var d = el("div", "op-tile lab-live-tile",
          "<div class=\"op-tile-lab\">" + esc(def[1]) + "</div>" +
          "<div class=\"op-tile-val\" data-lab-tile=\"" + def[0] + "\">\u2014</div>");
        d.setAttribute("data-tile", def[0]);
        tiles.appendChild(d);
        labTiles[def[0]] = d;
      });
    } else {
      (function () {
        function tile(cls, label) {
          var d = el("div", "op-tile " + cls,
            "<div class=\"op-tile-lab\">" + esc(label) + "</div>" +
            "<div class=\"op-tile-val\">0</div>");
          tiles.appendChild(d);
          return d.querySelector(".op-tile-val");
        }
        vOn = tile("ot", "ON TIME"); vLate = tile("late", "LATE");
        vRisk = tile("risk", "AT RISK"); vStaged = tile("", "STAGED");
        vCost = tile("cost", "COST SO FAR");
      })();
    }

    var sub = el("div", "op-sub", "");
    box.appendChild(sub);

    // One card per truck: countdown bar while loading, manifest after.
    var truckDiv = el("div", "op-trucks");
    box.appendChild(truckDiv);
    var truckCards = rt.trucks.map(function (tr) {
      var card = el("div", "op-truck",
        "<div class=\"op-truck-top\"><span>" + esc(tr.id) + "</span>" +
        "<span class=\"op-truck-clock\">" + esc(fmtClock(tr.departs)) + "</span></div>" +
        "<div class=\"op-truck-sub\"></div>" +
        "<div class=\"op-bar\"><span></span></div>");
      truckDiv.appendChild(card);
      return {
        card: card,
        sub: card.querySelector(".op-truck-sub"),
        bar: card.querySelector(".op-bar > span")
      };
    });

    // Equipment state in plain words (FloorLab) or per-unit chips (v2).
    var equipDiv = el("div", "op-equip");
    box.appendChild(equipDiv);
    var equipNames, chips, labEquip = null;
    if (opts.lab) {
      equipDiv.setAttribute("role", "status");
      labEquip = {};
      [["pack", "Packing stations: all working"], ["conv", "Conveyor: running"]].forEach(function (def) {
        var c = el("span", "op-chip", esc(def[1]));
        equipDiv.appendChild(c);
        labEquip[def[0]] = c;
      });
      equipNames = [];
      chips = [];
    } else {
      equipNames = rt.stations.map(function (s) { return s.id; }).concat(["C1"]);
      chips = equipNames.map(function (name) {
        var c = el("span", "op-chip", esc(name));
        equipDiv.appendChild(c);
        return c;
      });
    }

    var canvas = document.createElement("canvas");
    canvas.className = "op-canvas";
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", "animated distribution-centre floor");
    box.appendChild(canvas);
    var ctx = setupCanvas(canvas, W, H);
    var staticCv = renderStatic(rt);
    return {
      rt: rt, box: box, lead: lead, ctx: ctx, staticCv: staticCv,
      vOn: vOn, vLate: vLate, vRisk: vRisk, vStaged: vStaged, vCost: vCost,
      labTiles: labTiles, labEquip: labEquip,
      sub: sub, truckCards: truckCards, chips: chips, equipNames: equipNames,
      fs: null
    };
  });

  var tl = el("div", "op-timeline");
  root.appendChild(tl);
  tl.appendChild(el("h4", null, "Waiting / staged over time (per floor) \u00b7 truck departures \u00b7 equipment down"));
  var tlCanvas = document.createElement("canvas");
  tl.appendChild(tlCanvas);
  var tlLegend = el("div", "op-tl-legend");
  tl.appendChild(tlLegend);
  rts.forEach(function (rt, fi) {
    var item = el("span", "op-tl-item",
      "<span class=\"op-swatch\" style=\"background:" +
      FLOOR_COLORS[fi % FLOOR_COLORS.length] + "\"></span>" + esc(ellipsize(rt.payload.label || ("floor " + (fi + 1)), 64)));
    item.title = rt.payload.label || ("floor " + (fi + 1));
    tlLegend.appendChild(item);
  });
  var TL_W = 940, ROW_H = 52, TL_H = 30 + ROW_H * rts.length;
  var tlCtx = setupCanvas(tlCanvas, TL_W, TL_H);

  root.appendChild(el("div", "op-legend",
    "<span><span class=\"op-swatch\" style=\"background:#34d399\"></span>pick flash = slot just picked</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#f87171\"></span>red slot = empty while orders wait</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#fbbf24\"></span>amber aisle = 2+ pickers (3+ red)</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#3b82f6\"></span>picker</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#22c55e\"></span>packer</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#a855f7\"></span>flex</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#fbbf24\"></span>\u25a3n = cart order count</span>" +
    "<span class=\"op-note\">space = play/pause \u00b7 \u2190/\u2192 = \u00b11 min</span>"));

  function fireTime() {
    for (var i = 0; i < S.listeners.length; i++) {
      try { S.listeners[i](S.t); } catch (e) { /* listeners must not stop the clock */ }
    }
  }

  function hudText(fi, fs, rt) {
    var pct = fs.done > 0 ? (100 * fs.onTime / fs.done).toFixed(1) + "%" : "\u2014";
    return [fmtClock(S.t), String(fs.onTime), String(fs.late),
            String(fs.atRisk), String(fs.staged), fmtMoney(fs.cost), pct,
            String(fs.waiting), String(fs.packq), String(fs.picking)];
  }

  function updateHud(f, fi, nowMs) {
    var rt = f.rt, fs = f.fs;
    var hud = hudText(fi, fs, rt);
    var prev = S.lastHud[fi];
    var changed = !prev || prev.join("|") !== hud.join("|");
    if (changed && !f.labTiles) {
      f.vOn.textContent = hud[1];
      f.vLate.textContent = hud[2];
      f.vRisk.textContent = hud[3];
      f.vStaged.textContent = hud[4];
      f.vCost.textContent = hud[5];
      var active = fs.poses.filter(function (pz) {
        return pz.mode === "pick" || pz.mode === "replen" || pz.mode === "pack";
      }).length;
      var ot = S.t >= rt.shiftEnd
        ? " <span class=\"ot-flag\">OVERTIME</span>"
        : (S.t >= rt.shiftEnd - 30 ? " <span class=\"ot-flag\">OT in " +
            Math.ceil(rt.shiftEnd - S.t) + "m</span>" : "");
      f.sub.innerHTML = "clock <b>" + esc(hud[0]) + "</b> \u00b7 waiting <b>" + esc(hud[7]) +
        "</b> \u00b7 pack queue <b>" + esc(hud[8]) + "</b> \u00b7 crew active <b>" + active +
        "/" + fs.poses.length + "</b> \u00b7 on-time <b>" + esc(hud[6]) + "</b>" + ot;
      S.lastHud[fi] = hud;
    }
    // Truck cards.
    for (var i = 0; i < rt.trucks.length && i < f.truckCards.length; i++) {
      var tr = rt.trucks[i], card = f.truckCards[i];
      var dt = S.t - tr.departs;
      var cls = "op-truck", sub, frac;
      if (dt < 0) {
        var mins = Math.ceil(-dt);
        var toCut = Math.ceil(tr.cutoff - S.t);
        sub = mins + "m" + (toCut > 0 ? " \u00b7 cut " + toCut + "m" : " \u00b7 CUT OFF");
        frac = clamp(1 + dt / Math.max(1, tr.departs), 0, 1);
        if (mins <= 20) cls += " soon";
      } else {
        sub = "+" + tr.shipped +
          (tr.late ? " \u00b7 " + tr.late + " late" : " \u00b7 on time") +
          (tr.next ? " \u00b7 " + tr.next + " nxt" : "");
        frac = 1;
        cls += " gone";
      }
      if (card.card.className !== cls) card.card.className = cls;
      if (card.sub.textContent !== sub) card.sub.textContent = sub;
      var pctW = (100 * frac).toFixed(1) + "%";
      if (card.bar.style.width !== pctW) card.bar.style.width = pctW;
    }
    // Equipment state: plain sentences on FloorLab, per-unit chips elsewhere.
    if (f.labEquip) {
      var downStations = [];
      for (var ds = 0; ds < fs.stations.length; ds++) {
        if (fs.stations[ds].down) {
          downStations.push({ id: fs.stations[ds].id,
                              left: Math.ceil(fs.stations[ds].left) });
        }
      }
      var packTxt = downStations.length
        ? "Packing stations: " + downStations.map(function (d) {
            return d.id + " DOWN \u2014 back in " + d.left + " min";
          }).join("; ")
        : "Packing stations: all working";
      if (f.labEquip.pack.textContent !== packTxt) {
        f.labEquip.pack.textContent = packTxt;
      }
      f.labEquip.pack.className = "op-chip" + (downStations.length ? " down" : "");
      var convTxt = fs.convDown
        ? "Conveyor: DOWN \u2014 back in " + Math.ceil(fs.convLeft) + " min"
        : "Conveyor: running";
      if (f.labEquip.conv.textContent !== convTxt) {
        f.labEquip.conv.textContent = convTxt;
      }
      f.labEquip.conv.className = "op-chip" + (fs.convDown ? " down" : "");
      var pulse = 0.5 + 0.5 * Math.sin(nowMs / 220);
      f.labEquip.pack.style.opacity =
        (downStations.length && pulse <= 0.4) ? "0.55" : "1";
      f.labEquip.conv.style.opacity =
        (fs.convDown && pulse <= 0.4) ? "0.55" : "1";
      return;
    }
    var pulse = 0.5 + 0.5 * Math.sin(nowMs / 220);
    for (var s = 0; s < f.equipNames.length; s++) {
      var name = f.equipNames[s];
      var left = downLeft(rt, name, S.t);
      var down = left > 0;
      var txt = down ? name + " DOWN " + Math.ceil(left) + "m" : name + " up";
      var chip = f.chips[s];
      if (chip.textContent !== txt) chip.textContent = txt;
      var want = "op-chip" + (down ? " down" : "");
      if (chip.className !== want) chip.className = want;
      chip.style.opacity = down && pulse <= 0.4 ? "0.55" : "1";
    }
  }

  function render(nowMs) {
    var fi, f;
    var onTimes = floors.map(function (fl) { return fl.fs ? fl.fs.onTime : 0; });
    for (fi = 0; fi < floors.length; fi++) {
      f = floors[fi];
      f.fs = floorState(f.rt, S.t);
      drawFloor(f.ctx, f.rt, f.fs, f.staticCv, nowMs);
      updateHud(f, fi, nowMs);
      if (floors.length > 1) {
        var others = onTimes.filter(function (_, j) { return j !== fi; });
        var best = Math.max.apply(null, others);
        if (f.fs.onTime > best) {
          f.lead.textContent = "+" + (f.fs.onTime - best) + " on time";
          f.lead.style.display = "";
        } else {
          f.lead.style.display = "none";
        }
      }
    }
    drawTimeline();
    clock.textContent = fmtClock(S.t) + "  (t=" + S.t.toFixed(1) + ")";
    if (document.activeElement !== scrub) scrub.value = String(S.t);
    fireTime();
  }

  function drawTimeline() {
    var ctx = tlCtx;
    ctx.clearRect(0, 0, TL_W, TL_H);
    var ML = 148, MR = 12, MT = 8;
    function X(mm) { return ML + (TL_W - ML - MR) * clamp(mm, 0, horizon) / Math.max(1, horizon); }
    ctx.fillStyle = "#0e1730";
    ctx.fillRect(0, 0, TL_W, TL_H);
    var fi, m, k;
    for (fi = 0; fi < rts.length; fi++) {
      var rt = rts[fi], y1 = MT + fi * ROW_H;
      var series = rt.payload.series || {};
      var wt = series.waiting || [], sg = series.staged || [];
      var maxW = 1;
      for (k = 0; k < wt.length; k++) maxW = Math.max(maxW, wt[k], sg[k] || 0);
      ctx.lineWidth = 1.6;
      ctx.strokeStyle = FLOOR_COLORS[fi % FLOOR_COLORS.length];
      ctx.beginPath();
      for (k = 0; k < wt.length; k++) {
        var px = X(k), py = y1 + (ROW_H - 16) * (1 - wt[k] / maxW) + 2;
        if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.stroke();
      ctx.strokeStyle = "#34d399";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      for (k = 0; k < sg.length; k++) {
        var qx = X(k), qy = y1 + (ROW_H - 16) * (1 - sg[k] / maxW) + 2;
        if (k === 0) ctx.moveTo(qx, qy); else ctx.lineTo(qx, qy);
      }
      ctx.stroke();
      ctx.lineWidth = 1;
      ctx.fillStyle = "#9db0cf";
      ctx.font = "11px Verdana, sans-serif";
      ctx.fillText(rt.payload.label || ("floor " + (fi + 1)), 2, y1 + 14);
      ctx.fillStyle = "#5b6f93";
      ctx.fillText(String(maxW), 2, y1 + 26);
      // Truck departures.
      for (var d = 0; d < rt.trucks.length; d++) {
        var dx = X(rt.trucks[d].departs);
        ctx.fillStyle = "#f87171";
        ctx.beginPath();
        ctx.moveTo(dx, y1 + ROW_H - 14);
        ctx.lineTo(dx - 4, y1 + ROW_H - 8);
        ctx.lineTo(dx + 4, y1 + ROW_H - 8);
        ctx.closePath();
        ctx.fill();
      }
      // Equipment-down markers.
      for (var eq in rt.equip) {
        var ivs = rt.equip[eq] || [];
        for (var v = 0; v < ivs.length; v++) {
          ctx.fillStyle = eq === "C1" ? "#f87171" : "#93a3b8";
          ctx.fillRect(X(ivs[v][0]) - 2, y1 + ROW_H - 11, 5, 5);
        }
      }
    }
    ctx.fillStyle = "#9db0cf";
    ctx.font = "9px Verdana, sans-serif";
    for (var tick = 0; tick <= horizon; tick += 60) {
      ctx.fillRect(X(tick), TL_H - 14, 1, 4);
      var lab = fmtClock(tick);
      if (X(tick) + 14 > TL_W - 2) {
        ctx.textAlign = "right";
        ctx.fillText(lab, X(tick) + 2, TL_H - 2);
        ctx.textAlign = "left";
      } else {
        ctx.fillText(lab, X(tick) - 12, TL_H - 2);
      }
    }
    var sx = X(shiftEnd);
    ctx.strokeStyle = "#5b6f93";
    ctx.setLineDash([4, 3]);
    ctx.beginPath(); ctx.moveTo(sx, 0); ctx.lineTo(sx, TL_H - 12); ctx.stroke();
    ctx.setLineDash([]);
    var cx = X(S.t);
    ctx.strokeStyle = "#f87171";
    ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.moveTo(cx, 0); ctx.lineTo(cx, TL_H - 12); ctx.stroke();
    ctx.lineWidth = 1;
  }

  function play() {
    if (S.t >= horizon) S.t = 0;
    if (!S.playing) { S.playing = true; playBtn.textContent = "Pause"; }
  }
  function pause() {
    if (S.playing) { S.playing = false; playBtn.textContent = "Play"; }
  }
  function seek(m) {
    S.t = clamp(+m || 0, 0, horizon);
    render(performance.now());
  }
  playBtn.addEventListener("click", function () { if (S.playing) pause(); else play(); });
  backBtn.addEventListener("click", function () { seek(S.t - 1); });
  fwdBtn.addEventListener("click", function () { seek(S.t + 1); });
  scrub.addEventListener("input", function () { seek(+scrub.value); });

  function onKey(ev) {
    if (S.destroyed) return;
    if (ev.key === "Escape") { clearLabFocus(container); return; }
    var tag = (ev.target && ev.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "BUTTON") return;
    if (ev.code === "Space") { ev.preventDefault(); if (S.playing) pause(); else play(); }
    else if (ev.key === "ArrowLeft") { seek(S.t - 1); }
    else if (ev.key === "ArrowRight") { seek(S.t + 1); }
  }
  document.addEventListener("keydown", onKey);

  function debugState(t, floorIdx) {
    var fi = clamp(floorIdx || 0, 0, floors.length - 1);
    var rt = rts[fi];
    var tt = clamp(+t || 0, 0, horizon);
    var fs = floorState(rt, tt);
    var buckets = { not_arrived: 0, waiting: 0, picking: 0, packq: 0, staged: 0, done: 0 };
    for (var i = 0; i < rt.orders.length; i++) {
      var st = orderState(rt.orders[i], tt);
      if (st === "shipped") st = "done";
      buckets[st]++;
    }
    return {
      t: tt, label: rt.payload.label,
      geom: { width: rt.geom.width, depth: rt.geom.depth,
              aisle_x: rt.geom.aisle_x, cross_y: rt.geom.cross_y },
      counters: {
        done: fs.done, on_time: fs.onTime, late: fs.late, next_day: fs.next,
        waiting: fs.waiting, packq: fs.packq, picking: fs.picking,
        staged: fs.staged, at_risk: fs.atRisk, cost: fs.cost
      },
      orders: buckets,
      workers: fs.poses.map(function (pz) {
        return { id: pz.id, mode: pz.mode, x: pz.x, y: pz.y,
                 on_floor: pz.x >= -0.5 && pz.x <= rt.geom.width + 0.5 &&
                           pz.y >= -0.5 && pz.y <= rt.geom.depth + 0.5,
                 on_network: onNetwork(rt, pz.x, pz.y) };
      }),
      trucks: rt.trucks.map(function (tr) {
        return { id: tr.id, departs: tr.departs,
                 state: tt < tr.departs ? "loading" : (tt < tr.departs + DRIVE_MIN ? "departing" : "gone"),
                 shipped: tt < tr.departs ? 0 : tr.shipped, late: tr.late };
      }),
      equip: fs.stations.map(function (s) { return { id: s.id, down: s.down }; })
        .concat([{ id: "C1", down: fs.convDown }])
    };
  }

  function destroy() {
    S.destroyed = true;
    cancelAnimationFrame(raf);
    document.removeEventListener("keydown", onKey);
    var i = mounts.indexOf(ctl);
    if (i >= 0) mounts.splice(i, 1);
    container.innerHTML = "";
  }

  var ctl = {
    play: play, pause: pause, seek: seek, setSpeed: setSpeed,
    getTime: function () { return S.t; },
    isPlaying: function () { return S.playing; },
    on: function (name, cb) {
      if (name === "time" && typeof cb === "function") S.listeners.push(cb);
    },
    debugState: debugState,
    destroy: destroy
  };

  var lastTs = 0, lastStill = 0, raf = 0;
  function step(ts) {
    if (S.destroyed) return;
    if (S.playing) {
      if (!lastTs) lastTs = ts;
      var dt = Math.min(0.25, (ts - lastTs) / 1000);
      lastTs = ts;
      S.t += S.speed * dt;
      if (S.t >= horizon) { S.t = horizon; pause(); }
      render(ts);
    } else {
      lastTs = 0;
      if (ts - lastStill > 200) { lastStill = ts; render(ts); }
    }
    raf = requestAnimationFrame(step);
  }

  playBtn.textContent = S.playing ? "Pause" : "Play";
  S.lastHud = [];
  render(performance.now());
  raf = requestAnimationFrame(step);
  mounts.push(ctl);
  return ctl;
}

global.OpsDCFloor = {
  mount: mount,
  debugState: function (t, floorIdx) {
    if (!mounts.length) throw new Error("OpsDCFloor: nothing mounted");
    return mounts[0].debugState(t, floorIdx);
  },
  version: "dc-anim-2"
};

})(typeof window !== "undefined" ? window : this);

/* FloorLab overlays (LAB-UI, v3): walking trails, whole-day heat map,
 * best-seller shading with a draggable edge, draggable zone boundaries,
 * area labels, plain-words tooltips and a one-meaning-per-color legend.
 *
 * Activates only when `mount(container, payloads, {lab: {...}})` gets the
 * `lab` option; every other caller (the DC floor tab, standalone DC
 * replays) is delegated to the original mount untouched.
 *
 * asymmetries vs the base renderer, all confined to the overlay canvas:
 * - pink is used ONLY for the best-seller area; white dashes ONLY for
 *   zone boundaries; the amber->orange aisle wash means foot traffic only;
 *   green diamonds/dots mean fresh completed work (pick flash at a slot,
 *   packed order riding the conveyor); red slot pairs mean an empty shelf
 *   with orders waiting. Worker badges keep the base blue/green/violet.
 */
(function (global) {
"use strict";
if (!global.OpsDCFloor || typeof global.OpsDCFloor.mount !== "function") return;
var baseMount = global.OpsDCFloor.mount;

var LW = 960, LH = 500;
var LPLAN = { x: 8, y: 8, w: 944, h: 484 };
var LY_MIN = -8, LY_TOP_PAD = 4;
var TRAIL_MIN = 5;             // walking trails: each picker's last minutes
var BEST_MAX = 0.6;            // draggable edge clamps to 0..60%
var KIND_COLORS = { picker: "#3b82f6", packer: "#22c55e", flex: "#a855f7" };
var KIND_NAME = { picker: "Picker", packer: "Packer", flex: "Flex worker" };

function clamp(v, lo, hi) { return v < lo ? lo : (v > hi ? hi : v); }
function lerp(a, b, p) { return a + (b - a) * p; }
function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function fmtClock(m) {
  var total = 6 * 60 + Math.floor(m);
  var h = Math.floor(total / 60) % 24, mm = total % 60;
  return (h < 10 ? "0" + h : "" + h) + ":" + (mm < 10 ? "0" + mm : "" + mm);
}

function labTransform(g) {
  var yTop = g.depth + LY_TOP_PAD;
  var spanY = yTop - LY_MIN;
  var k = Math.min(LPLAN.w / g.width, LPLAN.h / spanY);
  return { k: k, ox: LPLAN.x + (LPLAN.w - g.width * k) / 2,
           oy: LPLAN.y + (LPLAN.h - spanY * k) / 2, yTop: yTop };
}
function LSX(tr, x) { return tr.ox + x * tr.k; }
function LSY(tr, y) { return tr.oy + (tr.yTop - y) * tr.k; }

function floorLabOf(lab, i) {
  var arr = (lab && lab.floors) || [];
  return arr[i] || {};
}

function buildIndex(payload) {
  var tasks = [], wi, i;
  var nW = (payload.workers || []).length;
  for (wi = 0; wi < nW; wi++) tasks.push({ paths: [], packs: [] });
  var picks = payload.picks || [];
  for (i = 0; i < picks.length; i++) {
    var pk = picks[i];
    if (pk[0] >= 0 && pk[0] < nW) tasks[pk[0]].paths.push(pk[4]);
  }
  var repl = payload.replen || [];
  for (i = 0; i < repl.length; i++) {
    var rp = repl[i];
    if (rp[0] >= 0 && rp[0] < nW) tasks[rp[0]].paths.push(rp[4]);
  }
  var packs = payload.packs || [];
  var packTasks = [];
  for (i = 0; i < packs.length; i++) {
    var pa = packs[i];
    packTasks.push({ wi: pa[0], start: pa[1], end: pa[2],
                     station: pa[3], order: pa[4] });
  }
  packTasks.sort(function (a, b) { return a.start - b.start; });
  var byWorker = [];
  for (wi = 0; wi < nW; wi++) byWorker.push([]);
  for (i = 0; i < packTasks.length; i++) {
    if (packTasks[i].wi >= 0 && packTasks[i].wi < nW) byWorker[packTasks[i].wi].push(packTasks[i]);
  }
  var slots = {};
  var sl = (payload.layout || {}).slots || [];
  for (i = 0; i < sl.length; i++) slots[sl[i][0]] = sl[i];
  return { tasks: tasks, packByWorker: byWorker, slots: slots };
}

function interpPt(path, t) {
  var n = path.length;
  if (!n) return null;
  if (t <= path[0][0]) return { x: path[0][1], y: path[0][2] };
  if (t >= path[n - 1][0]) {
    var last = path[n - 1];
    return { x: last[1], y: last[2] };
  }
  var lo = 0, hi = n - 1;
  while (lo + 1 < hi) {
    var mid = (lo + hi) >> 1;
    if (path[mid][0] <= t) lo = mid; else hi = mid;
  }
  var a = path[lo], c = path[hi], span = c[0] - a[0];
  if (span <= 1e-9) return { x: a[1], y: a[2] };
  var q = (t - a[0]) / span;
  return { x: lerp(a[1], c[1], q), y: lerp(a[2], c[2], q) };
}

function taskAt(paths, t) {
  // paths are timed polylines; a path is "active" while t is inside it.
  for (var i = paths.length - 1; i >= 0; i--) {
    var p = paths[i];
    if (p.length && p[0][0] <= t && t <= p[p.length - 1][0]) return p;
  }
  return null;
}

function workerPose(payload, idx, wi, t) {
  var g = payload.layout;
  var act = taskAt(idx.tasks[wi].paths, t);
  if (act) {
    var pos = interpPt(act, t);
    return { x: pos.x, y: pos.y, mode: "walk" };
  }
  var pts = idx.packByWorker[wi];
  for (var i = pts.length - 1; i >= 0; i--) {
    if (pts[i].start <= t && t < pts[i].end) {
      var stn = (g.stations || [])[pts[i].station] || [null, 0, 0];
      var dur = Math.max(1e-6, pts[i].end - pts[i].start);
      return { x: stn[1], y: stn[2], mode: "pack",
               station: pts[i].station, progress: (t - pts[i].start) / dur };
    }
    if (pts[i].start <= t) break;
  }
  var brs = payload.breaks || [];
  for (var b = 0; b < brs.length; b++) {
    if (brs[b][0] === wi && brs[b][1] <= t && t < brs[b][2]) {
      var br = g.break_room || [0.5, g.depth - 0.5];
      return { x: br[0], y: br[1], mode: "break" };
    }
  }
  var x = 0.8 + ((wi * 2.7) % Math.max(1, g.width - 1.6));
  var y = g.cross_y[0] + (wi % 2 ? 0.7 : -0.7);
  return { x: x, y: y, mode: "idle" };
}

function inDown(equip, name, t) {
  var ivs = (equip || {})[name] || [];
  for (var i = 0; i < ivs.length; i++) {
    if (t >= ivs[i][0] && t < ivs[i][1]) return ivs[i][1] - t;
  }
  return 0;
}

function labLegendHtml() {
  return "" +
  "<span><span class=\"op-swatch\" style=\"background:#3b82f6;border-radius:3px\"></span>blue badge = picker (number = cart orders)</span>" +
  "<span><span class=\"op-swatch\" style=\"background:#22c55e;border-radius:3px\"></span>green badge = packer</span>" +
  "<span><span class=\"op-swatch\" style=\"background:#a855f7;border-radius:3px\"></span>violet badge = flex worker</span>" +
  "<span><span class=\"op-swatch\" style=\"background:#34d399;transform:rotate(45deg);border-radius:2px\"></span>green diamond = slot just picked</span>" +
  "<span><span class=\"op-swatch\" style=\"background:#f87171;border-radius:2px\"></span>red slot = empty shelf, orders waiting</span>" +
  "<span><span class=\"op-swatch\" style=\"background:linear-gradient(90deg,#fbbf24,#ea580c);border-radius:2px\"></span>aisle wash = foot traffic (darker = more walking)</span>" +
  "<span><span class=\"op-swatch lab-pink\" style=\"border-radius:2px\"></span>pink wash = best-seller area (drag the ★ edge)</span>" +
  "<span><span class=\"op-swatch lab-dash\"></span>white dashed line = zone boundary (drag to move, × removes)</span>" +
  "<span class=\"op-note\">hover anything for details &middot; space = play/pause</span>";
}

function enhance(container, payloads, ctl, lab) {
  var boxes = Array.prototype.slice.call(
    container.querySelectorAll(".op-floor"));
  // Offer only the FloorLab speeds: 5 / 15 / 30 sim-min per second.
  Array.prototype.forEach.call(
    container.querySelectorAll(".op-toolbar button"), function (b) {
      var txt = (b.textContent || "").trim();
      if (txt === "1" || txt === "60") b.style.display = "none";
    });
  var legend = container.querySelector(".op-legend");
  if (legend) legend.innerHTML = labLegendHtml();

  var state = { showHeat: lab.showHeat !== false, showTrails: lab.showTrails !== false,
                floors: lab.floors || [], t: 0, drag: null, lastDrawn: -1 };
  ctl.labState = state;
  ctl.lab = {
    setHeat: function (v) { state.showHeat = !!v; state.lastDrawn = -1; },
    setTrails: function (v) { state.showTrails = !!v; state.lastDrawn = -1; },
    setFloors: function (f) { state.floors = f || []; state.lastDrawn = -1; },
    getTime: function () { return ctl.getTime(); }
  };

  var overlays = boxes.map(function (box, fi) {
    var payload = payloads[fi];
    var canvas = box.querySelector("canvas.op-canvas");
    if (!canvas) return null;
    var wrap = document.createElement("div");
    wrap.className = "lab-wrap";
    canvas.parentNode.insertBefore(wrap, canvas);
    wrap.appendChild(canvas);
    var over = document.createElement("canvas");
    over.className = "lab-overlay";
    over.setAttribute("role", "img");
    over.setAttribute("aria-label", "FloorLab overlays: trails, heat, best-seller area, zones");
    wrap.appendChild(over);
    var tip = document.createElement("div");
    tip.className = "lab-tip";
    tip.style.display = "none";
    wrap.appendChild(tip);
    var dpr = Math.min(2, global.devicePixelRatio || 1);
    over.width = Math.round(LW * dpr);
    over.height = Math.round(LH * dpr);
    var ctx = over.getContext("2d");
    ctx.setTransform(over.width / LW, 0, 0, over.height / LH, 0, 0);
    var F = { box: box, payload: payload, tr: labTransform(payload.layout),
              idx: buildIndex(payload), over: over, ctx: ctx, tip: tip, fi: fi };
    wireHover(F, state, lab);
    wireDrag(F, state, lab);
    return F;
  });

  function frame() {
    try {
      if (!document.body.contains(container)) return; // mount destroyed
      var t = ctl.getTime();
      state.t = t;
      if (t !== state.lastDrawn || state.drag) {
        state.lastDrawn = t;
        for (var i = 0; i < overlays.length; i++) {
          if (overlays[i]) drawOverlay(overlays[i], state, t);
        }
      }
    } catch (e) { /* overlays must never break the floor */ }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}

function heatMax(heat) {
  var m = 0;
  for (var k in heat) m = Math.max(m, +heat[k] || 0);
  return m || 1;
}

function drawOverlay(F, state, t) {
  var ctx = F.ctx, g = F.payload.layout, tr = F.tr;
  var fl = floorLabOf({ floors: state.floors }, F.fi);
  ctx.clearRect(0, 0, LW, LH);
  var i, key;

  function R(x0, y0, x1, y1) {
    var ax = LSX(tr, x0), ay = LSY(tr, y0);
    var bx = LSX(tr, x1), by = LSY(tr, y1);
    ctx.fillRect(Math.min(ax, bx), Math.min(ay, by),
                 Math.abs(bx - ax), Math.abs(by - ay));
  }

  // Whole-day foot-traffic heat (amber -> orange, one meaning: walking).
  if (state.showHeat && fl.heat) {
    var mx = heatMax(fl.heat);
    for (key in fl.heat) {
      var parts = String(key).split(":"), ai = +parts[0], b = +parts[1];
      if (!(ai >= 0 && ai < g.aisle_x.length && b >= 0 && b < g.n_blocks)) continue;
      var v = (+fl.heat[key] || 0) / mx;
      if (v <= 0.01) continue;
      ctx.fillStyle = v > 0.55 ? "rgba(234,88,12," + (0.10 + 0.38 * v).toFixed(3) + ")"
                               : "rgba(251,191,36," + (0.08 + 0.30 * v).toFixed(3) + ")";
      R(g.aisle_x[ai] - 1.8, g.cross_y[b] + 1.5,
        g.aisle_x[ai] + 1.8, g.cross_y[b + 1] - 1.5);
    }
  }

  // Best-seller wash (pink, used for nothing else on this screen).
  var best = fl.bestSeller || [];
  var k = tr.k;
  var off = Math.max(1.5, 0.55 * k);
  var sw = Math.max(2, 0.9 * k), sh = Math.max(1.2, 0.28 * k);
  ctx.fillStyle = "rgba(236,72,153,0.28)";
  var bb = null;
  for (i = 0; i < best.length; i++) {
    var sl = F.idx.slots[best[i]];
    if (!sl) continue;
    var cx = LSX(tr, sl[3]), cy = LSY(tr, sl[4]);
    ctx.fillRect(cx - off - sw / 2 - 1, cy - sh / 2 - 1, sw + 2, sh + 2);
    ctx.fillRect(cx + off - sw / 2 - 1, cy - sh / 2 - 1, sw + 2, sh + 2);
    if (!bb) bb = { x0: sl[3], x1: sl[3], y0: sl[4], y1: sl[4] };
    else {
      bb.x0 = Math.min(bb.x0, sl[3]); bb.x1 = Math.max(bb.x1, sl[3]);
      bb.y0 = Math.min(bb.y0, sl[4]); bb.y1 = Math.max(bb.y1, sl[4]);
    }
  }
  F.bestBox = bb;
  F.bestHandle = bb ? { x: bb.x1 + 1.2, y: (bb.y0 + bb.y1) / 2 } : null;
  if (bb) {
    // Draggable pink edge + handle around the best-seller block.
    ctx.strokeStyle = "#ec4899";
    ctx.lineWidth = 1.6;
    ctx.setLineDash([6, 4]);
    var p0x = LSX(tr, bb.x0 - 2.2), p0y = LSY(tr, bb.y0 - 1.2);
    var p1x = LSX(tr, bb.x1 + 2.2), p1y = LSY(tr, bb.y1 + 1.2);
    ctx.strokeRect(Math.min(p0x, p1x), Math.min(p0y, p1y),
                   Math.abs(p1x - p0x), Math.abs(p1y - p0y));
    ctx.setLineDash([]);
    var frac = (fl.bestFrac === null || fl.bestFrac === undefined)
      ? null : Math.round(100 * fl.bestFrac);
    ctx.font = "bold 13px Verdana, sans-serif";
    ctx.textAlign = "center";
    var label = frac === null ? "BEST-SELLER AREA" : "BEST-SELLER AREA " + frac + "%";
    var lx = clamp((p0x + p1x) / 2, 90, LW - 90), ly = Math.min(p0y, p1y) - 8;
    ctx.fillStyle = "rgba(11,18,32,0.85)";
    var wpx = ctx.measureText(label).width + 14;
    ctx.fillRect(lx - wpx / 2, ly - 12, wpx, 16);
    ctx.fillStyle = "#f9a8d4";
    ctx.fillText(label, lx, ly + 1);
    if (F.bestHandle) {
      var hp = [LSX(tr, F.bestHandle.x), LSY(tr, F.bestHandle.y)];
      ctx.beginPath();
      ctx.arc(hp[0], hp[1], 9, 0, 6.2832);
      ctx.fillStyle = "#ec4899";
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#ffffff";
      ctx.stroke();
      ctx.fillStyle = "#ffffff";
      ctx.fillText("★", hp[0], hp[1] + 4);
      F.over._labHandle = hp;
    } else {
      F.over._labHandle = null;
    }
    ctx.textAlign = "left";
  }

  // Zone boundaries (white dashes, draggable) with one label per zone.
  var zones = fl.zones || null;
  F.zoneLines = [];
  if (zones && zones.length) {
    ctx.strokeStyle = "rgba(255,255,255,0.85)";
    ctx.lineWidth = 2;
    ctx.setLineDash([8, 5]);
    for (i = 0; i < zones.length; i++) {
      var z = zones[i];
      if (!(z >= 1 && z < g.aisle_x.length)) continue;
      var zx = (g.aisle_x[z - 1] + g.aisle_x[z]) / 2;
      F.zoneLines.push({ z: z, x: zx });
      ctx.beginPath();
      ctx.moveTo(LSX(tr, zx), LSY(tr, g.cross_y[0]));
      ctx.lineTo(LSX(tr, zx), LSY(tr, g.cross_y[g.cross_y.length - 1]));
      ctx.stroke();
      ctx.font = "bold 12px Verdana, sans-serif";
      ctx.fillStyle = "rgba(11,18,32,0.85)";
      var tx = LSX(tr, zx), ty = LSY(tr, g.cross_y[g.cross_y.length - 1]) - 8;
      ctx.fillRect(tx - 16, ty - 11, 32, 14);
      ctx.fillStyle = "#ffffff";
      ctx.textAlign = "center";
      ctx.fillText("Z" + (i + 2), tx, ty + 1);
      ctx.textAlign = "left";
      // Small × above the line: click it to remove this boundary.
      var xx = LSX(tr, zx) + 18, xy = LSY(tr, g.cross_y[g.cross_y.length - 1]) - 8;
      ctx.beginPath();
      ctx.arc(xx, xy - 4, 8, 0, 6.2832);
      ctx.fillStyle = "rgba(11,18,32,0.9)";
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = "#ffffff";
      ctx.stroke();
      ctx.fillStyle = "#ffffff";
      ctx.font = "bold 10px Verdana, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("\u00d7", xx, xy);
      ctx.textAlign = "left";
      F.zoneLines[F.zoneLines.length - 1].remove = [xx, xy - 4];
    }
    ctx.setLineDash([]);
    F.over._labZoneX = F.zoneLines.map(function (L) { return LSX(tr, L.x); });
  } else {
    F.over._labZoneX = [];
  }
  // One nameplate per picker zone ("Zone 1 - 4 pickers"), from geometry.
  var zoneNames = fl.zoneLabels || [];
  if ((!zones || !zones.length) && zoneNames.length > 1) {
    // No boundaries drawn, but zones exist (single zone): still name it.
  }
  if (zoneNames.length) {
    ctx.font = "bold 13px Verdana, sans-serif";
    ctx.textAlign = "center";
    var bounds = (zones || []).slice().sort(function (a, b) { return a - b; });
    for (var zi = 0; zi < zoneNames.length; zi++) {
      var loA = zi === 0 ? 0 : bounds[zi - 1];
      var hiA = zi < bounds.length ? bounds[zi] - 1 : g.aisle_x.length - 1;
      if (!(loA >= 0 && hiA >= loA && hiA < g.aisle_x.length)) continue;
      var cxZ = (g.aisle_x[loA] + g.aisle_x[hiA]) / 2;
      var sxZ = clamp(LSX(tr, cxZ), 80, LW - 80);
      var syZ = LSY(tr, g.cross_y[g.cross_y.length - 1]) + 22;
      var txtZ = String(zoneNames[zi]);
      var wZ = ctx.measureText(txtZ).width + 16;
      if (wZ > LW - 20) wZ = LW - 20;
      ctx.fillStyle = "rgba(11,18,32,0.88)";
      ctx.fillRect(sxZ - wZ / 2, syZ - 13, wZ, 17);
      ctx.fillStyle = "#ffffff";
      ctx.fillText(txtZ, sxZ, syZ + 1);
    }
    ctx.textAlign = "left";
  }

  // Walking trails: each mover's recent path, fading, in its own color.
  if (state.showTrails) {
    ctx.lineWidth = 2;
    var workers = F.payload.workers || [];
    for (var wi = 0; wi < workers.length; wi++) {
      var paths = F.idx.tasks[wi].paths;
      if (!paths.length) continue;
      ctx.strokeStyle = KIND_COLORS[workers[wi].kind] || "#a855f7";
      for (var q = 0; q < paths.length; q++) {
        var path = paths[q];
        var pts = [];
        for (var s = 0; s < path.length; s++) {
          if (path[s][0] >= t - TRAIL_MIN && path[s][0] <= t) pts.push(path[s]);
        }
        if (pts.length < 2) continue;
        for (s = 1; s < pts.length; s++) {
          var age = (t - pts[s][0]) / TRAIL_MIN; // 0 = now .. 1 = oldest
          ctx.globalAlpha = 0.55 * (1 - age) + 0.05;
          ctx.beginPath();
          ctx.moveTo(LSX(tr, pts[s - 1][1]), LSY(tr, pts[s - 1][2]));
          ctx.lineTo(LSX(tr, pts[s][1]), LSY(tr, pts[s][2]));
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }
    }
  }

  // Area titles the base pills do not name: aisles, truck docks.
  ctx.font = "bold 14px Verdana, sans-serif";
  ctx.textAlign = "center";
  function title(text, wx, wy, color) {
    var sx = clamp(LSX(tr, wx), 70, LW - 70), sy = LSY(tr, wy);
    ctx.fillStyle = "rgba(11,18,32,0.85)";
    var wpx2 = ctx.measureText(text).width + 14;
    ctx.fillRect(sx - wpx2 / 2, sy - 12, wpx2, 16);
    ctx.fillStyle = color;
    ctx.fillText(text, sx, sy + 1);
  }
  title("AISLES", g.width / 2, g.depth + 2.2, "#9db0cf");
  title("TRUCK DOCKS", g.width / 2, -6.4, "#9db0cf");
  ctx.textAlign = "left";
}

function toWorld(F, lx, ly) {
  var r = F.over.getBoundingClientRect();
  var sx = lx * LW / Math.max(1, r.width), sy = ly * LH / Math.max(1, r.height);
  return { x: (sx - F.tr.ox) / F.tr.k, y: F.tr.yTop - (sy - F.tr.oy) / F.tr.k,
           sx: sx, sy: sy };
}

function hoverText(F, state, t, w) {
  var g = F.payload.layout, i;
  // Draggable bits first.
  if (F.bestHandle) {
    var hp = [LSX(F.tr, F.bestHandle.x), LSY(F.tr, F.bestHandle.y)];
    if (Math.hypot(w.sx - hp[0], w.sy - hp[1]) < 12) {
      var fl = floorLabOf({ floors: state.floors }, F.fi);
      var pct = (fl.bestFrac === null || fl.bestFrac === undefined)
        ? "" : " (" + Math.round(100 * fl.bestFrac) + "% of slots)";
      return "Best-seller edge ★ — drag left/right to shrink or grow the fast area" +
        pct + ". The most-wanted SKUs live nearest the depot.";
    }
  }
  var lines = F.zoneLines || [];
  for (i = 0; i < lines.length; i++) {
    if (Math.abs(w.x - lines[i].x) * F.tr.k < 9 &&
        w.y > g.cross_y[0] - 1 && w.y < g.cross_y[g.cross_y.length - 1] + 1) {
      return "Zone boundary — zone " + (i + 2) + " starts at aisle " + lines[i].z +
        ". Drag to move it, or click its × to remove it. Each picker works " +
        "in their own zone when zones are set.";
    }
  }
  // Workers.
  var workers = F.payload.workers || [];
  var bestW = null, bestD = 1.6;
  for (i = 0; i < workers.length; i++) {
    var pose = workerPose(F.payload, F.idx, i, t);
    var d = Math.hypot(w.x - pose.x, w.y - pose.y);
    if (d < bestD) { bestD = d; bestW = { w: workers[i], pose: pose, wi: i }; }
  }
  if (bestW) {
    var nm = KIND_NAME[bestW.w.kind] || "Worker";
    var extra = "";
    if (bestW.pose.mode === "pack") {
      var stn = ((F.payload.layout.stations || [])[bestW.pose.station]) || ["P?"];
      extra = "packing at station " + stn[0] + " (" +
        Math.round(100 * (bestW.pose.progress || 0)) + "% done).";
    } else if (bestW.pose.mode === "walk") extra = "walking the aisles with a cart.";
    else if (bestW.pose.mode === "break") extra = "on break in the break room.";
    else extra = "idle, waiting for work along the front aisle.";
    return nm + " " + bestW.w.id + " — " + extra;
  }
  // Stations.
  var sts = F.payload.stations || [];
  for (i = 0; i < sts.length; i++) {
    var gp = (g.stations || [])[i] || [sts[i].id, 0, 0];
    if (Math.hypot(w.x - gp[1], w.y - gp[2]) < 1.6) {
      var left = inDown(F.payload.equip, sts[i].id, t);
      return "Packing station " + sts[i].id + " — " +
        (left > 0 ? "DOWN, back in " + Math.ceil(left) + " min."
                   : "packing today's orders one at a time.");
    }
  }
  // Trucks.
  var docks = g.docks || [], trucks = F.payload.trucks || [];
  var outs = F.payload.trucks_out || [];
  for (i = 0; i < trucks.length && i < docks.length; i++) {
    if (Math.abs(w.x - docks[i][1]) < 3 && w.y > -7 && w.y < 1.5) {
      var tr = trucks[i], out = outs[i] || [i, tr.departs, 0, 0, 0, 0];
      var dt = t - tr.departs;
      if (dt < 0) {
        return "Truck " + tr.id + " — leaves " + fmtClock(tr.departs) +
          " (" + Math.ceil(-dt) + " min left). Load cutoff " +
          fmtClock(tr.cutoff) + "; late orders miss it.";
      }
      return "Truck " + tr.id + " — departed with " + out[2] + " orders" +
        (out[3] ? " (" + out[3] + " late)" : " (all on time)") + ".";
    }
  }
  // Fixed areas.
  function near(pt, rad) {
    return Math.hypot(w.x - pt[0], w.y - pt[1]) < (rad || 2.2);
  }
  if (near(g.depot)) return "Depot — pickers start and end every tour here.";
  if (near(g.pack_drop)) return "Pack drop — carts unload here for the packing stations.";
  if (near(g.reserve)) return "Reserve — bulk stock; restock trips start here.";
  if (g.receiving && near(g.receiving)) return "Receiving — inbound pallets arrive here.";
  if (near([g.pack_drop[0] + 8, 1.6], 3)) return "Staging — packed orders wait for their truck.";
  if (g.break_room && near(g.break_room, 2.5)) return "Break room — workers on break wait here.";
  var pd = g.pack_drop, ld = docks.length ? docks[docks.length - 1] : null;
  if (ld && Math.abs(w.y - 1.0) < 1.4 && w.x > Math.min(pd[0], ld[1]) - 1 &&
      w.x < Math.max(pd[0], ld[1]) + 1)
    return "Conveyor — packed orders ride to staging, then to the trucks.";
  if (F.bestBox && w.x > F.bestBox.x0 - 2.2 && w.x < F.bestBox.x1 + 2.2 &&
      w.y > F.bestBox.y0 - 1.2 && w.y < F.bestBox.y1 + 1.2)
    return "Best-seller area — the most-wanted SKUs, kept nearest the depot for short trips.";
  for (i = 0; i < g.aisle_x.length; i++) {
    if (Math.abs(w.x - g.aisle_x[i]) > 1.8) continue;
    for (var b = 0; b < g.n_blocks; b++) {
      if (w.y > g.cross_y[b] && w.y < g.cross_y[b + 1])
        return "Aisle " + i + " — pick faces on both sides. A darker wash means more walking here.";
    }
  }
  return "";
}

function wireHover(F, state, lab) {
  F.over.addEventListener("mousemove", function (ev) {
    var rect = F.over.getBoundingClientRect();
    if (!rect.width) return;
    var lx = ev.clientX - rect.left, ly = ev.clientY - rect.top;
    var w = toWorld(F, lx, ly);
    var txt = "";
    try { txt = hoverText(F, state, state.t || 0, w); } catch (e) { txt = ""; }
    if (!txt) { F.tip.style.display = "none"; F.over.title = ""; return; }
    F.tip.textContent = txt;
    F.tip.style.display = "";
    var wrapRect = F.over.parentNode.getBoundingClientRect();
    var px = lx + 14, py = ly + 12;
    F.tip.style.left = Math.min(px, Math.max(0, wrapRect.width - 270)) + "px";
    F.tip.style.top = py + "px";
    F.over.title = txt;
  });
  F.over.addEventListener("mouseleave", function () { F.tip.style.display = "none"; });
}

function wireDrag(F, state, lab) {
  F.over.addEventListener("mousedown", function (ev) {    if (lab.draggable === false) return;
    var rect = F.over.getBoundingClientRect();
    var w = toWorld(F, ev.clientX - rect.left, ev.clientY - rect.top);
    var g = F.payload.layout;
    var lines = F.zoneLines || [];
    // Clicking a boundary's × removes that boundary.
    for (var r = 0; r < lines.length; r++) {
      var rh = lines[r].remove;
      if (rh && Math.hypot(w.sx - rh[0], w.sy - rh[1]) < 11) {
        var flR = floorLabOf({ floors: state.floors }, F.fi);
        var zsR = (flR.zones || []).slice();
        zsR.splice(r, 1);
        if (typeof lab.onZoneChange === "function") {
          try { lab.onZoneChange(zsR, F.fi); } catch (e) { /* ignore */ }
        }
        ev.preventDefault();
        return;
      }
    }
    for (var i = 0; i < lines.length; i++) {
      if (Math.abs(w.x - lines[i].x) * F.tr.k < 10 &&
          w.y > g.cross_y[0] - 1 && w.y < g.cross_y[g.cross_y.length - 1] + 1) {
        state.drag = { kind: "zone", fi: F.fi, idx: i };
        ev.preventDefault();
        return;
      }
    }
    // Best-seller handle grab?
    if (F.bestHandle) {
      var hp = [LSX(F.tr, F.bestHandle.x), LSY(F.tr, F.bestHandle.y)];
      if (Math.hypot(w.sx - hp[0], w.sy - hp[1]) < 14) {
        var cur = floorLabOf({ floors: state.floors }, F.fi);
        state.drag = { kind: "best", fi: F.fi, startX: w.x,
                       startFrac: (cur.bestFrac === null || cur.bestFrac === undefined)
                         ? 0.25 : cur.bestFrac };
        ev.preventDefault();
      }
    }
  });
  window.addEventListener("mousemove", function (ev) {
    if (!state.drag || state.drag.fi !== F.fi) return;
    var rect = F.over.getBoundingClientRect();
    if (!rect.width) return;
    var w = toWorld(F, ev.clientX - rect.left, ev.clientY - rect.top);
    var g = F.payload.layout;
    if (state.drag.kind === "zone") {
      // Snap preview to the nearest aisle boundary while dragging.
      var chosen = 1, bd = 1e9;
      for (var z = 1; z < g.aisle_x.length; z++) {
        var zx = (g.aisle_x[z - 1] + g.aisle_x[z]) / 2;
        var d = Math.abs(w.x - zx);
        if (d < bd) { bd = d; chosen = z; }
      }
      state.drag.preview = chosen;
      state.lastDrawn = -1; // force redraw below via temp override
      var fl2 = floorLabOf({ floors: state.floors }, F.fi);
      var zs = (fl2.zones || []).slice();
      zs[state.drag.idx] = chosen;
      F.zoneLines[state.drag.idx] = {
        z: chosen,
        x: (g.aisle_x[chosen - 1] + g.aisle_x[chosen]) / 2
      };
    } else if (state.drag.kind === "best") {
      var frac = clamp(state.drag.startFrac + (w.x - state.drag.startX) / g.width * 1.5,
                       0, BEST_MAX);
      frac = Math.round(frac * 100) / 100;
      state.drag.preview = frac;
      if (typeof lab.onBestSellerChange === "function") {
        try { lab.onBestSellerChange(frac, true, F.fi); } catch (e) { /* ignore */ }
      }
    }
  });
  window.addEventListener("mouseup", function () {
    if (!state.drag || state.drag.fi !== F.fi) return;
    var dg = state.drag;
    state.drag = null;
    state.lastDrawn = -1;
    var g = F.payload.layout;
    if (dg.kind === "zone" && dg.preview) {
      var fl3 = floorLabOf({ floors: state.floors }, F.fi);
      var zs2 = (fl3.zones || []).slice();
      zs2[dg.idx] = dg.preview;
      zs2 = Array.from(new Set(zs2)).sort(function (a, b) { return a - b; })
        .filter(function (z) { return z >= 1 && z < g.aisle_x.length; });
      if (typeof lab.onZoneChange === "function") {
        try { lab.onZoneChange(zs2, F.fi); } catch (e) { /* ignore */ }
      }
    } else if (dg.kind === "best" && dg.preview !== undefined) {
      if (typeof lab.onBestSellerChange === "function") {
        try { lab.onBestSellerChange(dg.preview, false, F.fi); } catch (e) { /* ignore */ }
      }
    }
  });
}

global.OpsDCFloor.mount = function (container, payloads, opts) {
  opts = opts || {};
  if (typeof container === "string") container = document.querySelector(container);
  var ctl = baseMount(container, payloads, opts);
  if (opts.lab) {
    try { enhance(container, payloads, ctl, opts.lab); }
    catch (e) { /* overlays must never break the floor */ }
  }
  return ctl;
};
global.OpsDCFloor.labVersion = "floorlab-overlays-1";

})(typeof window !== "undefined" ? window : this);





