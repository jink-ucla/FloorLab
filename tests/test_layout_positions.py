"""LAY2: dragged positions (pack_at, dock_at, in_at) in the layout, the config and the engine.

A floor without these fields must be exactly what it was; with them, PACK, the docks and the
unloading door land where they were asked (no model call, no key).
"""
import copy
import hashlib
import json

import pytest

from opsr.dc.layout import (CUSTOM_PREFIX, FLOOR_LAYOUTS, LayoutSpec, build_layout,
                            custom_layout_name_v2, parse_custom_layout)
from opsr.lab import floor_config as FC

POS = ("pack_at", "dock_at", "in_at")


def _cfg(pid="A", **layout):
    cfg = FC.preset_config(pid)
    cfg["layout"].update(layout)
    return cfg


def _canon_hash(cfg):
    return hashlib.sha256(json.dumps(FC.validate_floor_config(cfg), sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def test_position_keys_are_exported():
    assert FC.POSITION_KEYS == ("pack_at", "dock_at", "in_at")
    for k in FC.POSITION_KEYS:
        assert k in FC.floor_bounds()["layout"]


# ------------------------------------------------ missing fields = today, bit for bit

@pytest.mark.parametrize("name", sorted(FLOOR_LAYOUTS))
def test_missing_fields_give_the_old_geometry_for_every_floor_layout(name):
    spec = FLOOR_LAYOUTS[name]
    assert spec.pack_at is None and spec.dock_at is None and spec.in_at is None
    lay = build_layout(name)
    n, pitch = spec.n_aisles, spec.aisle_pitch
    cy0 = lay.cross_y[0]
    ax = [(i + 0.5) * pitch for i in range(n)]
    width = n * pitch
    if spec.depot == "center":
        want_depot, want_drop = (ax[n // 2], cy0), (min(width - 0.5, ax[n // 2] + 1.0), cy0)
    elif spec.depot == "right":
        want_depot, want_drop = (ax[-1], cy0), (max(0.5, ax[-1] - 1.0), cy0)
    else:
        want_depot, want_drop = (ax[0], cy0), (min(ax[0] + 1.0, width - 0.5), cy0)
    assert lay.depot == want_depot and lay.pack_drop == want_drop
    assert lay.docks == [(f"D{k + 1}", width * (k + 1) / (spec.n_docks + 1), 0.25)
                         for k in range(spec.n_docks)]
    assert lay.receiving == (0.5, cy0)
    assert lay.reserve == (width - 0.5, cy0)
    # the floor config of the same floor gives the preset name, with no position key anywhere
    pid = name[-1]
    cfg = FC.preset_config(pid)
    assert FC.floor_to_spec(cfg)["layout"] == name
    assert not any(k in FC.validate_floor_config(cfg)["layout"] for k in POS)


def test_the_default_config_hash_is_the_plain_canonical_hash():
    for pid in FC.PRESET_IDS:
        cfg = FC.preset_config(pid)
        assert FC.floor_hash(cfg) == _canon_hash(cfg)
        norm = FC.validate_floor_config(cfg)
        assert not any(k in norm["layout"] for k in POS), "normalizing never adds the position keys"
        slim = copy.deepcopy(norm)
        for k in ("title", "preset", "money", "day"):
            slim.pop(k, None)
        for node in slim["rules"].values():
            if isinstance(node, dict):
                node.pop("from", None)
                node.pop("confirmed", None)
        assert FC.model_hash(cfg) == hashlib.sha256(
            json.dumps(slim, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def test_a_custom_floor_without_positions_keeps_its_layout_string():
    cfg = _cfg(n_aisles=14)
    name = FC.floor_to_spec(cfg)["layout"]
    assert name.startswith(CUSTOM_PREFIX)
    body = json.loads(name[len(CUSTOM_PREFIX):])
    assert not any(k in body for k in POS)
    assert custom_layout_name_v2({**cfg["layout"], "pack_at": None, "dock_at": None, "in_at": None}) == name


def test_geometry_without_positions_has_no_door_wall_in_the_anim_payload():
    from opsr.dc.anim import _layout_geometry
    geom = _layout_geometry("floor_A")
    assert "door_wall" not in geom
    g = FC.floor_geometry(FC.preset_config("A"), with_items=False)
    assert g["door_wall"] == "front" and g["pack"] == g["depot"]


# ------------------------------------------------------------- PACK snapping

@pytest.mark.parametrize("n", [4, 10, 11, 40])
def test_pack_at_the_first_middle_and_last_aisle_equals_depot_left_center_right(n):
    base = dict(FLOOR_LAYOUTS["floor_A"].__dict__)
    base.update(n_aisles=n, station_place="depot", n_pack_stations=3)
    for depot, idx in (("left", 0), ("center", n // 2), ("right", n - 1)):
        old = build_layout(LayoutSpec(**{**base, "depot": depot}))
        new = build_layout(LayoutSpec(**{**base, "depot": depot, "pack_at": (idx + 0.5) / n}))
        assert new.depot == old.depot
        assert new.pack_drop == old.pack_drop
        assert new.stations == old.stations
        # the depot name is ignored when pack_at is set
        other = {"left": "right", "center": "left", "right": "left"}[depot]
        again = build_layout(LayoutSpec(**{**base, "depot": other, "pack_at": (idx + 0.5) / n}))
        assert again.depot == old.depot and again.pack_drop == old.pack_drop
        assert again.stations == old.stations


def test_pack_at_snaps_to_an_aisle_mouth_and_stays_on_the_floor():
    spec = FLOOR_LAYOUTS["floor_A"]
    for share in (0.0, 0.049, 0.05, 0.55, 0.999, 1.0):
        lay = build_layout(LayoutSpec(**{**spec.__dict__, "pack_at": share}))
        i = min(9, max(0, int(share * 10)))
        assert lay.depot == (lay.aisle_x[i], lay.cross_y[0])
        assert 0.5 <= lay.pack_drop[0] <= lay.width - 0.5
        assert lay.pack_drop[1] == lay.cross_y[0]
    far = build_layout(LayoutSpec(**{**spec.__dict__, "pack_at": 1.0}))
    assert far.pack_drop[0] < far.depot[0], "benches line up toward the middle from the right end"


# ------------------------------------------------------- docks and unloading door

def test_dock_at_and_in_at_land_where_asked_in_metres():
    spec = FLOOR_LAYOUTS["floor_C"]  # 8 aisles x 4.8 m = 38.4 m wide, 3 docks, 2 lanes each
    lay = build_layout(LayoutSpec(**{**spec.__dict__, "dock_at": (0.1, 0.5, 0.9), "in_at": 0.25}))
    assert lay.width == pytest.approx(38.4)
    assert [d[1] for d in lay.docks] == pytest.approx([3.84, 19.2, 34.56])
    assert all(d[2] == 0.25 for d in lay.docks)
    assert lay.receiving == pytest.approx((9.6, lay.cross_y[0]))
    assert lay.reserve == lay.receiving
    # staging lanes follow their dock
    lanes = lay.staging
    assert [round(x, 2) for d, x, y in lanes if d == 0] == [round(3.84 - 0.6, 2), round(3.84 + 0.6, 2)]
    back = build_layout(LayoutSpec(**{**spec.__dict__, "flow": "I", "in_at": 0.7}))
    assert back.receiving == pytest.approx((0.7 * 38.4, back.cross_y[-1]))
    assert back.reserve == back.receiving and back.door == back.receiving
    edge = build_layout(LayoutSpec(**{**spec.__dict__, "in_at": 0.0}))
    assert edge.receiving[0] == 0.5
    edge = build_layout(LayoutSpec(**{**spec.__dict__, "in_at": 1.0}))
    assert edge.receiving[0] == pytest.approx(38.4 - 0.5)


def test_in_at_moves_reserve_so_a_refill_trip_is_a_different_distance():
    spec = FLOOR_LAYOUTS["floor_A"]
    auto = build_layout(spec)
    moved = build_layout(LayoutSpec(**{**spec.__dict__, "in_at": 0.05}))
    slot = auto.slots[-1]
    far = (slot.x, slot.y)
    assert auto.reserve != moved.reserve
    assert auto.distance(auto.reserve, far) != moved.distance(moved.reserve, far)
    assert moved.distance(moved.reserve, far) > auto.distance(auto.reserve, far)


# -------------------------------------------------------------- the validator

BAD = [
    ({"pack_at": 1.5}, "layout.pack_at: must be a number within 0..1 (got 1.5)"),
    ({"pack_at": -0.1}, "layout.pack_at: must be a number within 0..1"),
    ({"pack_at": True}, "layout.pack_at: must be a number within 0..1 (got True)"),
    ({"pack_at": "0.5"}, "layout.pack_at: must be a number within 0..1"),
    ({"in_at": 2}, "layout.in_at: must be a number within 0..1 (got 2)"),
    ({"in_at": False}, "layout.in_at: must be a number within 0..1 (got False)"),
    ({"dock_at": [0.5, 0.6]}, "layout.dock_at: needs one position per dock (1 dock, 2 positions)"),
    ({"dock_at": "x"}, "layout.dock_at: must be a list of numbers within 0..1"),
    ({"n_docks": 3, "dock_at": [0.2, 0.8]}, "layout.dock_at: needs one position per dock (3 docks, 2 positions)"),
    ({"n_docks": 2, "dock_at": [0.2, 1.2]}, "layout.dock_at: each position must be a number within 0..1 (got 1.2)"),
    ({"n_docks": 2, "dock_at": [True, 0.5]}, "layout.dock_at: each position must be a number within 0..1 (got True)"),
]


@pytest.mark.parametrize("layout,sentence", BAD)
def test_the_validator_rejects_bad_positions_with_plain_sentences(layout, sentence):
    with pytest.raises(ValueError) as e:
        FC.validate_floor_config(_cfg(**layout))
    assert sentence in str(e.value)


def test_the_validator_accepts_good_positions_and_never_adds_them():
    cfg = _cfg(n_docks=3, dock_at=[0.2, 0.5, 0.8], pack_at=0.55, in_at=0.7)
    norm = FC.validate_floor_config(cfg)
    assert norm["layout"]["dock_at"] == [0.2, 0.5, 0.8]
    assert norm["layout"]["pack_at"] == 0.55 and norm["layout"]["in_at"] == 0.7
    assert FC.floor_hash(cfg) != FC.floor_hash(_cfg(n_docks=3))
    assert FC.model_hash(cfg) != FC.model_hash(_cfg(n_docks=3))
    only = FC.validate_floor_config(_cfg(in_at=0))
    assert "pack_at" not in only["layout"] and "dock_at" not in only["layout"]
    with pytest.raises(ValueError, match="unknown keys"):
        FC.validate_floor_config(_cfg(dock_x=[0.5]))


# ------------------------------------------------- spec, name and round trip

def test_floor_to_spec_gives_a_custom_name_when_a_position_is_set_and_it_round_trips():
    for extra in ({"pack_at": 0.55}, {"dock_at": [0.3]}, {"in_at": 0.9}):
        cfg = _cfg(**extra)
        name = FC.floor_to_spec(cfg)["layout"]
        assert name.startswith(CUSTOM_PREFIX), "a preset floor with a dragged part is a custom floor"
        spec = parse_custom_layout(name)
        key = next(iter(extra))
        want = tuple(extra[key]) if key == "dock_at" else extra[key]
        assert getattr(spec, key) == want
        assert custom_layout_name_v2(json.loads(name[len(CUSTOM_PREFIX):])) == name
    full = _cfg("C", pack_at=0.1, dock_at=[0.2, 0.4, 0.9], in_at=0.6, flow="I")
    name = FC.floor_to_spec(full)["layout"]
    spec = parse_custom_layout(name)
    assert spec.dock_at == (0.2, 0.4, 0.9) and isinstance(spec.dock_at, tuple)
    lay = build_layout(name)
    assert lay.receiving == pytest.approx((0.6 * lay.width, lay.cross_y[-1]))
    assert lay.docks[2][1] == pytest.approx(0.9 * lay.width)


def test_a_bad_custom_string_is_refused_by_the_parser():
    base = json.loads(FC.floor_to_spec(_cfg(pack_at=0.5))["layout"][len(CUSTOM_PREFIX):])
    for patch in ({"pack_at": 3}, {"in_at": True}, {"dock_at": [0.1, 0.2]}, {"dock_at": [2]}):
        bad = CUSTOM_PREFIX + json.dumps({**base, **patch})
        with pytest.raises(ValueError):
            parse_custom_layout(bad)


# ----------------------------------------------------- geometry for the drawing

def test_floor_geometry_returns_the_pack_point_docks_door_and_wall():
    cfg = _cfg(n_docks=2, dock_at=[0.25, 0.75], pack_at=0.95, in_at=0.3, flow="I")
    g = FC.floor_geometry(cfg, with_items=False)
    w = g["width"]
    assert g["pack"] == [pytest.approx(g["aisle_x"][-1]), pytest.approx(g["cross_y"][0])]
    assert [d[1] for d in g["docks"]] == [pytest.approx(0.25 * w, abs=0.01), pytest.approx(0.75 * w, abs=0.01)]
    assert g["door"] == [pytest.approx(0.3 * w, abs=0.01), pytest.approx(g["cross_y"][-1], abs=0.01)]
    assert g["door_wall"] == "back"
    assert g["reserve"] == g["door"]
    front = FC.floor_geometry(_cfg(in_at=0.4), with_items=False)
    assert front["door_wall"] == "front"
    # the static layout geometry carries no wall; the job's payload pass adds door_wall
    from opsr.dc.anim import _layout_geometry
    assert "door_wall" not in _layout_geometry(FC.floor_to_spec(cfg)["layout"])


# -------------------------------------------------------- a run with PACK moved

def test_moving_pack_changes_the_walked_distance_in_a_short_run():
    base = FC.preset_config("A")
    far = copy.deepcopy(base)
    far["layout"]["pack_at"] = 0.95
    a = FC.simulate_floor(base)
    b = FC.simulate_floor(far)
    assert a["metrics"]["mean_tour_m"] != b["metrics"]["mean_tour_m"]
    # the stages draw what the layout says
    assert b["layout"]["depot"][0] > a["layout"]["depot"][0]
    assert b["layout"]["docks"] == a["layout"]["docks"], "docks do not move unless dragged"
    assert b["floor_hash"] != a["floor_hash"]
    moved = copy.deepcopy(base)
    moved["layout"]["dock_at"] = [0.2]
    moved["layout"]["in_at"] = 0.6
    moved["layout"]["flow"] = "I"
    c = FC.simulate_floor(moved)
    assert c["layout"]["docks"][0][1] == pytest.approx(0.2 * c["layout"]["width"], abs=0.01)
    assert c["layout"]["door_wall"] == "back"
    assert c["layout"]["receiving"][0] == pytest.approx(0.6 * c["layout"]["width"], abs=0.01)
