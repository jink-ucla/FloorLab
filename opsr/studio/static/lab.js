/* FloorLab screen (LAB-UI, v3): your floor, two ways of working, side by side.
 *
 * Default Studio tab. Left: config panel bound to FloorConfig (bounds and
 * policy labels come from /api/lab/presets, never hard-coded). Middle: two
 * DC floors with one shared clock (OpsDCFloor.mount with `lab` overlays for
 * trails, heat map, best-seller shading, draggable zones, labels, tooltips).
 * Below: live scoreboards from analysis.timeline, "Why B is better/worse",
 * rule cards, verified suggestions with "Try it", and a "?" guide.
 * Standard library only on the server; plain JavaScript here, no build step.
 */
"use strict";

const LabTab = {
  ready: false, shown: false, presets: null, ctl: null,
  result: null, previewTimer: 0, geomCache: new Map(),
  showHeat: false, showTrails: true, sameFloor: true, bPatch: null,
  lastMinute: -1, dueA: null, dueB: null,

  /* ---------------- helpers ---------------- */
  $(id) { return document.getElementById(id); },
  esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  },
  async getJSON(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`GET ${url}: ${r.status}`);
    return r.json();
  },
  async postJSON(url, body) {
    const r = await fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || `POST ${url}: ${r.status}`);
    return data;
  },
  qs() {
    const out = { t: 0, play: 0 };
    try {
      const chunks = [];
      if (location.search) chunks.push(location.search.slice(1));
      const h = location.hash || "";
      const qi = h.indexOf("?");
      if (qi >= 0) chunks.push(h.slice(qi + 1));
      for (const chunk of chunks) {
        const q = new URLSearchParams(chunk);
        if (q.has("t")) out.t = Math.max(0, parseFloat(q.get("t")) || 0);
        if (q.has("play")) out.play = q.get("play") === "1" ? 1 : 0;
      }
    } catch (e) { /* ignore */ }
    return out;
  },

  /* ---------------- boot ---------------- */
  async init() {
    if (this.ready) return;
    this.presets = await this.getJSON("/api/lab/presets");
    this.buildControls();
    this.applyPreset(0, true);
    this.bind();
    this.ready = true;
  },
  onShow() {
    if (!this.ready || this.shown) return;
    this.shown = true;
    this.refreshPreview();
  },
  status() {
    return {
      ready: this.ready,
      running: !!(this.runTimer || this.sugTimer),
      hasResult: !!this.result,
      t: this.ctl ? this.ctl.getTime() : 0,
    };
  },
  seek(m) { if (this.ctl) this.ctl.seek(m); },

  /* ---------------- controls ---------------- */
  boundList(key) {
    // bounds.layout.n_aisles = [4, 40] etc.
    const b = this.presets.bounds;
    return key.split(".").reduce((o, k) => (o || {})[k], b);
  },
  setRange(id, bounds, value) {
    const el = this.$(id);
    el.min = bounds[0]; el.max = bounds[1];
    el.step = Number.isInteger(bounds[0]) && Number.isInteger(bounds[1]) ? 1 : 0.05;
    el.value = value;
    this.$(id + "-v").textContent = value;
  },
  buildControls() {
    const B = this.presets.bounds, D = this.presets.defaults;
    for (const side of ["a", "b"]) {
      const L = D.layout;
      this.setRange(`lab-${side}-aisles`, B.layout.n_aisles, L.n_aisles);
      this.setRange(`lab-${side}-length`, B.layout.bays_per_side, L.bays_per_side);
      this.setRange(`lab-${side}-blocks`, B.layout.n_blocks, L.n_blocks);
      this.setRange(`lab-${side}-stations`, B.layout.n_pack_stations, L.n_pack_stations);
      this.setRange(`lab-${side}-docks`, B.layout.n_docks, L.n_docks);
      this.$(`lab-${side}-depot`).innerHTML = B.layout.depot.map((d) =>
        `<option${d === L.depot ? " selected" : ""}>${this.esc(d)}</option>`).join("");
      this.$(`lab-${side}-flow`).innerHTML = B.layout.flow.map((f) =>
        `<option${f === L.flow ? " selected" : ""}>${this.esc(f)}</option>`).join("");
      this.$(`lab-${side}-narrow`).checked = !!L.narrow;
      this.$(`lab-${side}-best`).min = 0; this.$(`lab-${side}-best`).max = 60;
      this.$(`lab-${side}-best`).step = 5;
      if (D.best_seller_frac === null) {
        this.$(`lab-${side}-best-use`).checked = false;
        this.$(`lab-${side}-best`).value = 25;
        this.$(`lab-${side}-best-v`).textContent = "off";
      } else {
        this.$(`lab-${side}-best-use`).checked = true;
        this.$(`lab-${side}-best`).value = Math.round(100 * D.best_seller_frac);
        this.$(`lab-${side}-best-v`).textContent = `${Math.round(100 * D.best_seller_frac)}%`;
      }
      this.$(`lab-${side}-zones`).value = "";
      this.$(`lab-${side}-pickers`).min = B.crew.pickers[0];
      this.$(`lab-${side}-pickers`).max = B.crew.pickers[1];
      this.$(`lab-${side}-pickers`).value = D.crew.pickers;
      this.$(`lab-${side}-packers`).min = B.crew.packers[0];
      this.$(`lab-${side}-packers`).max = B.crew.packers[1];
      this.$(`lab-${side}-packers`).value = D.crew.packers;
      this.$(`lab-${side}-flex`).min = B.crew.flex[0];
      this.$(`lab-${side}-flex`).max = B.crew.flex[1];
      this.$(`lab-${side}-flex`).value = D.crew.flex;
    }
    this.$("lab-family").innerHTML = B.families.map((f) =>
      `<option${f === D.day.family ? " selected" : ""}>${this.esc(f)}</option>`).join("");
    this.$("lab-seed").min = B.seed[0]; this.$("lab-seed").max = B.seed[1];
    this.$("lab-seed").value = D.day.seed;
    this.setRange("lab-demand", B.demand, D.day.demand);
    const pols = this.presets.policies;
    const opts = pols.map((p) =>
      `<option value="${this.esc(p.id)}">${this.esc(p.label)}</option>`).join("");
    this.$("lab-a-policy").innerHTML = opts;
    this.$("lab-b-policy").innerHTML = opts;
    this.$("lab-a-policy").value = "fifo";
    this.$("lab-b-policy").value = pols.some((p) => p.id === "ai") ? "ai" : "template";
    this.$("lab-same").checked = true;
    this.$("lab-heat").checked = false;
    this.$("lab-trails").checked = true;
    this.paintSideB();
    this.paintBPatch();
  },
  bind() {
    const rerun = () => this.refreshPreview();
    const deb = () => {
      clearTimeout(this.previewTimer);
      this.previewTimer = setTimeout(rerun, 400);
    };
    for (const side of ["a", "b"]) {
      for (const k of ["aisles", "length", "blocks", "stations", "docks", "best"]) {
        this.$(`lab-${side}-${k}`).addEventListener("input", (e) => {
          const v = e.target.value;
          const val = this.$(`lab-${side}-${k}-v`);
          if (k === "best") {
            if (!this.$(`lab-${side}-best-use`).checked) { val.textContent = "off"; }
            else val.textContent = `${v}%`;
          } else val.textContent = v;
          deb();
        });
      }
      for (const k of ["depot", "flow", "narrow", "best-use", "zones",
                       "pickers", "packers", "flex"]) {
        this.$(`lab-${side}-${k}`).addEventListener(k === "zones" ? "change" : "input", deb);
      }
    }
    for (const id of ["lab-family", "lab-seed", "lab-demand"]) {
      this.$(id).addEventListener("input", (e) => {
        if (id === "lab-demand") this.$("lab-demand-v").textContent = Number(e.target.value).toFixed(2);
        deb();
      });
    }
    this.$("lab-same").addEventListener("change", (e) => {
      this.sameFloor = e.target.checked;
      this.paintSideB();
      this.refreshPreview();
    });
    this.$("lab-heat").addEventListener("change", (e) => {
      this.showHeat = e.target.checked;
      if (this.ctl && this.ctl.lab) this.ctl.lab.setHeat(this.showHeat);
    });
    this.$("lab-trails").addEventListener("change", (e) => {
      this.showTrails = e.target.checked;
      if (this.ctl && this.ctl.lab) this.ctl.lab.setTrails(this.showTrails);
    });
    this.$("lab-run").addEventListener("click", () => this.run(false));
    this.$("lab-compare").addEventListener("click", () => this.run(true));
    this.$("lab-suggest").addEventListener("click", () => this.suggest());
    for (const side of ["a", "b"]) {
      this.$(`lab-${side}-zone-add`).addEventListener("click", () => this.addZoneBoundary(side));
      this.$(`lab-${side}-zone-clear`).addEventListener("click", () => this.clearZones(side));
    }
    this.$("lab-clear-patch").addEventListener("click", () => {
      this.bPatch = null;
      this.paintBPatch();
      this.refreshPreview();
    });
    for (let i = 0; i < 3; i++) {
      this.$("lab-preset-" + i).addEventListener("click", () => {
        this.applyPreset(i, false);
        this.refreshPreview();
      });
    }
    this.$("lab-guide-btn").addEventListener("click", () => this.toggleGuide(true));
    this.$("lab-guide-backdrop").addEventListener("click", (e) => {
      if (e.target === this.$("lab-guide-backdrop") || e.target.hasAttribute("data-close")) {
        this.toggleGuide(false);
      }
    });
  },
  paintSideB() {
    this.$("lab-b-wrap").classList.toggle("hidden", this.sameFloor);
  },
  paintBPatch() {
    const note = this.$("lab-bpatch-note");
    if (!this.bPatch) {
      note.classList.add("hidden");
      this.$("lab-clear-patch").classList.add("hidden");
      return;
    }
    note.classList.remove("hidden");
    this.$("lab-clear-patch").classList.remove("hidden");
    note.innerHTML = `B = your floor + <b>${this.esc(this.editWords(this.bPatch))}</b> (from Suggest fixes / preset).`;
  },
  /* ---------------- FloorConfig ---------------- */
  num(id, lo, hi, dflt) {
    const el = this.$(id);
    let v = parseFloat(el.value);
    if (!Number.isFinite(v)) v = dflt;
    return Math.max(lo, Math.min(hi, v));
  },
  int(id, lo, hi, dflt) {
    return Math.round(this.num(id, lo, hi, dflt));
  },
  parseZones(text, nAisles) {
    const t = (text || "").trim();
    if (!t) return null;
    const zs = t.split(/[,\s]+/).filter(Boolean).map((s) => parseInt(s, 10));
    if (zs.some((z) => !Number.isInteger(z))) throw new Error("zones must be aisle numbers like “11, 22”.");
    const uniq = Array.from(new Set(zs)).sort((a, b) => a - b);
    if (uniq.some((z) => z < 1 || z >= nAisles)) {
      throw new Error(`zone boundaries need 1 <= z < aisles (${nAisles}).`);
    }
    if (uniq.join() !== zs.slice().sort((a, b) => a - b).join()) {
      throw new Error("zones must be sorted aisle numbers without repeats.");
    }
    return uniq;
  },
  readSide(side) {
    const B = this.presets.bounds;
    const nAisles = this.int(`lab-${side}-aisles`, B.layout.n_aisles[0], B.layout.n_aisles[1], 32);
    const layout = {
      n_aisles: nAisles,
      bays_per_side: this.int(`lab-${side}-length`, B.layout.bays_per_side[0], B.layout.bays_per_side[1], 32),
      n_blocks: this.int(`lab-${side}-blocks`, B.layout.n_blocks[0], B.layout.n_blocks[1], 1),
      depot: this.$(`lab-${side}-depot`).value,
      n_pack_stations: this.int(`lab-${side}-stations`, B.layout.n_pack_stations[0], B.layout.n_pack_stations[1], 4),
      n_docks: this.int(`lab-${side}-docks`, B.layout.n_docks[0], B.layout.n_docks[1], 3),
      narrow: this.$(`lab-${side}-narrow`).checked,
      flow: this.$(`lab-${side}-flow`).value,
    };
    const bestUse = this.$(`lab-${side}-best-use`).checked;
    const best = bestUse ? this.num(`lab-${side}-best`, 0, 60, 25) / 100 : null;
    return {
      layout,
      best_seller_frac: best,
      zones: this.parseZones(this.$(`lab-${side}-zones`).value, nAisles),
      crew: {
        pickers: this.int(`lab-${side}-pickers`, B.crew.pickers[0], B.crew.pickers[1], 10),
        packers: this.int(`lab-${side}-packers`, B.crew.packers[0], B.crew.packers[1], 4),
        flex: this.int(`lab-${side}-flex`, B.crew.flex[0], B.crew.flex[1], 4),
      },
      day: {
        family: this.$("lab-family").value,
        seed: this.int("lab-seed", B.seed[0], B.seed[1], 101),
        demand: this.num("lab-demand", B.demand[0], B.demand[1], 1.0),
      },
      policy: this.$(`lab-${side}-policy`).value,
      policy_params: {},
    };
  },
  mergePatch(config, patch) {
    // Client mirror of opsr.lab.config.apply_patch (shallow per-key merge).
    const out = JSON.parse(JSON.stringify(config));
    for (const key of Object.keys(patch || {})) {
      const v = patch[key];
      if (v && typeof v === "object" && !Array.isArray(v) &&
          out[key] && typeof out[key] === "object" && !Array.isArray(out[key])) {
        out[key] = { ...out[key], ...JSON.parse(JSON.stringify(v)) };
      } else {
        out[key] = JSON.parse(JSON.stringify(v));
      }
    }
    return out;
  },
  readConfigs() {
    const a = this.readSide("a");
    let b;
    if (this.sameFloor) {
      b = JSON.parse(JSON.stringify(a));
      if (this.bPatch) b = this.mergePatch(b, this.bPatch);
      b.policy = this.$("lab-b-policy").value;
    } else {
      b = this.readSide("b");
      b.day = JSON.parse(JSON.stringify(a.day)); // one shared day to compare fairly
      if (this.bPatch) b = this.mergePatch(b, this.bPatch);
    }
    return { a, b };
  },
  syncInputs(config, side) {
    // Push a FloorConfig back into one side's inputs (presets, Try-it).
    const L = config.layout;
    const set = (k, v) => {
      this.$(`lab-${side}-${k}`).value = v;
      this.$(`lab-${side}-${k}-v`).textContent = v;
    };
    set("aisles", L.n_aisles); set("length", L.bays_per_side);
    set("blocks", L.n_blocks); set("stations", L.n_pack_stations);
    set("docks", L.n_docks);
    this.$(`lab-${side}-depot`).value = L.depot;
    this.$(`lab-${side}-flow`).value = L.flow;
    this.$(`lab-${side}-narrow`).checked = !!L.narrow;
    if (config.best_seller_frac === null) {
      this.$(`lab-${side}-best-use`).checked = false;
      this.$(`lab-${side}-best-v`).textContent = "off";
    } else {
      this.$(`lab-${side}-best-use`).checked = true;
      this.$(`lab-${side}-best`).value = Math.round(100 * config.best_seller_frac);
      this.$(`lab-${side}-best-v`).textContent = `${Math.round(100 * config.best_seller_frac)}%`;
    }
    this.$(`lab-${side}-zones`).value = (config.zones || []).join(", ");
    this.$(`lab-${side}-pickers`).value = config.crew.pickers;
    this.$(`lab-${side}-packers`).value = config.crew.packers;
    this.$(`lab-${side}-flex`).value = config.crew.flex;
    this.$(`lab-${side}-policy`).value = config.policy;
  },
  applyPreset(i, silent) {
    const D = this.presets.defaults;
    const fresh = () => JSON.parse(JSON.stringify(D));
    let a = fresh(), b = fresh();
    a.policy = "fifo";
    b.policy = this.presets.policies.some((p) => p.id === "ai") ? "ai" : "template";
    if (i === 1) {
      const gens = this.presets.policies.filter((p) => p.id.startsWith("ai_gen:"));
      a.policy = gens.some((p) => p.id === "ai_gen:1") ? "ai_gen:1"
        : gens.length ? gens[0].id : "template";
      b.policy = this.presets.policies.some((p) => p.id === "ai") ? "ai" : "template";
    }
    this.bPatch = null;
    if (i === 2) {
      // Your floor vs your floor + one change: keep today's A, B adds the fast area.
      try { a = this.readSide("a"); } catch (e) { /* keep defaults */ }
      b = JSON.parse(JSON.stringify(a));
      if ((a.best_seller_frac || 0) !== 0.25) this.bPatch = { best_seller_frac: 0.25 };
      else this.bPatch = { layout: { n_pack_stations: Math.min(8, a.layout.n_pack_stations + 1) } };
      b = this.mergePatch(b, this.bPatch);
    }
    this.sameFloor = true;
    this.$("lab-same").checked = true;
    this.paintSideB();
    this.syncInputs(a, "a");
    this.syncInputs(b, "b");
    this.$("lab-family").value = a.day.family;
    this.$("lab-seed").value = a.day.seed;
    this.$("lab-demand").value = a.day.demand;
    this.$("lab-demand-v").textContent = Number(a.day.demand).toFixed(2);
    this.paintBPatch();
    if (!silent) this.setStatus(`Preset “${["Simple vs AI rules", "AI generation 1 vs final", "Your floor vs your floor + one change"][i]}” loaded — press Run.`);
  },
  setStatus(text) { this.$("lab-status").textContent = text; },

  /* ---------------- instant geometry preview ---------------- */
  geomKey(layout, frac, zones, crew) {
    return JSON.stringify([layout, frac, zones || null,
                           crew ? crew.pickers : null]);
  },
  async fetchGeometry(layout, frac, zones, crew) {
    const key = this.geomKey(layout, frac, zones, crew);
    if (!this.geomCache.has(key)) {
      const body = { layout, best_seller_frac: frac };
      if (zones !== undefined) body.zones = zones;
      if (crew !== undefined) body.crew = { pickers: crew.pickers };
      const g = await this.postJSON("/api/lab/geometry", body);
      this.geomCache.set(key, g);
    }
    return this.geomCache.get(key);
  },
  zoneLabels(geom) {
    // "Zone 1 - 4 pickers" nameplates from /api/lab/geometry outlines.
    const outlines = (geom && geom.zones) || [];
    if (!outlines.length) return [];
    return outlines.map((o) => {
      const n = (o.pickers || []).length;
      return `Zone ${o.zone + 1} - ${n} picker${n === 1 ? "" : "s"}`;
    });
  },
  previewPayload(geom, label, full) {
    // Minimal animation payload: real layout, no workers or orders, so the
    // floor redraws instantly while editing, before anything is simulated.
    const layout = {
      aisle_x: geom.aisle_x, cross_y: geom.cross_y,
      width: geom.width, depth: geom.depth,
      depot: geom.depot, pack_drop: geom.pack_drop, reserve: geom.reserve,
      receiving: full.flow === "I" ? [geom.width - 0.5, geom.cross_y[geom.cross_y.length - 1]]
                                   : [0.5, geom.cross_y[0]],
      break_room: [0.5, geom.depth - 0.5],
      stations: geom.stations, docks: geom.docks, slots: geom.slots,
      narrow: !!full.narrow, n_blocks: geom.cross_y.length - 1,
      n_aisles: geom.aisle_x.length, flow: full.flow, name: "lab-preview",
    };
    return {
      label, layout,
      workers: [], stations: [], trucks: [], trucks_out: [],
      orders: [], olife: [], picks: [], packs: [], replen: [], breaks: [],
      pick_lines: [], slot_dark: [], equip: {},
      series: { cost: [], waiting: [], staged: [] },
      shift_end: 510, horizon: 570, end_time: 570,
      metrics: {}, scenario: "preview",
    };
  },
  sideTitle(side, cfg) {
    const pol = (this.presets.policies.find((p) => p.id === cfg.policy) || {}).label || cfg.policy;
    return `${side} — ${pol}`;
  },
  async refreshPreview() {
    if (!this.ready) return;
    let cfgs;
    try {
      cfgs = this.readConfigs();
    } catch (e) {
      this.setStatus(`Cannot preview: ${e.message}`);
      return;
    }
    this.setStatus("Drawing your floor…");
    try {
      const [ga, gb] = await Promise.all([
        this.fetchGeometry(cfgs.a.layout, cfgs.a.best_seller_frac,
                           cfgs.a.zones, cfgs.a.crew),
        this.sameFloor && !this.bPatch
          ? this.fetchGeometry(cfgs.a.layout, cfgs.a.best_seller_frac,
                               cfgs.a.zones, cfgs.a.crew)
          : this.fetchGeometry(cfgs.b.layout, cfgs.b.best_seller_frac,
                               cfgs.b.zones, cfgs.b.crew),
      ]);
      const pa = this.previewPayload(ga, this.sideTitle("A", cfgs.a), cfgs.a.layout);
      const pb = this.previewPayload(
        this.sameFloor && !this.bPatch ? ga : gb,
        this.sideTitle("B", cfgs.b),
        (this.sameFloor && !this.bPatch ? cfgs.a : cfgs.b).layout);
      this.mountFloors([pa, pb], [
        { heat: null, bestSeller: ga.best_seller, bestFrac: cfgs.a.best_seller_frac, zones: cfgs.a.zones, zoneLabels: this.zoneLabels(ga) },
        { heat: null, bestSeller: (this.sameFloor && !this.bPatch ? ga : gb).best_seller,
          bestFrac: (this.sameFloor && !this.bPatch ? cfgs.a : cfgs.b).best_seller_frac,
          zones: (this.sameFloor && !this.bPatch ? cfgs.a : cfgs.b).zones,
          zoneLabels: this.zoneLabels(this.sameFloor && !this.bPatch ? ga : gb) },
      ], { t: 0, play: false });
      this.result = null;
      this.dueA = this.dueB = null;
      this.renderScores(null, null);
      this.setStatus(this.sameFloor && !this.bPatch
        ? "Preview: both sides share your floor — press Run to simulate the day."
        : "Preview: A and B floors differ — press Run to simulate the day.");
    } catch (e) {
      this.setStatus(`Preview failed: ${e.message}`);
    }
  },
  mountFloors(payloads, floors, clock) {
    if (this.ctl) { try { this.ctl.destroy(); } catch (e) { /* ignore */ } this.ctl = null; }
    const box = this.$("lab-floors");
    box.innerHTML = "";
    if (!window.OpsDCFloor || typeof window.OpsDCFloor.mount !== "function") {
      box.innerHTML = `<div class="card empty"><h2>Floor engine missing</h2>` +
        `<p><code>/assets/dc_floor.js</code> did not load.</p></div>`;
      return;
    }
    const q = this.qs();
    this.ctl = window.OpsDCFloor.mount(box, payloads, {
      t: clock && clock.t !== undefined ? clock.t : q.t,
      play: clock && clock.play !== undefined ? clock.play : !!q.play,
      speed: 15,
      lab: {
        floors,
        showHeat: this.showHeat,
        showTrails: this.showTrails,
        onBestSellerChange: (frac, live, fi) => this.onBestDrag(frac, live, fi),
        onZoneChange: (zones, fi) => this.onZoneDrag(zones, fi),
      },
    });
    this.lastMinute = -1;
    this.ctl.on("time", (t) => this.onTick(t));
  },
  onBestDrag(frac, live, fi) {
    // The pink ★ edge on floor fi sets that side's best-seller fraction.
    const side = this.sameFloor ? "a" : (fi === 0 ? "a" : "b");
    this.$(`lab-${side}-best-use`).checked = frac > 0;
    this.$(`lab-${side}-best`).value = Math.round(frac * 100);
    this.$(`lab-${side}-best-v`).textContent = frac > 0 ? `${Math.round(frac * 100)}%` : "off";
    if (!live) this.refreshPreview();
  },
  onZoneDrag(zones, fi) {
    const side = this.sameFloor ? "a" : (fi === 0 ? "a" : "b");
    this.$(`lab-${side}-zones`).value = zones.join(", ");
    this.refreshPreview();
  },
  zoneSide(fi) {
    // Which config side a floor's zone buttons act on.
    return this.sameFloor ? "a" : (fi === 0 ? "a" : "b");
  },
  currentZones(side) {
    const nAisles = this.int(`lab-${side}-aisles`,
      this.presets.bounds.layout.n_aisles[0],
      this.presets.bounds.layout.n_aisles[1], 32);
    let zones = [];
    try {
      zones = this.parseZones(this.$(`lab-${side}-zones`).value, nAisles) || [];
    } catch (e) { zones = []; }
    return { zones, nAisles };
  },
  addZoneBoundary(side) {
    // Split the widest zone in the middle; the new edge can then be dragged.
    const { zones, nAisles } = this.currentZones(side);
    const edges = [0, ...zones, nAisles];
    let best = 0, bestW = -1;
    for (let i = 0; i + 1 < edges.length; i++) {
      if (edges[i + 1] - edges[i] > bestW) {
        bestW = edges[i + 1] - edges[i]; best = i;
      }
    }
    if (bestW < 2) {
      this.setStatus("No room for another zone boundary — every zone is one aisle wide.");
      return;
    }
    const mid = edges[best] + Math.floor(bestW / 2);
    const next = [...zones, mid].sort((x, y) => x - y);
    this.$(`lab-${side}-zones`).value = next.join(", ");
    this.setStatus(`Zone boundary added at aisle ${mid} — drag the white dashed line to move it.`);
    this.refreshPreview();
  },
  clearZones(side) {
    this.$(`lab-${side}-zones`).value = "";
    this.setStatus("Zones cleared — one crew works the whole floor.");
    this.refreshPreview();
  },
  /* ---------------- Run A vs B ---------------- */
  async run(scrollToWhy) {
    if (!this.ready) return;
    if (this.runTimer) return;
    let cfgs;
    try {
      cfgs = this.readConfigs();
    } catch (e) {
      this.setStatus(`Cannot run: ${e.message}`);
      return;
    }
    this.$("lab-run").disabled = true;
    this.$("lab-compare").disabled = true;
    this.showProgress(0.05);
    this.setStatus("Starting the day on both floors…");
    this.$("lab-why").classList.add("hidden");
    this.$("lab-suggest-list").innerHTML = "";
    this.$("lab-suggest-note").classList.add("hidden");
    let job;
    try {
      job = await this.postJSON("/api/lab/run", cfgs);
    } catch (e) {
      this.setStatus(`Run failed to start: ${e.message}`);
      this.hideProgress();
      this.$("lab-run").disabled = false;
      this.$("lab-compare").disabled = false;
      return;
    }
    const deadline = Date.now() + 20 * 60 * 1000;
    await new Promise((resolve) => {
      this.runTimer = setInterval(async () => {
        if (Date.now() > deadline) {
          clearInterval(this.runTimer); this.runTimer = null;
          this.setStatus("Timed out waiting; the job continues on the server.");
          this.hideProgress();
          this.$("lab-run").disabled = false;
          this.$("lab-compare").disabled = false;
          resolve();
          return;
        }
        let st;
        try {
          st = await this.getJSON(`/api/lab/run/${job.job}`);
        } catch (e) {
          this.setStatus(`Polling failed: ${e.message} — retrying…`);
          return;
        }
        this.showProgress(st.progress || 0.1);
        if (st.status === "done") {
          clearInterval(this.runTimer); this.runTimer = null;
          this.hideProgress();
          this.$("lab-run").disabled = false;
          this.$("lab-compare").disabled = false;
          this.onRunDone(st, cfgs);
          resolve();
        } else if (st.status === "error") {
          clearInterval(this.runTimer); this.runTimer = null;
          this.hideProgress();
          this.$("lab-run").disabled = false;
          this.$("lab-compare").disabled = false;
          this.setStatus(`Run failed: ${st.error || "unknown error"}`);
          resolve();
        } else {
          this.setStatus(`Simulating the day… ${Math.round(100 * (st.progress || 0))}%`);
        }
      }, 2000);
    });
    if (scrollToWhy && this.result) {
      this.$("lab-why").scrollIntoView({ behavior: "smooth", block: "start" });
    }
  },
  async onRunDone(st, cfgs) {
    this.result = st;
    this.dueA = this.dueByMinute(st.a.payload);
    this.dueB = this.dueByMinute(st.b.payload);
    // Best-seller outlines come from instant geometry (same layout + fraction).
    let ga = null, gb = null;
    try {
      [ga, gb] = await Promise.all([
        this.fetchGeometry(cfgs.a.layout, cfgs.a.best_seller_frac,
                           cfgs.a.zones, cfgs.a.crew),
        (this.sameFloor && !this.bPatch)
          ? this.fetchGeometry(cfgs.a.layout, cfgs.a.best_seller_frac,
                               cfgs.a.zones, cfgs.a.crew)
          : this.fetchGeometry(cfgs.b.layout, cfgs.b.best_seller_frac,
                               cfgs.b.zones, cfgs.b.crew),
      ]);
    } catch (e) { /* floors still play without the pink wash */ }
    const pa = st.a.payload;
    const pb = st.b.payload;
    pa.label = this.sideTitle("A", cfgs.a);
    pb.label = this.sideTitle("B", cfgs.b);
    const sideB = (this.sameFloor && !this.bPatch) ? cfgs.a : cfgs.b;
    this.mountFloors([pa, pb], [
      { heat: st.a.analysis.heat, bestSeller: ga ? ga.best_seller : [],
        bestFrac: cfgs.a.best_seller_frac, zones: cfgs.a.zones,
        zoneLabels: ga ? this.zoneLabels(ga) : [] },
      { heat: st.b.analysis.heat, bestSeller: gb ? gb.best_seller : [],
        bestFrac: sideB.best_seller_frac, zones: sideB.zones,
        zoneLabels: gb ? this.zoneLabels(gb) : [] },
    ], { t: 0, play: true });
    const ta = st.a.analysis.totals, tb = st.b.analysis.totals;
    this.setStatus(
      `Done — A: $${ta.cost_per_order.toFixed(2)}/order, ` +
      `${(100 * ta.on_time_rate).toFixed(1)}% on time · B: $${tb.cost_per_order.toFixed(2)}/order, ` +
      `${(100 * tb.on_time_rate).toFixed(1)}% on time. Playing the day.`);
    this.renderWhy();
    this.$("lab-why").classList.remove("hidden");
  },
  showProgress(frac) {
    this.$("lab-progress").classList.remove("hidden");
    this.$("lab-progress").querySelector(".bar").style.width = `${Math.round(100 * frac)}%`;
  },
  hideProgress() { this.$("lab-progress").classList.add("hidden"); },

  /* ---------------- live scoreboards ---------------- */
  dueByMinute(payload) {
    const horizon = payload.horizon || 570;
    const due = new Array(horizon + 1).fill(0);
    const orders = payload.orders || [];
    for (const row of orders) {
      if (row.length > 3 && row[3] >= 0) {
        const m = Math.max(0, Math.min(horizon, Math.floor(row[1])));
        due[m]++;
      }
    }
    for (let m = 1; m <= horizon; m++) due[m] += due[m - 1];
    return due;
  },
  scoreAt(side, m) {
    const tl = side.analysis.timeline;
    const n = tl.minute.length;
    const i = Math.max(0, Math.min(n - 1, Math.floor(m)));
    const on = tl.shipped_on_time[i], late = tl.shipped_late[i];
    const shipped = on + late;
    const due = (side === this.result.a ? this.dueA : this.dueB) || [];
    const unsh = Math.max(0, (due[i] || 0) - shipped);
    const walk = tl.walking_km[i];
    const cost = tl.cost[i];
    return { on, late, unsh, wait: unsh, walk, cost, cpo: shipped > 0 ? cost / shipped : 0 };
  },
  onTick(t) {
    if (!this.result) return;
    const m = Math.floor(t);
    if (m === this.lastMinute) return;
    this.lastMinute = m;
    this.renderScores(this.scoreAt(this.result.a, m), this.scoreAt(this.result.b, m));
  },
  renderScores(sa, sb) {
    // One live board per floor, directly under its title: On time, Late,
    // Waiting (not shipped yet), Walking km, Cost per order so far.
    // The leading side's tile is highlighted; the trailing side is dimmed.
    const floors = document.querySelectorAll("#lab-floors .op-floor");
    const pairs = [[floors[0], sa, sb], [floors[1], sb, sa]];
    for (const [box, s, other] of pairs) {
      if (!box) continue;
      if (!s) {
        box.querySelectorAll('[data-lab-tile]').forEach((el) => { el.textContent = "—"; });
        box.querySelectorAll(".lab-live-tile").forEach((el) => {
          el.classList.remove("better"); el.classList.remove("worse");
        });
        continue;
      }
      const cells = [
        ["on", String(s.on), other ? s.on - other.on : 0, true],
        ["late", String(s.late), other ? other.late - s.late : 0, false],
        ["wait", String(s.wait), other ? other.wait - s.wait : 0, false],
        ["walk", `${s.walk.toFixed(1)} km`, other ? other.walk - s.walk : 0, false],
        ["cpo", `$${s.cpo.toFixed(2)}`, other ? other.cpo - s.cpo : 0, false],
      ];
      for (const [k, text, edge, higherWins] of cells) {
        const tile = box.querySelector(`[data-tile="${k}"]`);
        if (!tile) continue;
        tile.querySelector(".op-tile-val, [data-lab-tile]").textContent = text;
        void higherWins;
        tile.classList.toggle("better", !!other && edge > 0);
        tile.classList.toggle("worse", !!other && edge < 0);
      }
    }
  },

  /* ---------------- Why B is better (or worse), over the full day ---------------- */
  renderWhy() {
    const { a, b, compare } = this.result;
    const dcpo = compare.diffs.cost_per_order
      ? compare.diffs.cost_per_order.delta_b_minus_a : 0;
    const head = this.$("lab-why-title");
    if (Math.abs(dcpo) < 0.005) {
      head.innerHTML = `Why B is <span class="verdict-better">tied with A</span> <span class="muted">over the full day</span>`;
    } else if (dcpo < 0) {
      head.innerHTML = `Why B is <span class="verdict-better">better</span> ` +
        `<span class="muted">($${Math.abs(dcpo).toFixed(2)} less per order, over the full day)</span>`;
    } else {
      head.innerHTML = `Why B is <span class="verdict-worse">worse</span> ` +
        `<span class="muted">($${Math.abs(dcpo).toFixed(2)} more per order, over the full day)</span>`;
    }
    // One-sentence verdict from the backend, then where B wins and loses.
    const headline = compare.headline
      || (Math.abs(dcpo) < 0.005
        ? "A and B finish the day tied on cost per order."
        : dcpo < 0 ? `B beats A by $${Math.abs(dcpo).toFixed(2)} per order over the full day.`
                   : `B trails A by $${Math.abs(dcpo).toFixed(2)} per order over the full day.`);
    this.$("lab-why-headline").textContent = headline;
    const cap = compare.capacity;
    if (typeof cap === "string" && cap) {
      this.$("lab-why-capacity").textContent = cap;
      this.$("lab-why-capacity").classList.remove("hidden");
    } else {
      this.$("lab-why-capacity").classList.add("hidden");
    }
    const better = compare.better, worse = compare.worse;
    if (Array.isArray(better) && Array.isArray(worse)) {
      this.$("lab-why-split").classList.remove("hidden");
      this.$("lab-why-sent-wrap").classList.add("hidden");
      this.$("lab-why-better").innerHTML = better.length
        ? better.map((s) => `<li>${this.esc(s)}</li>`).join("")
        : `<li class="muted">Nothing — B beats A nowhere today.</li>`;
      this.$("lab-why-worse").innerHTML = worse.length
        ? worse.map((s) => `<li>${this.esc(s)}</li>`).join("")
        : `<li class="muted">Nothing — B trails A nowhere today.</li>`;
    } else {
      this.$("lab-why-split").classList.add("hidden");
      this.$("lab-why-sent-wrap").classList.remove("hidden");
      this.$("lab-why-sent").innerHTML = compare.sentences.map((s) =>
        `<li>${this.esc(s)}</li>`).join("");
    }
    this.renderTimeUse(a.analysis.time_use, b.analysis.time_use);
    this.renderLateCauses(a.analysis.late_causes, b.analysis.late_causes);
    this.renderRules(a.rule, b.rule);
  },
  aggTimeUse(tu) {
    const cats = ["walking", "picking", "packing", "waiting", "break"];
    const out = {};
    for (const c of cats) out[c] = 0;
    for (const role of Object.values(tu || {})) {
      const mins = role.minutes || {};
      for (const c of cats) out[c] += mins[c] || 0;
    }
    return out;
  },
  renderTimeUse(tua, tub) {
    const A = this.aggTimeUse(tua), B = this.aggTimeUse(tub);
    const names = {
      walking: "walking the aisles", picking: "picking at the shelf",
      packing: "packing orders", waiting: "waiting for work", break: "on break",
    };
    const max = Math.max(1, ...Object.keys(names).map((k) => Math.max(A[k], B[k])));
    this.$("lab-timeuse").innerHTML =
      `<div class="lab-bar-key"><span><i class="a"></i>A</span><span><i class="b"></i>B</span></div>` +
      Object.keys(names).map((k) =>
        `<div class="lab-bar-row"><span class="nm"><b>${this.esc(names[k])}</b><br>` +
        `<span class="nums2">A ${Math.round(A[k])} · B ${Math.round(B[k])} min</span></span>` +
        `<span class="lab-bar-track"><i class="a" style="width:${(100 * A[k] / max).toFixed(1)}%"></i>` +
        `<i class="b" style="width:${(100 * B[k] / max).toFixed(1)}%"></i></span>` +
        `<span class="nums">${Math.round(B[k] - A[k]) >= 0 ? "+" : ""}${Math.round(B[k] - A[k])} min</span></div>`
      ).join("");
  },
  renderLateCauses(lca, lcb) {
    const countsA = (lca || {}).counts || {}, countsB = (lcb || {}).counts || {};
    const order = ["not picked yet", "being picked", "waiting for a packing station",
      "being packed", "packed, missed loading", "shelf empty (waiting for stock)"];
    const max = Math.max(1, ...order.map((k) => Math.max(countsA[k] || 0, countsB[k] || 0)));
    this.$("lab-latecause").innerHTML =
      `<div class="lab-bar-key"><span><i class="a"></i>A</span><span><i class="b"></i>B</span></div>` +
      order.map((k) =>
        `<div class="lab-bar-row"><span class="nm"><b>${this.esc(k)}</b><br>` +
        `<span class="nums2">A ${countsA[k] || 0} · B ${countsB[k] || 0}</span></span>` +
        `<span class="lab-bar-track"><i class="a" style="width:${(100 * (countsA[k] || 0) / max).toFixed(1)}%"></i>` +
        `<i class="b" style="width:${(100 * (countsB[k] || 0) / max).toFixed(1)}%"></i></span>` +
        `<span class="nums">${(countsB[k] || 0) - (countsA[k] || 0) >= 0 ? "+" : ""}${(countsB[k] || 0) - (countsA[k] || 0)}</span></div>`
      ).join("");
  },
  renderRules(ra, rb) {
    this.$("lab-rules").innerHTML = [["a", ra], ["b", rb]].map(([side, r]) => {
      const m = r.measured || {};
      const meas = m.orders_per_trip !== undefined
        ? `<p class="measured">Simulated today: ${m.orders_per_trip} orders per trip · ` +
          `${m.metres_per_line} walking metres per line` +
          (m.express_mean_ship !== null && m.express_mean_ship !== undefined
            ? ` · express orders out after ${m.express_mean_ship} min on average, ` +
              `standard after ${m.standard_mean_ship} min` : "") + `.</p>`
        : "";
      return `<div class="lab-rule"><h4><span class="tag-${side}">${side.toUpperCase()}</span>${this.esc(r.title)}</h4>` +
        `<p class="sum">${this.esc(r.summary)}</p>` +
        `<ul>${(r.bullets || []).map((b) => `<li>${this.esc(b)}</li>`).join("")}</ul>${meas}</div>`;
    }).join("");
  },

  /* ---------------- Suggest fixes ---------------- */
  editWords(patch) {
    const bits = [];
    const L = (patch.layout || {});
    if (patch.best_seller_frac !== undefined) {
      bits.push(patch.best_seller_frac === null ? "scenario slotting"
        : `best-seller area ${Math.round(100 * patch.best_seller_frac)}%`);
    }
    if (L.n_blocks !== undefined) bits.push(`${L.n_blocks} cross-aisles`);
    if (L.n_pack_stations !== undefined) bits.push(`${L.n_pack_stations} packing stations`);
    if (L.n_aisles !== undefined) bits.push(`${L.n_aisles} aisles`);
    if (L.bays_per_side !== undefined) bits.push(`length ${L.bays_per_side}`);
    if (L.n_docks !== undefined) bits.push(`${L.n_docks} docks`);
    if (L.depot !== undefined) bits.push(`depot on the ${L.depot}`);
    if (L.flow !== undefined) bits.push(`flow ${L.flow}`);
    if (L.narrow !== undefined) bits.push(L.narrow ? "narrow aisles" : "wide aisles");
    const C = (patch.crew || {});
    if (C.pickers !== undefined || C.packers !== undefined || C.flex !== undefined) {
      const cur = this.readConfigs().a.crew;
      bits.push(`${C.pickers !== undefined ? C.pickers : cur.pickers} pickers, ` +
        `${C.packers !== undefined ? C.packers : cur.packers} packers, ` +
        `${C.flex !== undefined ? C.flex : cur.flex} flex`);
    }
    const P = (patch.policy_params || {});
    const routeNames = ["S-shaped", "return", "largest gap", "combined", "nearest-neighbour"];
    for (const [k, v] of Object.entries(P)) {
      if (k === "batch_max_orders") bits.push(`carts of up to ${v} orders`);
      else if (k === "route_method_idx") bits.push(`${routeNames[v] || v} walking route`);
      else if (k === "express_bonus") bits.push(`express head-start ${v} min`);
      else if (k === "flex_pack_threshold") bits.push(`flex helps pack at ${v}x queue`);
      else if (k === "replen_slack") bits.push(`restock slack ${v}`);
      else if (k === "overtime_slack") bits.push(`overtime slack ${v}`);
      else if (k === "prefer_fast_station") bits.push(v ? "prefer the fastest station" : "any free station");
      else bits.push(`rule setting ${k} = ${v}`);
    }
    return bits.length ? bits.join(" + ") : "small rule tweak";
  },
  async suggest() {
    if (!this.ready || this.sugTimer) return;
    let cfg;
    try {
      cfg = this.readConfigs().a;
    } catch (e) {
      this.setStatus(`Cannot suggest: ${e.message}`);
      return;
    }
    this.$("lab-suggest").disabled = true;
    this.$("lab-suggest-list").innerHTML =
      `<p class="muted"><span class="spinner"></span>Testing floor fixes one by one…</p>`;
    this.setStatus("Suggesting verified fixes for A…");
    let job;
    try {
      job = await this.postJSON("/api/lab/suggest", { config: cfg });
    } catch (e) {
      this.$("lab-suggest-list").innerHTML = `<p class="muted">Suggest failed: ${this.esc(e.message)}</p>`;
      this.$("lab-suggest").disabled = false;
      return;
    }
    const deadline = Date.now() + 20 * 60 * 1000;
    await new Promise((resolve) => {
      this.sugTimer = setInterval(async () => {
        if (Date.now() > deadline) {
          clearInterval(this.sugTimer); this.sugTimer = null;
          this.$("lab-suggest-list").innerHTML = `<p class="muted">Timed out; the job continues on the server.</p>`;
          this.$("lab-suggest").disabled = false;
          resolve();
          return;
        }
        let st;
        try {
          st = await this.getJSON(`/api/lab/suggest/${job.job}`);
        } catch (e) {
          return; // keep polling
        }
        if (st.status === "done") {
          clearInterval(this.sugTimer); this.sugTimer = null;
          this.$("lab-suggest").disabled = false;
          this.renderSuggestions(st.suggestions || [], st.llm_note || "");
          this.setStatus(`Suggestions ready — ${(st.suggestions || []).filter((s) => s.verified).length} verified better.`);
          resolve();
        } else if (st.status === "error") {
          clearInterval(this.sugTimer); this.sugTimer = null;
          this.$("lab-suggest").disabled = false;
          this.$("lab-suggest-list").innerHTML =
            `<p class="muted">Suggest failed: ${this.esc(st.error || "unknown error")}</p>`;
          resolve();
        }
      }, 2000);
    });
  },
  renderSuggestions(list, note) {
    if (typeof note === "string" && note) {
      this.$("lab-suggest-note").textContent = note;
      this.$("lab-suggest-note").classList.remove("hidden");
    } else {
      this.$("lab-suggest-note").classList.add("hidden");
    }
    if (!list.length) {
      this.$("lab-suggest-list").innerHTML =
        `<p class="muted">No fixes tested well — try a different floor or day.</p>`;
      return;
    }
    this.$("lab-suggest-list").innerHTML = list.map((s, i) => {
      const d = s.deltas || {}, k = s.kpis || {};
      const money = (v) => `${v >= 0 ? "+" : ""}$${v.toFixed(2)}`;
      const pts = (v) => `${v >= 0 ? "+" : ""}${(100 * v).toFixed(1)} pts`;
      const km = (v) => `${v >= 0 ? "+" : ""}${v.toFixed(1)} km`;
      const late = (v) => `${v >= 0 ? "+" : ""}${Math.round(v)}`;
      const title = s.title || this.editWords(s.edit);
      const kind = s.kind || (s.origin === "llm" ? "AI idea" : "standard fix");
      return `<div class="lab-sug${s.verified ? " verified" : ""}">` +
        `<div class="row"><h4>${i + 1}. ${this.esc(title)}</h4>` +
        `<span class="badge kind">${this.esc(kind)}</span>` +
        (s.verified ? `<span class="badge ok">verified better</span>`
                    : `<span class="badge pend">not better</span>`) +
        `<button data-try="${i}">Try it on B</button></div>` +
        `<p class="reason">${this.esc(s.reason || "")}</p>` +
        `<p class="muted">After the change: $${k.cost_per_order !== undefined ? k.cost_per_order.toFixed(2) : "?"} per order · ` +
        `${k.on_time_rate !== undefined ? (100 * k.on_time_rate).toFixed(1) + "% on time" : "?"} · ` +
        `change: <b class="${d.cost_per_order < 0 ? "delta-pos" : "delta-neg"}">${money(d.cost_per_order || 0)}/order</b>, ` +
        `<b class="${d.on_time_rate >= 0 ? "delta-pos" : "delta-neg"}">${pts(d.on_time_rate || 0)} on-time</b>, ` +
        `<b>${km(d.walking_km || 0)} walking</b>, <b>${late(d.late_orders || 0)} late orders</b>.</p></div>`;
    }).join("");
    this.$("lab-suggest-list").querySelectorAll("[data-try]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const s = list[parseInt(btn.getAttribute("data-try"), 10)];
        this.bPatch = this.mergePatch(this.bPatch || {}, s.edit);
        this.sameFloor = true;
        this.$("lab-same").checked = true;
        this.paintSideB();
        this.paintBPatch();
        this.setStatus(`Trying “${this.editWords(s.edit)}” on B — re-running A vs B…`);
        this.run(false);
      });
    });
  },

  /* ---------------- "?" guide ---------------- */
  toggleGuide(show) {
    this.$("lab-guide-backdrop").style.display = show ? "" : "none";
  },
};
window.LabTab = LabTab;
