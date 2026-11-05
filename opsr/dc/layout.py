"""Warehouse geometry and picker routing (SPEC_DC.md section 2).

Network: parallel pick aisles along +y crossed by cross-aisles along x.
``LayoutSpec.bays_per_side`` is the number of bays per aisle side summed over
all blocks, so ``total slots = n_aisles * 2 * bays_per_side`` regardless of
``n_blocks`` (each block gets ``bays_per_side // n_blocks`` bays, the first
``remainder`` blocks getting one extra). Presets use larger ``bays_per_side``
than the section-2 default so every preset holds >= 2,000 SKUs.

Multi-block rule: s_shape / return / largest_gap / combined visit non-empty
blocks front-to-back (increasing block index). Travel between blocks and from
the last position to ``end`` uses the pairwise shortest path. Within a block
every method starts at that block's front cross-aisle; s_shape snakes,
return stays on the front cross-aisle, largest_gap does a front pass plus a
back pass (taking the cheaper of that and plain return per block), combined
picks traverse vs return per aisle by dynamic programming. nn2opt is a global
nearest-neighbour + 2-opt tour on ``distance`` chained with shortest paths,
falling back to the best heuristic route when that is shorter.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Sequence, Tuple

Point = Tuple[float, float]

ROUTE_METHODS = ("s_shape", "return", "largest_gap", "combined", "nn2opt")
ROUTE_METHODS_V2 = ROUTE_METHODS + ("printed",)

_EPS = 1e-9


@dataclass(frozen=True)
class LayoutSpec:
    """Spec values from SPEC_DC.md section 2."""

    name: str
    n_aisles: int = 10
    bays_per_side: int = 24
    n_blocks: int = 1
    bay_width: float = 1.3
    aisle_pitch: float = 3.6
    cross_aisle_width: float = 3.0
    narrow: bool = False
    flow: str = "U"
    depot: str = "left"
    n_pack_stations: int = 4
    n_docks: int = 3
    bins_per_bay: int = 1
    shelf_depth_m: float = 0.0
    staging_lanes: int = 1
    station_place: str = "spread"
    v2: bool = False
    # Dragged positions (LAY2); None means today's automatic position.
    pack_at: float | None = None
    dock_at: Tuple[float, ...] | None = None
    in_at: float | None = None


@dataclass(frozen=True)
class Bin:
    """One storage bin; (x, y) is the bay face standing point."""

    id: str
    slot: str
    aisle: int
    side: str
    gbay: int
    k: int
    x: float
    y: float


@dataclass(frozen=True)
class Slot:
    """One pick face; (x, y) is the standing point on the aisle centreline."""

    id: str
    aisle: int
    block: int
    side: str
    bay: int
    x: float
    y: float


@dataclass(frozen=True)
class Leg:
    """One straight axis-aligned move; aisle/block set inside an aisle segment."""

    x0: float
    y0: float
    x1: float
    y1: float
    length: float
    aisle: int | None
    block: int | None
    pick: int | None


@dataclass
class Route:
    """Tour visiting every point; sum(leg.length) == length."""

    length: float
    order: List[int]
    waypoints: List[Point]
    legs: List[Leg]


class Layout:
    """Derived geometry plus closed-form distance and heuristic routing."""

    def __init__(self, spec: LayoutSpec) -> None:
        self.spec = spec
        self.name = spec.name
        self.n_aisles = spec.n_aisles
        self.n_blocks = spec.n_blocks
        self.narrow = spec.narrow
        self.flow = spec.flow
        n = spec.n_aisles
        pitch = spec.aisle_pitch
        self.aisle_x: List[float] = [(i + 0.5) * pitch for i in range(n)]
        self.width: float = n * pitch
        total = spec.bays_per_side
        nb = spec.n_blocks
        base, rem = divmod(total, nb)
        self.bays_in_block: List[int] = [base + 1 if b < rem else base for b in range(nb)]
        cw = spec.cross_aisle_width
        self.cross_y: List[float] = []
        y = 0.0
        for k in range(nb + 1):
            self.cross_y.append(y + cw / 2.0)
            y += cw
            if k < nb:
                y += self.bays_in_block[k] * spec.bay_width
        self.depth: float = y
        # Block interior edges (front/back walls of the rack run).
        self._block_lo: List[float] = [self.cross_y[b] + cw / 2.0 for b in range(nb)]
        self._block_hi: List[float] = [self.cross_y[b + 1] - cw / 2.0 for b in range(nb)]
        slots: List[Slot] = []
        for i in range(n):
            for b in range(nb):
                y0 = self._block_lo[b]
                for side in ("L", "R"):
                    for j in range(self.bays_in_block[b]):
                        yy = y0 + (j + 0.5) * spec.bay_width
                        sid = f"A{i:02d}-B{b}-{side}-{j:02d}"
                        slots.append(Slot(sid, i, b, side, j, self.aisle_x[i], yy))
        self.slots: List[Slot] = slots
        self.slot_by_id: Dict[str, Slot] = {s.id: s for s in slots}
        cy0 = self.cross_y[0]
        _v2 = bool(getattr(spec, "v2", False))
        pack_at = getattr(spec, "pack_at", None)
        self._pack_dir: float | None = None
        if pack_at is not None:
            pi = min(n - 1, max(0, int(math.floor(float(pack_at) * n))))
            ps = -1.0 if pi > n // 2 else 1.0
            self._pack_dir = ps
            self.depot: Point = (self.aisle_x[pi], cy0)
            self.pack_drop: Point = (min(self.width - 0.5, max(0.5, self.aisle_x[pi] + ps * 1.0)), cy0)
        elif spec.depot == "center":
            if _v2:
                cx = self.aisle_x[n // 2]
                self.depot: Point = (cx, cy0)
                self.pack_drop: Point = (min(self.width - 0.5, cx + 1.0), cy0)
            else:
                self.depot: Point = (self.width / 2.0, cy0)
                self.pack_drop: Point = (min(self.width - 0.5, self.width / 2.0 + 1.0), cy0)
        elif spec.depot == "right" and _v2:
            self.depot: Point = (self.aisle_x[-1], cy0)
            self.pack_drop: Point = (max(0.5, self.aisle_x[-1] - 1.0), cy0)
        else:
            self.depot = (self.aisle_x[0], cy0)
            self.pack_drop = (min(self.aisle_x[0] + 1.0, self.width - 0.5), cy0)
        if spec.flow == "I":
            self.reserve: Point = (self.aisle_x[-1], self.cross_y[-1])
        else:
            self.reserve = (self.width - 0.5, cy0)
        in_at = getattr(spec, "in_at", None)
        if in_at is not None:
            in_y = self.cross_y[-1] if spec.flow == "I" else cy0
            in_x = min(self.width - 0.5, max(0.5, float(in_at) * self.width))
            self.reserve = (in_x, in_y)
        self.stations: List[Tuple[str, float, float]] = self._build_stations(spec)
        self.docks: List[Tuple[str, float, float]] = [
            (f"D{k + 1}", self.width * (k + 1) / (spec.n_docks + 1), 0.25)
            for k in range(spec.n_docks)
        ]
        dock_at = getattr(spec, "dock_at", None)
        if dock_at is not None:
            self.docks = [(f"D{k + 1}", float(dock_at[k]) * self.width, 0.25)
                          for k in range(spec.n_docks)]
        if spec.flow == "I":
            self.receiving: Point = (self.width - 0.5, self.cross_y[-1])
        else:
            self.receiving = (0.5, cy0)
        if in_at is not None:
            self.receiving = self.reserve
        self.break_room: Point = (0.5, self.depth - 0.5)
        self._aisle_of_exact: Dict[float, int] = {x: i for i, x in enumerate(self.aisle_x)}
        self._bins: List[Bin] | None = None
        self._bin_index: Dict[str, int] | None = None

    def _build_stations(self, spec: LayoutSpec) -> List[Tuple[str, float, float]]:
        """Pack stations; v2 depot placement clusters them by the pack drop."""
        if bool(getattr(spec, "v2", False)) and str(getattr(spec, "station_place", "spread")) == "depot":
            s = -1.0 if str(spec.depot) == "right" else 1.0
            if self._pack_dir is not None:
                s = self._pack_dir
            px = float(self.pack_drop[0])
            return [(f"P{k + 1}", px + s * (1.0 + 1.6 * k), 0.6)
                    for k in range(spec.n_pack_stations)]
        return [(f"P{k + 1}", self.width * (k + 1) / (spec.n_pack_stations + 1), 0.6)
                for k in range(spec.n_pack_stations)]

    @property
    def bins(self) -> List[Bin]:
        """v2 storage bins in canonical order (aisle, side, gbay, k)."""
        if self._bins is None:
            by_slot = {s.id: s for s in self.slots}
            per = max(1, int(getattr(self.spec, "bins_per_bay", 1)))
            # Global bay index: bays counted front-to-back across blocks.
            offsets: List[int] = []
            acc = 0
            for b in range(self.n_blocks):
                offsets.append(acc)
                acc += self.bays_in_block[b]
            out: List[Bin] = []
            for i in range(self.n_aisles):
                for side in ("L", "R"):
                    for b in range(self.n_blocks):
                        for j in range(self.bays_in_block[b]):
                            gbay = offsets[b] + j
                            # Find the matching slot id.
                            sid = None
                            for s in self.slots:
                                if s.aisle == i and s.block == b and s.side == side and s.bay == j:
                                    sid = s
                                    break
                            assert sid is not None
                            for k in range(per):
                                bid = f"A{i + 1:02d}-{side}-{gbay + 1:02d}-{k + 1:02d}"
                                out.append(Bin(bid, sid.id, i, side, gbay, k, sid.x, sid.y))
            self._bins = out
        return self._bins

    @property
    def bin_index(self) -> Dict[str, int]:
        """Bin id to canonical index."""
        if self._bin_index is None:
            self._bin_index = {b.id: i for i, b in enumerate(self.bins)}
        return self._bin_index

    @property
    def staging(self) -> List[Tuple[int, float, float]]:
        """Staging lanes: staging_lanes per dock, 1.2 m apart at y = 0.9."""
        lanes = max(1, int(getattr(self.spec, "staging_lanes", 1)))
        out: List[Tuple[int, float, float]] = []
        for di, (did, dx, _dy) in enumerate(self.docks):
            for j in range(lanes):
                out.append((di, float(dx) + (j - (lanes - 1) / 2.0) * 1.2, 0.9))
        return out

    @property
    def door(self) -> Point:
        """Receiving point (v2 staging door)."""
        return self.receiving

    def route_in_sequence(self, points: Sequence[Sequence[float]],
                          start: Sequence[float], end: Sequence[float]) -> Route:
        """Visit points in the given order via shortest legs (v2 printed)."""
        layout = self
        pts = [(float(p[0]), float(p[1])) for p in points]
        start, end = (float(start[0]), float(start[1])), (float(end[0]), float(end[1]))
        legs, wps, cur = [], [start], start
        if pts and layout._aisle_of(start[0]) is None:
            ax = layout.aisle_x[layout._nearest_aisle(pts[0][0])]
            layout._shortest_legs(legs, wps, cur, (ax, start[1])); cur = (ax, start[1])
        for i, p in enumerate(pts):
            n0 = len(legs); layout._shortest_legs(legs, wps, cur, p)
            if len(legs) == n0: layout._push(legs, wps, p[0], p[1], p[0], p[1], layout._aisle_of(p[0]), layout._block_nearest(p[1]), i)
            else: l = legs[-1]; legs[-1] = Leg(l.x0, l.y0, l.x1, l.y1, l.length, l.aisle, l.block, i)
            cur = p
        if pts and layout._aisle_of(end[0]) is None:
            layout._shortest_legs(legs, wps, cur, (cur[0], end[1])); cur = (cur[0], end[1])
        layout._shortest_legs(legs, wps, cur, end)
        return Route(sum(l.length for l in legs), list(range(len(pts))), wps, legs)

    # -- point classification -------------------------------------------------
    def _aisle_of(self, x: float) -> int | None:
        if x in self._aisle_of_exact:
            return self._aisle_of_exact[x]
        for i, ax in enumerate(self.aisle_x):
            if abs(x - ax) <= _EPS:
                return i
        return None

    def _block_of_y(self, y: float) -> int | None:
        for b in range(self.n_blocks):
            if self.cross_y[b] + _EPS < y < self.cross_y[b + 1] - _EPS:
                return b
        return None

    def _block_nearest(self, y: float) -> int:
        b = self._block_of_y(y)
        if b is not None:
            return b
        best, bd = 0, float("inf")
        for k in range(self.n_blocks):
            mid = (self._block_lo[k] + self._block_hi[k]) / 2.0
            d = abs(y - mid)
            if d < bd:
                best, bd = k, d
        return best

    # -- distance -------------------------------------------------------------
    def distance(self, a: Sequence[float], b: Sequence[float]) -> float:
        """Closed-form shortest network distance (SPEC_DC.md section 2)."""
        xa, ya = float(a[0]), float(a[1])
        xb, yb = float(b[0]), float(b[1])
        ia = self._aisle_of(xa)
        ib = self._aisle_of(xb)
        if ia is not None and ia == ib:
            return abs(ya - yb)
        best = float("inf")
        dx = abs(xa - xb)
        for c in self.cross_y:
            d = abs(ya - c) + dx + abs(yb - c)
            if d < best:
                best = d
        return best

    # -- low-level leg helpers ------------------------------------------------
    def _block_of_mid(self, y0: float, y1: float) -> int | None:
        mid = (y0 + y1) / 2.0
        return self._block_of_y(mid)

    def _push(self, legs: List[Leg], wps: List[Point], x0: float, y0: float,
              x1: float, y1: float, aisle: int | None, block: int | None,
              pick: int | None) -> None:
        if abs(x1 - x0) <= _EPS and abs(y1 - y0) <= _EPS:
            if pick is None:
                return
            legs.append(Leg(x0, y0, x1, y1, 0.0, aisle, block, pick))
            wps.append((x1, y1))
            return
        length = abs(x1 - x0) + abs(y1 - y0)
        legs.append(Leg(x0, y0, x1, y1, length, aisle, block, pick))
        wps.append((x1, y1))

    def _vertical_legs(self, legs: List[Leg], wps: List[Point], aisle: int,
                       y0: float, y1: float, picks: List[Tuple[float, int]]) -> None:
        """Walk along one aisle from y0 to y1, picking in travel order."""
        cur = y0
        x = self.aisle_x[aisle]
        for py, idx in picks:
            blk = self._block_of_mid(cur, py)
            self._push(legs, wps, x, cur, x, py, aisle, blk, idx)
            cur = py
        if abs(y1 - cur) > _EPS:
            blk = self._block_of_mid(cur, y1)
            self._push(legs, wps, x, cur, x, y1, aisle, blk, None)

    def _shortest_legs(self, legs: List[Leg], wps: List[Point],
                       a: Point, b: Point) -> None:
        """Append a shortest network path from a to b (no picks)."""
        xa, ya = float(a[0]), float(a[1])
        xb, yb = float(b[0]), float(b[1])
        if abs(xa - xb) <= _EPS and abs(ya - yb) <= _EPS:
            return
        ia = self._aisle_of(xa)
        ib = self._aisle_of(xb)
        if ia is not None and ia == ib:
            mids = sorted(c for c in self.cross_y if min(ya, yb) + _EPS < c < max(ya, yb) - _EPS)
            cuts = [ya] + mids + [yb] if ya <= yb else [ya] + mids[::-1] + [yb]
            for k in range(len(cuts) - 1):
                lo, hi = cuts[k], cuts[k + 1]
                if abs(hi - lo) <= _EPS:
                    continue
                blk = self._block_of_y((lo + hi) / 2.0)
                self._push(legs, wps, xa, lo, xa, hi, ia, blk, None)
            return
        a_on_cross = any(abs(ya - c) <= _EPS for c in self.cross_y)
        b_on_cross = any(abs(yb - c) <= _EPS for c in self.cross_y)
        if a_on_cross and b_on_cross and ia is None and ib is None:
            ca = min(self.cross_y, key=lambda c: abs(ya - c))
            cb = min(self.cross_y, key=lambda c: abs(yb - c))
            if abs(ca - cb) > _EPS:
                # No direct vertical off-aisle: route via the cheapest aisle.
                bi = min(range(self.n_aisles),
                         key=lambda i: abs(xa - self.aisle_x[i]) + abs(self.aisle_x[i] - xb))
                bx = self.aisle_x[bi]
                self._push(legs, wps, xa, ya, bx, ca, None, None, None)
                self._shortest_legs(legs, wps, (bx, ca), (bx, cb))
                self._push(legs, wps, bx, cb, xb, yb, None, None, None)
                return
        best_c = min(self.cross_y, key=lambda c: abs(ya - c) + abs(xa - xb) + abs(yb - c))
        if ia is not None and abs(ya - best_c) > _EPS:
            self._shortest_legs(legs, wps, (xa, ya), (xa, best_c))
            xa, ya = xa, best_c
        if abs(xb - xa) > _EPS:
            self._push(legs, wps, xa, best_c, xb, best_c, None, None, None)
            xa = xb
        if abs(yb - best_c) > _EPS:
            self._shortest_legs(legs, wps, (xa, best_c), (xb, yb))

    # -- routing --------------------------------------------------------------
    def route(self, points: Sequence[Sequence[float]], start: Sequence[float],
              end: Sequence[float], method: str = "s_shape") -> Route:
        """Build a network tour from start through all points to end."""
        if method == "printed":
            pts0: List[Point] = [(float(p[0]), float(p[1])) for p in points]
            s0: Point = (float(start[0]), float(start[1]))
            e0: Point = (float(end[0]), float(end[1]))
            return self.route_in_sequence(pts0, s0, e0)
        if method not in ROUTE_METHODS:
            raise ValueError(f"unknown route method {method!r}")
        pts: List[Point] = [(float(p[0]), float(p[1])) for p in points]
        s: Point = (float(start[0]), float(start[1]))
        e: Point = (float(end[0]), float(end[1]))
        if method == "nn2opt":
            return self._route_nn2opt(pts, s, e)
        if method == "s_shape":
            return self._route_blocks(pts, s, e, "s_shape")
        if method == "return":
            return self._route_blocks(pts, s, e, "return")
        if method == "largest_gap":
            return self._route_blocks(pts, s, e, "largest_gap")
        return self._route_blocks(pts, s, e, "combined")

    def _finish(self, order: List[int], wps: List[Point], legs: List[Leg]) -> Route:
        length = sum(l.length for l in legs)
        return Route(length, order, wps, legs)

    def _route_blocks(self, pts: List[Point], s: Point, e: Point, method: str) -> Route:
        n = len(pts)
        if n == 0:
            legs: List[Leg] = []
            wps: List[Point] = [s]
            self._shortest_legs(legs, wps, s, e)
            if not legs:
                wps = [s, e]
            return self._finish([], wps, legs)
        by_block: Dict[int, List[int]] = {}
        for i, p in enumerate(pts):
            b = self._block_nearest(p[1])
            by_block.setdefault(b, []).append(i)
        legs = []
        order: List[int] = []
        wps = [s]
        cur = s
        for b in sorted(by_block):
            idxs = by_block[b]
            first_aisle = min(self._aisle_of_exact.get(pts[i][0], self._nearest_aisle(pts[i][0])) for i in idxs)
            entry = (self.aisle_x[first_aisle], self.cross_y[b])
            self._shortest_legs(legs, wps, cur, entry)
            cur = entry
            if method == "s_shape":
                cur = self._block_s_shape(b, idxs, pts, legs, order, wps, cur)
            elif method == "return":
                cur = self._block_return(b, idxs, pts, legs, order, wps, cur)
            elif method == "largest_gap":
                cur = self._block_largest_gap(b, idxs, pts, legs, order, wps, cur)
            else:
                cur = self._block_combined(b, idxs, pts, legs, order, wps, cur)
        self._shortest_legs(legs, wps, cur, e)
        return self._finish(order, wps, legs)

    def _nearest_aisle(self, x: float) -> int:
        return min(range(self.n_aisles), key=lambda i: abs(self.aisle_x[i] - x))

    def _aisle_picks(self, b: int, idxs: List[int], pts: List[Point]) -> Dict[int, List[int]]:
        out: Dict[int, List[int]] = {}
        for i in idxs:
            a = self._aisle_of(pts[i][0])
            if a is None:
                a = self._nearest_aisle(pts[i][0])
            out.setdefault(a, []).append(i)
        return out

    def _block_s_shape(self, b: int, idxs: List[int], pts: List[Point],
                       legs: List[Leg], order: List[int], wps: List[Point], cur: Point) -> Point:
        ap = self._aisle_picks(b, idxs, pts)
        aisles = sorted(ap)
        yf, yb = self.cross_y[b], self.cross_y[b + 1]
        for k, ai in enumerate(aisles):
            x = self.aisle_x[ai]
            if k == 0:
                picks = sorted(((pts[i][1], i) for i in ap[ai]))
                for _, i in picks:
                    order.append(i)
                self._vertical_legs(legs, wps, ai, yf, yb, picks)
                cur = (x, yb)
            else:
                px = self.aisle_x[aisles[k - 1]]
                _, side = cur[0], cur[1]
                self._push(legs, wps, px, side, x, side, None, None, None)
                tgt = yf if abs(side - yb) <= _EPS else yb
                rev = tgt < side
                picks = sorted(((pts[i][1], i) for i in ap[ai]), reverse=rev)
                for _, i in picks:
                    order.append(i)
                self._vertical_legs(legs, wps, ai, side, tgt, picks)
                cur = (x, tgt)
        return cur

    def _block_return(self, b: int, idxs: List[int], pts: List[Point],
                      legs: List[Leg], order: List[int], wps: List[Point], cur: Point) -> Point:
        ap = self._aisle_picks(b, idxs, pts)
        aisles = sorted(ap)
        yf = self.cross_y[b]
        for ai in aisles:
            x = self.aisle_x[ai]
            if abs(cur[0] - x) > _EPS or abs(cur[1] - yf) > _EPS:
                self._push(legs, wps, cur[0], yf, x, yf, None, None, None)
                cur = (x, yf)
            picks = sorted(((pts[i][1], i) for i in ap[ai]))
            top = picks[-1][0]
            for _, i in picks:
                order.append(i)
            self._vertical_legs(legs, wps, ai, yf, top, picks)
            self._push(legs, wps, x, top, x, yf, ai, self._block_of_mid(top, yf), None)
            cur = (x, yf)
        return cur

    def _gap_two_pass(self, b: int, idxs: List[int], pts: List[Point]):
        """Return (length, order) sketch of the two-pass gap tour for one block."""
        ap = self._aisle_picks(b, idxs, pts)
        aisles = sorted(ap)
        yf, yb = self.cross_y[b], self.cross_y[b + 1]
        front_need: Dict[int, List[Tuple[float, int]]] = {}
        back_need: Dict[int, List[Tuple[float, int]]] = {}
        for ai in aisles:
            ys = sorted((pts[i][1], i) for i in ap[ai])
            bounds = [(yf, None)] + [(yy, i) for yy, i in ys] + [(yb, None)]
            gi = max(range(len(bounds) - 1),
                     key=lambda k: bounds[k + 1][0] - bounds[k][0])
            lo = bounds[gi][0]
            hi = bounds[gi + 1][0]
            front_need[ai] = [(yy, i) for yy, i in ys if yy <= lo + _EPS]
            back_need[ai] = [(yy, i) for yy, i in ys if yy >= hi - _EPS]
        length = 0.0
        order: List[int] = []
        # Front pass left -> right.
        prev = None
        for ai in aisles:
            if prev is not None:
                length += abs(self.aisle_x[ai] - self.aisle_x[prev])
            prev = ai
            if front_need[ai]:
                top = max(yy for yy, _ in front_need[ai])
                length += 2.0 * (top - yf)
                for _, i in sorted(front_need[ai]):
                    order.append(i)
        back_aisles = [ai for ai in reversed(aisles) if back_need[ai]]
        if front_need and any(back_need.values()) and any(front_need.values()):
            length += (yb - yf)  # last aisle front -> back
        prev = None
        for ai in reversed(aisles):
            if back_need[ai]:
                if prev is not None:
                    length += abs(self.aisle_x[prev] - self.aisle_x[ai])
                prev = ai
                bot = min(yy for yy, _ in back_need[ai])
                length += 2.0 * (yb - bot)
                for _, i in sorted(back_need[ai], reverse=True):
                    order.append(i)
        if any(back_need.values()) and any(front_need.values()):
            length += (yb - yf)  # first aisle back -> front
        elif any(back_need.values()) and not any(front_need.values()):
            # Served only from the back: go there and back via edge aisles.
            length += 2.0 * (yb - yf)
        return length, order, front_need, back_need

    def _block_largest_gap(self, b: int, idxs: List[int], pts: List[Point],
                           legs: List[Leg], order: List[int], wps: List[Point], cur: Point) -> Point:
        # Plain return cost for comparison ( Tour starts/ends on block front ).
        ap = self._aisle_picks(b, idxs, pts)
        aisles = sorted(ap)
        yf = self.cross_y[b]
        ret_cost = 0.0
        prev = None
        for ai in aisles:
            if prev is not None:
                ret_cost += abs(self.aisle_x[ai] - self.aisle_x[prev])
            prev = ai
            top = max(pts[i][1] for i in ap[ai])
            ret_cost += 2.0 * (top - yf)
        gap_cost, _, front_need, back_need = self._gap_two_pass(b, idxs, pts)
        if gap_cost >= ret_cost - _EPS:
            return self._block_return(b, idxs, pts, legs, order, wps, cur)
        yf, yb = self.cross_y[b], self.cross_y[b + 1]
        # Front pass.
        for k, ai in enumerate(aisles):
            x = self.aisle_x[ai]
            if k == 0:
                cur = (x, yf)
            else:
                px = self.aisle_x[aisles[k - 1]]
                self._push(legs, wps, px, yf, x, yf, None, None, None)
                cur = (x, yf)
            if front_need[ai]:
                picks = sorted(front_need[ai])
                top = picks[-1][0]
                for _, i in picks:
                    order.append(i)
                self._vertical_legs(legs, wps, ai, yf, top, picks)
                self._push(legs, wps, x, top, x, yf, ai, self._block_of_mid(top, yf), None)
        if any(back_need.values()):
            last = aisles[-1]
            x = self.aisle_x[last]
            self._push(legs, wps, x, yf, x, yb, last, b, None)
            cur = (x, yb)
            for ai in reversed(aisles):
                x = self.aisle_x[ai]
                if abs(cur[0] - x) > _EPS:
                    self._push(legs, wps, cur[0], yb, x, yb, None, None, None)
                    cur = (x, yb)
                if back_need[ai]:
                    picks = sorted(back_need[ai], reverse=True)
                    bot = picks[-1][0]
                    for _, i in picks:
                        order.append(i)
                    # Walk down from the back, picking top-down.
                    cur_y = yb
                    for py, i in picks:
                        self._push(legs, wps, x, cur_y, x, py, ai,
                                   self._block_of_mid(cur_y, py), i)
                        cur_y = py
                    self._push(legs, wps, x, cur_y, x, yb, ai,
                               self._block_of_mid(cur_y, yb), None)
                    cur = (x, yb)
            first = aisles[0]
            x = self.aisle_x[first]
            if abs(cur[0] - x) > _EPS:
                self._push(legs, wps, cur[0], yb, x, yb, None, None, None)
            self._push(legs, wps, x, yb, x, yf, first, b, None)
            cur = (x, yf)
        return cur

    def _block_combined(self, b: int, idxs: List[int], pts: List[Point],
                        legs: List[Leg], order: List[int], wps: List[Point], cur: Point) -> Point:
        ap = self._aisle_picks(b, idxs, pts)
        aisles = sorted(ap)
        yf, yb = self.cross_y[b], self.cross_y[b + 1]
        tops = {ai: max(pts[i][1] for i in ap[ai]) for ai in aisles}
        bots = {ai: min(pts[i][1] for i in ap[ai]) for ai in aisles}
        full = yb - yf
        # dp[i][s]: min cost covering aisles[..i], ending on side s (0 front,1 back).
        INF = float("inf")
        dp = [[INF, INF] for _ in aisles]
        par = [[None, None] for _ in aisles]
        dp[0][0] = 2.0 * (tops[aisles[0]] - yf)  # return-front
        par[0][0] = ("ret0", -1, -1)
        dp[0][1] = full  # traverse front -> back
        par[0][1] = ("trav", -1, -1)
        for k in range(1, len(aisles)):
            ai, pj = aisles[k], aisles[k - 1]
            dx = abs(self.aisle_x[ai] - self.aisle_x[pj])
            # End front: return-front from front, or traverse back -> front.
            c1 = dp[k - 1][0] + dx + 2.0 * (tops[ai] - yf)
            c2 = dp[k - 1][1] + dx + full
            if c1 <= c2:
                dp[k][0], par[k][0] = c1, ("retF", k - 1, 0)
            else:
                dp[k][0], par[k][0] = c2, ("travBF", k - 1, 1)
            # End back: return-back from back, or traverse front -> back.
            c3 = dp[k - 1][1] + dx + 2.0 * (yb - bots[ai])
            c4 = dp[k - 1][0] + dx + full
            if c3 <= c4:
                dp[k][1], par[k][1] = c3, ("retB", k - 1, 1)
            else:
                dp[k][1], par[k][1] = c4, ("travFB", k - 1, 0)
        side = 0 if dp[-1][0] <= dp[-1][1] else 1
        actions: List[str] = ["" for _ in aisles]
        k, s = len(aisles) - 1, side
        while k >= 0:
            act, pk, ps = par[k][s]
            actions[k] = act
            k, s = pk, ps
        for k, ai in enumerate(aisles):
            x = self.aisle_x[ai]
            act = actions[k]
            if k > 0:
                px = self.aisle_x[aisles[k - 1]]
                prev_end_front = self._act_ends_front(actions[k - 1])
                cur_side_y = yf if prev_end_front else yb
                self._push(legs, wps, px, cur_side_y, x, cur_side_y, None, None, None)
            if act == "ret0" or act == "retF":
                picks = sorted(((pts[i][1], i) for i in ap[ai]))
                for _, i in picks:
                    order.append(i)
                top = tops[ai]
                self._vertical_legs(legs, wps, ai, yf, top, picks)
                self._push(legs, wps, x, top, x, yf, ai, self._block_of_mid(top, yf), None)
                cur = (x, yf)
            elif act == "retB":
                picks = sorted(((pts[i][1], i) for i in ap[ai]), reverse=True)
                for _, i in picks:
                    order.append(i)
                bot = bots[ai]
                cur_y = yb
                for py, i in picks:
                    self._push(legs, wps, x, cur_y, x, py, ai,
                               self._block_of_mid(cur_y, py), i)
                    cur_y = py
                self._push(legs, wps, x, cur_y, x, yb, ai,
                           self._block_of_mid(cur_y, yb), None)
                cur = (x, yb)
            else:  # traverse
                if k == 0:
                    picks = sorted(((pts[i][1], i) for i in ap[ai]))
                    for _, i in picks:
                        order.append(i)
                    self._vertical_legs(legs, wps, ai, yf, yb, picks)
                    cur = (x, yb)
                else:
                    prev_end_front = self._act_ends_front(actions[k - 1])
                    start_y = yf if prev_end_front else yb
                    tgt = yb if prev_end_front else yf
                    rev = tgt < start_y
                    picks = sorted(((pts[i][1], i) for i in ap[ai]), reverse=rev)
                    for _, i in picks:
                        order.append(i)
                    self._vertical_legs(legs, wps, ai, start_y, tgt, picks)
                    cur = (x, tgt)
        return cur

    @staticmethod
    def _act_ends_front(act: str) -> bool:
        return act in ("ret0", "retF", "travBF")

    # -- nearest neighbour + 2-opt ------------------------------------------------
    def _route_nn2opt(self, pts: List[Point], s: Point, e: Point) -> Route:
        n = len(pts)
        if n == 0:
            legs: List[Leg] = []
            wps: List[Point] = [s]
            self._shortest_legs(legs, wps, s, e)
            if not legs:
                wps = [s, e]
            return self._finish([], wps, legs)
        ds = [self.distance(s, p) for p in pts]
        de = [self.distance(p, e) for p in pts]
        d = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                v = self.distance(pts[i], pts[j])
                d[i][j] = v
                d[j][i] = v

        def tour_len(ord_: List[int]) -> float:
            tot = ds[ord_[0]] + de[ord_[-1]]
            for k in range(len(ord_) - 1):
                tot += d[ord_[k]][ord_[k + 1]]
            return tot

        unvis = set(range(n))
        order: List[int] = []
        cur = -1
        while unvis:
            if cur == -1:
                nxt = min(unvis, key=lambda j: (ds[j], j))
            else:
                nxt = min(unvis, key=lambda j: (d[cur][j], j))
            order.append(nxt)
            unvis.remove(nxt)
            cur = nxt
        improved = True
        while improved:
            improved = False
            best = tour_len(order)
            for i in range(n):
                for j in range(i + 1, n):
                    cand = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                    v = tour_len(cand)
                    if v < best - _EPS:
                        order, best = cand, v
                        improved = True
            # Single sweep per while iteration is O(n^3) with full tour_len;
            # tours are <= 40 points and this loop rarely repeats, well fast.
        legs = []
        wps: List[Point] = [s]
        o: List[int] = []
        cur_p = s
        for idx in order:
            before = len(legs)
            self._shortest_legs(legs, wps, cur_p, pts[idx])
            if len(legs) == before:
                self._push(legs, wps, pts[idx][0], pts[idx][1],
                           pts[idx][0], pts[idx][1], self._aisle_of(pts[idx][0]),
                           self._block_nearest(pts[idx][1]), idx)
            else:
                last = legs[-1]
                legs[-1] = Leg(last.x0, last.y0, last.x1, last.y1, last.length,
                               last.aisle, last.block, idx)
            o.append(idx)
            cur_p = pts[idx]
        self._shortest_legs(legs, wps, cur_p, e)
        tsp = self._finish(o, wps, legs)
        best_route = tsp
        for alt_method in ("combined", "largest_gap", "s_shape", "return"):
            alt = self._route_blocks(pts, s, e, alt_method)
            if alt.length < best_route.length - _EPS:
                best_route = alt
        return best_route


LAYOUTS: Dict[str, LayoutSpec] = {
    # Calibrated: wide-shallow single-block footprints
    # shorten s_shape full-aisle traverses; 1.2 m euro-pallet bays and 3.2 m
    # wide aisles are standard sizes. Every preset holds >= 2,000 slots and
    # keeps its distinguishing feature (blocks / narrow / I-flow / centre depot).
    "classic_1block_U": LayoutSpec(name="classic_1block_U", n_aisles=32, bays_per_side=32,
                                   n_blocks=1, bay_width=1.2, aisle_pitch=3.2,
                                   narrow=False, flow="U", depot="center"),
    "twoblock_U": LayoutSpec(name="twoblock_U", n_aisles=20, bays_per_side=50,
                             n_blocks=2, narrow=False, flow="U", depot="left"),
    "classic_1block_I": LayoutSpec(name="classic_1block_I", n_aisles=32, bays_per_side=32,
                                   n_blocks=1, bay_width=1.2, aisle_pitch=3.2,
                                   narrow=False, flow="I", depot="left"),
    "narrow_1block_U": LayoutSpec(name="narrow_1block_U", n_aisles=32, bays_per_side=32,
                                  n_blocks=1, bay_width=1.2, aisle_pitch=3.2,
                                  narrow=True, flow="U", depot="left"),
    "wide_3block_center": LayoutSpec(name="wide_3block_center", n_aisles=20, bays_per_side=50,
                                     n_blocks=3, narrow=False, flow="U", depot="center"),
}

_CACHE: Dict[str, Layout] = {}

# -- FloorLab custom layouts -------------------------------------------------
# A custom layout travels as ``"custom:" + canonical JSON`` of the LayoutSpec
# fields (SPEC_FLOORLAB.md section 2). Preset names keep working unchanged.

CUSTOM_PREFIX = "custom:"

CUSTOM_FIELDS = ("n_aisles", "bays_per_side", "n_blocks", "bay_width",
                 "aisle_pitch", "cross_aisle_width", "narrow", "flow",
                 "depot", "n_pack_stations", "n_docks")

V2_FIELDS = CUSTOM_FIELDS + ("bins_per_bay", "shelf_depth_m", "staging_lanes",
                             "station_place", "v2")
# Dragged positions (LAY2): carried in a layout string only when set.
POSITION_FIELDS = ("pack_at", "dock_at", "in_at")
V2_FIELDS = V2_FIELDS + POSITION_FIELDS

FLOOR_LAYOUTS: Dict[str, LayoutSpec] = {
    "floor_A": LayoutSpec(name="floor_A", n_aisles=10, bays_per_side=16,
                          n_blocks=1, bay_width=1.2, aisle_pitch=3.2,
                          cross_aisle_width=2.4, narrow=False, flow="U",
                          depot="left", n_pack_stations=1, n_docks=1,
                          bins_per_bay=12, shelf_depth_m=0.5, staging_lanes=1,
                          station_place="depot", v2=True),
    "floor_B": LayoutSpec(name="floor_B", n_aisles=12, bays_per_side=20,
                          n_blocks=2, bay_width=1.2, aisle_pitch=3.2,
                          cross_aisle_width=2.75, narrow=False, flow="U",
                          depot="center", n_pack_stations=2, n_docks=2,
                          bins_per_bay=20, shelf_depth_m=0.5, staging_lanes=1,
                          station_place="depot", v2=True),
    "floor_C": LayoutSpec(name="floor_C", n_aisles=8, bays_per_side=36,
                          n_blocks=1, bay_width=0.9, aisle_pitch=4.8,
                          cross_aisle_width=4.0, narrow=False, flow="U",
                          depot="center", n_pack_stations=2, n_docks=3,
                          bins_per_bay=1, shelf_depth_m=1.2, staging_lanes=2,
                          station_place="depot", v2=True),
    "floor_D": LayoutSpec(name="floor_D", n_aisles=8, bays_per_side=12,
                          n_blocks=1, bay_width=1.0, aisle_pitch=2.4,
                          cross_aisle_width=2.0, narrow=True, flow="U",
                          depot="left", n_pack_stations=1, n_docks=1,
                          bins_per_bay=30, shelf_depth_m=0.4, staging_lanes=1,
                          station_place="depot", v2=True),
}


def custom_layout_name(fields: Dict) -> str:
    """Encode LayoutSpec fields as a ``"custom:"`` layout string."""
    import json as _json

    canon = {k: fields[k] for k in CUSTOM_FIELDS if k in fields}
    return CUSTOM_PREFIX + _json.dumps(canon, sort_keys=True,
                                       separators=(",", ":"))


def custom_layout_name_v2(fields: Dict) -> str:
    """Encode v2 LayoutSpec fields as a ``"custom:"`` layout string."""
    import json as _json

    canon = {k: fields[k] for k in V2_FIELDS if k in fields}
    for k in POSITION_FIELDS:
        if k in canon and canon[k] is None:
            del canon[k]
    canon["v2"] = True
    return CUSTOM_PREFIX + _json.dumps(canon, sort_keys=True,
                                       separators=(",", ":"))


def parse_custom_layout(name: str) -> LayoutSpec:
    """Parse a ``"custom:"`` layout string into a LayoutSpec."""
    import json as _json

    if not name.startswith(CUSTOM_PREFIX):
        raise ValueError(f"not a custom layout: {name!r}")
    try:
        fields = _json.loads(name[len(CUSTOM_PREFIX):])
    except ValueError:
        raise ValueError(f"bad custom layout JSON: {name!r}")
    if not isinstance(fields, dict):
        raise ValueError(f"bad custom layout JSON: {name!r}")
    unknown = sorted(k for k in fields if k not in V2_FIELDS)
    if unknown:
        raise ValueError(f"unknown layout fields: {unknown}")
    if isinstance(fields.get("dock_at"), list):
        fields["dock_at"] = tuple(fields["dock_at"])
    spec = LayoutSpec(name="custom", **fields)
    _check_custom_bounds(spec)
    if bool(getattr(spec, "v2", False)):
        _check_v2_bounds(spec)
    return spec


def _check_custom_bounds(spec: LayoutSpec) -> None:
    """FloorLab bounds (SPEC_FLOORLAB.md section 2); presets are exempt."""
    if not 4 <= spec.n_aisles <= 40:
        raise ValueError(f"n_aisles must be within 4..40 (got {spec.n_aisles})")
    if not 8 <= spec.bays_per_side <= 60:
        raise ValueError(
            f"bays_per_side must be within 8..60 (got {spec.bays_per_side})")
    if not 1 <= spec.n_blocks <= 3:
        raise ValueError(f"n_blocks must be within 1..3 (got {spec.n_blocks})")
    if spec.depot not in ("left", "center", "right"):
        raise ValueError(f"depot must be left|center|right (got {spec.depot!r})")
    if spec.flow not in ("U", "I"):
        raise ValueError(f"flow must be U|I (got {spec.flow!r})")
    if not 1 <= spec.n_pack_stations <= 8:
        raise ValueError("n_pack_stations must be within 1..8 "
                         f"(got {spec.n_pack_stations})")
    if not 1 <= spec.n_docks <= 6:
        raise ValueError(f"n_docks must be within 1..6 (got {spec.n_docks})")


def _check_v2_bounds(spec: LayoutSpec) -> None:
    """Section 1.2 bounds for v2 layouts (custom strings with v2:true)."""
    if not 0.8 <= float(spec.bay_width) <= 3.0:
        raise ValueError(f"bay_width must be within 0.8..3.0 (got {spec.bay_width})")
    if not 2.0 <= float(spec.aisle_pitch) <= 6.0:
        raise ValueError(f"aisle_pitch must be within 2.0..6.0 (got {spec.aisle_pitch})")
    if not 1.5 <= float(spec.cross_aisle_width) <= 5.0:
        raise ValueError(f"cross_aisle_width must be within 1.5..5.0 (got {spec.cross_aisle_width})")
    if not isinstance(spec.narrow, bool):
        raise ValueError("narrow must be true or false")
    if spec.flow not in ("U", "I"):
        raise ValueError(f"flow must be U|I (got {spec.flow!r})")
    if spec.depot not in ("left", "center", "right"):
        raise ValueError(f"depot must be left|center|right (got {spec.depot!r})")
    if not 1 <= int(spec.bins_per_bay) <= 60:
        raise ValueError(f"bins_per_bay must be within 1..60 (got {spec.bins_per_bay})")
    if not 0 <= float(spec.shelf_depth_m) <= 3:
        raise ValueError(f"shelf_depth_m must be within 0..3 (got {spec.shelf_depth_m})")
    if not 1 <= int(spec.staging_lanes) <= 6:
        raise ValueError(f"staging_lanes must be within 1..6 (got {spec.staging_lanes})")
    if str(spec.station_place) not in ("depot", "spread"):
        raise ValueError(f"station_place must be depot|spread (got {spec.station_place!r})")
    for key in ("pack_at", "in_at"):
        _check_share(key, getattr(spec, key, None))
    dock_at = getattr(spec, "dock_at", None)
    if dock_at is not None:
        if not isinstance(dock_at, (list, tuple)) or len(dock_at) != spec.n_docks:
            have = len(dock_at) if isinstance(dock_at, (list, tuple)) else 0
            raise ValueError("dock_at must have one position per dock "
                             f"({spec.n_docks} docks, {have} positions)")
        for v in dock_at:
            _check_share("dock_at", v)


def _check_share(key: str, v) -> None:
    """A dragged position is a number from 0 to 1 (not a bool); None is automatic."""
    if v is None:
        return
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= float(v) <= 1:
        raise ValueError(f"{key} must be a number within 0..1 (got {v!r})")


def build_layout(name_or_spec: str | LayoutSpec) -> Layout:
    """Return the cached Layout for a preset name or a LayoutSpec."""
    if isinstance(name_or_spec, LayoutSpec):
        key = repr(name_or_spec)
        if key not in _CACHE:
            _CACHE[key] = Layout(name_or_spec)
        return _CACHE[key]
    if isinstance(name_or_spec, str) and name_or_spec.startswith(CUSTOM_PREFIX):
        if name_or_spec not in _CACHE:
            _CACHE[name_or_spec] = Layout(parse_custom_layout(name_or_spec))
        return _CACHE[name_or_spec]
    if name_or_spec in FLOOR_LAYOUTS:
        if name_or_spec not in _CACHE:
            _CACHE[name_or_spec] = Layout(FLOOR_LAYOUTS[name_or_spec])
        return _CACHE[name_or_spec]
    if name_or_spec not in LAYOUTS:
        raise KeyError(f"unknown layout {name_or_spec!r}")
    if name_or_spec not in _CACHE:
        _CACHE[name_or_spec] = Layout(LAYOUTS[name_or_spec])
    return _CACHE[name_or_spec]
