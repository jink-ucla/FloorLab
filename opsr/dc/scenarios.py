"""DC scenarios (SPEC_DC 3). Deterministic generation; separate Random streams."""
from __future__ import annotations

import bisect
import copy
import math
import random
from dataclasses import dataclass, field


DC_BASE: dict = {
    "shift_end": 510.0,
    "horizon": 570.0,
    "arrival_end": 450.0,
    "daily_volume": 2050,
    "backlog_frac": 0.25,
    "hourly_profile": [0.6, 0.8, 2.0, 1.8, 1.0, 0.8, 0.5, 0.5],
    "walk_m_per_min": 60.0,
    "pick_line_min": 0.15,
    "pick_unit_min": 0.05,
    "tour_setup_min": 0.5,
    "drop_min": 0.5,
    "cart_max_orders": 12,
    "cart_max_units": 40,
    "pack_base_min": 0.6,
    "pack_line_min": 0.12,
    "pack_unit_min": 0.04,
    "conveyor_min": 2.0,
    "replen_handle_min": 2.0,
    "slot_capacity": 48,
    "slot_min": 12,
    "n_sku": 2000,
    "zipf_exponent": 1.0,
    "slotting": "velocity",
    "absence_p": 0.05,
    "wage_per_hour": 22.0,
    "overtime_mult": 1.5,
    "load_cutoff_min": 15.0,
    "penalty_late": {"standard": 4.0, "express": 12.0},
    "penalty_unshipped": {"standard": 10.0, "express": 30.0},
    "express_share": 0.25,
    "truck_departs": [240.0, 390.0, 510.0, 555.0],
    "truck_ids": ["T1", "T2", "T3", "T4"],
    "station_speeds": {"P1": 1.0, "P2": 1.0, "P3": 0.9, "P4": 0.9},
    "station_mtbf": 2400.0,
    "conveyor_mtbf": 7200.0,
    "station_mttr": 40.0,
    "conveyor_mttr": 60.0,
    "repair_sigma": 0.5,
}

DC_FAMILIES: dict = {
    "normal": {},
    "peak": {"volume_mult": 1.25, "backlog_mult": 1.0},
    "promo_spike": {"spike_mult": 2.0, "spike_len": 90.0, "spike_low": 120.0, "spike_high": 300.0},
    "station_failure": {"down_len": 120.0, "down_low": 60.0, "down_high": 300.0},
    "conveyor_down": {"down_len": 210.0, "down_low": 180.0, "down_high": 370.0},
    "short_staffed": {"absence_p": 0.15},
    "replen_stress": {"slot_capacity": 15, "slot_min": 5, "zipf_exponent": 1.25},
    "early_truck": {"truck_departs": [240.0, 360.0, 510.0, 555.0]},
}

# Roster: 10 pickers, 4 packers, 4 flex. (W01-W10 pick, W11-W14 pack, W15-W18 flex)
_ROSTER_SKILLS = (
    [({"pick": 1.0, "pack": 0.0, "replenish": 0.0})] * 10
    + [({"pick": 0.0, "pack": 1.0, "replenish": 0.0})] * 4
    + [({"pick": 0.9, "pack": 0.9, "replenish": 1.0})] * 4
)
_ROSTER_IDS = [f"W{i:02d}" for i in range(1, 19)]
_ROSTER_SPEEDS: list[float] | None = None


def _roster_speeds() -> list[float]:
    """Same crew in every scenario: fixed stream, lognormal(0,0.12) clipped."""
    global _ROSTER_SPEEDS
    if _ROSTER_SPEEDS is None:
        rng = random.Random("dc-roster-v1")
        out = []
        for _ in _ROSTER_IDS:
            v = rng.lognormvariate(0.0, 0.12)
            out.append(min(1.30, max(0.75, v)))
        _ROSTER_SPEEDS = out
    return list(_ROSTER_SPEEDS)


@dataclass(frozen=True)
class DCScenarioSpec:
    family: str
    seed: int
    layout: str = "classic_1block_U"
    overrides: dict = field(default_factory=dict, compare=True)

    @property
    def name(self) -> str:
        base = f"{self.family}:{self.seed}@{self.layout}"
        if self.overrides:
            return base + "+"
        return base

    def to_dict(self) -> dict:
        return {
            "family": self.family,
            "seed": int(self.seed),
            "layout": self.layout,
            "overrides": copy.deepcopy(self.overrides),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "DCScenarioSpec":
        return cls(
            family=d["family"],
            seed=int(d["seed"]),
            layout=d.get("layout", "classic_1block_U"),
            overrides=copy.deepcopy(d.get("overrides", {})),
        )


def parse_dc_spec(name: str) -> DCScenarioSpec:
    """Parse 'family:seed@layout[+]' (overrides not encoded; '@layout' optional)."""
    s = name.strip()
    plus = s.endswith("+")
    if plus:
        s = s[:-1]
    if "@" in s:
        left, layout = s.split("@", 1)
    else:
        left, layout = s, "classic_1block_U"
    if ":" not in left:
        raise ValueError(f"bad dc spec name: {name!r}")
    family, seed = left.split(":", 1)
    return DCScenarioSpec(family=family, seed=int(seed), layout=layout,
                          overrides={} if not plus else {"_": True})


@dataclass(frozen=True)
class DCOrderLine:
    sku: int
    slot: str
    aisle: int
    block: int
    x: float
    y: float
    qty: int


@dataclass(frozen=True)
class DCOrder:
    id: int
    arrival: float
    service: str  # express | standard
    promised: str  # T1..T3 or NEXT
    promised_departs: float | None
    lines: tuple
    units: int


@dataclass(frozen=True)
class DCWorker:
    id: str
    skills: dict
    speed: float
    break_group: int


@dataclass
class DCScenario:
    name: str
    family: str
    seed: int
    layout: str
    config: dict
    workers: list
    absent: list
    orders: list
    trucks: list
    slots: dict  # slot_id -> {sku,x,y,aisle,block}
    sku_to_slot: dict
    stock_init: dict
    slot_capacity: int
    slot_min: int
    equipment_downs: list  # [(equip, start, end)]


def _load_layout(name: str):
    from opsr.dc.layout import build_layout  # type: ignore

    return build_layout(name)


def _zipf_weights(n: int, s: float) -> list[float]:
    return [1.0 / ((k + 1) ** s) for k in range(n)]


def _sample_zipf(rng: random.Random, cum: list[float]) -> int:
    r = rng.random() * cum[-1]
    return bisect.bisect_left(cum, r)


def _geometric_extra(rng: random.Random, p: float) -> int:
    # extra lines beyond the first; mean (1-p)/p
    k = 0
    while rng.random() > p:
        k += 1
        if k > 20:
            break
    return k


def _lognormal_mean(mean: float, sigma: float, rng: random.Random) -> float:
    mu = math.log(mean) - 0.5 * sigma * sigma
    return math.exp(rng.normalvariate(mu, sigma))


# -- FloorLab picker zones (LAB-ZONES) ------------------------------------------
# A zone split is a sorted list of aisle indices where a new zone starts, e.g.
# [11, 22] on a 32-aisle floor means aisles 0-10, 11-21 and 22-31. The split
# travels as override ``zones`` (None or absent = today's engine, unchanged).

def normalize_zones(boundaries: list | None, n_aisles: int) -> list | None:
    """Validate a zone boundary list; return a sorted list or None.

    Raises ValueError naming ``zones`` when the list is empty, unsorted,
    duplicated, non-integer, or outside ``1 <= z < n_aisles``.
    """
    if boundaries is None:
        return None
    if not isinstance(boundaries, list) or not boundaries:
        raise ValueError("zones must be null or a non-empty list of "
                         "aisle indices")
    vals = []
    for b in boundaries:
        if isinstance(b, bool) or not isinstance(b, int):
            raise ValueError("zones must be null or a non-empty list of "
                             f"aisle indices (got {b!r})")
        vals.append(int(b))
    if sorted(vals) != vals or len(set(vals)) != len(vals):
        raise ValueError("zones must be sorted aisle indices without "
                         "duplicates")
    for b in vals:
        if not 1 <= b < int(n_aisles):
            raise ValueError("zone boundaries must satisfy 1 <= z < "
                             f"n_aisles ({n_aisles}); got {b}")
    return vals


def zone_of_aisle(boundaries: list, aisle: int) -> int:
    """Zone index of an aisle (bisect_right over the boundary list)."""
    return bisect.bisect_right(list(boundaries or []), int(aisle))


def zone_ranges(boundaries: list | None, n_aisles: int) -> list[tuple]:
    """Inclusive (aisle_lo, aisle_hi) per zone, covering every aisle."""
    bounds = list(boundaries or [])
    edges = [0] + bounds + [int(n_aisles)]
    return [(edges[i], edges[i + 1] - 1) for i in range(len(edges) - 1)]


def equal_zones(n_aisles: int, n_zones: int) -> list:
    """Even aisle split into n_zones zones (boundaries only; [] for one)."""
    n = max(1, int(n_aisles))
    k = max(1, min(int(n_zones), n))
    return [(i * n) // k for i in range(1, k)]


def assign_zone_pickers(picker_ids: list, n_zones: int) -> dict:
    """Assign dedicated picker ids (roster order) to zones, evenly.

    The first zones get the remainder (divmod split). Empty input gives
    empty zone lists; more zones than pickers leaves later zones empty
    (flex workers cover them).
    """
    ids = [str(w) for w in picker_ids]
    n = max(1, int(n_zones))
    out = {z: [] for z in range(n)}
    if not ids:
        return out
    base, rem = divmod(len(ids), n)
    pos = 0
    for z in range(n):
        cnt = base + (1 if z < rem else 0)
        out[z] = ids[pos:pos + cnt]
        pos += cnt
    return out


def _skill_of(skills: dict, key: str) -> float:
    try:
        return float((skills or {}).get(key, 0.0))
    except (TypeError, ValueError):
        return 0.0


def is_dedicated_picker(skills: dict) -> bool:
    """True for pick-only workers (zone-bound when zones are on)."""
    return _skill_of(skills, "pick") > 0 and _skill_of(skills, "pack") <= 0


def is_flex_picker(skills: dict) -> bool:
    """True for pick+pack workers (float across zones when zones are on)."""
    return _skill_of(skills, "pick") > 0 and _skill_of(skills, "pack") > 0


def make_dc_scenario(spec: DCScenarioSpec) -> DCScenario:
    if "floor" in (spec.overrides or {}): from opsr.dc.floor import make_floor_scenario; return make_floor_scenario(spec)
    if spec.family not in DC_FAMILIES:
        raise ValueError(f"unknown family: {spec.family!r}")
    fam = DC_FAMILIES[spec.family]
    ov = dict(spec.overrides or {})
    # Special override keys (not base fields).
    site_profile = dict(ov.pop("site_profile", {}) or {})
    absent_override = ov.pop("absent", None)
    roster_remove = list(ov.pop("roster_remove", None) or [])
    extra_workers = list(ov.pop("extra_workers", []) or [])
    demand_mult = float(ov.pop("demand_multiplier", 1.0))
    down_override = list(ov.pop("down", []) or [])
    zones_raw = ov.pop("zones", None)
    ov.pop("_", None)

    eff: dict = copy.deepcopy(DC_BASE)
    for k, v in fam.items():
        eff[k] = copy.deepcopy(v)
    for k, v in ov.items():
        eff[k] = copy.deepcopy(v)
    # site_profile may carry calibrated shapes; copy every top-level key that
    # names a DC_BASE field (daily_volume, hourly_profile, express_share,
    # absence_p, zipf_exponent, slot sizes, MTBF/MTTR, pick_*/pack_* handling
    # times, and any other DC_BASE-named key a profile carries).
    for k in DC_BASE:
        if k in site_profile:
            eff[k] = copy.deepcopy(site_profile[k])
    if "demand_multiplier" in site_profile:
        demand_mult *= float(site_profile["demand_multiplier"])

    layout = _load_layout(spec.layout)
    # FloorLab picker zones: validated here so bad boundaries fail fast;
    # None (or absent) leaves eff without the key = today's behaviour.
    zones = normalize_zones(zones_raw, layout.n_aisles)
    if zones is not None:
        eff["zones"] = zones
    all_slots = list(layout.slots)
    n_slots = len(all_slots)
    n_sku = min(int(eff["n_sku"]), n_slots)
    # Documented trim: small presets carry fewer SKUs than 2000.
    zipf_s = float(eff["zipf_exponent"])
    weights = _zipf_weights(n_sku, zipf_s)
    cum: list[float] = []
    tot = 0.0
    for w in weights:
        tot += w
        cum.append(tot)

    rng_slot = random.Random(f"{spec.family}:{spec.seed}@{spec.layout}:slots")
    rng_stock = random.Random(f"{spec.family}:{spec.seed}@{spec.layout}:stock")
    rng_arr = random.Random(f"{spec.family}:{spec.seed}@{spec.layout}:arrivals")
    rng_attr = random.Random(f"{spec.family}:{spec.seed}@{spec.layout}:attributes")
    rng_abs = random.Random(f"{spec.family}:{spec.seed}@{spec.layout}:absence")
    rng_eq = random.Random(f"{spec.family}:{spec.seed}@{spec.layout}:equipment")

    # Slotting.
    depot = tuple(layout.depot)
    try:
        dists = [(layout.distance(depot, (s.x, s.y)), i) for i, s in enumerate(all_slots)]
    except Exception:
        dists = [((s.x - depot[0]) ** 2 + (s.y - depot[1]) ** 2, i)
                 for i, s in enumerate(all_slots)]
    order_by_dist = [i for _, i in sorted(dists)]
    sku_to_slot: dict[int, str] = {}
    slots: dict = {}
    bsf = eff.get("best_seller_frac", None)
    if bsf is not None:
        # FloorLab best-seller area (SPEC_FLOORLAB.md section 2): the k most
        # popular SKUs (popularity order = SKU rank) sit in the k slots
        # nearest the depot; the rest are seeded-random. None = unchanged.
        bsf = float(bsf)
        if not 0.0 <= bsf <= 1.0:
            raise ValueError(f"best_seller_frac must be within 0..1 (got {bsf})")
        n_best = int(round(bsf * n_sku))
        n_best = max(0, min(n_sku, n_best))
    else:
        n_best = n_sku if str(eff.get("slotting", "velocity")) != "random" else -1
    if bsf is None and str(eff.get("slotting", "velocity")) == "random":
        perm = list(range(n_slots))
        rng_slot.shuffle(perm)
        chosen = perm[:n_sku]
        for sku in range(n_sku):
            s = all_slots[chosen[sku]]
            sku_to_slot[sku] = s.id
            slots[s.id] = {"sku": sku, "x": s.x, "y": s.y,
                           "aisle": s.aisle, "block": s.block}
    elif bsf is not None and n_best <= 0:
        # 0 = random (same draw as "slotting": "random").
        perm = list(range(n_slots))
        rng_slot.shuffle(perm)
        chosen = perm[:n_sku]
        for sku in range(n_sku):
            s = all_slots[chosen[sku]]
            sku_to_slot[sku] = s.id
            slots[s.id] = {"sku": sku, "x": s.x, "y": s.y,
                           "aisle": s.aisle, "block": s.block}
    elif bsf is None or n_best >= n_sku:
        # velocity: popular SKUs closest to depot (1.0 lands here too).
        for rank in range(n_sku):
            s = all_slots[order_by_dist[rank]]
            sku_to_slot[rank] = s.id
            slots[s.id] = {"sku": rank, "x": s.x, "y": s.y,
                           "aisle": s.aisle, "block": s.block}
    else:
        for rank in range(n_best):
            s = all_slots[order_by_dist[rank]]
            sku_to_slot[rank] = s.id
            slots[s.id] = {"sku": rank, "x": s.x, "y": s.y,
                           "aisle": s.aisle, "block": s.block}
        rest_slots = [all_slots[i] for i in order_by_dist[n_best:]]
        rest_skus = list(range(n_best, n_sku))
        rng_slot.shuffle(rest_skus)
        for s, sku in zip(rest_slots, rest_skus):
            sku_to_slot[sku] = s.id
            slots[s.id] = {"sku": sku, "x": s.x, "y": s.y,
                           "aisle": s.aisle, "block": s.block}
    slot_ids = [sku_to_slot[k] for k in range(n_sku)]
    cap = int(eff["slot_capacity"])
    smin = int(eff["slot_min"])
    lo = max(smin, cap - 15)
    stock_init = {sid: rng_stock.randint(lo, cap) for sid in slot_ids}

    # Roster speeds (fixed crew) + daily absence.
    speeds = _roster_speeds()
    workers: list[DCWorker] = []
    for i, wid in enumerate(_ROSTER_IDS):
        workers.append(DCWorker(id=wid, skills=dict(_ROSTER_SKILLS[i]),
                                speed=float(speeds[i]), break_group=i % 2))
    for j, extra in enumerate(extra_workers):
        wid = f"W{19 + j:02d}"
        workers.append(DCWorker(id=wid, skills=dict(extra.get("skills", {})),
                                speed=float(extra.get("speed", 0.85)),
                                break_group=(len(workers) % 2)))
    removed_set = set(roster_remove)
    full_roster = list(workers)
    by_id = {w.id: w for w in full_roster}

    def _kind(wid: str) -> str:
        w = by_id[wid]
        if w.skills.get("pick", 0) > 0 and w.skills.get("pack", 0) > 0:
            return "flex"
        if w.skills.get("pick", 0) > 0:
            return "pick"
        return "pack"

    p_abs = float(eff["absence_p"])
    absent_set: set[str] = set()
    if absent_override is not None:
        # Exact what-if list: replaces the random draw entirely. Removed
        # workers are neither present nor absent.
        absent_set = set(absent_override) - removed_set
    else:
        # Random draw over the full roster in roster order (common random
        # numbers: each worker's draw is identical across staffing cells),
        # then take removed workers off the roster.
        for w in full_roster:
            if rng_abs.random() < p_abs:
                absent_set.add(w.id)
        absent_set -= removed_set
        # Coverage floors scale to the rostered crew; only rostered absent
        # workers can be restored.
        rostered = [w for w in full_roster if w.id not in removed_set]
        if removed_set:
            n_pick = sum(1 for w in rostered if _kind(w.id) == "pick")
            n_pack = sum(1 for w in rostered if _kind(w.id) == "pack")
            n_flex = sum(1 for w in rostered if _kind(w.id) == "flex")
            need = {"pick": math.floor(0.6 * n_pick),
                    "pack": math.floor(0.5 * n_pack),
                    "flex": min(1, n_flex)}
        else:
            need = {"pick": 6, "pack": 2, "flex": 1}
        present = [w for w in rostered if w.id not in absent_set]
        for kind, n in need.items():
            have = sum(1 for w in present if _kind(w.id) == kind)
            cands = [w.id for w in rostered if w.id in absent_set and _kind(w.id) == kind]
            rng_abs.shuffle(cands)
            while have < n and cands:
                absent_set.discard(cands.pop())
                have += 1
    # Removed workers are not rostered that day: not in workers, not absent,
    # never paid (regular cost counts present workers only).
    workers = [w for w in full_roster if w.id not in removed_set]

    # Demand volumes.
    base_vol = float(eff["daily_volume"])
    vol_mult = float(fam.get("volume_mult", 1.0))
    backlog_mult = float(fam.get("backlog_mult", 1.0))
    total = int(round(base_vol * vol_mult * demand_mult))
    backlog_n = int(round(base_vol * float(eff["backlog_frac"]) * backlog_mult * demand_mult))
    backlog_n = min(backlog_n, total)
    stream_n = total - backlog_n

    profile = list(eff["hourly_profile"])
    # bucket edges: 8 entries over [0,450): 7 full hours + 1 half hour.
    edges = [0.0, 60.0, 120.0, 180.0, 240.0, 300.0, 360.0, 420.0, 450.0]
    spike = None
    if spec.family == "promo_spike":
        s0 = rng_arr.uniform(float(fam["spike_low"]), float(fam["spike_high"]))
        spike = (s0, s0 + float(fam["spike_len"]), float(fam["spike_mult"]))

    def _rate(t: float) -> float:
        idx = 7
        for b in range(8):
            if edges[b] <= t < edges[b + 1]:
                idx = b
                break
        r = float(profile[idx])
        if spike is not None and spike[0] <= t < spike[1]:
            r *= spike[2]
        return r

    # scale base rate so expected stream count matches stream_n.
    import math as _m
    integ = 0.0
    for b in range(8):
        mid = (edges[b] + edges[b + 1]) / 2.0
        integ += _rate(mid) * (edges[b + 1] - edges[b])
    base_rate = (stream_n / integ) if integ > 0 else 0.0
    stream_arrs: list[float] = []
    # sample per bucket with exponential gaps.
    cuts = set(edges)
    if spike is not None:
        cuts.add(max(0.0, min(450.0, spike[0])))
        cuts.add(max(0.0, min(450.0, spike[1])))
    bounds = sorted(cuts)
    for i in range(len(bounds) - 1):
        a, b = bounds[i], bounds[i + 1]
        if b <= a:
            continue
        mid = (a + b) / 2.0
        rate = base_rate * _rate(mid)
        if rate <= 0:
            continue
        cur = a
        while True:
            gap = rng_arr.expovariate(rate)
            nxt = cur + gap
            if nxt >= b:
                break
            if nxt < float(eff["arrival_end"]):
                stream_arrs.append(nxt)
            cur = nxt
    backlog_arrs = [rng_arr.uniform(-180.0, 0.0) for _ in range(backlog_n)]
    arrivals = sorted(backlog_arrs + stream_arrs)

    truck_ids = list(eff["truck_ids"])
    truck_departs = [float(x) for x in eff["truck_departs"]]
    # promised trucks use T1..T3 only.
    promise_ids = truck_ids[:3]
    promise_deps = truck_departs[:3]
    express_share = float(eff["express_share"])
    orders: list[DCOrder] = []
    for oid, arr in enumerate(arrivals):
        is_exp = rng_attr.random() < express_share
        service = "express" if is_exp else "standard"
        lag = 90.0 if is_exp else 180.0
        promised = "NEXT"
        pdep = None
        for tid, td in zip(promise_ids, promise_deps):
            if td >= arr + lag:
                promised, pdep = tid, float(td)
                break
        extra = _geometric_extra(rng_attr, 1.0 / 1.6)
        n_lines = min(10, 1 + extra)
        lines = []
        units = 0
        for _ in range(n_lines):
            sku = _sample_zipf(rng_attr, cum)
            sid = sku_to_slot[int(sku)]
            info = slots[sid]
            r = rng_attr.random()
            qty = 1 if r < 0.70 else (2 if r < 0.90 else 3)
            units += qty
            lines.append(DCOrderLine(sku=int(sku), slot=sid, aisle=info["aisle"],
                                     block=info["block"], x=info["x"], y=info["y"],
                                     qty=int(qty)))
        orders.append(DCOrder(id=oid, arrival=float(arr), service=service,
                              promised=promised, promised_departs=pdep,
                              lines=tuple(lines), units=int(units)))
    orders.sort(key=lambda o: (o.arrival, o.id))
    fresh = []
    for new_id, o in enumerate(orders):
        fresh.append(DCOrder(id=new_id, arrival=o.arrival, service=o.service,
                             promised=o.promised, promised_departs=o.promised_departs,
                             lines=o.lines, units=o.units))
    orders = fresh

    # Equipment failures pre-sampled (common random numbers).
    downs: list[tuple] = []
    sigma = float(eff["repair_sigma"])
    for sid, spd in eff["station_speeds"].items():
        t = rng_eq.expovariate(1.0 / float(eff["station_mtbf"]))
        while t < 570.0:
            dur = _lognormal_mean(float(eff["station_mttr"]), sigma, rng_eq)
            downs.append((sid, float(t), float(t + dur)))
            t += dur + rng_eq.expovariate(1.0 / float(eff["station_mtbf"]))
    t = rng_eq.expovariate(1.0 / float(eff["conveyor_mtbf"]))
    while t < 570.0:
        dur = _lognormal_mean(float(eff["conveyor_mttr"]), sigma, rng_eq)
        downs.append(("C1", float(t), float(t + dur)))
        t += dur + rng_eq.expovariate(1.0 / float(eff["conveyor_mtbf"]))
    if spec.family == "station_failure":
        st = rng_eq.choice(sorted(eff["station_speeds"].keys()))
        s0 = rng_eq.uniform(float(fam["down_low"]), float(fam["down_high"]))
        downs.append((st, float(s0), float(s0 + float(fam["down_len"]))))
    if spec.family == "conveyor_down":
        s0 = rng_eq.uniform(float(fam["down_low"]), float(fam["down_high"]))
        downs.append(("C1", float(s0), float(s0 + float(fam["down_len"]))))
    for triple in down_override:
        downs.append((str(triple[0]), float(triple[1]), float(triple[2])))
    downs.sort(key=lambda d: (d[1], d[0]))

    trucks = [{"id": tid, "departs": float(td)} for tid, td in zip(truck_ids, truck_departs)]
    config = {"eff": copy.deepcopy(eff), "demand_multiplier": demand_mult,
              "spike": list(spike) if spike else None}
    return DCScenario(name=spec.name, family=spec.family, seed=spec.seed,
                      layout=spec.layout, config=config, workers=workers,
                      absent=sorted(absent_set), orders=orders, trucks=trucks,
                      slots=slots, sku_to_slot=dict(sku_to_slot),
                      stock_init=dict(stock_init), slot_capacity=cap, slot_min=smin,
                      equipment_downs=downs)


def _dev_specs() -> list[DCScenarioSpec]:
    out = []
    for fam in ("normal", "promo_spike", "station_failure", "short_staffed"):
        for seed in (1, 2):
            out.append(DCScenarioSpec(fam, seed, "classic_1block_U"))
    return out


def _heldout_iid_specs() -> list[DCScenarioSpec]:
    out = []
    for fam in ("normal", "promo_spike", "station_failure", "short_staffed"):
        for seed in (101, 102):
            out.append(DCScenarioSpec(fam, seed, "classic_1block_U"))
    return out


def _heldout_shift_specs() -> list[DCScenarioSpec]:
    out = []
    for fam in ("peak", "conveyor_down", "replen_stress", "early_truck"):
        for seed in (201, 202):
            out.append(DCScenarioSpec(fam, seed, "classic_1block_U"))
    for lay in ("twoblock_U", "narrow_1block_U", "classic_1block_I"):
        for fam in ("normal", "station_failure"):
            out.append(DCScenarioSpec(fam, 301, lay))
    return out


DC_SETS: dict[str, list[DCScenarioSpec]] = {
    "DC_DEV": _dev_specs(),
    "DC_HELDOUT_IID": _heldout_iid_specs(),
    "DC_HELDOUT_SHIFT": _heldout_shift_specs(),
}
