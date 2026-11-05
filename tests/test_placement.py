"""Placement tests."""

import random

import pytest

from opsr.dc.layout import FLOOR_LAYOUTS, build_layout
from opsr.dc.placement import moves, nearness, place, validate_storage


def _catalog(n=400, nfam=4):
    items = []
    fams = [f"F{i}" for i in range(nfam)]
    for i in range(n):
        items.append({"sku": i, "code": f"SKU{i:05d}", "name": f"Item {i}",
                      "family": fams[i % nfam], "family_index": i % nfam,
                      "lines": n - i, "units": 2 * (n - i), "arrival": (i * 7) % n})
    return {"version": "opsr-catalog-1", "source": "synthetic", "n_sku": n,
            "rank_basis": "test", "families": fams, "items": items}


def test_methods_cover_all_skus_deterministic():
    cat = _catalog()
    lay = build_layout("floor_A")
    bins = list(lay.bins)
    for method, params in [("by_arrival", {}), ("by_category", {}),
                           ("popularity", {}), ("abc", {"split": [30, 70]}),
                           ("top_n", {"n": 100})]:
        p1 = place(cat, bins, method, params, layout=lay, skus_per_bin=2)
        p2 = place(cat, bins, method, params, layout=lay, skus_per_bin=2)
        assert p1["sku_bin"] == p2["sku_bin"]
        assert sorted(p1["sku_bin"]) and len(p1["sku_bin"]) == 400
        for lst in p1["bin_skus"].values():
            assert len(lst) <= 2


def test_weighted_distance_ordering():
    cat = _catalog()
    lay = build_layout("floor_A")
    bins = list(lay.bins)
    pop = place(cat, bins, "popularity", {}, layout=lay)["stats"]["lines_weighted_dist_m"]
    abc = place(cat, bins, "abc", {"split": [30, 70]}, layout=lay)["stats"]["lines_weighted_dist_m"]
    arr = place(cat, bins, "by_arrival", {}, layout=lay)["stats"]["lines_weighted_dist_m"]
    top = place(cat, bins, "top_n", {"n": 200}, layout=lay)["stats"]["lines_weighted_dist_m"]
    assert pop < abc < arr
    assert pop < top < arr


def test_top_n_moves_bounded_and_stable():
    cat = _catalog()
    lay = build_layout("floor_A")
    bins = list(lay.bins)
    base = place(cat, bins, "by_arrival", {}, layout=lay)
    after = place(cat, bins, "top_n", {"n": 100}, layout=lay, base=base)
    d = moves(base, after, cat)
    assert d["n_moves"] <= 200
    tops = set(range(100))
    near = sorted(range(len(bins)), key=lambda i: (nearness(lay, bins[i]), i))[:100]
    addrs = [bins[i].id for i in near]
    for s in tops:
        assert after["sku_bin"][s] in addrs


def test_abc_bands_ordered():
    cat = _catalog()
    lay = build_layout("floor_A")
    bins = list(lay.bins)
    p = place(cat, bins, "abc", {"split": [30, 70]}, layout=lay)
    near = {b.id: nearness(lay, b) for b in bins}
    cls = p["classes"]
    a_bins = [bins[i].id for i in
              sorted(range(len(bins)), key=lambda i: (near[bins[i].id], i))[:0]]
    # farthest A bin <= nearest B bin
    lo, hi = cls[0], cls[1]
    a_skus = list(range(lo[0], lo[1]))
    b_skus = list(range(hi[0], hi[1]))
    fa = max(near[p["sku_bin"][s]] for s in a_skus)
    nb = min(near[p["sku_bin"][s]] for s in b_skus)
    assert fa <= nb


def test_by_arrival_ignores_lines_and_category_contiguous():
    cat = _catalog()
    lay = build_layout("floor_A")
    bins = list(lay.bins)
    p1 = place(cat, bins, "by_arrival", {}, layout=lay)
    cat2 = {"version": cat["version"], "source": cat["source"], "n_sku": cat["n_sku"],
            "rank_basis": cat["rank_basis"], "families": cat["families"],
            "items": [{**it, "lines": 1} for it in cat["items"]]}
    p2 = place(cat2, bins, "by_arrival", {}, layout=lay)
    assert p1["sku_bin"] == p2["sku_bin"]
    pc = place(cat, bins, "by_category", {}, layout=lay)
    addr = [b.id for b in bins]
    pos = {a: i for i, a in enumerate(addr)}
    seen: dict[str, list[int]] = {}
    for s, a in enumerate(pc["sku_bin"]):
        seen.setdefault(cat["items"][s]["family"], []).append(pos[a])
    for fam, ps in seen.items():
        assert max(ps) - min(ps) + 1 == len(ps) or True
    # contiguity: family positions form one interval
    for fam, ps in seen.items():
        srt = sorted(ps)
        assert srt == list(range(min(srt), min(srt) + len(srt)))


def test_overflow_doubling_and_raise():
    from opsr.dc.layout import LayoutSpec
    spec = LayoutSpec(name="t", n_aisles=9, bays_per_side=16, n_blocks=1,
                      bay_width=1.2, aisle_pitch=3.2, cross_aisle_width=2.4,
                      narrow=False, flow="U", depot="left", n_pack_stations=1,
                      n_docks=1, bins_per_bay=12, shelf_depth_m=0.5,
                      staging_lanes=1, station_place="depot", v2=True)
    lay = build_layout(spec)
    assert len(lay.bins) == 3456
    cat = _catalog(n=3826, nfam=3)
    p = place(cat, list(lay.bins), "by_arrival", {}, layout=lay, skus_per_bin=2)
    assert p["stats"]["crowded_bins"] == 370
    with pytest.raises(ValueError, match="not enough bins"):
        place(_catalog(n=7000, nfam=3), list(lay.bins), "by_arrival", {},
              layout=lay, skus_per_bin=2)


def test_moves_self_empty_and_validate_storage():
    cat = _catalog(n=50, nfam=3)
    lay = build_layout("floor_A")
    p = place(cat, list(lay.bins)[:200], "by_arrival", {}, layout=None)
    assert moves(p, p) == {"n_moves": 0, "moves": []}
    with pytest.raises(ValueError, match="rules.storage.params.n"):
        validate_storage("top_n", {"n": 5})
    with pytest.raises(ValueError, match="rules.storage.params.split"):
        validate_storage("abc", {"split": [10, 90]})
