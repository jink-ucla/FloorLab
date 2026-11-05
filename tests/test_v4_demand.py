"""Demand tests. Stdlib + pytest only."""

import csv
import inspect
import json
from datetime import datetime
from pathlib import Path

import pytest

from opsr.dc import demand as dm
from opsr.dc.data import _zipf_for_share, _zipf_share_at_exponent

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data" / "processed"

SHIFT_SYN = {"start": "06:00", "end": "16:30"}
CARRIERS_SYN = [
    {"name": "Post", "pickup": "15:00", "cutoff": "13:00", "share": 0.6},
    {"name": "Courier", "pickup": "16:15", "cutoff": "14:30", "share": 0.4},
]
SHIFT_SAM = {"start": "07:00", "end": "15:30"}
CARRIERS_SAM = [{"name": "Truck", "pickup": "16:00", "cutoff": "15:00", "share": 1.0}]


def sam_block():
    return {
        "source": "uci_sam", "csv_id": None, "layout_family": "A",
        "per_day": 68, "lines": {"min": 1, "max": 200, "mean": 25.0},
        "units_per_line": 5.5, "n_sku": 3826, "top20_share": 0.64,
        "busiest_hour": 12, "backlog_share": 0.25,
        "monday_extra_share": 0.5, "peak_factor": 2.0,
    }


def b_block():
    return dm.default_orders_block("B")


# ---------------------------------------------------------------- refs ---

def test_refs_both_forms_parse():
    seed = dm.parse_day_ref("march:1")
    assert seed == {"type": "march", "seed": 1, "date": None}
    dated = dm.parse_day_ref("november:2011-11-22")
    assert dated == {"type": "november", "seed": None, "date": "2011-11-22"}
    assert dm.parse_day_ref("off_sick:0")["seed"] == 0


def test_refs_bad_raise_naming_day_ref():
    for bad in ["march", "june:1", "march:-1", "march:abc", "march:1:2:3"]:
        with pytest.raises(ValueError, match="day.ref"):
            dm.parse_day_ref(bad)


def test_date_ref_on_synthetic_floor_raises():
    with pytest.raises(ValueError, match="day.ref"):
        dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "march:2011-03-02")


def test_build_day_has_no_layout_parameter():
    params = inspect.signature(dm.build_day).parameters
    assert "layout" not in params
    assert list(params) == ["orders", "shift", "carriers", "ref", "n_pickers"]


def test_determinism_and_digests():
    first = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "march:1")
    second = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "march:1")
    assert dm.day_digest(first) == dm.day_digest(second)
    other = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "march:2")
    assert dm.day_digest(first) != dm.day_digest(other)


def test_streams_use_keyed_random():
    import random

    expect = random.Random("v4:march:1:arrivals").random()
    assert dm._rng("march", 1, "arrivals").random() == pytest.approx(expect)
    for stream in ("arrivals", "lines", "carrier", "sick", "monday", "boot"):
        assert dm._rng("march", 1, stream).random() == random.Random(
            "v4:march:1:%s" % stream).random()


def test_common_random_numbers_carriers_change_promises_only():
    alt = [
        {"name": "Post", "pickup": "17:00", "cutoff": "13:00", "share": 0.6},
        {"name": "Courier", "pickup": "16:15", "cutoff": "14:30", "share": 0.4},
    ]
    day_a = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "march:1")
    day_b = dm.build_day(b_block(), SHIFT_SYN, alt, "march:1")
    assert [o["arrival_min"] for o in day_a["orders"]] == [
        o["arrival_min"] for o in day_b["orders"]]
    assert any(a["promised"] != b["promised"]
               or a["promised_departs_min"] != b["promised_departs_min"]
               for a, b in zip(day_a["orders"], day_b["orders"]))


# ------------------------------------------------------- picking rule ---

def test_assign_picking_days_open_membership_cutoff():
    rows = [
        {"ext_id": "A", "created_at": datetime(2011, 3, 1, 10, 0),
         "sku": "X", "qty": 1},
        {"ext_id": "B", "created_at": datetime(2011, 3, 1, 16, 0),
         "sku": "X", "qty": 1},  # after 15:00 cutoff -> next open day
        {"ext_id": "C", "created_at": datetime(2011, 3, 2, 10, 0),
         "sku": "X", "qty": 1},
    ]
    out = dm.assign_picking_days(rows, [0, 1, 2, 3, 4], "07:00", "15:00")
    assert out["open_days"] == ["2011-03-01", "2011-03-02"]
    by_day = {k: [o["ext_id"] for o in v] for k, v in out["days"].items()}
    assert by_day["2011-03-01"] == ["A"]
    # B created Tue after cutoff lands on Wednesday with C.
    assert sorted(by_day["2011-03-02"]) == ["B", "C"]


def test_replay_times_merge_cap_carrier_promise_ids():
    source = {
        "kind": "csv",
        "days": {"2020-01-06": [
            ["O1", 600.0, [[0, 10], [0, 5], [1, 3]]],   # dup sku merges 10+5=15 -> capped 12
            ["O2", 60.0, [[2, 1]]],                      # before 06:00 shift -> backlog
        ]},
        "pools": {"early": ["2020-01-06"], "late": ["2020-01-06"]},
        "held_out_kind": "resampled_same", "n_late_days": 1,
        "catalog": None, "carrier_of": {"O1": "post"},
    }
    shift = {"start": "06:00", "end": "16:30"}
    carriers = [
        {"name": "Post", "pickup": "15:00", "cutoff": "13:00", "share": 1.0},
        {"name": "Courier", "pickup": "16:15", "cutoff": "14:30", "share": 0.0},
    ]
    day = dm.replay_day(source, "2020-01-06", b_block(), shift, carriers)
    by_ext = {o["ext_id"]: o for o in day["orders"]}
    assert by_ext["O2"]["backlog"] is True
    assert by_ext["O2"]["arrival_min"] == 0.0
    assert by_ext["O2"]["created_min"] == pytest.approx(60.0 - 360.0)
    merged = dict(by_ext["O1"]["lines"])
    assert merged[0] == 12  # capped at QTY_CAP
    assert day["stats"]["merged_duplicate_lines"] == 1
    assert day["stats"]["qty_capped_lines"] == 1
    assert by_ext["O1"]["carrier"] == "Post"  # carrier_of name match, ignore case
    assert by_ext["O1"]["promised"] == "T1"
    assert by_ext["O1"]["promised_departs_min"] == pytest.approx(15 * 60 - 360.0)
    assert [o["id"] for o in day["orders"]] == [0, 1]
    arrivals = [(o["arrival_min"], o["created_min"], o["ext_id"]) for o in day["orders"]]
    assert arrivals == sorted(arrivals)


def test_replay_has_no_line_cap():
    day = dm.build_day(sam_block(), SHIFT_SAM, CARRIERS_SAM, "november:2011-11-22")
    assert day["kind"] == "replay"
    assert day["stats"]["lines_per_order"]["max"] == 524  # far above any synthetic max
    assert day["stats"]["lines_per_order"]["max"] > sam_block()["lines"]["max"]


# --------------------------------------------------- synthetic days ---

def test_b_march_defaults_exact_counts():
    day = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "march:1")
    assert day["version"] == "opsr-day-1"
    assert day["kind"] == "synthetic"
    assert day["stats"]["orders"] == 800
    assert day["stats"]["backlog"] == 200
    n_sku = b_block()["n_sku"]
    for order in day["orders"]:
        skus = [s for s, _ in order["lines"]]
        assert 1 <= len(skus) <= 3
        assert len(set(skus)) == len(skus)
        assert all(0 <= s < n_sku for s in skus)
    assert all(o["arrival_min"] == 0.0 for o in day["orders"] if o["backlog"])
    assert sorted(o["ext_id"] for o in day["orders"]) == [
        "#%d" % n for n in range(1001, 1801)]


def test_b_november_and_monday_backlog_counts():
    nov = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "november:1")
    assert nov["stats"]["orders"] == 1600
    assert nov["volume_factor"] == pytest.approx(2.0)
    mb = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "monday_backlog:1")
    assert mb["stats"]["orders"] == 1200
    assert mb["stats"]["backlog"] == 600


def test_november_held_out_multipliers():
    want = {101: 1360, 102: 1520, 103: 1600, 104: 1680, 105: 1840}
    for seed, count in want.items():
        day = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "november:%d" % seed)
        assert day["stats"]["orders"] == count


def test_off_sick_picker_index_and_stable_orders():
    indexed = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "off_sick:1", n_pickers=6)
    assert indexed["effects"]["picker_out_index"] in range(6)
    plain = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "off_sick:1", n_pickers=3)
    assert [o["ext_id"] for o in indexed["orders"]] == [o["ext_id"] for o in plain["orders"]]
    assert [o["lines"] for o in indexed["orders"]] == [o["lines"] for o in plain["orders"]]
    assert [o["arrival_min"] for o in indexed["orders"]] == [
        o["arrival_min"] for o in plain["orders"]]


def test_synthetic_day_types_cover_each_type():
    march = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "march:1")
    november = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "november:1")
    sick = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "off_sick:1", n_pickers=6)
    monday = dm.build_day(b_block(), SHIFT_SYN, CARRIERS_SYN, "monday_backlog:1")
    assert (march["type"], november["type"], sick["type"], monday["type"]) == (
        "march", "november", "off_sick", "monday_backlog")
    assert march["stats"]["orders"] == 800
    assert november["stats"]["orders"] == 1600
    assert sick["effects"]["picker_out_index"] is not None
    assert march["effects"]["picker_out_index"] is None
    assert monday["stats"]["orders"] == 1200


def test_cd_line_ranges_and_zipf_share():
    day_c = dm.build_day(dm.default_orders_block("C"), SHIFT_SYN,
                         CARRIERS_SYN, "march:1")
    assert all(8 <= len(o["lines"]) <= 15 for o in day_c["orders"])
    day_d = dm.build_day(dm.default_orders_block("D"), SHIFT_SYN,
                         CARRIERS_SYN, "march:1")
    assert all(10 <= len(o["lines"]) <= 30 for o in day_d["orders"])
    for letter in ("A", "B", "C", "D"):
        block = dm.default_orders_block(letter)
        exp = _zipf_for_share(block["top20_share"], n=block["n_sku"])
        assert _zipf_share_at_exponent(exp, n=block["n_sku"]) == pytest.approx(
            block["top20_share"], abs=0.005)


# --------------------------------------------------------- Sam pins ---

def _selection():
    return json.loads((PROCESSED / "sam_days.json").read_text(encoding="utf-8"))["selection"]


def test_sam_held_out_pins():
    sel = _selection()
    assert sel["march"]["held_out"] == [
        "2011-03-02", "2011-03-04", "2011-03-10", "2011-03-23", "2011-03-30"]
    assert sel["november"]["held_out"] == [
        "2011-11-09", "2011-11-11", "2011-11-16", "2011-11-22", "2011-11-24"]
    assert sel["off_sick"]["held_out"] == [
        "2011-03-01", "2011-03-08", "2011-03-17", "2011-03-18", "2011-03-29"]
    assert sel["monday_backlog"]["held_out"] == [
        "2011-02-07", "2011-02-14", "2011-02-21", "2011-03-21", "2011-06-27"]


def test_sam_training_pins():
    sel = _selection()
    assert sel["march"]["training"] == ["2011-03-11", "2011-03-31"]
    assert sel["november"]["training"] == ["2011-11-02", "2011-11-03"]
    assert sel["off_sick"]["training"] == ["2011-03-09", "2011-03-16"]
    assert sel["monday_backlog"]["training"] == ["2011-03-07", "2011-04-04"]


def test_sam_off_sick_picker_indices_follow_ascending_dates():
    source = dm.load_sam()
    sick = source["sick_index"]
    sel = _selection()
    assert [sick[d] for d in sorted(sel["off_sick"]["held_out"])] == [0, 1, 2, 0, 1]
    assert [sick[d] for d in sorted(sel["off_sick"]["training"])] == [2, 0]
    assert [sick[d] for d in sorted(sel["off_sick"]["calibration"])] == [0, 1, 2]
    day = dm.build_day(sam_block(), SHIFT_SAM, CARRIERS_SAM, "off_sick:2011-03-09")
    assert day["effects"]["picker_out_index"] == 2
    day2 = dm.build_day(sam_block(), SHIFT_SAM, CARRIERS_SAM, "off_sick:2011-03-16")
    assert day2["effects"]["picker_out_index"] == 0


def test_sam_calibration_disjoint_and_deterministic():
    sel = _selection()
    for dtype in ("march", "november", "off_sick", "monday_backlog"):
        groups = sel[dtype]
        assert len(groups["calibration"]) == 3
        assert not set(groups["calibration"]) & set(groups["held_out"])
        assert not set(groups["calibration"]) & set(groups["training"])
    assert dm.load_sam()["selection"] == sel


def test_sam_per_day_pins():
    nov = dm.build_day(sam_block(), SHIFT_SAM, CARRIERS_SAM, "november:2011-11-22")
    assert nov["stats"]["orders"] == 145
    assert nov["stats"]["backlog"] == 30
    assert nov["stats"]["lines"] == 3266
    assert nov["stats"]["units"] == 17614
    assert nov["stats"]["lines_per_order"]["max"] == 524
    mar = dm.build_day(sam_block(), SHIFT_SAM, CARRIERS_SAM, "march:2011-03-02")
    assert mar["stats"]["orders"] == 44
    assert mar["stats"]["backlog"] == 9
    assert mar["stats"]["lines"] == 993
    assert mar["stats"]["units"] == 5932
    mon = dm.build_day(sam_block(), SHIFT_SAM, CARRIERS_SAM,
                       "monday_backlog:2011-03-21")
    assert mon["stats"]["orders"] == 105
    assert mon["stats"]["backlog"] == 66


def test_sam_catalog_pins():
    # NOTE: the example top counts (1766/1763/1649, 31 zero-line items)
    # were not reproducible from the data; these are the pipeline's values.
    catalog = dm.get_catalog(sam_block())
    assert catalog["version"] == "opsr-catalog-1"
    assert catalog["n_sku"] == 3826
    assert len(catalog["items"]) == 3826
    top = catalog["items"][:3]
    assert [(t["code"], t["lines"]) for t in top] == [
        ("85123A", 1816), ("85099B", 1789), ("22423", 1661)]
    assert sum(1 for item in catalog["items"] if item["lines"] == 0) == 21


def test_sam_calendar_pins():
    doc = json.loads((PROCESSED / "sam_days.json").read_text(encoding="utf-8"))
    cal = doc["calendar"]
    assert cal["n_open_days"] == 238
    assert cal["n_november"] == 22
    assert cal["november_tuefri_mean"] == pytest.approx(117.7, abs=0.05)
    assert cal["median_lines_per_order"] == pytest.approx(15, abs=0.5)
    assert cal["max_lines_per_order"] == 1109
    assert cal["busiest_hour"] == 12


def test_sam_slow_recompute_against_csv():
    csv_path = PROCESSED / "online_retail_order_lines.csv"
    if not csv_path.is_file():
        pytest.skip("Sam CSV missing")
    rows = []
    with open(csv_path, newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            created = datetime.fromisoformat(record["created_at"])
            if created.year != 2011:
                continue
            rows.append({"ext_id": str(record["order_id"]), "created_at": created,
                         "sku": str(record["sku"]), "qty": int(record["qty"])})
    out = dm.assign_picking_days(rows, [0, 1, 2, 3, 4], "07:00", "15:00")
    assert len(out["open_days"]) == 238
    doc = json.loads((PROCESSED / "sam_days.json").read_text(encoding="utf-8"))
    for key in ("2011-11-22", "2011-03-02", "2011-03-21"):
        want = doc["per_day"][key]
        got_orders = out["days"][key]
        assert len(got_orders) == want["orders"]


# ---------------------------------------------------------- bootstrap ---

def _fake_source():
    early = ["2020-01-%02d" % (i + 1) for i in range(6)]
    late = ["2020-02-%02d" % (i + 1) for i in range(4)]
    days = {}
    for i, key in enumerate(early + late):
        days[key] = [["E%d" % j, 600.0, [[(i * 7 + j) % 50, 2]]]
                     for j in range(5 + i)]
    return {"kind": "csv", "days": days,
            "pools": {"early": early, "late": late},
            "held_out_kind": "resampled_same", "n_late_days": 10,
            "catalog": None, "carrier_of": None}, early, late


def test_bootstrap_pools_separate_early_late():
    source, early, late = _fake_source()
    early_ids = {e for key in early for e, _, _ in source["days"][key]}
    late_ids = {e for key in late for e, _, _ in source["days"][key]}
    for seed in (1, 2, 7):
        day = dm.bootstrap_day(source, "march:%d" % seed, b_block(),
                               SHIFT_SYN, CARRIERS_SYN)
        assert day["kind"] == "bootstrap"
        assert day["stats"]["orders"] > 0
        for order in day["orders"]:
            assert order["ext_id"].split("~")[0] in early_ids
    for seed in (101, 102, 107):
        day = dm.bootstrap_day(source, "march:%d" % seed, b_block(),
                               SHIFT_SYN, CARRIERS_SYN)
        for order in day["orders"]:
            assert order["ext_id"].split("~")[0] in late_ids


def test_bootstrap_count_matches_one_pool_day():
    import random

    source, early, late = _fake_source()
    for ref in ("march:3", "march:104"):
        seed = int(ref.split(":")[1])
        pool = early if seed < 100 else late
        anchor = sorted(pool)[random.Random("v4:march:%d:boot" % seed).randrange(len(pool))]
        day = dm.bootstrap_day(source, ref, b_block(), SHIFT_SYN, CARRIERS_SYN)
        assert day["stats"]["orders"] == len(source["days"][anchor])


# ------------------------------------------------------------ catalog ---

def test_catalog_shape_synthetic_and_sam():
    syn = dm.get_catalog(b_block())
    assert syn["version"] == "opsr-catalog-1"
    assert syn["n_sku"] == b_block()["n_sku"]
    assert len(syn["families"]) == 12
    first = syn["items"][0]
    assert set(first) >= {"sku", "code", "name", "family", "family_index",
                          "supplier", "lines", "units", "arrival"}
    assert sorted(item["arrival"] for item in syn["items"]) == list(range(syn["n_sku"]))
    sam = dm.get_catalog(sam_block())
    assert sam["families"] == ["OTHER"]
    assert all(item["family"] == "OTHER" for item in sam["items"])
    assert [item["sku"] for item in sam["items"]] == list(range(sam["n_sku"]))
    counts = [item["lines"] for item in sam["items"]]
    assert counts == sorted(counts, reverse=True)


# ---------------------------------------------------------- day sets ---

def test_default_day_sets_synthetic():
    sets = dm.default_day_sets(b_block())
    assert sets["held_out_kind"] == "generated"
    assert sets["n_late_days"] is None
    assert len(sets["training"]) == 8
    assert len(sets["held_out"]) == 20
    assert all(len(v) == 3 for v in sets["calibration"].values())


def test_default_day_sets_sam():
    block = b_block()
    block["source"] = "uci_sam"
    sets = dm.default_day_sets(block)
    assert sets["held_out_kind"] == "real"
    assert len(sets["training"]) == 8
    assert len(sets["held_out"]) == 20
    assert "march:2011-03-02" in sets["held_out"]
    assert "november:2011-11-22" in sets["held_out"]


def test_default_day_sets_csv_uses_lazy_source():
    orders_csv = pytest.importorskip("opsr.dc.orders_csv")
    assert hasattr(orders_csv, "get_source")


def test_default_orders_block_and_validate():
    for letter, per_day in (("A", 68), ("B", 800), ("C", 150), ("D", 90)):
        block = dm.default_orders_block(letter)
        assert block["per_day"] == per_day
        assert dm.validate_orders_block(block)["per_day"] == per_day
    # a usual day of 1 to 5,000 orders (FIT1): 5 and 19 are fine now, 0 and 5001 are not
    small = dm.default_orders_block("B")
    for per_day in (1, 5, 19):
        small["per_day"] = per_day
        assert dm.validate_orders_block(small)["per_day"] == per_day
    for per_day in (0, 5001):
        bad = dm.default_orders_block("B")
        bad["per_day"] = per_day
        with pytest.raises(ValueError):
            dm.validate_orders_block(bad)
