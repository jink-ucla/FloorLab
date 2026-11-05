"""Tests for opsr.dc.layout (SPEC_DC.md section 2)."""

import heapq
import random
import time

from opsr.dc.layout import (
    LAYOUTS,
    ROUTE_METHODS,
    Layout,
    LayoutSpec,
    build_layout,
)

PRESETS = ["classic_1block_U", "twoblock_U", "classic_1block_I",
           "narrow_1block_U", "wide_3block_center"]

EPS = 1e-6


def _rand_slot_points(layout, rng, k):
    return [(s.x, s.y) for s in rng.sample(layout.slots, k)]


def _on_network(layout, x, y):
    on_aisle = any(abs(x - ax) <= 1e-6 for ax in layout.aisle_x)
    y_ok = layout.cross_y[0] - 1e-6 <= y <= layout.cross_y[-1] + 1e-6
    x_ok = -1e-6 <= x <= layout.width + 1e-6
    on_cross = any(abs(y - c) <= 1e-6 for c in layout.cross_y)
    return (on_aisle and y_ok) or (on_cross and x_ok)


def _check_route(layout, pts, start, end, method):
    rt = layout.route(pts, start, end, method=method)
    n = len(pts)
    assert sorted(rt.order) == list(range(n)), f"{method} order {rt.order}"
    assert len(rt.waypoints) >= 1
    assert rt.waypoints[0] == start, f"{method} start {rt.waypoints[0]}"
    assert rt.waypoints[-1] == end, f"{method} end {rt.waypoints[-1]}"
    assert abs(sum(l.length for l in rt.legs) - rt.length) <= 1e-6
    seen = [0] * n
    for leg in rt.legs:
        axis = abs(leg.x1 - leg.x0) <= 1e-6 or abs(leg.y1 - leg.y0) <= 1e-6
        assert axis, f"{method} off-axis leg {leg}"
        assert _on_network(layout, leg.x0, leg.y0), f"{method} leg start off net {leg}"
        assert _on_network(layout, leg.x1, leg.y1), f"{method} leg end off net {leg}"
        if leg.aisle is not None:
            assert abs(leg.x0 - layout.aisle_x[leg.aisle]) <= 1e-6
            assert abs(leg.x1 - layout.aisle_x[leg.aisle]) <= 1e-6
            assert 0 <= leg.block < layout.n_blocks
        else:
            assert leg.block is None
            assert any(abs(leg.y0 - c) <= 1e-6 for c in layout.cross_y)
        if leg.pick is not None:
            seen[leg.pick] += 1
            px, py = pts[leg.pick]
            assert abs(leg.x1 - px) <= 1e-6 and abs(leg.y1 - py) <= 1e-6
    if n:
        assert seen == [1] * n, f"{method} picks {seen}"
    # Waypoints match leg endpoints.
    assert len(rt.waypoints) == len(rt.legs) + 1
    for k, leg in enumerate(rt.legs):
        assert abs(leg.x0 - rt.waypoints[k][0]) <= 1e-6
        assert abs(leg.y0 - rt.waypoints[k][1]) <= 1e-6
        assert abs(leg.x1 - rt.waypoints[k + 1][0]) <= 1e-6
        assert abs(leg.y1 - rt.waypoints[k + 1][1]) <= 1e-6
    return rt


def test_preset_slot_counts_and_positions():
    for name in PRESETS:
        assert name in LAYOUTS, f"missing preset {name}"
        layout = build_layout(name)
        assert len(layout.slots) >= 2000, f"{name}: {len(layout.slots)} slots"
        ids = [s.id for s in layout.slots]
        assert len(set(ids)) == len(ids), f"{name} duplicate ids"
        for s in layout.slots:
            assert 0.0 <= s.x <= layout.width
            assert 0.0 <= s.y <= layout.depth
            assert abs(s.x - layout.aisle_x[s.aisle]) <= EPS
            assert layout.cross_y[s.block] < s.y < layout.cross_y[s.block + 1]
            assert layout.slot_by_id[s.id] is s


def test_distance_properties():
    rng = random.Random(7)
    for name in ["classic_1block_U", "twoblock_U", "wide_3block_center"]:
        layout = build_layout(name)
        pts = _rand_slot_points(layout, rng, 12)
        anchors = [layout.depot, layout.pack_drop, layout.reserve] + pts
        for a in anchors:
            assert layout.distance(a, a) == 0.0
        for _ in range(60):
            a, b = rng.choice(anchors), rng.choice(anchors)
            assert abs(layout.distance(a, b) - layout.distance(b, a)) <= 1e-9
        for _ in range(60):
            a, b, c = rng.choice(anchors), rng.choice(anchors), rng.choice(anchors)
            assert layout.distance(a, c) <= layout.distance(a, b) + layout.distance(b, c) + 1e-9


def _dijkstra_dist(layout, query):
    # Node graph over aisle/cross intersections plus every query point.
    nodes = list(query)
    node_of = {tuple(p): k for k, p in enumerate(nodes)}

    def nid(p):
        t = (float(p[0]), float(p[1]))
        if t not in node_of:
            node_of[t] = len(nodes)
            nodes.append(t)
        return node_of[t]

    for ax in layout.aisle_x:
        for c in layout.cross_y:
            nid((ax, c))
    for p in query:
        nid(p)
    adj = [[] for _ in nodes]

    def link(u, v, w):
        adj[u].append((v, w))
        adj[v].append((u, w))

    aisle_nodes: dict = {}
    cross_nodes: dict = {}
    for k, (x, y) in enumerate(nodes):
        for i, ax in enumerate(layout.aisle_x):
            if abs(x - ax) <= 1e-9:
                aisle_nodes.setdefault(i, []).append(k)
        for j, c in enumerate(layout.cross_y):
            if abs(y - c) <= 1e-9:
                cross_nodes.setdefault(j, []).append(k)
    for i, ks in aisle_nodes.items():
        ks = sorted(ks, key=lambda k: nodes[k][1])
        for u, v in zip(ks, ks[1:]):
            link(u, v, abs(nodes[u][1] - nodes[v][1]))
    for j, ks in cross_nodes.items():
        ks = sorted(ks, key=lambda k: nodes[k][0])
        for u, v in zip(ks, ks[1:]):
            link(u, v, abs(nodes[u][0] - nodes[v][0]))

    def shortest(src):
        dist = [float("inf")] * len(nodes)
        dist[src] = 0.0
        heap = [(0.0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist[u]:
                continue
            for v, w in adj[u]:
                nd = d + w
                if nd < dist[v] - 1e-12:
                    dist[v] = nd
                    heapq.heappush(heap, (nd, v))
        return dist

    out = {}
    idx = [node_of[(float(p[0]), float(p[1]))] for p in query]
    for a, u in enumerate(idx):
        dist = shortest(u)
        for b, v in enumerate(idx):
            out[(a, b)] = dist[v]
    return out


def test_distance_matches_dijkstra():
    rng = random.Random(11)
    for name in ["classic_1block_U", "twoblock_U", "wide_3block_center"]:
        layout = build_layout(name)
        picks = _rand_slot_points(layout, rng, 8)
        query = [layout.depot, layout.pack_drop, layout.reserve] + picks
        dij = _dijkstra_dist(layout, query)
        for (a, b), w in dij.items():
            got = layout.distance(query[a], query[b])
            assert abs(got - w) <= 1e-6, f"{name} pair {(a, b)}: {got} vs {w}"


def test_routes_visit_all_stay_on_network():
    rng = random.Random(3)
    for name in PRESETS:
        layout = build_layout(name)
        for k in (1, 5, 20):
            pts = _rand_slot_points(layout, rng, k)
            for method in ROUTE_METHODS:
                _check_route(layout, pts, layout.depot, layout.pack_drop, method)
        # Duplicates and empty tours.
        pts = _rand_slot_points(layout, rng, 3)
        dup = [pts[0], pts[0], pts[1]]
        for method in ROUTE_METHODS:
            _check_route(layout, dup, layout.depot, layout.pack_drop, method)
        for method in ROUTE_METHODS:
            _check_route(layout, [], layout.depot, layout.pack_drop, method)


def test_relative_performance_averages():
    rng = random.Random(5)
    layout = build_layout("classic_1block_U")
    wide = build_layout("wide_3block_center")

    def means(lo, k, reps):
        acc = {m: 0.0 for m in ROUTE_METHODS}
        for _ in range(reps):
            pts = _rand_slot_points(lo, rng, k)
            for m in ROUTE_METHODS:
                acc[m] += lo.route(pts, lo.depot, lo.pack_drop, method=m).length
        return {m: acc[m] / reps for m in ROUTE_METHODS}

    sparse = means(layout, 5, 40)
    assert sparse["nn2opt"] <= min(sparse[m] for m in ROUTE_METHODS if m != "nn2opt") + 1e-6
    assert sparse["largest_gap"] <= sparse["return"] + 1e-6, sparse
    dense = means(layout, 30, 40)
    assert dense["nn2opt"] <= min(dense[m] for m in ROUTE_METHODS if m != "nn2opt") + 1e-6
    assert dense["s_shape"] < dense["return"], dense
    wmid = means(wide, 15, 25)
    assert wmid["nn2opt"] <= min(wmid[m] for m in ROUTE_METHODS if m != "nn2opt") + 1e-6
    assert wmid["largest_gap"] <= wmid["return"] + 1e-6, wmid


def test_hand_computed_small_instance():
    spec = LayoutSpec(name="tiny", n_aisles=2, bays_per_side=2, n_blocks=1,
                      bay_width=2.0, aisle_pitch=5.0, cross_aisle_width=4.0,
                      narrow=False, flow="U", depot="left")
    layout = Layout(spec)
    assert [round(v, 6) for v in layout.aisle_x] == [2.5, 7.5]
    assert [round(v, 6) for v in layout.cross_y] == [2.0, 10.0]
    assert layout.width == 10.0 and layout.depth == 12.0
    # Pairwise distances by hand: same aisle |7-5| = 2; across aisles via
    # either cross-aisle: 3 + 5 + 5 = 13.
    assert layout.distance((2.5, 5.0), (2.5, 7.0)) == 2.0
    assert layout.distance((2.5, 5.0), (7.5, 7.0)) == 13.0
    assert layout.distance((2.5, 2.0), (7.5, 5.0)) == 8.0
    start = (2.5, 2.0)
    pts = [(2.5, 5.0), (2.5, 7.0)]
    rt = layout.route(pts, start, start, method="return")
    assert rt.order == [0, 1]
    assert abs(rt.length - 10.0) <= 1e-6  # 3 out + 2 between + 5 back
    rt_s = layout.route(pts, start, start, method="s_shape")
    assert rt_s.order == [0, 1]
    assert abs(rt_s.length - 16.0) <= 1e-6  # full traverse 8 + shortest way back 8
    for method in ROUTE_METHODS:
        _check_route(layout, pts, start, start, method)


def test_routing_timing():
    layout = build_layout("classic_1block_U")
    rng = random.Random(9)
    pts = _rand_slot_points(layout, rng, 20)
    timings = {}
    for method in ROUTE_METHODS:
        for _ in range(2):  # warm-up
            layout.route(pts, layout.depot, layout.pack_drop, method=method)
        t0 = time.perf_counter()
        reps = 10
        for _ in range(reps):
            layout.route(pts, layout.depot, layout.pack_drop, method=method)
        timings[method] = (time.perf_counter() - t0) / reps
    print("ms per route (20 pts): " + ", ".join(
        f"{m}={timings[m] * 1000:.2f}" for m in ROUTE_METHODS))
    for method in ("s_shape", "return", "largest_gap", "combined"):
        assert timings[method] < 0.008, f"{method} too slow: {timings[method]}"
    assert timings["nn2opt"] < 0.02, f"nn2opt too slow: {timings['nn2opt']}"


def _velocity_table():
    lines = []
    for name in PRESETS:
        layout = build_layout(name)
        rng = random.Random(123)
        # Velocity skew: weight ~ 1 / (1 + depot distance), top slots hottest.
        weights = []
        for s in layout.slots:
            d = layout.distance((s.x, s.y), layout.depot)
            weights.append(1.0 / (1.0 + d / 10.0))
        total = sum(weights)
        probs = [w / total for w in weights]
        row = {"name": name, "slots": len(layout.slots),
               "floor": f"{layout.width:.1f}x{layout.depth:.1f}"}
        for k in (5, 15, 30):
            avg = {m: 0.0 for m in ROUTE_METHODS}
            reps = 30
            for _ in range(reps):
                pick = []
                for _ in range(k):
                    r = rng.random()
                    cum, chosen = 0.0, 0
                    for i, p in enumerate(probs):
                        cum += p
                        if r <= cum:
                            chosen = i
                            break
                    pick.append((layout.slots[chosen].x, layout.slots[chosen].y))
                for m in ROUTE_METHODS:
                    avg[m] += layout.route(pick, layout.depot, layout.pack_drop,
                                           method=m).length
            for m in ROUTE_METHODS:
                row[(k, m)] = avg[m] / reps
        lines.append(row)
    return lines


def test_print_preset_table():
    rows = _velocity_table()
    header = f"{'preset':<20} {'slots':>6} {'floor':>12}" + "".join(
        f" {m:>9}" for m in ROUTE_METHODS)
    print(header)
    for row in rows:
        for k in (5, 15, 30):
            vals = " ".join(f"{row[(k, m)]:9.1f}" for m in ROUTE_METHODS)
            print(f"{row['name']:<20} {row['slots']:>6} {row['floor']:>12} k={k} {vals}")
            assert all(row[(k, m)] > 0 for m in ROUTE_METHODS)
