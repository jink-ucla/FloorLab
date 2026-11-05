/* FloorLab v4 story renderer: one canvas renderer for every animation.
 * Classic IIFE script, no dependencies. Logical frame 1280x720.
 * window.OpsStory, version story-2. */
(function (global) {
"use strict";
var OpsStory = {};
OpsStory.version = "story-2";
/* Two palettes. "dark" is the stage as it always drew and stays the default (the owner's other pages never pick a
 * theme). "light" is the studio's warm-white look (opsr/studio/static/app.css --fl-*). OpsStory.setTheme(name)
 * copies a palette into PAL in place, so story_views.js, story_scenes.js and the layout editor, which all read PAL
 * when they draw, follow it. Colours that were once literals in the painters are PAL keys too, with the old
 * literal as the dark value, so the dark drawing is unchanged. */
var THEMES = {
  dark: {
    bg: "#121821", floor: "#2b3547", aisle: "#18202c",
    rack: "#5a6b85", rackEdge: "#9fb0c7", text: "#e8edf4",
    textDim: "#9aa5b5", plate: "#0b0f15", yours: "#f2f5f9",
    strong: "#3d9bff", dim: "#8a94a3", heat: "#f5a524",
    waste: "#ef4444",
    ink: "#0b0f15", deep: "#0b0f15", plateRGB: "11,15,21", inkRGB: "11,15,21", apron: "#161d27",
    cell: "#2d3746", cellIn: "#1a2230", lane: "#232e3d", laneEdge: "#3a475a",
    truck: "#314052", cab: "#3d4c60", pileBg: "#2a1d22", pileEdge: "#5a2a30",
    cartFrame: "#1a2230", cartEdge: "#6b7c95", sideBg: "#0d131c", cardBg: "#1b222c",
    slotEmpty: "rgba(154,165,181,0.5)", best: "rgba(159,176,199,0.35)",
    halo: "#f5c542", leftTxt: "#f08a8a", truckNum: "#fff", toteNum: "#ffffff",
    trailA: 0.55, trailB: 0.35,
    font: "Verdana, sans-serif"
  },
  light: {
    bg: "#fff4ea", floor: "#fffdf9", aisle: "#efe8de",
    rack: "#d5d9e8", rackEdge: "#7f89a6", text: "#26233a",
    textDim: "#6a6680", plate: "#fffdf9", yours: "#26233a",
    strong: "#2f6fe4", dim: "#6f6b86", heat: "#d96f06",
    waste: "#d92d2d",
    ink: "#26233a", deep: "#f6eee4", plateRGB: "255,253,249", inkRGB: "38,35,58", apron: "#fffdf9",
    cell: "#e8ded1", cellIn: "#f6eee4", lane: "#f3ebe0", laneEdge: "#cdbfae",
    truck: "#aeb9cf", cab: "#919fba", pileBg: "#fde8e4", pileEdge: "#e2a39b",
    cartFrame: "#f6eee4", cartEdge: "#8782a0", sideBg: "#fff4ea", cardBg: "#ffffff",
    slotEmpty: "rgba(106,102,128,0.45)", best: "rgba(124,92,240,0.20)",
    halo: "#d98e04", leftTxt: "#c0392b", truckNum: "#26233a", toteNum: "#26233a",
    trailA: 0.42, trailB: 0.3,
    font: "\"Segoe UI Variable Text\", \"Segoe UI\", system-ui, -apple-system, \"Helvetica Neue\", Arial, sans-serif"
  }
};
var PAL = {};
(function () { for (var k in THEMES.dark) PAL[k] = THEMES.dark[k]; })();
OpsStory.PAL = PAL;
OpsStory.THEMES = THEMES;
var THEME = "dark", LIGHT = false, FONT = THEMES.dark.font;
var STRINGS = { en: {
  your_way: "YOUR WAY", new_way: "UPDATED BY META MUSE",
  pack: "PACK", door: "DOOR", staging: "STAGING", carts: "CARTS",
  brk: "BREAK", orders: "ORDERS",
  this_order_m: "this order: {m} m",
  walked_m: "{name} walked {m} m",
  trips_n: "{name}'s trips: {n}",
  crew_walked: "{n} pickers walked {km} km",
  trips: "trips: {n}",
  on_truck: "on the truck: {on} of {due}",
  left_behind: "left behind: {n}",
  cart_orders: "{done}/{k} orders",
  cart_items: "{done}/{n} items",
  realtime: "real time"
}};
OpsStory.STRINGS = STRINGS;
OpsStory.STR = STRINGS;
var SPEEDS = [1, 8, 30, 60, 300, 1800, 3600];
OpsStory.SPEEDS = SPEEDS;
/* seconds of the screen, written plainly: whole numbers, else one decimal ("7.5") */
function secWord(x) {
  var r = Math.round(x * 10) / 10;
  return (Math.abs(r - Math.round(r)) < 1e-9 ? String(Math.round(r)) : r.toFixed(1)) + " s";
}
/* what a speed means on the screen: real time, "1 min = N s" under x60 and "1 hour = N s" from x60 */
function speedCaption(s, badge) {
  if (badge === "fast-forward") return "fast-forward";
  if (badge === "paused") return "paused";
  s = Number(s);
  if (!LIGHT) {
    /* the dark theme's own words, as they always were */
    if (s === 1) return "real time";
    if (s === 8) return "1 min = 7.5 s";
    if (s === 30) return "1 min = 2 s";
    if (s === 60) return "1 min = 1 s";
    if (s === 300) return "1 hour = 12 s";
    if (s === 1800) return "1 hour = 2 s";
    if (s === 3600) return "1 hour = 1 s";
    return "x" + s;
  }
  if (!isFinite(s) || s <= 0) return "x" + s;
  if (s === 1) return "real time";
  if (s < 60) return "1 min = " + secWord(60 / s);
  return "1 hour = " + secWord(3600 / s);
}
OpsStory.speedCaption = speedCaption;
/* the light theme draws every speed as x300 (F.speed is forced to 300), but what runs on the real clock (how fast a figure
 * turns, how far a stride reaches) keeps the speed the viewer chose; frozen frames use the x300 constants so they match */
function realSpeed(F) { return F.speedShown || F.speed; }
/* the improved way's label, drawn the same in every place of the stage */
OpsStory.NEW_WAY_LABEL = "Updated by Meta Muse";
OpsStory.NEW_WAY_LABEL_CAPS = "UPDATED BY META MUSE";
var TIER_MIN = { evidence: 20, tag: 14, aisle: 20, clock: 26, badge: 30,
  card: 40, caption: 24, state: 40 };
/* the light theme sizes text in CSS pixels (what the viewer sees once the 1280-wide canvas is scaled into its
 * box), not in canvas pixels: floor labels and aisle numbers 12, the clock 19, "Your way" 13, "Truck leaves" and the
 * views' evidence lines 14, captions 15, cards 16. A canvas pixel size is the CSS size divided by the scale. */
var TIER_MIN_LIGHT = { evidence: 14, tag: 12, aisle: 12, clock: 19, badge: 13,
  card: 16, caption: 15, state: 16 };
OpsStory.TIER_MIN = TIER_MIN;
OpsStory.TIER_MIN_LIGHT = TIER_MIN_LIGHT;
/* a font string: the dark theme keeps Verdana and bold; the light theme uses the page's family, weight 600 for
 * labels and 700 only where asked */
var LAST_FONT = "";
function fnt(px, bold, wt) {
  LAST_FONT = LIGHT ? (wt || (bold ? 600 : 400)) + " " + px + "px " + FONT : (bold ? "bold " : "") + px + "px " + FONT;
  return LAST_FONT;
}
function pa(a) { return "rgba(" + PAL.plateRGB + "," + a + ")"; }
/* outline ink: the dark theme's 0.9 black is a lighter 0.5 ink on the light floor */
function ia(a) { return "rgba(" + PAL.inkRGB + "," + (LIGHT ? Math.round(a * 55) / 100 : a) + ")"; }
OpsStory.pa = pa;
/* a shared canvas for measuring text before it is drawn (apron geometry needs widths) */
var MC = null;
function mw(s, px, wt) {
  if (!MC && typeof document !== "undefined") MC = document.createElement("canvas").getContext("2d");
  if (!MC) return String(s).length * px * 0.6;
  MC.font = fnt(px, true, wt || 600);
  return MC.measureText(s).width;
}
/* canvas pixels for a CSS size at this frame's scale (F.cs: CSS px per canvas px), never above cap */
function fsz(F, css, cap) {
  var px = css / (F.cs || 1), mx = cap || 24;
  if (px > mx) px = mx;
  return Math.round(px * 2) / 2;
}
function fmtInt(n) {
  var neg = n < 0;
  var s = String(Math.abs(Math.round(n)));
  var out = "";
  while (s.length > 3) { out = "," + s.slice(-3) + out; s = s.slice(0, -3); }
  out = s + out;
  return (neg ? "\u2212" : "") + out;
}
OpsStory.fmtInt = fmtInt;
function fmtClock(min) {
  var m = Number(min);
  if (!isFinite(m)) m = 0;
  var total = Math.floor(m);
  var h24 = Math.floor(total / 60) % 24;
  var mm = total % 60;
  if (mm < 0) mm += 60;
  var ap = h24 < 12 ? "am" : "pm";
  var h = h24 % 12;
  if (h === 0) h = 12;
  var ms = mm < 10 ? "0" + mm : "" + mm;
  return h + ":" + ms + " " + ap;
}
OpsStory.fmtClock = fmtClock;
function fillOf(tier, bold) {
  return PAL.text;
}
/* Text: log every box for declutter. px = logical px at 1280 css width
 * times textScale. */
function text(F, ctx, s, x, y, tier, o) {
  if (LIGHT) return ltext(F, ctx, s, x, y, tier, o);
  /* the spaghetti diagram's end label is the crew's km (the side column says "6 pickers walked 68.6 km"):
   * it is never one picker's name beside the crew's figure. Its trips and range tags stay clear of the plate. */
  var avoid = false;
  if (F.view === "spaghetti") {
    if (tier === "evidence" && /^\S.* -?[\d,.]+ km$/.test(s)) s = "crew walked " + s.replace(/^.* (?=-?[\d,.]+ km$)/, "");
    else if (tier === "tag" && (/ trips$/.test(s) || /^\s*\(/.test(s))) avoid = true;
  }
  var base = TIER_MIN[tier] || 14;
  var bold = (tier === "evidence" || tier === "aisle" || tier === "caption" ||
    tier === "state" || tier === "clock" || tier === "badge" || tier === "card") || !!(o && o.bold);
  var px = base * (F.textScale || 1);
  if (tier === "tag" && /^(PACK|DOOR|STAGING|ORDERS|CARTS|BREAK)/.test(s)) px = 14 * (F.textScale || 1);
  if (tier === "card") px = 40 * (F.textScale || 1);
  ctx.save();
  ctx.font = fnt(px, bold);
  ctx.textBaseline = "top";
  var w = ctx.measureText(s).width;
  var h = px * 1.2;
  var plate = (tier === "evidence" || tier === "caption");
  if (plate) {
    ctx.fillStyle = pa(0.85);
    ctx.fillRect(x - 4, y - 3, w + 8, h + 6);
  }
  ctx.fillStyle = (tier === "tag" && F._dimTag) ? PAL.textDim : PAL.text;
  if (F._forceFill) ctx.fillStyle = F._forceFill;
  ctx.fillText(s, x, y);
  ctx.restore();
  var box = { s: s, x: x, y: y, w: w, h: h, tier: tier, px: px, avoid: avoid,
    pri: (tier === "evidence" ? 0 : tier === "caption" ? 1 : tier === "card" ? 2 :
      tier === "tag" ? 3 : tier === "aisle" ? 4 : 5) };
  F.texts.push(box);
  return box;
}
OpsStory.text = text;
/* the width text() would give a bold line of this tier in this frame, so a plate can be sized before the text is drawn */
OpsStory.textWidth = function (F, s, tier) {
  var bold = tier === "evidence" || tier === "aisle" || tier === "caption" || tier === "state" || tier === "clock" ||
    tier === "badge" || tier === "card";
  if (LIGHT) return mw(s, fsz(F, TIER_MIN_LIGHT[tier] || 12, tier === "clock" ? 30 : 24), tier === "clock" ? 700 : 600);
  return mw(s, (TIER_MIN[tier] || 14) * (F.textScale || 1), bold ? 700 : 400);
};
/* ---- light theme: every text is placed before it is drawn, so nothing overlaps ----
 * A text is drawn only where its box is clear of every text already drawn this frame (the static layers' words are
 * in F.texts too, and F._seed holds the words of an earlier layer while a layer is built). It tries the asked spot,
 * then moves up and down a line at a time; when nothing is free it is left out. F.texts holds exactly the boxes
 * that were drawn, so a check can read them. */
function boxHit(F, x, y, w, h) {
  var pad = 2, i, q, L = F.texts, S = F._seed, PR = F._plateR;
  if (PR && x < PR.x + PR.w + pad && x + w > PR.x - pad && y < PR.y + PR.h + pad && y + h > PR.y - pad) return true;
  for (i = 0; S && i < S.length; i++) {
    q = S[i];
    if (x < q.x + q.w + pad && x + w > q.x - pad && y < q.y + q.h + pad && y + h > q.y - pad) return true;
  }
  for (i = 0; i < L.length; i++) {
    q = L[i];
    if (x < q.x + q.w + pad && x + w > q.x - pad && y < q.y + q.h + pad && y + h > q.y - pad) return true;
  }
  return false;
}
OpsStory._boxHit = boxHit;
function ltext(F, ctx, s, x, y, tier, o) {
  o = o || {};
  var css = o.css || TIER_MIN_LIGHT[tier] || 12;
  var px = o.px || fsz(F, css, o.cap || (tier === "clock" ? 30 : 24));
  var wt = o.wt || (tier === "clock" ? 700 : 600);
  var h = Math.round(px * 1.25);
  ctx.save();
  ctx.font = fnt(px, true, wt);
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  var w = ctx.measureText(s).width;
  var bx = x;
  if (o.align === "right") bx = x - w; else if (o.align === "center") bx = x - w / 2;
  var LWc = (F.S && F.S.frame) ? F.S.frame.LW : 1280, LHc = (F.S && F.S.frame) ? F.S.frame.LH : 720;
  if (bx + w > LWc - 2) bx = LWc - 2 - w;
  if (bx < 2) bx = 2;
  var offs = o.fixed ? [0] : (o.offs || [0, -1, 1, -2, 2]);
  var by = null, k;
  for (k = 0; k < offs.length; k++) {
    var yy = y + offs[k] * h * 1.05;
    if (yy < 1 || yy + h > LHc - 1) continue;
    if (!boxHit(F, bx, yy, w, h)) { by = yy; break; }
  }
  if (by === null) {
    ctx.restore();
    F.warnings.push("drop:" + s);
    return null;
  }
  if (o.plate !== false && (o.plate || tier === "evidence" || tier === "caption")) {
    ctx.fillStyle = pa(tier === "tag" ? 0.8 : 0.9);
    ctx.fillRect(bx - 3, by - 1, w + 6, h + 2);
  }
  ctx.fillStyle = o.col || F._forceFill || ((tier === "tag" && F._dimTag) ? PAL.textDim : PAL.text);
  ctx.fillText(s, bx, by + (h - px) / 2 - px * 0.04);
  ctx.restore();
  var box = { s: s, x: bx, y: by, w: w, h: h, tier: tier, px: px, avoid: false,
    pri: (tier === "evidence" ? 0 : tier === "caption" ? 1 : tier === "card" ? 2 :
      tier === "tag" ? 3 : tier === "aisle" ? 4 : 5) };
  F.texts.push(box);
  return box;
}
/* a small label by a figure: it moves up when it would print over one already drawn this frame or
 * over a place word, and is left out when no free spot is near (the followed worker's labels are
 * always drawn). A faint plate keeps it readable over trails and racks. */
function tagText(F, ctx, s, x, y, force) {
  if (F.ctl && F.ctl._noTags && !force) return null;
  if (LIGHT) {
    /* light theme: queued, and placed after every figure and cart is drawn (a later figure never covers a name) */
    if (!F._late) { (F._tagQ = F._tagQ || []).push([s, x, y]); return null; }
    return ltext(F, ctx, s, x, y, "tag", { plate: true, offs: [0, -1, -2, -3, 1, 2] });
  }
  var px = TIER_MIN.tag * (F.textScale || 1), h = px * 1.2;
  ctx.save();
  ctx.font = fnt(px, false);
  var w = ctx.measureText(s).width;
  ctx.restore();
  var rects = F._tagRects;
  if (!rects) {
    rects = F._tagRects = [];
    (F._labelBoxes || []).forEach(function (b) { rects.push({ x: b.x, y: b.y, w: b.w, h: b.h }); });
  }
  function hit(yv) {
    for (var i = 0; i < rects.length; i++) {
      var q = rects[i];
      if (x < q.x + q.w + 2 && x + w > q.x - 2 && yv < q.y + q.h + 1 && yv + h > q.y - 1) return true;
    }
    return false;
  }
  var yy = y, tries = 0;
  while (hit(yy) && tries < 3) { yy -= h * 1.05; tries++; }
  if (hit(yy) && !force) return null;
  rects.push({ x: x, y: yy, w: w, h: h });
  ctx.save();
  ctx.fillStyle = pa(0.55);
  ctx.fillRect(x - 2, yy - 1, w + 4, h + 2);
  ctx.restore();
  return text(F, ctx, s, x, yy, "tag");
}
/* the place words (DOOR, CARTS, PACK ...) written again on top of the people, so a figure
 * walking past never cuts a word in two */
function drawPlaceWords(ctx, F) {
  var bs = F._labelBoxes || [], px = TIER_MIN.tag * (F.textScale || 1);
  if (!bs.length) return;
  ctx.save();
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  for (var i = 0; i < bs.length; i++) {
    var b = bs[i];
    ctx.fillStyle = pa(0.9);
    ctx.fillRect(b.x - 3, b.y - 1, b.w + 6, b.h + 2);
    ctx.font = LIGHT ? fnt(b.px, true, 600) : fnt(px, false);
    ctx.fillStyle = PAL.text;
    ctx.fillText(b.s, b.x, LIGHT ? b.y + (b.h - b.px) / 2 - b.px * 0.04 : b.y);
  }
  ctx.restore();
}
function declutter(F) {
  /* the light theme placed every text before it drew it: nothing to move or drop here */
  if (LIGHT) { F._dropped = F.warnings.length; return; }
  var order = { evidence: 0, caption: 1, card: 2, tag: 3, aisle: 4 };
  var LABELS = { DOOR: 1, CARTS: 1, STAGING: 1, PACK: 1, BREAK: 1, ORDERS: 1 };
  var focusName = null;
  try {
    if (F.P && F.P.workers && F.P.workers[F.focus]) focusName = F.P.workers[F.focus].name;
  } catch (e) {}
  function subpri(b) {
    if (b.tier !== "tag") return 0;
    if (LABELS[b.s]) return 0;
    if (focusName && b.s === focusName) return 1;
    return 2;
  }
  var boxes = F.texts.slice().sort(function (a, b) {
    var pa = order[a.tier] !== undefined ? order[a.tier] : 5;
    var pb = order[b.tier] !== undefined ? order[b.tier] : 5;
    if (pa !== pb) return pa - pb;
    return subpri(a) - subpri(b);
  });
  var kept = [];
  var warnings = [];
  function overlap(a, b) {
    var ix = Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x));
    var iy = Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
    if (ix <= 0 || iy <= 0) return 0;
    var area = Math.min(a.w * a.h, b.w * b.h);
    return area > 0 ? (ix * iy) / area : 0;
  }
  for (var i = 0; i < boxes.length; i++) {
    var b = boxes[i];
    var done = false;
    for (var step = 0; step < 4 && !done; step++) {
      var bad = false;
      for (var k = 0; k < kept.length; k++) {
        if (overlap(b, kept[k]) > 0.10) { bad = true; break; }
      }
      if (!bad) { kept.push(b); done = true; break; }
      b.y = Math.max(2, b.y - 12);
    }
    if (!done) {
      var still = false;
      for (var k2 = 0; k2 < kept.length; k2++) {
        if (overlap(b, kept[k2]) > 0.10) { still = true; break; }
      }
      if (still) { b.dropped = true; warnings.push("drop:" + b.s); }
      else kept.push(b);
    }
  }
  F.texts = kept.concat(boxes.filter(function (b) { return b.dropped; })
    .map(function (b) { return b; }));
  /* Keep dropped boxes in texts but flagged; painters already drew them.
   * warnings list records drops. */
  F.warnings = (F.warnings || []).concat(warnings);
  F._dropped = warnings.length;
}
OpsStory._declutter = declutter;
/* Family colours: 12 hues, no red or amber. */
var FAMILIES = ["#3d9bff", "#2dd4bf", "#a78bfa", "#34d399", "#60a5fa",
  "#22d3ee", "#818cf8", "#4ade80", "#93c5fd", "#5eead4", "#c4b5fd",
  "#7dd3fc"];
OpsStory.FAMILIES = FAMILIES;
var FAM_LIGHT = ["#2f6fe4", "#0f9f8f", "#7c5cf0", "#1f9e6a", "#4a86e8", "#1795b8", "#6366f1",
  "#3aa655", "#6fa0ec", "#2eb5a0", "#a07cf0", "#3b9ad6"];
var FAM_DARK = FAMILIES.slice();
/* Pick the theme before the first stage mounts. The default (dark) is what every other page gets. */
function readFont() {
  try {
    var v = getComputedStyle(document.documentElement).getPropertyValue("--fl-font");
    return v ? v.trim() : "";
  } catch (e) { return ""; }
}
OpsStory.setTheme = function (name, opts) {
  opts = opts || {};
  THEME = THEMES[name] ? name : "dark";
  LIGHT = THEME === "light";
  var t = THEMES[THEME], k, i;
  for (k in t) PAL[k] = t[k];
  var fam = LIGHT ? FAM_LIGHT : FAM_DARK;
  for (i = 0; i < FAMILIES.length; i++) FAMILIES[i] = fam[i];
  /* the family is read once here (a page that has not set --fl-font gets the theme's own stack) */
  FONT = LIGHT ? (opts.font || readFont() || t.font) : THEMES.dark.font;
  PAL.font = FONT;
  return THEME;
};
OpsStory.getTheme = function () { return THEME; };
function sha1mod(str, mod) {
  var h1 = 0x811c9dc5, h2 = 0x01000193;
  var s = String(str);
  for (var i = 0; i < s.length; i++) {
    h1 = Math.imul(h1 ^ s.charCodeAt(i), 16777619) >>> 0;
    h2 = Math.imul(h2 + s.charCodeAt(i), 31) >>> 0;
  }
  return (h1 + h2) % mod;
}
function luminance(hex) {
  var r = parseInt(hex.slice(1, 3), 16) / 255;
  var g = parseInt(hex.slice(3, 5), 16) / 255;
  var b = parseInt(hex.slice(5, 7), 16) / 255;
  function lin(c) { return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}
function contrast(a, b) {
  var l1 = luminance(a), l2 = luminance(b);
  if (l1 < l2) { var t = l1; l1 = l2; l2 = t; }
  return (l1 + 0.05) / (l2 + 0.05);
}
OpsStory.contrast = contrast;
/* Frame geometry. */
function makeFrame(cssWidth, insetLeft, noSide, height, head) {
  var LW = 1280, LH = height || 720;
  /* the light theme gives the apron more room (its labels are sized for reading) and, when a counts plate is
   * shown, a strip of its own above the floor (head): the floor never sits under the plate */
  var bandH = 87, apronH = LIGHT ? 184 : 140;
  var hd = LIGHT ? (head || 0) : 0;
  var fh = LH - bandH;
  var floorR = { x: 0, y: 0, w: 1020, h: fh };
  var sideR = { x: 1020, y: 0, w: 260, h: fh };
  var bandR = { x: 0, y: fh, w: 1280, h: bandH };
  var interior = { x: 0, y: hd, w: 1020, h: fh - apronH - hd };
  var apron = { x: 0, y: fh - apronH, w: 1020, h: apronH };
  if (noSide) {
    floorR = { x: 0, y: 0, w: 1280, h: fh };
    sideR = { x: 1280, y: 0, w: 0, h: fh };
    interior = { x: 0, y: hd, w: 1280, h: fh - apronH - hd };
    apron = { x: 0, y: fh - apronH, w: 1280, h: apronH };
  }
  return { LW: LW, LH: LH, interiorRect: interior, apronRect: apron, head: hd,
    sideRect: sideR, bandRect: bandR, floorRect: floorR, insetLeft: insetLeft || 0 };
}
function worldTransform(layout, frame, insetLeft) {
  var xs = [], ys = [], i;
  var slots = (layout && layout.slots) || [];
  for (i = 0; i < slots.length; i++) { xs.push(slots[i][3]); ys.push(slots[i][4]); }
  var depth = layout && layout.depth ? layout.depth : 60;
  var xmin, xmax, ymin, ymax;
  if (xs.length) {
    var mnx = Math.min.apply(null, xs), mxx = Math.max.apply(null, xs);
    xmin = mnx - 1.0; xmax = mxx + 1.0;
  } else { xmin = -1.5; xmax = 1.5; }
  if (ys.length) {
    var mny = Math.min.apply(null, ys), mxy = Math.max.apply(null, ys);
    ymin = mny - 1.0; ymax = mxy + 1.0; /* A1: tight y-fit so floor fills >=70% */
  } else { ymin = 0; ymax = depth; }
  /* the top cross-aisle (where a picker turns between aisles) can lie beyond the top row of slots: the frame
   * takes it in, so a picker walking it is on the stage at every zoom (same layout, same frame on both floors) */
  var cross = (layout && layout.cross_y) || [];
  for (i = 0; i < cross.length; i++) {
    var cyv = Number(cross[i]);
    if (isFinite(cyv) && cyv + 0.6 > ymax) ymax = cyv + 0.6;
  }
  /* A1: fill interior left of side column, centred horizontally.
   * scale = min((Wint-2mx)/floorW, (Hint-apronH-2my)/floorH). */
  var mx = 12, my = 12;
  var Wint = frame.interiorRect.w, Hint = frame.floorRect.h;
  var apronH = frame.apronRect.h;
  var floorW = Math.max(1e-6, xmax - xmin);
  var floorH = Math.max(1e-6, ymax - ymin);
  var scA = (Wint - (insetLeft || 0) - 2 * mx) / floorW;
  var scB = (Hint - apronH - frame.interiorRect.y - 2 * my) / floorH;
  var sc = Math.min(scA, scB);
  var availW = Wint - (insetLeft || 0) - 2 * mx;
  var availH = frame.interiorRect.h - 2 * my;
  var ox = frame.interiorRect.x + (insetLeft || 0) + mx + (availW - sc * floorW) / 2;
  var oy = frame.interiorRect.y + my + (availH - sc * floorH) / 2;
  function toScreen(x, y) { return [ox + (x - xmin) * sc, oy + (ymax - y) * sc]; }
  function toWorld(px, py) { return [xmin + (px - ox) / sc, ymax - (py - oy) / sc]; }
  return { k: sc, toScreen: toScreen, toWorld: toWorld, xmin: xmin,
    xmax: xmax, ymin: ymin, ymax: ymax, depth: depth, ox: ox, oy: oy,
    floorW: floorW, floorH: floorH, floorPxW: sc * floorW };
}
/* ---- Runtime per payload ---- */
function buildRT(p) {
  var rt = { raw: p, tours: [], orders: [], trucks: [], packs: [], workers: [],
    itemRank: {}, itemFam: {}, bestN: 1, slotXY: [], clock0: 480, horizon: 570,
    endMin: 570, nSlots: 0, lines: [], boxList: [], boxByRow: {}, laneBoxes: [],
    leftBoxes: [], stLines: [], slotLast: [], slotRank: [], packBy: {},
    itemAnomalies: [] };
  if (!p) return rt;
  var layout = p.layout || {};
  rt.clock0 = (p.clock0 !== undefined) ? p.clock0 : 480;
  rt.horizon = p.horizon || 570;
  rt.endMin = (p.end_time !== undefined) ? p.end_time : rt.horizon;
  var slots = layout.slots || [];
  rt.nSlots = slots.length;
  rt.slotXY = slots.map(function (s) { return [s[3], s[4]]; });
  var wm = p.workers || [];
  var i, j;
  for (i = 0; i < wm.length; i++) {
    var w = wm[i] || {};
    rt.workers.push({ name: w.name || w.id || ("W" + (i + 1)),
      role: w.role || w.kind || "picker", home: w.home || null,
      id: w.id || ("W" + (i + 1)), kind: w.kind || w.role || "picker" });
  }
  var picks = p.picks || [];
  var toursByW = {};
  var lines = p.pick_lines || [];
  var linesByTour = {};
  for (i = 0; i < picks.length; i++) {
    var pk = picks[i];
    var wi = pk[0], t0 = pk[1], t1 = pk[2], rows = pk[3] || [], path = pk[4] || [];
    var tour = { i: i, wi: wi, start: t0, end: t1, rows: rows.slice(),
      path: path, route: pk[5] || "", lines: [] };
    rt.tours.push(tour);
    (toursByW[wi] = toursByW[wi] || []).push(tour);
  }
  /* Item ranks by line count, ties by sku string. */
  var items = p.items || [];
  var counts = {};
  var slotOfLine = {};
  for (i = 0; i < lines.length; i++) {
    var li = lines[i];
    var sk = li[2];
    counts[sk] = (counts[sk] || 0) + 1;
  }
  var keys = Object.keys(counts).map(Number);
  keys.sort(function (a, b) {
    if (counts[b] !== counts[a]) return counts[b] - counts[a];
    var sa = skuOf(p, a), sb = skuOf(p, b);
    return sa < sb ? -1 : sa > sb ? 1 : 0;
  });
  var ranked = keys.length;
  for (i = 0; i < keys.length; i++) rt.itemRank[keys[i]] = i;
  rt.bestN = Math.max(1, Math.round(0.10 * ranked));
  /* Families. */
  var cats = {};
  for (i = 0; i < items.length; i++) {
    var c = items[i] ? items[i][2] : "";
    if (c !== undefined && c !== null && c !== "") cats[c] = true;
  }
  var catList = Object.keys(cats).sort();
  var skuToCat = {};
  for (i = 0; i < items.length; i++) skuToCat[i] = items[i] ? items[i][2] : "";
  for (i = 0; i < items.length; i++) {
    var fam;
    if (catList.length >= 3) fam = catList.indexOf(String(skuToCat[i])) % 12;
    else fam = sha1mod(skuOf(p, i), 12);
    if (fam < 0) fam += 12;
    rt.itemFam[i] = ((fam % 12) + 12) % 12;
  }
  /* Attach lines to tours; tote index. */
  for (i = 0; i < lines.length; i++) {
    var L = lines[i];
    var t = L[0], wi2 = L[1], slot = L[2], qty = L[3];
    var orderRow = L.length > 4 ? L[4] : null;
    var itemI = L.length > 5 ? L[5] : slot;
    var tour2 = tourAt(rt, wi2, t);
    var tote = 0, warn = false;
    if (orderRow !== null && orderRow !== undefined && tour2) {
      var idx = tour2.rows.indexOf(orderRow);
      tote = idx >= 0 ? idx : 0;
      if (idx < 0) warn = true;
    } else if (tour2) {
      tote = 0;
      warn = true;
    }
    var rec = { t: t, wi: wi2, slot: slot, qty: qty, tote: tote,
      rank: rt.itemRank[itemI] !== undefined ? rt.itemRank[itemI] : 999,
      item: itemI, orderRow: orderRow };
    if (tour2) tour2.lines.push(rec);
    else {
      var near = nearestTour(rt, wi2, t);
      if (near) near.lines.push(rec);
      else warn = true;
    }
    if (warn) rt._warnTote = true;
  }
  /* Orders. */
  var ord = p.orders || [];
  for (i = 0; i < ord.length; i++) {
    var o = ord[i];
    rt.orders.push({ arrival: o[1], promised: null, nLines: 1 });
  }
  var olife = p.olife || [];
  for (i = 0; i < olife.length && i < rt.orders.length; i++) {
    var lf = olife[i];
    rt.orders[i].pk0 = lf[0]; rt.orders[i].pk1 = lf[1];
    rt.orders[i].pa0 = lf[2]; rt.orders[i].pa1 = lf[3];
    rt.orders[i].staged = lf[4]; rt.orders[i].truck = lf[5];
    rt.orders[i].tdep = lf[6]; rt.orders[i].ontime = lf[7];
  }
  /* Trucks. */
  var tr = p.trucks || [];
  for (i = 0; i < tr.length; i++) {
    rt.trucks.push({ departs: tr[i].departs, cutoff: tr[i].cutoff,
      carrier: tr[i].carrier || "", dock: tr[i].dock !== undefined ? tr[i].dock : i,
      id: tr[i].id || ("T" + (i + 1)) });
  }
  /* Packs. */
  var pk2 = p.packs || [];
  for (i = 0; i < pk2.length; i++) {
    rt.packs.push({ wi: pk2[i][0], start: pk2[i][1], end: pk2[i][2],
      row: pk2[i][4], si: pk2[i][3] });
  }
  /* Typical worker by 1.9 rule. */
  rt.typical = typicalWorker(rt);
  buildItemLines(rt);
  return rt;
}
function skuOf(p, i) {
  if (p.items && p.items[i] && p.items[i][0] !== undefined) return String(p.items[i][0]);
  return "sku" + i;
}
function tourAt(rt, wi, t) {
  for (var i = 0; i < rt.tours.length; i++) {
    var tr = rt.tours[i];
    if (tr.wi === wi && t >= tr.start - 1e-9 && t <= tr.end + 1e-9) return tr;
  }
  return null;
}
function nearestTour(rt, wi, t) {
  var best = null, bd = 1e18;
  for (var i = 0; i < rt.tours.length; i++) {
    var tr = rt.tours[i];
    if (tr.wi !== wi) continue;
    var d = t < tr.start ? tr.start - t : t - tr.end;
    if (d < bd) { bd = d; best = tr; }
  }
  return best;
}
function pathLengthKm(rt, wi) {
  var m = 0;
  for (var i = 0; i < rt.tours.length; i++) {
    var tr = rt.tours[i];
    if (tr.wi !== wi) continue;
    for (var j = 1; j < tr.path.length; j++) {
      var dx = tr.path[j][1] - tr.path[j - 1][1];
      var dy = tr.path[j][2] - tr.path[j - 1][2];
      m += Math.sqrt(dx * dx + dy * dy);
    }
  }
  return m / 1000;
}
function typicalWorker(rt) {
  var withTours = {};
  for (var i = 0; i < rt.tours.length; i++) withTours[rt.tours[i].wi] = true;
  var cand = Object.keys(withTours).map(Number).sort(function (a, b) { return a - b; });
  if (!cand.length) {
    /* Fallback: role picker. */
    for (var w = 0; w < rt.workers.length; w++) {
      if (rt.workers[w].role === "picker") return w;
    }
    return 0;
  }
  var kms = cand.map(function (wi) { return pathLengthKm(rt, wi); });
  var sorted = kms.slice().sort(function (a, b) { return a - b; });
  var med = sorted[Math.floor(sorted.length / 2)];
  var best = cand[0], bd = 1e18;
  for (var k = 0; k < cand.length; k++) {
    var d = Math.abs(kms[k] - med);
    if (d < bd - 1e-12 || (Math.abs(d - bd) < 1e-12 && cand[k] < best)) {
      bd = d; best = cand[k];
    }
  }
  return best;
}
OpsStory._buildRT = buildRT;
OpsStory._typical = typicalWorker;
/* ---- Item life: where every picked item is, from payload events only ----
 * One state per pick line at every time t, in this order of life:
 *   0 shelf            t < the pick time (pick_lines[i][0])
 *   1 cart             picked, its tour has not ended (picks[k][2])
 *   2 waiting to pack  tour ended, before pack start (olife pa0)
 *   3 packing          pa0 <= t < staged (pack bench: packing until pa1,
 *                      then the closed box slides to staging until staged)
 *   4 staged           t >= staged (olife[4]), before its truck departs
 *   5 on truck         truck >= 0 and t >= tdep (olife[6])
 *   6 left behind      staged with truck -1 once the day has ended. Until then
 *                      such a box waits staged at the dock (state 4), the same
 *                      rule the Left behind tile uses
 * Every boundary is a payload time. A line whose events are missing or out
 * of order is clamped forward (never back) and written to rt.itemAnomalies
 * with how it is shown; nothing is guessed silently. */
var ITEM_STATES = ["shelf", "cart", "waiting to pack", "packing", "staged",
  "on truck", "left behind"];
var ITEM_LABELS = ["On the shelf", "In a cart", "Waiting to pack", "Being packed",
  "Staged at the dock", "On a truck", "Left behind"];
OpsStory.ITEM_STATES = ITEM_STATES;
OpsStory.ITEM_LABELS = ITEM_LABELS;
var INF = Infinity;
function clamp01(x) { return x < 0 ? 0 : (x > 1 ? 1 : x); }
function easeIO(u) { u = clamp01(u); return u * u * (3 - 2 * u); }
function famColour(rt, item) { return FAMILIES[(rt.itemFam[item] || 0) % 12]; }
function buildItemLines(rt) {
  var p = rt.raw, lines = p.pick_lines || [], i, j;
  rt.lines = [];
  rt.itemAnomalies = [];
  rt.boxList = [];
  rt.boxByRow = {};
  rt.laneBoxes = [];
  rt.leftBoxes = [];
  rt.stLines = [];
  rt.slotLast = [];
  rt.slotRank = [];
  rt.slotTimes = [];
  rt.packBy = {};
  for (i = 0; i < rt.packs.length; i++) rt.packBy[rt.packs[i].row] = rt.packs[i];
  function anomaly(idx, why, shown) {
    rt.itemAnomalies.push({ line: idx, why: why, shown: shown });
  }
  var nSt = ((p.layout || {}).stations || []).length || 1;
  for (i = 0; i < lines.length; i++) {
    var L = lines[i], t = L[0], wi = L[1];
    var row = (L.length > 4 && L[4] !== null && L[4] !== undefined) ? L[4] : -1;
    var tour = tourAt(rt, wi, t) || nearestTour(rt, wi, t);
    var rec = { i: i, t: t, wi: wi, slot: L[2], item: L.length > 5 ? L[5] : L[2],
      row: row, tour: tour ? tour.i : -1, tote: 0, chip: 0, d0: t, tEnd: t,
      tPack: INF, tPack1: INF, tStage: INF, tTruck: INF, truck: -1, left: false,
      si: 0 };
    if (!tour) anomaly(i, "no tour holds this line", "handed over at its pick time");
    else {
      rec.tEnd = tour.end;
      var idx = tour.rows.indexOf(row);
      if (idx >= 0) rec.tote = idx;
      else anomaly(i, "order row is not in its tour", "shown in tote 1");
      if (tour.end < t) { rec.tEnd = t; anomaly(i, "tour ends before the pick", "handed over at its pick time"); }
      var pth = tour.path, found = false;
      for (j = 0; j + 1 < pth.length; j++) {
        if (pth[j][1] === pth[j + 1][1] && pth[j][2] === pth[j + 1][2] &&
            Math.abs(pth[j + 1][0] - t) <= 1e-6 && pth[j + 1][0] > pth[j][0]) {
          rec.d0 = pth[j][0]; found = true; break;
        }
      }
      if (!found) {
        rec.d0 = Math.max(tour.start, t - 0.3);
        anomaly(i, "no dwell ends at the pick time", "reach drawn in the 0.3 min before the pick");
      }
    }
    var o = (row >= 0 && row < rt.orders.length) ? rt.orders[row] : null;
    if (!o || o.pa0 === undefined) {
      anomaly(i, "no order life row", "stays waiting to pack");
    } else {
      var pa0 = o.pa0, pa1 = o.pa1, stg = o.staged, tk = o.truck, td = o.tdep;
      var pk = rt.packBy[row];
      if (pk && pk.si >= 0 && pk.si < nSt) rec.si = pk.si;
      if (pa0 >= 0) {
        rec.tPack = Math.max(pa0, rec.tEnd);
        if (pa0 < rec.tEnd) anomaly(i, "pack starts before its tour ends", "packing starts when the tour ends");
        if (pa1 >= 0) rec.tPack1 = Math.max(pa1, rec.tPack);
        else anomaly(i, "pack start without a pack end", "box is never closed");
        if (stg >= 0) {
          var floor0 = isFinite(rec.tPack1) ? rec.tPack1 : rec.tPack;
          rec.tStage = Math.max(stg, floor0);
          if (stg < floor0) anomaly(i, "staged before the pack ends", "staged when the pack ends");
        }
      } else if (stg >= 0) {
        rec.tPack = rec.tPack1 = rec.tStage = Math.max(stg, rec.tEnd);
        anomaly(i, "staged without pack times", "shown staged at the staged time");
      }
      if (tk >= 0 && td >= 0) {
        rec.truck = tk;
        if (isFinite(rec.tStage)) rec.tTruck = Math.max(td, rec.tStage);
        else {
          rec.tTruck = td;
          anomaly(i, "on a truck but never staged", "shown on the truck at departure");
        }
        if (isFinite(rec.tStage) && td < rec.tStage) anomaly(i, "truck leaves before staged", "on the truck at the staged time");
      } else if (isFinite(rec.tStage)) {
        rec.left = true;
      }
    }
    rt.lines.push(rec);
    if (tour) (tour.itemLines = tour.itemLines || []).push(rec);
  }
  /* chip slot inside each tote: rank by pick time */
  for (i = 0; i < rt.tours.length; i++) {
    var tl = rt.tours[i].itemLines;
    if (!tl) { rt.tours[i].itemLines = []; continue; }
    tl.sort(function (a, b) { return a.t - b.t || a.i - b.i; });
    var per = {};
    for (j = 0; j < tl.length; j++) {
      per[tl[j].tote] = (per[tl[j].tote] || 0);
      tl[j].chip = per[tl[j].tote]++;
    }
  }
  /* per-slot last pick (stock empties) and best-seller rank */
  var nS = rt.nSlots;
  for (i = 0; i < nS; i++) { rt.slotLast[i] = -INF; rt.slotRank[i] = 1e18; }
  for (i = 0; i < lines.length; i++) {
    var sl = lines[i][2];
    if (sl >= 0 && sl < nS) {
      if (lines[i][0] > rt.slotLast[sl]) rt.slotLast[sl] = lines[i][0];
      (rt.slotTimes[sl] = rt.slotTimes[sl] || []).push(lines[i][0]);
      var it = lines[i].length > 5 ? lines[i][5] : lines[i][2];
      var rk = rt.itemRank[it];
      if (rk !== undefined && rk < rt.slotRank[sl]) rt.slotRank[sl] = rk;
    }
  }
  for (i = 0; i < nS; i++) if (rt.slotTimes[i]) rt.slotTimes[i].sort(function (a, b) { return a - b; });
  /* one box per order that has lines */
  var byRow = {};
  for (i = 0; i < rt.lines.length; i++) {
    var rr = rt.lines[i].row;
    if (rr < 0) continue;
    (byRow[rr] = byRow[rr] || []).push(rt.lines[i]);
  }
  Object.keys(byRow).map(Number).sort(function (a, b) { return a - b; }).forEach(function (rw) {
    var ls = byRow[rw].slice().sort(function (a, b) { return a.t - b.t || a.i - b.i; });
    var f = ls[0], tmax = 0;
    ls.forEach(function (r, n) { r.bj = n; });
    ls.forEach(function (r) { if (r.tEnd > tmax) tmax = r.tEnd; });
    var box = { row: rw, lines: ls, tEnd: tmax, tPack: f.tPack, tPack1: f.tPack1,
      tStage: f.tStage, tTruck: f.tTruck, truck: f.truck, left: f.left, si: f.si,
      laneIdx: -1, pileIdx: -1 };
    rt.boxList.push(box);
    rt.boxByRow[rw] = box;
  });
  function byStage(a, b) { return a.tStage - b.tStage || a.row - b.row; }
  var k;
  for (k = 0; k < rt.trucks.length; k++) {
    var lane = rt.boxList.filter(function (b) { return b.truck === k && isFinite(b.tStage); }).sort(byStage);
    lane.forEach(function (b, n) { b.laneIdx = n; });
    rt.laneBoxes.push(lane);
  }
  rt.leftBoxes = rt.boxList.filter(function (b) { return b.left; }).sort(byStage);
  rt.leftBoxes.forEach(function (b, n) { b.pileIdx = n; });
  for (k = 0; k < nSt; k++) rt.stLines.push([]);
  for (i = 0; i < rt.lines.length; i++) rt.stLines[rt.lines[i].si].push(rt.lines[i]);
  rt.stLines.forEach(function (a) { a.sort(function (x, y) { return x.tEnd - y.tEnd || x.i - y.i; }); });
}
/* when a box that no truck takes becomes "left behind": at the end of the day. A stage that has
 * no day end of its own (no story model) keeps the older reading, from the staged time. */
function leftFrom(rt) {
  return (rt && rt.dayEnd !== undefined && rt.dayEnd !== null) ? rt.dayEnd - 1e-9 : -INF;
}
function stateCode(rec, t, lf) {
  if (t < rec.t) return 0;
  if (t < rec.tEnd) return 1;
  if (t < rec.tPack) return 2;
  if (t < rec.tStage) return 3;
  if (rec.left && t >= lf) return 6;
  if (t < rec.tTruck) return 4;
  return 5;
}
/* every pick line's state name at time t, in pick_lines order */
OpsStory.itemStatesAt = function (rt, t) {
  var ls = (rt && rt.lines) || [], out = new Array(ls.length), lf = leftFrom(rt);
  for (var i = 0; i < ls.length; i++) out[i] = ITEM_STATES[stateCode(ls[i], t, lf)];
  return out;
};
OpsStory.itemBoundaries = function (rt, i) {
  var r = rt.lines[i];
  return { pick: r.t, tourEnd: r.tEnd, packStart: r.tPack, packEnd: r.tPack1,
    staged: r.tStage, departs: r.tTruck, truck: r.truck, left: r.left };
};
/* items per state, picked so far, and boxes (one per order) per place */
function itemCountsAt(rt, t) {
  var ls = rt.lines || [], items = [0, 0, 0, 0, 0, 0, 0], picked = 0, i, lf = leftFrom(rt);
  for (i = 0; i < ls.length; i++) {
    var c = stateCode(ls[i], t, lf);
    items[c]++;
    if (c > 0) picked++;
  }
  var boxes = { packing: 0, staged: 0, truck: 0, left: 0, held: 0, byTruck: [], byStation: [] };
  for (i = 0; i < rt.trucks.length; i++) boxes.byTruck.push({ staged: 0, loaded: 0 });
  var bl = rt.boxList || [];
  for (i = 0; i < bl.length; i++) {
    var b = bl[i];
    if (t >= b.tPack && t < b.tStage) boxes.packing++;
    else if (t >= b.tStage) {
      if (b.left) {
        /* no truck takes it: staged at the dock until the day ends, then left behind */
        if (t >= lf) boxes.left++;
        else { boxes.staged++; boxes.held++; }
      } else if (t >= b.tTruck) { boxes.truck++; if (boxes.byTruck[b.truck]) boxes.byTruck[b.truck].loaded++; }
      else { boxes.staged++; if (boxes.byTruck[b.truck]) boxes.byTruck[b.truck].staged++; }
    } else if (t >= b.tTruck) { boxes.truck++; if (boxes.byTruck[b.truck]) boxes.byTruck[b.truck].loaded++; }
  }
  return { items: items, picked: picked, atPack: items[2] + items[3], boxes: boxes };
}
OpsStory.itemCountsAt = itemCountsAt;
/* the first order of the typical worker's first tour */
OpsStory.defaultFollowRow = function (rt) {
  if (!rt || !rt.tours) return null;
  for (var i = 0; i < rt.tours.length; i++) {
    var tr = rt.tours[i];
    if (tr.wi === rt.typical && tr.rows.length) return tr.rows[0];
  }
  for (var j = 0; j < rt.tours.length; j++) if (rt.tours[j].rows.length) return rt.tours[j].rows[0];
  return null;
};
function truckName(rt, ti) {
  var tk = rt.trucks[ti];
  if (!tk) return "truck";
  var nm = String(tk.carrier || tk.id);
  /* a carrier already called "Truck" is just "truck": never "Truck truck" */
  if (/^truck$/i.test(nm)) return "truck";
  return /truck/i.test(nm) ? nm : nm + " truck";
}
/* "1 box", "2 boxes": the unit word follows the number */
function unitWord(n, one, many) { return Number(n) === 1 ? one : many; }
OpsStory.unitWord = unitWord;
function truckClock(rt, ti) {
  var tk = rt.trucks[ti];
  return tk ? fmtClock((rt.clock0 || 480) + tk.departs) : "";
}
/* one plain-words line about one order at time t (worker names and item
 * numbers only, never product codes, never a ranking) */
function followLine(rt, row, t) {
  var box = rt && rt.boxByRow ? rt.boxByRow[row] : null;
  if (!box) return { text: "", state: -1 };
  var ls = box.lines, n = ls.length, k = 0, i;
  for (i = 0; i < n; i++) if (ls[i].t <= t) k = i + 1;
  var head = "Order " + (row + 1) + " · ";
  var stn = ((rt.raw.layout || {}).stations || [])[box.si];
  var bench = stn ? "bench " + stn[0] : "the pack bench";
  var nm = function (wi) { return (rt.workers[wi] && rt.workers[wi].name) || "A picker"; };
  var txt, st, lf = leftFrom(rt);
  var tourSet = {}, nTours = 0;
  for (i = 0; i < n; i++) if (!tourSet["t" + ls[i].tour]) { tourSet["t" + ls[i].tour] = 1; nTours++; }
  if (t < box.tEnd) {
    if (k === 0) {
      var tr0 = rt.tours[ls[0].tour];
      var started = tr0 && t >= tr0.start;
      st = 0;
      txt = n + (n === 1 ? " item" : " items") + " on the shelves · " +
        (started ? nm(ls[0].wi) + " is walking to item 1 of " + n : "its tour has not started");
    } else if (nTours > 1) {
      /* the order is split across several tours: count each item where it is now */
      var cartN = {}, cartKeys = [], wait = 0, key;
      for (i = 0; i < n; i++) {
        if (ls[i].t > t) continue;
        if (t >= ls[i].tEnd) { wait++; continue; }
        key = nm(ls[i].wi) + "'s cart (tote " + (ls[i].tote + 1) + ")";
        if (!cartN[key]) { cartN[key] = 0; cartKeys.push(key); }
        cartN[key]++;
      }
      var where = cartKeys.map(function (kk) { return cartN[kk] + " in " + kk; });
      if (wait) where.push(wait + " waiting at PACK (" + bench + ")");
      st = wait === k ? 2 : 1;
      txt = k + " of " + n + " items picked: " + where.join(", ") + " · next: " +
        (k < n ? "item " + (k + 1) + " of " + n + " (" + nm(ls[k].wi) + ")" : "PACK");
    } else {
      var lr = ls[k - 1];
      st = 1;
      txt = (k < n ? "item " + k + " of " + n : "all " + n + (n === 1 ? " item" : " items")) +
        " in " + nm(lr.wi) + "'s cart (tote " + (lr.tote + 1) + ") · next: " +
        (k < n ? "item " + (k + 1) + " of " + n : "PACK");
    }
  } else if (t < box.tPack) {
    st = 2;
    txt = isFinite(box.tPack) ? "waiting at PACK (" + bench + ") · next: packing"
      : "waiting to pack (not packed by the end of the day)";
  } else if (t < box.tPack1) {
    st = 3; txt = "being packed at " + bench + " · next: box to the dock";
  } else if (t < box.tStage) {
    st = 3;
    txt = "boxed, sliding to the dock · next: " +
      (box.left ? "the staging area" : "the " + truckName(rt, box.truck) + " lane");
  } else if (box.left && t >= lf) {
    st = 6; txt = "left behind: boxed at the dock, on no truck";
  } else if (box.left) {
    st = 4; txt = "staged at the dock, on no truck · it is left behind if it is still here when the day ends";
  } else if (t < box.tTruck) {
    st = 4;
    txt = "staged in the " + truckName(rt, box.truck) + " lane (" + truckClock(rt, box.truck) + ") · next: loading";
  } else {
    st = 5; txt = "on the " + truckName(rt, box.truck) + " (left " + truckClock(rt, box.truck) + ")";
  }
  return { text: head + txt, state: st, row: row };
}
OpsStory.followLine = followLine;
/* ---- Poses ---- */
/* Per-segment helpers: cumulative metres, and which segments run into or out
 * of a dwell (a stop at one x, y). Those are eased; every waypoint keeps its
 * payload position and time. */
function pathInfo(path) {
  if (path._pi) return path._pi;
  var n = path.length, cum = [0], ez = [0], i;
  function same(a, b) { return path[a][1] === path[b][1] && path[a][2] === path[b][2] && path[b][0] > path[a][0] + 1e-9; }
  for (i = 1; i < n; i++) {
    var dx = path[i][1] - path[i - 1][1], dy = path[i][2] - path[i - 1][2];
    var len = Math.sqrt(dx * dx + dy * dy);
    cum.push(cum[i - 1] + len);
    var f = 0;
    if (len > 0) {
      if (i + 1 < n && same(i, i + 1)) f |= 1;
      if (i >= 2 && same(i - 2, i - 1)) f |= 2;
    }
    ez.push(f);
  }
  path._pi = { cum: cum, ez: ez };
  return path._pi;
}
function easeSeg(p, f) {
  if (!f) return p;
  var e = f === 3 ? (1 - Math.cos(Math.PI * p)) / 2 : (f === 1 ? Math.sin(p * Math.PI / 2) : 1 - Math.cos(p * Math.PI / 2));
  return p * 0.3 + e * 0.7;
}
function posOnPath(path, t) {
  if (!path || !path.length) return null;
  if (t <= path[0][0]) return { x: path[0][1], y: path[0][2], dir: 0, dirS: 0, moving: false, dist: 0 };
  var pi = pathInfo(path);
  for (var i = 1; i < path.length; i++) {
    if (t <= path[i][0]) {
      var t0 = path[i - 1][0], t1 = path[i][0];
      var p = t1 > t0 ? (t - t0) / (t1 - t0) : 1;
      var pe = easeSeg(p, pi.ez[i]);
      var x = path[i - 1][1] + (path[i][1] - path[i - 1][1]) * pe;
      var y = path[i - 1][2] + (path[i][2] - path[i - 1][2]) * pe;
      var dx = path[i][1] - path[i - 1][1], dy = path[i][2] - path[i - 1][2];
      return { x: x, y: y, dir: Math.atan2(dy, dx), dirS: Math.atan2(-dy, dx),
        moving: (dx !== 0 || dy !== 0),
        dist: pi.cum[i - 1] + (pi.cum[i] - pi.cum[i - 1]) * pe };
    }
  }
  var l = path[path.length - 1];
  return { x: l[1], y: l[2], dir: 0, dirS: 0, moving: false, dist: pi.cum[path.length - 1] };
}
function poseOf(rt, wi, t) {
  for (var i = 0; i < rt.tours.length; i++) {
    var tr = rt.tours[i];
    if (tr.wi !== wi) continue;
    if (t >= tr.start && t <= tr.end) {
      var q = posOnPath(tr.path, t);
      if (q) { q.tour = tr; q.onTour = true; return q; }
    }
  }
  /* Packing? */
  for (var k = 0; k < rt.packs.length; k++) {
    var pk = rt.packs[k];
    if (pk.wi === wi && t >= pk.start && t <= pk.end) {
      var st = stationXY(rt, pk);
      return { x: st[0], y: st[1], dir: Math.PI / 2, dirS: -Math.PI / 2, moving: false,
        packing: true, onTour: false, pack: pk };
    }
  }
  /* Break? */
  var br = rt.raw.breaks || [];
  for (var b = 0; b < br.length; b++) {
    if (br[b][0] === wi && t >= br[b][1] && t <= br[b][2]) {
      var bp = breakXY(rt);
      return { x: bp[0], y: bp[1], dir: 0, moving: false, onBreak: true, onTour: false };
    }
  }
  var w = rt.workers[wi];
  if (w && w.home) return { x: w.home[0], y: w.home[1], dir: 0, moving: false, idle: true, onTour: false };
  var depot = (rt.raw.layout && rt.raw.layout.depot) || [0, 0];
  return { x: depot[0], y: depot[1], dir: 0, moving: false, idle: true, onTour: false };
}
function stationXY(rt, pack) {
  var sts = (rt.raw.layout && rt.raw.layout.stations) || [];
  var si = pack.si !== undefined ? pack.si : 0;
  if (sts.length) {
    var s = sts[si % sts.length];
    return [s[1], s[2]];
  }
  var depot = (rt.raw.layout && rt.raw.layout.depot) || [0, 0];
  return [depot[0] + 4, depot[1]];
}
function breakXY(rt) {
  var lay = rt.raw.layout || {};
  if (lay.break_room) return lay.break_room;
  return [(rt.xmax0 || 0), 2];
}
function isPicker(rt, wi) {
  var w = rt.workers[wi];
  if (!w) return false;
  if (w.role === "picker" || w.kind === "picker") return true;
  for (var i = 0; i < rt.tours.length; i++) if (rt.tours[i].wi === wi) return true;
  return false;
}
/* ---- Glyphs ---- */
function drawGlyph(ctx, name, cx, cy, size, colour) {
  ctx.save();
  ctx.strokeStyle = colour || PAL.text;
  ctx.fillStyle = colour || PAL.text;
  ctx.lineWidth = Math.max(1, size / 10);
  var s = size;
  function line(x0, y0, x1, y1) { ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke(); }
  function circ(x, y, r, fill) { ctx.beginPath(); ctx.arc(x, y, r, 0, 7); if (fill) ctx.fill(); else ctx.stroke(); }
  if (name === "bottle") { circ(cx, cy - s * 0.2, s * 0.22, true); ctx.fillRect(cx - s * 0.12, cy - s * 0.05, s * 0.24, s * 0.4); }
  else if (name === "mug") { ctx.strokeRect(cx - s * 0.25, cy - s * 0.3, s * 0.4, s * 0.5); circ(cx + s * 0.25, cy, s * 0.15, false); }
  else if (name === "shirt") { ctx.strokeRect(cx - s * 0.3, cy - s * 0.25, s * 0.6, s * 0.55); }
  else if (name === "book") { ctx.strokeRect(cx - s * 0.25, cy - s * 0.3, s * 0.5, s * 0.6); line(cx, cy - s * 0.3, cx, cy + s * 0.3); }
  else if (name === "candle") { line(cx, cy - s * 0.3, cx, cy + s * 0.3); circ(cx, cy - s * 0.4, s * 0.08, true); }
  else if (name === "heart") { circ(cx - s * 0.12, cy - s * 0.05, s * 0.14, true); circ(cx + s * 0.12, cy - s * 0.05, s * 0.14, true); }
  else if (name === "bag") { ctx.strokeRect(cx - s * 0.3, cy - s * 0.1, s * 0.6, s * 0.45); line(cx - s * 0.15, cy - s * 0.1, cx - s * 0.15, cy - s * 0.3); line(cx + s * 0.15, cy - s * 0.1, cx + s * 0.15, cy - s * 0.3); }
  else if (name === "can") { ctx.strokeRect(cx - s * 0.22, cy - s * 0.3, s * 0.44, s * 0.6); }
  else if (name === "gear") { circ(cx, cy, s * 0.25, false); circ(cx, cy, s * 0.08, true); }
  else if (name === "bolt") { ctx.beginPath(); ctx.moveTo(cx + s * 0.1, cy - s * 0.35); ctx.lineTo(cx - s * 0.15, cy + s * 0.05); ctx.lineTo(cx + s * 0.05, cy + s * 0.05); ctx.lineTo(cx - s * 0.1, cy + s * 0.35); ctx.stroke(); }
  else if (name === "cable") { ctx.beginPath(); ctx.arc(cx, cy, s * 0.25, 0, 4); ctx.stroke(); }
  else if (name === "plant") { line(cx, cy + s * 0.3, cx, cy - s * 0.1); circ(cx, cy - s * 0.25, s * 0.15, false); }
  else if (name === "walk") { line(cx - s * 0.2, cy + s * 0.3, cx + s * 0.2, cy + s * 0.3); circ(cx, cy - s * 0.2, s * 0.12, true); }
  else if (name === "search") { circ(cx - s * 0.05, cy - s * 0.05, s * 0.2, false); line(cx + s * 0.1, cy + s * 0.1, cx + s * 0.3, cy + s * 0.3); }
  else if (name === "pick") { circ(cx, cy, s * 0.15, true); line(cx - s * 0.3, cy, cx + s * 0.3, cy); }
  else if (name === "setup") { ctx.strokeRect(cx - s * 0.25, cy - s * 0.3, s * 0.5, s * 0.6); line(cx - s * 0.25, cy - s * 0.15, cx + s * 0.25, cy - s * 0.15); }
  else if (name === "wait") { circ(cx, cy, s * 0.28, false); line(cx, cy, cx, cy - s * 0.2); line(cx, cy, cx + s * 0.12, cy); }
  else if (name === "idle") { ctx.strokeRect(cx - s * 0.25, cy, s * 0.5, s * 0.3); line(cx - s * 0.25, cy + s * 0.3, cx - s * 0.25, cy - s * 0.1); }
  else if (name === "break") { ctx.strokeRect(cx - s * 0.2, cy - s * 0.2, s * 0.4, s * 0.4); line(cx + s * 0.2, cy - s * 0.1, cx + s * 0.3, cy); }
  else if (name === "pack") { ctx.strokeRect(cx - s * 0.3, cy - s * 0.2, s * 0.6, s * 0.45); line(cx - s * 0.3, cy - s * 0.2, cx + s * 0.3, cy - s * 0.2); }
  else if (name === "parcel") { ctx.strokeRect(cx - s * 0.3, cy - s * 0.25, s * 0.6, s * 0.5); }
  else if (name === "star") {
    ctx.beginPath();
    for (var k = 0; k < 5; k++) {
      var a = -Math.PI / 2 + k * 2 * Math.PI / 5;
      var px = cx + Math.cos(a) * s * 0.35, py = cy + Math.sin(a) * s * 0.35;
      if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.closePath(); ctx.fill();
  }
  else if (name === "tick") { line(cx - s * 0.3, cy, cx - s * 0.05, cy + s * 0.25); line(cx - s * 0.05, cy + s * 0.25, cx + s * 0.3, cy - s * 0.25); }
  else { circ(cx, cy, s * 0.2, true); }
  ctx.restore();
}
OpsStory.drawGlyph = drawGlyph;
var ITEM_GLYPHS = ["bottle", "mug", "shirt", "book", "candle", "heart", "bag", "can", "gear", "bolt", "cable", "plant"];
var STATE_GLYPH = { walk: "walk", search: "search", pick: "pick", setup: "setup", wait: "wait", idle: "idle", "break": "break", pack: "pack" };
function focusState(F, rt, wi, t, pose) {
  var model = F.model;
  if (model && model.ways) {
    var way = model.ways[F.way];
    if (way && way.focus_states) {
      var st = way.focus_states;
      for (var i = 0; i < st.length; i++) {
        if (t >= st[i][0] && t < st[i][1]) {
          var names = ["walk", "search", "pick", "setup", "wait", "idle", "break", "pack"];
          return names[st[i][2]] || "walk";
        }
      }
    }
  }
  if (pose.packing) return "pack";
  if (pose.onBreak) return "break";
  if (!pose.onTour) return "idle";
  var tour = pose.tour;
  if (tour) {
    for (var j = 0; j < tour.lines.length; j++) {
      var L = tour.lines[j];
      var dt = t - L.t;
      if (dt >= 0 && dt <= 0.5) return "pick";
    }
    if (t - tour.start <= 0.5 || tour.end - t <= 0.5) return "setup";
    if (pose.moving) return "walk";
    return "wait";
  }
  if (pose.moving) return "walk";
  return "idle";
}
/* ---- Floor drawing ---- */
function aisleWidthM(layout) {
  if (layout.aisle_w_m) return layout.aisle_w_m;
  var pitch = 3.0;
  try {
    var xs = (layout.aisle_x || []).slice().sort(function (a, b) { return a - b; });
    if (xs.length >= 2) pitch = xs[1] - xs[0];
  } catch (e) {}
  return layout.narrow ? 0.45 * pitch : 0.6 * pitch;
}
function slotSide(layout, si) {
  /* Rack face a slot opens onto: L slots face the rack left of their aisle. */
  try {
    var id = String((((layout || {}).slots || [])[si] || [])[0] || "");
    if (id.indexOf("-L-") >= 0) return "L";
    if (id.indexOf("-R-") >= 0) return "R";
  } catch (e) {}
  return (si % 2 === 0) ? "L" : "R";
}
function drawFloor(ctx, F, rt) {
  var S = F.S, layout = (rt.raw.layout || {});
  var p = F.effects && F.effects.build_floor !== undefined ? F.effects.build_floor : 1;
  ctx.save();
  ctx.fillStyle = PAL.aisle;
  ctx.fillRect(S.frame.interiorRect.x, S.frame.interiorRect.y,
    S.frame.interiorRect.w, S.frame.interiorRect.h);
  var slots = layout.slots || [];
  var aisleX = layout.aisle_x || [];
  var nA = layout.n_aisles || aisleX.length || 4;
  var showA = p >= 1 ? nA : (p <= 0 ? 0 : Math.floor(p / 0.7 * nA));
  F._aisleCount = showA;
  var awM = aisleWidthM(layout);
  var i, a;
  /* Racks are VERTICAL blocks between the aisles (aisles run front to back).
   * Gap g holds the double-sided rack from x[g-1]+aw/2 to x[g]-aw/2; the two
   * end gaps run wall-to-face (single-sided against the walls, S.xmin/S.xmax).
   * Along y each rack is split into 4-bay groups from the real bay y values,
   * per block so multi-block layouts stay broken at the cross-aisles. */
  var perAB = {};
  for (i = 0; i < slots.length; i++) {
    var s = slots[i];
    var key = s[1] + "." + s[2];
    (perAB[key] = perAB[key] || []).push(s[4]);
  }
  Object.keys(perAB).forEach(function (k) {
    perAB[k].sort(function (x, y) { return x - y; });
  });
  var aisleXS = (layout.aisle_x || []).slice().sort(function (a, b) { return a - b; });
  while (aisleXS.length < nA) aisleXS.push(5 + aisleXS.length * 3);
  function rackBlockYs(ai, aj) {
    var byB = {};
    Object.keys(perAB).forEach(function (k) {
      var parts = k.split(".");
      if (Number(parts[0]) !== ai && Number(parts[0]) !== aj) return;
      var seen = byB[parts[1]] || (byB[parts[1]] = {});
      perAB[k].forEach(function (y) { seen[Math.round(y * 1000)] = y; });
    });
    var res = {};
    Object.keys(byB).forEach(function (b) {
      res[b] = Object.keys(byB[b]).map(function (q) { return byB[b][q]; })
        .sort(function (x, y) { return x - y; });
    });
    return res;
  }
  function paintRack(x0, x1, y0, y1) {
    var p0 = S.toScreen(x0, y0);
    var p1 = S.toScreen(x1, y1);
    var x = Math.min(p0[0], p1[0]), y = Math.min(p0[1], p1[1]);
    var w = Math.abs(p1[0] - p0[0]), h = Math.abs(p1[1] - p0[1]);
    if (w < 1 || h < 1) return;
    ctx.fillStyle = PAL.rack;
    ctx.fillRect(x, y, w, h);
    ctx.fillStyle = PAL.rackEdge;
    ctx.fillRect(x, y + h - 1, w, 1);
    if (LIGHT) {
      /* a clear edge all round, so a rack reads on the pale floor */
      ctx.strokeStyle = PAL.rackEdge; ctx.lineWidth = 1;
      ctx.strokeRect(x + 0.5, y + 0.5, w - 1, h - 1);
    }
  }
  var yFb0 = (typeof S.ymin === "number") ? S.ymin + 1 : 2;
  var yFb1 = (typeof S.ymax === "number") ? S.ymax - 1 : 60;
  for (a = 0; a <= nA && a <= showA; a++) {
    var gx0 = (a === 0) ? S.xmin : aisleXS[a - 1] + awM / 2;
    var gx1 = (a === nA) ? S.xmax : aisleXS[a] - awM / 2;
    if (gx1 - gx0 <= 0) continue;
    var fl = (a === 0) ? 0 : a - 1, fr = (a === nA) ? nA - 1 : a;
    var byB = rackBlockYs(fl, fr);
    var bks = Object.keys(byB);
    if (!bks.length) { paintRack(gx0, gx1, yFb0, yFb1); continue; }
    bks.forEach(function (bk) {
      var ys = byB[bk];
      var ng = Math.max(1, Math.ceil(ys.length / 4));
      for (var gg = 0; gg < ng; gg++) {
        var y0 = ys[Math.min(ys.length - 1, gg * 4)] - 0.55;
        var y1 = ys[Math.min(ys.length - 1, gg * 4 + 3)] + 0.55;
        paintRack(gx0, gx1, y0, y1);
      }
    });
  }
  /* Aisle pieces: aisle interior. */
  ctx.fillStyle = PAL.aisle;
  F._aisleLabelEvery = (S.k * 3.0 < (LIGHT ? 40 : 26)) ? 2 : 1;
  if (p >= 0.75) {
    F._dimTag = false;
    /* BACK labels: far (top) end of each aisle, just above the rack tops. */
    var topByAisle = {};
    for (i = 0; i < slots.length; i++) {
      var sT = slots[i];
      if (topByAisle[sT[1]] === undefined || sT[4] > topByAisle[sT[1]]) topByAisle[sT[1]] = sT[4];
    }
    for (a = 0; a < showA; a += F._aisleLabelEvery) {
      var ax2 = aisleX.length > a ? aisleX[a] : (5 + a * 3);
      var yTa = topByAisle[a];
      if (yTa === undefined) yTa = (typeof S.ymax === "number") ? S.ymax - 1 : null;
      if (yTa === undefined || yTa === null) continue;
      var rackTopPx = S.toScreen(ax2, yTa + 0.55)[1];
      var lyA = rackTopPx - (LIGHT ? Math.round(fsz(F, TIER_MIN_LIGHT.aisle) * 1.25) + 3 : 26);
      if (lyA < S.frame.interiorRect.y + 2) lyA = S.frame.interiorRect.y + 2;
      var pb = S.toScreen(ax2, yTa);
      if (LIGHT) text(F, ctx, String(a + 1), pb[0], lyA, "aisle", { align: "center", fixed: true, plate: false });
      else text(F, ctx, String(a + 1), pb[0] - 6, lyA, "aisle");
    }
  }
  if (p >= 0.9) {
    F._dimTag = true;
    /* Place words at the real spot on the floor (x from the layout), on the
     * front row; a word that would touch one already placed goes up one row,
     * and is left out when there is no room. PACK and STAGING come first. */
    var labels6 = ["DOOR", "CARTS", "STAGING", "PACK", "BREAK"];
    var IR = S.frame.interiorRect, ly = IR.y + IR.h - 20;
    var meanX = function (arr, ix) {
      var n = 0, sx = 0;
      (arr || []).forEach(function (q) { if (q && typeof q[ix] === "number") { sx += q[ix]; n++; } });
      return n ? sx / n : null;
    };
    var stX = meanX(layout.stations, 1);
    if (stX === null && layout.pack_drop) stX = layout.pack_drop[0];
    if (stX === null && layout.depot) stX = layout.depot[0];
    var stgX = meanX(layout.staging, 1);
    if (stgX === null) stgX = meanX(layout.docks, 1);
    var want = [
      ["PACK", stX, "bottom"], ["STAGING", stgX, "bottom"],
      ["BREAK", layout.break_room ? layout.break_room[0] : null, layout.break_room ? layout.break_room[1] : null],
      ["DOOR", layout.door ? layout.door[0] : null,
        (layout.door_wall === "back" && layout.door) ? layout.door[1] : "bottom"],
      ["CARTS", layout.depot ? layout.depot[0] : null, "bottom"]];
    var placed = [], wScale = 9.5 * (F.textScale || 1);
    F.texts.forEach(function (b) { if (b.tier === "aisle") placed.push({ x: b.x, w: b.w, y: b.y }); });
    /* light theme: a word goes on the front row at its real spot, or one row up, or slides sideways: the first
     * place where it touches no other text; when there is none it is left out */
    var lpx = fsz(F, TIER_MIN_LIGHT.tag), lh2 = Math.round(lpx * 1.25), lstep = lh2 + 3;
    function placeLight(wl) {
      var ww = mw(wl[0], lpx), cxp = S.toScreen(wl[1], 0)[0], rows = [], r, sl, xx;
      if (wl[2] === "bottom") { for (r = 0; r < 4; r++) rows.push([IR.y + IR.h - lh2 - 3 - r * lstep, r]); }
      else {
        var base = Math.max(IR.y + 4, S.toScreen(0, wl[2])[1] - 6);
        rows = [[base, 0], [base + lstep, 1], [base - lstep, 1], [base + 2 * lstep, 2], [base - 2 * lstep, 2]];
      }
      var slides = [[0, 0], [-(ww + 10), 1], [ww + 10, 1], [-2 * (ww + 10), 2], [2 * (ww + 10), 2]];
      /* the nearest free place to the real spot: a row or a slide costs a step each, a row a little more */
      var cands = [];
      for (r = 0; r < rows.length; r++) for (sl = 0; sl < slides.length; sl++) cands.push([rows[r][1] * 0.6 + slides[sl][1], rows[r][0], slides[sl][0]]);
      cands.sort(function (a, b) { return a[0] - b[0]; });
      for (r = 0; r < cands.length; r++) {
        if (cands[r][1] < IR.y + 2 || cands[r][1] + lh2 > IR.y + IR.h - 1) continue;
        xx = Math.max(IR.x + 4, Math.min(IR.x + IR.w - ww - 4, cxp - ww / 2 + cands[r][2]));
        if (boxHit(F, xx, cands[r][1], ww, lh2)) continue;
        if (text(F, ctx, wl[0], xx, cands[r][1], "tag", { fixed: true, plate: false })) return;
      }
    }
    want.forEach(function (wl) {
      if (wl[1] === null || wl[1] === undefined) return;
      if (LIGHT) { placeLight(wl); return; }
      var wpx = wl[0].length * wScale + 6, cxp = S.toScreen(wl[1], 0)[0];
      var lx = Math.max(IR.x + 4, Math.min(IR.x + IR.w - wpx - 4, cxp - wpx / 2));
      var rowsY = wl[2] === "bottom" ? [ly, ly - 18 * (F.textScale || 1)] :
        [Math.max(IR.y + 4, S.toScreen(0, wl[2])[1] - 6), Math.max(IR.y + 4, S.toScreen(0, wl[2])[1] - 6) + 18 * (F.textScale || 1)];
      /* A door placed on the back wall: the word may sit on the back cross-aisle or one row up/down, and slide further. */
      var backDoor = wl[0] === "DOOR" && layout.door_wall === "back" && typeof wl[2] === "number";
      if (backDoor) {
        var rb = Math.max(IR.y + 4, S.toScreen(0, wl[2])[1] - 6), rs = 18 * (F.textScale || 1);
        rowsY = [rb, rb + rs, Math.max(IR.y + 2, rb - rs)];
      }
      var done = false;
      for (var ri = 0; ri < rowsY.length && !done; ri++) {
        /* the real spot first; when a word is in the way, slide sideways on the same row */
        var slide = backDoor ? [0, -(wpx + 8), wpx + 8, -2 * (wpx + 8), 2 * (wpx + 8)] : [0, -(wpx + 8), wpx + 8];
        for (var si2 = 0; si2 < slide.length && !done; si2++) {
          var lx2 = Math.max(IR.x + 4, Math.min(IR.x + IR.w - wpx - 4, lx + slide[si2]));
          var clash = placed.some(function (q) {
            return Math.abs(q.y - rowsY[ri]) < 16 * (F.textScale || 1) && lx2 < q.x + q.w + 6 && lx2 + wpx > q.x - 6;
          });
          if (clash) continue;
          text(F, ctx, wl[0], lx2, rowsY[ri], "tag");
          placed.push({ x: lx2, w: wpx, y: rowsY[ri] });
          done = true;
        }
      }
    });
    F._labelBoxes = F.texts.filter(function (b) {
      return labels6.indexOf(b.s) >= 0;
    }).map(function (b) { var o = { s: b.s, x: b.x, y: b.y, w: b.w, h: b.h }; if (LIGHT) o.px = b.px; return o; });
    F._dimTag = false;
  }
  ctx.restore();
}
/* ---- Marks: one small drawing per item state, used on the stage and in every legend ---- */
var BOX_COL = "#d9b16f", BOX_TAPE = "#8a6a3a", TRUCK_COL = "#8fa3bd";
function drawMark(ctx, st, cx, cy, size, col) {
  var s = size, h = s / 2;
  ctx.save();
  ctx.lineWidth = Math.max(1, s / 12);
  if (st === 0) {
    ctx.fillStyle = col || FAMILIES[0];
    ctx.fillRect(cx - h * 0.7, cy - h * 0.7, s * 0.7, s * 0.7);
    ctx.strokeStyle = ia(0.9);
    ctx.strokeRect(cx - h * 0.7, cy - h * 0.7, s * 0.7, s * 0.7);
  } else if (st === 1) {
    ctx.fillStyle = PAL.deep; ctx.strokeStyle = PAL.textDim;
    ctx.fillRect(cx - h, cy - h * 0.7, s, s * 0.7); ctx.strokeRect(cx - h, cy - h * 0.7, s, s * 0.7);
    ctx.fillStyle = col || FAMILIES[0];
    ctx.fillRect(cx - h * 0.7, cy - h * 0.4, s * 0.28, s * 0.28);
    ctx.fillRect(cx - h * 0.1, cy - h * 0.4, s * 0.28, s * 0.28);
  } else if (st === 2) {
    ctx.fillStyle = col || FAMILIES[0];
    ctx.fillRect(cx - h * 0.8, cy - h * 0.2, s * 0.3, s * 0.3);
    ctx.fillRect(cx - h * 0.2, cy - h * 0.2, s * 0.3, s * 0.3);
    ctx.fillRect(cx + h * 0.4, cy - h * 0.2, s * 0.3, s * 0.3);
    ctx.fillStyle = PAL.cell; ctx.fillRect(cx - h, cy + h * 0.4, s, s * 0.18);
  } else if (st === 3) {
    ctx.strokeStyle = BOX_COL; ctx.fillStyle = col || FAMILIES[0];
    ctx.strokeRect(cx - h * 0.7, cy - h * 0.2, s * 0.7, s * 0.6);
    ctx.beginPath(); ctx.moveTo(cx - h * 0.7, cy - h * 0.2); ctx.lineTo(cx - h, cy - h * 0.8);
    ctx.moveTo(cx + h * 0.7, cy - h * 0.2); ctx.lineTo(cx + h, cy - h * 0.8); ctx.stroke();
    ctx.fillRect(cx - h * 0.25, cy + h * 0.05, s * 0.25, s * 0.25);
  } else if (st === 4 || st === 6) {
    var c6 = st === 6;
    ctx.fillStyle = c6 ? PAL.waste : BOX_COL;
    ctx.fillRect(cx - h * 0.8, cy - h * 0.7, s * 0.8, s * 0.8);
    ctx.strokeStyle = c6 ? "#7f1d1d" : BOX_TAPE;
    ctx.beginPath(); ctx.moveTo(cx, cy - h * 0.7); ctx.lineTo(cx, cy + h * 0.1); ctx.stroke();
    if (c6) {
      ctx.strokeStyle = "#fff";
      ctx.beginPath(); ctx.moveTo(cx - h * 0.4, cy - h * 0.4); ctx.lineTo(cx + h * 0.4, cy);
      ctx.moveTo(cx + h * 0.4, cy - h * 0.4); ctx.lineTo(cx - h * 0.4, cy); ctx.stroke();
    }
  } else if (st === 5) {
    ctx.fillStyle = TRUCK_COL;
    ctx.fillRect(cx - h, cy - h * 0.6, s * 0.65, s * 0.7);
    ctx.fillRect(cx + h * 0.35, cy - h * 0.2, s * 0.3, s * 0.3);
    ctx.fillStyle = PAL.ink;
    ctx.beginPath(); ctx.arc(cx - h * 0.5, cy + h * 0.5, s * 0.1, 0, 7); ctx.arc(cx + h * 0.5, cy + h * 0.5, s * 0.1, 0, 7); ctx.fill();
  }
  ctx.restore();
}
OpsStory.drawMark = drawMark;
OpsStory.legendItems = function () {
  return ITEM_LABELS.map(function (lb, i) { return { state: i, label: lb }; });
};
/* the dark theme keeps its three tiers; the light theme draws what x300 draws (the "simple" tier) at every speed, so
 * the floor and its frame look the same whatever the speed (the counts stay in the HTML legend) */
function tierOf(speed) {
  if (LIGHT) return "simple";
  return speed <= 60 ? "full" : (speed < 900 ? "simple" : "counts");
}
OpsStory.tierOf = tierOf;
/* light theme: the frame being drawn, so numbers written straight on the stage are placed like every other word */
var CURF = null;
function ptext(ctx, s, x, y, px, col, align) {
  ctx.font = fnt(px, true);
  ctx.textBaseline = "top";
  if (LIGHT && CURF && CURF.texts) {
    /* a count enters F.texts and is moved a line, or left out, when it would print over a word already drawn */
    var F = CURF, w = ctx.measureText(s).width, h = Math.round(px * 1.2), bx = x, k, by = null;
    if (align === "center") bx = x - w / 2; else if (align === "right") bx = x - w;
    var offs = [0, -1, 1, -2, 2];
    for (k = 0; k < offs.length; k++) {
      if (!boxHit(F, bx, y + offs[k] * h * 0.9, w, h)) { by = y + offs[k] * h * 0.9; break; }
    }
    if (by === null) { F.warnings.push("drop:" + s); return; }
    F.texts.push({ s: s, x: bx, y: by, w: w, h: h, tier: "num", px: px, avoid: false, pri: 6 });
    y = by;
  }
  ctx.textAlign = align || "left";
  ctx.fillStyle = col || PAL.text;
  ctx.fillText(s, x, y);
  ctx.textAlign = "left";
}
/* ---- Stock: boxes on the rack faces. Drawn once into a layer; a slot is
 * overpainted as empty (outlines only) when its last pick has happened. ---- */
function paintSlot(ctx, g, nFull) {
  var i;
  /* The payload has no replenishment and no stock level, so a shelf face is
   * never drawn as out of stock: it keeps at least one full box. Boxes are
   * taken off the face (outline left) in step with the share of the day's
   * picks from this slot that have happened. */
  if (nFull < g.nBox) {
    ctx.fillStyle = PAL.rack;
    ctx.fillRect(g.colX - 1, g.topY - 1, g.bs2 + 2, g.totH + 2);
  }
  if (g.best) { ctx.fillStyle = PAL.best; ctx.fillRect(g.colX - 2, g.topY - 2, g.bs2 + 4, g.totH + 4); }
  for (i = 0; i < g.nBox; i++) {
    var bx = g.colX, by = g.topY + i * g.cell;
    if (i >= nFull) {
      ctx.strokeStyle = PAL.slotEmpty;
      ctx.lineWidth = 1;
      ctx.strokeRect(bx, by, g.bs2, g.bs2);
    } else {
      ctx.fillStyle = g.col;
      ctx.fillRect(bx, by, g.bs2, g.bs2);
      ctx.strokeStyle = ia(0.9);
      ctx.lineWidth = 1;
      ctx.strokeRect(bx, by, g.bs2, g.bs2);
      if (g.glyph) drawGlyph(ctx, g.glyph, bx + g.bs2 / 2, by + g.bs2 / 2, g.bs2 * 0.8, PAL.ink);
    }
  }
}
/* The payload has no stock level and no replenishment event, so a shelf face is
 * never drawn as emptied: every slot keeps all its boxes all day. An item that
 * is picked is shown leaving by its flight into the cart, and counted in the
 * legend ("On the shelf" falls, "In a cart" rises), not by blanking the rack. */
function stockFull(nBox, p, m) {
  return nBox;
}
function drawStock(ctx, F, rt, lay) {
  if (!F.layers.stock) return;
  var S = F.S, layout = rt.raw.layout || {};
  var slots = layout.slots || [];
  if (!slots.length) return;
  var p = F.effects && F.effects.build_floor !== undefined ? F.effects.build_floor : 1;
  if (p < 1) return;
  F._stockStars = 0;
  var bs = Math.max(6, Math.min(12, Math.floor(S.k * 0.45)));
  var showGlyph = bs >= 10;
  var aisleX2 = layout.aisle_x || [];
  var awM2 = aisleWidthM(layout);
  var bayPx = S.k * 1.2;
  var t = F.t;
  lay.geo = [];
  lay.depl = [];
  for (var si = 0; si < slots.length; si++) {
    var sl = slots[si];
    var ai = sl[1];
    var ax = aisleX2.length > ai ? aisleX2[ai] : sl[3];
    var dir = (slotSide(layout, si) === "L") ? -1 : 1;
    var sp = S.toScreen(ax + dir * awM2 / 2, sl[4]);
    var itemI = si;
    try {
      var bsk = (rt.raw.bin_skus && rt.raw.bin_skus[si]) ? rt.raw.bin_skus[si][0] : si;
      itemI = (bsk !== undefined) ? bsk : si;
    } catch (e) { itemI = si; }
    var fam = 0;
    try { fam = (rt.itemFam[itemI] || 0) % 12; } catch (e2) {}
    var isBest = (rt.slotRank[si] === undefined ? 1e18 : rt.slotRank[si]) <= rt.bestN;
    var nBox = 2 + (si % 2 === 0 ? 0 : 1);
    if (isBest) nBox = 3;
    var bs2 = Math.max(6, Math.min(bs, Math.floor((bayPx * 0.9) / nBox) - 2));
    if (!(bs2 >= 6)) bs2 = 6;
    var cell = bs2 + 2, totH = nBox * cell;
    var g = { colX: sp[0] + dir * 3 - (dir < 0 ? bs2 : 0), topY: sp[1] - totH / 2,
      bs2: bs2, cell: cell, totH: totH, nBox: nBox, best: isBest, col: FAMILIES[fam % 12],
      glyph: (showGlyph && bs2 >= 10) ? ITEM_GLYPHS[fam % 12] : null, fx: sp[0], fy: sp[1] };
    lay.geo.push(g);
    var times = rt.slotTimes[si] || [], m = times.length, pd = 0, prevFull = nBox, q;
    while (pd < m && times[pd] <= t) pd++;
    paintSlot(ctx, g, stockFull(nBox, pd, m));
    for (q = 0; q < m; q++) {
      var fq = stockFull(nBox, q + 1, m);
      if (fq !== prevFull) { lay.depl.push({ t: times[q], si: si, full: fq }); prevFull = fq; }
    }
    if (isBest) {
      drawGlyph(ctx, "star", g.colX + bs2 / 2, g.topY - 12, 12, "#f5c542");
      F._stockStars++;
    }
  }
  lay.depl.sort(function (a, b) { return a.t - b.t; });
  var d = 0;
  while (d < lay.depl.length && lay.depl[d].t <= t) d++;
  lay.dp = d;
  lay.stars = F._stockStars;
}
/* ---- Layers: floor, racks, labels and stock are drawn once and redrawn only
 * when the view or the size changes ---- */
function newCanvas(ctl) {
  var c = document.createElement("canvas");
  c.width = ctl._canvas.width; c.height = ctl._canvas.height;
  return c;
}
function layerM(ctl, F) {
  var dpr = ctl._dpr || 1, Z = F.zoom;
  if (!Z) return [dpr, 0, 0, dpr, 0, 0];
  var k = dpr * Z.z;
  return [k, 0, 0, k, -Z.x0 * k, -Z.y0 * k];
}
function layerKey(ctl, F, rt) {
  var S = F.S, o = S.toScreen(0, 0);
  var p = F.effects && F.effects.build_floor !== undefined ? F.effects.build_floor : 1;
  var zk = F.zoom ? [F.zoom.z.toFixed(2), F.zoom.x0.toFixed(1), F.zoom.y0.toFixed(1)].join(",") : "0";
  return [zk, F.way, ctl._dpr, S.frame.LH, F.insetLeft, ctl._noSide ? 1 : 0, F.textScale,
    THEME, (F.cs || 0).toFixed(3), S.frame.interiorRect.y,
    p, F.layers.stock ? 1 : 0, F.scenesOwn ? 1 : 0, S.k.toFixed(4), o[0].toFixed(2), o[1].toFixed(2),
    rt.lines ? rt.lines.length : 0].join("|");
}
function buildLayers(ctl, F, rt, key, runPainter) {
  var lay = ctl._lay && ctl._lay.rt === rt ? ctl._lay : (ctl._lay = { rt: rt });
  if (!lay.a) { lay.a = newCanvas(ctl); lay.b = newCanvas(ctl); }
  if (lay.a.width !== ctl._canvas.width || lay.a.height !== ctl._canvas.height) {
    lay.a.width = lay.b.width = ctl._canvas.width;
    lay.a.height = lay.b.height = ctl._canvas.height;
  }
  var dpr = ctl._dpr || 1, saveTexts = F.texts, ca = lay.a.getContext("2d"), cb = lay.b.getContext("2d");
  var lm = layerM(ctl, F);
  F.texts = [];
  ca.setTransform(1, 0, 0, 1, 0, 0);
  ca.clearRect(0, 0, lay.a.width, lay.a.height);
  ca.setTransform(lm[0], lm[1], lm[2], lm[3], lm[4], lm[5]);
  ca.fillStyle = PAL.bg;
  ca.fillRect(0, 0, 1280, F.S.frame.LH);
  runPainter(ca, "floor", function (c, F2, R2) { drawFloor(c, F2, R2); });
  lay.metaA = { aisle: F._aisleCount, every: F._aisleLabelEvery, boxes: F._labelBoxes };
  runPainter(ca, "stock", function (c, F2, R2) { drawStock(c, F2, R2, lay); });
  lay.metaA.stars = F._stockStars;
  lay.textsA = F.texts;
  F.texts = [];
  /* the apron's words are placed clear of the floor's words (they are not drawn twice: only a collision seed) */
  F._seed = LIGHT ? lay.textsA : null;
  cb.setTransform(1, 0, 0, 1, 0, 0);
  cb.clearRect(0, 0, lay.b.width, lay.b.height);
  cb.setTransform(lm[0], lm[1], lm[2], lm[3], lm[4], lm[5]);
  runPainter(cb, "apron", function (c, F2, R2) { drawApronStatic(c, F2, R2); });
  lay.textsB = F.texts;
  F._seed = null;
  F.texts = saveTexts;
  lay.key = key;
  lay.builds = (lay.builds || 0) + 1;
  return lay;
}
function ensureLayers(ctl, F, rt, runPainter) {
  var key = layerKey(ctl, F, rt);
  var lay = ctl._lay && ctl._lay.rt === rt ? ctl._lay : null;
  if (!lay || lay.key !== key) lay = buildLayers(ctl, F, rt, key, runPainter);
  else if (lay.depl) {
    /* stock: overpaint slots emptied since the last frame, rebuild on rewind */
    var t = F.t, dp = lay.dp, dpr = ctl._dpr || 1;
    if (dp > 0 && t < lay.depl[dp - 1].t) lay = buildLayers(ctl, F, rt, key, runPainter);
    else if (dp < lay.depl.length && t >= lay.depl[dp].t) {
      var ca = lay.a.getContext("2d"), lm2 = layerM(ctl, F);
      ca.setTransform(lm2[0], lm2[1], lm2[2], lm2[3], lm2[4], lm2[5]);
      while (dp < lay.depl.length && t >= lay.depl[dp].t) {
        paintSlot(ca, lay.geo[lay.depl[dp].si], lay.depl[dp].full);
        dp++;
      }
      lay.dp = dp;
    }
  }
  F.texts = F.texts.concat(lay.textsA.map(function (b) { return Object.assign({}, b); }));
  F._aisleCount = lay.metaA.aisle; F._aisleLabelEvery = lay.metaA.every;
  F._labelBoxes = lay.metaA.boxes; F._stockStars = lay.metaA.stars;
  F._layerBuilds = lay.builds;
  return lay;
}
/* ---- Apron: geometry, static parts (layer), live parts (each frame) ---- */
var LANE_W = 124;
function apronGeom(F, rt) {
  var S = F.S, A = S.frame.apronRect, layout = rt.raw.layout || {};
  var by = A.y + 2, G = { A: A, by: by };
  var lh = 0, lpxL = 0;
  if (LIGHT) { lpxL = fsz(F, TIER_MIN_LIGHT.tag); lh = Math.round(lpxL * 1.25); }
  G.lh = lh;
  G.board = { x: A.x + 6, y: by, w: 150, h: 34 };
  if (LIGHT) {
    /* "ORDERS" and its number side by side, the waiting chips under them */
    var wOrd = mw("ORDERS", lpxL), wNum = mw("9999", lpxL);
    G.board.numX = 6 + wOrd + 8;
    G.board.w = Math.max(150, Math.ceil(6 + wOrd + 8 + wNum + 8));
    G.board.h = Math.max(34, lh + 19);
  }
  var sts = layout.stations || [], cells = [], i;
  var order = [];
  for (i = 0; i < sts.length; i++) order.push({ k: i, x: S.toScreen(sts[i][1], sts[i][2])[0] });
  order.sort(function (a, b) { return a.x - b.x; });
  var prev = G.board.x + G.board.w + 26;
  for (i = 0; i < order.length; i++) {
    var cx = Math.max(order[i].x, prev + 24);
    cx = Math.min(cx, A.x + A.w - 26);
    prev = cx + 24;
    cells[order[i].k] = { cx: cx, x: cx - 22, y: by, w: 44, h: 34, name: sts[order[i].k][0] };
  }
  G.cells = cells;
  var docks = layout.docks || [], grp = {}, n = rt.trucks.length;
  var labelY = by + 35, laneY = by + 52, bayY = by + 79;
  var laneH = LIGHT ? Math.max(24, lh + 2) : 24;
  if (LIGHT) { labelY = by + Math.max(34, G.board.h) + 2; laneY = labelY + lh + 2; bayY = laneY + laneH + 3; }
  G.lanes = []; G.trucks = [];
  var sharedN = {};
  for (i = 0; i < n; i++) sharedN[rt.trucks[i].dock] = (sharedN[rt.trucks[i].dock] || 0) + 1;
  var seen = {}, right = 0;
  G.legacy = !!F.scenesOwn;
  var lpx = Math.round(11 * Math.min(1.2, Math.min(1.5, F.textScale || 1)));
  G.lpx = lpx;
  for (i = 0; i < n; i++) {
    var tk = rt.trucks[i], dockX = 200 + i * 220;
    try {
      var dk = docks[Number(tk.dock) || 0];
      if (dk) dockX = S.toScreen(dk[1], dk[2])[0];
    } catch (e) {}
    if (G.legacy) {
      var okx = Math.max(30, Math.min(950, dockX));
      G.lanes.push({ x: okx - 40, y: A.y + 4 + 42, w: 80, h: 26, k: i });
      G.trucks.push({ cx: Math.max(30, Math.min(950, dockX)), y: A.y + 4 + 72, h: 64, w: 56, k: i });
      continue;
    }
    var gi = seen[tk.dock] = (seen[tk.dock] === undefined ? 0 : seen[tk.dock] + 1);
    var gn = sharedN[tk.dock];
    var lw = Math.max(LANE_W, String(tk.carrier || tk.id).length * 0.7 * lpx + 8.5 * lpx + 8);
    if (LIGHT) lw = Math.max(LANE_W, Math.ceil(mw(String(tk.carrier || tk.id) + " " + fmtClock((rt.clock0 || 480) + tk.departs), lpxL) + 12));
    var lx = dockX + (gi - (gn - 1) / 2) * (lw + 8) - lw / 2;
    lx = Math.max(A.x + 4, Math.min(A.x + A.w - lw - 4, lx));
    G.lanes.push({ x: lx, y: laneY, w: lw, h: laneH, labelY: labelY, k: i });
    if (lx + lw > right) right = lx + lw;
    G.trucks.push({ cx: lx + lw / 2, y: bayY, h: 59, w: 60, k: i });
  }
  if (LIGHT && !G.legacy && G.lanes.length > 0) {
    /* the carrier strip: lanes never run into each other (a lane is as wide as its words), left to right, and the
     * whole strip is pulled back inside the apron when it would run off the right edge */
    var pw0 = Math.max(112, Math.ceil(mw("left behind", lpxL) + mw("00", lpxL) + 18));
    var ord2 = G.lanes.map(function (l, ix) { return ix; }).sort(function (a, b) { return G.lanes[a].x - G.lanes[b].x; });
    var cur2 = A.x + 4, lim2 = A.x + A.w - 4 - pw0 - 8, oi2;
    ord2.forEach(function (ix) { var l = G.lanes[ix]; if (l.x < cur2) l.x = cur2; cur2 = l.x + l.w + 8; });
    for (oi2 = ord2.length - 1; oi2 >= 0; oi2--) {
      var l2 = G.lanes[ord2[oi2]];
      if (l2.x + l2.w > lim2) l2.x = lim2 - l2.w;
      lim2 = l2.x - 8;
    }
    right = 0;
    G.lanes.forEach(function (l, ix) { G.trucks[ix].cx = l.x + l.w / 2; if (l.x + l.w > right) right = l.x + l.w; });
  }
  var px = right + 8;
  if (px + 112 > A.x + A.w - 4) px = A.x + A.w - 116;
  var pileW = LIGHT ? Math.max(112, Math.ceil(mw("left behind", lpxL) + mw("00", lpxL) + 18)) : 112;
  if (LIGHT && px + pileW > A.x + A.w - 4) px = A.x + A.w - pileW - 4;
  G.pile = G.legacy ? null : { x: px, y: laneY, w: pileW, h: laneH, labelY: labelY };
  return G;
}
function drawApronStatic(ctx, F, rt) {
  var S = F.S, p = F.effects && F.effects.build_floor !== undefined ? F.effects.build_floor : 1;
  if (p < 1) return;
  var G = apronGeom(F, rt), A = G.A, i, ts = Math.min(1.5, F.textScale || 1);
  ctx.save();
  ctx.fillStyle = PAL.apron;
  ctx.fillRect(A.x, A.y, A.w, A.h);
  if (LIGHT) { ctx.fillStyle = PAL.laneEdge; ctx.fillRect(A.x, A.y, A.w, 1); }
  ctx.fillStyle = PAL.deep;
  ctx.fillRect(G.board.x, G.board.y, G.board.w, G.board.h);
  if (LIGHT) { ctx.strokeStyle = PAL.laneEdge; ctx.lineWidth = 1; ctx.strokeRect(G.board.x + 0.5, G.board.y + 0.5, G.board.w - 1, G.board.h - 1); }
  F._dimTag = true;
  if (LIGHT) text(F, ctx, "ORDERS", G.board.x + 6, G.board.y + 3, "tag", { fixed: true, plate: false });
  else text(F, ctx, "ORDERS", G.board.x + 4, G.board.y + 2, "tag");
  F._dimTag = false;
  for (i = 0; i < G.cells.length; i++) {
    var c = G.cells[i];
    if (!c) continue;
    ctx.fillStyle = PAL.cell;
    ctx.fillRect(c.x, c.y, c.w, c.h);
    ctx.fillStyle = PAL.cellIn;
    ctx.fillRect(c.x + 2, c.y + 2, 20, c.h - 4);
  }
  for (i = 0; G.legacy && i < G.lanes.length; i++) {
    ctx.fillStyle = PAL.lane;
    ctx.fillRect(G.lanes[i].x, G.lanes[i].y, G.lanes[i].w, G.lanes[i].h);
    ctx.fillStyle = PAL.truck;
    ctx.fillRect(G.trucks[i].cx - 28, G.trucks[i].y, 56, 64);
    ctx.fillStyle = PAL.textDim;
    ctx.fillRect(G.trucks[i].cx - 28, G.trucks[i].y, 56, 10);
  }
  for (i = 0; !G.legacy && i < G.lanes.length; i++) {
    var ln = G.lanes[i], tk = rt.trucks[i];
    ctx.fillStyle = PAL.lane;
    ctx.fillRect(ln.x, ln.y, ln.w, ln.h);
    ctx.strokeStyle = PAL.laneEdge; ctx.lineWidth = 1;
    ctx.strokeRect(ln.x + 0.5, ln.y + 0.5, ln.w - 1, ln.h - 1);
    if (LIGHT) text(F, ctx, String(tk.carrier || tk.id) + " " + fmtClock((rt.clock0 || 480) + tk.departs),
      ln.x + 2, ln.labelY, "tag", { fixed: true, plate: false, col: PAL.text });
    else ptext(ctx, String(tk.carrier || tk.id) + " " + fmtClock((rt.clock0 || 480) + tk.departs),
      ln.x, ln.labelY, G.lpx, PAL.text);
    var tb = G.trucks[i];
    ctx.setLineDash([3, 3]); ctx.strokeStyle = PAL.laneEdge;
    ctx.strokeRect(tb.cx - tb.w / 2 + 0.5, tb.y + 0.5, tb.w - 1, tb.h - 1);
    ctx.setLineDash([]);
  }
  if (G.pile) {
    /* neutral until the day ends; the live pass paints it red and writes its label */
    ctx.fillStyle = PAL.lane;
    ctx.fillRect(G.pile.x, G.pile.y, G.pile.w, G.pile.h);
    ctx.strokeStyle = PAL.laneEdge; ctx.strokeRect(G.pile.x + 0.5, G.pile.y + 0.5, G.pile.w - 1, G.pile.h - 1);
  }
  ctx.restore();
}
function drawChip(ctx, x, y, col, halo, sz) {
  var z = sz || 4;
  ctx.fillStyle = col;
  ctx.fillRect(x, y, z, z);
  if (sz) { ctx.strokeStyle = ia(0.9); ctx.lineWidth = 1; ctx.strokeRect(x, y, z, z); }
  if (halo) { ctx.strokeStyle = PAL.halo; ctx.lineWidth = 1.2; ctx.strokeRect(x - 1.5, y - 1.5, z + 3, z + 3); }
}
function drawBox(ctx, cx, cy, sz, kind, halo, lid) {
  var h = sz / 2;
  ctx.save();
  if (kind === "open") {
    var f = (1 - (lid === undefined ? 0 : lid)) * h * 0.9;
    ctx.fillStyle = BOX_COL;
    ctx.fillRect(cx - h, cy - h * 0.4, sz, h * 1.4);
    ctx.strokeStyle = BOX_TAPE; ctx.lineWidth = 1;
    ctx.strokeRect(cx - h + 0.5, cy - h * 0.4 + 0.5, sz - 1, h * 1.4 - 1);
    if (f > 0.4) {
      ctx.beginPath();
      ctx.moveTo(cx - h, cy - h * 0.4); ctx.lineTo(cx - h - f * 0.4, cy - h * 0.4 - f);
      ctx.moveTo(cx + h, cy - h * 0.4); ctx.lineTo(cx + h + f * 0.4, cy - h * 0.4 - f);
      ctx.stroke();
    }
  } else {
    var red = kind === "left";
    ctx.fillStyle = red ? PAL.waste : BOX_COL;
    ctx.fillRect(cx - h, cy - h, sz, sz);
    ctx.strokeStyle = red ? "#7f1d1d" : BOX_TAPE; ctx.lineWidth = 1;
    ctx.strokeRect(cx - h + 0.5, cy - h + 0.5, sz - 1, sz - 1);
    if (sz >= 6) { ctx.beginPath(); ctx.moveTo(cx, cy - h); ctx.lineTo(cx, cy + h); ctx.stroke(); }
  }
  if (halo) { ctx.strokeStyle = PAL.halo; ctx.lineWidth = 1.4; ctx.strokeRect(cx - h - 2, cy - h - 2, sz + 4, sz + 4); }
  ctx.restore();
}
/* A lane (or the pile) holds cols x rows boxes side by side; boxes past that
 * are stacked on top of the first ones, shifted by 2 px per extra layer, so
 * every box has a drawn place (the count beside the lane is the exact number). */
function gridPos(L, idx) {
  var pitch = 7, cols = Math.floor((L.w - 4) / pitch), rows = Math.max(1, Math.floor((L.h - 3) / pitch));
  var cap = cols * rows, layer = idx >= cap ? Math.floor(idx / cap) : 0, i2 = idx - layer * cap;
  return [L.x + 5 + (i2 % cols) * pitch + Math.min(layer, 3) * 2,
    L.y + 5 + Math.floor(i2 / cols) * pitch + Math.min(layer, 3) * 2, cap, layer];
}
function lanePos(L, idx) { return gridPos(L, idx); }
function pilePos(P, idx) { return gridPos(P, idx); }
var HAND_MIN = 0.5, LOAD_MIN = 0.8, PULL_MIN = 1.0, MERGE = 0.3, LID = 0.25;
/* Cart to bench hand-over. When pack starts less than HAND_MIN after the tour
 * ends (often at the same minute) the glyphs still fly from the cart to the
 * bench spot where the box fills; the flight runs from the tour end to hoEnd,
 * which may pass pack start by up to 60% of the pack time (and never past the
 * pack end), so a pack that starts at the tour end is still seen as a move. */
function shortHand(rec) { return rec.tPack - rec.tEnd < HAND_MIN; }
function hoEndOf(rec) {
  var d = isFinite(rec.tPack1) ? rec.tPack1 - rec.tPack : HAND_MIN;
  return Math.max(rec.tEnd, Math.min(rec.tEnd + HAND_MIN, rec.tPack + 0.6 * Math.max(0, d)));
}
function cartEnd(F, rt, rec, fallback) {
  var tr = rt.tours[rec.tour], lp = tr ? tr.path[tr.path.length - 1] : null;
  if (!lp) return fallback;
  var o = F.S.toScreen(lp[1], lp[2]);
  return [o[0] + 14, o[1] - 10];
}
/* live apron: orders board, bench queues, boxes, lanes, trucks, left-behind pile.
 * Base items are drawn before the people; flights are queued in F._fly. */
function drawApronLive(ctx, F, rt, t, tier) {
  var S = F.S, G = F._G = apronGeom(F, rt), i, j, k;
  var p = F.effects && F.effects.build_floor !== undefined ? F.effects.build_floor : 1;
  if (p < 1) return;
  var full = tier === "full", counts = tier === "counts";
  var ts = Math.min(1.5, F.textScale || 1);
  var fr = F.followRow;
  F._fly = [];
  /* orders board */
  var wait = 0;
  for (k = 0; k < rt.orders.length; k++) {
    var o = rt.orders[k];
    if (o.arrival <= t && (o.pk0 === undefined || o.pk0 < 0 || o.pk0 > t)) wait++;
  }
  F._waiting = wait;
  if (LIGHT) text(F, ctx, String(wait), G.board.x + G.board.numX, G.board.y + 3, "tag", { fixed: true, plate: false });
  else text(F, ctx, String(wait), G.board.x + 112, G.board.y + 2, "tag");
  var nsl = Math.min(6, wait);
  for (k = 0; k < nsl; k++) {
    ctx.fillStyle = PAL.text;
    ctx.fillRect(G.board.x + 4 + k * 10, G.board.y + (LIGHT ? G.lh + 6 : 20), 8, 12);
  }
  var tq0 = quantizeRT(rt, t, F.speed, F.still);
  var C = F._items = itemCountsAt(rt, tq0);
  /* the counts shown (plate, legend, bench badges, tiles) all read the same quantised time */
  var tc = counts ? tq0 : t;
  var endNow = tq0 >= leftFrom(rt);
  if (!G.legacy && G.pile && endNow) {
    ctx.fillStyle = PAL.pileBg;
    ctx.fillRect(G.pile.x, G.pile.y, G.pile.w, G.pile.h);
    ctx.strokeStyle = PAL.pileEdge; ctx.strokeRect(G.pile.x + 0.5, G.pile.y + 0.5, G.pile.w - 1, G.pile.h - 1);
  }
  /* bench queues and the box being packed */
  var rank = [], benchN = [];
  F._benchN = benchN;
  for (k = 0; k < G.cells.length; k++) { rank[k] = 0; benchN[k] = 0; }
  for (k = 0; k < rt.stLines.length; k++) {
    var cell = G.cells[k] || G.cells[0];
    var arr = rt.stLines[k], r = 0, ov = 0, inPack = 0;
    if (!cell) continue;
    for (i = 0; i < arr.length; i++) {
      var rec = arr[i];
      if (rec.tEnd > tc) break;
      if (tc >= rec.tPack) { if (tc < rec.tStage) inPack++; continue; }
      var qx = cell.x + 3 + (r % 4) * 5, qy = cell.y + 3 + Math.floor(r / 4) * 5;
      var halo = rec.row === fr;
      /* the chip rows hold 24; the followed order is always drawn (last row, ringed) */
      if (!counts && (r < 24 || halo)) {
        var hoEnd, shortH = shortHand(rec);
        if (r >= 24) { qx = cell.x + 3 + (ov % 4) * 5; qy = cell.y + 3 + 25; ov++; }
        if (shortH) { qx = cell.x + 8 + Math.min(2, rec.bj || 0) * 5; qy = cell.y + 12; hoEnd = hoEndOf(rec); }
        else hoEnd = rec.tEnd + Math.min(HAND_MIN, Math.max(0, rec.tPack - rec.tEnd));
        if (full && t < hoEnd) {
          var o2 = cartEnd(F, rt, rec, [qx, qy]);
          F._fly.push({ k: "chip", x0: o2[0], y0: o2[1], x1: qx, y1: qy,
            u: easeIO((t - rec.tEnd) / Math.max(1e-6, hoEnd - rec.tEnd)), col: famColour(rt, rec.item),
            halo: halo, arc: 8 });
        } else drawChip(ctx, qx, qy, famColour(rt, rec.item), halo);
      }
      r++;
    }
    if (r > 24 && !counts) ptext(ctx, "+" + (r - 24), cell.x + 24, cell.y + 1, Math.round(9 * ts), PAL.textDim);
    rank[k] = r;
    benchN[k] = r + inPack;
  }
  /* boxes: packing, sliding to staging, in a lane, left behind */
  var bl = rt.boxList, nLeftDrawn = 0, topBoxes = [];
  for (i = 0; i < bl.length; i++) {
    var b = bl[i];
    if (t < b.tPack) continue;
    if (b.truck >= 0 && t >= b.tTruck) continue;
    var cl = G.cells[b.si] || G.cells[0];
    var halo2 = b.row === fr;
    if (G.legacy && t >= b.tPack1) continue;
    if (t < b.tPack1) {
      if (!cl || counts) continue;
      var d = Math.max(1e-6, b.tPack1 - b.tPack);
      var bx = cl.x + 33, by2 = cl.y + 19;
      var lid = full ? easeIO((t - (b.tPack1 - LID * d)) / (LID * d)) : (t >= b.tPack1 ? 1 : 0);
      var mu = (t - b.tPack) / (MERGE * d);
      drawBox(ctx, bx, by2, 12, "open", halo2, lid);
      for (j = 0; j < Math.min(3, b.lines.length); j++) {
        var lj = b.lines[j], sx0 = cl.x + 8 + j * 5, sy0 = cl.y + 12;
        var hEj = shortHand(lj) ? hoEndOf(lj) : lj.tPack;
        if (full && t < hEj) {
          var oj = cartEnd(F, rt, lj, [sx0, sy0]);
          F._fly.push({ k: "chip", x0: oj[0], y0: oj[1], x1: sx0, y1: sy0,
            u: easeIO((t - lj.tEnd) / Math.max(1e-6, hEj - lj.tEnd)), col: famColour(rt, lj.item),
            halo: halo2, arc: 8 });
          continue;
        }
        var muj = (t - Math.max(b.tPack, hEj)) / (MERGE * d);
        if (full && muj < 1) {
          F._fly.push({ k: "chip", x0: sx0, y0: sy0, x1: bx - 4 + j * 4, y1: by2 - 1,
            u: easeIO(muj), col: famColour(rt, lj.item), halo: halo2, arc: 6 });
        } else drawChip(ctx, bx - 5 + j * 4, by2 - 2, famColour(rt, lj.item), false);
      }
      continue;
    }
    var tgt = null, kind = "closed";
    if (b.left) {
      tgt = pilePos(G.pile, b.pileIdx); kind = endNow ? "left" : "closed";
      if (tgt && t >= b.tStage) nLeftDrawn++;
    } else if (b.laneIdx >= 0 && G.lanes[b.truck]) tgt = lanePos(G.lanes[b.truck], b.laneIdx);
    if (t < b.tStage) {
      if (!cl || counts || !tgt) continue;
      var u = (t - b.tPack1) / Math.max(1e-6, b.tStage - b.tPack1);
      var sx = cl.x + 33, sy = cl.y + 19;
      if (full) F._fly.push({ k: "box", x0: sx, y0: sy, x1: tgt[0] + 3, y1: tgt[1] + 3, u: easeIO(u), halo: halo2, kind: kind, arc: 4 });
      else drawBox(ctx, sx, sy, 12, "closed", halo2);
      continue;
    }
    if (counts || !tgt) continue;
    if (!b.left && full) {
      var dep = b.tTruck, ld = Math.min(LOAD_MIN, Math.max(1e-6, dep - b.tStage));
      var rf = (G.lanes[b.truck] && rt.laneBoxes[b.truck].length > 1) ? b.laneIdx / (rt.laneBoxes[b.truck].length - 1) : 0;
      var s0 = Math.max(b.tStage, dep - ld + 0.35 * ld * rf);
      if (t >= s0 && t < dep) {
        var tb = G.trucks[b.truck];
        F._fly.push({ k: "box", x0: tgt[0] + 3, y0: tgt[1] + 3, x1: tb.cx + (b.laneIdx % 5 - 2) * 4, y1: tb.y + 10,
          u: easeIO((t - s0) / Math.max(1e-6, dep - s0)), halo: halo2, kind: "closed", arc: 5 });
        continue;
      }
    }
    if (halo2) topBoxes.push([tgt[0] + 3, tgt[1] + 3, kind]);
    else drawBox(ctx, tgt[0] + 3, tgt[1] + 3, 6, kind, false);
  }
  for (i = 0; i < topBoxes.length; i++) drawBox(ctx, topBoxes[i][0], topBoxes[i][1], 6, topBoxes[i][2], true);
  if (G.legacy) {
    /* the present-mode scenes painter draws trucks and lane boxes; keep the old red pile */
    for (k = 0; k < G.trucks.length; k++) {
      var left = leftBehind(rt, k, t), tb0 = G.trucks[k];
      if (left > 0) {
        ctx.fillStyle = PAL.waste;
        var nn = Math.min(8, left);
        for (j = 0; j < nn; j++) ctx.fillRect(tb0.cx + 32 + (j % 4) * 8, tb0.y + 40 - Math.floor(j / 4) * 8, 7, 7);
      }
    }
  }
  /* lane counts and truck bays */
  for (k = 0; !G.legacy && k < G.lanes.length; k++) {
    var ln = G.lanes[k], bt = C.boxes.byTruck[k] || { staged: 0, loaded: 0 };
    if (bt.staged > 0 || counts) {
      if (LIGHT) {
        var spx = fsz(F, 12, 24);
        text(F, ctx, String(bt.staged), ln.x + ln.w - 4, ln.y + (ln.h - Math.round(spx * 1.25)) / 2, "tag",
          { align: "right", px: spx, fixed: true, plate: false, col: bt.staged > 31 || counts ? PAL.text : PAL.textDim });
      } else ptext(ctx, String(bt.staged), ln.x + ln.w - 4, ln.y + 6, Math.round(12 * ts),
        bt.staged > 31 || counts ? PAL.text : PAL.textDim, "right");
    }
    drawTruck(ctx, F, rt, t, G.trucks[k], bt, tier, ts);
  }
  /* boxes on no truck: "no truck" while the day runs, "left behind" (red) once it has ended */
  var nLeft = endNow ? C.boxes.left : C.boxes.held;
  var pcol = endNow ? PAL.leftTxt : PAL.textDim;
  if (!G.legacy && G.pile) {
    if (LIGHT) {
      text(F, ctx, endNow ? "left behind" : "no truck", G.pile.x + 2, G.pile.labelY, "tag", { fixed: true, plate: false, col: pcol });
      text(F, ctx, String(nLeft), G.pile.x + G.pile.w - 2, G.pile.labelY, "tag", { align: "right", fixed: true, plate: false, col: nLeft ? pcol : PAL.textDim });
    } else {
      ptext(ctx, endNow ? "left behind" : "no truck", G.pile.x, G.pile.labelY, G.lpx, pcol);
      ptext(ctx, String(nLeft), G.pile.x + G.pile.w - 2, G.pile.labelY, G.lpx, nLeft ? pcol : PAL.textDim, "right");
    }
  }
  if (counts) {
    if (nLeft && G.pile) ptext(ctx, String(nLeft), G.pile.x + 6, G.pile.y + 5, Math.round(13 * ts), pcol);
  }
}
function drawTruck(ctx, F, rt, t, tb, bt, tier, ts) {
  var tk = rt.trucks[tb.k], pp = clamp01((t - tk.departs) / PULL_MIN);
  if (tier !== "full") pp = t >= tk.departs ? 1 : 0;
  var gone = pp >= 1;
  var off = easeIO(pp) * (tb.h + 24);
  ctx.save();
  if (!gone) {
    var y0 = tb.y + off;
    ctx.fillStyle = PAL.truck;
    ctx.fillRect(tb.cx - 22, y0, 44, 42);
    ctx.fillStyle = PAL.textDim;
    ctx.fillRect(tb.cx - 22, y0, 44, 6);
    ctx.fillStyle = PAL.cab;
    ctx.fillRect(tb.cx - 15, y0 + 42, 30, 16);
    ctx.fillStyle = PAL.deep;
    ctx.fillRect(tb.cx - 11, y0 + 46, 22, 6);
    var n = bt.loaded;
    if (n > 0 && tier !== "counts") {
      for (var q = 0; q < Math.min(20, n); q++) {
        ctx.fillStyle = BOX_COL;
        ctx.fillRect(tb.cx - 19 + (q % 5) * 8, y0 + 9 + Math.floor(q / 5) * 8, 6, 6);
      }
    }
    if (n > 0) ptext(ctx, String(n), tb.cx, y0 + 18, LIGHT ? Math.min(fsz(F, 12, 16), 16) : Math.round(14 * ts),
      tier === "counts" ? PAL.truckNum : PAL.ink, "center");
  }
  ctx.restore();
}
function drawFlights(ctx, F) {
  var fl = F._fly || [], i;
  for (i = 0; i < fl.length; i++) {
    var f = fl[i], u = f.u, x = f.x0 + (f.x1 - f.x0) * u, y = f.y0 + (f.y1 - f.y0) * u - Math.sin(Math.PI * u) * f.arc;
    if (f.k === "ring") {
      ctx.save();
      ctx.strokeStyle = "rgba(245,197,66," + (0.25 + 0.6 * f.a).toFixed(2) + ")";
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(f.x0, f.y0, 5 + 3 * f.a, 0, 7); ctx.stroke();
      ctx.restore();
      continue;
    }
    if (f.k === "chip") drawChip(ctx, x - 1, y - 1, f.col, f.halo, 6);
    else drawBox(ctx, x, y, 7, f.kind || "closed", f.halo);
    F._arcs = (F._arcs || 0) + 1;
  }
}
/* x900 and faster: each PACK bench shows the items at it (waiting plus being
 * packed, the same sum as "At pack" on the plate), drawn above the people */
function drawBenchCounts(ctx, F) {
  var G = F._G, bn = F._benchN, ts = Math.min(1.5, F.textScale || 1), px = LIGHT ? Math.min(fsz(F, 12, 16), 16) : Math.round(13 * ts), k;
  if (!G || !bn) return;
  ctx.save();
  for (k = 0; k < G.cells.length; k++) {
    var c = G.cells[k];
    if (!c) continue;
    var s = fmtInt(bn[k] || 0);
    ctx.font = fnt(px, true);
    var w = ctx.measureText(s).width;
    ctx.fillStyle = pa(0.85);
    ctx.fillRect(c.x + 1, c.y + c.h - px - 3, w + 6, px + 3);
    ptext(ctx, s, c.x + 4, c.y + c.h - px - 2, px, PAL.text);
  }
  ctx.restore();
}
/* counts plate: at x900 and faster the stage shows counts, not single glyphs.
 * Items and boxes are named in the plate. It is drawn last, below any caption
 * or card text already on the stage's top left. */
var PLATE_SAMPLE = ["Picked so far 99,999 items", "In carts 999 items", "At pack 999 items",
  "Staged 9,999 boxes", "On trucks 9,999 boxes", "Left behind 999 boxes"];
/* light theme: the plate's rows for the widest numbers, so the strip it gets is the same size all day */
function plateMetrics(F, availW) {
  var px = fsz(F, 13, 22), rows = 1, cur = 10, i, pw;
  for (i = 0; i < PLATE_SAMPLE.length; i++) {
    pw = px + 6 + mw(PLATE_SAMPLE[i], px) + 16;
    if (cur > 10 && cur + pw > availW) { rows++; cur = 10; }
    cur += pw;
  }
  var rowH = Math.round(px * 1.25) + 4;
  return { px: px, rows: rows, rowH: rowH, head: rows * rowH + 12 };
}
/* light theme: the counts sit in a strip of their own above the floor (the frame reserved it), never on it */
function drawPlateLight(ctx, F, rt) {
  var C = F._items, S = F.S, fr = S.frame;
  if (!C || !fr.head || F.zoom) return;
  var availW = fr.floorRect.w - 16, M = plateMetrics(F, availW), px = M.px;
  var it = function (n) { return fmtInt(n) + " " + unitWord(n, "item", "items"); };
  var bx = function (n) { return fmtInt(n) + " " + unitWord(n, "box", "boxes"); };
  var parts = [[0, "Picked so far " + it(C.picked)], [1, "In carts " + it(C.items[1])],
    [2, "At pack " + it(C.atPack)], [4, "Staged " + bx(C.boxes.staged)],
    [5, "On trucks " + bx(C.boxes.truck)]];
  if (C.boxes.left) parts.push([6, "Left behind " + bx(C.boxes.left)]);
  var rect = F._plateR || { x: 8, y: 4, w: availW, h: fr.head - 8 };
  ctx.save();
  ctx.fillStyle = PAL.cardBg;
  ctx.fillRect(rect.x, rect.y, rect.w, rect.h);
  ctx.strokeStyle = PAL.laneEdge; ctx.lineWidth = 1;
  ctx.strokeRect(rect.x + 0.5, rect.y + 0.5, rect.w - 1, rect.h - 1);
  ctx.font = fnt(px, true, 600);
  ctx.textBaseline = "top";
  var x = rect.x + 8, row = 0, i, pw, rowsUsed = 1;
  for (i = 0; i < parts.length; i++) {
    pw = px + 6 + ctx.measureText(parts[i][1]).width + 16;
    if (x > rect.x + 10 && x + pw > rect.x + rect.w) { rowsUsed++; x = rect.x + 8; }
    x += pw;
  }
  x = rect.x + 8;
  var topPad = Math.max(2, (rect.h - rowsUsed * M.rowH) / 2 + 1);
  for (i = 0; i < parts.length; i++) {
    pw = px + 6 + ctx.measureText(parts[i][1]).width + 16;
    if (x > rect.x + 10 && x + pw > rect.x + rect.w) { row++; x = rect.x + 8; }
    var yy = rect.y + topPad + row * M.rowH;
    drawMark(ctx, parts[i][0], x + px / 2, yy + px * 0.6, px * 0.9);
    ctx.fillStyle = PAL.text;
    ctx.fillText(parts[i][1], x + px + 6, yy + (M.rowH - 4 - px) / 2 - px * 0.04);
    x += pw;
  }
  ctx.restore();
  F._plate = rect;
}
function drawCountsPlate(ctx, F, rt) {
  if (LIGHT) return drawPlateLight(ctx, F, rt);
  var C = F._items, S = F.S, ts = Math.min(1.5, F.textScale || 1), px = Math.round(14 * ts);
  if (!C) return;
  var it = function (n) { return fmtInt(n) + " " + unitWord(n, "item", "items"); };
  var bx = function (n) { return fmtInt(n) + " " + unitWord(n, "box", "boxes"); };
  var parts = [[0, "Picked so far " + it(C.picked)], [1, "In carts " + it(C.items[1])],
    [2, "At pack " + it(C.atPack)], [4, "Staged " + bx(C.boxes.staged)],
    [5, "On trucks " + bx(C.boxes.truck)]];
  if (C.boxes.left) parts.push([6, "Left behind " + bx(C.boxes.left)]);
  ctx.save();
  ctx.font = fnt(px, true);
  var IRc = S.frame.interiorRect, SR = S.frame.sideRect, i;
  var x0 = IRc.x + 12, y0 = IRc.y + 8, ti, tb2;
  var maxW = (SR && SR.w > 0 && SR.x > IRc.x + 200 ? Math.min(SR.x, IRc.x + IRc.w) : IRc.x + IRc.w) - 8 - x0;
  var pw = [], rows = [[]], rw = [10], w = 10;
  for (i = 0; i < parts.length; i++) {
    pw[i] = px + 6 + ctx.measureText(parts[i][1]).width + 16;
    var cur = rows.length - 1;
    if (rows[cur].length && rw[cur] + pw[i] > maxW) { rows.push([]); rw.push(10); cur++; }
    rows[cur].push(i); rw[cur] += pw[i];
    if (rw[cur] > w) w = rw[cur];
  }
  var rowH = px * 1.2 + 4, plateH = rows.length * rowH + 4;
  for (var pass = 0; pass < 3; pass++) {
    for (ti = 0; ti < F.texts.length; ti++) {
      tb2 = F.texts[ti];
      if (!tb2.avoid && tb2.tier !== "caption" && tb2.tier !== "card" && tb2.tier !== "evidence" && tb2.tier !== "aisle") continue;
      if (tb2.y > IRc.y + 120 || tb2.x > x0 + w || tb2.x + tb2.w < x0) continue;
      if (tb2.y + tb2.h + 3 > y0 - 3 && tb2.y - 3 < y0 + plateH + 5) y0 = tb2.y + tb2.h + 9;
    }
  }
  ctx.fillStyle = pa(0.85);
  ctx.fillRect(x0 - 4, y0 - 3, w, plateH + 4);
  for (var ri = 0; ri < rows.length; ri++) {
    var x = x0 + 4, yy = y0 + ri * rowH;
    for (var q = 0; q < rows[ri].length; q++) {
      i = rows[ri][q];
      drawMark(ctx, parts[i][0], x + px / 2, yy + px * 0.55, px * 0.9);
      ptext(ctx, parts[i][1], x + px + 6, yy, px, PAL.text);
      x += pw[i];
    }
  }
  ctx.restore();
}
/* the same marks as small images, for a legend made of plain HTML */
OpsStory.markDataURL = function (st, px, col) {
  var c = document.createElement("canvas"), d = 2;
  c.width = c.height = px * d;
  var cx = c.getContext("2d");
  cx.scale(d, d);
  drawMark(cx, st, px / 2, px / 2, px * 0.86, col);
  return c.toDataURL("image/png");
};
/* the legend as plain HTML under a stage: the same marks, in plain words, with a live count */
var LEGEND_UNITS = ["items", "items", "items", "items", "boxes", "boxes", "boxes"];
OpsStory.buildLegend = function (doc) {
  var el = doc.createElement("div");
  el.className = "story-legend";
  el.setAttribute("role", "list");
  el.setAttribute("aria-label", "Where items are");
  ITEM_LABELS.forEach(function (lb, i) {
    var span = doc.createElement("span");
    span.className = "story-lg";
    span.setAttribute("role", "listitem");
    var img = doc.createElement("img");
    img.width = 16; img.height = 16; img.alt = "";
    try { img.src = OpsStory.markDataURL(i, 16); } catch (e) { /* no canvas */ }
    var l = doc.createElement("span");
    l.textContent = lb;
    var n = doc.createElement("b");
    n.className = "story-lgn";
    n.setAttribute("data-unit", LEGEND_UNITS[i]);
    var u = doc.createElement("span");
    u.className = "story-lgu";
    u.textContent = LEGEND_UNITS[i];
    span.appendChild(img); span.appendChild(l); span.appendChild(n); span.appendChild(u);
    el.appendChild(span);
  });
  return el;
};
function legendValues(C) {
  return [C.items[0], C.items[1], C.items[2], C.items[3], C.boxes.staged, C.boxes.truck, C.boxes.left];
}
OpsStory.legendValues = legendValues;
function updateLegendEl(ctl, C) {
  if (!ctl._legendEl || !C) return;
  var ns = ctl._legendEl.querySelectorAll(".story-lgn"), us = ctl._legendEl.querySelectorAll(".story-lgu"), v = legendValues(C);
  for (var i = 0; i < ns.length && i < v.length; i++) {
    var tx = fmtInt(v[i]);
    if (ns[i].textContent !== tx) ns[i].textContent = tx;
    var un = LEGEND_UNITS[i] === "boxes" ? unitWord(v[i], "box", "boxes") : unitWord(v[i], "item", "items");
    if (us[i] && us[i].textContent !== un) us[i].textContent = un;
  }
}
function leftBehind(rt, ti, t) {
  var lf = rt.raw.olife || [];
  var n = 0;
  for (var i = 0; i < lf.length; i++) {
    if (lf[i][5] === ti) continue;
    if (lf[i][4] >= 0 && lf[i][4] <= t && lf[i][5] < 0) n++;
  }
  return n;
}
/* ---- People, carts, trails ---- */
function drawPeople(ctx, F, rt, t, focusWi, fast) {
  var S = F.S;
  var poses = [];
  var i;
  for (i = 0; i < rt.workers.length; i++) poses.push(poseOf(rt, i, t));
  /* off a tour (at a bench, on break, idle) a figure glides to its next spot over about
   * 150 ms of real time instead of jumping from one bench to the next in a frame; on a
   * tour it is always exactly at its payload position */
  var sm = F.ctl._smooth || (F.ctl._smooth = {});
  for (i = 0; i < poses.length; i++) {
    var qs = poses[i], st0 = sm[i];
    if (qs.onTour) { sm[i] = { x: qs.x, y: qs.y, ts: F.nowMs, t: t }; continue; }
    var expS = st0 ? (F.nowMs - st0.ts) / 1000 * realSpeed(F) / 60 : 0;
    var snapS = F.still || !st0 || F.nowMs - st0.ts > 500 || t < st0.t - 1e-9 || (t - st0.t) > expS * 3 + 0.5;
    if (snapS) { sm[i] = { x: qs.x, y: qs.y, ts: F.nowMs, t: t }; continue; }
    var kS = 1 - Math.exp(-(F.nowMs - st0.ts) / 1000 / 0.15);
    st0.x += (qs.x - st0.x) * kS; st0.y += (qs.y - st0.y) * kS;
    st0.ts = F.nowMs; st0.t = t;
    qs.x = st0.x; qs.y = st0.y;
  }
  /* declutter walkers within 10px: push at most 4x6px perpendicular */
  var pts = poses.map(function (q) { return S.toScreen(q.x, q.y); });
  var off = poses.map(function () { return [0, 0]; });
  /* Group coincident walkers (within 10px) and spread on a circle. */
  var grp = [];
  for (i = 0; i < pts.length; i++) grp.push(-1);
  var ngrp = 0;
  for (i = 0; i < pts.length; i++) {
    if (grp[i] >= 0) continue;
    grp[i] = ngrp;
    for (var j = i + 1; j < pts.length; j++) {
      if (grp[j] >= 0) continue;
      var dx = pts[j][0] - pts[i][0], dy = pts[j][1] - pts[i][1];
      if (Math.sqrt(dx * dx + dy * dy) < 10) grp[j] = ngrp;
    }
    ngrp++;
  }
  for (var g = 0; g < ngrp; g++) {
    var members = [];
    for (i = 0; i < pts.length; i++) if (grp[i] === g) members.push(i);
    if (members.length < 2) continue;
    var r = 20;
    for (var m = 0; m < members.length; m++) {
      var ang = (2 * Math.PI * m) / members.length + g * 0.7;
      off[members[m]][0] = Math.cos(ang) * r;
      off[members[m]][1] = Math.sin(ang) * r;
    }
  }
  /* Pairwise nudge for near (not coincident) walkers. */
  for (i = 0; i < pts.length; i++) {
    for (var j2 = i + 1; j2 < pts.length; j2++) {
      if (grp[i] === grp[j2]) continue;
      var dx2 = pts[j2][0] - pts[i][0], dy2 = pts[j2][1] - pts[i][1];
      var d2 = Math.sqrt(dx2 * dx2 + dy2 * dy2);
      if (d2 < 10 && d2 > 1e-6) {
        var nx2 = -dy2 / d2, ny2 = dx2 / d2;
        off[i][0] -= nx2 * 12; off[i][1] -= ny2 * 12;
        off[j2][0] += nx2 * 12; off[j2][1] += ny2 * 12;
      }
    }
  }
  F.poses = poses;
  F._people = [];
  F._tagRects = null;
  var baseH = Math.max(26, Math.min(40, 1.1 * S.k));
  /* Box-level repulsion: at most 4 pushes of 6px per box. */
  var cen = pts.map(function (p, k) { return [p[0] + off[k][0], p[1] + off[k][1]]; });
  for (var it = 0; it < 4; it++) {
    var moved = false;
    for (var a = 0; a < cen.length; a++) {
      var hA = baseH * (a === focusWi ? 1.2 : 1);
      for (var b = a + 1; b < cen.length; b++) {
        var hB = baseH * (b === focusWi ? 1.2 : 1);
        var hPx2 = Math.max(hA, hB);
        var ix = Math.min(cen[a][0] + 8, cen[b][0] + 8) - Math.max(cen[a][0] - 8, cen[b][0] - 8);
        var iy = Math.min(cen[a][1], cen[b][1] + hPx2) - Math.max(cen[a][1] - hPx2, cen[b][1] - hPx2);
        /* boxes: x-8..x+8, y-hPx..y */
        if (ix > 0 && iy > 0) {
          var area = Math.min(16 * hPx2, 16 * hPx2);
          if ((ix * iy) / area > 0.10) {
            var dx = cen[b][0] - cen[a][0], dy = cen[b][1] - cen[a][1];
            var dd = Math.sqrt(dx * dx + dy * dy);
            var nx, ny;
            if (dd > 1e-6) { nx = dx / dd; ny = dy / dd; }
            else { nx = Math.cos(a * 2.4 + b); ny = Math.sin(a * 2.4 + b); }
            cen[a][0] -= nx * 6; cen[a][1] -= ny * 6;
            cen[b][0] += nx * 6; cen[b][1] += ny * 6;
            moved = true;
          }
        }
      }
    }
    if (!moved) break;
  }
  var nPickers = 0;
  for (i = 0; i < rt.workers.length; i++) if (isPicker(rt, i)) nPickers++;
  for (i = 0; i < rt.workers.length; i++) {
    var q = poses[i];
    var isF = (i === focusWi);
    var parked = (q.packing || q.onBreak || q.idle);
    var drawn = true, style = isF ? (F.way === "new" ? "strong" : "yours") : "dim";
    var kind = "full";
    if (fast) {
      if (isF) { drawn = true; kind = "dot"; }
      else if (parked) { drawn = true; kind = "full"; }
      else { drawn = false; kind = "hidden"; }
    }
    var sp = [cen[i][0], cen[i][1]];
    var h = baseH * (isF ? 1.2 : 1);
    var box = { x: sp[0] - 8, y: sp[1] - h, w: 16, h: h };
    var state = q.packing ? "pack" : q.onBreak ? "break" : !q.onTour ? "idle" :
      q.moving ? "walk" : "wait";
    if (isF) state = focusState(F, rt, i, t, q);
    F._people.push({ wi: i, name: rt.workers[i].name, role: rt.workers[i].role,
      state: state, drawn: drawn, style: style, box: box, kind: kind, x: sp[0], y: sp[1] });
    if (!drawn) continue;
    if (fast && isF) {
      ctx.save();
      ctx.fillStyle = F.way === "new" ? PAL.strong : PAL.yours;
      ctx.beginPath(); ctx.arc(sp[0], sp[1], 6, 0, 7); ctx.fill();
      ctx.restore();
      F._dimTag = false;
      F._forceFill = isF ? (F.way === "new" ? PAL.strong : PAL.yours) : undefined;
      tagText(F, ctx, rt.workers[i].name, sp[0] + 10, sp[1] - 20, true);
      F._forceFill = undefined;
      continue;
    }
    drawFigure(ctx, sp[0], sp[1], h, isF ? (F.way === "new" ? PAL.strong : PAL.yours) : PAL.dim,
      figOpts(F, rt, t, i, q, pts[i], sp));
    if (q.idle) drawGlyph(ctx, "idle", sp[0] + 10, sp[1] - 6, 10, PAL.textDim);
    if (q.onBreak) drawGlyph(ctx, "break", sp[0] + 10, sp[1] - 6, 10, PAL.textDim);
    if (q.packing) drawGlyph(ctx, "pack", sp[0] + 10, sp[1] - 6, 10, PAL.textDim);
    if (isF) {
      F._dimTag = false;
      F._forceFill = F.way === "new" ? PAL.strong : PAL.yours;
      tagText(F, ctx, rt.workers[i].name, sp[0] + 10, sp[1] - h - 16, true);
      F._forceFill = undefined;
      var st2 = focusState(F, rt, i, t, q);
      drawGlyph(ctx, STATE_GLYPH[st2] || "walk", sp[0] - 14, sp[1] - h - 6, 18,
        F.way === "new" ? PAL.strong : PAL.yours);
      F._focusState = st2;
    }
  }
}
/* Reach into the rack: arm out, hold, arm back, all inside the dwell. */
function reachAmt(rec, t) {
  var L = Math.max(1e-6, rec.t - rec.d0);
  var up = easeIO((t - rec.d0) / (0.3 * L));
  var down = 1 - easeIO((t - (rec.t - 0.15 * L)) / (0.15 * L));
  return Math.max(0, Math.min(up, down));
}
function activeLine(tour, t) {
  var ls = tour && tour.itemLines;
  if (!ls) return null;
  for (var i = 0; i < ls.length; i++) {
    if (t >= ls[i].d0 - 1e-9 && t <= ls[i].t + 1e-9) return ls[i];
  }
  return null;
}
function figOpts(F, rt, t, i, q, raw, sp) {
  var all = F.ctl._fig || (F.ctl._fig = {});
  var fs = all[i] || (all[i] = {});
  var rec = (q.onTour && q.tour) ? activeLine(q.tour, t) : null;
  var side = 1, reach = 0, hx = 0, hy = 0, tgt, fc0 = null;
  if (rec) {
    side = slotSide(rt.raw.layout || {}, rec.slot) === "L" ? -1 : 1;
    reach = reachAmt(rec, t);
    var fc = slotScreen(rt, F.S, rec.slot);
    fc0 = fc;
    hx = sp[0] + (fc[0] - raw[0]); hy = sp[1] + (fc[1] - raw[1]);
    tgt = side < 0 ? Math.PI : 0;
  } else if (q.moving) tgt = q.dirS || 0;
  else if (q.packing) tgt = -Math.PI / 2;
  else tgt = fs.h !== undefined ? fs.h : (q.dirS || 0);
  /* headings and the walking pose turn over about 150 ms of real time */
  var now = F.nowMs, exp = fs.ts === undefined ? 0 : (now - fs.ts) / 1000 * realSpeed(F) / 60;
  var snap = F.still || fs.ts === undefined || now - fs.ts > 500 || t < fs.t - 1e-9 ||
    (t - fs.t) > exp * 3 + 0.5;
  if (snap) { fs.h = tgt; fs.mv = q.moving ? 1 : 0; }
  else {
    var kf = 1 - Math.exp(-(now - fs.ts) / 1000 / 0.05);
    var dl = tgt - fs.h;
    dl = Math.atan2(Math.sin(dl), Math.cos(dl));
    fs.h += dl * kf;
    fs.mv += ((q.moving ? 1 : 0) - fs.mv) * kf;
  }
  fs.ts = now; fs.t = t;
  if (rec && reach > 0.05 && F._fly) F._fly.push({ k: "ring", x0: fc0[0], y0: fc0[1], a: reach });
  /* legs follow the distance walked; at high speeds a stride is longer so the
   * swing never runs faster than the eye can follow */
  var stride = 1.3 * Math.max(1, (F.still ? F.speed : realSpeed(F)) / 3.5);
  return { heading: fs.h, phase: 2 * Math.PI * (q.dist || 0) / stride, mv: fs.mv,
    reach: reach, side: side, hx: hx, hy: hy, push: !!q.onTour,
    pack: q.packing ? (F.still ? 0.5 : now / 1000) : null };
}
function drawFigure(ctx, x, yb, h, colour, o) {
  var w = h * 0.42, yT = yb - h, sw = Math.sin(o.phase) * o.mv;
  var bob = Math.abs(Math.cos(o.phase)) * o.mv * h * 0.025;
  var ch = Math.cos(o.heading), hipY = yT + h * 0.62 - bob, shY = yT + h * 0.35 - bob;
  var lean = ch * h * 0.05, i;
  ctx.save();
  ctx.strokeStyle = colour;
  ctx.fillStyle = colour;
  ctx.lineWidth = Math.max(1.5, h / 12);
  ctx.lineCap = "round";
  var hx = x + ch * h * 0.03;
  ctx.beginPath(); ctx.arc(hx, yT + h * 0.12 - bob, h * 0.13, 0, 7); ctx.fill();
  if (Math.abs(ch) > 0.35) {
    ctx.fillStyle = PAL.ink;
    ctx.beginPath(); ctx.arc(hx + (ch > 0 ? 1 : -1) * h * 0.075, yT + h * 0.11 - bob, h * 0.035, 0, 7); ctx.fill();
    ctx.fillStyle = colour;
  }
  ctx.beginPath(); ctx.moveTo(x + lean, yT + h * 0.25 - bob); ctx.lineTo(x, hipY); ctx.stroke();
  var fl = x - w * 0.25 + sw * w * 0.45, fr = x + w * 0.25 - sw * w * 0.45;
  var lyl = yb - Math.max(0, sw) * h * 0.06, lyr = yb - Math.max(0, -sw) * h * 0.06;
  ctx.beginPath(); ctx.moveTo(x, hipY); ctx.lineTo(fl, lyl);
  ctx.moveTo(x, hipY); ctx.lineTo(fr, lyr); ctx.stroke();
  var shX = x + lean;
  var lh = [x - w * 0.5 - sw * w * 0.25, yT + h * 0.58 - bob];
  var rh = [x + w * 0.5 + sw * w * 0.25, yT + h * 0.58 - bob];
  if (o.push) rh = [x + 9, yb - 9];
  if (o.pack !== null && o.pack !== undefined) {
    var wob = Math.sin(o.pack * 9) * 2;
    lh = [x - w * 0.3 + wob, yT + h * 0.5]; rh = [x + w * 0.3 - wob, yT + h * 0.5];
  }
  if (o.reach > 0.001) {
    var tx = o.hx - shX, ty = o.hy - shY, len = Math.sqrt(tx * tx + ty * ty), lim = h * 0.62;
    if (len > lim) { tx *= lim / len; ty *= lim / len; }
    var hand = o.side < 0 ? lh : rh;
    var nx = hand[0] + (shX + tx - hand[0]) * o.reach, ny = hand[1] + (shY + ty - hand[1]) * o.reach;
    if (o.side < 0) lh = [nx, ny]; else rh = [nx, ny];
  }
  ctx.beginPath(); ctx.moveTo(shX, shY); ctx.lineTo(lh[0], lh[1]);
  ctx.moveTo(shX, shY); ctx.lineTo(rh[0], rh[1]); ctx.stroke();
  ctx.restore();
}
function cartStatus(rt, wi, t) {
  var tours = rt.tours.filter(function (tr) { return tr.wi === wi; });
  var cur = null;
  for (var i = 0; i < tours.length; i++) {
    if (t >= tours[i].start && t <= tours[i].end) cur = tours[i];
  }
  var scope = cur || tours.filter(function (tr) { return tr.end <= t; }).pop() || tours[0];
  if (!scope) return { k: 0, done: 0, total: 0, text: "", tour: null, lines: [] };
  var k = scope.rows.length;
  var doneRows = {};
  for (var j = 0; j < scope.lines.length; j++) {
    if (scope.lines[j].t <= t) doneRows[scope.lines[j].tote] = true;
  }
  var done = Object.keys(doneRows).length;
  var nLines = scope.lines.length;
  var doneLines = scope.lines.filter(function (L) { return L.t <= t; }).length;
  var text2 = k >= 2 ? done + "/" + k + " orders" : doneLines + "/" + nLines + (nLines === 1 ? " item" : " items");
  return { k: k, done: k >= 2 ? done : doneLines, total: k >= 2 ? k : nLines,
    text: text2, tour: scope, lines: scope.lines, cur: cur };
}
function drawCarts(ctx, F, rt, t, focusWi, speed) {
  var S = F.S, tier = F.tier, full = tier === "full";
  F._carts = [];
  F._arcs = 0;
  F._fly = F._fly || [];
  var nPickers = 0, i;
  for (i = 0; i < rt.workers.length; i++) if (isPicker(rt, i)) nPickers++;
  var showAll = nPickers <= 4;
  /* the followed worker's cart first, so its labels get their place before the others' */
  var cartOrder = [];
  if (focusWi >= 0 && focusWi < rt.workers.length) cartOrder.push(focusWi);
  for (i = 0; i < rt.workers.length; i++) if (i !== focusWi) cartOrder.push(i);
  for (var oi = 0; oi < cartOrder.length; oi++) {
    i = cartOrder[oi];
    if (!isPicker(rt, i)) continue;
    var isF = (i === focusWi);
    var cs = cartStatus(rt, i, t);
    var labelled = showAll || isF;
    F._carts.push({ wi: i, k: cs.k, done: cs.done, total: cs.total, text: cs.text, shown: labelled });
    if (tier === "counts" || !cs.tour) continue;
    var q = poseOf(rt, i, t);
    if (!q.onTour) continue;
    var pe = F._people && F._people[i];
    var sp = pe ? [pe.x, pe.y] : S.toScreen(q.x, q.y);
    var k = Math.max(1, Math.min(12, cs.k || 1));
    var cols = Math.ceil(k / 2), rowsN = k <= 1 ? 1 : 2;
    var tw = 14, th = 12;
    var bx = sp[0] + 12, by = sp[1] - 14;
    var baseHc = Math.max(26, Math.min(40, 1.1 * S.k)) * (isF ? 1.2 : 1);
    if (labelled && cs.text) tagText(F, ctx, cs.text, sp[0] + 10, sp[1] - baseHc - 34, isF);
    if (!isF && labelled) tagText(F, ctx, rt.workers[i].name, sp[0] + 10, sp[1] - baseHc - 16, false);
    ctx.save();
    /* the cart: frame, handle, wheels, then one tote per order */
    var fx0 = bx - 3, fy0 = by - (rowsN - 1) * (th + 3) - 3, fw = cols * (tw + 3) + 3, fh = rowsN * (th + 3) + 3;
    ctx.fillStyle = PAL.cartFrame;
    ctx.fillRect(fx0, fy0, fw, fh);
    ctx.strokeStyle = PAL.cartEdge; ctx.lineWidth = 1;
    ctx.strokeRect(fx0 + 0.5, fy0 + 0.5, fw - 1, fh - 1);
    ctx.beginPath(); ctx.moveTo(fx0, fy0 + fh - 4); ctx.lineTo(fx0 - 4, fy0 + fh - 6); ctx.stroke();
    ctx.fillStyle = PAL.ink;
    ctx.beginPath(); ctx.arc(fx0 + 4, fy0 + fh + 1, 2, 0, 7); ctx.arc(fx0 + fw - 4, fy0 + fh + 1, 2, 0, 7); ctx.fill();
    var tl = cs.tour.itemLines || [];
    for (var r = 0; r < k; r++) {
      var cx = bx + (r % cols) * (tw + 3), cy = by - Math.floor(r / cols) * (th + 3);
      ctx.fillStyle = PAL.deep;
      ctx.fillRect(cx, cy, tw, th);
      ctx.strokeStyle = PAL.textDim;
      ctx.strokeRect(cx + 0.5, cy + 0.5, tw - 1, th - 1);
      var inTote = 0, j;
      for (j = 0; j < tl.length; j++) if (tl[j].tote === r && tl[j].t <= t) inTote++;
      /* a tote draws up to six chips; one that holds more draws a top row of three and its count */
      var drawMax = inTote > 6 ? 3 : 6;
      for (j = 0; j < tl.length; j++) {
        var rec = tl[j];
        if (rec.tote !== r) continue;
        var idx = rec.chip, hx = cx + 1.5 + (idx % 3) * 4.2, hy = cy + 1.5 + Math.floor(idx / 3) * 5;
        var halo = rec.row === F.followRow, col = famColour(rt, rec.item);
        if (rec.t <= t) {
          if (idx < drawMax) drawChip(ctx, hx, hy, col, halo);
        } else if (full && idx < 6) {
          var fs = rec.d0 + 0.4 * (rec.t - rec.d0);
          if (t >= fs) {
            var sxy = slotScreen(rt, S, rec.slot);
            F._fly.push({ k: "chip", x0: sxy[0], y0: sxy[1], x1: hx, y1: hy, u: easeIO((t - fs) / Math.max(1e-6, rec.t - fs)),
              col: col, halo: halo, arc: 14 });
          }
        }
      }
      if (inTote > 6) toteCount(ctx, cx, cy, tw, th, inTote);
    }
    ctx.restore();
  }
}
/* more than a tote can draw: the item count, written on the tote after its chips (never under them) */
function toteCount(ctx, cx, cy, tw, th, n) {
  ctx.fillStyle = pa(0.92);
  ctx.fillRect(cx + 1, cy + 5, tw - 2, th - 6);
  ptext(ctx, String(n), cx + tw / 2, cy + 5.5, n > 99 ? 6 : 8, PAL.toteNum, "center");
}
function slotScreen(rt, S, slotI) {
  try {
    var layout = (rt.raw && rt.raw.layout) || {};
    var sl = (layout.slots || [])[slotI];
    if (sl) {
      var axl = (layout.aisle_x || [])[sl[1]];
      var ax = (axl !== undefined) ? axl : sl[3];
      var fx = ax + (slotSide(layout, slotI) === "L" ? -1 : 1) * aisleWidthM(layout) / 2;
      return S.toScreen(fx, sl[4]);
    }
  } catch (e) {}
  var xy = rt.slotXY[slotI] || [0, 0];
  return S.toScreen(xy[0], xy[1]);
}
/* ---- Trails (offscreen, never fades) ---- */
function ensureTrail(ctl, F) {
  if (!ctl._trail) {
    ctl._trail = document.createElement("canvas");
    ctl._trailBuiltFor = null;
    ctl._trailFrom = null;
  }
  var W = ctl._canvas.width, H = ctl._canvas.height;
  if (ctl._trail.width !== W || ctl._trail.height !== H) {
    ctl._trail.width = W; ctl._trail.height = H;
    ctl._trailBuiltFor = null;
  }
  if (ctl._allPeople) ctl._trailBuiltFor = null;
  var key = F.way + "|" + F.S.k + "|" + (F.trailFrom || 0) + "|" + THEME;
  if (ctl._trailBuiltFor === key && F.t >= (ctl._trailT || 0)) {
    /* incremental: draw segment from last t to now */
    drawTrailSeg(ctl, F, ctl._trailT || 0, F.t);
    ctl._trailT = F.t;
    return;
  }
  /* rebuild */
  var c = ctl._trail.getContext("2d");
  c.clearRect(0, 0, ctl._trail.width, ctl._trail.height);
  c.save();
  c.scale(ctl._dpr || 1, ctl._dpr || 1);
  drawTrailSeg(ctl, F, F.trailFrom || 0, F.t, true);
  c.restore();
  ctl._trailBuiltFor = key;
  ctl._trailT = F.t;
}
function drawTrailSeg(ctl, F, t0, t1, rebuild) {
  var c = ctl._trail.getContext("2d");
  var dpr = ctl._dpr || 1;
  c.save();
  if (!rebuild) c.scale(dpr, dpr);
  var rt = F.P;
  var nPickers = 0;
  for (var i = 0; i < rt.workers.length; i++) if (isPicker(rt, i)) nPickers++;
  var S = F.S;
  /* A5: lateral spread across the aisle floor. */
  var awM = aisleWidthM(rt.raw.layout || {});
  var aislePx = awM * S.k;
  function strokePath(wi, focus) {
    var tours = rt.tours.filter(function (tr) { return tr.wi === wi; });
    if (!tours.length) return;
    c.strokeStyle = focus ? (F.way === "new" ? PAL.strong : PAL.yours) : PAL.dim;
    c.globalAlpha = focus ? PAL.trailA : PAL.trailB;
    c.lineWidth = focus ? 2 : 1.2;
    tours.forEach(function (tr, ti) {
      if (F.trailFrom && focus && (tr.end < F.trailFrom - 1e-9 || tr.start > t1 + 1e-9)) return;
      if (F.trailFrom && !focus) { if (tr.end < F.trailFrom - 1e-9) return; }
      else if (!F.trailFrom && false) return;
      if (!focus && nPickers > 6) return;
      var pts = [];
      for (var k = 0; k < tr.path.length; k++) {
        var pt = tr.path[k];
        if (pt[0] < (F.trailFrom && focus ? F.trailFrom : 0) - 1e-9) continue;
        if (pt[0] > t1 + 1e-9) break;
        if (pt[0] < t0 - 1e-9 && !rebuild) continue;
        var sp = S.toScreen(pt[1], pt[2]);
        var trip = (tr.i !== undefined ? tr.i : ti);
        sp[0] += (((trip % 9) - 4) / 4) * 0.35 * aislePx;
        pts.push(sp);
      }
      if (pts.length < 2) return;
      c.beginPath();
      c.moveTo(pts[0][0], pts[0][1]);
      for (var k2 = 1; k2 < pts.length; k2++) c.lineTo(pts[k2][0], pts[k2][1]);
      c.stroke();
    });
    c.globalAlpha = 1;
  }
  if (rebuild) {
    for (var w = 0; w < rt.workers.length; w++) {
      if (w === F.focus) continue;
      strokePath(w, false);
    }
    strokePath(F.focus, true);
  } else {
    strokePath(F.focus, true);
  }
  c.restore();
  F._trailSegs = (F._trailSegs || 0) + 1;
}
OpsStory.ZOOM_VIEW_H = 800;
/* Where the followed order is right now, in stage pixels, and how far to zoom there. */
function orderSpot(F, rt, row, t) {
  var box = rt.boxByRow ? rt.boxByRow[row] : null;
  if (!box) return null;
  var S = F.S, G = apronGeom(F, rt), ls = box.lines, n = ls.length, k = 0, i, p;
  for (i = 0; i < n; i++) if (ls[i].t <= t) k = i + 1;
  if (t < box.tEnd) {
    var li = k < n ? ls[k] : ls[n - 1];
    if (t >= li.tEnd) {
      var c0 = G.cells[box.si] || G.cells[0];
      return c0 ? { x: c0.cx, y: c0.y + 17, z: 4 } : null;
    }
    if (k === 0) { p = slotScreen(rt, S, li.slot); return { x: p[0], y: p[1], z: 3.4 }; }
    var q = poseOf(rt, li.wi, t);
    if (!q.onTour) { p = slotScreen(rt, S, li.slot); return { x: p[0], y: p[1], z: 3.4 }; }
    p = S.toScreen(q.x, q.y);
    /* the picker, and the item it is reaching for when that is near, are kept in frame together */
    var tp = slotScreen(rt, S, li.slot), pts = [p];
    if (Math.abs(tp[0] - p[0]) < 200 && Math.abs(tp[1] - p[1]) < 140) pts.push(tp);
    return { x: p[0], y: p[1], z: 3.4, pts: pts };
  }
  if (t < box.tStage) {
    var c1 = G.cells[box.si] || G.cells[0];
    if (!c1) return null;
    if (t < box.tPack1 || !isFinite(box.tStage)) return { x: c1.cx + 20, y: c1.y + 25, z: 4 };
    /* boxed and sliding to the dock: the view travels with the box, from the bench to its lane */
    var dst = box.left ? G.pile : (G.lanes[box.truck] || null);
    if (!dst) return { x: c1.cx + 20, y: c1.y + 25, z: 4 };
    var uu = easeIO((t - box.tPack1) / Math.max(1e-6, box.tStage - box.tPack1));
    return { x: c1.cx + 20 + (dst.x + dst.w / 2 - c1.cx - 20) * uu, y: c1.y + 25 + (dst.y + 12 - c1.y - 25) * uu,
      z: 4 - 0.8 * Math.sin(Math.PI * uu) };
  }
  if (box.left) return G.pile ? { x: G.pile.x + G.pile.w / 2, y: G.pile.y + 12, z: 4 } : null;
  var ln = G.lanes[box.truck];
  if (!ln) return null;
  if (t >= box.tTruck) { var tb = G.trucks[box.truck]; return { x: tb.cx, y: tb.y + 30, z: 3.4 }; }
  return { x: ln.x + ln.w / 2, y: ln.y + 12, z: 4 };
}
function zoomWindow(ctl, F, rt, t) {
  var Z = ctl._zoom;
  if (!Z || !Z.mode) return null;
  var fr = F.S.frame, LW = 1280, fh = fr.floorRect.h, z, cx, cy, G, i, bb = null;
  if (Z.mode === "dock") {
    G = apronGeom(F, rt);
    var x0 = 1e9, x1 = -1e9;
    for (i = 0; i < G.lanes.length; i++) { x0 = Math.min(x0, G.lanes[i].x); x1 = Math.max(x1, G.lanes[i].x + G.lanes[i].w); }
    if (G.pile) { x0 = Math.min(x0, G.pile.x); x1 = Math.max(x1, G.pile.x + G.pile.w); }
    if (!(x1 > x0)) { x0 = 0; x1 = 640; }
    /* every truck lane and the pile whole, whatever the floor's width: zoom out as far as the whole canvas width */
    z = Math.max(1, Math.min(4, LW / (x1 - x0 + 60)));
    cx = (x0 + x1) / 2; cy = G.A.y + 74;
  } else {
    var fr0 = F.followRow;
    if (fr0 === null || fr0 === undefined) fr0 = OpsStory.defaultFollowRow(rt);
    var sp = fr0 === null ? null : orderSpot(F, rt, fr0, t);
    if (!sp) return null;
    z = sp.z; cx = sp.x; cy = sp.y;
    if (sp.pts) {
      /* the box that must stay on screen: the picker, its cart (beside it), the ring on the item and the
       * name and count tags (above and to the right); zoom out when they do not fit at the usual zoom */
      var bx0 = 1e9, bx1 = -1e9, by0 = 1e9, by1 = -1e9, pi;
      for (pi = 0; pi < sp.pts.length; pi++) {
        bx0 = Math.min(bx0, sp.pts[pi][0]); bx1 = Math.max(bx1, sp.pts[pi][0]);
        by0 = Math.min(by0, sp.pts[pi][1]); by1 = Math.max(by1, sp.pts[pi][1]);
      }
      bb = { x0: bx0 - 30, x1: bx1 + 80, y0: by0 - 50, y1: by1 + 30 };
      z = Math.max(1, Math.min(z, LW / (bb.x1 - bb.x0), Math.min(fr.LH, OpsStory.ZOOM_VIEW_H) / (bb.y1 - bb.y0)));
      cx = (bb.x0 + bb.x1) / 2; cy = (bb.y0 + bb.y1) / 2;
    }
  }
  /* the camera glides to its target; it jumps when the clock was moved by hand */
  var cam = ctl._cam, now = F.nowMs;
  var expT = cam ? (now - cam.ts) / 1000 * realSpeed(F) / 60 : 0;
  var snap = F.still || !cam || cam.mode !== Z.mode || now - cam.ts > 500 || t < cam.t - 1e-9 || (t - cam.t) > expT * 3 + 0.5;
  if (snap) cam = ctl._cam = { x: cx, y: cy, z: z, ts: now, t: t, mode: Z.mode };
  else {
    var kf = 1 - Math.exp(-(now - cam.ts) / 1000 / 0.35);
    cam.x += (cx - cam.x) * kf; cam.y += (cy - cam.y) * kf; cam.z += (z - cam.z) * kf;
    cam.ts = now; cam.t = t;
  }
  /* the zoomed view is a landscape window at the top of the canvas (ZOOM_VIEW_H rows); the page
   * crops the canvas to it, so the magnified area is always the one on screen */
  var viewH = Math.min(fr.LH, OpsStory.ZOOM_VIEW_H);
  var zz = Math.max(1, cam.z), ww = LW / zz, wh = viewH / zz;
  if (bb) {
    /* the camera glides, but never so far behind that the followed picker leaves the window */
    var hx = ww / 2, hy = wh / 2;
    cam.x = (bb.x1 - bb.x0 <= ww) ? Math.max(bb.x1 - hx, Math.min(bb.x0 + hx, cam.x)) : (bb.x0 + bb.x1) / 2;
    cam.y = (bb.y1 - bb.y0 <= wh) ? Math.max(bb.y1 - hy, Math.min(bb.y0 + hy, cam.y)) : (bb.y0 + bb.y1) / 2;
  }
  var wx0 = Math.max(0, Math.min(LW - ww, cam.x - ww / 2));
  var wy0 = Math.max(0, Math.min(fh - wh, cam.y - wh / 2));
  return { z: zz, x0: wx0, y0: wy0, ww: ww, wh: wh, viewH: viewH, mode: Z.mode, bb: bb };
}
function focusTourAt(F, t) {
  var rt = F.P;
  for (var i = 0; i < rt.tours.length; i++) {
    var tr = rt.tours[i];
    if (tr.wi === F.focus && t >= tr.start && t <= tr.end) return tr;
  }
  return null;
}
/* ---- Side column, badge, caption ---- */
/* AUD3: the counters read the exact time at every speed. The clock text, the counters and the
 * control bars' clocks (which floor the same time to the minute) must show one time while playing,
 * and the end-of-day figures must not depend on the speed, so nothing is rounded down to a step. */
function quantize(t, speed, still) {
  void speed; void still;
  return t;
}
/* the quantised time of a stage: at the end of the day it is the exact end, so a paused stage at the
 * end shows the end-of-day state under the end-of-day clock at every speed */
function quantizeRT(rt, t, speed, still) {
  var e = rt ? ((rt.dayEnd !== undefined && rt.dayEnd !== null) ? rt.dayEnd : rt.endMin) : null;
  if (e !== null && e !== undefined && t >= e - 1e-9) return t;
  return quantize(t, speed, still);
}
function sideCounters(rt, t, speed, still) {
  var tq = quantizeRT(rt, t, speed, still);
  var km = 0, trips = 0, i, j;
  for (i = 0; i < rt.tours.length; i++) {
    var tr = rt.tours[i];
    if (tr.end <= tq + 1e-9) {
      trips++;
      for (j = 1; j < tr.path.length; j++) {
        var dx = tr.path[j][1] - tr.path[j - 1][1];
        var dy = tr.path[j][2] - tr.path[j - 1][2];
        km += Math.sqrt(dx * dx + dy * dy) / 1000;
      }
    } else if (tr.start <= tq) {
      trips++;
      for (j = 1; j < tr.path.length; j++) {
        if (tr.path[j][0] > tq) break;
        var dx2 = tr.path[j][1] - tr.path[j - 1][1];
        var dy2 = tr.path[j][2] - tr.path[j - 1][2];
        km += Math.sqrt(dx2 * dx2 + dy2 * dy2) / 1000;
      }
    }
  }
  var due = rt.orders.length, on = 0, left = 0;
  var lf = rt.raw.olife || [];
  for (i = 0; i < lf.length; i++) {
    var shipped = lf[i][5] >= 0 && lf[i][6] <= tq;
    if (shipped && lf[i][7]) on++;
  }
  /* left behind: staged but unshipped, counted once the day has ended (until then such a box
   * waits staged at the dock) */
  if (tq >= leftFrom(rt)) {
    for (i = 0; i < rt.orders.length; i++) {
      var o = rt.orders[i];
      if ((o.staged !== undefined && o.staged >= 0 && o.staged <= tq && (o.truck === undefined || o.truck < 0))) left++;
    }
    var lb = 0;
    for (i = 0; i < lf.length; i++) {
      if (lf[i][4] >= 0 && lf[i][4] <= tq && lf[i][5] < 0) lb++;
    }
    if (lb > 0) left = lb;
  }
  var nPick = 0;
  for (i = 0; i < rt.workers.length; i++) if (isPicker(rt, i)) nPick++;
  return { km: km, trips: trips, on: on, due: due, left: left, nPick: nPick, tq: tq };
}
/* light theme: the clock first (the one 700-weight number), the speed a small caption beside it, then each way
 * with its figures in plain sentence case; every line is placed by the text engine, so none overlaps */
function drawSideLight(ctx, F, rt, t) {
  var R = F.S.frame.sideRect;
  ctx.save();
  ctx.fillStyle = PAL.sideBg;
  ctx.fillRect(R.x, R.y, R.w, R.h);
  ctx.fillStyle = PAL.laneEdge;
  ctx.fillRect(R.x, R.y, 1, R.h);
  var x = R.x + 14, y = R.y + 12;
  var cap = F.badgeCaption || speedCaption(F.speedShown);
  if (F.hold > 0) cap = "paused";
  var clk = text(F, ctx, fmtClock((rt.clock0 || 480) + F.tDisp), x, y, "clock", { fixed: true, plate: false });
  var bl = "x" + F.speedShown;
  if (clk) {
    text(F, ctx, bl, x + clk.w + 10, y, "badge", { fixed: true, plate: false, col: PAL.textDim });
  }
  F._badge = { text: bl, caption: cap };
  y += (clk ? clk.h : 26) + 4;
  var cb = text(F, ctx, cap, x, y, "tag", { fixed: true, plate: false, col: PAL.textDim });
  var step = Math.round(fsz(F, TIER_MIN_LIGHT.tag) * 1.25) + 4;
  y += (cb ? cb.h : 16) + 14;
  ["cur", "new"].forEach(function (way) {
    var wrt = F.ways[way];
    if (way === "new" && !wrt && !(F.chips && F.chips.length)) return;
    var col = way === "cur" ? PAL.yours : PAL.strong;
    var lb = text(F, ctx, way === "cur" ? "Your way" : OpsStory.NEW_WAY_LABEL, x, y, "badge", { fixed: true, plate: false, col: col });
    y += (lb ? lb.h : 18) + 3;
    ctx.strokeStyle = col; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(x, y + 6); ctx.lineTo(x + 30, y + 6); ctx.stroke();
    ctx.fillStyle = col;
    ctx.beginPath(); ctx.arc(x + 40, y + 6, 4, 0, 7); ctx.fill();
    y += 18;
    function line(s) { text(F, ctx, s, x, y, "tag", { fixed: true, plate: false }); y += step; }
    if (!wrt) {
      line("\u2014");
      if (way === "new" && F.chips && F.chips.length) {
        for (var c = 0; c < Math.min(3, F.chips.length); c++) line(String(F.chips[c]).slice(0, 28));
      }
      return;
    }
    var sc = sideCounters(wrt, F.sideT[way] !== undefined && F.sideT[way] !== null && F.sideT[way] !== "live" ? F.sideT[way] : t, F.speed, F.still);
    if (F.scope === "order") {
      var cs = cartStatus(wrt, F.focus, t);
      line("this order: " + orderMetres(wrt, cs.tour, t) + " m");
      line(cs.text);
    } else if (F.scope === "person") {
      var nm = wrt.workers[F.focus].name;
      line(nm + " walked " + walkM(wrt, F.focus, t) + " m");
      line(nm + "'s trips: " + sc.trips);
    } else {
      line(sc.nPick + " pickers walked " + sc.km.toFixed(1) + " km");
      line("trips: " + sc.trips);
      line("on the truck: " + sc.on + " of " + sc.due);
      line("left behind: " + sc.left);
    }
    if (way === "new" && F.chips && F.chips.length) {
      for (var c2 = 0; c2 < Math.min(3, F.chips.length); c2++) line(String(F.chips[c2]).slice(0, 28));
    }
    if (way === "cur") F.side.cur = sc;
    else F.side.new = sc;
    y += 8;
  });
  if (F.card) {
    var vpx = fsz(F, TIER_MIN_LIGHT.card, 24), vh = Math.round(vpx * 1.25);
    var cardH = vh + step * (F.card.range ? 2 : 1) + 14;
    ctx.fillStyle = PAL.cardBg;
    ctx.fillRect(x - 6, y, R.w - 16, cardH);
    ctx.strokeStyle = PAL.laneEdge; ctx.lineWidth = 1;
    ctx.strokeRect(x - 5.5, y + 0.5, R.w - 17, cardH - 1);
    text(F, ctx, String(F.card.value), x, y + 6, "card", { fixed: true, plate: false });
    text(F, ctx, String(F.card.caption), x, y + 8 + vh, "tag", { fixed: true, plate: false });
    if (F.card.range) text(F, ctx, String(F.card.range), x, y + 8 + vh + step, "tag", { fixed: true, plate: false });
  }
  ctx.restore();
}
function drawSide(ctx, F, rt, t) {
  if (LIGHT) return drawSideLight(ctx, F, rt, t);
  var R = F.S.frame.sideRect;
  ctx.save();
  ctx.fillStyle = PAL.sideBg;
  ctx.fillRect(R.x, R.y, R.w, R.h);
  var x = R.x + 12, y = R.y + 8;
  /* badge */
  var cap = F.badgeCaption || speedCaption(F.speed);
  if (F.hold > 0) cap = "paused";
  ctx.fillStyle = PAL.text;
  ctx.font = fnt(Math.round(30 * (F.textScale || 1)), true);
  ctx.textBaseline = "top";
  var bl = "x" + F.speed;
  ctx.fillText(bl, x, y);
  F._badge = { text: bl, caption: cap };
  text(F, ctx, cap, x, y + 36, "tag");
  var clk = fmtClock((rt.clock0 || 480) + F.tDisp);
  text(F, ctx, clk, x, y + 58, "clock");
  y += 96;
  ["cur", "new"].forEach(function (way) {
    var wrt = F.ways[way];
    if (way === "new" && !wrt && !(F.chips && F.chips.length)) return;
    var label = way === "cur" ? "YOUR WAY" : OpsStory.NEW_WAY_LABEL_CAPS;
    F._forceFill = way === "cur" ? PAL.yours : PAL.strong;
    /* both labels are set at "YOUR WAY"'s size and weight; one wider than the side panel ("UPDATED BY META MUSE") breaks
     * between words onto a second line, and the lines under it move down one line */
    var room = R.x + R.w - 8 - x, lines = [label];
    if (OpsStory.textWidth(F, label, "evidence") > room) {
      var words = label.split(" "), first = words[0], k = 1;
      while (k < words.length - 1 && OpsStory.textWidth(F, first + " " + words[k], "evidence") <= room) first += " " + words[k++];
      lines = [first, words.slice(k).join(" ")];
    }
    lines.forEach(function (ln, li) { text(F, ctx, ln, x, y + li * 28, "evidence"); });
    F._forceFill = undefined;
    y += 28 * lines.length;
    /* mini figure + trail swatch */
    ctx.strokeStyle = way === "cur" ? PAL.yours : PAL.strong;
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(x, y + 6); ctx.lineTo(x + 30, y + 6); ctx.stroke();
    ctx.fillStyle = way === "cur" ? PAL.yours : PAL.strong;
    ctx.beginPath(); ctx.arc(x + 40, y + 6, 4, 0, 7); ctx.fill();
    y += 16;
    if (!wrt) {
      text(F, ctx, "\u2014", x, y, "tag");
      y += 20;
      if (way === "new" && F.chips && F.chips.length) {
        for (var c = 0; c < Math.min(3, F.chips.length); c++) {
          text(F, ctx, String(F.chips[c]).slice(0, 28), x, y, "tag");
          y += 18;
        }
      }
      return;
    }
    var sc = sideCounters(wrt, F.sideT[way] !== undefined && F.sideT[way] !== null && F.sideT[way] !== "live" ? F.sideT[way] : t, F.speed, F.still);
    if (F.scope === "order") {
      var cs = cartStatus(wrt, F.focus, t);
      var om = orderMetres(wrt, cs.tour, t);
      text(F, ctx, "this order: " + om + " m", x, y, "tag"); y += 20;
      text(F, ctx, cs.text, x, y, "tag"); y += 20;
    } else if (F.scope === "person") {
      var wm = walkM(wrt, F.focus, t);
      text(F, ctx, wrt.workers[F.focus].name + " walked " + wm + " m", x, y, "tag"); y += 20;
      text(F, ctx, wrt.workers[F.focus].name + "'s trips: " + sc.trips, x, y, "tag"); y += 20;
    } else {
      text(F, ctx, sc.nPick + " pickers walked " + sc.km.toFixed(1) + " km", x, y, "tag"); y += 20;
      text(F, ctx, "trips: " + sc.trips, x, y, "tag"); y += 20;
      text(F, ctx, "on the truck: " + sc.on + " of " + sc.due, x, y, "tag"); y += 20;
      text(F, ctx, "left behind: " + sc.left, x, y, "tag"); y += 20;
    }
    if (way === "new" && F.chips && F.chips.length) {
      for (var c2 = 0; c2 < Math.min(3, F.chips.length); c2++) {
        text(F, ctx, String(F.chips[c2]).slice(0, 28), x, y, "tag");
        y += 18;
      }
    }
    if (way === "cur") F.side.cur = sc;
    else F.side.new = sc;
    y += 8;
  });
  /* card */
  if (F.card) {
    ctx.fillStyle = PAL.cardBg;
    ctx.fillRect(x - 4, y, R.w - 20, 110);
    text(F, ctx, String(F.card.value), x, y + 4, "card");
    text(F, ctx, String(F.card.caption), x, y + 52, "tag");
    if (F.card.range) text(F, ctx, String(F.card.range), x, y + 72, "tag");
  }
  ctx.restore();
}
function orderMetres(rt, tour, t) {
  if (!tour) return 0;
  var m = 0;
  for (var j = 1; j < tour.path.length; j++) {
    if (tour.path[j][0] > t) break;
    var dx = tour.path[j][1] - tour.path[j - 1][1];
    var dy = tour.path[j][2] - tour.path[j - 1][2];
    m += Math.sqrt(dx * dx + dy * dy);
  }
  return Math.round(m);
}
function walkM(rt, wi, t) {
  var m = 0;
  for (var i = 0; i < rt.tours.length; i++) {
    var tr = rt.tours[i];
    if (tr.wi !== wi) continue;
    for (var j = 1; j < tr.path.length; j++) {
      if (tr.path[j][0] > t) break;
      var dx = tr.path[j][1] - tr.path[j - 1][1];
      var dy = tr.path[j][2] - tr.path[j - 1][2];
      m += Math.sqrt(dx * dx + dy * dy);
    }
  }
  return Math.round(m);
}
/* ---- Painters, controls, mount ---- */
var PAINTERS = [];
OpsStory.registerPainter = function (p) { PAINTERS.push(p); PAINTERS.sort(function (a, b) { return (a.z || 0) - (b.z || 0); }); };
var CONTROLS = {};
OpsStory.registerControl = function (name, fn) { CONTROLS[name] = fn; };
/* the stage's clock reads the exact time (the bars floor it to the minute the same way) */
function stepClock(t, speed) {
  void speed;
  return t;
}
function renderFrame(ctl, t, opts) {
  opts = opts || {};
  var way = opts.way || ctl._way || "cur";
  var speed = opts.speed !== undefined ? opts.speed : ctl._speed;
  var rt = way === "new" ? ctl._rtNew : ctl._rtCur;
  if (!rt && ctl._rtCur) { rt = ctl._rtCur; way = "cur"; }
  var still = !!opts.still;
  var tDisp = stepClock(t, speed);
  /* the width the stage really has on screen (the light theme sizes text from it) */
  var cssW0 = opts.cssWidth || ctl._cssWidth || 1280;
  if (LIGHT && ctl._measuredW) cssW0 = ctl._measuredW;
  var F = {
    t: t, tDisp: tDisp, speed: speed, still: still, way: way,
    view: opts.view || ctl._view || null, state: opts.state || ctl._viewState || null,
    effects: opts.effects || ctl._effects || {}, freeze: null,
    focus: 0, styles: {}, layers: opts.layers || ctl._layers || { trails: true, stock: true },
    PAL: PAL, texts: [], warnings: [],
    ways: { cur: ctl._rtCur, new: ctl._rtNew }, P: rt,
    model: ctl._model || null, poses: [], ctl: ctl,
    textScale: Math.min(1.5, Math.max(1, 1280 / cssW0)),
    cs: Math.max(0.2, Math.min(1.5, cssW0 / 1280)),
    scope: opts.scope || ctl._scope || "crew",
    sideT: opts.side || ctl._side || { cur: "live", new: null },
    chips: opts.chips || ctl._chips || [],
    card: opts.card !== undefined ? opts.card : ctl._card,
    caption: opts.caption !== undefined ? opts.caption : ctl._caption,
    badgeCaption: opts.badge, hold: ctl._hold || 0,
    trailFrom: opts.trailFrom !== undefined ? opts.trailFrom : ctl._trailFrom,
    side: { cur: null, new: null },
    insetLeft: opts.insetLeft !== undefined ? opts.insetLeft : (ctl._insetLeft || 0)
  };
  if (F.sideT === undefined) F.sideT = { cur: "live", new: null };
  /* focus */
  var fWant = opts.focus !== undefined ? opts.focus : ctl._focus;
  if (fWant === "auto" || fWant === undefined || fWant === null) {
    if (F.model && F.model.focus && F.model.focus.worker !== undefined) F.focus = F.model.focus.worker;
    else F.focus = rt.typical || 0;
  } else F.focus = fWant;
  /* the light theme has no counts tier and no strip above the floor at any speed (tierOf is "simple" there), so the
   * frame is the same at every speed; the strip stays for the dark theme's own plate only */
  var headH = 0;
  if (LIGHT && rt.tours.length > 0 && !ctl._zoom && tierOf(speed) === "counts") {
    headH = plateMetrics(F, (ctl._noSide ? 1280 : 1020) - 16).head;
  }
  F.S = {
    k: 0, toScreen: null, toWorld: null,
    frame: makeFrame(cssW0, F.insetLeft, !!ctl._noSide, ctl._height, headH)
  };
  /* the strip is the plate's: no text is placed on it */
  if (headH) F._plateR = { x: 8, y: 4, w: F.S.frame.floorRect.w - 16, h: headH - 8 };
  var wt = worldTransform(rt.raw.layout || {}, F.S.frame, F.insetLeft);
  F.S.k = wt.k; F.S.toScreen = wt.toScreen; F.S.toWorld = wt.toWorld;
  F.S.floorPxW = wt.floorPxW; F.S.floorW = wt.floorW; F.S.xmin = wt.xmin;
  F.S.ymax = wt.ymax;
  var freezeOpt = opts.freeze !== undefined ? opts.freeze : ctl._freeze;
  if (freezeOpt && typeof freezeOpt === "object") F.freeze = freezeOpt;
  var ctx = ctl._ctx;
  var dpr = ctl._dpr || 1;
  F.tier = tierOf(speed);
  /* the light theme draws every speed as it draws x300 (the painters, story_scenes.js included, read F.speed for how a
   * truck pulls out, how boxes queue and how a figure strides); the real speed stays in F.speedShown for the words */
  F.speedShown = speed;
  if (LIGHT) F.speed = 300;
  F.nowMs = (typeof performance !== "undefined" && performance.now) ? performance.now() : Date.now();
  F.followRow = opts.follow !== undefined ? opts.follow : ctl._follow;
  /* the present-mode scenes painter draws trucks, lane boxes and the pile
   * itself when a view, a freeze or an intro is on; otherwise the item
   * drawing below owns them */
  F.scenesOwn = ctl._scenes !== false;
  F._screenT = t;
  F.frame = F.S.frame;
  F.dayEnd = (rt.dayEnd !== undefined && rt.dayEnd !== null) ? rt.dayEnd : rt.endMin;
  F.zoom = ctl._zoom ? zoomWindow(ctl, F, rt, t) : null;
  if (F.zoom) {
    /* labels shrink a little when the floor is magnified */
    F.textScale = Math.max(0.5, F.textScale / (1 + 0.45 * (F.zoom.z - 1)));
    if (LIGHT) F.cs = F.cs * F.zoom.z;
  }
  /* painters by z */
  var hasPicks = rt.tours.length > 0;
  function runPainter(c, name, fn) {
    var found = null;
    for (var i = 0; i < PAINTERS.length; i++) if (PAINTERS[i].name === name) found = PAINTERS[i];
    if (found) found.draw(c, F);
    else fn(c, F, rt, t);
  }
  /* floor, racks, labels and stock live in an offscreen layer: redrawn only
   * when the view or the size changes (or the stock empties) */
  CURF = F;
  var lay = ensureLayers(ctl, F, rt, runPainter);
  ctx.save();
  if (F.zoom) {
    /* the layers already hold the window at full resolution: copy them 1:1, then draw the
     * moving things under the same view transform */
    var zm = layerM(ctl, F);
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.drawImage(lay.a, 0, 0);
    ctx.drawImage(lay.b, 0, 0);
    ctx.setTransform(zm[0], zm[1], zm[2], zm[3], zm[4], zm[5]);
  } else {
    ctx.scale(dpr, dpr);
    ctx.drawImage(lay.a, 0, 0, 1280, F.S.frame.LH);
    if (F.layers.trails && hasPicks) {
      ensureTrail(ctl, F);
      ctx["draw" + "Image"](ctl._trail, 0, 0, 1280, F.S.frame.LH);
    }
    var AR = F.S.frame.apronRect;
    ctx.drawImage(lay.b, 0, AR.y * dpr, 1280 * dpr, AR.h * dpr, 0, AR.y, 1280, AR.h);
  }
  F.texts = F.texts.concat(lay.textsB.map(function (b) { return Object.assign({}, b); }));
  drawApronLive(ctx, F, rt, t, F.tier);
  if (hasPicks) {
    var fast = F.speed >= 300 && !ctl._allPeople;
    drawPeople(ctx, F, rt, t, F.focus, fast);
    drawCarts(ctx, F, rt, t, F.focus, speed);
    drawFlights(ctx, F);
    if (LIGHT && F._tagQ) {
      F._late = true;
      F._tagQ.forEach(function (a) { tagText(F, ctx, a[0], a[1], a[2], true); });
      F._late = false;
      F._tagQ = null;
    }
    if (F.tier === "counts") drawBenchCounts(ctx, F);
    drawPlaceWords(ctx, F);
  } else {
    F.poses = [];
    F._people = [];
    F._carts = [];
    F._arcs = 0;
  }
  /* caption */
  if (F.caption) {
    var cap = String(F.caption);
    text(F, ctx, cap, F.S.frame.interiorRect.x + 12, F.S.frame.interiorRect.y + 8, "caption");
  }
  runPainter(ctx, "side", function (c, F2, R2, T2) {
    var p2 = F2.effects && F2.effects.build_floor !== undefined ? F2.effects.build_floor : 1;
    if (p2 < 1) return;
    if (ctl._noSide) return;
    drawSide(c, F2, R2, T2);
  });
  for (var pi = 0; pi < PAINTERS.length; pi++) {
    var P2 = PAINTERS[pi];
    if (P2.name === "scenes" && !F.scenesOwn) continue;
    if (P2.name === "floor" || P2.name === "stock" || P2.name === "apron" || P2.name === "side") continue;
    P2.draw(ctx, F);
  }
  if (hasPicks && F.tier === "counts") drawCountsPlate(ctx, F, rt);
  ctx.restore();
  /* band stays bg: repaint band exactly bg */
  ctx.save();
  ctx.fillStyle = PAL.bg;
  var bandY = F.zoom ? ctx.canvas.height : F.S.frame.floorRect.h * dpr;
  ctx.fillRect(0, bandY, ctx.canvas.width, ctx.canvas.height - bandY);
  updateLegendEl(ctl, F._items);
  ctx.restore();
  CURF = null;
  declutter(F);
  ctl._lastF = F;
  return toDebug(F, rt, t, speed, way);
}
function toDebug(F, rt, t, speed, way) {
  var dbg = {
    t: t, speed: speed, clock: fmtClock((rt.clock0 || 480) + F.tDisp),
    hold: F.hold, way: way, view: F.view, focus: F.focus,
    people: (F._people || []).map(function (p) {
      return { wi: p.wi, name: p.name, role: p.role, state: p.state, drawn: p.drawn, style: p.style, box: p.box };
    }),
    carts: (F._carts || []).map(function (c) {
      return { wi: c.wi, k: c.k, done: c.done, total: c.total, text: c.text };
    }),
    side: F.side, card: F.card || null, caption: F.caption || null,
    texts: F.texts, warnings: F.warnings,
    theme: THEME, cssScale: F.cs, plate: F._plate || null,
    interior: F.S && F.S.frame ? F.S.frame.interiorRect : null,
    font: LIGHT ? FONT : null, fontString: LAST_FONT,
    badge: F._badge || { text: "x" + speed, caption: speedCaption(speed) },
    arcs: F._arcs || 0,
    aisleCount: F._aisleCount || 0,
    floorPxW: (F.S && F.S.k && F.S.floorPxW) || 0,
    interiorW: (F.S && F.S.frame) ? F.S.frame.interiorRect.w : 1020,
    labelBoxes: F._labelBoxes || [],
    trailSegs: F._trailSegs || 0,
    waiting: F._waiting || 0,
    focusState: F._focusState || null,
    tier: F.tier, items: F._items || null, layerBuilds: F._layerBuilds || 0,
    zoom: F.zoom ? { z: F.zoom.z, x0: F.zoom.x0, y0: F.zoom.y0, ww: F.zoom.ww, wh: F.zoom.wh, bb: F.zoom.bb,
      mode: F.zoom.mode } : null,
    follow: (F.followRow !== null && F.followRow !== undefined) ? followLine(rt, F.followRow, t) : null
  };
  return dbg;
}
OpsStory.mount = function (el, payloads, opts) {
  opts = opts || {};
  var canvas = document.createElement("canvas");
  canvas.style.width = "100%";
  el.appendChild(canvas);
  var dpr = opts.dpr || 1;
  canvas.width = 1280 * dpr;
  var lh = Math.max(720, Math.min(1600, Math.round(Number(opts.height) || 720)));
  canvas.height = lh * dpr;
  var ctl = {
    _el: el, _canvas: canvas, _ctx: canvas.getContext("2d"),
    _dpr: dpr, _height: lh, _t: opts.t || 0, _speed: opts.speed || 30,
    _way: opts.way || "cur", _focus: opts.focus || "auto",
    _clockMode: opts.clock || "auto",
    _cssWidth: opts.cssWidth || 1280,
    _layers: opts.layers || { trails: true, stock: true },
    _freeze: opts.freeze !== undefined ? opts.freeze : true,
    _playing: !!opts.play, _view: null, _viewState: null,
    _effects: {}, _card: null, _caption: null, _insetLeft: 0,
    _hold: 0, _side: { cur: "live", new: (payloads && payloads.new) ? "live" : null },
    _chips: [], _scope: "crew",
    _listeners: {}, _raf: 0, _lastTick: 0,
    _rtCur: buildRT(payloads ? payloads.cur : null),
    _rtNew: (payloads && payloads.new) ? buildRT(payloads.new) : null,
    _model: (payloads && payloads.model) || null,
    _scenes: opts.scenes !== false, _follow: null, _fig: {},
    _noTags: opts.tags === false
  };
  if (payloads && payloads.new && ctl._side.new === null) ctl._side.new = "live";
  /* the end of the day the stage shows: the story's own end when it has one */
  if (ctl._model && ctl._model.end_min) {
    ctl._rtCur.dayEnd = ctl._model.end_min;
    if (ctl._rtNew) ctl._rtNew.dayEnd = ctl._model.end_min;
  }
  /* light theme: the stage sizes its text from the width it really has, and follows a resize */
  if (typeof ResizeObserver !== "undefined") {
    try {
      ctl._ro = new ResizeObserver(function (es) {
        var w = es && es[0] ? Math.round(es[0].contentRect.width) : 0;
        if (w < 60 || Math.abs(w - (ctl._measuredW || 0)) < 2) return;
        ctl._measuredW = w;
        if (LIGHT && !ctl._playing) { try { renderFrame(ctl, ctl._t, {}); } catch (e) { /* ignore */ } }
      });
      ctl._ro.observe(canvas);
    } catch (e) { ctl._ro = null; }
  }
  if (opts.side === "none") ctl._noSide = true;
  if (opts.people === "all") ctl._allPeople = true;
  function emit(name, v) {
    var arr = ctl._listeners[name] || [];
    for (var i = 0; i < arr.length; i++) arr[i](v);
  }
  ctl.on = function (name, cb) {
    (ctl._listeners[name] = ctl._listeners[name] || []).push(cb);
    return ctl;
  };
  ctl.play = function () { ctl._playing = true; ctl._lastTick = 0; tick(); };
  ctl.pause = function () { ctl._playing = false; if (ctl._raf) { cancelAnimationFrame(ctl._raf); ctl._raf = 0; } };
  ctl.isPlaying = function () { return ctl._playing; };
  ctl.seek = function (t) {
    var prev = ctl._t;
    ctl._t = t;
    if (t < prev && ctl._trail) ctl._trailBuiltFor = null;
    renderFrame(ctl, ctl._t, {});
    emit("time", ctl._t);
  };
  ctl.getTime = function () { return ctl._t; };
  ctl.setSpeed = function (x) { ctl._speed = x; emit("speed", x); renderFrame(ctl, ctl._t, {}); };
  ctl.getSpeed = function () { return ctl._speed; };
  ctl.advance = function (dtSec) {
    var dtMin = dtSec * ctl._speed / 60;
    var endMin = ctl._model && ctl._model.end_min ? ctl._model.end_min : (ctl._way === "new" && ctl._rtNew ? ctl._rtNew.endMin : ctl._rtCur.endMin);
    var nt = Math.min(endMin, ctl._t + dtMin);
    /* auto freeze: crossing a cutoff holds 3s */
    var rt = ctl._way === "new" ? ctl._rtNew : ctl._rtCur;
    if (ctl._freeze === true && rt) {
      for (var i = 0; i < rt.trucks.length; i++) {
        var c = rt.trucks[i].cutoff;
        if (ctl._t < c && nt >= c) { ctl._hold = 3; ctl._lastF = ctl._lastF || {}; emit("freeze", { ti: i }); break; }
      }
    }
    if (ctl._hold > 0) { ctl._hold = Math.max(0, ctl._hold - dtSec); }
    else ctl._t = nt;
    renderFrame(ctl, ctl._t, {});
    emit("time", ctl._t);
    if (nt >= endMin) emit("end", nt);
  };
  function tick() {
    if (!ctl._playing) return;
    ctl._raf = requestAnimationFrame(function (ts) {
      if (!ctl._lastTick) ctl._lastTick = ts;
      var dt = (ts - ctl._lastTick) / 1000;
      ctl._lastTick = ts;
      if (dt > 0.25) dt = 0.25;
      ctl.advance(dt);
      if (ctl._playing) tick();
    });
  }
  ctl.setWay = function (w) { ctl._way = w; renderFrame(ctl, ctl._t, {}); };
  ctl.getWay = function () { return ctl._way; };
  ctl.counters = function () {
    var rt = (ctl._way === "new" && ctl._rtNew) ? ctl._rtNew : ctl._rtCur;
    return sideCounters(rt, ctl._t, ctl._speed, false);
  };
  ctl.endMin = function () {
    if (ctl._model && ctl._model.end_min) return ctl._model.end_min;
    var rt2 = (ctl._way === "new" && ctl._rtNew) ? ctl._rtNew : ctl._rtCur;
    return rt2 ? rt2.endMin : 0;
  };
  ctl.renderAt = function (t, o) {
    o = o || {};
    if (o.way) ctl._way = o.way;
    if (o.speed) ctl._speed = o.speed;
    var dbg = renderFrame(ctl, t, {
      way: o.way, speed: o.speed, view: o.view, state: o.state, focus: o.focus,
      layers: o.layers, card: o.card, caption: o.caption, insetLeft: o.insetLeft,
      effects: o.effects, freeze: o.freeze, badge: o.badge, trailFrom: o.trailFrom,
      side: o.side, chips: o.chips, still: true
    });
    ctl._t = t;
    return dbg;
  };
  ctl.setFocus = function (v) { ctl._focus = v; renderFrame(ctl, ctl._t, {}); };
  ctl.setLayer = function (n, on) { ctl._layers[n] = !!on; renderFrame(ctl, ctl._t, {}); };
  ctl.setCard = function (c) {
    var now = 0;
    try { now = Date.now() / 1000; } catch (e) {}
    if (ctl._clockMode !== "manual" && ctl._card && c && now - (ctl._cardT || 0) < 3) {
      ctl._cardQueue = c;
      return;
    }
    ctl._card = c; ctl._cardT = now;
    renderFrame(ctl, ctl._t, {});
  };
  ctl.setCaption = function (x) { ctl._caption = x; renderFrame(ctl, ctl._t, {}); };
  ctl.setInsetLeft = function (px) { ctl._insetLeft = px; renderFrame(ctl, ctl._t, {}); };
  ctl.holdClock = function (s) { ctl._hold = s; };
  ctl.setView = function (n, st) { ctl._view = n; ctl._viewState = st || null; renderFrame(ctl, ctl._t, {}); };
  ctl.getView = function () { return ctl._view; };
  ctl.view = function () { return ctl._view; };
  ctl.runEffect = function (name, dur) {
    if (ctl._playing) return false;
    ctl._effects[name] = 1;
    renderFrame(ctl, ctl._t, {});
    return true;
  };
  ctl.debugState = function (t) {
    var tt = t !== undefined ? t : ctl._t;
    return renderFrame(ctl, tt, { still: true });
  };
  ctl.itemCounts = function () {
    var rt3 = (ctl._way === "new" && ctl._rtNew) ? ctl._rtNew : ctl._rtCur;
    return itemCountsAt(rt3, quantizeRT(rt3, ctl._t, ctl._speed, false));
  };
  ctl.setZoom = function (mode) {
    ctl._zoom = mode ? { mode: mode } : null;
    ctl._cam = null;
    renderFrame(ctl, ctl._t, {});
  };
  ctl.getZoom = function () { return ctl._zoom ? ctl._zoom.mode : null; };
  ctl.setFollow = function (row) { ctl._follow = (row === undefined ? null : row); renderFrame(ctl, ctl._t, {}); };
  ctl.getFollow = function () { return ctl._follow; };
  ctl.followText = function () {
    var rt4 = (ctl._way === "new" && ctl._rtNew) ? ctl._rtNew : ctl._rtCur;
    if (ctl._follow === null || ctl._follow === undefined) return "";
    return followLine(rt4, ctl._follow, ctl._t).text;
  };
  ctl.defaultFollowRow = function () { return OpsStory.defaultFollowRow(ctl._rtCur); };
  ctl.destroy = function () {
    ctl.pause();
    if (ctl._ro) { try { ctl._ro.disconnect(); } catch (e) { /* ignore */ } }
    el.removeChild(canvas);
    if (ctl._legendEl && ctl._legendEl.parentNode === el) el.removeChild(ctl._legendEl);
  };
  for (var k in CONTROLS) {
    (function (kk) {
      ctl[kk] = function () {
        var a = [ctl].concat(Array.prototype.slice.call(arguments));
        return CONTROLS[kk].apply(null, a);
      };
    })(k);
  }
  if (opts.legend === true && typeof document !== "undefined" && el.appendChild) {
    try { ctl._legendEl = OpsStory.buildLegend(document); el.appendChild(ctl._legendEl); } catch (e) { ctl._legendEl = null; }
  }
  renderFrame(ctl, ctl._t, {});
  return ctl;
};
OpsStory._PAINTERS = PAINTERS;
global.OpsStory = OpsStory;
})(typeof window !== "undefined" ? window : this);






