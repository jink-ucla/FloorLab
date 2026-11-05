"""Tests for opsr.dc.data (DATA owner). Standard library + pytest only."""

import csv
import math
import random
from datetime import datetime, timedelta

import pytest

from opsr.dc import data as dc_data


BASE = datetime(2020, 1, 6, 0, 0, 0)  # a Monday
HOURLY = [1.2, 1.4, 1.3, 1.0, 0.9, 0.9, 0.8, 0.5]
WEEKDAY = [1.2, 1.1, 1.0, 1.0, 1.0, 0.4, 0.3]


def make_orders(seed=11, days=14, base=200, n_skus=200, express=0.25):
    """Synthetic canonical order lines with known parameters."""
    rng = random.Random(seed)
    weights = [1.0 / (rank + 1) for rank in range(n_skus)]
    skus = ["SKU%04d" % i for i in range(n_skus)]
    rows = []
    order_id = 0
    for day in range(days):
        dow = (BASE + timedelta(days=day)).weekday()
        n = max(1, int(base * WEEKDAY[dow] * rng.uniform(0.9, 1.1)))
        for _ in range(n):
            order_id += 1
            hour_bin = rng.choices(range(8), weights=HOURLY)[0]
            created = (BASE + timedelta(days=day, hours=6 + hour_bin,
                                        minutes=rng.randint(0, 59)))
            lines = 1
            while rng.random() < 0.375 and lines < 10:  # mean ~1.6 extra
                lines += 1
            service = "express" if rng.random() < express else "standard"
            for _ in range(lines):
                qty = rng.choices((1, 2, 3), weights=(0.7, 0.2, 0.1))[0]
                sku = rng.choices(skus, weights=weights)[0]
                rows.append({"order_id": "O%06d" % order_id,
                             "created_at": created, "sku": sku, "qty": qty,
                             "service": service})
    return rows


def write_csv(path, fieldnames, rows):
    with open(str(path), "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------- readers ---

def test_read_order_lines_small(tmp_path):
    path = tmp_path / "order_lines.csv"
    write_csv(path, ("order_id", "created_at", "sku", "qty", "service"),
              [{"order_id": "A1", "created_at": "2020-01-06T08:03:00",
                "sku": "S1", "qty": "2", "service": "express"},
               {"order_id": "A1", "created_at": "2020-01-06T08:03:00",
                "sku": "S2", "qty": 1, "service": "express"},
               {"order_id": "", "created_at": "bad", "sku": "", "qty": "x",
                "service": ""},  # malformed -> skipped
               ])
    rows = dc_data.read_order_lines(str(path))
    assert len(rows) == 2
    assert rows[0]["created_at"] == datetime(2020, 1, 6, 8, 3)
    assert rows[0]["qty"] == 2
    assert rows[0]["service"] == "express"
    assert "carrier" not in rows[0]


def test_read_order_lines_missing_column(tmp_path):
    path = tmp_path / "order_lines.csv"
    write_csv(path, ("order_id", "sku"), [{"order_id": "A", "sku": "S"}])
    with pytest.raises(ValueError):
        dc_data.read_order_lines(str(path))


def test_read_roster_and_equipment(tmp_path):
    roster = tmp_path / "roster.csv"
    write_csv(roster, ("date", "worker_id", "skills", "present", "speed"),
              [{"date": "2020-01-06", "worker_id": "W01",
                "skills": "pick", "present": "1", "speed": "1.05"},
               {"date": "2020-01-06", "worker_id": "W02",
                "skills": "pick|pack", "present": "0", "speed": ""}])
    rows = dc_data.read_roster(str(roster))
    assert [r["present"] for r in rows] == [1, 0]
    assert rows[0]["speed"] == pytest.approx(1.05)

    equip = tmp_path / "equipment_events.csv"
    write_csv(equip, ("equipment_id", "type", "down_start", "down_end"),
              [{"equipment_id": "P1", "type": "pack_station",
                "down_start": "2020-01-06T10:00:00",
                "down_end": "2020-01-06T10:40:00"},
               {"equipment_id": "X", "type": "pack_station",
                "down_start": "2020-01-06T12:00:00",
                "down_end": "2020-01-06T11:00:00"}])  # inverted -> skipped
    events = dc_data.read_equipment_events(str(equip))
    assert len(events) == 1
    assert (events[0]["down_end"] - events[0]["down_start"]) == timedelta(minutes=40)


def test_read_wms_tasks(tmp_path):
    path = tmp_path / "wms_tasks.csv"
    write_csv(path, ("task_type", "worker_id", "start", "end", "lines",
                     "units", "distance_m"),
              [{"task_type": "pick", "worker_id": "W01", "start": "0",
                "end": "5.5", "lines": "3", "units": "4", "distance_m": "200"}])
    rows = dc_data.read_wms_tasks(str(path))
    assert rows[0]["duration_min"] == pytest.approx(5.5)

# ------------------------------------------------------------ fitting ---

def test_fit_recovers_demand_shapes():
    rows = make_orders(seed=11, days=14, base=200)
    profile = dc_data.fit_site_profile(rows, source="test")
    assert profile["version"] == "site-profile-1"
    fitted = profile["hourly_profile"]
    total = sum(HOURLY)
    for got, want in zip(fitted, [(h / total) * 8 for h in HOURLY]):
        assert got == pytest.approx(want, rel=0.25)
    assert profile["lines_per_order"]["mean"] == pytest.approx(1.6, rel=0.15)
    assert profile["express_share"] == pytest.approx(0.25, abs=0.05)
    assert profile["service_detail"]["source"] == "data"
    # weekday shape: weekdays busier than the weekend
    factors = profile["volume_detail"]["weekday_factor"]
    assert float(factors["0"]) > float(factors["6"])
    # top-20% share of a Zipf(1.0) catalogue over 200 SKUs
    assert profile["sku_popularity"]["top20_share"] == pytest.approx(0.73, abs=0.06)
    # share-matched exponent reproduces that skew at the scenario catalogue
    assert 0.7 < profile["zipf_exponent"] < 1.1
    assert profile["absence_detail"]["source"] == "default"  # no roster given


def test_fit_train_until_and_service_default():
    rows = make_orders(seed=12, days=6, base=50)
    for row in rows:
        del row["service"]
    cut = BASE + timedelta(days=4)
    profile = dc_data.fit_site_profile(rows, train_until=cut, source="t")
    assert profile["train_until"] == cut.isoformat()
    assert profile["volume_detail"]["n_days"] <= 4
    assert profile["service_detail"] == {"express_share": 0.25, "source": "default"}
    with pytest.raises(ValueError):
        dc_data.fit_site_profile(rows, train_until=BASE - timedelta(days=30))


def test_fit_mtbf_mttr():
    rows = make_orders(seed=13, days=2, base=20)
    base = datetime(2020, 1, 6, 6, 0, 0)
    events = [{"equipment_id": "P1", "type": "pack_station",
               "down_start": base + timedelta(minutes=200 * i),
               "down_end": base + timedelta(minutes=200 * i + 40)}
              for i in range(10)]
    events.append({"equipment_id": "C1", "type": "conveyor",
                   "down_start": base, "down_end": base + timedelta(minutes=60)})
    profile = dc_data.fit_site_profile(rows, equipment=events)
    pack = profile["equipment_detail"]["pack_station"]
    assert pack["estimated"] is True
    assert pack["mtbf_min"] == pytest.approx(184.0, rel=0.05)  # span/n MLE
    assert pack["mttr_mean_min"] == pytest.approx(40.0, rel=0.05)
    assert pack["mttr_sigma"] == pytest.approx(0.0, abs=1e-6)
    conv = profile["equipment_detail"]["conveyor"]
    assert conv["estimated"] is False  # single failure -> defaults


def test_fit_pick_pack_recovery():
    rows = make_orders(seed=14, days=2, base=20)
    tasks = dc_data.synthesize_wms_tasks(
        n_pick=400, n_pack=400,
        pick_coeffs=(0.15, 0.05), pack_coeffs=(0.6, 0.12, 0.04),
        seed=7, noise=0.03)
    profile = dc_data.fit_site_profile(rows, tasks=tasks)
    assert profile["pick_pack_detail"]["source"] == "fitted"
    assert profile["pick_line_min"] == pytest.approx(0.15, rel=0.10)
    assert profile["pick_unit_min"] == pytest.approx(0.05, rel=0.10)
    assert profile["pack_base_min"] == pytest.approx(0.6, rel=0.10)
    assert profile["pack_line_min"] == pytest.approx(0.12, rel=0.10)
    assert profile["pack_unit_min"] == pytest.approx(0.04, rel=0.10)


def test_synthesize_writes_csv(tmp_path):
    out = tmp_path / "wms_tasks.csv"
    tasks = dc_data.synthesize_wms_tasks(n_pick=50, n_pack=20, seed=3,
                                         noise=0.02, out_path=str(out))
    assert len(tasks) == 70
    back = dc_data.read_wms_tasks(str(out))
    assert len(back) == 70
    assert {t["task_type"] for t in back} == {"pick", "pack"}


def _fifo_decide(obs):
    """Minimal valid policy for the engine-path test (one order per tour)."""
    actions = []
    used_workers, used_orders = set(), set()
    idle = [w for w in obs["workers"] if w["state"] == "idle"]
    for worker in idle:
        if worker["skills"].get("pick", 0) <= 0:
            continue
        for order in obs["orders"]:
            if order["id"] in used_orders:
                continue
            if order["pickable"] and order["units"] <= 40:
                actions.append({"worker": worker["id"], "task": "pick",
                                "orders": [order["id"]], "route": "s_shape"})
                used_workers.add(worker["id"])
                used_orders.add(order["id"])
                break
    free_stations = [s["id"] for s in obs["stations"] if s["up"] and not s["busy"]]
    taken_orders = set()
    for worker in idle:
        if worker["id"] in used_workers:
            continue
        if worker["skills"].get("pack", 0) <= 0 or not free_stations:
            continue
        for queued in obs["pack_queue"]:
            if queued["id"] in taken_orders:
                continue
            actions.append({"worker": worker["id"], "task": "pack",
                            "order": queued["id"],
                            "station": free_stations.pop(0)})
            taken_orders.add(queued["id"])
            break
    return actions


def test_synthesize_engine_tasks_recover_coeffs():
    from opsr.dc.scenarios import DCScenarioSpec
    spec = DCScenarioSpec("normal", 7, "classic_1block_U",
                          overrides={"demand_multiplier": 0.12})
    tasks = dc_data.synthesize_wms_tasks(
        scenario=spec, policy=_fifo_decide, n_pick=150, n_pack=150,
        pick_coeffs=(0.15, 0.05), pack_coeffs=(0.6, 0.12, 0.04),
        seed=9, noise=0.02)
    n_pick = sum(1 for t in tasks if t["task_type"] == "pick")
    n_pack = sum(1 for t in tasks if t["task_type"] == "pack")
    assert n_pick >= 100 and n_pack >= 100  # genuinely from the trace
    profile = dc_data.fit_site_profile(make_orders(seed=31, days=2, base=20),
                                       tasks=tasks)
    assert profile["pick_line_min"] == pytest.approx(0.15, rel=0.10)
    assert profile["pick_unit_min"] == pytest.approx(0.05, rel=0.10)
    assert profile["pack_base_min"] == pytest.approx(0.6, rel=0.10)
    assert profile["pack_line_min"] == pytest.approx(0.12, rel=0.10)
    assert profile["pack_unit_min"] == pytest.approx(0.04, rel=0.10)


def test_synthesize_analytic_fallback_without_engine():
    tasks = dc_data.synthesize_wms_tasks(n_pick=30, n_pack=10, seed=5)
    assert len(tasks) == 40
    assert all(t["duration_min"] > 0 for t in tasks)

# ---------------------------------------------------------- validation ---

def test_validate_pass_on_same_distribution():
    train = make_orders(seed=21, days=14, base=200)
    profile = dc_data.fit_site_profile(train, source="t")
    test = make_orders(seed=22, days=14, base=200)
    report = dc_data.validate_profile(profile, test, BASE, BASE + timedelta(days=14))
    assert report["n_test_days"] == 14
    assert report["pass"] is True
    for entry in report["metrics"].values():
        assert entry["pass"] is True


def test_validate_fail_on_tampered_profile():
    train = make_orders(seed=21, days=14, base=200)
    profile = dc_data.fit_site_profile(train, source="t")
    test = make_orders(seed=22, days=14, base=200)
    tampered = dict(profile)
    tampered["lines_per_order"] = dict(profile["lines_per_order"], mean=9.9)
    tampered["daily_volume"] = 5.0
    report = dc_data.validate_profile(tampered, test, BASE, BASE + timedelta(days=14))
    assert report["pass"] is False
    assert report["metrics"]["lines_per_order"]["pass"] is False
    assert report["metrics"]["orders_per_day"]["pass"] is False


def test_validate_empty_window_raises():
    profile = dc_data.fit_site_profile(make_orders(seed=23, days=2, base=10))
    with pytest.raises(ValueError):
        dc_data.validate_profile(profile, [], BASE, BASE + timedelta(days=1))


def test_scenario_overrides_scaling():
    profile = dc_data.fit_site_profile(make_orders(seed=24, days=4, base=100))
    overrides = dc_data.scenario_overrides_from_profile(profile, 2200.0)
    assert set(overrides) == {"site_profile", "demand_multiplier"}
    expected = 2200.0 / profile["daily_volume"]
    assert overrides["demand_multiplier"] == pytest.approx(expected)
    assert math.isfinite(overrides["demand_multiplier"])


# ------------------------------------------------------- seasonality ---

def _two_level_rows():
    """Continuous Jan-Nov days: base 40 orders/day, November base 120."""
    from datetime import date as _date
    rng = random.Random(99)
    rows = []
    order_id = 0
    day = _date(2020, 1, 1)
    last = _date(2020, 11, 30)
    while day <= last:
        base = 120 if day.month == 11 else 40
        n = max(1, int(base * rng.uniform(0.9, 1.1)))
        for _ in range(n):
            order_id += 1
            created = datetime(day.year, day.month, day.day, 10, 0, 0)
            rows.append({"order_id": "S%06d" % order_id, "created_at": created,
                         "sku": "SKU0001", "qty": 1, "service": "standard"})
        day += timedelta(days=1)
    return rows


def test_seasonal_index_captures_level_shift():
    rows = _two_level_rows()
    profile = dc_data.fit_site_profile(rows, source="seas")
    seasonal = profile["seasonal_factor"]
    assert set(seasonal) == {str(m) for m in range(1, 13)}
    assert float(seasonal["11"]) > float(seasonal["6"]) * 1.5
    assert profile["volume_detail"]["seasonal_factor"] == seasonal
    # short history: months outside the training span fall back to 1.0
    short = dc_data.fit_site_profile(make_orders(seed=11, days=14, base=200))
    assert float(short["seasonal_factor"]["11"]) == pytest.approx(1.0)


def test_volume_for_date_formula():
    rows = _two_level_rows()
    profile = dc_data.fit_site_profile(rows, source="seas")
    day = datetime(2020, 11, 4).date()  # a Wednesday
    expected = (profile["daily_volume"]
                * float(profile["volume_detail"]["weekday_factor"][str(day.weekday())])
                * float(profile["seasonal_factor"][str(day.month)]))
    assert dc_data.volume_for_date(profile, day) == pytest.approx(expected)
    assert dc_data.volume_for_date(profile, day.isoformat()) == pytest.approx(expected)
    # old profiles without seasonality degrade gracefully to base x weekday
    legacy = {"daily_volume": 50.0,
              "volume_detail": {"weekday_factor": {str(i): 1.0 for i in range(7)}}}
    assert dc_data.volume_for_date(legacy, day) == pytest.approx(50.0)


def test_validate_uses_seasonal_prediction():
    rows = _two_level_rows()
    profile = dc_data.fit_site_profile(rows, source="seas")
    report = dc_data.validate_profile(profile, rows, datetime(2020, 11, 1),
                                      datetime(2020, 12, 1))
    assert report["n_test_days"] == 30
    expected = sum(dc_data.volume_for_date(profile, datetime(2020, 11, 1).date()
                                           + timedelta(days=i))
                   for i in range(30)) / 30
    assert report["metrics"]["orders_per_day"]["predicted"] == pytest.approx(expected)


# ------------------------------------------- site_profile application ---

def test_site_profile_applies_pick_pack_times():
    from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
    profile = dc_data.fit_site_profile(make_orders(seed=24, days=4, base=100))
    profile = dict(profile)
    profile["pick_line_min"] = 0.99
    profile["pick_unit_min"] = 0.11
    profile["pack_base_min"] = 9.9
    profile["pack_line_min"] = 0.77
    profile["pack_unit_min"] = 0.66
    spec = DCScenarioSpec("normal", 5, "classic_1block_U",
                          overrides={"site_profile": profile})
    scenario = make_dc_scenario(spec)
    eff = scenario.config["eff"]
    assert eff["pick_line_min"] == pytest.approx(0.99)
    assert eff["pick_unit_min"] == pytest.approx(0.11)
    assert eff["pack_base_min"] == pytest.approx(9.9)
    assert eff["pack_line_min"] == pytest.approx(0.77)
    assert eff["pack_unit_min"] == pytest.approx(0.66)
    # other calibrated keys still flow through the same override path
    assert eff["daily_volume"] == pytest.approx(profile["daily_volume"])


def test_make_site_spec_predicts_date_volume():
    from datetime import date as _date
    rows = _two_level_rows()
    profile = dc_data.fit_site_profile(rows, source="seas")
    day = _date(2020, 11, 4)
    spec = dc_data.make_site_spec(profile, day, seed=3)
    assert spec.family == "normal" and spec.seed == 3
    from opsr.dc.scenarios import DC_BASE
    dc_base = float(DC_BASE["daily_volume"])
    predicted = dc_data.volume_for_date(profile, day)
    factor = predicted / profile["daily_volume"]
    expected_target = dc_base * factor
    assert spec.overrides["demand_multiplier"] == pytest.approx(
        expected_target / profile["daily_volume"])
    assert spec.overrides["site_profile"] is profile
    # the built scenario targets the DC-scaled date volume
    from opsr.dc.scenarios import make_dc_scenario
    scenario = make_dc_scenario(spec)
    total = len(scenario.orders)
    assert total == pytest.approx(expected_target, rel=0.10)


def test_make_site_spec_real_date_dc_scale():
    """Real-date rehearsal runs at the DC's scale (FIXES10)."""
    import json
    from pathlib import Path
    path = Path("data/processed/site_profile_online_retail.json")
    if not path.is_file():
        pytest.skip("site profile missing")
    profile = json.loads(path.read_text(encoding="utf-8"))
    from opsr.dc.scenarios import DC_BASE, make_dc_scenario
    dc_base = float(DC_BASE["daily_volume"])
    day = "2011-11-21"
    predicted = dc_data.volume_for_date(profile, day)
    factor = predicted / float(profile["daily_volume"])
    spec = dc_data.make_site_spec(profile, day, seed=1)
    assert spec.overrides["demand_multiplier"] == pytest.approx(
        dc_data.dc_volume_for_date(profile, day) / float(profile["daily_volume"]))
    scenario = make_dc_scenario(spec)
    assert len(scenario.orders) == pytest.approx(dc_base * factor, rel=0.10)


def test_make_site_spec_factor_one_and_dc_volume_override():
    from opsr.dc.scenarios import DC_BASE, make_dc_scenario
    dc_base = float(DC_BASE["daily_volume"])
    profile = {"daily_volume": 50.0,
               "volume_detail": {"weekday_factor": {str(i): 1.0 for i in range(7)}},
               "seasonal_factor": {str(m): 1.0 for m in range(1, 13)}}
    # factor 1 -> about the DC base volume
    spec = dc_data.make_site_spec(profile, "2020-06-03", seed=1)
    assert dc_data.dc_volume_for_date(profile, "2020-06-03") == pytest.approx(dc_base)
    assert spec.overrides["demand_multiplier"] == pytest.approx(dc_base / 50.0)
    scenario = make_dc_scenario(spec)
    assert len(scenario.orders) == pytest.approx(dc_base, rel=0.10)
    # explicit dc_volume scales accordingly
    spec_small = dc_data.make_site_spec(profile, "2020-06-03", seed=1,
                                        dc_volume=1000)
    assert dc_data.dc_volume_for_date(profile, "2020-06-03",
                                      dc_volume=1000) == pytest.approx(1000.0)
    assert spec_small.overrides["demand_multiplier"] == pytest.approx(1000.0 / 50.0)
    scenario_small = make_dc_scenario(spec_small)
    assert len(scenario_small.orders) == pytest.approx(1000.0, rel=0.10)
