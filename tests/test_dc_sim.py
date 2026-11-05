"""DC sim tests, on a small stand-in layout."""
from __future__ import annotations

import sys
import time
import types
from dataclasses import dataclass

# --- layout stand-in (test-only; real module wins when present) ---
try:
    from opsr.dc.layout import ROUTE_METHODS as _REAL_RM  # noqa: F401
    from opsr.dc.layout import build_layout  # noqa: F401
    HAS_REAL_LAYOUT = True
except Exception:
    HAS_REAL_LAYOUT = False

    @dataclass(frozen=True)
    class Slot:
        id: str
        aisle: int
        block: int
        side: str
        bay: int
        x: float
        y: float

    @dataclass(frozen=True)
    class Leg:
        x0: float
        y0: float
        x1: float
        y1: float
        length: float
        aisle: int | None
        block: int | None
        pick: int | None

    @dataclass(frozen=True)
    class Route:
        length: float
        order: list
        waypoints: list
        legs: list

    ROUTE_METHODS = ["s_shape", "return", "largest_gap", "combined", "nn2opt"]

    class _Lay:
        def __init__(self, name, narrow=False, n_blocks=1, n_aisles=6, bays=8):
            self.name = name
            self.narrow = narrow
            self.n_blocks = n_blocks
            self.n_aisles = n_aisles
            self.bays_per_side = bays
            self.aisle_x = [5.0 + i * 3.6 for i in range(n_aisles)]
            depth = bays * 1.3 + 8.0
            if n_blocks == 1:
                self.cross_y = [0.0, depth]
            else:
                self.cross_y = [0.0, depth / 2, depth]
            self.depot = (self.aisle_x[0] - 2.0, 0.0)
            self.pack_drop = (self.aisle_x[-1] + 2.0, 0.0)
            self.reserve = (self.aisle_x[-1] + 6.0, 0.0)
            sl = []
            for a in range(n_aisles):
                for b in range(n_blocks):
                    y0, y1 = self.cross_y[b] + 1.0, self.cross_y[b + 1] - 1.0
                    n = bays // n_blocks
                    for side, sx in (("L", -0.5), ("R", 0.5)):
                        for j in range(n):
                            y = y0 + (y1 - y0) * (j + 0.5) / max(n, 1)
                            bay = b * n + j
                            sl.append(Slot(f"A{a:02d}-B{b}-{side}-{bay:02d}", a, b, side,
                                           bay, self.aisle_x[a], y))
            self.slots = sl

        def distance(self, a, b):
            xa, ya, xb, yb = float(a[0]), float(a[1]), float(b[0]), float(b[1])
            on_a = any(abs(xa - x) < 1e-9 for x in self.aisle_x)
            on_b = any(abs(xb - x) < 1e-9 for x in self.aisle_x)
            if on_a and on_b and abs(xa - xb) < 1e-9:
                return abs(ya - yb)
            best = float("inf")
            for c in self.cross_y:
                d = abs(ya - c) + abs(xa - xb) + abs(yb - c)
                best = min(best, d)
            return best

        def _aisle_of(self, x):
            return min(range(self.n_aisles), key=lambda i: abs(self.aisle_x[i] - x))

        def _block_of(self, y):
            for b in range(self.n_blocks):
                if self.cross_y[b] - 1e-9 <= y <= self.cross_y[b + 1] + 1e-9:
                    return b
            return 0

        def route(self, points, start, end, method="s_shape"):
            pts = [(float(x), float(y)) for x, y in points]
            if method == "nn2opt" or method in ("s_shape", "return", "largest_gap", "combined"):
                if method == "nn2opt":
                    seq, cur, rem = [], tuple(start), list(range(len(pts)))
                    while rem:
                        nxt = min(rem, key=lambda i: self.distance(cur, pts[i]))
                        seq.append(nxt)
                        cur = pts[nxt]
                        rem.remove(nxt)
                else:
                    seq = sorted(range(len(pts)),
                                 key=lambda i: (self._aisle_of(pts[i][0]), pts[i][1]))
            else:
                raise ValueError(f"unknown route {method}")
            legs, way, cur, total = [], [tuple(start)], tuple(start), 0.0
            stops = [pts[i] for i in seq] + [tuple(end)]
            pick_at = list(seq) + [None]
            for tgt, pk in zip(stops, pick_at):
                cands = [c for c in self.cross_y]
                c = min(cands, key=lambda cc: abs(cur[1] - cc) + abs(tgt[0] - cur[0]) + abs(tgt[1] - cc))
                path = []
                if abs(cur[0] - tgt[0]) < 1e-9 and any(abs(cur[0] - x) < 1e-9 for x in self.aisle_x):
                    path = [(tgt[0], tgt[1], self._aisle_of(cur[0]), self._block_of((cur[1] + tgt[1]) / 2))]
                else:
                    if abs(cur[1] - c) > 1e-9:
                        a = self._aisle_of(cur[0]) if any(abs(cur[0] - x) < 1e-9 for x in self.aisle_x) else None
                        path.append((cur[0], c, a, self._block_of((cur[1] + c) / 2) if a is not None else None))
                    if abs(tgt[0] - cur[0]) > 1e-9:
                        path.append((tgt[0], c, None, None))
                    if abs(tgt[1] - c) > 1e-9:
                        path.append((tgt[0], tgt[1], self._aisle_of(tgt[0]), self._block_of((tgt[1] + c) / 2)))
                for (nx, ny, a, bl) in path:
                    ln = abs(nx - cur[0]) + abs(ny - cur[1])
                    is_last = (nx, ny) == (tgt[0], tgt[1])
                    legs.append(Leg(cur[0], cur[1], nx, ny, ln, a, bl, pk if is_last else None))
                    total += ln
                    cur = (nx, ny)
                    way.append(cur)
            assert abs(sum(l.length for l in legs) - total) < 1e-6
            return Route(total, seq, way, legs)

    _CACHE: dict[str, _Lay] = {}

    def build_layout(name_or_spec):
        name = name_or_spec if isinstance(name_or_spec, str) else getattr(name_or_spec, "name", "x")
        if name in _CACHE:
            return _CACHE[name]
        narrow = "narrow" in name
        nb = 2 if "twoblock" in name else 1
        if "classic" in name or name not in ("tiny_U", "tiny_narrow"):
            lay = _Lay(name, narrow, nb if nb == 2 else 1, 10, 24)
        else:
            lay = _Lay(name, narrow, 1, 4, 6)
        _CACHE[name] = lay
        return lay

    mod = types.ModuleType("opsr.dc.layout")
    mod.Slot, mod.Leg, mod.Route = Slot, Leg, Route
    mod.ROUTE_METHODS = ROUTE_METHODS
    mod.build_layout = build_layout
    sys.modules["opsr.dc.layout"] = mod
    from opsr.dc.layout import build_layout  # noqa: E402

from opsr.dc.engine import simulate_dc
from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
from opsr.dc.scoring import compute_dc_reward

# --- a simple WAVE-like policy for tests ---


def wave_policy(obs):
    acts = []
    idle = [w for w in obs["workers"] if w["state"] == "idle"]
    pack_q = list(obs["pack_queue"])
    free_st = [s["id"] for s in obs["stations"] if s["up"] and not s["busy"]]
    used_st: set[str] = set()
    # packers first
    for w in idle:
        if w["skills"].get("pack", 0) <= 0 or not pack_q or not free_st:
            continue
        st = next((s for s in free_st if s not in used_st), None)
        if st is None:
            continue
        used_st.add(st)
        acts.append({"worker": w["id"], "task": "pack", "order": pack_q.pop(0)["id"], "station": st})
    # picks: earliest promised truck first, cart limits
    waiting = [o for o in obs["orders"] if o["pickable"]]
    waiting.sort(key=lambda o: (o["promised_departs"] if o["promised_departs"] is not None else 1e18,
                                o["arrival"], o["id"]))
    used: set[int] = set()
    for w in idle:
        if w["skills"].get("pick", 0) <= 0 or any(a["worker"] == w["id"] for a in acts):
            continue
        batch, units = [], 0
        for o in waiting:
            if o["id"] in used or len(batch) >= 8:
                break
            if units + o["units"] > 40:
                continue
            batch.append(o["id"])
            used.add(o["id"])
            units += o["units"]
        if batch:
            acts.append({"worker": w["id"], "task": "pick", "orders": batch, "route": "s_shape"})
    # flex replenish
    repl = [r for r in obs["replenishment"] if not r["in_progress"] and r["stock"] < r["capacity"]]
    for w in idle:
        if w["skills"].get("replenish", 0) <= 0 or any(a["worker"] == w["id"] for a in acts):
            continue
        if repl:
            acts.append({"worker": w["id"], "task": "replenish", "slot": repl.pop(0)["slot"]})
    return acts


def small_spec(**kw):
    ov = {"daily_volume": 40}
    ov.update(kw.pop("overrides", {}))
    return DCScenarioSpec(kw.pop("family", "normal"), kw.pop("seed", 7),
                          kw.pop("layout", "classic_1block_U"), ov)


def test_determinism():
    spec = small_spec()
    s1, s2 = make_dc_scenario(spec), make_dc_scenario(spec)
    r1 = simulate_dc(s1, wave_policy, record_trace=True)
    r2 = simulate_dc(s2, wave_policy, record_trace=True)
    assert r1["metrics"] == r2["metrics"]
    assert r1["reward"] == r2["reward"]
    assert r1["trace"]["events"] == r2["trace"]["events"]


def test_conservation_and_stock():
    spec = small_spec()
    sc = make_dc_scenario(spec)
    seen_min = {"v": 10 ** 9}

    def pol(obs):
        for r in obs["replenishment"]:
            seen_min["v"] = min(seen_min["v"], r["stock"])
        return wave_policy(obs)

    r = simulate_dc(sc, pol)
    m = r["metrics"]
    assert m["n_on_time"] + m["n_late"] + m["n_unshipped"] == m["n_orders_due"]
    assert seen_min["v"] >= 0
    for x in ("violations", "policy_errors"):
        assert m[x] == 0


def test_truck_penalty_matches_counts():
    spec = small_spec(seed=11)
    sc = make_dc_scenario(spec)
    r = simulate_dc(sc, wave_policy, record_trace=True)
    m = r["metrics"]
    exp_pen = m["penalty_cost"]
    assert exp_pen >= 0
    assert m["n_next_day_shipped"] >= 0
    # penalty must equal 4/12 late + 10/30 unshipped for some nonnegative late split
    found = False
    for le in range(m["n_late"] + 1):
        ls = m["n_late"] - le
        for ue in range(m["n_unshipped"] + 1):
            us = m["n_unshipped"] - ue
            if 12 * le + 4 * ls + 30 * ue + 10 * us == exp_pen:
                found = True
    assert found, (exp_pen, m["n_late"], m["n_unshipped"])


def test_breaks_no_task_starts_and_full_length():
    spec = small_spec(seed=8)
    sc = make_dc_scenario(spec)
    r = simulate_dc(sc, wave_policy, record_trace=True)
    brk: dict[str, list] = {}
    for e in r["trace"]["events"]:
        if e["type"] == "break_start":
            brk.setdefault(e["worker"], []).append([e["t"], None])
        elif e["type"] == "break_end":
            lst = brk.get(e["worker"], [])
            for b in reversed(lst):
                if b[1] is None:
                    b[1] = e["t"]
                    break
    assert brk, "expected some breaks on a full day"
    for w, ivs in brk.items():
        for a, b in ivs:
            assert b is not None and round(b - a) in (15, 30)
    starts = [(e["t"], e["worker"]) for e in r["trace"]["events"]
              if e["type"] in ("pick_start", "pack_start", "replen_start")]
    for t, w in starts:
        for a, b in brk.get(w, []):
            assert not (a <= t < b), (w, t, a, b)


def test_absences():
    spec = small_spec(overrides={"daily_volume": 30, "absent": ["W03"]})
    sc = make_dc_scenario(spec)
    assert "W03" in sc.absent
    r = simulate_dc(sc, wave_policy, record_trace=True)
    for e in r["trace"]["events"]:
        assert e.get("worker") != "W03"
    # absent worker never appears in obs
    seen = {"w": False}

    def pol(obs):
        assert all(w["id"] != "W03" for w in obs["workers"])
        seen["w"] = True
        return wave_policy(obs)

    simulate_dc(sc, pol)
    assert seen["w"]


def test_station_failure_aborts_pack():
    # two passes: find a real pack on P1, then fail P1 mid-pack
    spec = small_spec(seed=9, overrides={"daily_volume": 60})
    sc = make_dc_scenario(spec)

    def pack_first(obs):
        acts = []
        idle = [w for w in obs["workers"] if w["state"] == "idle"]
        free = [s["id"] for s in obs["stations"] if s["up"] and not s["busy"]]
        for w in idle:
            if w["skills"].get("pack", 0) <= 0 or not obs["pack_queue"] or not free:
                continue
            if "P1" in free:
                acts.append({"worker": w["id"], "task": "pack",
                             "order": obs["pack_queue"][0]["id"], "station": "P1"})
                free.remove("P1")
        for w in idle:
            if w["skills"].get("pick", 0) <= 0 or any(a["worker"] == w["id"] for a in acts):
                continue
            ok = [o for o in obs["orders"] if o["pickable"]][:8]
            if ok:
                acts.append({"worker": w["id"], "task": "pick",
                             "orders": [o["id"] for o in ok], "route": "s_shape"})
        return acts

    r0 = simulate_dc(sc, pack_first, record_trace=True)
    t0 = next(e["t"] for e in r0["trace"]["events"]
              if e["type"] == "pack_start" and e["station"] == "P1")
    spec2 = small_spec(seed=9, overrides={"daily_volume": 60,
                                          "down": [["P1", t0 + 0.3, t0 + 60.0]]})
    sc2 = make_dc_scenario(spec2)
    r = simulate_dc(sc2, pack_first, record_trace=True)
    assert any(e["type"] == "pack_abort" for e in r["trace"]["events"])
    m = r["metrics"]
    assert m["n_on_time"] + m["n_late"] + m["n_unshipped"] == m["n_orders_due"]


def test_conveyor_down_blocks_staging():
    spec = small_spec(seed=10, overrides={"daily_volume": 60, "down": [["C1", 50, 110]]})
    sc = make_dc_scenario(spec)
    r = simulate_dc(sc, wave_policy, record_trace=True)
    staged = [e["t"] for e in r["trace"]["events"] if e["type"] == "staged"]
    assert staged, "expected some staged orders"
    assert not any(50.0 <= t < 110.0 for t in staged)


def test_feasibility_rejections():
    spec = small_spec(overrides={"daily_volume": 20})
    sc = make_dc_scenario(spec)
    st = {"n": 0}

    def pol(obs):
        st["n"] += 1
        if st["n"] > 1:
            return []
        idle = [w for w in obs["workers"] if w["state"] == "idle"]
        if not idle:
            return []
        w = idle[0]["id"]
        packer = next((x["id"] for x in obs["workers"]
                       if x["state"] == "idle" and x["skills"].get("pack", 0) > 0), w)
        return [
            {"worker": w, "task": "pick", "orders": [999999], "route": "s_shape"},
            {"worker": w, "task": "pick", "orders": [o["id"] for o in obs["orders"][:9]],
             "route": "s_shape"},
            {"worker": "WX", "task": "pick", "orders": [1], "route": "s_shape"},
            {"worker": w, "task": "pick", "orders": [o["id"] for o in obs["orders"][:1]],
             "route": "nope"},
            {"worker": packer, "task": "pack", "order": 424242, "station": "P1"},
            {"worker": packer, "task": "replenish", "slot": "NOPE"},
            {"worker": w, "task": "dance", "orders": []},
        ]

    r = simulate_dc(sc, pol)
    assert r["metrics"]["violations"] >= 6
    assert len(r["violation_reasons"]) > 0


def test_hand_checked_tour_duration():
    spec = small_spec(seed=21, overrides={"daily_volume": 12})
    sc = make_dc_scenario(spec)
    lay = build_layout(sc.layout)
    target = next(o for o in sc.orders if len(o.lines) >= 1)
    line = target.lines[0]
    w = next(x for x in sc.workers if x.id not in sc.absent and x.skills.get("pick", 0) > 0)
    lay = build_layout(sc.layout)
    route = lay.route([(line.x, line.y)], lay.depot, lay.pack_drop, "s_shape")
    expect = 0.5 + route.length / (60.0 * w.speed) + (0.15 + 0.05 * line.qty) + 0.5
    got = {}

    def pol(obs):
        if target.id in [o["id"] for o in obs["orders"]] and not got.get("sent"):
            got["sent"] = True
            return [{"worker": w.id, "task": "pick", "orders": [target.id], "route": "s_shape"}]
        return []

    r = simulate_dc(sc, pol, record_trace=True)
    ev = r["trace"]["events"]
    s = next(e for e in ev if e["type"] == "pick_start" and e["worker"] == w.id)
    e = next(e for e in ev if e["type"] == "pick_end" and e["worker"] == w.id)
    assert abs((e["t"] - s["t"]) - expect) < 0.05


def test_overtime_and_reward_arithmetic():
    spec = small_spec(seed=12, overrides={"daily_volume": 60})
    sc = make_dc_scenario(spec)
    r = simulate_dc(sc, wave_policy)
    m = r["metrics"]
    present = len(sc.workers) - len(sc.absent)
    assert abs(m["regular_cost"] - present * 8.0 * 22.0) < 1e-6
    assert abs(m["overtime_cost"] - m["overtime_minutes"] / 60.0 * 33.0) < 1e-6
    assert abs(m["total_cost"] - (m["regular_cost"] + m["overtime_cost"] + m["penalty_cost"])) < 1e-6
    assert abs(m["controllable_cost_per_order"] - (m["overtime_cost"] + m["penalty_cost"]) / m["n_orders_due"]) < 1e-9
    assert abs(r["reward"] - compute_dc_reward(m)) < 1e-12


def test_trace_schema():
    spec = small_spec(seed=13, overrides={"daily_volume": 30})
    sc = make_dc_scenario(spec)
    r = simulate_dc(sc, wave_policy, record_trace=True)
    tr = r["trace"]
    assert tr["schema"] == "opsr-dc-trace-1"
    assert {"scenario", "policy", "layout", "workers", "stations", "trucks"} <= set(tr["meta"])
    types_seen = {e["type"] for e in tr["events"]}
    assert {"arrive", "pick_start", "pick_end", "staged", "truck_depart"} <= types_seen
    assert any(e["type"] == "pick_start" and "path" in e for e in tr["events"])
    ts = [s["t"] for s in tr["snapshots"]]
    assert ts[0] <= 5.0 + 1e-9 and ts[-1] == tr["meta"]["end_time"]


def test_narrow_blocking_and_wide_slowdown():
    # two single-line orders sharing one aisle segment
    for layout, narrow in (("narrow_1block_U", True), ("classic_1block_U", False)):
        spec = DCScenarioSpec("normal", 31, layout, {"daily_volume": 400})
        sc = make_dc_scenario(spec)
        by_slot: dict[str, list] = {}
        by_seg: dict[tuple, list] = {}
        for o in sc.orders:
            if len(o.lines) == 1:
                ln = o.lines[0]
                by_slot.setdefault(ln.slot, []).append(o.id)
                by_seg.setdefault((ln.aisle, ln.block), []).append(o.id)
        same = next((v for v in by_slot.values() if len(v) >= 2), None)
        pair = (same[:2] if same
                else next(v for v in by_seg.values() if len(v) >= 2)[:2])
        pickers = [x for x in sc.workers if x.id not in sc.absent and x.skills.get("pick", 0) > 0][:2]
        state = {"n": 0}

        def pol(obs, _p=pair, _w=[w.id for w in pickers]):
            state["n"] += 1
            if state["n"] == 1:
                return [{"worker": _w[0], "task": "pick", "orders": [_p[0]], "route": "s_shape"},
                        {"worker": _w[1], "task": "pick", "orders": [_p[1]], "route": "s_shape"}]
            return []

        r = simulate_dc(sc, pol, record_trace=True)
        ends = sorted(e["t"] for e in r["trace"]["events"] if e["type"] == "pick_end")
        assert len(ends) == 2
        if narrow:
            assert r["metrics"]["congestion_wait_min"] > 0
            assert ends[1] > ends[0] + 1e-9  # second waited
            paths = [e.get("path", []) for e in r["trace"]["events"] if e["type"] == "pick_start"]
            assert any(len(p) >= 3 for p in paths)
        else:
            assert r["metrics"]["congestion_wait_min"] == 0
            assert r["metrics"]["travel_share"] > 0
            assert r["metrics"]["mean_tour_m"] > 0
            # wide slowdown: the second picker enters an occupied segment -> slower
            lay = build_layout(sc.layout)
            o0 = next(x for x in sc.orders if x.id == pair[1])
            ln0 = o0.lines[0]
            w1 = next(x for x in sc.workers if x.id == pickers[1].id)
            solo = 0.5 + lay.route([(ln0.x, ln0.y)], lay.depot,
                                   lay.pack_drop, "s_shape").length / (60.0 * w1.speed) \
                + (0.15 + 0.05 * ln0.qty) + 0.5
            evs = r["trace"]["events"]
            s1 = next(e["t"] for e in evs if e["type"] == "pick_start" and e["worker"] == w1.id)
            e1 = next(e["t"] for e in evs if e["type"] == "pick_end" and e["worker"] == w1.id)
            assert (e1 - s1) > solo + 1e-9


def test_feasibility_all_reasons():
    spec = small_spec(seed=14, overrides={"daily_volume": 20, "down": [["P1", 0, 570]]})
    sc = make_dc_scenario(spec)
    full_slot = next(s for s, v in sc.stock_init.items() if v >= sc.slot_capacity)
    picker = next(w.id for w in sc.workers if w.id not in sc.absent and w.skills.get("pick", 0) > 0
                  and w.skills.get("pack", 0) <= 0)
    packer = next(w.id for w in sc.workers if w.id not in sc.absent and w.skills.get("pack", 0) > 0)
    flex = next(w.id for w in sc.workers if w.id not in sc.absent and w.skills.get("replenish", 0) > 0)
    st = {"n": 0}

    def pol(obs):
        st["n"] += 1
        if st["n"] > 1:
            return []
        o1 = obs["orders"][0]["id"]
        return [
            {"worker": picker, "task": "pack", "order": 1, "station": "P2"},  # missing skill
            {"worker": picker, "task": "pick", "orders": [o1], "route": "s_shape"},  # ok
            {"worker": picker, "task": "pick", "orders": [o1], "route": "s_shape"},  # busy
            {"worker": packer, "task": "pack", "order": 1, "station": "P1"},  # down station
            {"worker": flex, "task": "replenish", "slot": full_slot},  # full slot
        ]

    r = simulate_dc(sc, pol)
    assert r["metrics"]["violations"] >= 4


def test_speed_full_day():
    from opsr.dc.scenarios import DC_SETS
    spec = DC_SETS["DC_DEV"][0]
    sc = make_dc_scenario(spec)
    best = None
    r = None
    for _ in range(2):
        t0 = time.perf_counter()
        r = simulate_dc(sc, wave_policy)
        dt = time.perf_counter() - t0
        best = dt if best is None else min(best, dt)
    assert best < 12.0, f"too slow: {best:.2f}s"
    assert r["metrics"]["n_orders_due"] > 1000


def _skill_kind(worker) -> str:
    if worker.skills.get("pick", 0) > 0 and worker.skills.get("pack", 0) > 0:
        return "flex"
    if worker.skills.get("pick", 0) > 0:
        return "pick"
    return "pack"


def _present_by_kind(sc) -> dict:
    from collections import Counter
    return Counter(_skill_kind(w) for w in sc.workers if w.id not in sc.absent)


def test_roster_remove_takes_workers_off_roster():
    spec = small_spec(overrides={"daily_volume": 30,
                                 "roster_remove": ["W09", "W10", "W14"]})
    sc = make_dc_scenario(spec)
    ids = [w.id for w in sc.workers]
    assert len(sc.workers) == 15
    for gone in ("W09", "W10", "W14"):
        assert gone not in ids
        assert gone not in sc.absent
    # Removed workers are never paid: regular cost covers present workers only.
    r = simulate_dc(sc, wave_policy)
    present = len(sc.workers) - len(sc.absent)
    assert abs(r["metrics"]["regular_cost"] - present * 8.0 * 22.0) < 1e-6
    # An explicit absent list still wins, but never names removed workers.
    spec2 = small_spec(overrides={"daily_volume": 30, "absent": ["W03", "W09"],
                                  "roster_remove": ["W09"]})
    sc2 = make_dc_scenario(spec2)
    assert sc2.absent == ["W03"]
    assert all(w.id != "W09" for w in sc2.workers)


def test_roster_remove_keeps_random_absences():
    rostered_pickers = {f"W{i:02d}" for i in range(1, 9)}
    hits = []
    for seed in range(1, 201):
        sc = make_dc_scenario(DCScenarioSpec(
            "normal", seed, "classic_1block_U",
            {"daily_volume": 30, "roster_remove": ["W09", "W10"]}))
        hit = rostered_pickers & set(sc.absent)
        if hit:
            hits.append((seed, sorted(hit)))
    assert hits, "expected some rostered-picker absences over 200 seeds"


def test_roster_remove_common_random_numbers():
    removed = {"W09", "W10"}
    checked = 0
    for seed in range(1, 201):
        full = make_dc_scenario(DCScenarioSpec(
            "normal", seed, "classic_1block_U", {"daily_volume": 30}))
        cell = make_dc_scenario(DCScenarioSpec(
            "normal", seed, "classic_1block_U",
            {"daily_volume": 30, "roster_remove": sorted(removed)}))
        fp = _present_by_kind(full)
        cp = _present_by_kind(cell)
        # Strictly above the coverage floors in both builds, so the restore
        # loop cannot have fired in either: the cell draw must equal the
        # full-roster draw minus the removed workers.
        if (fp["pick"] > 6 and fp["pack"] > 2 and fp["flex"] > 1
                and cp["pick"] > 4 and cp["pack"] > 2 and cp["flex"] > 1):
            assert set(cell.absent) == set(full.absent) - removed
            checked += 1
    assert checked > 0


def test_roster_remove_scales_coverage_floors():
    # absence_p = 1 draws everyone absent; floors restore to the scaled
    # minimum: floor(0.6 * 8) pickers, floor(0.5 * 4) packers, min(1, 4) flex.
    spec = small_spec(overrides={"daily_volume": 30, "absence_p": 1.0,
                                 "roster_remove": ["W09", "W10"]})
    sc = make_dc_scenario(spec)
    got = _present_by_kind(sc)
    assert got["pick"] == 4
    assert got["pack"] == 2
    assert got["flex"] == 1
# __APPEND__
