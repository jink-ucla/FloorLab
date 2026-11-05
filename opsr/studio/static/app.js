/* Ops Rehearsal Studio app: hash tabs, Floor what-if, Evolution, Results, About.
   Uses window.OpsFloor (ANIM engine at /assets/floor.js) when present, else
   the built-in StudioFloor fallback below. No dependencies. */
"use strict";

/* The studio's pages are light, so every stage on them (the front door, the owner screens, Compare) draws the
 * light theme. It is chosen once, here, before any stage mounts; the stage reads the page's --fl-font itself. */
if (window.OpsStory && typeof OpsStory.setTheme === "function") OpsStory.setTheme("light");
/* the family the canvases in this file write with: the page's own, read once (never a fixed stack) */
const CFONT = (() => {
  try {
    const v = getComputedStyle(document.documentElement).getPropertyValue("--fl-font").trim();
    if (v) return v;
  } catch (e) { /* ignore */ }
  return "system-ui, sans-serif";
})();

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const fmt = (x, d = 3) => (x === null || x === undefined || Number.isNaN(x)) ? "n/a"
  : Number(x).toFixed(d);
const fmtInt = (x) => (x === null || x === undefined) ? "n/a"
  : Math.round(Number(x)).toLocaleString("en-US");

function qsParams() {
  const out = { t: 0, play: 0, speed: 15 };
  // Honor ?t=&play=&speed= both in the real query string and in the hash
  // fragment (screenshot tool form: /#floor?t=330&play=0).
  const chunks = [];
  try {
    if (location.search) chunks.push(location.search.slice(1));
    const h = location.hash || "";
    const qi = h.indexOf("?");
    if (qi >= 0) chunks.push(h.slice(qi + 1));
    for (const chunk of chunks) {
      const q = new URLSearchParams(chunk);
      if (q.has("t")) out.t = Math.max(0, parseFloat(q.get("t")) || 0);
      if (q.has("play")) out.play = q.get("play") === "1" ? 1 : 0;
      const sp = parseFloat(q.get("speed"));
      if (q.has("speed") && sp > 0) out.speed = sp;
    }
  } catch (e) { /* ignore */ }
  return out;
}
function hasPlayParam() {
  try {
    if (new URLSearchParams(location.search).has("play")) return true;
    const h = location.hash || "";
    const qi = h.indexOf("?");
    if (qi >= 0 && new URLSearchParams(h.slice(qi + 1)).has("play")) return true;
  } catch (e) { /* ignore */ }
  return false;
}

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`GET ${url}: ${r.status}`);
  return r.json();
}
async function postJSON(url, body) {
  const r = await fetch(url, { method: "POST",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `POST ${url}: ${r.status}`);
  return data;
}

/* ---------------- front door: a live loop of the real two-floor animation ---------------- */
const HeroPage = {
  LOOP: ["C-labour", "D-cost", "A", "B"],
  PROOF: ["C-labour", "D-cost", "A-walking", "C-turnaround"],
  running: false, gen: 0, ctls: [], t: 0, end: 0, clock0: 480, speed: 300, raf: 0, last: 0,
  level: 0, skip: false, n: 0, frames: [], renders: [], building: false, proofStarted: false, loopId: null,
  cache: {}, loaded: {}, userPaused: false, inView: true, wired: false,
  /* one download per story: the loop's bundle is fetched once and kept */
  bundle(id) {
    if (!this.cache[id]) {
      this.cache[id] = getJSON("/api/v4/stories/" + encodeURIComponent(id)).then((b) => { this.loaded[id] = b; return b; })
        .catch((e) => { delete this.cache[id]; throw e; });
    }
    return this.cache[id];
  },
  onShow() {
    this.wire();
    if (this.running) return;
    this.running = true;
    const gen = ++this.gen;
    if (this.ctls.length) { this.resume(); return; }
    if (!this.building) this.build(gen);
  },
  onHide() {
    this.running = false;
    this.gen++;
    if (this.raf) { cancelAnimationFrame(this.raf); this.raf = 0; }
  },
  /* Pause stops every moving thing on the front door; with less motion asked for, the day starts paused on a still frame */
  wire() {
    if (this.wired) return;
    this.wired = true;
    try { if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) this.userPaused = true; } catch (e) { /* ignore */ }
    const btn = $("hero-pause");
    if (btn) btn.addEventListener("click", () => this.setPaused(!this.userPaused));
    this.paintPause();
    if (window.FloorHeroArt && this.userPaused) FloorHeroArt.setPaused(true);
    const st = $("hero-stage");
    if (st && "IntersectionObserver" in window) {
      new IntersectionObserver((es) => { es.forEach((e) => { this.inView = e.isIntersecting; }); this.resume(); }, { threshold: 0 }).observe(st);
    }
    document.addEventListener("visibilitychange", () => this.resume());
  },
  setPaused(on) {
    this.userPaused = !!on;
    this.paintPause();
    if (window.FloorHeroArt) FloorHeroArt.setPaused(this.userPaused);
    this.resume();
  },
  paintPause() {
    const btn = $("hero-pause"), st = $("hero-stage");
    if (btn) { btn.textContent = this.userPaused ? "Play" : "Pause"; btn.setAttribute("aria-pressed", this.userPaused ? "true" : "false"); }
    if (st) st.classList.toggle("is-paused", this.userPaused);
  },
  /* the loop draws only while the front door is shown, the stage is on screen, the tab is visible and nobody pressed Pause */
  canRun() { return this.running && this.inView && !this.userPaused && !document.hidden && this.ctls.length > 0; },
  resume() {
    if (this.canRun()) {
      if (!this.raf) { this.last = 0; const gen = this.gen; this.raf = requestAnimationFrame((ts) => this.tick(ts, gen)); }
    } else if (this.raf) { cancelAnimationFrame(this.raf); this.raf = 0; }
  },
  drawNow() {
    for (const c of this.ctls) { try { c.seek(this.t); } catch (e) { /* ignore */ } }
    const ck = $("hero-clock");
    if (ck && window.OpsStory) ck.textContent = OpsStory.fmtClock(this.clock0 + this.t);
  },
  async build(gen) {
    this.building = true;
    let ids = [];
    try { ids = ((await getJSON("/api/v4/stories/index")).stories || []).map(String); } catch (e) { ids = []; }
    if (gen !== this.gen) { this.building = false; return; }
    const have = (id) => ids.indexOf(id) >= 0;
    let bundle = null;
    for (const id of this.LOOP) {
      if (!have(id)) continue;
      try {
        const b = await this.bundle(id);
        if (b && b.runs && b.runs.current && b.runs.new) { bundle = b; this.loopId = id; break; }
      } catch (e) { /* try the next story */ }
    }
    if (gen !== this.gen) { this.building = false; return; }
    if (bundle && window.OpsStory && typeof OpsStory.mount === "function") {
      const m1 = $("hero-mount-cur"), m2 = $("hero-mount-new");
      const w = Math.max(240, (m1 && m1.clientWidth) || 560);
      const runs = bundle.runs, model = bundle.views || null;
      const mk = (el, way) => OpsStory.mount(el, { cur: runs.current, new: runs.new, model: model },
        { t: 0, speed: this.speed, play: false, way: way, focus: "auto", clock: "auto", dpr: 1, lang: "en",
          cssWidth: w, side: "none", people: "all", freeze: false, height: 720, legend: false, scenes: false,
          tags: false });
      await new Promise((r) => requestAnimationFrame(r));
      if (gen !== this.gen) { this.building = false; return; }
      this.ctls = [mk(m1, "cur")];
      await new Promise((r) => requestAnimationFrame(r));
      if (gen !== this.gen) { this.building = false; return; }
      this.ctls.push(mk(m2, "new"));
      this.clock0 = (runs.current.clock0 !== undefined) ? runs.current.clock0 : 480;
      this.end = this.ctls[0].endMin() || 500;
      const st = $("hero-stage");
      if (st) st.classList.add("live");
      this.last = 0;
      /* paused from the start: a still frame from the middle of the day, when the floor is busy */
      if (this.userPaused) { this.t = Math.round(this.end * 0.42); this.drawNow(); }
      this.resume();
    }
    this.building = false;
    /* the proof chips come after the loop is on screen, each one as soon as its numbers arrive */
    if (!this.proofStarted) { this.proofStarted = true; this.loadProof(ids); }
  },
  tick(ts, gen) {
    if (gen !== this.gen || !this.running) return;
    if (!this.canRun()) { this.raf = 0; return; }
    this.raf = requestAnimationFrame((t2) => this.tick(t2, gen));
    if (!this.last) { this.last = ts; return; }
    const dtMs = ts - this.last;
    this.last = ts;
    this.frames.push(dtMs);
    if (this.frames.length > 240) this.frames.shift();
    this.t += Math.min(0.1, dtMs / 1000) * this.speed / 60;
    if (this.t >= this.end) this.t = 0;
    this.n++;
    if (this.skip && (this.n % 2)) return;
    const r0 = performance.now();
    for (const c of this.ctls) { try { c.seek(this.t); } catch (e) { /* ignore */ } }
    this.renders.push(performance.now() - r0);
    if (this.renders.length > 240) this.renders.shift();
    const ck = $("hero-clock");
    if (ck) { const s = OpsStory.fmtClock(this.clock0 + this.t); if (ck.textContent !== s) ck.textContent = s; }
    if (this.n % 60 === 0) this.adapt();
  },
  /* about 30 frames a second or better: if the machine cannot hold that, use a lighter stage */
  adapt() {
    const f = this.frames.slice(-60).sort((a, b) => a - b);
    if (f.length < 30) return;
    const med = f[Math.floor(f.length / 2)];
    if (med <= 36 || this.level >= 3) return;
    this.level++;
    if (this.level === 1) { for (const c of this.ctls) { try { c.setLayer("trails", false); } catch (e) { /* ignore */ } } }
    else if (this.level === 2) this.skip = true;
    else { this.speed = 900; for (const c of this.ctls) { try { c.setSpeed(900); } catch (e) { /* ignore */ } } }
    this.frames = [];
  },
  stats() {
    const q = (a, p) => { const s = a.slice().sort((x, y) => x - y); return s.length ? s[Math.min(s.length - 1, Math.floor(p * s.length))] : 0; };
    return { level: this.level, frames: this.frames.length, p50: q(this.frames, 0.5), p95: q(this.frames, 0.95),
      p99: q(this.frames, 0.99), renderP50: q(this.renders, 0.5), renderP95: q(this.renders, 0.95),
      fps: this.frames.length ? 1000 / (this.frames.reduce((a, b) => a + b, 0) / this.frames.length) : 0,
      loop: this.loopId, running: this.running, t: this.t, paused: this.userPaused, inView: this.inView };
  },
  /* proof chips: numbers read from the shipped stories' own goal_summary, never typed here.
   * goal_summary sits near the top of a story file, so only its first bytes are read. */
  async summary(id) {
    if (this.loaded[id]) return this.loaded[id].goal_summary || null;
    const r = await fetch("/api/v4/stories/" + encodeURIComponent(id));
    if (!r.ok) return null;
    if (!r.body || !r.body.getReader || typeof TextDecoder === "undefined") return (await r.json()).goal_summary || null;
    const rd = r.body.getReader(), dec = new TextDecoder();
    let txt = "", ended = false;
    try {
      while (txt.length < 600000) {
        const { done, value } = await rd.read();
        if (done) { ended = true; break; }
        txt += dec.decode(value, { stream: true });
        const gs = this.objectAfter(txt, "\"goal_summary\":");
        if (gs) return gs;
      }
    } finally { if (!ended) { try { rd.cancel(); } catch (e) { /* ignore */ } } }
    if (ended) { try { return JSON.parse(txt).goal_summary || null; } catch (e) { return null; } }
    return ((await this.bundle(id)).goal_summary) || null;
  },
  /* the JSON object that follows `key` in a (possibly partial) text, or null until it is complete */
  objectAfter(txt, key) {
    const k = txt.indexOf(key);
    if (k < 0) return null;
    const s = txt.indexOf("{", k + key.length);
    if (s < 0) return null;
    let depth = 0, str = false;
    for (let i = s; i < txt.length; i++) {
      const c = txt[i];
      if (str) { if (c === "\\") i++; else if (c === "\"") str = false; continue; }
      if (c === "\"") str = true;
      else if (c === "{") depth++;
      else if (c === "}" && --depth === 0) { try { return JSON.parse(txt.slice(s, i + 1)); } catch (e) { return null; } }
    }
    return null;
  },
  async loadProof(ids) {
    const box = $("hero-proof");
    if (!box) return;
    const want = this.PROOF.filter((id) => ids.indexOf(id) >= 0).slice(0, 4);
    const skels = Array.from(box.querySelectorAll(".proof-skel"));
    /* each chip replaces its own placeholder (same size), so nothing on the page moves */
    await Promise.all(want.map((id, i) => this.summary(id).then((gs) => {
      if (!gs || !gs.claim || !skels[i]) return;
      skels[i].replaceWith(this.chip(id, gs));
      skels[i] = null;
      /* the number of test days in the hero sentence comes from the same data, never from the page */
      const d = $("hero-days"), cl = $("hero-days-clause");
      if (gs.days && d && cl && cl.hidden) { d.textContent = String(gs.days); cl.hidden = false; }
    }).catch(() => { /* this chip stays out */ })));
    box.querySelectorAll(".proof-skel").forEach((e) => e.remove());
  },
  chip(id, gs) {
    const claim = String(gs.claim);
    const m = /\(([\u2212+-]?\d+%)\)/.exec(claim);
    const pct = m ? m[1] : "";
    const label = claim.split(":")[0];
    const fig = ((/: (.+?) \(/.exec(claim)) || [])[1] || "";
    const a = document.createElement("a");
    a.className = "proof-chip";
    a.href = "#compare?story=" + encodeURIComponent(id);
    a.setAttribute("data-story", id);
    a.innerHTML = "<b>" + esc(pct) + "</b><span>" + esc(label) + "</span><small>" +
      (fig ? esc(fig.replace(" -> ", " \u2192 ")) + " &middot; " : "") +
      "better on " + esc(String(gs.better_days)) + " of " + esc(String(gs.days)) + " test days</small>";
    return a;
  }
};
window.FloorHero = HeroPage;

/* ---------------- owner screens: the friendly layer ----------------
 * Look only: owner.js draws every screen and keeps every rule. After each drawing this marks the one press that
 * moves the owner on (data-fl-primary, the strongest look), fills the step bar from the step the owner came from,
 * lets a check draw itself once when something newly passes, fades a new step in, and says a problem that has a
 * fix at the top of the screen with one press that goes to the fix. */
const OwnerPolish = {
  mo: null, root: null, step: 0, fill: 0, keys: new Set(), enterTimer: 0, hu: null, huInfo: null,
  PRIMARY: [".fl-heads-up button",
    "#owner-sim-failed [data-fit-fix]", "#owner-sim-failed #owner-try-again",
    "#owner-needs-build [data-fit-fix]", "#owner-needs-build #owner-try-again", "#owner-needs-build #owner-simulate",
    "#owner-blocked-acts button", "#owner-go-on button", "#owner-screen > .owner-controls #owner-recheck",
    "#owner-door-host [data-le-use]", "#owner-door-host .door-questions button[data-fl-save]",
    "#owner-confirm-yes", "#owner-setup-floor", "#owner-see-day", "#owner-build",
    "#owner-better-card [data-act]", "#owner-better-go", "#owner-current-go-btn",
    "#ask-blockers button", "#lines-confirm", "#ask-improve", "#no-ask-now", "#ask-try-again",
    "#watch-new", "#play-present"],
  /* the front door's little picker, pushing a cart with a box (the hero drawing's own shapes) */
  WALKER: '<svg viewBox="-12 -62 64 64" focusable="false"><g class="fl-picker walking"><g class="fl-bob">' +
    '<g class="fl-leg fl-leg-b"><rect x="-4.5" y="-19" width="5.5" height="18" rx="2.6" fill="#3b3550"/><rect x="-5" y="-4" width="8" height="4" rx="2" fill="#26233a"/></g>' +
    '<g class="fl-leg fl-leg-a"><rect x="0.5" y="-19" width="5.5" height="18" rx="2.6" fill="#4a4363"/><rect x="0" y="-4" width="8" height="4" rx="2" fill="#26233a"/></g>' +
    '<rect x="-8" y="-42" width="17" height="25" rx="7" fill="#5cc8a1"/><circle cx="0.5" cy="-51" r="8.6" fill="#f2c29b"/>' +
    '<path d="M-8.1 -51.5 A8.6 8.6 0 0 1 9.1 -51.5 Q4 -55.5 0.5 -54.5 Q-4 -54 -8.1 -51.5 Z" fill="#4a2f23"/><circle cx="5" cy="-50" r="1.25" fill="#26233a"/>' +
    '<rect x="24" y="-41" width="12" height="11" rx="3" fill="#ffc94d"/>' +
    '<line x1="15" y1="-37" x2="18" y2="-12" stroke="#6b6580" stroke-width="2.6" stroke-linecap="round"/>' +
    '<rect x="18" y="-32" width="28" height="19" rx="4.5" fill="#fff" stroke="#ff7a59" stroke-width="2.6"/>' +
    '<line x1="18" y1="-11" x2="46" y2="-11" stroke="#6b6580" stroke-width="2.6" stroke-linecap="round"/>' +
    '<circle cx="23" cy="-5" r="5" fill="#3b3550"/><circle cx="41" cy="-5" r="5" fill="#3b3550"/>' +
    '<line x1="2.5" y1="-36" x2="15" y2="-33" stroke="#f2c29b" stroke-width="4.2" stroke-linecap="round"/></g></g></svg>',
  reduced() { try { return matchMedia("(prefers-reduced-motion: reduce)").matches; } catch (e) { return false; } },
  start() {
    const root = $("owner-root");
    if (!root || this.mo || typeof MutationObserver === "undefined") return;
    this.root = root;
    this.mo = new MutationObserver((recs) => {
      for (const r of recs) {
        const moved = Array.from(r.addedNodes).concat(Array.from(r.removedNodes));
        if (moved.length && moved.every((n) => n === this.hu)) continue;
        const t = r.target && r.target.nodeType === 1 ? r.target : (r.target && r.target.parentElement);
        if (t && t.closest && t.closest(".owner-bar, #owner-stage, .fl-heads-up, #owner-wait-stage, #owner-wait-time, .mc-block, #muse-live, #owner-wait-steps, #owner-wait-live")) continue;
        this.polish();
        return;
      }
    });
    this.mo.observe(root, { childList: true, subtree: true });
    /* a box the owner ticks draws its check; boxes drawn already ticked stay still */
    root.addEventListener("change", (e) => {
      const t = e.target;
      if (t && t.matches && t.matches('input[type="checkbox"]')) t.removeAttribute("data-fl-static");
    });
    this.polish();
  },
  polish() {
    const root = this.root;
    if (!root) return;
    const st = root.querySelector(".owner-stepper");
    if (st && !st.hasAttribute("data-fl-done")) this.stepper(st);
    const seen = new Set();
    const mark = (el, key) => {
      seen.add(key);
      if (el.hasAttribute("data-fl-key")) return;
      el.setAttribute("data-fl-key", key);
      if (!this.keys.has(key) && !this.reduced()) el.setAttribute("data-fl-fresh", "");
    };
    root.querySelectorAll("[data-check-group]").forEach((b) => {
      const txt = b.textContent || "";
      const state = /—\s*done/.test(txt) ? "done" : (b.classList.contains("amber-check") ? "check" : "todo");
      b.setAttribute("data-fl-state", state);
      if (state === "done") mark(b, "check:" + b.getAttribute("data-check-group"));
    });
    root.querySelectorAll(".gate-badge").forEach((g) => {
      const m = /gate-([a-z_]+)/.exec(g.className);
      if (m) mark(g, "gate:" + m[1]);
    });
    const cc = root.querySelector("#owner-confirm-card");
    if (cc) mark(cc, "confirm");
    root.querySelectorAll('input[type="checkbox"]:not([data-fl-seen])').forEach((c) => {
      c.setAttribute("data-fl-seen", "");
      if (c.checked) c.setAttribute("data-fl-static", "");
    });
    root.querySelectorAll("#owner-door-host .door-questions button:not([data-fl-save])").forEach((b) => {
      if ((b.textContent || "").trim() === "Save answers") b.setAttribute("data-fl-save", "");
    });
    const wait = root.querySelector("#owner-waiting");
    if (wait && !wait.querySelector(".fl-busy")) {
      const h3 = wait.querySelector("h3");
      const b = document.createElement("div");
      b.className = "fl-busy";
      b.setAttribute("aria-hidden", "true");
      b.innerHTML = '<span class="fl-busy-walker">' + this.WALKER + "</span>";
      if (h3) h3.insertAdjacentElement("afterend", b);
    }
    this.keys = seen;
    this.headsUp();
    this.primary();
  },
  stepper(st) {
    st.setAttribute("data-fl-done", "");
    const act = st.querySelector(".owner-step.active");
    const n = act ? (parseInt(act.getAttribute("data-screen"), 10) || 1) : 1;
    st.querySelectorAll(".owner-step").forEach((b) => {
      const i = parseInt(b.getAttribute("data-screen"), 10) || 0;
      b.setAttribute("data-fl-pos", i < n ? "done" : (i === n ? "now" : "todo"));
    });
    const to = (n - 1) / 4, from = this.fill;
    st.style.setProperty("--fl-fill", String(to));
    if (from !== to && !this.reduced() && st.animate) {
      try {
        st.animate([{ transform: "scaleX(" + from + ")" }, { transform: "scaleX(" + to + ")" }],
          { duration: 750, easing: "cubic-bezier(0.22, 1, 0.36, 1)", pseudoElement: "::after" });
      } catch (e) { /* an older browser: the bar just shows the new step */ }
    }
    this.fill = to;
    this.root.setAttribute("data-fl-step", String(n));
    if (n !== this.step) {
      this.step = n;
      if (!this.reduced()) {
        this.root.setAttribute("data-fl-enter", "");
        clearTimeout(this.enterTimer);
        this.enterTimer = setTimeout(() => this.root.removeAttribute("data-fl-enter"), 800);
      }
    }
  },
  /* the strongest look goes to one press: the first of the list that is on the page and can be pressed */
  primary() {
    const root = this.root;
    let pick = null;
    for (const sel of this.PRIMARY) {
      for (const el of root.querySelectorAll(sel)) {
        if (el.disabled || !el.getClientRects().length) continue;
        pick = el;
        break;
      }
      if (pick) break;
    }
    root.querySelectorAll("[data-fl-primary]").forEach((el) => { if (el !== pick) el.removeAttribute("data-fl-primary"); });
    if (pick && !pick.hasAttribute("data-fl-primary")) pick.setAttribute("data-fl-primary", "");
  },
  /* a problem whose fix sits far down the screen is said at the top, with a press that goes to the fix (step 2's
   * failed model check: its numbers and buttons are below the day; step 1's stops already sit in the row at the top) */
  headsUp() {
    const root = this.root, scr = root.querySelector("#owner-screen");
    let info = null;
    if (scr && !root.querySelector("#owner-blocked") && !scr.querySelector("#owner-sim-failed, #owner-stale, #owner-waiting")) {
      if (this.step === 2 && scr.querySelector("#owner-model-card .gate-failed") && scr.querySelector("#owner-better-blocked")) {
        /* the card says what the model check says (its own sentence, and the stopwatch line when it has one) and
         * its one press is the model card's first button: same label, same act (no path of its own) */
        const card = scr.querySelector("#owner-model-card");
        const why = Array.from(card.querySelectorAll(".owner-cal-line"))
          .map((p) => (p.textContent || "").trim()).filter((t) => t.indexOf("✗") >= 0).slice(0, 2);
        const part = (sel) => { const e = card.querySelector(sel); return e ? (e.textContent || "").trim() : ""; };
        const btn = card.querySelector(".owner-controls button");
        info = { key: "failed", title: "Your numbers do not fit this floor yet",
          text: [part("#owner-cal-sentence"), part("#owner-sw-short")].filter(Boolean).join(" "),
          why: why, press: true,
          label: btn ? (btn.textContent || "").trim() : "", act: btn ? (btn.getAttribute("data-act") || "") : "",
          go: () => scr.querySelector("#owner-model-card .owner-controls button") };
      }
    }
    if (!info) {
      if (this.hu && this.hu.parentNode) this.hu.parentNode.removeChild(this.hu);
      if (this.hu) this.hu.removeAttribute("data-fl-seen");
      this.huInfo = null;
      return;
    }
    if (!this.hu) {
      const d = document.createElement("div");
      d.className = "fl-heads-up";
      d.innerHTML = '<span class="fl-heads-up-ico" aria-hidden="true"></span><div class="fl-heads-up-text">' +
        '<span class="gate-badge gate-failed">does not fit yet</span><b></b><span class="fl-heads-up-body"></span>' +
        '<div class="fl-heads-up-why"></div></div><button type="button"></button>';
      d.querySelector("button").addEventListener("click", () => {
        const inf = this.huInfo;
        const t = inf && inf.go ? inf.go() : null;
        if (!t) return;
        if (inf.press && t.click) { t.click(); return; }
        try { t.scrollIntoView({ block: "center" }); if (t.focus) t.focus(); } catch (e) { /* ignore */ }
      });
      this.hu = d;
    }
    const d = this.hu;
    const sig = info.key + "|" + info.title + "|" + info.text + "|" + info.why.join("|") + "|" + (info.label || "") + "|" + (info.act || "");
    if (d.getAttribute("data-fl-sig") !== sig) {
      d.setAttribute("data-fl-sig", sig);
      d.querySelector("b").textContent = info.title;
      d.querySelector(".fl-heads-up-body").textContent = info.text;
      const pb = d.querySelector("button");
      pb.textContent = info.label || "";
      pb.hidden = !info.label;
      const w = d.querySelector(".fl-heads-up-why");
      w.innerHTML = "";
      info.why.forEach((t) => { const i = document.createElement("i"); i.textContent = t; w.appendChild(i); });
      w.hidden = !info.why.length;
    }
    this.huInfo = info;
    if (d.parentNode !== root || d.nextSibling !== scr) root.insertBefore(d, scr);
    if (!d.hasAttribute("data-fl-seen")) setTimeout(() => { if (this.hu) this.hu.setAttribute("data-fl-seen", ""); }, 700);
  }
};
window.OwnerPolish = OwnerPolish;

/* ---------------- tabs ---------------- */
/* the bare URL is the front door; the old screens stay reachable by their own hash, for developers only */
const TABS = ["hero", "owner", "compare", "present", "lab", "floor", "evolution", "results", "about",
  "dc-floor", "dc-rehearsal", "dc-playbooks", "dc-data"];
const OWNER_TABS = ["owner", "present"];
const LIGHT_TABS = ["hero", "compare"];
function currentTab() {
  const h = (location.hash || "").slice(1).split("?")[0];
  return TABS.includes(h) ? h : "hero";
}
/* The stage's look follows the page: light on the front door, the owner screens and Compare; dark on Present and the
 * developer screens, whose pages are dark. Switched before the page shows, so its stages draw in the right one. */
const STAGE_LIGHT_TABS = ["hero", "owner", "compare"];
function stageThemeFor(name) {
  try {
    if (!window.OpsStory || typeof OpsStory.setTheme !== "function") return;
    const want = STAGE_LIGHT_TABS.includes(name) ? "light" : "dark";
    if (typeof OpsStory.getTheme !== "function" || OpsStory.getTheme() !== want) OpsStory.setTheme(want);
  } catch (e) { /* ignore */ }
}
function showTab(name) {
  stageThemeFor(name);
  document.body.setAttribute("data-page", name);
  if (name === "hero") HeroPage.onShow(); else HeroPage.onHide();
  for (const t of TABS) {
    const sec = $("tab-" + t);
    if (sec) sec.classList.toggle("hidden", t !== name);
    const link = document.querySelector(`nav.tabs a[data-tab="${t}"]`);
    if (link) link.classList.toggle("active", t === name);
  }
  if (name === "owner" && window.OwnerFlow && typeof window.OwnerFlow.onShow === "function") { try { window.OwnerFlow.onShow(); } catch (e) { /* ignore */ } }
  if (name === "compare" && window.FloorCompare && typeof window.FloorCompare.onShow === "function") { try { window.FloorCompare.onShow(); } catch (e) { /* ignore */ } }
  if (name === "present" && window.OwnerFlow && typeof window.OwnerFlow.onShow === "function") { try { window.OwnerFlow.onShow(); } catch (e) { /* ignore */ } }
  if (name === "lab" && window.LabTab && typeof window.LabTab.onShow === "function") LabTab.onShow();
  if (name === "floor") FloorTab.onShow();
  if (name === "evolution") EvoTab.onShow();
  if (name === "results") ResultsTab.onShow();
  if (name === "about") AboutTab.onShow();
  if (name === "dc-floor") DCFloorTab.onShow();
  if (name === "dc-rehearsal") DCRehearsalTab.onShow();
  if (name === "dc-playbooks") DCPlaybooksTab.onShow();
  if (name === "dc-data") DCDataTab.onShow();
}
/* the home and Compare pages show at once; the owner screens and the developer screens start
 * their own code the first time they are opened */
const Boot = { owner: null, dev: null };
function routeNow() {
  const name = currentTab();
  if (LIGHT_TABS.includes(name)) { showTab(name); return; }
  const need = OWNER_TABS.includes(name) ? Boot.ownerStart() : Boot.devStart();
  need.then(() => { if (currentTab() === name) showTab(name); });
}
window.addEventListener("hashchange", routeNow);

/* ---------------- shared state ---------------- */
const Studio = {
  meta: null, policies: [],
  async ensureMeta() {
    if (!this.meta) {
      this.meta = await getJSON("/api/meta");
      this.policies = (await getJSON("/api/policies")).policies || [];
    }
    return this.meta;
  },
  policyLabel(id) {
    const p = this.policies.find((q) => q.id === id);
    return p ? p.label : id;
  },
};

/* ================= FLOOR TAB ================= */
const FloorTab = {
  ready: false, raced: false, ctl: null,
  async init() {
    await Studio.ensureMeta();
    const meta = Studio.meta;
    const fam = $("f-family");
    fam.innerHTML = meta.families.map((f) => `<option>${esc(f)}</option>`).join("");
    fam.value = "surge";
    const st = $("f-stations");
    st.innerHTML = meta.stations.map((s) =>
      `<label data-k="${esc(s.id)}"><input type="checkbox" value="${esc(s.id)}">${esc(s.id)}</label>`).join("");
    const wk = $("f-workers");
    wk.innerHTML = meta.workers.map((w) =>
      `<label data-k="${esc(w.id)}" title="pick ${w.pick_speed}, pack ${w.pack_speed}"><input type="checkbox" value="${esc(w.id)}">${esc(w.id)}</label>`).join("");
    st.addEventListener("change", () => paintChips(st));
    wk.addEventListener("change", () => paintChips(wk));
    const pol = $("f-policies");
    const opts = Studio.policies.map((p) =>
      `<option value="${esc(p.id)}">${esc(p.label)}${p.dev_reward != null ? ` [${fmt(p.dev_reward)}]` : ""}</option>`).join("");
    let defEvo = "main/llm_iterative/seed0";
    if (!Studio.policies.some((p) => p.id === defEvo)) {
      const ev = Studio.policies.find((p) => p.kind === "evolved");
      defEvo = ev ? ev.id : "edf";
    }
    pol.innerHTML = [0, 1, 2].map((i) =>
      `<label>Policy ${i + 1}<select id="f-pol${i}"><option value="">(none)</option>${opts}</select></label>`).join("");
    $("f-pol0").value = "template";
    $("f-pol1").value = defEvo;
    $("f-demand").addEventListener("input", (e) => { $("f-demand-val").textContent = Number(e.target.value).toFixed(2); });
    $("f-run").addEventListener("click", () => this.run());
    const layout = document.querySelector(".floor-layout");
    const setCollapsed = (yes) => {
      layout.classList.toggle("collapsed", yes);
      $("f-expand").classList.toggle("hidden", !yes);
    };
    $("f-collapse").addEventListener("click", () => setCollapsed(true));
    $("f-expand").addEventListener("click", () => setCollapsed(false));
    this.ready = true;
  },
  onShow() { if (this.ready && !this.raced) this.run(); },
  collect() {
    const checked = (id) => [...$(id).querySelectorAll("input:checked")].map((c) => c.value);
    const policies = [$("f-pol0").value, $("f-pol1").value, $("f-pol2").value].filter(Boolean);
    return {
      scenario: {
        family: $("f-family").value,
        seed: Math.max(0, Math.min(99999, parseInt($("f-seed").value || "103", 10))),
        demand: Math.max(0.6, Math.min(1.4, parseFloat($("f-demand").value || "1"))),
        remove_stations: checked("f-stations"),
        absent_workers: checked("f-workers"),
      },
      policies,
    };
  },
  async run(custom) {
    if (!this.ready) return;
    const req = custom || this.collect();
    if (!req.policies.length) { $("f-status").textContent = "Pick at least one policy."; return; }
    $("f-run").disabled = true;
    $("race-empty").classList.add("hidden");
    $("race-table").classList.add("hidden");
    $("race-mount").classList.add("hidden");
    $("race-loading").classList.remove("hidden");
    $("f-status").textContent = "Simulating…";
    if (this.ctl) { try { this.ctl.destroy(); } catch (e) { /* ignore */ } this.ctl = null; }
    try {
      const data = await postJSON("/api/simulate", req);
      $("race-loading").classList.add("hidden");
      $("race-mount").classList.remove("hidden");
      this.mountRace($("race-mount"), data.payloads);
      this.renderMetrics(data.payloads);
      const n = data.payloads.length;
      $("f-status").textContent = data.cached
        ? `Done (cached) — ${n} polic${n > 1 ? "ies" : "y"} on ${esc(data.payloads[0].scenario)}.`
        : `Done — ${n} polic${n > 1 ? "ies" : "y"} on ${data.payloads[0].scenario}.`;
      $("f-status").innerHTML = $("f-status").textContent;
      this.raced = true;
    } catch (e) {
      $("race-loading").classList.add("hidden");
      $("race-empty").classList.remove("hidden");
      $("f-status").textContent = `Failed: ${e.message}`;
    }
    $("f-run").disabled = false;
  },
  mountRace(container, payloads, autoplay) {
    container.innerHTML = "";
    const q = qsParams();
    const engine = (window.OpsFloor && typeof window.OpsFloor.mount === "function")
      ? window.OpsFloor : StudioFloor;
    const wantPlay = hasPlayParam() ? !!q.play : autoplay !== false;
    try {
      this.ctl = engine.mount(container, payloads, { t: q.t, play: wantPlay, speed: q.speed });
      if (wantPlay) { try { this.ctl.play(); } catch (e) { /* ignore */ } }
    } catch (e) {
      this.ctl = StudioFloor.mount(container, payloads, { t: q.t, play: wantPlay, speed: q.speed });
      if (wantPlay) { try { this.ctl.play(); } catch (e2) { /* ignore */ } }
    }
  },
  renderMetrics(payloads) {
    const rows = [
      ["reward", (p) => fmt(p.reward)],
      ["weighted on-time", (p) => fmt(p.metrics.weighted_on_time_rate)],
      ["on-time rate", (p) => fmt(p.metrics.on_time_rate)],
      ["done", (p) => fmtInt(p.metrics.n_done)],
      ["late", (p) => fmtInt(p.metrics.n_late)],
      ["unfinished", (p) => fmtInt(p.metrics.n_unfinished)],
      ["overtime ratio", (p) => fmt(p.metrics.overtime_ratio)],
      ["operating cost", (p) => fmt(p.metrics.operating_cost, 1)],
    ];
    let html = `<thead><tr><th>metric</th>${payloads.map((p) => `<th>${esc(p.label)}</th>`).join("")}</tr></thead><tbody>`;
    for (const [name, fn] of rows) {
      html += `<tr><td>${esc(name)}</td>${payloads.map((p) => `<td>${esc(fn(p))}</td>`).join("")}</tr>`;
    }
    $("race-metrics").innerHTML = html + "</tbody>";
    // Highlight the best reward column.
    let best = 0;
    payloads.forEach((p, i) => { if (p.reward > payloads[best].reward) best = i; });
    const tbl = $("race-metrics");
    [...tbl.rows].forEach((row) => {
      if (row.cells[best + 1]) row.cells[best + 1].classList.add("best");
    });
    $("race-table").classList.remove("hidden");
  },
};

function paintChips(box) {
  box.querySelectorAll("label").forEach((l) => {
    l.classList.toggle("on", l.querySelector("input").checked);
  });
}

/* ================= STUDIOFLOOR FALLBACK ENGINE =================
   Same OpsFloor.mount API (UI_SPEC 3). Canvas floors raced in lockstep on
   one shared clock; positions interpolate from task start/end times. */
const StudioFloor = (() => {
  const SPEEDS = [1, 5, 15, 30, 60];
  // Same visual language as the OpsFloor canvas (floor.js): green/amber/red
  // are reserved for order urgency; workers are blue/teal/violet rounded
  // squares with a role letter (P picker, K packer, F flex).
  const KIND_COLOR = { picker: "#3b82f6", packer: "#2dd4bf", flex: "#a78bfa" };
  const KIND_LETTER = { picker: "P", packer: "K", flex: "F" };
  const ZONE_X = [0.06, 0.38, 0.70];

  function clockStr(t) {
    const total = 8 * 60 + Math.floor(t);
    const h = String(Math.floor(total / 60) % 24).padStart(2, "0");
    const m = String(total % 60).padStart(2, "0");
    return `${h}:${m}`;
  }
  function urgencyColor(due, t) {
    // Orders only: green = slack > 60 min, amber = due within 60 min, red = late.
    const slack = due - t;
    if (slack <= 0) return "#f87171";
    if (slack <= 60) return "#fbbf24";
    return "#34d399";
  }

  function prep(p) {
    // Index tasks per worker and orders for fast per-frame lookup.
    const byWorker = p.workers.map(() => ({ picks: [], packs: [] }));
    p.picks.forEach((pk, i) => { byWorker[pk[0]].picks.push(i); });
    p.packs.forEach((pk, i) => { byWorker[pk[0]].packs.push(i); });
    const orderInfo = new Map();
    for (const o of p.orders) orderInfo.set(o[0], { arrival: o[1], due: o[2], zone: o[3], express: o[4] });
    // Absent intervals per worker from disruptions.
    const absent = p.workers.map(() => []);
    for (const [t, kind, tgt] of p.disruptions) {
      if (kind === "worker_leave") absent[tgt].push([t, Infinity]);
      else if (kind === "worker_return") {
        const arr = absent[tgt];
        for (let i = arr.length - 1; i >= 0; i--) {
          if (arr[i][1] === Infinity) { arr[i][1] = t; break; }
        }
      }
    }
    const isAbsent = (wi, t) => absent[wi].some(([a, b]) => t >= a && t < b);
    const downAt = (si, t) => {
      let down = false;
      for (const [dt, kind, tgt] of p.disruptions) {
        if (dt > t) break;
        if (tgt !== si) continue;
        if (kind === "station_down") down = true;
        else if (kind === "station_up") down = false;
      }
      return down;
    };
    // Demand-surge minutes: arrivals in trailing 30 min above 1.5x the
    // shift-average rate (same rule as the OpsFloor engine).
    const per = new Array(p.horizon + 1).fill(0);
    for (const o of p.orders) { const m = Math.min(p.horizon, Math.floor(o[1])); per[m]++; }
    const shiftLen = p.shift_end || p.horizon;
    const avg = p.orders.length / Math.max(1, shiftLen);
    const surge = per.map((_, m) => {
      let s = 0;
      for (let k = Math.max(0, m - 29); k <= m; k++) s += per[k];
      return s > 1.5 * 30 * avg;
    });
    return { byWorker, orderInfo, isAbsent, downAt, surge };
  }

  function orderState(p, pre, oid, t) {
    // Returns {where, wi, zi, si} derived from task lists alone.
    const info = pre.orderInfo.get(oid);
    if (!info || t < info.arrival) return null;
    let cur = { where: "zone", zi: info.zone };
    for (const pi of p.picks) {
      if (pi[4].includes(oid)) {
        if (t < pi[1]) return cur;
        if (t <= pi[2]) return { where: "pick", wi: pi[0], zi: pi[3] };
        cur = { where: "buffer" };
      }
    }
    for (const pk of p.packs) {
      if (pk[4] === oid) {
        if (t < pk[1]) return cur;
        if (t <= pk[2]) return { where: "pack", wi: pk[0], si: pk[3] };
        cur = pk[5] === 1 ? { where: "dock-ok" } : pk[5] === 0 ? { where: "dock-late" } : { where: "buffer" };
      }
    }
    return cur;
  }

  // Faster path: precompute per-order task refs once.
  function indexOrders(p) {
    const pickOf = new Map(), packOf = new Map();
    p.picks.forEach((pk, i) => pk[4].forEach((oid) => {
      if (!pickOf.has(oid)) pickOf.set(oid, []);
      pickOf.get(oid).push(i);
    }));
    p.packs.forEach((pk, i) => {
      if (!packOf.has(pk[4])) packOf.set(pk[4], []);
      packOf.get(pk[4]).push(i);
    });
    return { pickOf, packOf };
  }

  function stateOf(p, idx, pre, oid, t) {
    const info = pre.orderInfo.get(oid);
    if (!info || t < info.arrival) return null;
    let cur = { where: "zone", zi: info.zone };
    const pks = idx.pickOf.get(oid) || [];
    for (const i of pks) {
      const pk = p.picks[i];
      if (t < pk[1]) return cur;
      if (t <= pk[2]) return { where: "pick", wi: pk[0], zi: pk[3], frac: (t - pk[1]) / Math.max(1e-6, pk[2] - pk[1]) };
      cur = { where: "buffer" };
    }
    const qks = idx.packOf.get(oid) || [];
    for (const i of qks) {
      const pk = p.packs[i];
      if (t < pk[1]) return cur;
      if (t <= pk[2]) {
        return { where: "pack", wi: pk[0], si: pk[3], frac: (t - pk[1]) / Math.max(1e-6, pk[2] - pk[1]) };
      }
      cur = pk[5] === 1 ? { where: "dock-ok" } : pk[5] === 0 ? { where: "dock-late" } : { where: "buffer" };
    }
    return cur;
  }

  function mount(container, payloads, opts = {}) {
    const o = Object.assign({ t: 0, play: false, speed: 15 }, opts);
    let t = Math.max(0, Math.min(payloads[0].horizon, o.t || 0));
    let speed = o.speed || 15, playing = !!o.play, raf = 0, last = 0;
    const listeners = { time: [] };
    const horizon = Math.max(...payloads.map((p) => p.horizon));
    const states = payloads.map((p) => ({ pre: prep(p), idx: indexOrders(p) }));

    container.innerHTML = "";
    const root = document.createElement("div");
    root.className = "sf-root";
    root.tabIndex = 0;
    const floorsEl = document.createElement("div");
    floorsEl.className = `sf-floors race${Math.min(3, payloads.length)}`;
    const floors = payloads.map((p, i) => {
      const d = document.createElement("div");
      d.className = "sf-floor";
      d.innerHTML = `<h3>${esc(p.label)} <span class="lead"></span></h3>
        <div class="sf-hud"></div><canvas class="floor" width="560" height="360"></canvas>`;
      floorsEl.appendChild(d);
      const Fl = { el: d, ctx: d.querySelector("canvas").getContext("2d"), hud: d.querySelector(".sf-hud"),
               lead: d.querySelector(".lead"), hover: [] };
      d.querySelector("canvas").addEventListener("mousemove", (e) => {
        const cv = e.currentTarget, r = cv.getBoundingClientRect();
        const lx = (e.clientX - r.left) * 560 / Math.max(1, r.width);
        const ly = (e.clientY - r.top) * 360 / Math.max(1, r.height);
        let tip = "";
        const hs = Fl.hover;
        for (let i = hs.length - 1; i >= 0; i--) {
          const h = hs[i];
          if (lx >= h.x && lx <= h.x + h.w && ly >= h.y && ly <= h.y + h.h) { tip = h.tip; break; }
        }
        cv.title = tip;
      });
      return Fl;
    });
    root.appendChild(floorsEl);
    const tl = document.createElement("div");
    tl.className = "sf-timeline";
    tl.innerHTML = `<div class="trow">
        <button class="pp" aria-label="Play or pause">⏸</button>
        <button class="bk" aria-label="Back 1 minute">−1</button>
        <button class="fw" aria-label="Forward 1 minute">+1</button>
        <input type="range" min="0" max="${horizon}" step="0.5" value="${t}" aria-label="Time scrubber">
        <span class="spds"></span><span class="clock"></span></div>
      <div class="sf-marks"></div>
      <div class="sf-legend">
        <span><i class="dot" style="background:#34d399"></i>green dot: slack &gt; 60m</span>
        <span><i class="dot" style="background:#fbbf24"></i>amber dot: due within 60m</span>
        <span><i class="dot" style="background:#f87171"></i>red dot: late order</span>
        <span><i class="dot" style="background:#34d399;border:2px solid #fff"></i>white ring: express</span>
        <span><i class="dot" style="background:#3b82f6;border-radius:3px">P</i>picker</span>
        <span><i class="dot" style="background:#2dd4bf;border-radius:3px">K</i>packer</span>
        <span><i class="dot" style="background:#a78bfa;border-radius:3px">F</i>flex</span>
        <span><i class="dot" style="background:#5b6f93;border-radius:3px">–</i>away</span>
        <span><i class="dot" style="background:#111c33;border:2px solid #8fa3c7;border-radius:3px"></i>neutral border: station idle/busy</span>
        <span><i class="dot" style="background:repeating-linear-gradient(45deg,#2a1420 0 2px,#f87171 2px 4px);border:2px solid #f87171;border-radius:3px"></i>red border: broken station</span>
        <span><i class="dot" style="background:#34d399;border-radius:2px"></i><i class="dot" style="background:#f87171;border-radius:2px"></i>dock square = 1 shipped order</span>
      </div>
      <div class="sf-helprow" style="margin-top:6px;display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap">
        <button class="sf-help" title="How to read the floor" style="padding:4px 10px;font-size:12px;cursor:pointer">? guide</button>
        <div class="sf-guide" hidden style="flex:1 1 280px;font-size:11px;line-height:1.5;border:1px solid var(--line);border-radius:6px;padding:8px 10px;background:var(--bg2)">
          <b>How to read the floor.</b> 1. Orders arrive at INBOUND. 2. Each waits as a dot in its zone.
          3. A worker (P/K/F square) carries it to the pack buffer. 4. A station packs it.
          5. A square flies to the outbound dock.<br>
          <b>Dots:</b> green slack &gt; 60 min, amber due within 60 min, red late, white ring = express.
          <b>Workers:</b> blue P picker, teal K packer, violet F flex, grey = away.
          <b>Stations:</b> neutral border = idle/busy (read the state text), red hatched = broken.
          <b>Dock squares:</b> green on time, red late. Hover anything for details.
        </div>
      </div>`;
    root.appendChild(tl);
    tl.querySelector(".sf-help").addEventListener("click", () => {
      const g = tl.querySelector(".sf-guide");
      g.hidden = !g.hidden;
    });
    container.appendChild(root);
    const scrub = tl.querySelector('input[type="range"]');
    const clockEl = tl.querySelector(".clock");
    const ppBtn = tl.querySelector(".pp");
    const spdBox = tl.querySelector(".spds");
    for (const s of SPEEDS) {
      const b = document.createElement("button");
      b.className = "spd" + (s === speed ? " on" : "");
      b.textContent = s + "×";
      b.addEventListener("click", () => setSpeed(s));
      spdBox.appendChild(b);
    }
    // Disruption markers from the first payload.
    const marks = tl.querySelector(".sf-marks");
    for (const [dt, kind] of payloads[0].disruptions) {
      const m = document.createElement("i");
      m.className = kind === "station_down" ? "sd" : kind === "station_up" ? "su"
        : kind === "worker_leave" ? "wl" : "wr";
      m.style.left = (100 * dt / horizon) + "%";
      m.title = `${kind} @ ${dt.toFixed(1)}`;
      marks.appendChild(m);
    }

    function setSpeed(s) {
      speed = s;
      spdBox.querySelectorAll(".spd").forEach((b) => b.classList.toggle("on", b.textContent === s + "×"));
    }
    function emit() { for (const f of listeners.time) { try { f(t); } catch (e) { /* ignore */ } } }

    // Layout anchors (canvas 560x360).
    const rr = (c, x, y, w, h, r) => {
      c.beginPath();
      c.moveTo(x + r, y);
      c.arcTo(x + w, y, x + w, y + h, r);
      c.arcTo(x + w, y + h, x, y + h, r);
      c.arcTo(x, y + h, x, y, r);
      c.arcTo(x, y, x + w, y, r);
      c.closePath();
    };
    const zonePos = (zi, k) => ({ x: 16 + zi * 136 + (k % 7) * 17, y: 78 + Math.floor(k / 7) * 12 });
    const bufPos = (k) => ({ x: 16 + (k % 20) * 19, y: 208 + Math.floor(k / 20) * 13 });
    const stationPos = (si) => ({ x: 70 + si * 130, y: 288 });
    const breakPos = (k) => ({ x: 430 + (k % 5) * 24, y: 336 + Math.floor(k / 5) * 24 });
    const dockPos = { x: 484, y: 90 };

    function workerTask(p, pre, wi, tt) {
      for (const i of pre.byWorker[wi].picks) {
        const pk = p.picks[i];
        if (tt >= pk[1] && tt <= pk[2]) return { kind: "pick", pk };
      }
      for (const i of pre.byWorker[wi].packs) {
        const pk = p.packs[i];
        if (tt >= pk[1] && tt <= pk[2]) return { kind: "pack", pk };
      }
      return null;
    }

    function drawFloor(fi) {
      const p = payloads[fi], st = states[fi], F = floors[fi];
      const ctx = F.ctx, W = 560, H = 360;
      ctx.clearRect(0, 0, W, H);
      ctx.fillStyle = "#fffdf9";
      ctx.fillRect(0, 0, W, H);
      const ot = t >= p.shift_end;
      if (ot) { ctx.fillStyle = "rgba(245,158,11,0.07)"; ctx.fillRect(0, 0, W, H); }
      if (st.pre.surge[Math.min(p.horizon, Math.floor(t))]) {
        ctx.fillStyle = "rgba(239,68,68,0.9)";
        ctx.font = "600 11px " + CFONT;
        ctx.fillText("⚡ DEMAND SURGE", 400, 16);
      }
      if (ot) {
        ctx.fillStyle = "rgba(245,158,11,0.95)";
        ctx.font = "600 11px " + CFONT;
        ctx.fillText("OVERTIME", 400, 30);
      }
      ctx.font = "600 11px " + CFONT;
      ctx.fillStyle = "#6a6680";
      ctx.fillText("INBOUND", 8, 16);
      ctx.font = "9px " + CFONT;
      ctx.fillStyle = "#8782a0";
      ctx.fillText("new orders arriving (last 30 min)", 8, 30);
      p.zones.forEach((z, zi) => {
        const zx = 8 + zi * 136;
        ctx.fillStyle = "#6a6680";
        ctx.font = "600 11px " + CFONT;
        ctx.fillText("ZONE " + z, zx + 8, 44);
        ctx.strokeStyle = "#dfd1c1";
        ctx.strokeRect(zx, 50, 128, 100);
        ctx.fillStyle = "#8782a0";
        ctx.font = "9px " + CFONT;
        ctx.fillText("waiting to be picked here", zx + 8, 60);
      });
      // Outbound dock gets its own column, clear of the zones.
      ctx.fillStyle = "#f6eee4";
      ctx.fillRect(416, 50, 136, 134);
      ctx.strokeStyle = "#dfd1c1"; ctx.strokeRect(416, 50, 136, 134);
      ctx.fillStyle = "#6a6680"; ctx.font = "600 11px " + CFONT;
      ctx.fillText("OUTBOUND DOCK", 422, 64);
      ctx.strokeStyle = "#dfd1c1";
      ctx.strokeRect(8, 192, 400, 58);
      ctx.fillStyle = "#6a6680"; ctx.font = "600 11px " + CFONT;
      ctx.fillText("PACK BUFFER \u2014 picked, waiting for a packing station", 14, 188);
      // Count states in one pass.
      const zoneDots = p.zones.map(() => []);
      const bufDots = [];
      let done = 0, okc = 0, latec = 0;
      for (const oo of p.orders) {
        const s = stateOf(p, st.idx, st.pre, oo[0], t);
        if (!s) continue;
        if (s.where === "zone") zoneDots[s.zi].push(oo[0]);
        else if (s.where === "buffer") bufDots.push(oo[0]);
        else if (s.where === "dock-ok") { done++; okc++; }
        else if (s.where === "dock-late") { done++; latec++; }
        else if (s.where === "pack") { /* on station, drawn below */ }
      }
      const MAXD = 35;
      zoneDots.forEach((arr, zi) => {
        const zx = 8 + zi * 136;
        arr.slice(0, MAXD).forEach((oid, k) => {
          const info = st.pre.orderInfo.get(oid);
          const q = zonePos(zi, k);
          ctx.beginPath();
          ctx.arc(q.x, q.y, 4.5, 0, 7);
          ctx.fillStyle = urgencyColor(info.due, t);
          ctx.fill();
          if (info.express) { ctx.lineWidth = 1.5; ctx.strokeStyle = "#fff"; ctx.stroke(); }
        });
        if (arr.length > MAXD) {
          ctx.fillStyle = "#26233a"; ctx.font = "10px " + CFONT;
          ctx.fillText("+" + (arr.length - MAXD), zx + 8, 146);
        }
        // Zone waiting count.
        ctx.fillStyle = "#26233a"; ctx.font = "600 10px " + CFONT;
        ctx.fillText(String(arr.length), zx + 104, 44);
      });
      bufDots.slice(0, 40).forEach((oid, k) => {
        const info = st.pre.orderInfo.get(oid);
        const q = bufPos(k);
        ctx.beginPath();
        ctx.arc(q.x, q.y, 4.5, 0, 7);
        ctx.fillStyle = urgencyColor(info.due, t);
        ctx.fill();
        if (info.express) { ctx.lineWidth = 1.5; ctx.strokeStyle = "#fff"; ctx.stroke(); }
      });
      if (bufDots.length > 40) {
        ctx.fillStyle = "#26233a"; ctx.font = "10px " + CFONT;
        ctx.fillText("+" + (bufDots.length - 40), 330, 244);
      }
      ctx.fillStyle = "#26233a"; ctx.font = "600 10px " + CFONT;
      ctx.fillText(String(bufDots.length), 384, 188);
      // Stations: neutral boxes; the state is text (idle / busy / DOWN),
      // never the fill color. A broken station gets a red hatch fill plus
      // a flashing red border, so "red border = broken" stays distinct
      // from "red dot = late order" (same treatment as floor.js).
      ctx.fillStyle = "#6a6680"; ctx.font = "9px " + CFONT;
      ctx.fillText("PACKING STATIONS \u2014 neutral border = idle/busy, red hatched = broken", 8, 261);
      const pulse = 0.5 + 0.5 * Math.sin(performance.now() / 280);
      F.hover.length = 0;
      p.stations.forEach((sn, si) => {
        const q = stationPos(si);
        const down = st.pre.downAt(si, t);
        let busy = false, frac = 0, busyOrder = -1;
        for (const pi of p.packs) {
          if (pi[3] === si && t >= pi[1] && t <= pi[2]) { busy = true; busyOrder = pi[4]; frac = (t - pi[1]) / Math.max(1e-6, pi[2] - pi[1]); break; }
        }
        const bx = q.x - 34, by = q.y - 22, bw = 68, bh = 40;
        ctx.fillStyle = down ? "#fde8e4" : "#f6eee4";
        rr(ctx, bx, by, bw, bh, 5); ctx.fill();
        if (down) {
          ctx.save();
          ctx.beginPath(); ctx.rect(bx, by, bw, bh); ctx.clip();
          ctx.strokeStyle = "rgba(248,113,113,0.45)"; ctx.lineWidth = 3;
          for (let hx = bx - bh; hx < bx + bw; hx += 12) {
            ctx.beginPath(); ctx.moveTo(hx, by + bh); ctx.lineTo(hx + bh, by); ctx.stroke();
          }
          ctx.restore();
        }
        ctx.lineWidth = down ? 2 + pulse : (busy ? 2 : 1);
        ctx.strokeStyle = down ? "#d92d2d" : "#6a6680";
        rr(ctx, bx, by, bw, bh, 5); ctx.stroke();
        ctx.lineWidth = 1;
        ctx.fillStyle = "#26233a"; ctx.font = "600 10px " + CFONT;
        ctx.fillText(sn.id, bx + 6, by + 14);
        ctx.font = "10px " + CFONT;
        ctx.fillStyle = down ? "#d92d2d" : "#8782a0";
        ctx.fillText(down ? "\u2715 DOWN" : (busy ? "\u25cf busy" : "\u25cb idle"), bx + 6, by + 28);
        if (busy && !down) {
          // Small ring tucked into the box's top-right corner, clear of the
          // station id (top-left) and the idle/busy state text (bottom-left).
          ctx.beginPath();
          ctx.arc(q.x + 25, by + 11, 6, -Math.PI / 2, -Math.PI / 2 + frac * Math.PI * 2);
          ctx.lineWidth = 3; ctx.strokeStyle = "#ffffff"; ctx.stroke(); ctx.lineWidth = 1;
        }
        F.hover.push({ x: bx, y: by, w: bw, h: bh,
          tip: "Packing station " + sn.id + " \u2014 " + (down ? "DOWN (broken). Red hatched border = broken station." : (busy ? "busy, packing order " + busyOrder + "." : "idle.")) });
      });
      // Dock counters and squares in the order colors (green on time,
      // red late), exactly as the legend says. The box itself is drawn
      // with the area subtitles, above, so it never covers the zones.
      ctx.font = "600 13px " + CFONT;
      ctx.fillStyle = "#1f9e6a"; ctx.fillText("✓" + okc, 424, 96);
      ctx.fillStyle = "#d92d2d"; ctx.fillText("✗" + latec, 492, 96);
      ctx.fillStyle = "#6a6680"; ctx.font = "10px " + CFONT;
      ctx.fillText("done " + done, 424, 114);
      ctx.fillStyle = "#8782a0"; ctx.font = "8px " + CFONT;
      ctx.fillText("shipped: 1 square = 1 order", 424, 128);
      ctx.fillText("(green on time, red late)", 424, 139);
      for (let sq = 0; sq < Math.min(okc, 8); sq++) {
        ctx.fillStyle = "#1f9e6a";
        ctx.fillRect(424 + (sq % 4) * 15, 144 + Math.floor(sq / 4) * 13, 12, 10);
      }
      for (let sq = 0; sq < Math.min(latec, 8); sq++) {
        ctx.fillStyle = "#d92d2d";
        ctx.fillRect(492 + (sq % 4) * 15, 144 + Math.floor(sq / 4) * 13, 12, 10);
      }
      if (okc > 8 || latec > 8) {
        ctx.fillStyle = "#26233a"; ctx.font = "9px " + CFONT;
        ctx.fillText("+" + Math.max(okc - 8, 0) + "/+" + Math.max(latec - 8, 0) + " more", 424, 178);
      }
      // Recent parcels flying to the dock: squares in the order colors
      // (green on time, red late), exactly as the legend says.
      for (const pk of p.packs) {
        const dt2 = t - pk[2];
        if (dt2 >= 0 && dt2 < 3 && pk[5] !== -1) {
          const a = stationPos(pk[3]), f = 1 - dt2 / 3;
          const x = a.x + (dockPos.x - a.x) * f, y = a.y + (dockPos.y - a.y) * f - 30 * Math.sin(f * Math.PI);
          ctx.fillStyle = pk[5] === 1 ? "#1f9e6a" : "#d92d2d";
          ctx.fillRect(x - 4, y - 3, 8, 6);
        }
      }
      // Workers: rounded squares with a role letter (P picker, K packer,
      // F flex) in the shared palette, never plain dots. Absent workers
      // stay on the floor, greyed with an "away" tag, instead of
      // disappearing. The carried batch dots use the order urgency colors.
      let crewK = 0;
      p.workers.forEach((w, wi) => {
        const absent = st.pre.isAbsent(wi, t);
        const task = absent ? null : workerTask(p, st.pre, wi, t);
        let x, y;
        if (!task) { const q = breakPos(crewK++); x = q.x; y = q.y; }
        else if (task.kind === "pack") {
          // Parked left of the station box with a clear gap, so the badge
          // and its W-id label never touch the station id/state text.
          const q = stationPos(task.pk[3]); x = q.x - 58; y = q.y;
        } else {
          const pk = task.pk, f = (t - pk[1]) / Math.max(1e-6, pk[2] - pk[1]);
          const zq = { x: 16 + pk[3] * 136 + 64, y: 104 };
          const bq = { x: 200, y: 222 };
          if (f < 0.25) { const g = f / 0.25; x = bq.x + (zq.x - bq.x) * g; y = bq.y + (zq.y - bq.y) * g; }
          else if (f > 0.75) { const g = (f - 0.75) / 0.25; x = zq.x + (bq.x - zq.x) * g; y = zq.y + (bq.y - zq.y) * g; }
          else { x = zq.x; y = zq.y; }
        }
        const color = absent ? "#8782a0" : (KIND_COLOR[w.kind] || "#a78bfa");
        const letter = absent ? "\u2014" : (KIND_LETTER[w.kind] || "?");
        ctx.save();
        if (absent) ctx.globalAlpha = 0.45;
        rr(ctx, x - 10, y - 10, 20, 20, 5);
        ctx.fillStyle = color; ctx.fill();
        ctx.lineWidth = 1; ctx.strokeStyle = "#f6eee4"; ctx.stroke();
        ctx.fillStyle = "#fff"; ctx.font = "600 10px " + CFONT; ctx.textAlign = "center";
        ctx.fillText(letter, x, y + 3.5);
        ctx.textAlign = "left";
        ctx.font = "7px " + CFONT;
        ctx.fillText(w.id, x - 9, y + 18);
        if (absent) {
          ctx.fillStyle = "#6a6680"; ctx.font = "600 7px " + CFONT; ctx.textAlign = "center";
          ctx.fillText("away", x, y + 26); ctx.textAlign = "left";
        }
        ctx.restore();
        if (!absent && task && task.kind === "pick") {
          const oids = task.pk[4] || [];
          oids.slice(0, 4).forEach((oid, b2) => {
            const info = st.pre.orderInfo.get(oid);
            if (!info) return;
            ctx.beginPath();
            ctx.arc(x - 12 + b2 * 8, y - 13, 3.2, 0, 7);
            ctx.fillStyle = urgencyColor(info.due, t);
            ctx.fill();
            if (info.express) { ctx.lineWidth = 1; ctx.strokeStyle = "#fff"; ctx.stroke(); }
          });
          if (oids.length > 4) { ctx.fillStyle = "#26233a"; ctx.font = "7px " + CFONT; ctx.fillText("+" + (oids.length - 4), x + 20, y - 10); }
        }
        const roleName = w.kind === "picker" ? "picker" : w.kind === "packer" ? "packer" : "flex worker";
        F.hover.push({ x: x - 10, y: y - 18, w: 20, h: 44,
          tip: roleName + " " + w.id + " (" + (KIND_LETTER[w.kind] || "?") + ") \u2014 " +
            (absent ? "away (off shift)." : !task ? "idle, waiting for work."
              : task.kind === "pick" ? "picking " + task.pk[4].length + " order(s)." : "packing at station " + p.stations[task.pk[3]].id + ".") });
      });
      ctx.fillStyle = "#6a6680"; ctx.font = "9px " + CFONT;
      ctx.fillText("CREW \u2014 idle workers wait here (P picker, K packer, F flex; grey = away)", 180, 320);
      F.hover.push({ x: 8, y: 0, w: 120, h: 30, tip: "Inbound \u2014 new orders arriving (last 30 min)." });
      p.zones.forEach((z, zi) => {
        F.hover.push({ x: 8 + zi * 136, y: 50, w: 128, h: 100,
          tip: "Zone " + z + " \u2014 orders waiting to be picked here. Each dot = 1 order (green slack > 60 min, amber due within 60 min, red late)." });
      });
      F.hover.push({ x: 8, y: 192, w: 400, h: 58,
        tip: "Pack buffer \u2014 picked, waiting for a packing station. Each dot = 1 order." });
      F.hover.push({ x: 416, y: 50, w: 136, h: 134,
        tip: "Outbound dock \u2014 shipped orders: each square = 1 order (green on time, red late)." });
      F.hover.push({ x: 170, y: 310, w: 380, h: 44,
        tip: "Crew \u2014 idle workers wait here. Rounded squares are workers (P picker, K packer, F flex); grey = away (off shift)." });
      // HUD.
      const mi = Math.min(p.horizon, Math.floor(t));
      const wNow = p.series.waiting[mi] || 0;
      const otc = p.series.on_time[mi] || 0, ltc = p.series.late[mi] || 0;
      const rate = (otc + ltc) > 0 ? 100 * otc / (otc + ltc) : 100;
      F.hud.innerHTML =
        `<span class="kpi">🕗 <b>${clockStr(t)}</b> t=${fmt(t, 1)}</span>` +
        `<span class="kpi">done <b>${done}</b></span>` +
        `<span class="kpi">on-time <b>${okc}</b></span>` +
        `<span class="kpi">late <b>${latec}</b></span>` +
        `<span class="kpi">waiting <b>${wNow}</b></span>` +
        `<span class="kpi">rate <b>${rate.toFixed(1)}%</b></span>` +
        `<span class="kpi">reward <b>${fmt(p.reward)}</b></span>` +
        (ot ? `<span class="kpi ot">OVERTIME</span>` : "");
      return { okc };
    }

    function frame(ts) {
      if (!playing) return;
      if (!last) last = ts;
      const dt = Math.min(0.25, (ts - last) / 1000);
      last = ts;
      t += dt * speed;
      if (t >= horizon) { t = horizon; pause(); }
      render();
      raf = requestAnimationFrame(frame);
    }
    function render() {
      const scores = payloads.map((_, fi) => drawFloor(fi));
      const top = Math.max(...scores.map((s) => s.okc));
      payloads.forEach((p, fi) => {
        const diff = top - scores[fi].okc;
        floors[fi].lead.textContent = diff === 0
          ? (payloads.length > 1 ? "leader ✓" : "") : `+${diff} on time behind`;
      });
      scrub.value = t;
      clockEl.textContent = `${clockStr(t)} (t=${t.toFixed(1)})`;
      emit();
    }
    function play() {
      if (playing) return;
      if (t >= horizon) t = 0;
      playing = true; last = 0;
      ppBtn.textContent = "⏸";
      raf = requestAnimationFrame(frame);
    }
    function pause() { playing = false; ppBtn.textContent = "▶"; }
    ppBtn.addEventListener("click", () => (playing ? pause() : play()));
    tl.querySelector(".bk").addEventListener("click", () => { pause(); t = Math.max(0, t - 1); render(); });
    tl.querySelector(".fw").addEventListener("click", () => { pause(); t = Math.min(horizon, t + 1); render(); });
    scrub.addEventListener("input", () => { t = parseFloat(scrub.value); render(); });
    root.addEventListener("keydown", (e) => {
      if (e.code === "Space") { e.preventDefault(); playing ? pause() : play(); }
      else if (e.key === "ArrowLeft") { pause(); t = Math.max(0, t - 1); render(); }
      else if (e.key === "ArrowRight") { pause(); t = Math.min(horizon, t + 1); render(); }
    });
    render();
    return {
      play, pause,
      seek(m) { t = Math.max(0, Math.min(horizon, m)); render(); },
      setSpeed, on(ev, fn) { if (listeners[ev]) listeners[ev].push(fn); },
      destroy() { playing = false; cancelAnimationFrame(raf); container.innerHTML = ""; },
    };
  }

  return { mount };
})();
/* ================= EVOLUTION TAB ================= */
const EvoTab = {
  started: false, shown: false, timer: null, current: null, detail: null,
  async init() {
    const runs = (await getJSON("/api/runs")).runs || [];
    const eRun = $("e-run");
    eRun.innerHTML = runs.map((r) => `<option>${esc(r.run)}</option>`).join("") || "<option>main</option>";
    if ([...eRun.options].some((o) => o.value === "main")) eRun.value = "main";
    eRun.addEventListener("change", () => this.fillMethods());
    $("e-method").addEventListener("change", () => this.fillSeeds());
    $("e-replay").addEventListener("click", () => this.load(true));
    $("e-watch").addEventListener("click", () => this.watchOnFloor());
    this.runs = runs;
    await this.fillMethods();
  },
  async fillMethods() {
    const run = this.runs.find((r) => r.run === $("e-run").value) || this.runs[0];
    const methods = run ? Object.keys(run.methods) : [];
    const em = $("e-method");
    em.innerHTML = methods.map((m) => `<option>${esc(m)}</option>`).join("");
    const pref = ["llm_iterative", "llm_best_of_n", "edf", "template"];
    for (const p of pref) if (methods.includes(p)) { em.value = p; break; }
    await this.fillSeeds();
  },
  async fillSeeds() {
    const run = this.runs.find((r) => r.run === $("e-run").value);
    const seeds = (run && run.methods[$("e-method").value]) || [];
    const es = $("e-seed");
    es.innerHTML = seeds.map((s) => `<option>${esc(s)}</option>`).join("");
    // Default seed: highest best (last best-so-far) dev reward.
    let bestSeed = seeds[0], bestR = -Infinity;
    for (const s of seeds) {
      try {
        const d = await getJSON(`/api/run/${$("e-run").value}/${$("e-method").value}/${s}`);
        const valid = d.candidates.filter((c) => c.ok && typeof c.dev_reward === "number");
        const top = valid.length ? Math.max(...valid.map((c) => c.dev_reward)) : -Infinity;
        if (top > bestR) { bestR = top; bestSeed = s; }
      } catch (e) { /* ignore */ }
    }
    if (bestSeed) es.value = bestSeed;
    if (!this.shown) { this.shown = true; this.load(true); }
    else if (!$("e-status").textContent) this.load(true);
  },
  onShow() { if (!this.started && $("e-seed").options.length) { this.started = true; this.load(true); } },
  stop() { if (this.timer) { clearTimeout(this.timer); this.timer = null; } },
  async load(animate) {
    this.stop();
    const run = $("e-run").value, method = $("e-method").value, seed = $("e-seed").value;
    if (!run || !method || !seed) return;
    $("e-status").textContent = "Loading…";
    let data;
    try {
      data = await getJSON(`/api/run/${run}/${method}/${seed}`);
    } catch (e) { $("e-status").textContent = `Failed: ${e.message}`; return; }
    this.current = { run, method, seed, cands: data.candidates || [] };
    $("e-title").textContent = `DEV reward per candidate — ${run} / ${method} / ${seed}`;
    $("e-detail").classList.add("hidden");
    this.detail = null;
    this.draw(animate);
    $("e-status").textContent = "";
  },
  draw(animate) {
    const cands = this.current.cands;
    const svg = $("e-chart");
    const feed = $("e-feed");
    feed.innerHTML = "";
    const W = 640, H = 300, padL = 52, padB = 30, padT = 14, padR = 14;
    const valid = cands.filter((c) => c.ok && typeof c.dev_reward === "number");
    let lo = 0, hi = 1;
    if (valid.length) {
      lo = Math.min(...valid.map((c) => c.dev_reward));
      hi = Math.max(...valid.map((c) => c.dev_reward));
      if (hi - lo < 1e-9) { lo -= 0.05; hi += 0.05; }
      const span = hi - lo; lo -= span * 0.15; hi += span * 0.1;
    }
    const X = (i) => padL + (cands.length <= 1 ? (W - padL - padR) / 2 : i * (W - padL - padR) / (cands.length - 1));
    const Y = (r) => padT + (1 - (r - lo) / (hi - lo)) * (H - padT - padB);
    // Best-so-far step line data.
    let best = -Infinity;
    const steps = cands.map((c) => {
      if (c.ok && typeof c.dev_reward === "number" && c.dev_reward > best) best = c.dev_reward;
      return best;
    });
    const finalBest = best;
    let svgHtml = `<line x1="${padL}" y1="${Y(finalBest)}" x2="${W - padR}" y2="${Y(finalBest)}" stroke="#22c55e" stroke-dasharray="5,4" opacity="0.6"/>` +
      `<text x="${W - padR}" y="${Y(finalBest) - 4}" fill="#22c55e" font-size="10" text-anchor="end">best ${fmt(finalBest)}</text>` +
      `<text x="6" y="${Y(hi)}" fill="#94a3b8" font-size="10">${fmt(hi, 2)}</text>` +
      `<text x="6" y="${Y(lo) + 10}" fill="#94a3b8" font-size="10">${fmt(lo, 2)}</text>`;
    svg.innerHTML = svgHtml;
    const NS = "http://www.w3.org/2000/svg";
    const stepPath = document.createElementNS(NS, "polyline");
    stepPath.setAttribute("fill", "none");
    stepPath.setAttribute("stroke", "#38bdf8");
    stepPath.setAttribute("stroke-width", "2");
    svg.appendChild(stepPath);
    const pts = [];
    const order = animate ? [...cands.keys()] : [...cands.keys()];
    let k = 0;
    const stepMs = animate ? Math.max(30, Math.min(160, 2600 / Math.max(1, cands.length))) : 0;
    const addOne = (idx) => {
      const c = cands[idx];
      const g = document.createElementNS(NS, "g");
      g.style.cursor = "pointer";
      const cx = X(idx);
      if (c.ok && typeof c.dev_reward === "number") {
        const el = document.createElementNS(NS, "circle");
        el.setAttribute("cx", cx); el.setAttribute("cy", Y(c.dev_reward)); el.setAttribute("r", 5);
        const isBest = steps[idx] === c.dev_reward && c.dev_reward === Math.max(...steps.slice(0, idx + 1).filter((v) => v > -Infinity));
        el.setAttribute("fill", c.is_best ? "#22c55e" : "#38bdf8");
        el.setAttribute("stroke", "#0b1220");
        el.appendChild(Object.assign(document.createElementNS(NS, "title"), {}));
        el.querySelector("title").textContent = `#${c.idx} reward ${fmt(c.dev_reward)}`;
        g.appendChild(el);
        void isBest;
      } else {
        const el = document.createElementNS(NS, "text");
        el.setAttribute("x", cx); el.setAttribute("y", H - padB - 40);
        el.setAttribute("fill", "#ef4444"); el.setAttribute("font-size", "14");
        el.setAttribute("text-anchor", "middle");
        el.textContent = "✕";
        const tt = document.createElementNS(NS, "title");
        tt.textContent = `#${c.idx} invalid: ${c.error || "failed"}`;
        el.appendChild(tt);
        g.appendChild(el);
      }
      g.addEventListener("click", () => this.select(idx));
      svg.appendChild(g);
      pts.push(`${cx},${Y(steps[idx] === -Infinity ? lo : steps[idx])}`);
      stepPath.setAttribute("points", pts.join(" "));
      // Feed entry with the one-line summary.
      const li = document.createElement("li");
      const doneBest = steps[idx] > -Infinity && steps[idx] === Math.max(...steps.slice(0, idx + 1).filter((v) => v > -Infinity));
      if (!c.ok) li.classList.add("bad");
      if (c.is_best && c.ok) li.classList.add("is-best");
      const one = (c.summary || "").split("\n").filter(Boolean)[0] || (c.ok ? "no summary" : (c.error || "invalid"));
      li.innerHTML = `<span class="idx">#${c.idx}</span><span class="rw">${c.ok && typeof c.dev_reward === "number" ? fmt(c.dev_reward) : "✕"}</span>${esc(one.slice(0, 160))}`;
      li.addEventListener("click", () => this.select(idx));
      li.dataset.idx = idx;
      feed.appendChild(li);
      feed.scrollTop = feed.scrollHeight;
      void doneBest;
    };
    if (!animate) { order.forEach(addOne); }
    else {
      const tick = () => {
        if (k < order.length) { addOne(order[k++]); this.timer = setTimeout(tick, stepMs); }
        else {
          this.timer = null;
          // Highlight the final best in the feed.
          const bestCand = cands.reduce((a, b) => (b.ok && b.dev_reward > (a.ok ? a.dev_reward : -Infinity) ? b : a), cands[0]);
          if (bestCand) {
            const li = feed.querySelector(`li[data-idx="${cands.indexOf(bestCand)}"]`);
            if (li) li.classList.add("is-best");
          }
        }
      };
      tick();
    }
  },
  async select(pos) {
    const cur = this.current;
    if (!cur) return;
    const c = cur.cands[pos];
    this.detail = { pos, idx: c.idx };
    [...$("e-feed").children].forEach((li) => li.classList.toggle("sel", Number(li.dataset.idx) === pos));
    $("e-detail").classList.remove("hidden");
    $("e-detail-title").textContent = `Candidate #${c.idx} — ${c.ok ? "reward " + fmt(c.dev_reward) : "invalid"}`;
    const llm = c.llm || {}, cum = c.cum || {};
    $("e-detail-body").innerHTML =
      `<p>${esc(c.summary || c.error || "No summary.")}</p>` +
      `<p class="muted">parent #${c.parent_idx ?? "—"} · ${c.is_best ? "<strong>best so far ✓</strong> · " : ""}` +
      `cost $${fmt(cum.usd ?? llm.usd ?? 0, 4)} · ${fmtInt(cum.llm_calls ?? 0)} LLM calls · ` +
      `in/out ${fmtInt(cum.input ?? 0)}/${fmtInt(cum.output ?? 0)} tokens</p>`;
    $("e-diff").innerHTML = "<code>Loading diff…</code>";
    try {
      const [mine, parent] = await Promise.all([
        getJSON(`/api/source/${cur.run}/${cur.method}/${cur.seed}/${c.idx}`),
        (c.parent_idx === null || c.parent_idx === undefined) ? null
          : getJSON(`/api/source/${cur.run}/${cur.method}/${cur.seed}/${c.parent_idx}`).catch(() => null),
      ]);
      $("e-diff").innerHTML = lineDiff(parent ? parent.source : "", mine.source);
    } catch (e) {
      $("e-diff").innerHTML = `<code>Failed: ${esc(e.message)}</code>`;
    }
  },
  async watchOnFloor() {
    if (!this.detail || !this.current) return;
    const cur = this.current;
    const c = cur.cands[this.detail.pos];
    if (c.parent_idx === null || c.parent_idx === undefined) return;
    location.hash = "#floor";
    await FloorTab.init();
    FloorTab.run({
      scenario: { family: "surge", seed: 103, demand: 1.0, remove_stations: [], absent_workers: [] },
      policies: [`cand:${cur.run}/${cur.method}/${cur.seed}/${c.idx}`,
                 `cand:${cur.run}/${cur.method}/${cur.seed}/${c.parent_idx}`],
    });
  },
};

function lineDiff(a, b) {
  // Simple LCS line diff; collapses long unchanged runs.
  const A = a.split("\n"), B = b.split("\n");
  if (!a) return B.map((l) => `<span class="add">+ ${esc(l)}</span>`).join("\n");
  const n = A.length, m = B.length;
  const dp = Array.from({ length: n + 1 }, () => new Uint16Array(Math.min(m + 1, 6000)));
  const mm = Math.min(m, 5999);
  for (let i = n - 1; i >= 0; i--) {
    for (let j = Math.min(mm, m) - 1; j >= 0; j--) {
      dp[i][j] = A[i] === B[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops = [];
  let i = 0, j = 0;
  while (i < n && j < m && j < 6000) {
    if (A[i] === B[j]) { ops.push([" ", A[i]]); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { ops.push(["-", A[i]]); i++; }
    else { ops.push(["+", B[j]]); j++; }
  }
  while (i < n) { ops.push(["-", A[i]]); i++; }
  while (j < m) { ops.push(["+", B[j]]); j++; }
  // Collapse unchanged runs longer than 8 lines.
  const out = [];
  let k = 0;
  while (k < ops.length) {
    if (ops[k][0] === " ") {
      let e = k;
      while (e < ops.length && ops[e][0] === " ") e++;
      if (e - k > 8) {
        out.push(["ctx", `  … ${e - k - 6} unchanged lines …`]);
        for (let q = e - 3; q < e; q++) out.push(["ctx", "  " + ops[q][1]]);
      } else for (let q = k; q < e; q++) out.push(["ctx", "  " + ops[q][1]]);
      k = e;
    } else {
      out.push([ops[k][0] === "+" ? "add" : "del", ops[k][0] + " " + ops[k][1]]);
      k++;
    }
  }
  return out.map(([c, l]) => `<span class="${c === "add" ? "add" : c === "del" ? "del" : c === "skip" ? "skip" : "ctx"}">${esc(l)}</span>`).join("\n") || "<code>No changes.</code>";
}
/* ================= RESULTS TAB ================= */
const ResultsTab = {
  loaded: false,
  async init() {
    const runs = (await getJSON("/api/runs")).runs || [];
    const rr = $("r-run");
    rr.innerHTML = runs.filter((r) => r.has_summary).map((r) => `<option>${esc(r.run)}</option>`).join("");
    if ([...rr.options].some((o) => o.value === "main")) rr.value = "main";
    rr.addEventListener("change", () => this.load());
  },
  onShow() { if (!this.loaded) { this.loaded = true; this.load(); } },
  async load() {
    const run = $("r-run").value;
    if (!run) return;
    let s;
    try { s = await getJSON(`/api/results/${run}`); }
    catch (e) { $("r-meta").textContent = `Failed: ${e.message}`; return; }
    const methods = s.methods || {};
    const names = Object.keys(methods).sort();
    $("r-meta").textContent =
      `Run results/${run} · reward ${s.reward_version || "r1"} · ` +
      `$${fmt(s.totals ? s.totals.usd : 0, 2)} search spend · ` +
      `${fmtInt(s.totals ? s.totals.llm_calls : 0)} LLM calls · ` +
      `${fmtInt(s.totals ? s.totals.episodes : 0)} search episodes · ` +
      `${fmtInt(s.eval_totals ? s.eval_totals.episodes : 0)} held-out evaluation episodes · ${s.manifest_status || ""}`.trim();
    const cell = (v, d = 3) => fmt(v, d);
    const mean1 = (x) => Array.isArray(x) ? fmt(x[0], 1) : fmt(x, 1);
    $("r-table").innerHTML =
      `<thead><tr><th>method</th><th>runs</th><th>DEV</th><th>IID</th><th>SHIFT</th><th>ALL</th>` +
      `<th>wtd on-time</th><th>overtime</th><th>op cost</th><th>USD</th><th>calls</th><th>episodes</th></tr></thead><tbody>` +
      names.map((m) => {
        const v = methods[m];
        const pair = (x) => Array.isArray(x) ? `${cell(x[0])} ± ${cell(x[1])}` : cell(x);
        return `<tr><td><strong>${esc(m)}</strong></td><td>${v.runs}</td><td>${pair(v.dev)}</td>` +
          `<td>${pair(v.HELDOUT_IID)}</td><td>${pair(v.HELDOUT_SHIFT)}</td><td>${pair(v.ALL)}</td>` +
          `<td>${pair(v.weighted_on_time_rate)}</td><td>${pair(v.overtime_ratio)}</td>` +
          `<td>${mean1(v.operating_cost)}</td><td>${cell(v.usd, 2).split(" ±")[0]}</td>` +
          `<td>${fmtInt(v.llm_calls)}</td><td>${fmtInt(v.episodes)}</td></tr>`;
      }).join("") + "</tbody>";
    const comps = (s.comparisons || []).filter((c) => c.baseline === "template" || c.baseline === "llm_iterative");
    $("r-comp").innerHTML =
      `<thead><tr><th>method</th><th>vs</th><th>mean Δ</th><th>95% CI</th><th>W/T/L</th></tr></thead><tbody>` +
      comps.map((c) => {
        const cls = c.mean_diff > 0 ? "pos" : c.mean_diff < 0 ? "neg" : "";
        return `<tr><td><strong>${esc(c.method)}</strong></td><td>${esc(c.baseline)}</td>` +
          `<td class="${cls}">${c.mean_diff >= 0 ? "+" : ""}${cell(c.mean_diff, 4)}</td>` +
          `<td>[${cell(c.ci_low, 3)}, ${cell(c.ci_high, 3)}]</td>` +
          `<td>${c.wins}/${c.ties}/${c.losses} (n=${c.n_scenarios})</td></tr>`;
      }).join("") + "</tbody>";
    const fam = s.families || {};
    const fams = Object.keys(fam).sort();
    const allVals = [];
    fams.forEach((f) => names.forEach((m) => { if (fam[f][m] != null) allVals.push(fam[f][m]); }));
    const fmin = Math.min(...allVals, 0), fmax = Math.max(...allVals, 1);
    $("r-heat").innerHTML =
      `<thead><tr><th>family</th>${names.map((m) => `<th>${esc(m)}</th>`).join("")}</tr></thead><tbody>` +
      fams.map((f) => `<tr><td><strong>${esc(f)}</strong></td>` + names.map((m) => {
        const v = fam[f][m];
        if (v == null) return "<td>n/a</td>";
        const a = 0.08 + 0.5 * (v - fmin) / Math.max(1e-9, fmax - fmin);
        return `<td style="background:rgba(34,197,94,${a.toFixed(2)})">${cell(v)}</td>`;
      }).join("") + "</tr>").join("") + "</tbody>";
    $("r-plot-cost").src = `/results/${run}/plots/cost_vs_heldout.png`;
    $("r-plot-op").src = `/results/${run}/plots/opcost_vs_service.png`;
    $("r-plot-by").src = `/results/${run}/plots/heldout_by_method.png`;
    [...document.querySelectorAll(".plots img")].forEach((img) => {
      img.onerror = () => { img.alt = "Plot not available for this run."; };
    });
  },
};

/* ================= ABOUT TAB ================= */
const AboutTab = {
  loaded: false,
  onShow() { if (!this.loaded) { this.loaded = true; this.load(); } },
  async load() {
    try {
      const s = await getJSON("/api/results/main");
      const all = (m) => {
        const v = (s.methods || {})[m];
        return v && Array.isArray(v.ALL) ? v.ALL[0] : null;
      };
      const it = all("llm_iterative"), bon = all("llm_best_of_n"),
        ps = all("param_search"), tpl = all("template");
      const comp = (s.comparisons || []).find((c) =>
        c.method === "llm_iterative" && c.baseline === "template");
      const ci = comp ? `[${fmt(comp.ci_low, 3)}, ${fmt(comp.ci_high, 3)}]` : "n/a";
      const gain = comp ? `+${fmt(comp.mean_diff, 3)}` : "n/a";
      const nMethods = Object.keys(s.methods || {}).length;
      $("about-numbers").innerHTML =
        `<span class="kpi"><b>${it != null ? fmt(it) : "n/a"}</b>iterative held-out reward</span>` +
        `<span class="kpi"><b>${bon != null ? fmt(bon) : "n/a"}</b>best-of-N held-out</span>` +
        `<span class="kpi"><b>${ps != null ? fmt(ps) : "n/a"}</b>parameter search held-out</span>` +
        `<span class="kpi"><b>${tpl != null ? fmt(tpl) : "n/a"}</b>TEMPLATE held-out</span>` +
        `<span class="kpi"><b>${gain}</b>iterative over TEMPLATE (95% CI ${ci})</span>` +
        `<span class="kpi"><b>$${fmt(s.totals ? s.totals.usd : 0, 2)}</b>search spend (${nMethods} methods &times; seeds)</span>` +
        `<span class="kpi"><b>${fmtInt(s.totals ? s.totals.episodes : 0)}</b>search episodes</span>`;
    } catch (e) { $("about-numbers").innerHTML = `<span class="kpi">summary unavailable</span>`; }
    try {
      const d = await getJSON("/api/results/demo");
      const r = (k) => (d[k] && typeof d[k].reward === "number") ? fmt(d[k].reward) : "n/a";
      const calls = d.totals && d.totals.llm_calls != null ? fmtInt(d.totals.llm_calls) : "n/a";
      $("about-demo").innerHTML =
        `<span class="kpi"><b>${r("original_normal")}</b>reward, all stations up</span>` +
        `<span class="kpi"><b>${r("original_removal")}</b>reward, S1 removed</span>` +
        `<span class="kpi"><b>${r("revised_removal")}</b>reward after ${calls} revision calls</span>`;
    } catch (e) { $("about-demo").innerHTML = `<span class="kpi">demo summary unavailable</span>`; }
  },
};

/* ================= DC FLOOR TAB =================
   Race of 1-2 DC policies with the OpsDCFloor engine. */
const DCFloorTab = {
  ready: false, raced: false, ctl: null, meta: null,
  async init() {
    const meta = await getJSON("/api/dc/meta");
    this.meta = meta;
    $("dc-layout").innerHTML = meta.layouts.map((l) =>
      `<option${l === meta.defaults.layout ? " selected" : ""}>${esc(l)}</option>`).join("");
    $("dc-family").innerHTML = meta.families.map((f) =>
      `<option${f === meta.defaults.family ? " selected" : ""}>${esc(f)}</option>`).join("");
    $("dc-seed").value = meta.defaults.seed;
    const stBox = $("dc-down-stations");
    stBox.innerHTML = meta.stations.map((s) =>
      `<label class="down-row"><input type="checkbox" value="${esc(s)}"><b>${esc(s)}</b>` +
      `<input type="number" data-k="start" min="0" max="570" value="100" title="down start (min)">–` +
      `<input type="number" data-k="end" min="0" max="570" value="160" title="down end (min)"></label>`).join("");
    const cvBox = $("dc-down-conveyor");
    cvBox.innerHTML =
      `<label class="down-row"><input type="checkbox" value="C1"><b>C1</b>` +
      `<input type="number" data-k="start" min="0" max="570" value="180" title="down start (min)">–` +
      `<input type="number" data-k="end" min="0" max="570" value="240" title="down end (min)"></label>`;
    const opts = meta.policies.map((p) =>
      `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join("");
    const defs = meta.defaults.policies || ["wave_dc", "template_dc"];
    $("dc-policies").innerHTML =
      `<label>Policy 1<select id="dc-pol0">${opts}</select></label>` +
      `<label>Policy 2<select id="dc-pol1"><option value="">(none)</option>${opts}</select></label>`;
    if (meta.policies.some((p) => p.id === defs[0])) $("dc-pol0").value = defs[0];
    if (defs[1] && meta.policies.some((p) => p.id === defs[1])) $("dc-pol1").value = defs[1];
    $("dc-demand").addEventListener("input", (e) => {
      $("dc-demand-val").textContent = Number(e.target.value).toFixed(2); });
    $("dc-absence").addEventListener("input", (e) => {
      $("dc-absence-val").textContent = Number(e.target.value).toFixed(2); });
    $("dc-run").addEventListener("click", () => this.run());
    this.ready = true;
  },
  onShow() { if (this.ready && !this.raced) this.run(); },
  collect() {
    const down = [];
    for (const box of ["dc-down-stations", "dc-down-conveyor"]) {
      for (const row of $(box).querySelectorAll(".down-row")) {
        const cb = row.querySelector('input[type="checkbox"]');
        if (cb && cb.checked) {
          const s = parseFloat(row.querySelector('[data-k="start"]').value || "0");
          const e = parseFloat(row.querySelector('[data-k="end"]').value || "0");
          down.push([cb.value, s, e]);
        }
      }
    }
    const policies = [$("dc-pol0").value, $("dc-pol1").value].filter(Boolean);
    return {
      scenario: {
        layout: $("dc-layout").value,
        family: $("dc-family").value,
        seed: Math.max(0, Math.min(99999, parseInt($("dc-seed").value || "101", 10))),
        demand_multiplier: parseFloat($("dc-demand").value || "1"),
        absence_p: parseFloat($("dc-absence").value || "0.05"),
        down,
        extra_temps: Math.max(0, Math.min(6, parseInt($("dc-temps").value || "0", 10))),
      },
      policies,
    };
  },
  async run(custom) {
    if (!this.ready) return;
    const req = custom || this.collect();
    if (!req.policies.length) { $("dc-status").textContent = "Pick at least one policy."; return; }
    $("dc-run").disabled = true;
    $("dc-race-empty").classList.add("hidden");
    $("dc-race-table").classList.add("hidden");
    $("dc-race-mount").classList.add("hidden");
    $("dc-race-loading").classList.remove("hidden");
    $("dc-status").textContent = "Simulating…";
    if (this.ctl) { try { this.ctl.destroy(); } catch (e) { /* ignore */ } this.ctl = null; }
    try {
      const data = await postJSON("/api/dc/simulate", req);
      $("dc-race-loading").classList.add("hidden");
      $("dc-race-mount").classList.remove("hidden");
      this.mountRace($("dc-race-mount"), data.payloads);
      this.renderMetrics(data.payloads);
      const n = data.payloads.length;
      $("dc-status").textContent = data.cached
        ? `Done (cached) — ${n} polic${n > 1 ? "ies" : "y"} on ${data.payloads[0].scenario}.`
        : `Done — ${n} polic${n > 1 ? "ies" : "y"} on ${data.payloads[0].scenario}.`;
      this.raced = true;
    } catch (e) {
      $("dc-race-loading").classList.add("hidden");
      $("dc-race-empty").classList.remove("hidden");
      $("dc-status").textContent = `Failed: ${e.message}`;
    }
    $("dc-run").disabled = false;
  },
  mountRace(container, payloads) {
    container.innerHTML = "";
    if (!window.OpsDCFloor || typeof window.OpsDCFloor.mount !== "function") {
      container.innerHTML = `<div class="card empty"><h2>DC floor engine missing</h2>` +
        `<p><code>/assets/dc_floor.js</code> did not load; the KPI table below still applies.</p></div>`;
      return;
    }
    const q = qsParams();
    const wantPlay = hasPlayParam() ? !!q.play : true;
    this.ctl = window.OpsDCFloor.mount(container, payloads,
      { t: q.t, play: wantPlay, speed: q.speed });
    if (wantPlay) { try { this.ctl.play(); } catch (e) { /* ignore */ } }
  },
  renderMetrics(payloads) {
    const rows = [
      ["on-time rate", (p) => fmt(p.metrics.on_time_rate)],
      ["on-time orders", (p) => fmtInt(p.metrics.n_on_time)],
      ["late orders", (p) => fmtInt(p.metrics.n_late)],
      ["unshipped (due today)", (p) => fmtInt(p.metrics.n_unshipped)],
      ["overtime hours", (p) => fmt(p.metrics.overtime_hours, 2)],
      ["penalty $", (p) => "$" + fmt(p.metrics.penalty_cost, 2)],
      ["controllable $/order", (p) => "$" + fmt(p.metrics.controllable_cost_per_order, 2)],
      ["lines/picker-hour", (p) => fmt(p.metrics.lines_per_picker_hour, 1)],
      ["travel share", (p) => fmt(p.metrics.travel_share)],
      ["reward (dc-r1)", (p) => fmt(p.reward)],
    ];
    let html = `<thead><tr><th>metric</th>${payloads.map((p) => `<th>${esc(p.label)}</th>`).join("")}</tr></thead><tbody>`;
    for (const [name, fn] of rows) {
      html += `<tr><td>${esc(name)}</td>${payloads.map((p) => `<td>${esc(fn(p))}</td>`).join("")}</tr>`;
    }
    $("dc-race-metrics").innerHTML = html + "</tbody>";
    let best = 0;
    payloads.forEach((p, i) => { if (p.reward > payloads[best].reward) best = i; });
    const tbl = $("dc-race-metrics");
    [...tbl.rows].forEach((row) => {
      if (row.cells[best + 1]) row.cells[best + 1].classList.add("best");
    });
    $("dc-race-table").classList.remove("hidden");
  },
};

/* ================= DC REHEARSAL TAB =================
   Background rehearsal jobs with progress polling; latest saved report
   renders immediately on load. */
const DCRehearsalTab = {
  ready: false, loadedLatest: false, pollTimer: null,
  async init() {
    const meta = await getJSON("/api/dc/meta");
    this.meta = meta;
    $("rh-family").innerHTML = meta.families.map((f) => `<option>${esc(f)}</option>`).join("");
    $("rh-family").value = "normal";
    $("rh-layout").innerHTML = meta.layouts.map((l) => `<option>${esc(l)}</option>`).join("");
    $("rh-layout").value = meta.defaults.layout;
    $("rh-policy").innerHTML = meta.policies.map((p) =>
      `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join("");
    const tpl = meta.policies.find((p) => p.id === "template_dc");
    if (tpl) $("rh-policy").value = "template_dc";
    const dates = meta.profile_dates || {};
    if (dates.date_min && dates.date_max) {
      $("rh-date-hint").textContent =
        `Site dates ${dates.date_min}..${dates.date_max} (train until ${dates.train_until || "n/a"}); ` +
        `a date overrides the family volume via the fitted site profile.`;
      $("rh-date").min = dates.date_min;
      $("rh-date").max = dates.date_max;
    }
    $("rh-run").addEventListener("click", () => this.run());
    const paintStaff = () => {
      const lo = (id, d) => $(id).value || d;
      $("rh-pick-val").textContent =
        `${lo("rh-pick-lo", "10")}\u2013${lo("rh-pick-hi", "10")}`;
      $("rh-pack-val").textContent =
        `${lo("rh-pack-lo", "4")}\u2013${lo("rh-pack-hi", "4")}`;
    };
    for (const id of ["rh-pick-lo", "rh-pick-hi", "rh-pack-lo", "rh-pack-hi"]) {
      $(id).addEventListener("input", paintStaff);
    }
    this.ready = true;
  },
  onShow() {
    if (this.ready && !this.loadedLatest) {
      this.loadedLatest = true;
      this.loadLatest();
    }
  },
  async loadLatest() {
    try {
      const data = await getJSON("/api/dc/rehearsals/latest");
      if (data.report) this.renderReport(data.report, `Latest saved report (${esc(data.report._file || "")})`);
      else $("rh-report").innerHTML = `<div class="card empty"><h2>No rehearsals yet</h2>` +
        `<p>Configure the day on the left and press <strong>Rehearse</strong>.</p></div>`;
    } catch (e) {
      $("rh-report").innerHTML = `<div class="card empty"><h2>No rehearsals yet</h2><p>${esc(e.message)}</p></div>`;
    }
  },
  collect() {
    const date = $("rh-date").value || null;
    const pLo = Math.max(4, Math.min(14, parseInt($("rh-pick-lo").value || "10", 10)));
    const pHi = Math.max(4, Math.min(14, parseInt($("rh-pick-hi").value || "10", 10)));
    const qLo = Math.max(1, Math.min(8, parseInt($("rh-pack-lo").value || "4", 10)));
    const qHi = Math.max(1, Math.min(8, parseInt($("rh-pack-hi").value || "4", 10)));
    const staffing = (pLo === 10 && pHi === 10 && qLo === 4 && qHi === 4) ? null
      : { pickers: [Math.min(pLo, pHi), Math.max(pLo, pHi)],
          packers: [Math.min(qLo, qHi), Math.max(qLo, qHi)] };
    return {
      date, staffing,
      family: $("rh-family").value,
      layout: $("rh-layout").value,
      seed: Math.max(0, Math.min(99999, parseInt($("rh-seed").value || "101", 10))),
      policy: $("rh-policy").value,
      reps: Math.max(1, Math.min(20, parseInt($("rh-reps").value || "4", 10))),
    };
  },
  async run() {
    if (!this.ready) return;
    if (this.pollTimer) { clearInterval(this.pollTimer); this.pollTimer = null; }
    $("rh-run").disabled = true;
    $("rh-status").textContent = "Starting…";
    $("rh-progress").classList.remove("hidden");
    $("rh-progress").querySelector(".bar").style.width = "8%";
    let job;
    try {
      job = await postJSON("/api/dc/rehearse", this.collect());
    } catch (e) {
      $("rh-status").textContent = `Failed: ${e.message}`;
      $("rh-progress").classList.add("hidden");
      $("rh-run").disabled = false;
      return;
    }
    $("rh-status").textContent = `Running ${job.job_id}…`;
    const deadline = Date.now() + 25 * 60 * 1000;
    this.pollTimer = setInterval(async () => {
      if (Date.now() > deadline) {
        clearInterval(this.pollTimer); this.pollTimer = null;
        $("rh-status").textContent = "Timed out waiting; the job continues on the server.";
        $("rh-run").disabled = false;
        return;
      }
      let st;
      try {
        st = await getJSON(`/api/dc/rehearse/${job.job_id}`);
      } catch (e) {
        $("rh-status").textContent = `Polling failed: ${e.message}`;
        return;
      }
      $("rh-progress").querySelector(".bar").style.width =
        st.status === "done" ? "100%" : `${Math.round(100 * (st.progress || 0.1))}%`;
      if (st.status === "done") {
        clearInterval(this.pollTimer); this.pollTimer = null;
        $("rh-progress").classList.add("hidden");
        $("rh-status").textContent = `Done (${job.job_id}).`;
        $("rh-run").disabled = false;
        this.renderReport(st.report, `Fresh rehearsal (${esc(job.job_id)})`);
      } else if (st.status === "error") {
        clearInterval(this.pollTimer); this.pollTimer = null;
        $("rh-progress").classList.add("hidden");
        $("rh-status").textContent = `Failed: ${st.error || "unknown error"}`;
        $("rh-run").disabled = false;
      } else {
        $("rh-status").textContent = `Running ${job.job_id}… (${Math.round(100 * (st.progress || 0))}%)`;
      }
    }, 2000);
  },
  pct(x) { return x == null ? "n/a" : (100 * Number(x)).toFixed(1) + "%"; },
  renderReport(rep, title) {
    if (!rep || !rep.base) {
      $("rh-report").innerHTML = `<div class="card empty"><h2>Empty report</h2></div>`;
      return;
    }
    const spec = rep.spec || {};
    const kpis = ["on_time_rate", "n_unshipped", "overtime_hours", "cost_per_order", "lines_per_picker_hour"];
    const kLabels = { on_time_rate: "on-time rate", n_unshipped: "unshipped",
      overtime_hours: "overtime hours", cost_per_order: "cost/order ($)", lines_per_picker_hour: "lines/picker-hour" };
    let kpiHtml = `<thead><tr><th>KPI</th><th>P10</th><th>P50</th><th>P90</th><th>mean</th></tr></thead><tbody>`;
    for (const k of kpis) {
      const s = (rep.base.summary || {})[k] || {};
      const cell = (v) => k === "on_time_rate" ? this.pct(v)
        : k === "cost_per_order" ? "$" + fmt(v, 2) : fmt(v, k === "n_unshipped" ? 1 : 2);
      kpiHtml += `<tr><td>${esc(kLabels[k])}</td><td>${cell(s.p10)}</td><td>${cell(s.p50)}</td>` +
        `<td>${cell(s.p90)}</td><td>${cell(s.mean)}</td></tr>`;
    }
    let truckHtml = `<thead><tr><th>truck</th><th>shipped (mean)</th><th>late/missed P50</th><th>late/missed P90</th></tr></thead><tbody>`;
    for (const tid of Object.keys(rep.base.trucks || {}).sort()) {
      const t = rep.base.trucks[tid];
      truckHtml += `<tr><td>${esc(tid)}</td><td>${fmt(t.shipped_mean, 0)}</td>` +
        `<td>${fmt(t.late_missed.p50, 0)}</td><td>${fmt(t.late_missed.p90, 0)}</td></tr>`;
    }
    const b = rep.base.bottlenecks || {};
    const util = b.utilisation || {};
    const bottHtml =
      `<span class="kpi">pick util P50 <b>${this.pct((util.pick || {}).p50)}</b></span>` +
      `<span class="kpi">pack util P50 <b>${this.pct((util.pack || {}).p50)}</b></span>` +
      `<span class="kpi">pack queue peak P50 <b>${fmtInt((b.pack_queue_peak || {}).p50)}</b> @ ${esc(b.pack_queue_peak_clock_p50 || "")}</span>` +
      `<span class="kpi">congestion <b>${fmt(b.congestion_total_min, 0)} min</b></span>` +
      `<span class="kpi">stock-out blocked P50 <b>${fmtInt(((b.stockout_blocked_order_min || {}).p50))} order-min</b></span>`;
    const grid = rep.staffing_grid || [];
    let staffHtml = "";
    if (grid.length) {
      staffHtml = `<h3>Staffing cost/service frontier (on-time on 90 % of days (P10) vs P50 cost)</h3>` +
        dcFrontierSVG(grid, rep.recommendation) +
        `<div class="table-scroll"><table><thead><tr><th>pickers&times;packers</th>` +
        `<th>on-time P50</th><th>on-time on 90 % of days (P10)</th><th>cost/order P50</th><th>unshipped rate P90</th></tr></thead><tbody>` +
        grid.map((c) =>
          `<tr${rep.recommendation && c.pickers === rep.recommendation.pickers && c.packers === rep.recommendation.packers ? ' class="rec"' : ""}>` +
          `<td>${c.pickers}&times;${c.packers}</td><td>${this.pct(c.summary.on_time_rate.p50)}</td>` +
          `<td>${this.pct(c.summary.on_time_rate.p10)}</td><td>$${fmt(c.summary.cost_per_order.p50, 2)}</td>` +
          `<td>${this.pct((c.summary.unshipped_rate || {}).p90)}</td></tr>`).join("") + `</tbody></table></div>`;
    }
    const recs = (rep.recommendations || []).map((r) => `<li>${esc(r)}</li>`).join("");
    const rec = rep.recommendation;
    const recLine = rec
      ? `Recommended: <b>${rec.pickers} pickers &times; ${rec.packers} packers</b>` +
        (rec.meets_target ? " (meets on-time on 90 % of days (P10) + P90 unshipped targets)" : " (best available — targets unmet)")
      : "No staffing grid requested; base staffing only.";
    $("rh-report").innerHTML =
      `<div class="card"><h2>${esc(title || "Rehearsal")}</h2>` +
      `<p class="muted">${esc(spec.family || "")}:${esc(String(spec.seed || ""))}@${esc(spec.layout || "")}` +
      ` &middot; policy ${esc(rep.policy_label || "")} &middot; ${esc(String(rep.n_reps || ""))} reps</p>` +
      `<p>${recLine}</p>` +
      `<h3>Service / cost (P10/P50/P90)</h3><div class="table-scroll"><table>${kpiHtml}</tbody></table></div>` +
      `<h3>Per-truck risk</h3><div class="table-scroll"><table>${truckHtml}</tbody></table></div>` +
      `<h3>Bottlenecks</h3><div class="kpis">${bottHtml}</div>` +
      `${staffHtml}<h3>Recommendations</h3><ul class="recs">${recs}</ul></div>`;
  },
};

/* ================= DC PLAYBOOKS TAB ================= */
const DCPlaybooksTab = {
  ready: false, loaded: false,
  async init() {
    $("pb-reload").addEventListener("click", () => this.load());
    this.ready = true;
  },
  onShow() { if (this.ready && !this.loaded) { this.loaded = true; this.load(); } },
  async load() {
    $("pb-list").innerHTML = `<p class="muted">Loading playbooks…</p>`;
    let data;
    try {
      data = await getJSON("/api/dc/playbooks");
    } catch (e) {
      $("pb-list").innerHTML = `<div class="card empty"><h2>Playbooks unavailable</h2><p>${esc(e.message)}</p></div>`;
      return;
    }
    const entries = data.playbooks || [];
    if (!entries.length) {
      $("pb-list").innerHTML = `<div class="card empty"><h2>No playbooks yet</h2>` +
        `<p>No <code>results/playbooks/playbooks.json</code> found. ` +
        `Playbooks appear here after <code>python -m opsr.dc.playbook</code> runs; ` +
        `approvals will appear below.</p></div>`;
    } else {
      $("pb-list").innerHTML = entries.map((e, i) => this.card(e, i)).join("");
      entries.forEach((e, i) => this.wireCard(e, i));
    }
    const hist = data.approvals || [];
    $("pb-history").innerHTML = hist.length
      ? `<thead><tr><th>at</th><th>family</th><th>status</th><th>by</th><th>note</th></tr></thead><tbody>` +
        hist.slice().reverse().map((h) =>
          `<tr><td>${esc(h.at || "")}</td><td>${esc(h.family || "")}</td>` +
          `<td class="${h.status === "approved" ? "pos" : h.status === "rejected" ? "neg" : ""}">${esc(h.status || "")}</td>` +
          `<td>${esc(h.by || "")}</td><td>${esc(h.note || "")}</td></tr>`).join("") + `</tbody>`
      : `<tbody><tr><td>No approvals recorded yet.</td></tr></tbody>`;
  },
  kpiTable(kpi) {
    const keys = ["reward", "on_time_rate", "cost_per_order", "n_unshipped"];
    const labels = { reward: "reward", on_time_rate: "on-time rate",
      cost_per_order: "cost/order", n_unshipped: "unshipped" };
    const cell = (k, v) => v == null ? "n/a"
      : k === "on_time_rate" ? (100 * Number(v)).toFixed(2) + "%"
      : k === "cost_per_order" || k === "reward" ? Number(v).toFixed(3) : fmtInt(v);
    let h = `<thead><tr><th>KPI</th><th>base</th><th>revised</th><th>delta</th></tr></thead><tbody>`;
    for (const k of keys) {
      const bv = (kpi.base || {})[k], rv = (kpi.revised || {})[k], dv = (kpi.delta || {})[k];
      const cls = dv == null ? "" : (Number(dv) >= 0 ? "pos" : "neg");
      h += `<tr><td>${esc(labels[k])}</td><td>${cell(k, bv)}</td><td>${cell(k, rv)}</td>` +
        `<td class="${cls}">${dv == null ? "n/a" : (Number(dv) >= 0 ? "+" : "") + cell(k, dv)}</td></tr>`;
    }
    return h + `</tbody>`;
  },
  card(e, i) {
    const ap = e.approval || {};
    const badge = ap.status === "approved" ? `<span class="badge ok">approved</span>`
      : ap.status === "rejected" ? `<span class="badge bad">rejected</span>`
      : `<span class="badge pend">pending</span>`;
    return `<div class="card pb-card" id="pb-card-${i}">` +
      `<div class="row spread"><h3>${esc(e.family || "?")} ${badge}</h3>` +
      `<button data-k="diff">Show diff</button></div>` +
      `<div class="table-scroll"><table>${this.kpiTable(e.kpi || {})}</table></div>` +
      `<pre class="diff hidden" data-k="diffbox"><code>Diff not loaded.</code></pre>` +
      `<p class="muted">Approval: ${esc(ap.by || "—")} ${esc(ap.at || "")} ${esc(ap.note || "")}</p>` +
      `<div class="row"><label>name <input type="text" data-k="by" maxlength="64" placeholder="supervisor"></label>` +
      `<label>note <input type="text" data-k="note" maxlength="2000" placeholder="reason"></label>` +
      `<button class="primary" data-k="approve">Approve</button>` +
      `<button data-k="reject">Reject</button>` +
      `<span class="status" data-k="status" role="status"></span></div></div>`;
  },
  wireCard(e, i) {
    const root = $(`pb-card-${i}`);
    if (!root) return;
    const st = root.querySelector('[data-k="status"]');
    root.querySelector('[data-k="diff"]').addEventListener("click", async (ev) => {
      const box = root.querySelector('[data-k="diffbox"]');
      ev.target.disabled = true;
      try {
        const d = await getJSON(`/api/dc/playbooks/diff?family=${encodeURIComponent(e.family)}`);
        box.querySelector("code").textContent = d.diff || "(empty diff)";
        box.classList.remove("hidden");
      } catch (err) {
        box.querySelector("code").textContent = `Diff failed: ${err.message}`;
        box.classList.remove("hidden");
      }
      ev.target.disabled = false;
    });
    const decide = async (action) => {
      const by = root.querySelector('[data-k="by"]').value;
      const note = root.querySelector('[data-k="note"]').value;
      st.textContent = "Recording…";
      try {
        const r = await postJSON("/api/dc/playbooks/decision",
          { family: e.family, action, by, note });
        st.textContent = `${action}d by ${r.approval.by} at ${r.approval.at}.`;
        this.load();
      } catch (err) {
        st.textContent = `Failed: ${err.message}`;
      }
    };
    root.querySelector('[data-k="approve"]').addEventListener("click", () => decide("approve"));
    root.querySelector('[data-k="reject"]').addEventListener("click", () => decide("reject"));
  },
};

/* ================= DC DATA TAB ================= */
const DCDataTab = {
  ready: false, loaded: false,
  async init() { this.ready = true; },
  onShow() { if (this.ready && !this.loaded) { this.loaded = true; this.load(); } },
  async load() {
    let data;
    try {
      data = await getJSON("/api/dc/data");
    } catch (e) {
      $("dd-import-note").textContent = `Site data unavailable: ${e.message}`;
      return;
    }
    const im = data.import_summary || {}, p = data.profile || {};
    const mb = im.bytes != null ? (im.bytes / 1e6).toFixed(1) + " MB" : "n/a";
    $("dd-import").innerHTML =
      `<span class="kpi"><b>${esc(mb)}</b>${esc(im.file || "")}</span>` +
      `<span class="kpi"><b>${esc(im.train_from || "?")} → ${esc(im.train_until || "?")}</b>training window</span>`;
    $("dd-import-note").textContent = (im.source || "") + " " + (im.cap_note || "");
    const vd = p.volume_detail || {};
    $("dd-profile").innerHTML =
      `<span class="kpi"><b>${fmt(p.daily_volume, 1)}</b>orders/day (observed mean)</span>` +
      `<span class="kpi"><b>${this.pct((p.service || {}).express_share)}</b>express share</span>` +
      `<span class="kpi"><b>${this.pct(p.absence_p)}</b>absence rate</span>` +
      `<span class="kpi"><b>${this.pct((p.sku || {}).top20_share, 1)}</b>lines from top-20% SKUs</span>` +
      `<span class="kpi"><b>${fmt((p.sku || {}).n_skus, 0)}</b>SKUs</span>` +
      `<span class="kpi"><b>${fmt((p.lines_per_order || {}).mean, 1)}</b>mean lines/order</span>` +
      `<span class="kpi"><b>${fmt(p.station_mtbf ?? (p.equipment || {}).station_mtbf, 0)} / ${fmt(p.conveyor_mtbf ?? (p.equipment || {}).conveyor_mtbf, 0)} min</b>station / conveyor MTBF</span>`;
    const labels = (p.hourly_labels || []).map((l) => l.slice(0, 5));
    $("dd-hourly").innerHTML = dcSvgBars(p.hourly_profile || [], labels.length ? labels : undefined || [],
      { color: "#818cf8" });
    const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    const wf = vd.weekday_factor || {};
    $("dd-weekday").innerHTML = `<thead><tr>${days.map((d) => `<th>${d}</th>`).join("")}</tr></thead>` +
      `<tbody><tr>${days.map((_, i) => `<td>${fmt(wf[String(i)], 3)}</td>`).join("")}</tr></tbody>`;
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const sf = vd.seasonal_factor || {};
    $("dd-seasonal").innerHTML = `<thead><tr>${months.map((m) => `<th>${m}</th>`).join("")}</tr></thead>` +
      `<tbody><tr>${months.map((_, i) => `<td>${fmt(sf[String(i + 1)], 3)}</td>`).join("")}</tr></tbody>`;
    const lp = p.lines_per_order || {};
    $("dd-lines").innerHTML =
      `<thead><tr><th>mean</th><th>median</th><th>p90</th><th>&gt;cap share</th></tr></thead>` +
      `<tbody><tr><td>${fmt(lp.mean, 2)}</td><td>${fmt(lp.median, 0)}</td>` +
      `<td>${fmt(lp.p90, 0)}</td><td>${this.pct(lp.frac_orders_gt_cap)}</td></tr></tbody>`;
    const v = data.validation || {};
    const metrics = v.metrics || {};
    const names = { orders_per_day: "orders/day", hourly_profile: "hourly profile",
      lines_per_order: "lines/order", top20_share: "top-20% SKU share" };
    let vh = `<thead><tr><th>metric</th><th>predicted</th><th>actual</th><th>rel. error</th><th>verdict</th></tr></thead><tbody>`;
    for (const k of Object.keys(names)) {
      const m = metrics[k] || {};
      const one = (x) => Array.isArray(x) ? `[${x.map((z) => fmt(z, 2)).join(", ")}]` : fmt(x, 3);
      vh += `<tr><td>${esc(names[k])}</td><td>${esc(one(m.predicted))}</td><td>${esc(one(m.actual))}</td>` +
        `<td>${m.rel_error == null ? "n/a" : (100 * Number(m.rel_error)).toFixed(1) + "%"}</td>` +
        `<td class="${m.pass ? "pos" : "neg"}">${m.pass ? "PASS" : "FAIL"}</td></tr>`;
    }
    $("dd-validation").innerHTML = vh + `</tbody>`;
    $("dd-validation-note").textContent =
      `Overall ${v.pass ? "PASS" : "FAIL"} on ${v.n_test_days || "?"} held-out days ` +
      `(${(v.test_from || "?")} → ${(v.test_to || "?")}), tolerance ±${100 * (v.tolerance || 0.15)}%.`;
  },
  pct(x, d = 1) { return x == null ? "n/a" : (100 * Number(x)).toFixed(d) + "%"; },
};

/* ================= DC SHARED (SVG + report bits) ================= */
function dcSvgBars(values, labels, opts = {}) {
  const w = opts.w || 560, h = opts.h || 150, color = opts.color || "#38bdf8";
  const top = Math.max(...values, 1e-9);
  const n = Math.max(values.length, 1), bw = w / n;
  let s = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" style="width:100%;height:auto;max-width:720px">`;
  s += `<text x="4" y="12" font-size="10" fill="#94a3b8">max ${top.toFixed(1)}</text>`;
  values.forEach((v, i) => {
    const frac = v / top, bh = Math.max(2, frac * (h - 44));
    const x = i * bw + 1, y = h - 34 - bh;
    s += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${(bw - 2).toFixed(1)}" ` +
      `height="${bh.toFixed(1)}" fill="${color}"><title>${esc(labels[i])}: ${v.toFixed(2)}</title></rect>`;
    s += `<text x="${(x + (bw - 2) / 2).toFixed(1)}" y="${h - 20}" font-size="9" ` +
      `fill="#94a3b8" text-anchor="middle">${esc(labels[i])}</text>`;
  });
  s += `<line x1="0" y1="${h - 34}" x2="${w}" y2="${h - 34}" stroke="#94a3b8"/></svg>`;
  return s;
}
function dcFrontierSVG(grid, rec) {
  const w = 560, h = 220, pL = 52, pB = 32, pT = 12, pR = 12;
  const pts = grid.map((c) => ({
    x: c.summary.cost_per_order.p50, y: c.summary.on_time_rate.p10,
    label: `${c.pickers}x${c.packers}`,
    hot: rec && c.pickers === rec.pickers && c.packers === rec.packers,
  }));
  const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
  let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys, 0.97), y1 = 1.0;
  if (x1 - x0 < 1e-9) { x0 -= 0.5; x1 += 0.5; }
  if (y1 - y0 < 1e-9) { y0 -= 0.01; y1 += 0.01; }
  const X = (v) => pL + (v - x0) / (x1 - x0) * (w - pL - pR);
  const Y = (v) => pT + (1 - (v - y0) / (y1 - y0)) * (h - pT - pB);
  let s = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Staffing cost/service frontier" style="width:100%;height:auto;max-width:720px">`;
  s += `<line x1="${pL}" y1="${Y(0.98)}" x2="${w - pR}" y2="${Y(0.98)}" stroke="#22c55e" stroke-dasharray="5,4" opacity="0.7"/>`;
  s += `<text x="${w - pR}" y="${Y(0.98) - 4}" fill="#22c55e" font-size="10" text-anchor="end">98% target</text>`;
  for (const p of pts) {
    const cx = X(p.x), cy = Y(p.y);
    s += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${p.hot ? 7 : 5}" ` +
      `fill="${p.hot ? "#22c55e" : "#38bdf8"}" stroke="#0b1220"><title>${esc(p.label)}: ` +
      `$${p.x.toFixed(2)}/order, ${(100 * p.y).toFixed(1)}% on-time on 90 % of days (P10)</title></circle>`;
    const right = cx > w - 70;
    s += `<text x="${(right ? cx - 8 : cx + 8).toFixed(1)}" y="${(cy + 3).toFixed(1)}" font-size="9" ` +
      `fill="#94a3b8" text-anchor="${right ? "end" : "start"}">${esc(p.label)}</text>`;
  }
  s += `<text x="${(w + pL) / 2}" y="${h - 6}" font-size="10" fill="#94a3b8" text-anchor="middle">P50 cost/order ($)</text>`;
  s += `<text x="10" y="${(h + pB) / 2}" font-size="10" fill="#94a3b8" text-anchor="middle">on-time on 90 % of days (P10)</text>`;
  s += `<text x="${pL}" y="${h - 18}" font-size="9" fill="#94a3b8">$${x0.toFixed(2)}</text>`;
  s += `<text x="${w - pR}" y="${h - 18}" font-size="9" fill="#94a3b8" text-anchor="end">$${x1.toFixed(2)}</text>`;
  return s + "</svg>";
}

/* ================= BOOT ================= */
Boot.devStart = function () {
  if (Boot.dev) return Boot.dev;
  Boot.dev = (async function () {
    try {
      if (window.LabTab && typeof window.LabTab.init === "function") await LabTab.init();
      await FloorTab.init();
      await EvoTab.init();
      await ResultsTab.init();
    } catch (e) {
      const el = $("lab-status") || $("f-status");
      if (el) el.textContent = `Startup failed: ${e.message}`;
      return;
    }
    try {
      await DCFloorTab.init();
      await DCRehearsalTab.init();
      await DCPlaybooksTab.init();
      await DCDataTab.init();
    } catch (e) {
      const el = $("dc-status");
      if (el) el.textContent = `DC startup failed: ${e.message}`;
    }
  })();
  return Boot.dev;
};
Boot.ownerStart = function () {
  if (Boot.owner) return Boot.owner;
  Boot.owner = (async function () {
    try {
      if (window.OwnerFlow && typeof window.OwnerFlow.init === "function") await window.OwnerFlow.init();
    } catch (e) {
      const el = $("owner-status");
      if (el) el.textContent = `Owner startup failed: ${e.message}`;
    }
  })();
  return Boot.owner;
};
(function boot() {
  OwnerPolish.start();
  routeNow();
  /* the owner screens (and their 6 MB example) are warmed up only when the visitor reaches for them
   * (hover, focus or touch on a link to #owner), never while the home page is still loading */
  const warm = (ev) => {
    const a = ev.target && ev.target.closest ? ev.target.closest('a[href="#owner"]') : null;
    if (a && currentTab() === "hero") Boot.ownerStart();
  };
  ["pointerover", "focusin", "touchstart"].forEach((n) => document.addEventListener(n, warm, { passive: true }));
})();



