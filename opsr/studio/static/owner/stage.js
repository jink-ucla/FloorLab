/* Owner stage over window.OpsStory (UI1b). Classic IIFE, no dependencies.
 * LAY1: every owner-screen stage can carry a video-player style control bar (OwnerStage.bar). */
(function (global) {
"use strict";
function esc(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function placeholder(el, msg) {
  el.innerHTML = "";
  var d = document.createElement("div");
  d.className = "owner-stage-missing";
  d.textContent = msg;
  el.appendChild(d);
  return d;
}
function create(el, bundle, opts) {
  opts = opts || {};
  var way = opts.way || "cur";
  var view = opts.view || null;
  var cssWidth = opts.cssWidth || Math.max(320, el.clientWidth || 960);
  var listeners = { time: [], end: [], state: [], speed: [] };
  var cur = bundle && bundle.runs ? bundle.runs.current : null;
  var nw = bundle && bundle.runs ? bundle.runs.new : null;
  var model = bundle ? bundle.views || null : null;
  var hasRuns = cur && Object.keys(cur).length > 0;
  if (!global.OpsStory || !hasRuns) {
    placeholder(el, "renderer not loaded");
    return nullStage(el, bundle);
  }
  var ctl;
  try {
    ctl = global.OpsStory.mount(el,
      { cur: cur, new: (nw && Object.keys(nw).length ? nw : null), model: model },
      { t: 0, speed: 30, play: false, way: way, focus: "auto",
        clock: "auto", dpr: 1, lang: "en", cssWidth: cssWidth });
  } catch (e) {
    placeholder(el, "renderer not loaded");
    return nullStage(el, bundle);
  }
  if (view) { try { ctl.setView(view); } catch (e) { /* ignore */ } }
  function on(ev, cb) {
    if (listeners[ev]) listeners[ev].push(cb);
    if (ctl && typeof ctl.on === "function") {
      try { ctl.on(ev, cb); } catch (e) { /* ignore */ }
    }
  }
  function emit(ev, v) {
    (listeners[ev] || []).forEach(function (cb) {
      try { cb(v); } catch (e) { /* ignore */ }
    });
  }
  // The end of the day in minutes after the clock starts: the controller's own end, else the views' or the day's.
  function dayEnd() {
    var end = 570;
    try {
      if (typeof ctl.endMin === "function" && ctl.endMin() > 0) end = ctl.endMin();
      else if (model && model.end_min) end = model.end_min;
      else if (bundle && bundle.day && bundle.day.end_min) end = bundle.day.end_min;
    } catch (e) { /* ignore */ }
    return end;
  }
  var api = {
    ctl: ctl,
    on: on,
    play: function (rate) {
      try {
        if (rate) ctl.setSpeed(rate);
        ctl.play();
      } catch (e) { /* ignore */ }
      emit("state", true);
      if (rate) emit("speed", rate);
    },
    pause: function () {
      try { ctl.pause(); } catch (e) { /* ignore */ }
      emit("state", false);
    },
    isPlaying: function () {
      try { return !!ctl.isPlaying(); } catch (e) { return false; }
    },
    time: function () {
      try { return Number(ctl.getTime()) || 0; } catch (e) { return 0; }
    },
    speed: function () {
      try { return Number(ctl.getSpeed()) || 0; } catch (e) { return 0; }
    },
    setSpeed: function (rate) {
      try { ctl.setSpeed(rate); } catch (e) { /* ignore */ }
      emit("speed", rate);
    },
    seekMin: function (m) { try { ctl.seek(m); } catch (e) { /* ignore */ } },
    skipToEnd: function () {
      var end = dayEnd();
      try { ctl.seek(end); } catch (e) { /* ignore */ }
      emit("end", end);
    },
    // The day laid out for the control bar: its length, the clock at minute 0 and each truck's departure.
    timeline: function () {
      var w = way;
      try { if (typeof ctl.getWay === "function") w = ctl.getWay(); } catch (e) { /* ignore */ }
      var run = (w === "new" && nw && Object.keys(nw).length) ? nw : cur;
      return timelineOf(run, dayEnd());
    },
    // cb runs once the first frame is on screen; the control bar says Loading… until then.
    whenReady: function (cb) {
      var done = false;
      function fire() { if (done) return; done = true; try { cb(); } catch (e) { /* ignore */ } }
      try { global.requestAnimationFrame(fire); } catch (e) { /* ignore */ }
      global.setTimeout(fire, 120);
    },
    available: true,
    setView: function (v, state) {
      try { ctl.setView(v, state); } catch (e) { /* ignore */ }
    },
    setWay: function (w) {
      try { ctl.setWay(w === "new" ? "new" : "cur"); } catch (e) { /* ignore */ }
    },
    renderAt: function (simMin, ropts) {
      try { return ctl.renderAt(simMin, ropts || {}); } catch (e) { return null; }
    },
    destroy: function () { try { ctl.destroy(); } catch (e) { /* ignore */ } }
  };
  api.mountBar = function (host, bopts) { return bar(host, api, bopts); };
  try {
    var ro = new ResizeObserver(function () {
      /* cssWidth is re-sent on resize via renderAt options upstream. */
    });
    ro.observe(el);
    api._ro = ro;
  } catch (e) { /* ignore */ }
  return api;
}
function nullStage(el, bundle) {
  void bundle;
  var t = 0;
  var listeners = { time: [], end: [] };
  var api = {
    ctl: null,
    available: false,
    on: function (ev, cb) { if (listeners[ev]) listeners[ev].push(cb); },
    play: function () { /* ignore */ },
    pause: function () { /* ignore */ },
    isPlaying: function () { return false; },
    time: function () { return t; },
    speed: function () { return 0; },
    setSpeed: function () { /* ignore */ },
    seekMin: function (m) { t = m; },
    skipToEnd: function () {
      (listeners.end || []).forEach(function (cb) { try { cb(t); } catch (e) {} });
    },
    timeline: function () { return timelineOf(null, 570); },
    whenReady: function () { /* never ready */ },
    setView: function () { /* ignore */ },
    setWay: function () { /* ignore */ },
    renderAt: function () { return null; },
    destroy: function () { /* ignore */ }
  };
  api.mountBar = function (host, bopts) { return bar(host, api, bopts); };
  return api;
}
/* ---------------- the control bar ---------------- */
function fmtClock(min) {
  var m = Number(min);
  if (!isFinite(m)) m = 0;
  var total = Math.floor(m);
  var h24 = ((Math.floor(total / 60) % 24) + 24) % 24;
  var mm = ((total % 60) + 60) % 60;
  var h = h24 % 12;
  if (h === 0) h = 12;
  return h + ":" + (mm < 10 ? "0" : "") + mm + " " + (h24 < 12 ? "am" : "pm");
}
function hourWord(min) {
  var h24 = ((Math.floor(min / 60) % 24) + 24) % 24;
  var h = h24 % 12;
  if (h === 0) h = 12;
  return h + " " + (h24 < 12 ? "am" : "pm");
}
// The day for a bar: {end, clock0, trucks:[{at, label}]}, from one run payload (minutes after clock0).
function timelineOf(run, end) {
  var clock0 = (run && typeof run.clock0 === "number" && isFinite(run.clock0)) ? run.clock0 : 480;
  var trucks = [];
  ((run && run.trucks) || []).forEach(function (t, i) {
    var at = Number(t && t.departs);
    if (!isFinite(at) || at < 0 || at > end) return;
    var name = String((t && (t.carrier || t.id)) || "Truck");
    trucks.push({ at: at, label: name + " " + fmtClock(clock0 + at) });
  });
  return { end: end > 0 ? end : 570, clock0: clock0, trucks: trucks };
}
// Where the bar puts its clock labels: one per hour, one per two hours when the bar is narrow.
function hourMarks(tl, widthPx) {
  var step = (widthPx && widthPx < 560) ? 120 : 60;
  var marks = [];
  var first = Math.ceil(tl.clock0 / step) * step;
  for (var c = first; c - tl.clock0 <= tl.end; c += step) {
    var at = c - tl.clock0;
    marks.push({ at: at, pct: at / tl.end * 100, label: hourWord(c) });
  }
  return marks;
}
function clamp(x, lo, hi) { return Math.max(lo, Math.min(hi, x)); }
/* The speeds on the slider: x1 (real time) to x1800, on a logarithmic scale with a stop at each round speed. Every
 * screen with a speed control (the owner bar here and Compare's player bar) reads this one list. */
var SPEEDS = [1, 2, 3, 5, 8, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 450, 600, 900, 1200, 1800];
// The stop nearest to a speed (on the log scale, so x400 is a stop between 300 and 450 and not one of the ends).
function speedIndex(rate) {
  var r = Number(rate);
  if (!isFinite(r) || r <= 0) return 0;
  var best = 0, bestD = Infinity;
  for (var i = 0; i < SPEEDS.length; i++) {
    var d = Math.abs(Math.log(SPEEDS[i]) - Math.log(r));
    if (d < bestD - 1e-12) { bestD = d; best = i; }
  }
  return best;
}
function secWords(x) {
  var r = Math.round(x * 10) / 10;
  return (Math.abs(r - Math.round(r)) < 1e-9 ? String(Math.round(r)) : r.toFixed(1)) + " s";
}
// What a speed means in plain words: "real time", "1 minute in 2 s" under x60, "1 hour in 12 s" from x60.
function speedMeaning(rate) {
  var r = Number(rate);
  if (!isFinite(r) || r <= 0) return "";
  if (r === 1) return "real time";
  if (r < 60) return "1 minute in " + secWords(60 / r);
  return "1 hour in " + secWords(3600 / r);
}
// The slider's live label (and its aria-valuetext): "x30 · 1 minute in 2 s".
function speedLabel(rate) {
  var m = speedMeaning(rate);
  return "x" + Number(rate) + (m ? " \u00B7 " + m : "");
}
// Wire one range input (its value is a stop index) and its label to a speed. get() reads the speed now, set(rate) applies
// it, onUser() runs on a press. Returns {show(rate)} that moves the knob to the stop nearest a speed.
function wireSpeed(input, labelEl, get, set, onUser) {
  function paint(i, shown) {
    var text = speedLabel(shown === undefined ? SPEEDS[i] : shown);
    if (input.value !== String(i)) input.value = String(i);
    input.setAttribute("aria-valuetext", text);
    if (input.style && input.style.setProperty) input.style.setProperty("--f", (i / (SPEEDS.length - 1)).toFixed(4));
    if (labelEl) labelEl.textContent = text;
  }
  function show(rate) { paint(speedIndex(rate), Number(rate) > 0 ? Number(rate) : undefined); }
  input.addEventListener("input", function () {
    var i = clamp(Math.round(Number(input.value)), 0, SPEEDS.length - 1);
    if (typeof onUser === "function") { try { onUser(); } catch (e) { /* ignore */ } }
    paint(i);
    set(SPEEDS[i]);
  });
  show(get());
  return { show: show };
}
function speedInputHtml(cls, label) {
  return '<input type="range" class="' + cls + '" min="0" max="' + (SPEEDS.length - 1) + '" step="1" value="' +
    speedIndex(30) + '" aria-label="' + esc(label || "Speed") + '">';
}
// The bar's markup; a stage fills the host with it and wires it with bar().
function barHtml(tl, opts) {
  var ids = opts.ids || {};
  function idAttr(k) { return ids[k] ? ' id="' + esc(ids[k]) + '"' : ""; }
  var h = '<div class="owner-bar" role="group" aria-label="Day controls" data-bar-ready="no">';
  h += '<div class="owner-bar-row"><button type="button" class="owner-bar-play" data-bar="play"' + idAttr("play") +
    ' disabled>Loading…</button>';
  h += '<div class="owner-bar-track" data-bar="track" role="slider" tabindex="0" aria-label="Time in the day"' +
    ' aria-valuemin="0" aria-valuemax="' + Math.round(tl.end) + '" aria-valuenow="0" aria-valuetext="' +
    esc(fmtClock(tl.clock0)) + '">';
  h += '<div class="owner-bar-line"><div class="owner-bar-fill" data-bar="fill"></div>' +
    '<div class="owner-bar-handle" data-bar="handle"></div></div>';
  hourMarks(tl, opts.width).forEach(function (m) {
    h += '<span class="owner-bar-tick" style="left:' + m.pct.toFixed(2) + '%"><i></i><b>' + esc(m.label) + "</b></span>";
  });
  tl.trucks.forEach(function (t, i) {
    h += '<span class="owner-bar-truck' + (i % 2 ? " alt" : "") + '" data-at="' + t.at + '" style="left:' +
      (t.at / tl.end * 100).toFixed(2) + '%"><i></i><b>' + esc(t.label) + "</b></span>";
  });
  h += "</div>";
  h += '<span class="owner-bar-clock" data-bar="clock">' + esc(fmtClock(tl.clock0)) + "</span></div>";
  h += '<div class="owner-bar-row owner-bar-row2"><div class="owner-bar-speedbox" role="group" aria-label="Playback speed">' +
    '<span class="owner-bar-speedlead" aria-hidden="true">Speed</span>' +
    speedInputHtml("owner-bar-speedrange", "Playback speed").replace("<input ", '<input data-bar="speed" ') +
    '<span class="owner-bar-speedlabel" data-bar="speedlabel"></span></div>' +
    '<button type="button" class="owner-bar-skip" data-bar="skip"' + idAttr("skip") + ">Skip to end of day</button></div></div>";
  return h;
}
// Fill host with a control bar for stage and wire it. opts.ids names the play and skip buttons, opts.onUser
// runs on any press of the bar (a screen can stop its own scripted play), opts.width sizes the clock labels.
function bar(host, stage, opts) {
  opts = opts || {};
  var tl = stage.timeline();
  host.innerHTML = barHtml(tl, opts);
  function q(sel) { return host.querySelector(sel); }
  var root = q(".owner-bar");
  var playBtn = q('[data-bar="play"]');
  var track = q('[data-bar="track"]');
  var fill = q('[data-bar="fill"]');
  var handle = q('[data-bar="handle"]');
  var clock = q('[data-bar="clock"]');
  var skipBtn = q('[data-bar="skip"]');
  var speedIn = q('[data-bar="speed"]');
  var speedLabelEl = q('[data-bar="speedlabel"]');
  var speedCtl = null;
  var ready = false;
  var dragging = false;
  function user() { if (typeof opts.onUser === "function") { try { opts.onUser(); } catch (e) { /* ignore */ } } }
  function showTime(t) {
    var tt = clamp(Number(t) || 0, 0, tl.end);
    var pct = (tt / tl.end * 100).toFixed(2) + "%";
    if (fill && fill.style) fill.style.width = pct;
    if (handle && handle.style) handle.style.left = pct;
    var c = fmtClock(tl.clock0 + tt);
    if (clock) clock.textContent = c;
    if (track && track.setAttribute) {
      track.setAttribute("aria-valuenow", String(Math.round(tt)));
      track.setAttribute("aria-valuetext", c);
    }
  }
  function refresh() {
    if (playBtn) {
      if (!ready) {
        playBtn.disabled = true;
        playBtn.textContent = stage.available === false ? "Not available" : "Loading…";
      } else {
        playBtn.disabled = false;
        playBtn.textContent = stage.isPlaying() ? "Pause" : "Play";
      }
    }
    if (speedCtl) speedCtl.show(stage.speed() || 30);
    if (root && root.setAttribute) root.setAttribute("data-bar-ready", ready ? "yes" : "no");
    showTime(stage.time());
  }
  function seekTo(t) {
    stage.seekMin(clamp(t, 0, tl.end));
    showTime(t);
  }
  function seekFromEvent(ev) {
    var r = track.getBoundingClientRect();
    if (!r || !r.width) return;
    seekTo(clamp((ev.clientX - r.left) / r.width, 0, 1) * tl.end);
  }
  if (playBtn) playBtn.addEventListener("click", function () {
    if (!ready) return;
    user();
    if (stage.isPlaying()) { stage.pause(); refresh(); return; }
    // Play always starts: at the end of the day it starts the day again.
    if (stage.time() >= tl.end - 0.01) seekTo(0);
    stage.play();
    refresh();
  });
  // The slider changes the speed live: a playing day goes on playing at the new speed, a paused one keeps its speed.
  if (speedIn) {
    speedCtl = wireSpeed(speedIn, speedLabelEl, function () { return stage.speed() || 30; }, function (rate) {
      if (stage.isPlaying()) stage.play(rate); else stage.setSpeed(rate);
    }, user);
    speedCtl.show(stage.speed() || 30);
  }
  if (skipBtn) skipBtn.addEventListener("click", function () {
    user();
    stage.skipToEnd();
    stage.pause();
    refresh();
  });
  if (track) {
    track.addEventListener("pointerdown", function (ev) {
      user();
      dragging = true;
      try { track.setPointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
      seekFromEvent(ev);
    });
    track.addEventListener("pointermove", function (ev) { if (dragging) seekFromEvent(ev); });
    function stop() { dragging = false; }
    track.addEventListener("pointerup", stop);
    track.addEventListener("pointercancel", stop);
    track.addEventListener("keydown", function (ev) {
      var t = stage.time();
      var big = ev.shiftKey ? 30 : 5;
      if (ev.key === "ArrowRight" || ev.key === "ArrowUp") seekTo(t + big);
      else if (ev.key === "ArrowLeft" || ev.key === "ArrowDown") seekTo(t - big);
      else if (ev.key === "Home") seekTo(0);
      else if (ev.key === "End") seekTo(tl.end);
      else return;
      user();
      if (ev.preventDefault) ev.preventDefault();
    });
  }
  stage.on("time", function (t) { showTime(t); });
  stage.on("state", function () { refresh(); });
  stage.on("speed", function () { if (speedCtl) speedCtl.show(stage.speed() || 30); });
  stage.on("end", function () {
    // At the end of the day the stage stops by itself, so the button offers Play again.
    stage.pause();
    refresh();
  });
  refresh();
  stage.whenReady(function () { ready = true; refresh(); });
  return { refresh: refresh, showTime: showTime, isReady: function () { return ready; }, timeline: tl };
}
global.OwnerStage = { create: create, bar: bar, barHtml: barHtml, timelineOf: timelineOf, hourMarks: hourMarks,
  fmtClock: fmtClock, SPEEDS: SPEEDS, speedIndex: speedIndex, speedMeaning: speedMeaning, speedLabel: speedLabel,
  speedInputHtml: speedInputHtml, wireSpeed: wireSpeed };
})(typeof window !== "undefined" ? window : globalThis);
