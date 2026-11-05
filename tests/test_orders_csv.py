"""D2 order-CSV tests (SPEC_FLOORLAB_V4 section 4.9). Stdlib + pytest only."""

from types import SimpleNamespace

import pytest

from opsr.dc import orders_csv as oc

COLUMNS = ["OrderID", "OrderDate", "SKU", "Quantity", "Description"]
MAPPING = {"order_id": "OrderID", "created_at": "OrderDate",
           "sku": "SKU", "qty": "Quantity", "name": "Description"}
OPTS = {"date_format": "dmy", "work_weekdays": (0, 1, 2, 3, 4),
        "shift_start": "07:00", "day_cutoff": "15:00"}


@pytest.fixture(autouse=True)
def _temp_uploads(tmp_path_factory, monkeypatch):
    """Uploads and source sidecars of these tests go to a temporary folder."""
    directory = tmp_path_factory.mktemp("v4_uploads")
    monkeypatch.setattr(oc, "_uploads_dir", lambda: directory)


def _row(order, when, sku, qty, name="White widget"):
    return "%s,%s,%s,%s,%s" % (order, when, sku, qty, name)


def _main_csv_text():
    lines = [",".join(COLUMNS)]
    for n in range(1, 15):  # 14-line order, Monday 07/03/2011 10:00
        lines.append(_row("BIG1", "07/03/2011 10:00", "A%02d" % n, 1))
    lines.append(_row("DUP1", "07/03/2011 10:30", "DUP", 7))
    lines.append(_row("DUP1", "07/03/2011 10:30", "DUP", 8))
    lines.append(_row("ZERO1", "07/03/2011 11:00", "Z1", 0))
    lines.append(_row("BAD1", "not-a-date", "B1", 1))
    lines.append(_row("FRI1", "04/03/2011 16:10", "F1", 1))
    lines.append(_row("SUN1", "06/03/2011 11:00", "S1", 1))
    lines.append(_row("TUE1", "08/03/2011 14:59", "T1", 1))
    lines.append(_row("TUE2", "08/03/2011 15:00", "T2", 1))
    lines.append(_row("WED1", "09/03/2011 09:00", "W1", 1))
    return "\n".join(lines) + "\n"


def _route_csv_text():
    """The main file plus 10 plain orders on each of Mon-Fri 14-18 March, so
    that the whole file meets the door minimums (50 orders, 5 days)."""
    lines = _main_csv_text().splitlines()
    for day in range(14, 19):
        for n in range(10):
            lines.append(_row("F%d_%d" % (day, n), "%d/03/2011 09:%02d"
                              % (day, n), "FILL%d" % (n % 4), 1, "Filler"))
    return "\n".join(lines) + "\n"


def _load_main():
    return oc.load_order_csv(_main_csv_text().encode("utf-8"), MAPPING, **OPTS)


def _day_of(source, ext_id):
    for day_key, entries in source["days"].items():
        if any(entry[0] == ext_id for entry in entries):
            return day_key
    return None


def test_fourteen_line_order_kept():
    source = oc.get_source(_load_main()["source_id"])
    assert _day_of(source, "BIG1") == "2011-03-07"
    entry = next(e for entries in source["days"].values()
                 for e in entries if e[0] == "BIG1")
    assert len(entry[2]) == 14


def test_duplicate_sku_merges_and_caps():
    from opsr.dc import demand as dm

    result = _load_main()
    source = oc.get_source(result["source_id"])
    block = {"source": "csv", "csv_id": result["source_id"],
             "layout_family": "B",
             "per_day": 800, "lines": {"min": 1, "max": 3, "mean": 1.55},
             "units_per_line": 1.1, "n_sku": 9565, "top20_share": 0.80,
             "busiest_hour": 10, "backlog_share": 0.25,
             "monday_extra_share": 0.5, "peak_factor": 2.0}
    day = dm.replay_day(source, "2011-03-07", block,
                        {"start": "07:00", "end": "16:30"},
                        [{"name": "Post", "pickup": "15:00",
                          "cutoff": "13:00", "share": 1.0}])
    by_ext = {o["ext_id"]: o for o in day["orders"]}
    quantities = sorted(qty for _sku, qty in by_ext["DUP1"]["lines"])
    assert quantities == [12]
    assert day["stats"]["merged_duplicate_lines"] >= 1
    assert day["stats"]["qty_capped_lines"] >= 1


def test_dropped_rows_counted_by_reason():
    stats = _load_main()["stats"]
    assert stats["dropped"]["non_positive"] == 1  # qty-0 row
    assert stats["dropped"]["bad_time"] == 1  # bad date row


def test_pickup_day_cutoff_and_weekend_carry():
    source = oc.get_source(_load_main()["source_id"])
    assert _day_of(source, "FRI1") == "2011-03-07"  # Friday 16:10 -> Monday
    assert _day_of(source, "SUN1") == "2011-03-07"  # Sunday -> Monday
    assert _day_of(source, "TUE1") == "2011-03-08"  # 14:59 stays Tuesday
    assert _day_of(source, "TUE2") == "2011-03-09"  # 15:00 moves on


def test_muse_column_view_keys():
    sniff = oc.sniff_order_csv(_main_csv_text().encode("utf-8"))
    view = oc.muse_column_view(sniff)
    assert view, "expected columns"
    for column in view:
        assert set(column) == {"name", "type"}


def test_uci_headers_map():
    guess = oc.guess_mapping(["Invoice", "StockCode", "Description",
                              "Quantity", "InvoiceDate", "Price",
                              "Customer ID", "Country"])
    assert guess["order_id"] == "Invoice"
    assert guess["sku"] == "StockCode"
    assert guess["name"] == "Description"
    assert guess["qty"] == "Quantity"
    assert guess["created_at"] == "InvoiceDate"


def test_ambiguous_date_order():
    text = "d\n" + "\n".join(["03/04/2011"] * 10) + "\n"
    assert oc.sniff_order_csv(text.encode("utf-8"))["date_format"] == "ambiguous"


def _twenty_day_csv(n_days=20):
    from datetime import date, timedelta

    start = date(2021, 3, 1)  # a Monday
    weekdays = []
    cursor = start
    while len(weekdays) < n_days:
        if cursor.weekday() < 5:
            weekdays.append(cursor)
        cursor += timedelta(days=1)
    lines = [",".join(COLUMNS)]
    for day in weekdays:
        stamp = day.strftime("%Y-%m-%d 10:00")
        for n in range(5):
            ext = "ORD-%s-%d" % (day.isoformat(), n)
            lines.append(_row(ext, stamp, "SKU-%s-%d" % (day.isoformat(), n),
                              1, "Blue gadget"))
    return "\n".join(lines) + "\n"


def test_pools_split_and_disjoint_ext_ids():
    from opsr.dc import demand as dm

    data = _twenty_day_csv(20).encode("utf-8")
    mapping = {"order_id": "OrderID", "created_at": "OrderDate",
               "sku": "SKU", "qty": "Quantity", "name": "Description"}
    result = oc.load_order_csv(data, mapping, date_format="iso")
    source = oc.get_source(result["source_id"])
    assert len(source["pools"]["early"]) == 12
    assert len(source["pools"]["late"]) == 8
    assert result["stats"]["held_out_kind"] == "resampled_late"
    block = {"source": "csv", "csv_id": result["source_id"],
             "layout_family": "B",
             "per_day": 800, "lines": {"min": 1, "max": 3, "mean": 1.55},
             "units_per_line": 1.1, "n_sku": 9565, "top20_share": 0.80,
             "busiest_hour": 10, "backlog_share": 0.25,
             "monday_extra_share": 0.5, "peak_factor": 2.0}
    shift = {"start": "06:00", "end": "16:30"}
    carriers = [{"name": "Post", "pickup": "15:00", "cutoff": "13:00",
                 "share": 1.0}]
    held_bases = set()
    for seed in (101, 102, 103, 104, 105):
        day = dm.build_day(block, shift, carriers, "march:%d" % seed)
        held_bases.update(o["ext_id"].split("~")[0] for o in day["orders"])
    train_bases = set()
    for seed in (1, 2):
        day = dm.build_day(block, shift, carriers, "march:%d" % seed)
        train_bases.update(o["ext_id"].split("~")[0] for o in day["orders"])
    assert held_bases and train_bases
    assert not held_bases & train_bases
    # Rank basis is the early pool, so held-out bases never seeded it.
    early_bases = {e for key in source["pools"]["early"]
                   for e, _, _ in source["days"][key]}
    assert not held_bases & early_bases


def test_small_file_resampled_same():
    data = _twenty_day_csv(6).encode("utf-8")
    mapping = {"order_id": "OrderID", "created_at": "OrderDate",
               "sku": "SKU", "qty": "Quantity", "name": "Description"}
    result = oc.load_order_csv(data, mapping, date_format="iso")
    assert result["stats"]["held_out_kind"] == "resampled_same"


def test_all_midnight_sets_no_times():
    lines = [",".join(COLUMNS),
             _row("M1", "07/03/2011", "SKU1", 1),
             _row("M2", "08/03/2011", "SKU2", 2)]
    result = oc.load_order_csv("\n".join(lines).encode("utf-8"),
                               MAPPING, **OPTS)
    assert result["stats"]["no_times"] is True
    assert _load_main()["stats"]["no_times"] is False


def test_routes_upload_load_then_build_day(tmp_path, monkeypatch):
    from opsr.dc import demand as dm

    monkeypatch.chdir(tmp_path)
    raw = _route_csv_text().encode("utf-8")
    req = SimpleNamespace(raw=raw, json=None)
    status, obj = oc.route_upload(req)
    assert status == 200
    assert set(obj) >= {"upload_id", "bytes", "n_rows", "columns",
                        "date_format", "guess"}
    assert obj["guess"]["order_id"] == "OrderID"
    load_req = SimpleNamespace(raw=None, json={"upload_id": obj["upload_id"],
                                               "mapping": MAPPING,
                                               "date_format": "dmy",
                                               "work_weekdays": [0, 1, 2, 3, 4],
                                               "shift_start": "07:00",
                                               "day_cutoff": "15:00"})
    status, loaded = oc.route_load(load_req)
    assert status == 200
    assert set(loaded) >= {"csv_id", "stats", "catalog"}
    block = {"source": "csv", "csv_id": loaded["csv_id"],
             "layout_family": "B",
             "per_day": 800, "lines": {"min": 1, "max": 3, "mean": 1.55},
             "units_per_line": 1.1, "n_sku": 9565, "top20_share": 0.80,
             "busiest_hour": 10, "backlog_share": 0.25,
             "monday_extra_share": 0.5, "peak_factor": 2.0}
    day = dm.build_day(block, {"start": "06:00", "end": "16:30"},
                       [{"name": "Post", "pickup": "15:00",
                         "cutoff": "13:00", "share": 1.0}], "march:101")
    assert day["kind"] == "bootstrap"


def test_upload_over_limit_is_413(monkeypatch):
    monkeypatch.setattr(oc, "MAX_UPLOAD_BYTES", 10)
    status, _obj = oc.route_upload(SimpleNamespace(raw=b"x" * 11, json=None))
    assert status == 413


def test_a_refusal_carries_its_cause_for_the_door_to_draw_a_fix():
    raw = "id,t,sku,q\n" + "".join("o%d,2024-01-0%d 09:00:00,S1,1\n" % (i, 1 + i % 3) for i in range(12))
    upload_id = oc.hashlib.sha256(raw.encode()).hexdigest()[:16]
    oc._uploads_dir().mkdir(parents=True, exist_ok=True)
    (oc._uploads_dir() / ("%s.csv" % upload_id)).write_bytes(raw.encode())
    body = {"upload_id": upload_id, "mapping": {"order_id": "id", "created_at": "t", "sku": "sku", "qty": "q"},
            "date_format": "iso", "explain": True}
    status, reply = oc.route_load(SimpleNamespace(json=body))
    assert status == 400 and reply["cause"] == "few" and reply["error"].startswith("This file has only")
    body["mapping"] = {"order_id": "id"}
    status, reply = oc.route_load(SimpleNamespace(json=body))
    assert reply["cause"] == "unmapped"
    del body["explain"]
    with pytest.raises(oc.OrderFileError):
        oc.route_load(SimpleNamespace(json=body))


def test_the_date_order_reads_the_whole_file_even_when_the_datetime_has_a_time():
    rows = ["id,t,sku,q"] + ["o%d,%02d/01/2011 08:26,S1,1" % (i, 1 + i % 12) for i in range(300)]
    rows.append("late,31/01/2011 09:00,S1,1")
    sniff = oc.sniff_order_csv(("\n".join(rows) + "\n").encode())
    assert sniff["date_format"] == "dmy" and sniff["date_example"] == "01/01/2011"


def test_a_header_with_column_words_stays_a_header_even_with_numeric_names():
    """'OrderID,Date,SKU,Qty,2023,2024' is a header; a first line of values with no column words is an order."""
    from opsr.dc.orders_csv import _fix_header
    rows = [["1", "2024-01-02", "A", "2", "x", "y"]]
    head, kept, note = _fix_header(["OrderID", "Date", "SKU", "Qty", "2023", "2024"], rows)
    assert head == ["OrderID", "Date", "SKU", "Qty", "2023", "2024"] and kept == rows and not note
    head2, kept2, note2 = _fix_header(["536365", "12/1/2010 8:26", "85123A", "6", "2.55", "17850"], rows)
    assert head2[0] == "Column 1 (e.g. 536365)" and len(kept2) == 2 and "first line" in note2

