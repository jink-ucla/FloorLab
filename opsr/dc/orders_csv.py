"""FloorLab v4 order-CSV intake backend (run D2).

Standard library only. Sniffs an order CSV, guesses the column mapping for
Muse, loads it into a replay source (section 1.6) and serves the two D2
routes (``POST /api/v4/orders/upload`` and ``POST /api/v4/orders/load``).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path

MAX_UPLOAD_BYTES = 26_214_400

_DELIMITERS = (",", ";", "\t", "|")
_INT_RE = re.compile(r"[+-]?\d+$")
_NUM_RE = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?$")
_CODE_RE = re.compile(r"[A-Za-z0-9._/\\-]{1,64}$")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?\s*(?:[AaPp][Mm])?$")
_SLASH_RE = re.compile(
    r"^\s*(\d{1,4})[/.](\d{1,2})[/.](\d{1,4})"
    r"(?:[ Tt](\d{1,2}):(\d{2})(?::(\d{2}))?\s*(?:[AaPp][Mm])?)?\s*$")
_ISO_RE = re.compile(
    r"^\s*(\d{4})-(\d{2})-(\d{2})"
    r"(?:[ Tt](\d{2}):(\d{2})(?::(\d{2}))?)?\s*(?:Z)?\s*$")


# Smallest file the order-file door accepts: 50 orders on at least 5 days
# that had orders, and a typical day (the median over the days with orders)
# of more than 5 orders. A small real business (about 10 orders a day for a
# week) meets it; a toy file does not. The test-day floor (see
# demand._csv_day_floor, 20% of the median, rounded up) is then at least
# MIN_FLOOR = 2 orders for every accepted file, however unevenly the orders
# are spread over the days (a file with 60 orders but a median of 1 a day is
# refused). An evenly spread file at the minimum has a floor of exactly 2.
# route_load warns when the floor is below WARN_FLOOR, so a file near the
# minimum is told its results will be noisy.
MIN_ORDERS = 50
MIN_OPEN_DAYS = 5
MIN_FLOOR = 2
# route_load warns when the test-day floor (see demand._csv_day_floor) is
# below this many orders.
WARN_FLOOR = 5


class OrderFileError(ValueError):
    """A refusal in one plain sentence, with the cause the order-file door
    draws its fix buttons from: unmapped, date, time_no_dates, qty, days,
    cutoff, few, header or empty."""

    def __init__(self, message: str, cause: str = "header"):
        super().__init__(message)
        self.cause = cause


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _uploads_dir() -> Path:
    return _project_root() / "results" / "v4_uploads"


# ---------------------------------------------------------------------------
# decoding and delimiter sniffing
# ---------------------------------------------------------------------------

def _decode(data: bytes) -> str:
    """Decode upload bytes as utf-8-sig, falling back to cp1252. A file that
    is not text (NUL bytes, or bytes cp1252 cannot read) is refused with one
    plain sentence."""
    not_text = ("This does not look like a CSV text file; save your orders "
                "as a CSV file and upload that.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError:
            raise ValueError(not_text)
    if "\x00" in text:
        raise ValueError(not_text)
    return text


def _sniff_delimiter(text: str) -> str:
    """Pick the delimiter from ``, ; \\t |`` with the most hits."""
    sample = text[:16384].splitlines()[:5]
    best, best_hits = ",", 0
    for candidate in _DELIMITERS:
        hits = sum(line.count(candidate) for line in sample)
        if hits > best_hits:
            best, best_hits = candidate, hits
    return best


def _split_rows(text: str, delimiter: str):
    """Split text into (header, data rows) with the given delimiter."""
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader if row and any(c.strip() for c in row)]
    if not rows:
        raise OrderFileError("csv has no header row", "empty")
    header = [cell.strip() for cell in rows[0]]
    if not any(header):
        raise OrderFileError("csv has no header row", "empty")
    return header, rows[1:]


# ---------------------------------------------------------------------------
# sniffing
# ---------------------------------------------------------------------------

def _looks_time(value: str) -> bool:
    return _TIME_RE.match(value.strip()) is not None


def _looks_datetime(value: str) -> bool:
    text = value.strip()
    if _ISO_RE.match(text) and (" " in text or "T" in text or "t" in text):
        return True
    found = _SLASH_RE.match(text)
    return found is not None and found.group(4) is not None


def _looks_date(value: str) -> bool:
    text = value.strip()
    if _ISO_RE.match(text):
        return True
    found = _SLASH_RE.match(text)
    return found is not None and found.group(4) is None


def _infer_type(values: list) -> str:
    """Infer one column type from up to 200 sample values."""
    nonempty = [v for v in values if v.strip() != ""]
    if not nonempty:
        return "empty"
    if all(_INT_RE.match(v.strip()) for v in nonempty):
        return "integer"
    if all(_NUM_RE.match(v.strip()) for v in nonempty):
        return "decimal"
    if all(_looks_datetime(v) for v in nonempty):
        return "datetime"
    if all(_looks_date(v) for v in nonempty):
        return "date"
    if all(_looks_time(v) for v in nonempty):
        return "time"
    if all(_CODE_RE.match(v.strip()) for v in nonempty) and any(
            any(ch.isdigit() for ch in v) for v in nonempty):
        return "code"
    return "text"


def _slash_parts(value: str):
    """Split a slash-style date token into (first, second, year)."""
    # A date with a time after it (12/1/2010 8:26) is a date to this question too.
    found = _SLASH_RE.match(value.strip())
    if found is None:
        return None
    first, second, third = found.group(1), found.group(2), found.group(3)
    if len(first) == 4:
        return None  # year first: ISO-like, not a dmy/mdy question
    if len(third) not in (2, 4):
        return None
    return int(first), int(second), int(third)


def _detect_date_format(texts: list) -> str:
    """Detect iso, dmy, mdy or ambiguous from date-like samples."""
    saw_iso = False
    dmy_only = False
    mdy_only = False
    saw_both = False
    for value in texts:
        text = value.strip()
        if not text:
            continue
        if _ISO_RE.match(text):
            saw_iso = True
            continue
        parts = _slash_parts(text)
        if parts is None:
            continue
        first, second, _year = parts
        dmy_ok = 1 <= second <= 12 and 1 <= first <= 31
        mdy_ok = 1 <= first <= 12 and 1 <= second <= 31
        if dmy_ok and not mdy_ok:
            dmy_only = True
        elif mdy_ok and not dmy_ok:
            mdy_only = True
        elif dmy_ok and mdy_ok:
            saw_both = True
    if saw_iso:
        return "iso"
    if dmy_only and not mdy_only:
        return "dmy"
    if mdy_only and not dmy_only:
        return "mdy"
    if saw_both:
        return "ambiguous"
    if dmy_only and mdy_only:  # pragma: no cover - defensive
        return "ambiguous"
    return "iso"


def _looks_like_order(cell: str) -> bool:
    text = cell.strip()
    return bool(text) and (_INT_RE.match(text) is not None
                           or _NUM_RE.match(text) is not None
                           or _looks_date(text) or _looks_datetime(text)
                           or _looks_time(text))


_HEADER_WORDS = ("order", "invoice", "sku", "stock", "item", "product", "code", "qty", "quantity",
                 "date", "time", "description", "name", "customer", "price", "country", "carrier")


def _fix_header(header: list, rows: list):
    """Header quirks the owner should not have to fix: a first line that is
    an order (it keeps its place as an order and the columns are named
    'Column 1 (e.g. 536365)') and a column name used twice (the later one
    becomes 'Notes (2)'). Returns (header, rows, one line saying what was
    done, or "")."""
    filled = [c for c in header if c and c.strip()]
    value_like = sum(1 for c in filled if _looks_like_order(c))
    # A line that names a usual column (Order, Date, SKU, Qty, ...) is a header,
    # even with a few numeric names among them (columns called 2023 and 2024).
    column_words = sum(1 for c in filled if any(w in c.lower() for w in _HEADER_WORDS))
    # One numeric-looking name (a column called 2024 or 1.5) is still a header;
    # an order line has several values among its cells and no column words.
    if column_words == 0 and value_like >= 2 and value_like * 3 >= len(filled):
        named = ["Column %d (e.g. %s)" % (i + 1, c[:20])
                 for i, c in enumerate(header)]
        return named, [list(header)] + list(rows), (
            "The first line of your file is an order, not column names, so "
            "we named the columns Column 1, Column 2 and so on and kept that "
            "line as an order.")
    seen: dict = {}
    renamed = []
    out = []
    for name in header:
        count = seen.get(name, 0) + 1
        seen[name] = count
        if count == 1:
            out.append(name)
            continue
        candidate = "%s (%d)" % (name, count)
        while candidate in seen:
            count += 1
            candidate = "%s (%d)" % (name, count)
        seen[candidate] = 1
        out.append(candidate)
        renamed.append((name, candidate))
    if not renamed:
        return header, rows, ""
    return out, rows, ("Two columns were both named %s, so we renamed the "
                       "second one %s." % (
                           " and ".join("'%s'" % n for n in
                                        dict.fromkeys(n for n, _ in renamed)),
                           " and ".join("'%s'" % c for _, c in renamed)))


_DATE_TOKEN_RE = re.compile(r"^\s*(\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4})")


def _date_example(texts: list, date_format: str):
    """One date from the file, in the file's own writing: for a file whose
    order is still open, one that could be read either way."""
    first = None
    for value in texts:
        found = _DATE_TOKEN_RE.match(value or "")
        if not found:
            continue
        token = found.group(1)
        if first is None:
            first = token
        if date_format != "ambiguous":
            return first
        parts = _slash_parts(token)
        if parts and 1 <= parts[0] <= 12 and 1 <= parts[1] <= 12 \
                and parts[0] != parts[1]:
            return token
    return first


def sniff_order_csv(data: bytes, max_rows: int = 200) -> dict:
    """Sniff an order CSV: columns, types, delimiter and date order. The
    types come from a sample of the rows; the date order from all of them,
    so a late 13/01 or 12/31 settles it."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("file too large: %d bytes" % len(data))
    text = _decode(data)
    delimiter = _sniff_delimiter(text)
    header, rows = _split_rows(text, delimiter)
    header, rows, header_note = _fix_header(header, rows)
    sample = rows[:max(1, max_rows)]
    columns = []
    for index, name in enumerate(header):
        values = [row[index] if index < len(row) else "" for row in sample]
        columns.append({"name": name, "type": _infer_type(values)})
    date_texts = []
    for index, column in enumerate(columns):
        if column["type"] in ("datetime", "date"):
            date_texts.extend(
                row[index] if index < len(row) else "" for row in rows)
    date_format = _detect_date_format(date_texts)
    out = {"columns": columns,
           "date_format": date_format,
           "date_example": _date_example(date_texts, date_format),
           "delimiter": delimiter,
           "n_rows": len(rows)}
    if header_note:
        out["header_note"] = header_note
    return out


def muse_column_view(sniff: dict) -> list:
    """Return only ``[{name, type}]`` for Muse (no cell values)."""
    return [{"name": col["name"], "type": col["type"]}
            for col in sniff.get("columns", [])]


# ---------------------------------------------------------------------------
# mapping guess
# ---------------------------------------------------------------------------

def _norm(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


_GUESS_TARGETS = (
    ("order_id", ["invoice", "invoiceno", "order", "orderid",
                  "ordernumber", "orderno"]),
    ("created_at", ["invoicedate", "orderdate", "createdat", "created",
                    "datetime", "timestamp"]),
    ("sku", ["stockcode", "sku", "itemcode", "productcode", "item",
              "product", "productid", "partnumber"]),
    ("qty", ["quantity", "qty", "units", "qtyordered"]),
    ("name", ["description", "productname", "itemname", "name", "title"]),
    ("carrier", ["carrier", "shipvia", "shippingcarrier", "deliveryservice"]),
    ("family", ["family", "category", "productcategory", "department",
                "categoryname"]),
    ("supplier", ["supplier", "vendor", "brand", "manufacturer"]),
    ("customer", ["customerid", "customer", "clientid", "client",
                  "accountid", "account"]),
)

_DATE_WORDS = ["date", "orderdate", "invoicedate", "createddate", "day"]
_TIME_WORDS = ["time", "ordertime", "invoicetime", "createdtime", "hour"]


def guess_mapping(columns) -> dict:
    """Guess ``{target: header}`` from header names (first match wins).

    ``columns`` is a list of header names (or ``{name}`` dicts). Matching
    compares lower-cased headers with only letters and digits kept. A
    ``created_at`` value may be a ``[date, time]`` pair when separate
    date and time columns exist.
    """
    names = [c.get("name", "") if isinstance(c, dict) else str(c)
             for c in columns]
    normed = [_norm(name) for name in names]
    mapping: dict = {}
    for target, candidates in _GUESS_TARGETS:
        for name, code in zip(names, normed):
            if code in candidates:
                mapping[target] = name
                break
    if "created_at" not in mapping:
        date_col = time_col = None
        for name, code in zip(names, normed):
            if date_col is None and code in _DATE_WORDS:
                date_col = name
            if time_col is None and code in _TIME_WORDS:
                time_col = name
        if date_col is not None and time_col is not None:
            mapping["created_at"] = [date_col, time_col]
    return mapping


# ---------------------------------------------------------------------------
# datetime parsing for load
# ---------------------------------------------------------------------------

def _to_year(year: int) -> int:
    if year < 100:
        return 2000 + year
    return year


def _parse_created(text: str, date_format: str) -> datetime:
    """Parse one created-at string with the given date order."""
    raw = text.strip()
    if not raw:
        raise ValueError("missing time")
    iso = _ISO_RE.match(raw)
    if iso is not None:
        year, month, day = int(iso.group(1)), int(iso.group(2)), int(iso.group(3))
        hour = int(iso.group(4) or 0)
        minute = int(iso.group(5) or 0)
        second = int(iso.group(6) or 0)
        return datetime(year, month, day, hour, minute, second)
    found = _SLASH_RE.match(raw)
    if found is None:
        raise ValueError("unparseable time: %r" % (text,))
    first, second = int(found.group(1)), int(found.group(2))
    year = _to_year(int(found.group(3)))
    order = (date_format or "iso").lower()
    if order == "ambiguous":
        order = "dmy"
    if order == "mdy":
        month, day = first, second
    elif order in ("dmy", "iso"):
        day, month = first, second
    else:
        raise ValueError("bad date_format %r" % (date_format,))
    hour = int(found.group(4) or 0)
    minute = int(found.group(5) or 0)
    second = int(found.group(6) or 0)
    suffix = raw.strip()[-2:].lower()
    if suffix in ("am", "pm"):
        if not 1 <= hour <= 12:
            raise ValueError("unparseable time: %r" % (text,))
        if suffix == "am" and hour == 12:
            hour = 0
        elif suffix == "pm" and hour != 12:
            hour += 12
    return datetime(year, month, day, hour, minute, second)


def _clock_to_min(value: str) -> int:
    try:
        hours, minutes = str(value).split(":")
        total = int(hours) * 60 + int(minutes)
    except (TypeError, ValueError):
        raise OrderFileError(
            "The shift start or truck cutoff (%s) is not a clock time like "
            "07:00; answer the Crew and Trucks questions again."
            % (value,), "cutoff")
    if not 0 <= total < 24 * 60:
        raise OrderFileError(
            "The shift start or truck cutoff (%s) is not a clock time like "
            "07:00; answer the Crew and Trucks questions again."
            % (value,), "cutoff")
    return total


def _sentence_case(text: str) -> str:
    """Most-frequent description, lowered when the source shouts."""
    cleaned = " ".join(str(text).split())
    if cleaned and cleaned == cleaned.upper() and cleaned != cleaned.lower():
        lowered = cleaned.lower()
        return lowered[0].upper() + lowered[1:]
    return cleaned


# ---------------------------------------------------------------------------
# load
# ---------------------------------------------------------------------------

_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()


def _quantile(sorted_values, q):
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = q * (len(sorted_values) - 1)
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return float(sorted_values[low])
    frac = pos - low
    return sorted_values[low] * (1 - frac) + sorted_values[high] * frac


def _cache_key(upload_id, mapping, date_format, work_weekdays,
               shift_start, day_cutoff) -> str:
    blob = json.dumps({"mapping": mapping, "date_format": date_format,
                       "work_weekdays": list(work_weekdays),
                       "shift_start": shift_start, "day_cutoff": day_cutoff},
                      sort_keys=True)
    return "csv:%s:%s" % (upload_id, hashlib.sha256(
        blob.encode("utf-8")).hexdigest()[:8])


def _unmapped_sentence(labels) -> str:
    """One sentence for a required column the owner has not chosen."""
    what = {"Order id": "number of each order", "Time": "date and time of "
            "each order", "SKU": "item code of each order line"}
    if len(labels) == 1:
        return ("The %s column is not set; choose the column that holds the "
                "%s." % (labels[0], what[labels[0]]))
    return ("The %s and %s columns are not set; choose a column for each "
            "before loading." % (", ".join(labels[:-1]), labels[-1]))


def _plural(count: int, word: str) -> str:
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


def _unplaced_counts(demand_rows, picked, open_days):
    """Orders assign_picking_days dropped, split by why: (late, off). late
    were created on the last working day after its truck cutoff; off were
    created on a day after it that is not a working day."""
    if not open_days:
        return 0, 0
    placed = {order["ext_id"] for day_key in open_days
              for order in picked["days"][day_key]}
    first_seen: dict = {}
    for row in demand_rows:
        ext_id = str(row["ext_id"])
        if ext_id not in first_seen or row["created_at"] < first_seen[ext_id]:
            first_seen[ext_id] = row["created_at"]
    late = off = 0
    for ext_id, created in first_seen.items():
        if ext_id in placed:
            continue
        if created.date().isoformat() == open_days[-1]:
            late += 1
        else:
            off += 1
    return late, off


def _few_per_day_sentence(median) -> str:
    """Refusal when the typical day is too small for a test-day floor."""
    need = int(round((MIN_FLOOR - 1) / 0.2))
    typical = ("%g orders" % median if median != int(median) or median != 1
               else "1 order")
    return ("A typical day in this file has only %s; FloorLab needs more "
            "than %d orders on a typical day." % (typical, need))


def _refusal_sentence(*args, **kwargs) -> str:
    """One plain sentence naming what really kept the file out (see
    _refusal_parts)."""
    return _refusal_parts(*args, **kwargs)[1]


def _refusal_parts(n_rows, n_read, n_usable, n_busy_days, dropped,
                   has_open_days, min_orders, min_open_days,
                   n_late=0, n_off=0, time_no_dates=False) -> tuple:
    """(cause, one plain sentence) naming what really kept the file out. n_read
    and n_usable count orders (not rows): n_read has a readable row, n_usable
    also fell on a working day and made a truck; n_late were created after
    the last truck cutoff and n_off on a day that is not a working day."""
    causes = {
        "time": (dropped["bad_time"],
                 "had no date FloorLab could read",
                 "check the date order (day/month or month/day)"),
        "qty": (dropped["bad_qty"] + dropped["non_positive"],
                "had a quantity FloorLab could not use",
                "check that the Quantity column holds whole numbers above 0"),
        "ids": (dropped["missing"], "had no order id or SKU",
                "check the Order id and SKU columns"),
    }
    main = max(causes, key=lambda k: (causes[k][0], -list(causes).index(k)))
    skipped = sum(dropped.values())
    if n_rows == 0:
        return "empty", "The file has a header line but no order rows."
    if n_read == 0:
        if main == "time" and time_no_dates:
            return "time_no_dates", (
                "The Time column does not hold dates; choose the column "
                "that holds each order's date and time.")
        if main == "time":
            return "date", (
                "No row had a date FloorLab could read; check the date "
                "order (day/month or month/day).")
        if main == "qty":
            return "qty", (
                "No row had a quantity FloorLab could use; check that "
                "the Quantity column holds whole numbers above 0.")
        return "unmapped", (
            "No row had both an order id and a SKU; check the Order id "
            "and SKU columns.")
    if not has_open_days:
        return "days", (
            "All %s fall on days that are not working days (for example "
            "a weekend); check the working days." % _plural(n_read, "order"))
    lost = n_late + n_off
    if n_usable >= min_orders:
        return "few", (
            "Only %s in this file had orders; FloorLab needs orders on "
            "at least %d days."
            % (_plural(n_busy_days, "day"), min_open_days))
    if lost > 0 and (n_usable + lost >= min_orders or 2 * lost >= n_read):
        if n_off == 0:
            first = ("No order arrived before the truck cutoff; all %d came "
                     "after it" % n_late if n_usable == 0 else
                     "Only %s arrived before the truck cutoff; the other %d "
                     "came after it" % (_plural(n_usable, "order"), n_late))
            return "cutoff", "%s, and FloorLab needs at least %d." % (
                first, min_orders)
        if n_late == 0:
            return "days", (
                "Only %s fell on working days; the other %d fell on days "
                "that are not working days, and FloorLab needs at least "
                "%d; check the working days and the date order "
                "(day/month or month/day)."
                % (_plural(n_usable, "order"), n_off, min_orders))
        return "days", (
            "Only %s arrived on a working day before the truck cutoff; "
            "%d came after it and %d fell on days that are not working "
            "days, and FloorLab needs at least %d; check the working "
            "days and the date order (day/month or month/day)."
            % (_plural(n_usable, "order"), n_late, n_off, min_orders))
    if skipped > 0 and n_read + skipped >= min_orders:
        count, clause, hint = causes[main]
        return {"time": "date", "qty": "qty", "ids": "unmapped"}[main], (
            "Only %s could be used because %s %s, and FloorLab needs at "
            "least %d; %s." % (_plural(n_usable, "order"),
                               _plural(count, "row"), clause,
                               min_orders, hint))
    return "few", (
        "This file has only %s, on %s; FloorLab needs at least %d orders "
        "on at least %d days." % (_plural(n_usable, "order"),
                                  _plural(n_busy_days, "day"),
                                  min_orders, min_open_days))


def load_order_csv(data: bytes, mapping: dict, date_format: str = "iso",
                   work_weekdays=(0, 1, 2, 3, 4),
                   shift_start: str = "07:00",
                   day_cutoff: str = "15:00",
                   min_orders: int = 1, min_open_days: int = 1,
                   min_floor: int = 1, fix_headers: bool = False) -> dict:
    """Load an order CSV into a cached replay source plus stats. A file with
    fewer usable orders or busy days than the two minimums, or whose test-day
    floor would be below min_floor, is refused (the door passes MIN_ORDERS /
    MIN_OPEN_DAYS / MIN_FLOOR; the default only refuses a file in which
    nothing could be used). With fix_headers (the door's load) a first line
    that is an order and a repeated column name are fixed as sniff_order_csv
    names them, instead of being refused."""
    from opsr.dc import demand as _demand  # lazy: avoids an import cycle

    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("file too large: %d bytes" % len(data))
    if not isinstance(mapping, dict):
        raise ValueError("mapping must be an object")
    text = _decode(data)
    header, rows = _split_rows(text, _sniff_delimiter(text))
    if fix_headers:
        header, rows, _note = _fix_header(header, rows)
    index_of = {name: pos for pos, name in enumerate(header)}
    if len(index_of) < len(header):
        if any(_INT_RE.match(c) or _NUM_RE.match(c) or _looks_date(c)
               or _looks_datetime(c) or _looks_time(c) for c in header if c):
            raise OrderFileError(
                "The first line of this file looks like an order, not column "
                "names; add a first line that names each column.", "header")
        repeated = next(name for name in header if header.count(name) > 1)
        raise OrderFileError(
            "Two columns are both named %r; give every column a different "
            "name." % (repeated,), "header")

    def _col(target):
        value = mapping.get(target)
        if value is None:
            return None
        if isinstance(value, list):
            missing = [c for c in value if c not in index_of]
            if missing:
                raise OrderFileError(
                    "The column %r is not in this file; choose the columns "
                    "again." % (missing[0],), "unmapped")
            return list(value)
        if value not in index_of:
            raise OrderFileError(
                "The column %r is not in this file; choose the columns "
                "again." % (value,), "unmapped")
        return value

    order_col = _col("order_id")
    created_col = _col("created_at")
    sku_col = _col("sku")
    qty_col = _col("qty")
    name_col = _col("name")
    carrier_col = _col("carrier")
    family_col = _col("family")
    if family_col is None:
        family_col = _col("category")
    if order_col is None or sku_col is None or created_col is None:
        raise OrderFileError(_unmapped_sentence(
            [label for label, col in (("Order id", order_col),
                                      ("Time", created_col),
                                      ("SKU", sku_col)) if col is None]),
            "unmapped")
    weekdays = tuple(int(w) for w in work_weekdays)
    shift_min = _clock_to_min(shift_start)
    _clock_to_min(day_cutoff)

    def _cell(row, column):
        if column is None or index_of[column] >= len(row):
            return ""
        return row[index_of[column]].strip()

    n_rows = len(rows)
    dropped = {"missing": 0, "bad_time": 0, "bad_qty": 0, "non_positive": 0}
    parsed = []  # (ext_id, created, sku, qty, name, carrier, family)
    all_midnight = True
    date_like = False
    for row in rows:
        ext_id = _cell(row, order_col)
        sku = _cell(row, sku_col)
        if not ext_id or not sku:
            dropped["missing"] += 1
            continue
        if isinstance(created_col, list):
            bits = [_cell(row, column) for column in created_col]
            created_text = " ".join(b for b in bits if b)
        else:
            created_text = _cell(row, created_col)
        if _ISO_RE.match(created_text) or _SLASH_RE.match(created_text):
            date_like = True
        try:
            created = _parse_created(created_text, date_format)
        except ValueError:
            dropped["bad_time"] += 1
            continue
        if (created.hour, created.minute, created.second) != (0, 0, 0):
            all_midnight = False
        if qty_col is None:
            qty = 1
        else:
            qty_text = _cell(row, qty_col)
            if qty_text == "":
                qty = 1
            else:
                try:
                    qty = int(float(qty_text))
                    if float(qty_text) != qty:
                        raise ValueError("fractional qty")
                except (TypeError, ValueError):
                    dropped["bad_qty"] += 1
                    continue
                if qty <= 0:
                    dropped["non_positive"] += 1
                    continue
        parsed.append((ext_id, created, sku, qty,
                       _cell(row, name_col), _cell(row, carrier_col),
                       _cell(row, family_col)))
    n_rows_used = len(parsed)

    demand_rows = [{"ext_id": ext_id, "created_at": created,
                    "sku": sku, "qty": qty}
                   for ext_id, created, sku, qty, _, _, _ in parsed]
    picked = _demand.assign_picking_days(
        demand_rows, weekdays, shift_start, day_cutoff)
    open_days = list(picked["open_days"])
    n_usable = sum(len(picked["days"][d]) for d in open_days)
    n_busy_days = sum(1 for d in open_days if picked["days"][d])
    if (not open_days or n_usable < min_orders
            or n_busy_days < min_open_days):
        n_late, n_off = _unplaced_counts(demand_rows, picked, open_days)
        cause, sentence = _refusal_parts(
            n_rows, len({row["ext_id"] for row in demand_rows}), n_usable,
            n_busy_days, dropped, bool(open_days), min_orders, min_open_days,
            n_late, n_off, dropped["bad_time"] > 0 and not date_like)
        raise OrderFileError(sentence, cause)
    if min_floor > 1:
        day_sizes = sorted(len(picked["days"][d]) for d in open_days
                           if picked["days"][d])
        if _demand._csv_day_floor(
                {d: picked["days"][d] for d in open_days}) < min_floor:
            mid = len(day_sizes) // 2
            raise OrderFileError(_few_per_day_sentence(
                day_sizes[mid] if len(day_sizes) % 2
                else (day_sizes[mid - 1] + day_sizes[mid]) / 2.0), "few")

    # SKU rank on the early pool only (section 1.6 rank basis).
    if len(open_days) < 10:
        early_days = list(open_days)
        late_days = list(open_days)
        held_out_kind = "resampled_same"
    else:
        cut = math.floor(0.6 * len(open_days))
        early_days = open_days[:cut]
        late_days = open_days[cut:]
        held_out_kind = "resampled_late"
    early_set = set(early_days)
    line_counts: Counter = Counter()
    for day_key in early_days:
        for order in picked["days"][day_key]:
            for sku, _qty in order["lines"]:
                line_counts[sku] += 1
    ranked = sorted(line_counts, key=lambda s: (-line_counts[s], s))
    sku_index = {sku: pos for pos, sku in enumerate(ranked)}
    for order_lists in picked["days"].values():
        for order in order_lists:
            for sku, _qty in order["lines"]:
                if sku not in sku_index:  # late-pool-only sku: append by code
                    sku_index[sku] = len(sku_index)
    codes = sorted(sku_index, key=lambda s: (sku_index[s], s))

    names: dict = {}
    for _ext, _created, sku, _qty, name, _car, _fam in parsed:
        if name:
            names.setdefault(sku, Counter())[name] += 1
    families: dict = {}
    for _ext, _created, sku, _qty, _name, _car, family in parsed:
        if family:
            families.setdefault(sku, Counter())[family] += 1
    carriers: dict = {}
    for ext, _created, _sku, _qty, _name, carrier, _fam in parsed:
        if carrier:
            carriers.setdefault(ext, Counter())[carrier] += 1
    carrier_of = {ext: counts.most_common(1)[0][0]
                  for ext, counts in carriers.items()}

    catalog_items = []
    for sku in codes:
        if names.get(sku):
            label = names[sku].most_common(1)[0][0]
        else:
            label = sku
        family = families[sku].most_common(1)[0][0] if families.get(sku) else "OTHER"
        catalog_items.append({"sku": sku_index[sku], "code": sku,
                              "name": _sentence_case(label),
                              "family": family, "family_index": 0,
                              "supplier": None,
                              "lines": line_counts.get(sku, 0),
                              "units": 0, "arrival": 0})
    fam_names = sorted({item["family"] for item in catalog_items})
    if len(fam_names) < 1:
        fam_names = ["OTHER"]
    for item in catalog_items:
        item["family_index"] = fam_names.index(item["family"])
    for pos, sku in enumerate(
            sorted(sku_index, key=lambda s: sku_index[s])):
        pass
    arrival_rank = sorted(codes)
    for item in catalog_items:
        item["arrival"] = arrival_rank.index(item["code"])
    catalog_items.sort(key=lambda item: item["sku"])
    catalog = {"version": "opsr-catalog-1", "source": "csv",
               "n_sku": len(codes),
               "rank_basis": "early pool (%d days)" % len(early_days),
               "families": fam_names, "items": catalog_items}

    days: dict = {}
    merged_total = 0
    capped_total = 0
    order_sizes = []
    unit_qtys = []
    hour_counts: Counter = Counter()
    backlog_orders = 0
    total_orders = 0
    for day_key in open_days:
        entries = []
        for order in picked["days"][day_key]:
            created = order["created"]
            midnight_min = float(created.hour * 60 + created.minute
                                 + created.second / 60.0)
            hour_counts[created.hour] += 1
            if created.hour * 60 + created.minute < shift_min:
                backlog_orders += 1
            merged: dict = {}
            for sku, qty in order["lines"]:
                merged[sku_index[sku]] = merged.get(sku_index[sku], 0) + qty
            merged_total += len(order["lines"]) - len(merged)
            entry_rows = []
            for sku, qty in order["lines"]:
                entry_rows.append([sku_index[sku], qty])
            entry_rows.sort()
            merged_sizes = []
            for index, qty in merged.items():
                if qty > 12:
                    capped_total += 1
                merged_sizes.append(qty)
                unit_qtys.append(min(12, qty))
            order_sizes.append(len(merged))
            entries.append([order["ext_id"], midnight_min, entry_rows])
            total_orders += 1
        entries.sort(key=lambda e: (e[1], e[0]))
        days[day_key] = entries

    sizes_sorted = sorted(order_sizes)
    stats = {
        "n_rows": n_rows,
        "n_rows_used": n_rows_used,
        "dropped": dict(dropped),
        "n_orders": total_orders,
        "n_sku": len(codes),
        "date_min": open_days[0] if open_days else None,
        "date_max": open_days[-1] if open_days else None,
        "open_days": len(open_days),
        "n_early": len(early_days),
        "n_late": len(late_days),
        "held_out_kind": held_out_kind,
        "orders_per_day": round(total_orders / len(open_days), 2) if open_days else 0.0,
        "lines_per_order": {
            "mean": round(sum(order_sizes) / len(order_sizes), 2) if order_sizes else 0.0,
            "median": _quantile(sizes_sorted, 0.5) if sizes_sorted else 0.0,
            "p90": _quantile(sizes_sorted, 0.9) if sizes_sorted else 0.0,
            "max": max(order_sizes) if order_sizes else 0,
        },
        "units_per_line": round(sum(unit_qtys) / len(unit_qtys), 2) if unit_qtys else 0.0,
        "top20_share": _top20_share(line_counts),
        "busiest_hour": min(hour_counts, key=lambda h: (-hour_counts[h], h))
        if hour_counts else 0,
        "backlog_share": round(backlog_orders / total_orders, 4) if total_orders else 0.0,
        "merged_duplicate_lines": merged_total,
        "qty_capped_lines": capped_total,
        "no_times": bool(parsed) and all_midnight,
    }

    upload_id = hashlib.sha256(data).hexdigest()[:16]
    source_id = _cache_key(upload_id, mapping, date_format, weekdays,
                           shift_start, day_cutoff)
    source = {"kind": "csv", "days": days,
              "pools": {"early": early_days, "late": late_days},
              "held_out_kind": held_out_kind,
              "n_late_days": len(late_days),
              "catalog": catalog, "carrier_of": carrier_of}
    with _CACHE_LOCK:
        _CACHE[source_id] = source
    _save_sidecar(source_id, upload_id, mapping, date_format, weekdays,
                  shift_start, day_cutoff)
    catalog_top = [{"code": item["code"], "name": item["name"],
                    "lines": item["lines"]}
                   for item in catalog_items[:20]]
    return {"source_id": source_id, "stats": stats, "catalog_top": catalog_top}


def _top20_share(line_counts: Counter) -> float:
    if not line_counts:
        return 0.0
    counts = sorted(line_counts.values(), reverse=True)
    top = max(1, math.ceil(0.2 * len(counts)))
    total = sum(counts)
    return round(sum(counts[:top]) / total, 4) if total else 0.0


def _save_sidecar(source_id, upload_id, mapping, date_format, weekdays,
                  shift_start, day_cutoff) -> None:
    try:
        directory = _uploads_dir()
        directory.mkdir(parents=True, exist_ok=True)
        name = "src_%s.json" % hashlib.sha256(
            source_id.encode("utf-8")).hexdigest()[:16]
        payload = {"csv_id": source_id, "upload_id": upload_id,
                   "mapping": mapping, "date_format": date_format,
                   "work_weekdays": list(weekdays),
                   "shift_start": shift_start, "day_cutoff": day_cutoff}
        (directory / name).write_text(json.dumps(payload, sort_keys=True),
                                      encoding="utf-8")
    except OSError:
        pass


def get_source(csv_id: str) -> dict:
    """Return the cached replay source for ``csv_id`` (section 1.6)."""
    with _CACHE_LOCK:
        if csv_id in _CACHE:
            return _CACHE[csv_id]
    directory = _uploads_dir()
    if directory.is_dir():
        for path in sorted(directory.glob("src_*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if payload.get("csv_id") != csv_id:
                continue
            upload_path = directory / ("%s.csv" % payload["upload_id"])
            try:
                data = upload_path.read_bytes()
            except OSError:
                continue
            result = load_order_csv(
                data, payload["mapping"], payload.get("date_format", "iso"),
                tuple(payload.get("work_weekdays", (0, 1, 2, 3, 4))),
                payload.get("shift_start", "07:00"),
                payload.get("day_cutoff", "15:00"), fix_headers=True)
            if result["source_id"] == csv_id:
                with _CACHE_LOCK:
                    return _CACHE[csv_id]
    raise LookupError("unknown csv_id: %r" % (csv_id,))


def get_catalog(csv_id: str) -> dict:
    """Catalog ``opsr-catalog-1`` for a loaded CSV source."""
    return dict(get_source(csv_id)["catalog"])


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------

def route_upload(req) -> tuple:
    """Store a raw order CSV; reply with the sniff and mapping guess."""
    raw = req.raw or b""
    if len(raw) > MAX_UPLOAD_BYTES:
        return (413, {"error": "file too large"})
    if not raw:
        raise ValueError("empty upload")
    upload_id = hashlib.sha256(raw).hexdigest()[:16]
    directory = _uploads_dir()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / ("%s.csv" % upload_id)
    if not target.is_file():
        target.write_bytes(raw)
    sniff = sniff_order_csv(raw)
    columns = muse_column_view(sniff)
    guess = guess_mapping([col["name"] for col in columns])
    reply = {"upload_id": upload_id, "bytes": len(raw),
             "n_rows": sniff["n_rows"], "columns": columns,
             "date_format": sniff["date_format"],
             "date_example": sniff.get("date_example"), "guess": guess}
    if sniff.get("header_note"):
        reply["header_note"] = sniff["header_note"]
    return (200, reply)


def _small_file_warning(source) -> str:
    """One sentence when the file is so small that its test days will have
    only a few orders."""
    from opsr.dc import demand as _demand  # lazy: avoids an import cycle

    days = source.get("days", {})
    floor = _demand._csv_day_floor(days)
    if floor >= WARN_FLOOR:
        return ""
    n_orders = sum(len(v) for v in days.values())
    n_days = sum(1 for v in days.values() if v)
    return ("This is a small file (%d orders over %d days): test days will "
            "have as few as %s, so results will be noisy."
            % (n_orders, n_days, _plural(floor, "order")))


def route_load(req) -> tuple:
    """Map an uploaded CSV into a replay source; reply with stats."""
    body = req.json or {}
    upload_id = body.get("upload_id", "")
    if not re.fullmatch(r"[0-9a-f]{16}", str(upload_id or "")):
        raise ValueError("bad upload_id")
    mapping = body.get("mapping")
    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("mapping must be a non-empty object")
    date_format = body.get("date_format", "iso")
    weekdays = tuple(body.get("work_weekdays", (0, 1, 2, 3, 4)))
    shift_start = body.get("shift_start", "07:00")
    day_cutoff = body.get("day_cutoff", "15:00")
    target = _uploads_dir() / ("%s.csv" % upload_id)
    if not target.is_file():
        raise LookupError("unknown upload: %s" % upload_id)
    try:
        result = load_order_csv(target.read_bytes(), mapping, date_format,
                                weekdays, shift_start, day_cutoff,
                                min_orders=MIN_ORDERS,
                                min_open_days=MIN_OPEN_DAYS,
                                min_floor=MIN_FLOOR, fix_headers=True)
    except OrderFileError as exc:
        if not body.get("explain"):
            raise
        # The door asks to be told why, so it can offer the fix as a button.
        return (400, {"error": str(exc), "cause": exc.cause})
    source = get_source(result["source_id"])
    catalog = source["catalog"]
    top = [{"code": item["code"], "name": item["name"],
            "lines": item["lines"]} for item in catalog["items"][:20]]
    reply = {"csv_id": result["source_id"], "stats": result["stats"],
             "catalog": {"n_sku": catalog["n_sku"], "top": top}}
    warning = _small_file_warning(source)
    if warning:
        reply["warning"] = warning
    return (200, reply)

