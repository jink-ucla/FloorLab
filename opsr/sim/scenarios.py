"""Scenario dataclasses, families, generation and sets (SPEC 3.2, 3.11)."""
from __future__ import annotations

import copy
import math
import random
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Order:
    id: int
    arrival: float
    due: float
    zone: str
    n_items: int
    priority: str  # "express" | "standard"
    weight: float
    pick_factor: float
    pack_factor: float


@dataclass(frozen=True)
class WorkerSpec:
    id: str
    pick_speed: float
    pack_speed: float


@dataclass(frozen=True)
class StationSpec:
    id: str
    speed: float


@dataclass(frozen=True)
class Disruption:
    time: float
    kind: str  # station_down|station_up|worker_leave|worker_return
    target: str


@dataclass
class Scenario:
    name: str
    family: str
    seed: int
    config: dict
    workers: list
    stations: list
    orders: list
    disruptions: list


# ---- Defaults: single place for calibration (SPEC 3.2) ----
BASE: dict = {
    "travel": {"A": 3.0, "B": 5.0, "C": 7.0},
    "pick_per_item": 0.5,
    "pack_base": 1.5,
    "pack_per_item": 0.4,
    "switch_time": 2.0,
    "max_batch_orders": 4,
    "max_batch_items": 16,
    "sla": {"express": 60.0, "standard": 180.0},
    "weight": {"express": 2.0, "standard": 1.0},
    "wage_per_hour": 30.0,
    "overtime_mult": 1.5,
    "shift_len": 480.0,
    "arrival_end": 450.0,
    "horizon": 540.0,
    "base_rate": 2.2,
    "zone_mix": {"A": 0.40, "B": 0.35, "C": 0.25},
    "express_share": 0.2,
    "workers": [
        ("W01", 1.0, 0.0), ("W02", 1.0, 0.0), ("W03", 1.0, 0.0), ("W04", 1.0, 0.0),
        ("W05", 0.0, 1.0), ("W06", 0.0, 1.0), ("W07", 0.0, 1.0),
        ("W08", 0.8, 0.8), ("W09", 0.8, 0.8), ("W10", 0.8, 0.8),
    ],
    "stations": [("S1", 1.3), ("S2", 1.0), ("S3", 1.0), ("S4", 0.7)],
}

FAMILIES: dict = {
    "base": {},
    "surge": {"rate_mult": 1.6, "window_len": 90.0, "s_low": 150.0, "s_high": 300.0},
    "station_fail": {"down_low": 100.0, "down_high": 300.0, "down_len": 120.0},
    "understaffed": {},
    "surge_late": {"rate_mult": 2.0, "window_len": 60.0, "s_low": 330.0, "s_high": 380.0},
    "station_removed": {"station": "S1"},
    "express_heavy": {"express_share": 0.4},
    "absent_midshift": {"leave_low": 180.0, "leave_high": 240.0, "n_leave": 2},
    "zone_shift": {"zone_mix": {"A": 0.20, "B": 0.30, "C": 0.50}},
}

_PICKERS = ["W01", "W02", "W03", "W04"]
_FLEX = ["W08", "W09", "W10"]
_ALL_WORKERS = ["W01", "W02", "W03", "W04", "W05", "W06", "W07", "W08", "W09", "W10"]
_ALL_STATIONS = ["S1", "S2", "S3", "S4"]


@dataclass(frozen=True)
class ScenarioSpec:
    family: str
    seed: int
    overrides: dict = field(default_factory=dict, compare=True)

    @property
    def name(self) -> str:
        base = f"{self.family}:{self.seed}"
        if self.overrides:
            return base + "+"
        return base

    def to_dict(self) -> dict:
        return {
            "family": self.family,
            "seed": self.seed,
            "overrides": copy.deepcopy(self.overrides),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ScenarioSpec":
        return cls(
            family=d["family"],
            seed=int(d["seed"]),
            overrides=copy.deepcopy(d.get("overrides", {})),
        )


def parse_spec(name: str) -> ScenarioSpec:
    """Build a spec from its name, e.g. 'surge:3' (trailing '+' allowed)."""
    if ":" not in name:
        raise ValueError(f"bad spec name: {name!r}")
    family, rest = name.split(":", 1)
    # Allow '3+' or '3+{...}' forms; overrides are not encoded in the name.
    if rest.endswith("+"):
        rest = rest[:-1]
    elif "+" in rest:
        rest = rest.split("+", 1)[0]
    return ScenarioSpec(family=family, seed=int(rest), overrides={})


def _poisson(rng: random.Random, lam: float) -> int:
    # Knuth's method.
    threshold = math.exp(-lam)
    k = 0
    p = 1.0
    while True:
        k += 1
        p *= rng.random()
        if p <= threshold:
            return k - 1


def _sample_zone(rng: random.Random, mix: dict) -> str:
    r = rng.random()
    cum = 0.0
    items = sorted(mix.items())  # deterministic order A,B,C
    for i, (z, prob) in enumerate(items):
        cum += prob
        if r < cum or i == len(items) - 1:
            return z
    return items[-1][0]


def _profile(t: float) -> float:
    if t < 120.0:
        return 0.7
    if t < 300.0:
        return 1.2
    return 0.9


def make_scenario(spec: ScenarioSpec) -> Scenario:
    family = spec.family
    seed = spec.seed
    if family not in FAMILIES:
        raise ValueError(f"unknown family: {family!r}")
    overrides = dict(spec.overrides or {})

    # Effective parameters: BASE <- family statics <- overrides (except specials).
    eff_travel = dict(BASE["travel"])
    eff_sla = dict(BASE["sla"])
    eff_weight = dict(BASE["weight"])
    eff_zone_mix = dict(BASE["zone_mix"])
    eff = {
        "pick_per_item": BASE["pick_per_item"],
        "pack_base": BASE["pack_base"],
        "pack_per_item": BASE["pack_per_item"],
        "switch_time": BASE["switch_time"],
        "max_batch_orders": BASE["max_batch_orders"],
        "max_batch_items": BASE["max_batch_items"],
        "wage_per_hour": BASE["wage_per_hour"],
        "overtime_mult": BASE["overtime_mult"],
        "shift_len": BASE["shift_len"],
        "arrival_end": BASE["arrival_end"],
        "horizon": BASE["horizon"],
        "base_rate": BASE["base_rate"],
        "express_share": BASE["express_share"],
    }
    if family == "express_heavy":
        eff["express_share"] = FAMILIES["express_heavy"]["express_share"]
    if family == "zone_shift":
        eff_zone_mix = dict(FAMILIES["zone_shift"]["zone_mix"])

    remove_stations = list(overrides.pop("remove_stations", []))
    absent_workers = list(overrides.pop("absent_workers", []))
    # Generic overrides for base/family fields.
    for key, val in overrides.items():
        if key == "travel":
            eff_travel = dict(val)
        elif key == "sla":
            eff_sla = dict(val)
        elif key == "weight":
            eff_weight = dict(val)
        elif key == "zone_mix":
            eff_zone_mix = dict(val)
        elif key in eff:
            eff[key] = val
        else:
            # Accept unknown numeric fields by storing them (ignored by engine).
            eff[key] = val

    rng_dis = random.Random(f"{family}:{seed}:disruptions")
    rng_arr = random.Random(f"{family}:{seed}:arrivals")
    rng_attr = random.Random(f"{family}:{seed}:attributes")

    # Surge window (affects demand only).
    surge_window = None  # (start, end, mult)
    if family == "surge":
        s = rng_dis.uniform(FAMILIES["surge"]["s_low"], FAMILIES["surge"]["s_high"])
        surge_window = (s, s + FAMILIES["surge"]["window_len"], FAMILIES["surge"]["rate_mult"])
    elif family == "surge_late":
        s = rng_dis.uniform(
            FAMILIES["surge_late"]["s_low"], FAMILIES["surge_late"]["s_high"]
        )
        surge_window = (
            s,
            s + FAMILIES["surge_late"]["window_len"],
            FAMILIES["surge_late"]["rate_mult"],
        )

    arrival_end = float(eff["arrival_end"])
    base_rate = float(eff["base_rate"])
    # Breakpoints for piecewise-constant rate.
    cuts = {0.0, 120.0, 300.0, arrival_end}
    if surge_window is not None:
        cuts.add(max(0.0, min(arrival_end, surge_window[0])))
        cuts.add(max(0.0, min(arrival_end, surge_window[1])))
    bounds = sorted(cuts)
    arrivals: list[float] = []
    for i in range(len(bounds) - 1):
        seg_start, seg_end = bounds[i], bounds[i + 1]
        if seg_end <= seg_start:
            continue
        mid = (seg_start + seg_end) / 2.0
        mult = 1.0
        if surge_window is not None and seg_start >= surge_window[0] and seg_end <= surge_window[1] + 1e-12:
            # Interval fully inside surge window (given the cuts, partial overlap cannot occur).
            mult = surge_window[2]
        elif surge_window is not None and seg_start < surge_window[1] and seg_end > surge_window[0]:
            mult = surge_window[2]
        rate = base_rate * _profile(mid) * mult
        cur = seg_start
        if rate <= 0:
            continue
        while True:
            gap = rng_arr.expovariate(rate)
            nxt = cur + gap
            if nxt >= seg_end:
                break
            if nxt < arrival_end:
                arrivals.append(nxt)
            cur = nxt
    arrivals.sort()

    orders: list[Order] = []
    for idx, arr in enumerate(arrivals):
        zone = _sample_zone(rng_attr, eff_zone_mix)
        n_items = 1 + min(7, _poisson(rng_attr, 1.5))
        express = rng_attr.random() < float(eff["express_share"])
        priority = "express" if express else "standard"
        sla = float(eff_sla[priority])
        due = arr + sla
        weight = float(eff_weight[priority])
        pick_factor = rng_attr.lognormvariate(0, 0.25)
        pack_factor = rng_attr.lognormvariate(0, 0.25)
        orders.append(
            Order(
                id=idx,
                arrival=float(arr),
                due=float(due),
                zone=zone,
                n_items=int(n_items),
                priority=priority,
                weight=float(weight),
                pick_factor=float(pick_factor),
                pack_factor=float(pack_factor),
            )
        )
    orders.sort(key=lambda o: (o.arrival, o.id))
    # Reassign ids 0..n-1 in arrival order (already the case, but enforce).
    if orders:
        reordered = sorted(orders, key=lambda o: (o.arrival, o.id))
        fresh = []
        for new_id, o in enumerate(reordered):
            fresh.append(
                Order(
                    id=new_id,
                    arrival=o.arrival,
                    due=o.due,
                    zone=o.zone,
                    n_items=o.n_items,
                    priority=o.priority,
                    weight=o.weight,
                    pick_factor=o.pick_factor,
                    pack_factor=o.pack_factor,
                )
            )
        orders = fresh

    # Disruptions.
    disruptions: list[Disruption] = []
    if family == "station_fail":
        st = rng_dis.choice(_ALL_STATIONS)
        t = rng_dis.uniform(
            FAMILIES["station_fail"]["down_low"], FAMILIES["station_fail"]["down_high"]
        )
        disruptions.append(Disruption(time=float(t), kind="station_down", target=st))
        disruptions.append(
            Disruption(
                time=float(t + FAMILIES["station_fail"]["down_len"]),
                kind="station_up",
                target=st,
            )
        )
    elif family == "understaffed":
        picker = rng_dis.choice(_PICKERS)
        flex = rng_dis.choice(_FLEX)
        disruptions.append(Disruption(time=0.0, kind="worker_leave", target=picker))
        disruptions.append(Disruption(time=0.0, kind="worker_return" if False else "worker_leave", target=flex))
    elif family == "station_removed":
        disruptions.append(
            Disruption(time=0.0, kind="station_down", target=FAMILIES["station_removed"]["station"])
        )
    elif family == "absent_midshift":
        pair = rng_dis.sample(_ALL_WORKERS, FAMILIES["absent_midshift"]["n_leave"])
        t = rng_dis.uniform(
            FAMILIES["absent_midshift"]["leave_low"], FAMILIES["absent_midshift"]["leave_high"]
        )
        for w in pair:
            disruptions.append(Disruption(time=float(t), kind="worker_leave", target=w))
    for st in remove_stations:
        if not any(d.kind == "station_down" and d.target == st and d.time == 0.0 for d in disruptions):
            disruptions.append(Disruption(time=0.0, kind="station_down", target=st))
    for w in absent_workers:
        if not any(d.kind == "worker_leave" and d.target == w and d.time == 0.0 for d in disruptions):
            disruptions.append(Disruption(time=0.0, kind="worker_leave", target=w))
    disruptions.sort(key=lambda d: (d.time, d.kind, d.target))

    workers = [WorkerSpec(id=w, pick_speed=p, pack_speed=q) for (w, p, q) in BASE["workers"]]
    stations = [StationSpec(id=s, speed=v) for (s, v) in BASE["stations"]]
    config = {
        "travel": eff_travel,
        "pick_per_item": float(eff["pick_per_item"]),
        "pack_base": float(eff["pack_base"]),
        "pack_per_item": float(eff["pack_per_item"]),
        "switch_time": float(eff["switch_time"]),
        "max_batch_orders": int(eff["max_batch_orders"]),
        "max_batch_items": int(eff["max_batch_items"]),
        "sla": eff_sla,
        "wage_per_hour": float(eff["wage_per_hour"]),
        "overtime_mult": float(eff["overtime_mult"]),
        "shift_len": float(eff["shift_len"]),
        "arrival_end": float(eff["arrival_end"]),
        "horizon": float(eff["horizon"]),
    }
    name = f"{family}:{seed}+" if spec.overrides else f"{family}:{seed}"
    return Scenario(
        name=name,
        family=family,
        seed=seed,
        config=config,
        workers=workers,
        stations=stations,
        orders=orders,
        disruptions=disruptions,
    )


DEV: list[ScenarioSpec] = [
    ScenarioSpec("base", 1),
    ScenarioSpec("base", 2),
    ScenarioSpec("surge", 3),
    ScenarioSpec("surge", 4),
    ScenarioSpec("station_fail", 5),
    ScenarioSpec("station_fail", 6),
    ScenarioSpec("understaffed", 7),
    ScenarioSpec("understaffed", 8),
]

HELDOUT_IID: list[ScenarioSpec] = [
    ScenarioSpec("base", 101),
    ScenarioSpec("base", 102),
    ScenarioSpec("surge", 103),
    ScenarioSpec("surge", 104),
    ScenarioSpec("station_fail", 105),
    ScenarioSpec("station_fail", 106),
    ScenarioSpec("understaffed", 107),
    ScenarioSpec("understaffed", 108),
]

HELDOUT_SHIFT: list[ScenarioSpec] = [
    ScenarioSpec("surge_late", 201),
    ScenarioSpec("surge_late", 202),
    ScenarioSpec("station_removed", 203),
    ScenarioSpec("station_removed", 204),
    ScenarioSpec("express_heavy", 205),
    ScenarioSpec("express_heavy", 206),
    ScenarioSpec("absent_midshift", 207),
    ScenarioSpec("absent_midshift", 208),
    ScenarioSpec("zone_shift", 209),
    ScenarioSpec("zone_shift", 210),
]

SETS: dict[str, list[ScenarioSpec]] = {
    "DEV": DEV,
    "HELDOUT_IID": HELDOUT_IID,
    "HELDOUT_SHIFT": HELDOUT_SHIFT,
}
