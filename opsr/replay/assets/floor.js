/* OpsFloor: smoothly animated warehouse-floor engine (Canvas 2D, no deps).
 *
 * One global `OpsFloor` with:
 *   const ctl = OpsFloor.mount(container, payloads, {t: 0, play: false, speed: 15});
 *   ctl.play(); ctl.pause(); ctl.seek(m); ctl.setSpeed(v);
 *   ctl.on("time", t => ...); ctl.debugState(t, floorIdx); ctl.destroy();
 *   OpsFloor.debugState(t, floorIdx)  // first live mount, for automated checks
 *
 * Positions are interpolated from task start/end times every frame; the
 * shared clock is continuous (fractional minutes), never snapped per minute.
 */
(function (global) {
"use strict";

/* One meaning per color: green / amber / red are reserved for order
 * urgency (time left before the deadline) plus red for broken stations
 * and late dock squares. Workers use a blue / teal / violet family with
 * a rounded-square badge and a role letter, never a plain colored dot. */
var KIND_COLORS = { picker: "#3b82f6", packer: "#2dd4bf", flex: "#a78bfa" };
var KIND_LETTER = { picker: "P", packer: "K", flex: "F" };
var KIND_NAME = { picker: "picker", packer: "packer", flex: "flex worker" };
var URGENT_GREEN = "#34d399", URGENT_AMBER = "#fbbf24", URGENT_RED = "#f87171";
var SPEEDS = [1, 5, 15, 30, 60];
var W = 960, H = 600;             // logical canvas size
var FLY_MIN = 4;                  // parcel flight duration, simulated minutes
var BOUNCE_MIN = 3;               // aborted-order bounce duration
var DROP_MIN = 2;                 // new-arrival drop duration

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
  var total = 8 * 60 + Math.floor(m);
  var h = Math.floor(total / 60) % 24, mm = total % 60;
  return (h < 10 ? "0" + h : "" + h) + ":" + (mm < 10 ? "0" + mm : "" + mm);
}
function countBefore(arr, t) {
  // number of entries in sorted arr with value < t (binary search)
  var lo = 0, hi = arr.length;
  while (lo < hi) {
    var mid = (lo + hi) >> 1;
    if (arr[mid] < t) lo = mid + 1; else hi = mid;
  }
  return lo;
}

/* ------------------------------------------------------------------ */
/* Preprocessing: turn a payload into a runtime with indexed lookups. */
/* ------------------------------------------------------------------ */

function preprocess(p) {
  var zones = p.zones.slice();
  var workers = p.workers.map(function (w, i) {
    return { idx: i, id: w.id, kind: w.kind || "flex" };
  });
  var stations = p.stations.map(function (s, i) {
    return { idx: i, id: s.id, speed: s.speed };
  });
  var nOrders = p.orders.length;

  var orders = new Array(nOrders);
  var i, o;
  for (i = 0; i < nOrders; i++) {
    o = p.orders[i];
    orders[i] = {
      id: o[0], arrival: o[1], due: o[2], zone: o[3],
      express: !!o[4], items: o[5],
      pick: null, packs: [], final: null
    };
  }
  var picks = p.picks || [], packs = p.packs || [];
  var tasksByWorker = workers.map(function () { return []; });
  var packsByStation = stations.map(function () { return []; });

  for (i = 0; i < picks.length; i++) {
    var pk = picks[i];
    var task = { start: pk[1], end: pk[2], kind: "pick", zone: pk[3], orders: pk[4] };
    if (pk[0] >= 0 && pk[0] < tasksByWorker.length) tasksByWorker[pk[0]].push(task);
    for (var b = 0; b < pk[4].length; b++) {
      var oo = orders[pk[4][b]];
      if (oo) oo.pick = { start: pk[1], end: pk[2], worker: pk[0], zone: pk[3], batch: pk[4], batchIdx: b };
    }
  }
  for (i = 0; i < packs.length; i++) {
    var pa = packs[i];
    var pt = { start: pa[1], end: pa[2], kind: "pack", station: pa[3], order: pa[4], outcome: pa[5] };
    if (pa[0] >= 0 && pa[0] < tasksByWorker.length) tasksByWorker[pa[0]].push(pt);
    if (pa[3] >= 0 && pa[3] < packsByStation.length) packsByStation[pa[3]].push(pt);
    var tgt = orders[pa[4]];
    if (tgt) tgt.packs.push({ start: pa[1], end: pa[2], station: pa[3], worker: pa[0], outcome: pa[5] });
  }
  var w;
  for (w = 0; w < tasksByWorker.length; w++) {
    tasksByWorker[w].sort(function (a, b) { return a.start - b.start; });
  }
  var st;
  for (st = 0; st < packsByStation.length; st++) {
    packsByStation[st].sort(function (a, b) { return a.start - b.start; });
  }
  for (i = 0; i < nOrders; i++) {
    if (orders[i].packs.length > 1) {
      orders[i].packs.sort(function (a, b) { return a.start - b.start; });
    }
    for (var k = orders[i].packs.length - 1; k >= 0; k--) {
      if (orders[i].packs[k].outcome !== -1) { orders[i].final = orders[i].packs[k]; break; }
    }
  }

  // Absent intervals per worker and down intervals per station.
  var absent = workers.map(function () { return []; });
  var down = stations.map(function () { return []; });
  var dis = p.disruptions || [];
  var openAbsent = {}, openDown = {};
  var d;
  for (d = 0; d < dis.length; d++) {
    var ev = dis[d], t = ev[0], type = ev[1], ti = ev[2];
    if (type === "worker_leave") { openAbsent[ti] = t; }
    else if (type === "worker_return") {
      if (openAbsent[ti] !== undefined) { absent[ti].push([openAbsent[ti], t]); delete openAbsent[ti]; }
      else { absent[ti].push([0, t]); }
    }
    else if (type === "station_down") { openDown[ti] = t; }
    else if (type === "station_up") {
      if (openDown[ti] !== undefined) { down[ti].push([openDown[ti], t]); delete openDown[ti]; }
      else { down[ti].push([0, t]); }
    }
  }
  var horizon = p.horizon;
  var shiftLen = p.shift_end || p.horizon;
  Object.keys(openAbsent).forEach(function (k) { absent[+k].push([openAbsent[k], horizon]); });
  Object.keys(openDown).forEach(function (k) { down[+k].push([openDown[k], horizon]); });

  var arrivals = p.orders.map(function (oo) { return oo[1]; }).sort(function (a, b) { return a - b; });
  // Demand surge: arrivals over the trailing 30 minutes above 1.5x the
  // shift-average rate. The 1.5x bar (not 1.3x) keeps the normal midday
  // peak of surge-free scenarios from tripping the banner.
  var expected30 = nOrders > 0 ? (nOrders / Math.max(1, shiftLen)) * 30 : 0;
  var surgeAt = new Array(horizon + 1);
  var m;
  for (m = 0; m <= horizon; m++) {
    var recent = countBefore(arrivals, m) - countBefore(arrivals, m - 30);
    surgeAt[m] = expected30 > 0 && recent > 1.5 * expected30;
  }

  return {
    payload: p, zones: zones, workers: workers, stations: stations,
    orders: orders, tasksByWorker: tasksByWorker, packsByStation: packsByStation,
    absent: absent, down: down, arrivals: arrivals,
    expected30: expected30, surgeAt: surgeAt,
    shiftEnd: p.shift_end, horizon: horizon, endTime: p.end_time
  };
}

function orderState(o, t) {
  // Returns one of: not_arrived, waiting_pick, picking, waiting_pack, packing, done.
  if (t < o.arrival) return "not_arrived";
  var pk = o.pick;
  if (pk) {
    if (t < pk.start) return "waiting_pick";
    if (t < pk.end) return "picking";
  } else {
    return "waiting_pick";
  }
  var packs = o.packs;
  for (var i = 0; i < packs.length; i++) {
    var pa = packs[i];
    if (t < pa.start) return "waiting_pack";
    if (t < pa.end) return "packing";
    if (pa.outcome !== -1) return "done";
    // aborted: fall through to the next pack entry (waiting_pack meanwhile)
  }
  return "waiting_pack";
}

function workerTaskAt(tasks, t) {
  var lo = 0, hi = tasks.length - 1, ans = -1;
  while (lo <= hi) {
    var mid = (lo + hi) >> 1;
    if (tasks[mid].start <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  if (ans >= 0 && t < tasks[ans].end) return tasks[ans];
  return null;
}
function inIntervals(ivs, t) {
  for (var i = 0; i < ivs.length; i++) {
    if (t >= ivs[i][0] && t < ivs[i][1]) return true;
  }
  return false;
}
function stationBusyAt(packs, t) {
  for (var i = packs.length - 1; i >= 0; i--) {
    if (t >= packs[i].start && t < packs[i].end) return packs[i];
    if (packs[i].start <= t) break;
  }
  return null;
}
function recentArrivals(rt, t, windowMin) {
  return countBefore(rt.arrivals, t) - countBefore(rt.arrivals, t - windowMin);
}
function isSurge(rt, t) {
  var m = clamp(Math.floor(t), 0, rt.horizon);
  return !!rt.surgeAt[m];
}
/* ------------------------------------------------------------------ */
/* Layout anchors (logical 960x600 canvas).                            */
/* ------------------------------------------------------------------ */

var ZONE_BOX = [
  { x: 124, y: 44, w: 272, h: 150 },
  { x: 124, y: 204, w: 272, h: 150 },
  { x: 124, y: 364, w: 272, h: 150 }
];
var BUFFER_BOX = { x: 408, y: 44, w: 120, h: 470 };
var INBOUND_BOX = { x: 8, y: 44, w: 104, h: 168 };
var STATION_BOXES = [0, 1, 2, 3].map(function (i) {
  return { x: 540, y: 44 + i * 120, w: 196, h: 108 };
});
var DOCK_BOX = { x: 748, y: 44, w: 204, h: 250 };
var LIVE_BOX = { x: 748, y: 304, w: 204, h: 210 };
// Compact crew strip: idle workers stand in one row so the floor above
// gets the height. Absent workers are greyed in place.
var CREW_BOX = { x: 8, y: 524, w: 944, h: 68 };

function zoneAnchor(i) {
  var b = ZONE_BOX[i];
  return { x: b.x + b.w / 2, y: b.y + 48 };
}
function bufferAnchor() { return { x: BUFFER_BOX.x + BUFFER_BOX.w / 2, y: 200 }; }
function stationAnchor(i) {
  var b = STATION_BOXES[i];
  return { x: b.x + b.w - 46, y: b.y + b.h / 2 };
}
function dockAnchor() { return { x: DOCK_BOX.x + DOCK_BOX.w / 2, y: DOCK_BOX.y + 140 }; }
function crewSlot(i) {
  var per = 10;
  var x0 = CREW_BOX.x + 44, dx = (CREW_BOX.w - 88) / (per - 1);
  return { x: x0 + dx * (i % per), y: CREW_BOX.y + 44 };
}

/* ------------------------------------------------------------------ */
/* Per-frame floor state: order buckets, worker poses, counters.       */
/* ------------------------------------------------------------------ */

function urgencyColor(o, t) {
  // Orders only: green = more than 60 min before the deadline,
  // amber = due within 60 min, red = late. Workers and stations must
  // not reuse these colors with another meaning (see KIND_COLORS).
  var slack = o.due - t;
  if (slack <= 0) return URGENT_RED;
  if (slack <= 60) return URGENT_AMBER;
  return URGENT_GREEN;
}

function workerPose(rt, wi, t) {
  var task = workerTaskAt(rt.tasksByWorker[wi], t);
  var absentNow = inIntervals(rt.absent[wi], t);
  var id = rt.workers[wi].id;
  if (task && task.kind === "pick") {
    var dur = Math.max(1e-6, task.end - task.start);
    var ph = clamp((t - task.start) / dur, 0, 0.9999);
    var za = zoneAnchor(task.zone), ba = bufferAnchor();
    var pos;
    if (ph < 0.25) {
      var q = ph / 0.25, e = q * q * (3 - 2 * q);
      pos = { x: lerp(ba.x, za.x, e), y: lerp(ba.y, za.y, e) };
    } else if (ph < 0.75) {
      var bob = Math.sin((ph - 0.25) / 0.5 * Math.PI * 3) * 4;
      pos = { x: za.x, y: za.y + bob };
    } else {
      var q2 = (ph - 0.75) / 0.25, e2 = q2 * q2 * (3 - 2 * q2);
      pos = { x: lerp(za.x, ba.x, e2), y: lerp(za.y, ba.y, e2) };
    }
    return { id: id, wi: wi, mode: "pick", x: pos.x, y: pos.y, progress: ph, task: task, alpha: 1 };
  }
  if (task && task.kind === "pack") {
    var sa = stationAnchor(task.station);
    var dur2 = Math.max(1e-6, task.end - task.start);
    var pr = clamp((t - task.start) / dur2, 0, 1);
    return { id: id, wi: wi, mode: "pack", x: sa.x, y: sa.y, progress: pr, task: task, alpha: 1 };
  }
  var slot = crewSlot(wi);
  if (absentNow) return { id: id, wi: wi, mode: "absent", x: slot.x, y: slot.y, progress: 0, task: null, alpha: 0.16 };
  return { id: id, wi: wi, mode: "idle", x: slot.x, y: slot.y, progress: 0, task: null, alpha: 1 };
}

function floorState(rt, t) {
  var i, o, st;
  var zoneWaiting = rt.zones.map(function () { return []; });
  var bufferWaiting = [];
  var pickingCount = 0, packingCount = 0;
  var done = 0, onTime = 0, late = 0;
  var flying = [];    // parcels station -> dock
  var bouncing = [];  // aborted orders station -> buffer
  var dropping = [];  // new arrivals inbound -> zone
  for (i = 0; i < rt.orders.length; i++) {
    o = rt.orders[i];
    st = orderState(o, t);
    if (st === "not_arrived") continue;
    if (st === "waiting_pick") { zoneWaiting[o.zone].push(o); continue; }
    if (st === "picking") { pickingCount++; continue; }
    if (st === "waiting_pack") { bufferWaiting.push(o); continue; }
    if (st === "packing") { packingCount++; continue; }
    // done
    done++;
    var f = o.final;
    if (f && f.outcome === 1) onTime++; else late++;
    if (f && t >= f.end && t < f.end + FLY_MIN) {
      flying.push({ order: o, pack: f, p: (t - f.end) / FLY_MIN });
    }
  }
  // Transitions that need pack records beyond orderState.
  for (i = 0; i < rt.orders.length; i++) {
    o = rt.orders[i];
    var packs = o.packs;
    for (var k = 0; k < packs.length; k++) {
      var pa = packs[k];
      if (pa.outcome === -1 && t >= pa.end && t < pa.end + BOUNCE_MIN) {
        bouncing.push({ order: o, pack: pa, p: (t - pa.end) / BOUNCE_MIN });
      }
    }
    if (t >= o.arrival && t < o.arrival + DROP_MIN && o.arrival <= t) {
      dropping.push({ order: o, p: (t - o.arrival) / DROP_MIN });
    }
  }
  var waiting = 0, z;
  for (z = 0; z < zoneWaiting.length; z++) waiting += zoneWaiting[z].length;
  waiting += bufferWaiting.length;

  var poses = [];
  for (var wi = 0; wi < rt.workers.length; wi++) poses.push(workerPose(rt, wi, t));
  var stations = [];
  for (var si = 0; si < rt.stations.length; si++) {
    var isDown = inIntervals(rt.down[si], t);
    var busy = stationBusyAt(rt.packsByStation[si], t);
    stations.push({ idx: si, id: rt.stations[si].id, down: isDown, busy: busy });
  }
  var surge = isSurge(rt, t);
  var recent = recentArrivals(rt, t, 30);
  var rate = done > 0 ? onTime / done : 1;
  return {
    t: t, zoneWaiting: zoneWaiting, bufferWaiting: bufferWaiting,
    pickingCount: pickingCount, packingCount: packingCount,
    done: done, onTime: onTime, late: late, waiting: waiting, rate: rate,
    flying: flying, bouncing: bouncing, dropping: dropping,
    poses: poses, stations: stations, surge: surge, recent30: recent,
    hoverDots: [], hoverWorkers: [], hoverBoxes: []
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

function drawDot(ctx, x, y, r, fill, express) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, 6.2832);
  ctx.fillStyle = fill;
  ctx.fill();
  if (express) {
    ctx.lineWidth = 1.4;
    ctx.strokeStyle = "#ffffff";
    ctx.stroke();
  }
}

function drawDotGrid(ctx, list, t, ax, ay, aw, ah, cols, maxDots, sink) {
  var n = list.length;
  var show = Math.min(n, maxDots);
  var rows = Math.max(1, Math.ceil(maxDots / cols));
  var cw = aw / cols, rh = ah / rows;
  var r = clamp(Math.min(cw, rh) * 0.32, 1.6, 5);
  var pass, i, o;
  for (pass = 0; pass < 2; pass++) {
    for (i = 0; i < show; i++) {
      o = list[i];
      var late = (o.due - t) <= 0;
      if ((pass === 1) !== late) continue;
      var cx = ax + (i % cols) * cw + cw / 2;
      var cy = ay + Math.floor(i / cols) * rh + rh / 2;
      drawDot(ctx, cx, cy, r, urgencyColor(o, t), o.express);
      if (sink) sink.push({ x: cx, y: cy, r: r + 3, order: o });
    }
  }
  if (n > show) {
    ctx.fillStyle = "#e7eefb";
    ctx.font = "bold 14px Verdana, sans-serif";
    ctx.textAlign = "right";
    ctx.fillText("+" + (n - show), ax + aw, ay + ah + 16);
    ctx.textAlign = "left";
  }
  return r;
}

function drawWorker(ctx, pose, kind, label2) {
  // Workers are rounded squares with a role letter (P = picker,
  // K = packer, F = flex), never plain dots: dots always mean orders.
  // Absent workers are greyed with an "away" tag.
  var absent = pose.mode === "absent";
  var color = absent ? "#5b6f93" : (KIND_COLORS[kind] || "#a78bfa");
  var letter = absent ? "\u2014" : (KIND_LETTER[kind] || "?");
  ctx.save();
  ctx.globalAlpha = absent ? 0.45 : pose.alpha;
  if (pose.mode === "pack") {
    ctx.beginPath();
    ctx.arc(pose.x, pose.y, 20, -Math.PI / 2, -Math.PI / 2 + pose.progress * 6.2832);
    ctx.lineWidth = 3.5;
    ctx.strokeStyle = "#ffffff";
    ctx.stroke();
  }
  roundRect(ctx, pose.x - 14, pose.y - 14, 28, 28, 7);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.lineWidth = 1.5;
  ctx.strokeStyle = "#0b1220";
  ctx.stroke();
  ctx.fillStyle = "#ffffff";
  ctx.font = "bold 14px Verdana, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText(letter, pose.x, pose.y + 5);
  ctx.font = "bold 9px Verdana, sans-serif";
  ctx.fillText(pose.id, pose.x, pose.y + 26);
  if (absent) {
    ctx.font = "bold 9px Verdana, sans-serif";
    ctx.fillStyle = "#8fa3c7";
    ctx.fillText("away", pose.x, pose.y + 36);
  }
  if (label2) {
    ctx.lineWidth = 4;
    ctx.strokeStyle = "#0b1220";
    ctx.font = "11px Verdana, sans-serif";
    ctx.strokeText(label2, pose.x, pose.y + 48);
    ctx.fillStyle = "#cdd9ef";
    ctx.fillText(label2, pose.x, pose.y + 48);
  }
  ctx.restore();
  ctx.textAlign = "left";
}

function drawFloor(ctx, rt, fs, nowMs) {
  var i, k;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#0e1730";
  ctx.fillRect(0, 0, W, H);
  var overtime = fs.t >= rt.shiftEnd;

  // Alert banners.
  var pulse = 0.55 + 0.45 * Math.sin(nowMs / 280);
  if (fs.surge) {
    ctx.save();
    ctx.globalAlpha = 0.75 + 0.25 * pulse;
    ctx.fillStyle = "#7c2d12";
    roundRect(ctx, INBOUND_BOX.x - 2, 6, INBOUND_BOX.w + 4, 28, 7);
    ctx.fill();
    ctx.fillStyle = "#fed7aa";
    ctx.font = "bold 15px Verdana, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("DEMAND SURGE", INBOUND_BOX.x + INBOUND_BOX.w / 2, 25);
    ctx.restore();
    ctx.textAlign = "left";
  }
  if (overtime) {
    ctx.fillStyle = "rgba(234,88,12,0.07)";
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = "#fb923c";
    ctx.font = "bold 16px Verdana, sans-serif";
    ctx.textAlign = "right";
    ctx.fillText("OVERTIME", W - 10, 24);
    ctx.textAlign = "left";
  }

  // Inbound board.
  ctx.fillStyle = "#111c33";
  roundRect(ctx, INBOUND_BOX.x, INBOUND_BOX.y, INBOUND_BOX.w, INBOUND_BOX.h, 8);
  ctx.fill();
  ctx.strokeStyle = fs.surge ? "#fb923c" : "#26365a";
  ctx.lineWidth = fs.surge ? 2 : 1;
  ctx.stroke();
  ctx.lineWidth = 1;
  ctx.fillStyle = "#9db0cf";
  ctx.font = "bold 15px Verdana, sans-serif";
  ctx.fillText("INBOUND", INBOUND_BOX.x + 8, INBOUND_BOX.y + 20);
  ctx.fillStyle = "#5b6f93";
  ctx.font = "10px Verdana, sans-serif";
  ctx.fillText("new orders arriving", INBOUND_BOX.x + 8, INBOUND_BOX.y + 32);
  ctx.fillText("(last 30 min)", INBOUND_BOX.x + 8, INBOUND_BOX.y + 43);
  ctx.fillStyle = "#e7eefb";
  ctx.font = "bold 30px Verdana, sans-serif";
  ctx.fillText(String(fs.recent30), INBOUND_BOX.x + 8, INBOUND_BOX.y + 72);
  ctx.fillStyle = "#9db0cf";
  ctx.font = "13px Verdana, sans-serif";
  ctx.fillText("arrived", INBOUND_BOX.x + 8, INBOUND_BOX.y + 92);
  ctx.fillText("last 30 min", INBOUND_BOX.x + 8, INBOUND_BOX.y + 108);
  ctx.fillStyle = "#5b6f93";
  ctx.font = "12px Verdana, sans-serif";
  ctx.fillText("avg / 30 min: " + rt.expected30.toFixed(0), INBOUND_BOX.x + 8, INBOUND_BOX.y + 118);
  ctx.fillStyle = "#24334f";
  ctx.fillRect(INBOUND_BOX.x + 8, INBOUND_BOX.y + 130, INBOUND_BOX.w - 16, 8);
  ctx.fillStyle = overtime ? "#fb923c" : "#38bdf8";
  var frac = clamp(fs.t / rt.horizon, 0, 1);
  ctx.fillRect(INBOUND_BOX.x + 8, INBOUND_BOX.y + 130, (INBOUND_BOX.w - 16) * frac, 8);
  ctx.fillStyle = "#9db0cf";
  ctx.font = "12px Verdana, sans-serif";
  ctx.fillText(fmtClock(fs.t) + "  (t=" + Math.floor(fs.t) + ")", INBOUND_BOX.x + 8, INBOUND_BOX.y + 156);

  // Pick zones.
  for (i = 0; i < rt.zones.length; i++) {
    var zb = ZONE_BOX[i];
    ctx.fillStyle = "#111c33";
    roundRect(ctx, zb.x, zb.y, zb.w, zb.h, 8);
    ctx.fill();
    ctx.strokeStyle = "#26365a";
    ctx.stroke();
    ctx.strokeStyle = "#1c2947";
    for (var sh = 1; sh <= 3; sh++) {
      var sy = zb.y + 42 + (zb.h - 50) * sh / 4;
      ctx.beginPath(); ctx.moveTo(zb.x + 6, sy); ctx.lineTo(zb.x + zb.w - 6, sy); ctx.stroke();
    }
    ctx.fillStyle = "#9db0cf";
    ctx.font = "bold 15px Verdana, sans-serif";
    var zw = fs.zoneWaiting[i] ? fs.zoneWaiting[i].length : 0;
    ctx.fillText("ZONE " + rt.zones[i] + "  \u00b7  " + zw + " waiting", zb.x + 8, zb.y + 22);
    ctx.fillStyle = "#5b6f93";
    ctx.font = "11px Verdana, sans-serif";
    ctx.fillText("orders waiting to be picked here", zb.x + 8, zb.y + 36);
    if (fs.zoneWaiting[i]) {
      drawDotGrid(ctx, fs.zoneWaiting[i], fs.t, zb.x + 8, zb.y + 44, zb.w - 16, zb.h - 66, 14, 126, fs.hoverDots);
    }
    if (fs.hoverBoxes) fs.hoverBoxes.push({ x: zb.x, y: zb.y, w: zb.w, h: zb.h,
      tip: "Zone " + rt.zones[i] + " \u2014 orders waiting to be picked here. Each dot = 1 order (green slack > 60 min, amber due within 60 min, red late)." });
  }

  // Pack buffer.
  ctx.fillStyle = "#111c33";
  roundRect(ctx, BUFFER_BOX.x, BUFFER_BOX.y, BUFFER_BOX.w, BUFFER_BOX.h, 8);
  ctx.fill();
  ctx.strokeStyle = "#26365a";
  ctx.stroke();
  ctx.fillStyle = "#9db0cf";
  ctx.font = "bold 15px Verdana, sans-serif";
  ctx.fillText("PACK", BUFFER_BOX.x + 8, BUFFER_BOX.y + 22);
  ctx.fillText("BUFFER " + fs.bufferWaiting.length, BUFFER_BOX.x + 8, BUFFER_BOX.y + 42);
  ctx.fillStyle = "#5b6f93";
  ctx.font = "11px Verdana, sans-serif";
  ctx.fillText("picked, waiting", BUFFER_BOX.x + 8, BUFFER_BOX.y + 56);
  ctx.fillText("for a packing station", BUFFER_BOX.x + 8, BUFFER_BOX.y + 69);
  drawDotGrid(ctx, fs.bufferWaiting, fs.t, BUFFER_BOX.x + 8, BUFFER_BOX.y + 78,
              BUFFER_BOX.w - 16, BUFFER_BOX.h - 100, 5, 150, fs.hoverDots);
  if (fs.hoverBoxes) fs.hoverBoxes.push({ x: BUFFER_BOX.x, y: BUFFER_BOX.y, w: BUFFER_BOX.w, h: BUFFER_BOX.h,
    tip: "Pack buffer \u2014 picked, waiting for a packing station. Each dot = 1 order." });

  // Stations: neutral borders for idle / busy (state is text, not
  // color); only a broken station may use red, with a hatched fill so
  // "red border = broken station" stays distinct from "red dot = late order".
  for (i = 0; i < rt.stations.length; i++) {
    var sb = STATION_BOXES[i], stt = fs.stations[i];
    ctx.fillStyle = stt.down ? "#2a1420" : "#111c33";
    roundRect(ctx, sb.x, sb.y, sb.w, sb.h, 8);
    ctx.fill();
    if (stt.down) {
      // Red hatch: broken stations are striped, never a flat color.
      ctx.save();
      ctx.beginPath();
      ctx.rect(sb.x, sb.y, sb.w, sb.h);
      ctx.clip();
      ctx.strokeStyle = "rgba(248,113,113,0.45)";
      ctx.lineWidth = 3;
      var hx;
      for (hx = sb.x - sb.h; hx < sb.x + sb.w; hx += 12) {
        ctx.beginPath();
        ctx.moveTo(hx, sb.y + sb.h);
        ctx.lineTo(hx + sb.h, sb.y);
        ctx.stroke();
      }
      ctx.restore();
    }
    ctx.strokeStyle = stt.down ? "#f87171" : "#8fa3c7";
    ctx.lineWidth = stt.down ? 2 + pulse : (stt.busy ? 2.5 : 1);
    // Re-trace the rounded path before stroking (the hatch clip above
    // replaced the current path with a plain rectangle).
    roundRect(ctx, sb.x, sb.y, sb.w, sb.h, 8);
    ctx.stroke();
    ctx.lineWidth = 1;
    var sa = stationAnchor(i);
    ctx.fillStyle = "#9db0cf";
    ctx.font = "bold 15px Verdana, sans-serif";
    ctx.fillText(stt.id + " \u00d7" + rt.stations[i].speed, sb.x + 8, sb.y + 24);
    ctx.font = "13px Verdana, sans-serif";
    ctx.fillStyle = stt.down ? "#f87171" : "#5b6f93";
    // Two short lines: the worker badge sits mid-box on the right, so one
    // long line would run into it.
    var stateTxt = stt.down ? "\u2715 DOWN" : (stt.busy ? "\u25cf busy" : "\u25cb idle");
    ctx.fillText(stateTxt, sb.x + 8, sb.y + 44);
    if (stt.busy && !stt.down) {
      ctx.font = "11px Verdana, sans-serif";
      ctx.fillText("order " + stt.busy.order, sb.x + 8, sb.y + 60);
    }
    ctx.fillStyle = "#5b6f93";
    ctx.font = "11px Verdana, sans-serif";
    ctx.fillText("packing station", sb.x + 8, sb.y + sb.h - 10);
    if (stt.down) {
      ctx.save();
      ctx.globalAlpha = 0.6 + 0.4 * pulse;
      ctx.strokeStyle = "#f87171";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(sb.x + 6, sb.y + 6); ctx.lineTo(sb.x + sb.w - 6, sb.y + sb.h - 6);
      ctx.moveTo(sb.x + sb.w - 6, sb.y + 6); ctx.lineTo(sb.x + 6, sb.y + sb.h - 6);
      ctx.stroke();
      ctx.restore();
      ctx.lineWidth = 1;
      ctx.fillStyle = "#f87171";
      ctx.font = "bold 16px Verdana, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("DOWN", sb.x + sb.w / 2 - 20, sb.y + sb.h - 28);
      ctx.textAlign = "left";
    } else if (stt.busy) {
      var bo = rt.orders[stt.busy.order];
      if (bo) {
        drawDot(ctx, sa.x, sa.y - 24, 6, urgencyColor(bo, fs.t), bo.express);
        if (fs.hoverDots) fs.hoverDots.push({ x: sa.x, y: sa.y - 24, r: 9, order: bo });
      }
    }
    if (fs.hoverBoxes) fs.hoverBoxes.push({ x: sb.x, y: sb.y, w: sb.w, h: sb.h, station: i,
      tip: "Packing station " + stt.id + " (\u00d7" + rt.stations[i].speed + ") \u2014 " +
        (stt.down ? "DOWN (broken). Red hatched border = broken station." :
          (stt.busy ? "busy, packing order " + stt.busy.order + "." : "idle.")) });
  }

  // Outbound dock.
  ctx.fillStyle = "#111c33";
  roundRect(ctx, DOCK_BOX.x, DOCK_BOX.y, DOCK_BOX.w, DOCK_BOX.h, 8);
  ctx.fill();
  ctx.strokeStyle = "#26365a";
  ctx.stroke();
  ctx.fillStyle = "#9db0cf";
  ctx.font = "bold 15px Verdana, sans-serif";
  ctx.fillText("OUTBOUND DOCK", DOCK_BOX.x + 8, DOCK_BOX.y + 22);
  ctx.fillStyle = "#5b6f93";
  ctx.font = "11px Verdana, sans-serif";
  ctx.fillText("shipped orders:", DOCK_BOX.x + 8, DOCK_BOX.y + 36);
  ctx.fillText("each square = 1 order", DOCK_BOX.x + 8, DOCK_BOX.y + 49);
  ctx.fillText("(green on time, red late)", DOCK_BOX.x + 8, DOCK_BOX.y + 62);
  var halves = [
    { label: "ON TIME", n: fs.onTime, color: "#34d399", x: DOCK_BOX.x + 8 },
    { label: "LATE", n: fs.late, color: "#f87171", x: DOCK_BOX.x + DOCK_BOX.w / 2 + 4 }
  ];
  for (var hh = 0; hh < 2; hh++) {
    var hf = halves[hh];
    ctx.fillStyle = hf.color;
    ctx.font = "bold 28px Verdana, sans-serif";
    ctx.fillText(String(hf.n), hf.x, DOCK_BOX.y + 100);
    ctx.fillStyle = "#9db0cf";
    ctx.font = "13px Verdana, sans-serif";
    ctx.fillText(hf.label, hf.x, DOCK_BOX.y + 118);
    var shown = Math.min(hf.n, 20);
    for (var pp = 0; pp < shown; pp++) {
      var px = hf.x + (pp % 4) * 20;
      var py = DOCK_BOX.y + 122 + Math.floor(pp / 4) * 16;
      ctx.fillStyle = hf.color;
      ctx.globalAlpha = 0.85;
      ctx.fillRect(px, py, 15, 11);
      ctx.globalAlpha = 1;
    }
    if (hf.n > shown) {
      // Overflow sits right below the last square row, clear of "done N".
      var rows = Math.max(1, Math.ceil(shown / 4));
      ctx.fillStyle = "#e7eefb";
      ctx.font = "bold 14px Verdana, sans-serif";
      ctx.fillText("+" + (hf.n - shown) + " more", hf.x, DOCK_BOX.y + 122 + rows * 16 + 12);
    }
  }
  if (fs.hoverBoxes) fs.hoverBoxes.push({ x: DOCK_BOX.x, y: DOCK_BOX.y, w: DOCK_BOX.w, h: DOCK_BOX.h,
    tip: "Outbound dock \u2014 shipped orders: each square = 1 order (green on time, red late)." });
  ctx.fillStyle = "#5b6f93";
  ctx.font = "13px Verdana, sans-serif";
  ctx.fillText("done " + fs.done + "  \u00b7  waiting " + fs.waiting,
               DOCK_BOX.x + 8, DOCK_BOX.y + DOCK_BOX.h - 12);

  // Live panel.
  ctx.fillStyle = "#111c33";
  roundRect(ctx, LIVE_BOX.x, LIVE_BOX.y, LIVE_BOX.w, LIVE_BOX.h, 8);
  ctx.fill();
  ctx.strokeStyle = "#26365a";
  ctx.stroke();
  ctx.fillStyle = "#9db0cf";
  ctx.font = "bold 15px Verdana, sans-serif";
  ctx.fillText("LIVE", LIVE_BOX.x + 8, LIVE_BOX.y + 22);
  ctx.font = "14px Verdana, sans-serif";
  ctx.fillStyle = "#e7eefb";
  ctx.fillText("picking  " + fs.pickingCount, LIVE_BOX.x + 8, LIVE_BOX.y + 48);
  ctx.fillText("packing  " + fs.packingCount, LIVE_BOX.x + 8, LIVE_BOX.y + 70);
  ctx.fillText("waiting  " + fs.waiting, LIVE_BOX.x + 8, LIVE_BOX.y + 92);
  var downIds = fs.stations.filter(function (s) { return s.down; }).map(function (s) { return s.id; });
  var absIds = [];
  for (var aw = 0; aw < rt.workers.length; aw++) {
    if (fs.poses[aw].mode === "absent") absIds.push(rt.workers[aw].id);
  }
  ctx.fillStyle = downIds.length ? "#f87171" : "#5b6f93";
  ctx.fillText("stations down: " + (downIds.length ? downIds.join(", ") : "\u2014"),
               LIVE_BOX.x + 8, LIVE_BOX.y + 114);
  ctx.fillStyle = "#9db0cf";
  var absLine = "absent: " + (absIds.length ? absIds.join(", ") : "\u2014");
  if (absLine.length > 30) absLine = "absent (" + absIds.length + "): " + absIds.slice(0, 4).join(", ") + "\u2026";
  ctx.fillText(absLine, LIVE_BOX.x + 8, LIVE_BOX.y + 136);
  ctx.fillStyle = "#5b6f93";
  ctx.font = "13px Verdana, sans-serif";
  var otPct = fs.done > 0 ? (100 * fs.onTime / fs.done).toFixed(1) + "% on time" : "no completions yet";
  ctx.fillText(otPct, LIVE_BOX.x + 8, LIVE_BOX.y + 162);
  var endNote = fs.t >= rt.endTime ? "episode ended t=" + rt.endTime.toFixed(0)
                                   : "shift ends " + fmtClock(rt.shiftEnd);
  ctx.fillText(endNote, LIVE_BOX.x + 8, LIVE_BOX.y + 184);

  // Transitions: drops, bounces, flights.
  for (k = 0; k < fs.dropping.length; k++) {
    var dr = fs.dropping[k];
    var za2 = zoneAnchor(dr.order.zone);
    var ix = INBOUND_BOX.x + INBOUND_BOX.w / 2, iy = INBOUND_BOX.y + 60;
    var e3 = dr.p * dr.p * (3 - 2 * dr.p);
    drawDot(ctx, lerp(ix, za2.x, e3), lerp(iy, za2.y, e3), 4.5, urgencyColor(dr.order, fs.t), dr.order.express);
  }
  for (k = 0; k < fs.bouncing.length; k++) {
    var bn = fs.bouncing[k];
    var sa2 = stationAnchor(bn.pack.station), ba2 = bufferAnchor();
    var arc = Math.sin(bn.p * Math.PI) * 26;
    drawDot(ctx, lerp(sa2.x, ba2.x, bn.p), lerp(sa2.y, ba2.y, bn.p) - arc, 5,
            urgencyColor(bn.order, fs.t), bn.order.express);
  }
  for (k = 0; k < fs.flying.length; k++) {
    var fl = fs.flying[k];
    var sa3 = stationAnchor(fl.pack.station), da = dockAnchor();
    var arc2 = Math.sin(fl.p * Math.PI) * 40;
    ctx.fillStyle = fl.pack.outcome === 1 ? "#34d399" : "#f87171";
    ctx.fillRect(lerp(sa3.x, da.x, fl.p) - 5, lerp(sa3.y, da.y, fl.p) - arc2 - 4, 10, 8);
  }

  // Workers on top (pickers show their batch while carrying it home).
  for (k = 0; k < fs.poses.length; k++) {
    var pose = fs.poses[k];
    var kind = rt.workers[pose.wi].kind;
    var sub = pose.mode === "pick" ? ("pick " + rt.zones[pose.task.zone]) :
      (pose.mode === "pack" ? ("pack " + rt.stations[pose.task.station].id) : pose.mode);
    drawWorker(ctx, pose, kind, (pose.mode === "idle" || pose.mode === "absent") ? null : sub);
    if (fs.hoverWorkers) fs.hoverWorkers.push({ x: pose.x, y: pose.y, r: 20, wi: pose.wi });
    if (pose.mode === "pick" && pose.progress >= 0.6 && pose.task.orders.length > 1) {
      for (var b2 = 0; b2 < Math.min(pose.task.orders.length, 4); b2++) {
        var bo2 = rt.orders[pose.task.orders[b2]];
        if (!bo2) continue;
        drawDot(ctx, pose.x - 12 + b2 * 8, pose.y - 16, 3.2, urgencyColor(bo2, fs.t), bo2.express);
      }
    }
  }
  if (fs.hoverBoxes) {
    fs.hoverBoxes.push({ x: INBOUND_BOX.x, y: INBOUND_BOX.y, w: INBOUND_BOX.w, h: INBOUND_BOX.h,
      tip: "Inbound \u2014 new orders arriving (last 30 min). The number is how many orders arrived in the last 30 minutes." });
    fs.hoverBoxes.push({ x: CREW_BOX.x, y: CREW_BOX.y, w: CREW_BOX.w, h: CREW_BOX.h,
      tip: "Crew \u2014 idle workers wait here. Rounded squares are workers (P picker, K packer, F flex); grey = away (off shift)." });
  }

  // Crew strip (compact): idle workers stand in one row, absent greyed.
  ctx.fillStyle = "#111c33";
  roundRect(ctx, CREW_BOX.x, CREW_BOX.y, CREW_BOX.w, CREW_BOX.h, 8);
  ctx.fill();
  ctx.strokeStyle = "#26365a";
  ctx.stroke();
  ctx.fillStyle = "#9db0cf";
  ctx.font = "bold 14px Verdana, sans-serif";
  var idleN = fs.poses.filter(function (qq) { return qq.mode === "idle"; }).length;
  ctx.fillText("CREW  \u00b7  " + idleN + " idle", CREW_BOX.x + 8, CREW_BOX.y + 22);
  ctx.fillStyle = "#5b6f93";
  ctx.font = "12px Verdana, sans-serif";
  ctx.fillText("pickers / packers / flex", CREW_BOX.x + CREW_BOX.w - 190, CREW_BOX.y + 22);
  ctx.fillStyle = "#5b6f93";
  ctx.font = "12px Verdana, sans-serif";
  var crewBits = fs.poses.map(function (qq) {
    return qq.mode === "absent" ? qq.id + " (away)" : qq.id + " " + qq.mode;
  });
  ctx.fillText(crewBits.join("  \u00b7  ").slice(0, 160), CREW_BOX.x + 8, CREW_BOX.y + 60);
}

/* ------------------------------------------------------------------ */
/* Mount: DOM, shared clock, timeline, HUD.                            */
/* ------------------------------------------------------------------ */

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

function setKpi(node, text) {
  var b = node.querySelector("b");
  if (b) b.textContent = text; else node.textContent = text;
}

/* Hover tooltips: each frame drawFloor records hit targets on fs
 * (hoverDots, hoverWorkers, hoverBoxes); the canvas mousemove handler
 * below resolves the topmost target into a plain-words tooltip. */
function orderTip(o, t) {
  var slack = o.due - t;
  var when = slack <= 0 ? (Math.ceil(-slack) + " min late") : ("due in " + Math.ceil(slack) + " min");
  return "Order " + o.id + " \u2014 " + (o.express ? "express" : "standard") +
    ", due " + fmtClock(o.due) + " (" + when + "). Each dot = 1 order.";
}
function workerTip(rt, wi, pose) {
  var kind = rt.workers[wi].kind;
  var name = (KIND_NAME[kind] || kind) + " " + pose.id;
  var letter = KIND_LETTER[kind] || "?";
  if (pose.mode === "absent") return name + " (" + letter + ") \u2014 away (off shift).";
  if (pose.mode === "pick") return name + " (" + letter + ") \u2014 picking " +
    pose.task.orders.length + " order(s) in zone " + rt.zones[pose.task.zone] + ".";
  if (pose.mode === "pack") return name + " (" + letter + ") \u2014 packing order " +
    pose.task.order + " at station " + rt.stations[pose.task.station].id + ".";
  return name + " (" + letter + ") \u2014 idle, waiting for work.";
}
function findHover(f, lx, ly) {
  var fs = f.fs, i;
  if (!fs) return null;
  for (i = 0; i < fs.hoverWorkers.length; i++) {
    var w = fs.hoverWorkers[i];
    if (Math.abs(lx - w.x) <= w.r && Math.abs(ly - w.y) <= w.r + 14) {
      return workerTip(f.rt, w.wi, fs.poses[w.wi]);
    }
  }
  for (i = 0; i < fs.hoverDots.length; i++) {
    var d = fs.hoverDots[i];
    var dx = lx - d.x, dy = ly - d.y;
    if (dx * dx + dy * dy <= d.r * d.r) return orderTip(d.order, fs.t);
  }
  for (i = fs.hoverBoxes.length - 1; i >= 0; i--) {
    var b = fs.hoverBoxes[i];
    if (lx >= b.x && lx <= b.x + b.w && ly >= b.y && ly <= b.y + b.h) return b.tip;
  }
  return null;
}

/* One-screen guide: the five flow steps, then what each shape and
 * color means. Opened with the "?" toolbar button. */
function guideHtml() {
  return "" +
  "<div class=\"op-guide\" role=\"dialog\" aria-label=\"How to read the floor\">" +
  "<h2>How to read the floor <span class=\"op-guide-x\" data-close=\"1\" title=\"Close\">\u2715</span></h2>" +
  "<ol class=\"op-steps\">" +
  "<li><b>1. Arrive.</b> New orders appear at INBOUND (the count = arrivals in the last 30 min).</li>" +
  "<li><b>2. Wait in zone.</b> Each order waits as a dot in its pick zone (A, B, C).</li>" +
  "<li><b>3. Picked.</b> A worker (rounded square with P, K or F) carries the dot to the pack buffer.</li>" +
  "<li><b>4. Wait at the pack buffer.</b> Picked orders wait for a free packing station.</li>" +
  "<li><b>5. Packed and shipped.</b> A station packs the order; a square flies to the outbound dock.</li>" +
  "</ol>" +
  "<h3>Shapes and colors</h3>" +
  "<ul class=\"op-keys\">" +
  "<li><span class=\"op-swatch\" style=\"background:#34d399\"></span><b>green dot</b> \u2014 order with slack &gt; 60 min before its deadline</li>" +
  "<li><span class=\"op-swatch\" style=\"background:#fbbf24\"></span><b>amber dot</b> \u2014 order due within 60 min</li>" +
  "<li><span class=\"op-swatch\" style=\"background:#f87171\"></span><b>red dot</b> \u2014 late order</li>" +
  "<li><span class=\"op-swatch\" style=\"background:#34d399;border:2px solid #ffffff\"></span><b>white ring</b> \u2014 express order</li>" +
  "<li><span class=\"op-wbadge\" style=\"background:#3b82f6\">P</span><b>blue square \u201cP\u201d</b> \u2014 picker</li>" +
  "<li><span class=\"op-wbadge\" style=\"background:#2dd4bf\">K</span><b>teal square \u201cK\u201d</b> \u2014 packer</li>" +
  "<li><span class=\"op-wbadge\" style=\"background:#a78bfa\">F</span><b>violet square \u201cF\u201d</b> \u2014 flex worker</li>" +
  "<li><span class=\"op-wbadge\" style=\"background:#5b6f93\">\u2014</span><b>grey square</b> \u2014 worker away (off shift)</li>" +
  "<li><span class=\"op-stbox\" style=\"border-color:#8fa3c7\"></span><b>neutral border</b> \u2014 packing station idle (\u25cb) or busy (\u25cf); read the state text</li>" +
  "<li><span class=\"op-stbox op-hatch\"></span><b>red hatched border</b> \u2014 broken station (compare: red <i>dot</i> = late <i>order</i>)</li>" +
  "<li><span class=\"op-dsq\" style=\"background:#34d399\"></span><span class=\"op-dsq\" style=\"background:#f87171\"></span><b>dock squares</b> \u2014 shipped orders, 1 square each (green on time, red late)</li>" +
  "</ul>" +
  "<p class=\"op-note\">Hover anything on the floor for a plain-words tooltip. Space = play/pause, \u2190/\u2192 = \u00b11 min.</p>" +
  "<button type=\"button\" data-close=\"1\">Close</button>" +
  "</div>";
}

function mount(container, payloads, opts) {
  opts = opts || {};
  if (typeof container === "string") container = document.querySelector(container);
  var rts = payloads.map(preprocess);
  var horizon = 0, shiftEnd = 480;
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
  container.appendChild(root);

  // Toolbar.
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
  var clock = el("span", "op-clock", fmtClock(S.t));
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
  var guideBack = el("div", "op-guide-backdrop", guideHtml());
  guideBack.style.display = "none";
  root.appendChild(guideBack);
  function toggleGuide(show) {
    guideBack.style.display = show ? "" : "none";
  }
  guideBack.addEventListener("click", function (ev) {
    if (ev.target === guideBack || ev.target.getAttribute("data-close")) toggleGuide(false);
  });
  var helpBtn = el("button", null, "?");
  helpBtn.type = "button";
  helpBtn.title = "How to read the floor (guide)";
  helpBtn.setAttribute("aria-label", "How to read the floor (guide)");
  helpBtn.addEventListener("click", function () { toggleGuide(guideBack.style.display === "none"); });
  bar.appendChild(helpBtn);

  // Floors.
  var floorsDiv = el("div", "op-floors");
  root.appendChild(floorsDiv);
  var mountTag = "f" + mounts.length + "_";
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
    var hud = el("div", "op-hud");
    box.appendChild(hud);
    function kpi(label) {
      var s = el("span", "op-kpi", esc(label) + " <b>0</b>");
      hud.appendChild(s);
      return s;
    }
    var kClock = kpi("clock"), kDone = kpi("done"), kOn = kpi("on time");
    var kLate = kpi("late"), kWait = kpi("waiting");
    void mountTag;
    var kRate = el("span", "op-kpi", "on-time <b>0%</b><span class=\"op-gauge\"><span></span></span>");
    hud.appendChild(kRate);
    var kOt = el("span", "op-kpi ot", "OVERTIME");
    kOt.style.display = "none";
    hud.appendChild(kOt);
    var canvas = document.createElement("canvas");
    canvas.className = "op-canvas";
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", "animated warehouse floor");
    box.appendChild(canvas);
    var ctx = setupCanvas(canvas, W, H);
    var tip = el("div", "op-tip");
    tip.style.display = "none";
    box.appendChild(tip);
    var fl = {
      rt: rt, box: box, lead: lead, ctx: ctx, tip: tip,
      kClock: kClock, kDone: kDone, kOn: kOn, kLate: kLate,
      kWait: kWait, kRate: kRate, kOt: kOt, fs: null
    };
    (function (F) {
      F.box.addEventListener("mousemove", function (ev) {
        var rect = canvas.getBoundingClientRect();
        if (!rect.width) return;
        var lx = (ev.clientX - rect.left) * W / rect.width;
        var ly = (ev.clientY - rect.top) * H / rect.height;
        var txt = findHover(F, lx, ly);
        if (!txt) { F.tip.style.display = "none"; return; }
        F.tip.textContent = txt;
        F.tip.style.display = "";
        var bx = F.box.getBoundingClientRect();
        var px = ev.clientX - bx.left + 14, py = ev.clientY - bx.top + 12;
        F.tip.style.left = Math.min(px, Math.max(0, bx.width - 260)) + "px";
        F.tip.style.top = py + "px";
      });
      F.box.addEventListener("mouseleave", function () { F.tip.style.display = "none"; });
    })(fl);
    return fl;
  });

  // Timeline with per-floor sparklines.
  var tl = el("div", "op-timeline");
  root.appendChild(tl);
  tl.appendChild(el("h4", null, "Waiting over time (per floor) \u00b7 disruptions \u00b7 surge shading"));
  var tlCanvas = document.createElement("canvas");
  tl.appendChild(tlCanvas);
  // Full floor names live here (ellipsized only when very long, with a
  // tooltip); the canvas row labels stay short so lines never overlap.
  var tlLegend = el("div", "op-tl-legend");
  tl.appendChild(tlLegend);
  rts.forEach(function (rt, fi) {
    var item = el("span", "op-tl-item",
      "<span class=\"op-swatch\" style=\"background:" +
      FLOOR_COLORS[fi % FLOOR_COLORS.length] + "\"></span>" + esc(ellipsize(rt.payload.label || ("floor " + (fi + 1)), 64)));
    item.title = rt.payload.label || ("floor " + (fi + 1));
    tlLegend.appendChild(item);
  });
  var TL_W = 940, ROW_H = 44, TL_H = 30 + ROW_H * rts.length;
  var tlCtx = setupCanvas(tlCanvas, TL_W, TL_H);

  root.appendChild(el("div", "op-legend",
    "<span><span class=\"op-swatch\" style=\"background:#34d399\"></span>green dot: slack &gt; 60 min</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#fbbf24\"></span>amber dot: due within 60 min</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#f87171\"></span>red dot: late order</span>" +
    "<span><span class=\"op-swatch\" style=\"background:#34d399;border:2px solid #ffffff\"></span>white ring: express</span>" +
    "<span><span class=\"op-wbadge\" style=\"background:#3b82f6\">P</span>picker</span>" +
    "<span><span class=\"op-wbadge\" style=\"background:#2dd4bf\">K</span>packer</span>" +
    "<span><span class=\"op-wbadge\" style=\"background:#a78bfa\">F</span>flex</span>" +
    "<span><span class=\"op-wbadge\" style=\"background:#5b6f93\">&ndash;</span>away</span>" +
    "<span><span class=\"op-stbox\" style=\"border-color:#8fa3c7\"></span>neutral border: station idle/busy</span>" +
    "<span><span class=\"op-stbox op-hatch\"></span>red border: broken station</span>" +
    "<span><span class=\"op-dsq\" style=\"background:#34d399\"></span><span class=\"op-dsq\" style=\"background:#f87171\"></span>dock square = 1 shipped order</span>" +
    "<span class=\"op-note\">space = play/pause \u00b7 \u2190/\u2192 = \u00b11 min \u00b7 hover the floor for details</span>"));

  function fireTime() {
    for (var i = 0; i < S.listeners.length; i++) {
      try { S.listeners[i](S.t); } catch (e) { /* listeners must not stop the clock */ }
    }
  }

  function render(nowMs) {
    var fi, f;
    var onTimes = floors.map(function (fl) { return fl.fs ? fl.fs.onTime : 0; });
    for (fi = 0; fi < floors.length; fi++) {
      f = floors[fi];
      f.fs = floorState(f.rt, S.t);
      drawFloor(f.ctx, f.rt, f.fs, nowMs);
      var pct = f.fs.done > 0 ? (100 * f.fs.onTime / f.fs.done).toFixed(1) + "%" : "\u2014";
      var hud = [fmtClock(S.t), String(f.fs.done), String(f.fs.onTime),
                 String(f.fs.late), String(f.fs.waiting), pct];
      var prev = S.lastHud[fi];
      if (!prev || prev.join("|") !== hud.join("|")) {
        setKpi(f.kClock, hud[0]); setKpi(f.kDone, hud[1]); setKpi(f.kOn, hud[2]);
        setKpi(f.kLate, hud[3]); setKpi(f.kWait, hud[4]);
        f.kRate.querySelector("b").textContent = hud[5];
        f.kRate.querySelector(".op-gauge > span").style.width =
          (f.fs.done > 0 ? (100 * f.fs.onTime / f.fs.done).toFixed(1) + "%" : "0%");
        S.lastHud[fi] = hud;
      }
      f.kOt.style.display = S.t >= f.rt.shiftEnd ? "" : "none";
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
    var fi, m;
    for (fi = 0; fi < rts.length; fi++) {
      var y0 = MT + fi * ROW_H;
      var inRun = false, runStart = 0;
      for (m = 0; m <= horizon; m++) {
        var sg = !!rts[fi].surgeAt[m];
        if (sg && !inRun) { inRun = true; runStart = m; }
        if (!sg && inRun) {
          ctx.fillStyle = "rgba(251,146,60,0.13)";
          ctx.fillRect(X(runStart), y0, X(m) - X(runStart), ROW_H - 14);
          inRun = false;
        }
      }
      if (inRun) {
        ctx.fillStyle = "rgba(251,146,60,0.13)";
        ctx.fillRect(X(runStart), y0, X(horizon) - X(runStart), ROW_H - 14);
      }
    }
    for (fi = 0; fi < rts.length; fi++) {
      var rt = rts[fi], y1 = MT + fi * ROW_H;
      var series = rt.payload.series;
      var maxW = 1, k;
      for (k = 0; k < series.waiting.length; k++) maxW = Math.max(maxW, series.waiting[k]);
      ctx.strokeStyle = FLOOR_COLORS[fi % FLOOR_COLORS.length];
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      for (k = 0; k < series.waiting.length; k++) {
        var px = X(k), py = y1 + (ROW_H - 16) * (1 - series.waiting[k] / maxW) + 2;
        if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.stroke();
      ctx.lineWidth = 1;
      ctx.fillStyle = "#9db0cf";
      ctx.font = "12px Verdana, sans-serif";
      ctx.fillText(ellipsize(rt.payload.label || ("floor " + (fi + 1)), 20), 2, y1 + 14);
      ctx.fillStyle = "#5b6f93";
      ctx.fillText(String(maxW), 2, y1 + 26);
      var dis = rt.payload.disruptions || [];
      for (var dd = 0; dd < dis.length; dd++) {
        var dx = X(dis[dd][0]);
        var stationEv = dis[dd][1].indexOf("station") === 0;
        ctx.fillStyle = stationEv ? "#f87171" : "#93a3b8";
        if (stationEv) {
          ctx.beginPath(); ctx.arc(dx, y1 + ROW_H - 8, 3, 0, 6.2832); ctx.fill();
        } else {
          ctx.fillRect(dx - 2.5, y1 + ROW_H - 11, 5, 5);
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
    var orderBuckets = { not_arrived: 0, waiting_pick: 0, picking: 0, waiting_pack: 0, packing: 0, done: 0 };
    for (var i = 0; i < rt.orders.length; i++) {
      orderBuckets[orderState(rt.orders[i], tt)]++;
    }
    return {
      t: tt, label: rt.payload.label,
      counters: {
        done: fs.done, on_time: fs.onTime, late: fs.late, waiting: fs.waiting,
        picking: fs.pickingCount, packing: fs.packingCount
      },
      orders: orderBuckets,
      workers: fs.poses.map(function (pz) {
        return { id: pz.id, mode: pz.mode, x: pz.x, y: pz.y, alpha: pz.alpha };
      }),
      stations: fs.stations.map(function (s) {
        return { id: s.id, down: s.down, busy: !!s.busy };
      })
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

global.OpsFloor = {
  mount: mount,
  debugState: function (t, floorIdx) {
    if (!mounts.length) throw new Error("OpsFloor: nothing mounted");
    return mounts[0].debugState(t, floorIdx);
  },
  version: "anim-1"
};

})(typeof window !== "undefined" ? window : this);

