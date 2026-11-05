/* Layout editor, "Edit your floor" (LAY1, drag to place: LAY2). Classic IIFE, no dependencies.
 * Edits the real config layout fields inside their bounds, draws a live top-down
 * preview, and writes the values into the owner's config the way the questions
 * door does (the intake answers route), then adds the fields that door cannot set.
 * LAY2: PACK, each truck dock, the unloading door and the floor's edges are handles on the drawing.
 * Dragged parts are written as pack_at / dock_at / in_at (shares 0..1 of the floor width); parts
 * that were never moved stay automatic and are not written.
 * Plain labels, no hover-only content. The pure functions also load under node. */
(function (global) {
"use strict";
// The bounds of the real floor config (opsr/lab/floor_config.floor_bounds); a test keeps them equal.
var BOUNDS = {
  n_aisles: [4, 40], bays_per_side: [8, 60], n_blocks: [1, 3],
  n_pack_stations: [1, 8], n_docks: [1, 6], staging_lanes: [1, 6],
  depot: ["left", "center", "right"], flow: ["U", "I"]
};
// The standard floor: what a new owner starts from (the default config).
var STANDARD = { n_aisles: 10, bays_per_side: 16, n_blocks: 1, n_pack_stations: 1, n_docks: 1,
  staging_lanes: 1, depot: "left", narrow: false, flow: "U" };
var KEYS = ["n_aisles", "bays_per_side", "n_blocks", "n_pack_stations", "n_docks", "staging_lanes",
  "depot", "narrow", "flow"];
// The dragged positions, same names as the config's layout fields (floor_config.POSITION_KEYS).
var POSITION_KEYS = ["pack_at", "dock_at", "in_at"];
// The aisle pitch, bay width and cross-aisle width the drawing uses when the config does not say.
var DEFAULT_DIMS = { pitch: 3.2, bay: 1.2, cross: 2.4 };
// Docks keep this share of the floor width between them and from the walls.
var DOCK_GAP = 0.06, DOCK_EDGE = 0.03;
var KEY_STEP = 0.02;
var VW = 640, VH = 480, MX = 16, TOP = 26, STRIP = 112;
// One control per config layout field: its config path, plain label and kind.
var CONTROLS = [
  { key: "n_aisles", path: "layout.n_aisles", kind: "int", label: "Aisles",
    help: "Rows of shelves, each with a lane to walk down" },
  { key: "bays_per_side", path: "layout.bays_per_side", kind: "int", label: "Bays along each side of an aisle",
    help: "How many shelf sections you pass walking down one side" },
  { key: "n_blocks", path: "layout.n_blocks", kind: "int", label: "Blocks of aisles",
    help: "Cross-aisles split the aisles into blocks: 1 block means no cross-aisle in the middle" },
  { key: "n_pack_stations", path: "layout.n_pack_stations", kind: "int", label: "Packing benches" },
  { key: "n_docks", path: "layout.n_docks", kind: "int", label: "Truck docks" },
  { key: "staging_lanes", path: "layout.staging_lanes", kind: "int", label: "Staging lanes at each dock" },
  { key: "depot", path: "layout.depot", kind: "choice", label: "Where PACK is",
    options: [["left", "Left end"], ["center", "Middle"], ["right", "Right end"]] },
  { key: "narrow", path: "layout.narrow", kind: "bool", label: "Narrow aisles" },
  { key: "flow", path: "layout.flow", kind: "choice", label: "Flow of goods",
    options: [["U", "U-shaped: goods come in and go out at the PACK side"],
      ["I", "Straight through: goods come in at the far end and go out at the PACK side"]] }
];
function controlOf(key) {
  for (var i = 0; i < CONTROLS.length; i++) if (CONTROLS[i].key === key) return CONTROLS[i];
  return null;
}
function copyPos(k, val) {
  if (k === "dock_at") return Array.isArray(val) ? val.slice() : null;
  return val === undefined ? null : val;
}
function clone(v) {
  var o = {};
  KEYS.forEach(function (k) { o[k] = v[k]; });
  POSITION_KEYS.forEach(function (k) { o[k] = copyPos(k, v[k]); });
  return o;
}
function merge(v, patch) {
  var o = clone(v);
  Object.keys(patch).forEach(function (k) { o[k] = copyPos(k, patch[k]); });
  return o;
}
function clampInt(key, v) {
  var b = BOUNDS[key];
  var n = Math.round(Number(v));
  if (!isFinite(n)) n = STANDARD[key];
  return Math.max(b[0], Math.min(b[1], n));
}
// One value forced into its bound; a value that makes no sense becomes the standard one.
function clampValue(key, v) {
  var c = controlOf(key);
  if (!c) return undefined;
  if (c.kind === "int") return clampInt(key, v);
  if (c.kind === "bool") return v === true || v === "true" || v === "yes";
  return BOUNDS[key].indexOf(v) >= 0 ? v : STANDARD[key];
}

/* ---------- pure position maths (a test calls these) ---------- */
function clamp(x, lo, hi) { return Math.max(lo, Math.min(hi, x)); }
function round3(x) { return Math.round(x * 1000) / 1000; }
// A dragged position is a number from 0 to 1, else null (automatic).
function shareOrNull(x) {
  if (typeof x !== "number" || !isFinite(x)) return null;
  return clamp(x, 0, 1);
}
// Screen to share and back: vx is an x in the drawing's own units, fr the frame from frameFor.
function shareOfX(vx, fr) { return clamp((vx - fr.x0) / fr.fw, 0, 1); }
function xOfShare(share, fr) { return fr.x0 + share * fr.fw; }
// PACK snaps to an aisle mouth, exactly as the engine does (opsr/dc/layout.py Layout.__init__).
function packIndex(share, n) { return Math.min(n - 1, Math.max(0, Math.floor(share * n))); }
function packShare(i, n) { return round3((i + 0.5) / n); }
function depotOfIndex(i, n) { return i <= 0 ? "left" : (i >= n - 1 ? "right" : "center"); }
function indexOfDepot(depot, n) { return depot === "left" ? 0 : (depot === "right" ? n - 1 : Math.floor(n / 2)); }
function packIndexOf(v) {
  return v.pack_at !== null && v.pack_at !== undefined ? packIndex(v.pack_at, v.n_aisles) : indexOfDepot(v.depot, v.n_aisles);
}
// The even spacing the engine uses when docks are not placed.
function autoDocks(n) {
  var out = [];
  for (var k = 0; k < n; k++) out.push(round3((k + 1) / (n + 1)));
  return out;
}
// Docks in order, each at least DOCK_GAP from the next and DOCK_EDGE from the walls.
function fixDocks(arr) {
  var n = arr.length, out = arr.map(function (x) { return clamp(Number(x) || 0, 0, 1); });
  var k;
  for (k = 0; k < n; k++) out[k] = Math.max(out[k], k ? out[k - 1] + DOCK_GAP : DOCK_EDGE);
  for (k = n - 1; k >= 0; k--) out[k] = Math.min(out[k], k < n - 1 ? out[k + 1] - DOCK_GAP : 1 - DOCK_EDGE);
  return out.map(round3);
}
// Move dock k (0-based) to a share; it stops at its neighbours, so the order never changes.
function moveDock(docks, k, share) {
  var out = docks.slice();
  var lo = k > 0 ? out[k - 1] + DOCK_GAP : DOCK_EDGE;
  var hi = k < out.length - 1 ? out[k + 1] - DOCK_GAP : 1 - DOCK_EDGE;
  out[k] = round3(hi < lo ? lo : clamp(share, lo, hi));
  return out;
}
// A new dock goes in the middle of the widest gap (walls count as ends).
function addDock(docks) {
  var pts = [0].concat(docks, [1]);
  var best = 0, at = 0;
  for (var i = 0; i < pts.length - 1; i++) {
    if (pts[i + 1] - pts[i] > best + 1e-9) { best = pts[i + 1] - pts[i]; at = i; }
  }
  var out = docks.slice();
  out.splice(at, 0, (pts[at] + pts[at + 1]) / 2);
  return fixDocks(out);
}
// Removing a dock drops the last one.
function removeDock(docks) { return docks.slice(0, Math.max(1, docks.length - 1)); }
// A dock list resized to n docks.
function resizeDocks(docks, n) {
  var out = docks.slice();
  while (out.length < n) out = addDock(out);
  while (out.length > n) out = removeDock(out);
  return out;
}
// The wall a drag point is on: the upper half of the floor is the back wall, the lower half the front wall.
function wallOfY(vy, fr) { return vy < (fr.y0 + fr.yb) / 2 ? "back" : "front"; }
function wallOfFlow(flow) { return flow === "I" ? "back" : "front"; }
function flowOfWall(wall) { return wall === "back" ? "I" : "U"; }
// The door's share along its wall: where it was dragged, or where the flow puts it by itself.
function doorShareOf(v, dims) {
  if (v.in_at !== null && v.in_at !== undefined) return v.in_at;
  var W = v.n_aisles * (dims || DEFAULT_DIMS).pitch;
  return round3(v.flow === "I" ? (W - 0.5) / W : 0.5 / W);
}
// The door's share clamped half a metre in from the corners, as the engine does.
function doorClamp(share, v, dims) {
  var W = v.n_aisles * (dims || DEFAULT_DIMS).pitch;
  return round3(clamp(share, 0.5 / W, 1 - 0.5 / W));
}
// The edges: the right edge sets the aisles, the back edge the bays along each side.
function aislesFromX(vx, fr) { return clampInt("n_aisles", (vx - fr.x0) / (fr.k * fr.pitch)); }
function baysFromY(vy, fr, blocks) {
  var D = (fr.yb - vy) / fr.k;
  return clampInt("bays_per_side", (D - (blocks + 1) * fr.cross) / fr.bay);
}
function dimsOf(layout) {
  var l = layout && typeof layout === "object" ? layout : {};
  function pick(v, lo, hi, d) { return typeof v === "number" && isFinite(v) && v >= lo && v <= hi ? v : d; }
  return { pitch: pick(l.aisle_pitch, 2.0, 6.0, DEFAULT_DIMS.pitch), bay: pick(l.bay_width, 0.8, 3.0, DEFAULT_DIMS.bay),
    cross: pick(l.cross_aisle_width, 1.5, 5.0, DEFAULT_DIMS.cross) };
}
// The drawing's frame: the floor's real proportions fitted into the drawing; frozen keeps the scale during an edge drag.
function frameFor(values, dims, frozen) {
  var d = dims || DEFAULT_DIMS;
  var W = values.n_aisles * d.pitch;
  var D = values.bays_per_side * d.bay + (values.n_blocks + 1) * d.cross;
  var availW = VW - 2 * MX, availH = VH - TOP - STRIP - 8;
  var k, fw, fh, x0, yb;
  if (frozen) {
    // An edge drag keeps its starting scale and corner, so the edge follows the hand; when the floor would run off
    // the drawing it zooms out from that corner instead, so every new aisle or bay stays in sight.
    x0 = frozen.x0; yb = frozen.yb;
    k = Math.min(frozen.k, (VW - MX - x0) / W, (yb - TOP) / D);
    fw = W * k; fh = D * k;
  }
  else { k = Math.min(availW / W, availH / D); fw = W * k; fh = D * k; x0 = MX + (availW - fw) / 2; yb = TOP + fh; }
  return { k: k, W: W, D: D, fw: fw, fh: fh, x0: x0, y0: yb - fh, yb: yb, pitch: d.pitch, bay: d.bay, cross: d.cross };
}

// Every field inside its bound; missing fields take the standard value. Positions are null when not placed.
function normalize(values) {
  var src = values && typeof values === "object" ? values : {};
  var out = {};
  KEYS.forEach(function (k) { out[k] = clampValue(k, src[k] === undefined ? STANDARD[k] : src[k]); });
  out.pack_at = shareOrNull(src.pack_at);
  out.in_at = shareOrNull(src.in_at);
  out.dock_at = null;
  if (Array.isArray(src.dock_at) && src.dock_at.length) {
    var d = src.dock_at.map(function (x) { var s = shareOrNull(x); return s === null ? 0.5 : s; });
    // Positions open as placed: only a count mismatch is repaired; order and gaps are kept (the engine accepts them).
    out.dock_at = d.length === out.n_docks ? d : resizeDocks(fixDocks(d.slice().sort(function (a, b) { return a - b; })), out.n_docks);
  }
  if (out.pack_at !== null) out.depot = depotOfIndex(packIndex(out.pack_at, out.n_aisles), out.n_aisles);
  return out;
}
// The sentences for any value outside its bound, or [] when every value is fine.
function validate(values) {
  var problems = [];
  var src = values && typeof values === "object" ? values : {};
  CONTROLS.forEach(function (c) {
    var v = src[c.key];
    var b = BOUNDS[c.key];
    if (c.kind === "int") {
      if (typeof v !== "number" || !isFinite(v) || Math.floor(v) !== v || v < b[0] || v > b[1]) {
        problems.push(c.label + " must be a whole number from " + b[0] + " to " + b[1] + ".");
      }
    } else if (c.kind === "bool") {
      if (typeof v !== "boolean") problems.push(c.label + " must be yes or no.");
    } else if (b.indexOf(v) < 0) {
      problems.push(c.label + " must be one of: " + b.join(", ") + ".");
    }
  });
  ["pack_at", "in_at"].forEach(function (k) {
    var v = src[k];
    if (v !== null && v !== undefined && (typeof v !== "number" || !isFinite(v) || v < 0 || v > 1)) {
      problems.push((k === "pack_at" ? "The PACK position" : "The unloading door position") + " must be a number from 0 to 1.");
    }
  });
  if (src.dock_at !== null && src.dock_at !== undefined) {
    if (!Array.isArray(src.dock_at) || src.dock_at.length !== src.n_docks ||
        src.dock_at.some(function (x) { return typeof x !== "number" || !isFinite(x) || x < 0 || x > 1; })) {
      problems.push("Truck dock positions need one number from 0 to 1 for each dock.");
    }
  }
  return problems;
}
// The editor values of a config's layout (the standard value for anything missing; positions as placed).
function valuesFromConfig(cfg) {
  var lay = cfg && typeof cfg === "object" && cfg.layout && typeof cfg.layout === "object" ? cfg.layout : {};
  return normalize(lay);
}
function hasLayout(cfg) {
  return !!(cfg && typeof cfg === "object" && cfg.layout && typeof cfg.layout === "object" &&
    Object.keys(cfg.layout).length > 0);
}
// What the questions door sends for the fields it knows (the intake answers route).
function answersFor(values) {
  var v = normalize(values);
  return { n_aisles: v.n_aisles, bays_per_side: v.bays_per_side, n_blocks: v.n_blocks, pack_position: v.depot };
}
// The layout fields that door has no question for; they are written into the config after the route answers.
function extrasFor(values) {
  var v = normalize(values);
  return { n_pack_stations: v.n_pack_stations, n_docks: v.n_docks, staging_lanes: v.staging_lanes,
    narrow: v.narrow, flow: v.flow };
}
// A copy of cfg with every editor field written into cfg.layout; other layout fields stay as they are.
// Positions are written only for parts that were placed; a part left automatic carries no position key.
function applyToConfig(cfg, values) {
  var out = JSON.parse(JSON.stringify(cfg || {}));
  if (!out.layout || typeof out.layout !== "object") out.layout = {};
  var v = normalize(values);
  KEYS.forEach(function (k) { out.layout[k] = v[k]; });
  POSITION_KEYS.forEach(function (k) {
    if (v[k] === null) delete out.layout[k];
    else out.layout[k] = k === "dock_at" ? v[k].slice() : v[k];
  });
  return out;
}
function num(n) { return Number(n).toLocaleString("en-US"); }
function esc(t) {
  return String(t).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
}
// The smallest changes that make the floor hold `need` products, given that it holds `have` now: more aisles, longer
// aisles, or (when neither alone is enough) both. Each fix says what it sets and how much room it gives.
function fitFixes(layout, need, have) {
  var a = clampInt("n_aisles", layout && layout.n_aisles), b = clampInt("bays_per_side", layout && layout.bays_per_side);
  var per = have / (a * b);  // products one bay of one aisle holds (both sides, every shelf)
  if (!(per > 0) || !(need > have)) return [];
  var out = [];
  var A = Math.ceil(need / (b * per));
  if (A <= BOUNDS.n_aisles[1]) {
    out.push({ set: { n_aisles: A }, room: Math.floor(A * b * per), label: "Use " + A + " aisles" });
  }
  var B = Math.ceil(need / (a * per));
  if (B <= BOUNDS.bays_per_side[1]) {
    out.push({ set: { bays_per_side: B }, room: Math.floor(a * B * per), label: "Make each aisle " + B + " bays long" });
  }
  if (!out.length) {
    for (var x = a; x <= BOUNDS.n_aisles[1]; x++) {
      var y = Math.max(b, Math.ceil(need / (x * per)));
      if (y <= BOUNDS.bays_per_side[1]) {
        out.push({ set: { n_aisles: x, bays_per_side: y }, room: Math.floor(x * y * per),
          label: "Use " + x + " aisles of " + y + " bays" });
        break;
      }
    }
  }
  out.forEach(function (f) { f.label += " (room for " + num(f.room) + ")"; });
  return out;
}
// null when the floor can hold the products, else {text, need, have, fixes}. Only an owner's own order file has to fit
// as it is: a standard day is sized to the floor when it is simulated, so it never stops the owner here.
async function checkFit(cfg) {
  var orders = cfg && cfg.orders && typeof cfg.orders === "object" ? cfg.orders : {};
  if (orders.source !== "csv") return null;
  try {
    var r = await fetch("/api/v4/floor/geometry", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ config: cfg }) });
    if (r.ok || r.status !== 400) return null;
    var body = null;
    try { body = await r.json(); } catch (e0) { body = null; }
    var why = String((body && body.error) || "");
    var m = /need (\d+), have (\d+)/.exec(why);
    if (m) {
      var need = Number(m[1]), have = Number(m[2]);
      var fixes = fitFixes(cfg.layout, need, have);
      return { need: need, have: have, fixes: fixes,
        text: "Your order file has " + num(need) + " products and this floor has room for " + num(have) + "." +
          (fixes.length ? " Pick a fix and we save it and simulate the day:" :
            " Even the largest floor here cannot hold them all, so load a file with fewer products.") };
    }
    return { need: 0, have: 0, fixes: [], text: "This floor cannot be built: " + (why || "the server refused it") + "." };
  } catch (e) { return null; }
}
// The same check as one sentence ("" when the floor fits), for callers that only show words.
async function checkFits(cfg) {
  var p = await checkFit(cfg);
  return p ? p.text : "";
}
function same(a, b) {
  return KEYS.every(function (k) { return a[k] === b[k]; }) &&
    POSITION_KEYS.every(function (k) { return JSON.stringify(a[k]) === JSON.stringify(b[k]); });
}

/* ---------- moves on whole values (drag, keyboard, controls) ---------- */
function placePack(v, share) {
  var n = v.n_aisles, i = packIndex(clamp(share, 0, 1), n);
  return merge(v, { pack_at: packShare(i, n), depot: depotOfIndex(i, n) });
}
function placePackAisle(v, i) {
  var n = v.n_aisles, j = clamp(i, 0, n - 1);
  return merge(v, { pack_at: packShare(j, n), depot: depotOfIndex(j, n) });
}
function placeDock(v, k, share) {
  var docks = v.dock_at ? v.dock_at.slice() : autoDocks(v.n_docks);
  if (k < 0 || k >= docks.length) return v;
  return merge(v, { dock_at: moveDock(docks, k, share) });
}
function placeDoor(v, wall, share, dims) {
  return merge(v, { in_at: doorClamp(share, v, dims), flow: flowOfWall(wall) });
}
function docksOf(v) { return v.dock_at ? v.dock_at.slice() : autoDocks(v.n_docks); }
// One value set with its knock-on changes: aisles re-snap PACK, docks resize, the PACK select moves PACK.
function setOn(v, key, value) {
  var c = controlOf(key);
  var nv;
  if (c) {
    var val = clampValue(key, value);
    if (key === "depot") {
      // Left/Middle/Right move PACK to that aisle, wherever it was dragged to.
      if (v.pack_at === null ? v.depot === val : packIndexOf(v) === indexOfDepot(val, v.n_aisles)) return v;
      nv = merge(v, { pack_at: null });
      nv.depot = val;
      return nv;
    }
    if (v[key] === val) return v;
    nv = merge(v, {});
    nv[key] = val;
    if (key === "n_aisles" && nv.pack_at !== null) {
      // PACK keeps its share of the width and lands on the aisle the engine snaps that share to; re-snapping the
      // share on every step would drift it (pull the edge in and out and PACK ends on another aisle).
      nv.depot = depotOfIndex(packIndex(nv.pack_at, nv.n_aisles), nv.n_aisles);
    } else if (key === "n_docks" && nv.dock_at) {
      nv.dock_at = resizeDocks(nv.dock_at, nv.n_docks);
    }
    return nv;
  }
  if (POSITION_KEYS.indexOf(key) < 0) return v;
  if (key === "pack_at") return value === null ? merge(v, { pack_at: null }) : placePack(v, Number(value));
  if (key === "in_at") return value === null ? merge(v, { in_at: null }) : merge(v, { in_at: doorClamp(Number(value), v) });
  if (value === null) return merge(v, { dock_at: null });
  var arr = Array.isArray(value) ? value : [];
  return merge(v, { dock_at: fixDocks(resizeDocks(arr.length ? arr : autoDocks(v.n_docks), v.n_docks)) });
}
// A drag of one handle to a point (vx, vy) of the drawing; fr is the frame the drag started with.
function dragTo(v, handle, vx, vy, fr, dims) {
  var m = /^dock:(\d+)$/.exec(handle);
  if (handle === "pack") return placePack(v, shareOfX(vx, fr));
  if (m) return placeDock(v, Number(m[1]), shareOfX(vx, fr));
  if (handle === "in") return placeDoor(v, wallOfY(vy, fr), shareOfX(vx, fr), dims);
  if (handle === "edge-right") return setOn(v, "n_aisles", aislesFromX(vx, fr));
  if (handle === "edge-back") return setOn(v, "bays_per_side", baysFromY(vy, fr, v.n_blocks));
  return v;
}
// An arrow key on a focused handle: PACK one aisle, a dock or the door 2%, Up and Down switch the door's wall.
function keyMove(v, handle, key, dims) {
  var dir = key === "ArrowLeft" ? -1 : (key === "ArrowRight" ? 1 : 0);
  var m = /^dock:(\d+)$/.exec(handle);
  var nv = v;
  if (handle === "pack" && dir) {
    var at = packIndexOf(v), to = clamp(at + dir, 0, v.n_aisles - 1);
    if (to === at) return null;
    nv = placePackAisle(v, to);
  }
  else if (m && dir) nv = placeDock(v, Number(m[1]), docksOf(v)[Number(m[1])] + dir * KEY_STEP);
  else if (handle === "in") {
    var wall = wallOfFlow(v.flow), share = doorShareOf(v, dims);
    if (dir) nv = placeDoor(v, wall, share + dir * KEY_STEP, dims);
    else if (key === "ArrowUp") nv = placeDoor(v, "back", share, dims);
    else if (key === "ArrowDown") nv = placeDoor(v, "front", share, dims);
  } else if (handle === "edge-right" && dir) nv = setOn(v, "n_aisles", v.n_aisles + dir);
  else if (handle === "edge-back" && (key === "ArrowUp" || key === "ArrowDown")) {
    nv = setOn(v, "bays_per_side", v.bays_per_side + (key === "ArrowUp" ? 1 : -1));
  }
  return same(nv, v) ? null : nv;
}

// The editor state: the current values, the ones it opened with (for Undo), and change listeners.
function create(initial, dims) {
  var origin = normalize(initial);
  var cur = clone(origin);
  var subs = [];
  var api;
  function notify(key) { subs.slice().forEach(function (cb) { try { cb(clone(cur), key); } catch (e) { /* ignore */ } }); }
  api = {
    dims: dims || DEFAULT_DIMS,
    get: function () { return clone(cur); },
    origin: function () { return clone(origin); },
    set: function (key, value) {
      var c = controlOf(key);
      if (!c && POSITION_KEYS.indexOf(key) < 0) return undefined;
      var nv = setOn(cur, key, value);
      if (!same(nv, cur)) { cur = clone(nv); notify(key); }
      return c ? cur[key] : cur[key];
    },
    // Replace all values at once (a drag or key move already worked out the knock-on changes).
    replace: function (nv, key) {
      var n = normalize(nv);
      if (!same(n, cur)) { cur = n; notify(key || null); }
      return clone(cur);
    },
    reset: function () { cur = clone(origin); notify(null); },
    isChanged: function () { return !same(cur, origin); },
    onChange: function (cb) { subs.push(cb); }
  };
  return api;
}
function plural(n, one, many) { return n + " " + (n === 1 ? one : many); }
function pct(s) { return Math.round(s * 100) + "%"; }
function listWords(items) {
  if (items.length <= 1) return items.join("");
  return items.slice(0, -1).join(", ") + " and " + items[items.length - 1];
}
// PACK's place in words: "aisle 3 of 10".
function packWords(v) { return "aisle " + (packIndexOf(v) + 1) + " of " + v.n_aisles; }
function docksWords(v) { return listWords(docksOf(v).map(pct)); }
function doorWords(v, dims) {
  return "the " + wallOfFlow(v.flow) + " wall at " + pct(doorShareOf(v, dims));
}
// The floor in one plain sentence.
function summary(values, dims) {
  var v = normalize(values);
  var cross = v.n_blocks - 1;
  return [plural(v.n_aisles, "aisle", "aisles"),
    plural(v.bays_per_side, "bay", "bays") + " along each side",
    plural(v.n_blocks, "block", "blocks") + " (" + plural(cross, "cross-aisle", "cross-aisles") + " between)",
    plural(v.n_pack_stations, "packing bench", "packing benches"),
    plural(v.staging_lanes, "staging lane", "staging lanes") + " at each dock",
    "PACK at " + packWords(v),
    (v.n_docks === 1 ? "dock at " : "docks at ") + docksWords(v) + " along the front wall",
    "unloading on " + doorWords(v, dims),
    v.narrow ? "narrow aisles" : "wide aisles",
    v.flow === "I" ? "straight-through flow" : "U-shaped flow"].join(" · ");
}
// The one line under the drawing: what moving each part changes. toStagingS is the config's to_staging_s (60 when absent).
function explainLine(toStagingS) {
  var s = typeof toStagingS === "number" && isFinite(toStagingS) && toStagingS >= 0 ? toStagingS : 60;
  var t = (Math.round(s * 10) / 10) + " s";
  return "PACK: every trip starts and ends here, so moving it changes the walking. Docks: a packed box reaches its dock " +
    t + " after packing wherever the dock is, so moving a dock changes the picture, not the times. " +
    "Unloading door: refill trips start and end here.";
}
// The drawing's colours are the stage's (opsr/replay/assets/story_floor.js PAL): the stage's own palette is read when
// the drawing is made (so the light theme draws light); this copy is the dark one, for a page without the stage.
var PAL0 = { bg: "#121821", floor: "#2b3547", aisle: "#18202c", rack: "#5a6b85", rackEdge: "#9fb0c7",
  text: "#e8edf4", strong: "#3d9bff", heat: "#f5a524", dim: "#8a94a3" };
function f1(x) { return String(Math.round(x * 10) / 10); }
function rect(cls, x, y, w, h, fill, stroke, extra) {
  return '<rect class="' + cls + '" x="' + f1(x) + '" y="' + f1(y) + '" width="' + f1(Math.max(0.5, w)) +
    '" height="' + f1(Math.max(0.5, h)) + '" fill="' + fill + '"' + (stroke ? ' stroke="' + stroke + '" stroke-width="0.6"' : "") +
    (extra || "") + "/>";
}
function label(cls, x, y, txt, fill, anchor, size) {
  return '<text class="' + cls + '" x="' + f1(x) + '" y="' + f1(y) + '" fill="' + fill +
    '" font-size="' + (size || 15) + '" text-anchor="' + (anchor || "start") + '">' + txt + "</text>";
}
// The group that makes a part draggable: focusable, labelled in words, touch-safe.
function handleOpen(id, kind, text, now, min, max) {
  return '<g class="le-handle le-handle-' + kind + '" data-le-handle="' + id + '" tabindex="0" role="slider" aria-label="' + text +
    '" aria-valuemin="' + min + '" aria-valuemax="' + max + '" aria-valuenow="' + now + '" style="touch-action:none">';
}
function ring(x, y, w, h) {
  return '<rect class="le-ring" x="' + f1(x) + '" y="' + f1(y) + '" width="' + f1(w) + '" height="' + f1(h) +
    '" rx="4" fill="none"/>';
}
function hit(x, y, w, h) {
  return '<rect class="le-hit" x="' + f1(x) + '" y="' + f1(y) + '" width="' + f1(w) + '" height="' + f1(h) +
    '" fill="transparent" style="touch-action:none"/>';
}
// The floor seen from above, as an SVG string (a test counts its parts; it redraws on every change).
// opts: dims (real aisle pitch, bay width, cross-aisle width), frame (kept scale during an edge drag), drag (the handle in hand).
function previewSvg(values, opts) {
  opts = opts || {};
  var PAL = (global.OpsStory && global.OpsStory.PAL) || PAL0;
  var v = normalize(values);
  var dims = opts.dims || DEFAULT_DIMS;
  var fr = frameFor(v, dims, opts.frame);
  var pitch = dims.pitch, bay = dims.bay, cross = dims.cross;
  var W = fr.W, k = fr.k, fw = fr.fw, fh = fr.fh, x0 = fr.x0, y0 = fr.y0, yb = fr.yb;
  function X(wx) { return x0 + wx * k; }
  function Y(wy) { return yb - wy * k; }
  var s = '<svg class="door-model-svg le-svg" viewBox="0 0 ' + VW + " " + VH + '" width="100%" role="group" aria-label="' +
    summary(v, dims) + '" xmlns="http://www.w3.org/2000/svg">';
  s += rect("le-bg", 0, 0, VW, VH, PAL.bg);
  s += rect("le-floor", x0, y0, fw, fh, PAL.floor);
  // aisle lanes, then the shelves either side of each lane, block by block
  var blockH = v.bays_per_side * bay / v.n_blocks;
  var lane = pitch * (v.narrow ? 0.26 : 0.42);
  var rackW = (pitch - lane) / 2 - 0.12;
  var i, b;
  for (i = 0; i < v.n_aisles; i++) {
    var cx = (i + 0.5) * pitch;
    s += rect("le-aisle", X(cx - lane / 2), y0, lane * k, fh, PAL.aisle);
    for (b = 0; b < v.n_blocks; b++) {
      var wy0 = cross + b * (blockH + cross);
      s += rect("le-rack", X(cx - lane / 2 - rackW), Y(wy0 + blockH), rackW * k, blockH * k, PAL.rack, PAL.rackEdge);
      s += rect("le-rack", X(cx + lane / 2), Y(wy0 + blockH), rackW * k, blockH * k, PAL.rack, PAL.rackEdge);
    }
  }
  for (b = 0; b <= v.n_blocks; b++) {
    var cy = b * (blockH + cross);
    s += rect("le-cross", x0, Y(cy + cross), fw, cross * k, PAL.aisle);
  }
  var dragging = opts.drag || "";
  function dragCls(id) { return dragging === id ? " le-drag" : ""; }
  // PACK: the handle sits on the front aisle at an aisle mouth; the benches line up from the pack drop as the engine does
  var pi = packIndexOf(v);
  var depotX = (pi + 0.5) * pitch;
  var ps = pi > Math.floor(v.n_aisles / 2) ? -1 : 1;
  var dropX = Math.min(W - 0.5, Math.max(0.5, depotX + ps * 1.0));
  var bench = Math.max(6, Math.min(16, cross * k * 0.7));
  for (i = 0; i < v.n_pack_stations; i++) {
    var bx = X(dropX + ps * (1 + 1.6 * i)) - bench / 2;
    s += rect("le-station", Math.max(x0, Math.min(x0 + fw - bench, bx)), Y(cross * 0.5) - bench / 2, bench, bench, PAL.strong);
  }
  // truck docks, their staging lanes and trucks below the floor
  var docks = docksOf(v);
  var dw = Math.max(6, Math.min(34, DOCK_GAP * fw - 2));
  var dxs = docks.map(function (d) { return xOfShare(d, fr); });
  for (i = 0; i < v.n_docks; i++) {
    var dx = dxs[i];
    // a dock's grab area never reaches into its neighbour's, so pressing a dock always takes that dock
    var room = Math.min(i > 0 ? dx - dxs[i - 1] : Infinity, i < v.n_docks - 1 ? dxs[i + 1] - dx : Infinity);
    var hw = Math.max(0.5, Math.min(Math.max(dw, 24), room - 0.5));
    var bw = Math.min(dw, hw);
    var step = Math.max(1.5, Math.min(6, (room - 2) / v.staging_lanes));
    var lanesW = v.staging_lanes * step;
    var l;
    for (l = 0; l < v.staging_lanes; l++) {
      s += rect("le-lane", dx - lanesW / 2 + l * step + step * 0.15, yb + 44, step * 0.7, 14, PAL.heat);
    }
    var dname = "Dock " + (i + 1) + ": " + pct(docks[i]) + " along the front wall";
    s += handleOpen("dock:" + i, "dock" + dragCls("dock:" + i), dname, Math.round(docks[i] * 100), 0, 100);
    s += hit(dx - hw / 2, yb + 60, hw, 56);
    s += rect("le-dock", dx - bw / 2, yb + 62, bw, 20, PAL.dim, PAL.rackEdge);
    s += rect("le-truck", dx - bw / 2, yb + 86, bw, 12, PAL.rack, PAL.rackEdge);
    // close docks take turns on two label rows so "D1", "D2", … never run together; when even that cannot fit,
    // only the first and last docks are named in the drawing (every dock's handle still names it aloud)
    var tight = room < 18;
    if (room >= 9 || i === 0 || i === v.n_docks - 1) {
      s += label("le-dock-label", dx, tight ? yb + (i % 2 ? 119 : 108) : yb + 112, "D" + (i + 1), PAL.text, "middle",
        tight ? 9 : (dw < 24 ? 11 : 14));
    }
    s += ring(dx - hw / 2 - 2, yb + 58, hw + 4, 58);
    s += "</g>";
  }
  // the unloading door: on the front wall (U-shaped flow) or the back wall (straight through)
  var wall = wallOfFlow(v.flow), dshare = doorShareOf(v, dims);
  var ix = xOfShare(dshare, fr);
  var back = wall === "back";
  var iy = back ? y0 : yb;
  var lx = clamp(ix, x0 + 52, x0 + fw - 52);
  var inName = "Unloading door: " + pct(dshare) + " along the " + wall + " wall";
  s += handleOpen("in", "in" + dragCls("in"), inName, Math.round(dshare * 100), 0, 100);
  s += hit(ix - 16, iy - 14, 32, 28);
  s += '<line class="le-stem" x1="' + f1(ix) + '" y1="' + f1(iy) + '" x2="' + f1(lx) + '" y2="' + f1(back ? y0 - 12 : yb + 30) +
    '" stroke="' + PAL.heat + '" stroke-width="1"/>';
  s += rect("le-door", ix - 9, iy - 6, 18, 12, PAL.heat, PAL.bg);
  s += label("le-in", lx, back ? y0 - 14 : yb + 38, "IN · unloading", PAL.heat, "middle", 14);
  s += ring(ix - 12, iy - 9, 24, 18);
  s += "</g>";
  // PACK handle and its label
  var packName = "PACK: aisle " + (pi + 1) + " of " + v.n_aisles;
  var pxs = X(depotX), pys = Y(cross * 0.5);
  var plx = clamp(pxs, x0 + 24, x0 + fw - 24);
  s += handleOpen("pack", "pack" + dragCls("pack"), packName, pi + 1, 1, v.n_aisles);
  s += hit(pxs - 14, pys - 14, 28, 28);
  s += '<line class="le-stem" x1="' + f1(pxs) + '" y1="' + f1(pys) + '" x2="' + f1(plx) + '" y2="' + f1(yb + 6) +
    '" stroke="' + PAL.strong + '" stroke-width="1"/>';
  s += '<circle class="le-knob" cx="' + f1(pxs) + '" cy="' + f1(pys) + '" r="7" fill="' + PAL.strong + '" stroke="' + PAL.bg + '" stroke-width="1.5"/>';
  s += label("le-pack", plx, yb + 20, "PACK", PAL.strong, "middle", 14);
  s += '<rect class="le-ring" x="' + f1(pxs - 11) + '" y="' + f1(pys - 11) + '" width="22" height="22" rx="11" fill="none"/>';
  s += "</g>";
  // the floor's edges: drag the right edge for aisles and the back edge for bays (not in a still drawing)
  if (!opts.still) {
  var ey = y0 + fh / 2;
  s += handleOpen("edge-right", "edge" + dragCls("edge-right"), "Right edge: " + plural(v.n_aisles, "aisle", "aisles"),
    v.n_aisles, BOUNDS.n_aisles[0], BOUNDS.n_aisles[1]);
  s += hit(x0 + fw - 12, ey - 30, 24, 60);
  s += rect("le-edge", x0 + fw - 4, ey - 22, 8, 44, PAL.text, PAL.bg);
  s += label("le-edge-label", x0 + fw - 12, ey + 5, plural(v.n_aisles, "aisle", "aisles") + " ↔", PAL.text, "end", 13);
  s += ring(x0 + fw - 7, ey - 25, 14, 50);
  s += "</g>";
  var bxm = x0 + fw / 2;
  if (back && Math.abs(ix - bxm) < 62) bxm = x0 + fw * (ix < bxm ? 0.78 : 0.22);
  s += handleOpen("edge-back", "edge" + dragCls("edge-back"), "Back edge: " + plural(v.bays_per_side, "bay", "bays") + " along each side",
    v.bays_per_side, BOUNDS.bays_per_side[0], BOUNDS.bays_per_side[1]);
  s += hit(bxm - 30, y0 - 12, 60, 24);
  s += rect("le-edge", bxm - 22, y0 - 4, 44, 8, PAL.text, PAL.bg);
  s += label("le-edge-label", bxm, y0 + 20, plural(v.bays_per_side, "bay", "bays") + " ↕", PAL.text, "middle", 13);
  s += ring(bxm - 25, y0 - 7, 50, 14);
  s += "</g>";
  }
  s += "</svg>";
  // A still drawing (the confirm card, the waiting card) shows the parts, not handles to drag or focus.
  if (opts.still) {
    s = s.replace(/ tabindex="0" role="slider"/g, "").replace(/ aria-value(min|max|now)="[^"]*"/g, "")
      .replace(/<rect class="le-(hit|ring)"[^>]*\/>/g, "");
  }
  return s;
}
// Mount the editor into host. ctx is the door context (state, update, note). opts.origin names what Undo goes back to.
function mount(host, ctx, opts) {
  opts = opts || {};
  var cfg0 = ctx && ctx.state ? ctx.state.config : null;
  var layout0 = cfg0 && typeof cfg0 === "object" && cfg0.layout && typeof cfg0.layout === "object" ? cfg0.layout : null;
  var dims = dimsOf(layout0);
  var hand = cfg0 && typeof cfg0 === "object" && cfg0.handling && typeof cfg0.handling === "object" ? cfg0.handling : {};
  var toStaging = typeof hand.to_staging_s === "number" ? hand.to_staging_s : 60;
  var initial = opts.values || (ctx && ctx.state ? valuesFromConfig(ctx.state.config) : STANDARD);
  var state = create(initial, dims);
  var originName = opts.originName || (ctx && ctx.state && hasLayout(ctx.state.config) ? "your saved floor" : "the standard floor");
  var h = '<div class="le-root">' + (opts.heading === false ? "" : "<h4>Edit your floor</h4>") +
    '<p class="door-note">Drag PACK, a truck dock, the unloading door or the floor\'s edges on the drawing, or use the controls. ' +
    "Arrow keys move a selected part. Nothing is saved until you press Use this floor.</p>" +
    '<div class="le-preview door-model" data-le-preview></div>' +
    '<p class="le-explain door-note" data-le-explain></p>' +
    '<p class="le-summary door-note" data-le-summary></p><div class="le-controls">';
  CONTROLS.forEach(function (c) {
    var b = BOUNDS[c.key];
    h += '<label class="door-field le-field" data-le-field="' + c.key + '"><span>' + c.label + "</span>";
    if (c.kind === "int") {
      h += '<input type="range" class="door-count le-range" data-le-key="' + c.key + '" min="' + b[0] + '" max="' + b[1] +
        '" step="1" aria-label="' + c.label + '">' +
        '<input type="number" class="le-num" data-le-key="' + c.key + '" data-le-num="1" min="' + b[0] + '" max="' + b[1] +
        '" step="1" aria-label="' + c.label + ' (number)">' +
        '<small class="le-range-note">from ' + b[0] + " to " + b[1] + "</small>";
    } else if (c.kind === "choice") {
      h += '<select data-le-key="' + c.key + '" aria-label="' + c.label + '">';
      c.options.forEach(function (o) { h += '<option value="' + o[0] + '">' + o[1] + "</option>"; });
      h += "</select>";
      if (c.key === "depot") h += '<small class="le-help le-pack-aisle" data-le-pack-aisle></small>';
    } else {
      h += '<input type="checkbox" data-le-key="' + c.key + '" aria-label="' + c.label + '">';
    }
    if (c.help) h += '<small class="le-help">' + c.help + "</small>";
    h += "</label>";
  });
  h += '</div><div class="door-row"><button type="button" class="le-use" data-le-use>Use this floor</button>' +
    '<button type="button" class="le-undo" data-le-undo>Undo: back to ' + originName + "</button></div>" +
    '<div class="door-out le-out" data-le-out></div></div>';
  host.innerHTML = h;
  var doc = global.document;
  var drag = null; // { handle, id, frame } while a part is in hand
  function q(sel) { return host.querySelector(sel); }
  function focusedHandle() {
    var a = doc && doc.activeElement;
    return a && a.getAttribute ? a.getAttribute("data-le-handle") : null;
  }
  function focusHandle(id) {
    if (!id) return;
    var el = q('[data-le-handle="' + id + '"]');
    if (el && el.focus) { try { el.focus({ preventScroll: true }); } catch (e) { /* ignore */ } }
  }
  function sync() {
    var vals = state.get();
    var keep = focusedHandle();
    var prev = q("[data-le-preview]");
    if (prev) prev.innerHTML = previewSvg(vals, { dims: dims, frame: drag && drag.frame, drag: drag ? drag.handle : "" });
    if (keep && !drag) focusHandle(keep);
    var sm = q("[data-le-summary]");
    if (sm) sm.textContent = summary(vals, dims);
    var ex = q("[data-le-explain]");
    if (ex) ex.textContent = explainLine(toStaging);
    var pa = q("[data-le-pack-aisle]");
    if (pa) pa.textContent = "Aisle " + (packIndexOf(vals) + 1) + " of " + vals.n_aisles;
    var fields = host.querySelectorAll("[data-le-key]") || [];
    Array.prototype.forEach.call(fields, function (el) {
      var key = el.getAttribute("data-le-key");
      var c = controlOf(key);
      if (!c) return;
      if (c.kind === "bool") el.checked = !!vals[key];
      else if (!(doc && el === doc.activeElement && el.getAttribute("type") === "number")) {
        el.value = String(vals[key]);
        if (key === "depot" && el.tagName === "SELECT" && vals.pack_at !== null &&
            packIndexOf(vals) !== indexOfDepot(vals.depot, vals.n_aisles)) el.selectedIndex = -1;
      }
    });
    var undo = q("[data-le-undo]");
    if (undo) undo.disabled = !state.isChanged();
  }
  state.onChange(sync);
  function say(t) { var o = q("[data-le-out]"); if (o) o.textContent = t; }
  // A problem with its fixes as buttons: one press sets the numbers and carries on.
  function sayFix(p) {
    var o = q("[data-le-out]");
    if (!o) return;
    var h = '<p class="le-fix-text">' + esc(p.text) + "</p>";
    if (p.fixes && p.fixes.length) {
      h += '<div class="door-row le-fixes">';
      p.fixes.forEach(function (f, i) { h += '<button type="button" data-le-fix="' + i + '">' + esc(f.label) + "</button>"; });
      h += "</div>";
    }
    o.innerHTML = h;
    lastFixes = p.fixes || [];
  }
  var lastFixes = [];
  function onField(ev, committing) {
    var t = ev && ev.target;
    var key = t && t.getAttribute ? t.getAttribute("data-le-key") : null;
    var c = key ? controlOf(key) : null;
    if (!c) return;
    var raw = c.kind === "bool" ? !!t.checked : t.value;
    if (c.kind === "int") {
      var n = Number(raw);
      var isNum = t.getAttribute("data-le-num") === "1";
      if (raw === "" || !isFinite(n)) { if (committing) sync(); return; }
      // Typing a number is judged when it is finished; a slider moves one whole step at a time.
      if (isNum && !committing && (n < BOUNDS[key][0] || n > BOUNDS[key][1])) return;
    }
    state.set(key, raw);
    if (committing) sync();
    say("");
  }
  /* ----- dragging: the document hears the move, so a redraw of the drawing never loses the drag ----- */
  function handleOf(t) {
    var hops = 0;
    while (t && hops++ < 8) {
      var id = t.getAttribute ? t.getAttribute("data-le-handle") : null;
      if (id) return id;
      t = t.parentNode;
    }
    return null;
  }
  function toDrawing(ev) {
    var svg = q("[data-le-preview] svg");
    if (!svg || !svg.getBoundingClientRect) return null;
    var r = svg.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    return [(ev.clientX - r.left) * VW / r.width, (ev.clientY - r.top) * VH / r.height];
  }
  function onDown(ev) {
    var id = handleOf(ev && ev.target);
    if (!id || (ev.button !== undefined && ev.button > 0)) return;
    if (ev.preventDefault) ev.preventDefault();
    var vals = state.get();
    var edge = id.indexOf("edge") === 0;
    drag = { handle: id, id: ev.pointerId, frame: edge ? frameFor(vals, dims) : null };
    var prev = q("[data-le-preview]");
    if (prev && prev.setPointerCapture && ev.pointerId !== undefined) { try { prev.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ } }
    if (doc && doc.addEventListener) {
      doc.addEventListener("pointermove", onMove);
      doc.addEventListener("pointerup", onUp);
      doc.addEventListener("pointercancel", onUp);
    }
    focusHandle(id);
    sync();
  }
  function onMove(ev) {
    if (!drag || (drag.id !== undefined && ev.pointerId !== undefined && ev.pointerId !== drag.id)) return;
    var pt = toDrawing(ev);
    if (!pt) return;
    var vals = state.get();
    var fr = drag.frame || frameFor(vals, dims);
    state.replace(dragTo(vals, drag.handle, pt[0], pt[1], fr, dims), drag.handle);
    say("");
  }
  function onUp(ev) {
    if (!drag) return;
    var id = drag.handle;
    var prev = q("[data-le-preview]");
    if (prev && prev.releasePointerCapture && drag.id !== undefined) { try { prev.releasePointerCapture(drag.id); } catch (e) { /* ignore */ } }
    drag = null;
    if (doc && doc.removeEventListener) {
      doc.removeEventListener("pointermove", onMove);
      doc.removeEventListener("pointerup", onUp);
      doc.removeEventListener("pointercancel", onUp);
    }
    sync();
    focusHandle(id);
  }
  function onKey(ev) {
    var id = handleOf(ev && ev.target);
    if (!id) return;
    var nv = keyMove(state.get(), id, ev.key, dims);
    if (ev.key && ev.key.indexOf("Arrow") === 0 && ev.preventDefault) ev.preventDefault();
    if (!nv) return;
    state.replace(nv, id);
    focusHandle(id);
    say("");
  }
  async function useFloor() {
    var vals = state.get();
    var bad = validate(vals);
    if (bad.length) { say(bad[0]); return; }
    say("Saving.");
    var base = ctx && ctx.state ? ctx.state.config : null;
    try {
      var r = await fetch("/api/v4/intake/answers", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ answers: answersFor(vals), base: base }) });
      var body = null;
      try { body = await r.json(); } catch (e0) { body = null; }
      if (!r.ok || !body || !body.config) {
        say("Could not save: " + ((body && body.error) || r.status));
        return;
      }
      var cfg = applyToConfig(body.config, vals);
      // Only an owner's own order file has to fit as it is; a standard day is sized to the floor when it is simulated.
      var problem = await checkFit(cfg);
      if (problem) { sayFix(problem); return; }
      // The floor row and the update carry this door's own name, so a later questions-door save
      // (which says "template") can never take the floor back to "to do".
      var rows = (body.checklist || []).map(function (c) {
        return c && c.item === "floor" ? Object.assign({}, c, { by: "floor editor" }) : c;
      });
      var line = "Your floor: " + summary(vals, dims) + ".";
      say("Saved. Simulating a day on it. " + line);
      if (ctx && ctx.note) ctx.note("floor", ["Saved from Edit your floor.", line]);
      // The drawing and the numbers above are the check: Use this floor saves the floor and simulates a day on it.
      if (ctx && ctx.update) {
        ctx.update(Object.assign({}, body, { config: cfg, checklist: rows, method: "floor editor", simulate_now: true }));
      }
    } catch (e) { say("Could not save."); }
  }
  host.addEventListener("input", function (ev) { onField(ev, false); });
  host.addEventListener("change", function (ev) { onField(ev, true); });
  host.addEventListener("pointerdown", onDown);
  host.addEventListener("keydown", onKey);
  host.addEventListener("click", function (ev) {
    var t = ev && ev.target;
    if (!t || !t.getAttribute) return;
    if (t.getAttribute("data-le-use") !== null) useFloor();
    else if (t.getAttribute("data-le-fix") !== null) {
      var fix = lastFixes[Number(t.getAttribute("data-le-fix"))];
      if (fix) {
        Object.keys(fix.set).forEach(function (k) { state.set(k, fix.set[k]); });
        sync();
        useFloor();
      }
    }
    else if (t.getAttribute("data-le-undo") !== null) { state.reset(); sync(); say("Back to " + originName + "."); }
  });
  sync();
  return { state: state, sync: sync, use: useFloor, host: host, dims: dims,
    // for tests: the same paths a pointer or key takes
    pointerDown: onDown, pointerMove: onMove, pointerUp: onUp, keyDown: onKey };
}
var API = { BOUNDS: BOUNDS, STANDARD: STANDARD, KEYS: KEYS, CONTROLS: CONTROLS, POSITION_KEYS: POSITION_KEYS,
  DEFAULT_DIMS: DEFAULT_DIMS, DOCK_GAP: DOCK_GAP, DOCK_EDGE: DOCK_EDGE, KEY_STEP: KEY_STEP,
  VIEW: { w: VW, h: VH }, normalize: normalize, validate: validate,
  clampValue: clampValue, valuesFromConfig: valuesFromConfig, hasLayout: hasLayout, answersFor: answersFor,
  extrasFor: extrasFor, checkFits: checkFits, checkFit: checkFit, fitFixes: fitFixes, applyToConfig: applyToConfig, create: create, summary: summary,
  previewSvg: previewSvg, mount: mount, explainLine: explainLine,
  frameFor: frameFor, dimsOf: dimsOf, shareOfX: shareOfX, xOfShare: xOfShare, packIndex: packIndex,
  packShare: packShare, packIndexOf: packIndexOf, depotOfIndex: depotOfIndex, indexOfDepot: indexOfDepot,
  autoDocks: autoDocks, moveDock: moveDock, addDock: addDock, removeDock: removeDock, fixDocks: fixDocks,
  wallOfY: wallOfY, wallOfFlow: wallOfFlow, doorShareOf: doorShareOf, aislesFromX: aislesFromX, baysFromY: baysFromY,
  placePack: placePack, placeDock: placeDock, placeDoor: placeDoor, setOn: setOn, dragTo: dragTo, keyMove: keyMove };
global.LayoutEditor = API;
if (typeof module !== "undefined" && module.exports) module.exports = API;
})(typeof window !== "undefined" ? window : globalThis);
