"""Site-profile calibration from real order, roster, equipment and WMS data.

All functions are standard-library only. The profile dict is JSON-safe
(all keys are strings; datetimes are ISO strings) and is consumed via
``make_dc_scenario(DCScenarioSpec(..., overrides={"site_profile": profile}))``.

SITE PROFILE FORMAT (``version == "site-profile-1"``):

Top-level keys mirror ``DC_BASE`` names in ``opsr/dc/scenarios.py`` wherever
they overlap, so ``make_dc_scenario`` copies every top-level key that names a
``DC_BASE`` field out of ``overrides={"site_profile": profile}``
(``daily_volume``, ``hourly_profile``, ``express_share``, ``absence_p``,
``zipf_exponent``, ``slot_capacity``, ``slot_min``, ``station_mtbf``,
``station_mttr``, ``conveyor_mtbf``, ``conveyor_mttr``, the ``pick_*``/``pack_*``
handling times, and any other ``DC_BASE``-named key a future profile carries;
non-``DC_BASE`` keys are kept here for audit / validation). Every value is
JSON-safe.

- ``version``: format tag (``"site-profile-1"``).
- ``source``: free text describing the training data and cut date.
- ``train_from`` / ``train_until``: ISO timestamps bounding training rows
  (``train_until`` is exclusive: rows with ``created_at < train_until``).
- ``daily_volume``: float, observed mean distinct orders per calendar day
  (zero-filled across the span). The scenario multiplies this by
  ``demand_multiplier`` to reach its target volume.
- ``hourly_profile``: 8 multiplicative rate factors for the shift hours
  06:00-07:00 .. 13:00 onwards (mean 1.0; the last bin covers 13:00-13:30
  in the arrival stream). Only orders arriving in 06:00-14:00 shape it.
- ``express_share``: float share of express orders (0.25 default when the
  input has no service column).
- ``absence_p``: float share of roster records with present == 0 (0.05
  default without roster data).
- ``zipf_exponent``: float catalogue skew for the scenario's Zipf sampler:
  the exponent whose Zipf(2000) catalogue reproduces the observed top-20 %
  share (1.0 fallback when nothing can be estimated). The raw log-log OLS
  slope lives in ``sku_popularity.zipf_exponent_ols`` for reference.
- ``station_mtbf`` / ``station_mttr``: pack-station MTBF / mean repair
  minutes (defaults 2400 / 40 without equipment data).
- ``conveyor_mtbf`` / ``conveyor_mttr``: conveyor MTBF / mean repair minutes
  (defaults 7200 / 60).
- ``pick_line_min`` / ``pick_unit_min``: least-squares pick handling slopes
  (defaults 0.15 / 0.05). ``pick_intercept_min`` / ``pick_distance_coef``
  are reported alongside; the scenario builder does not consume them yet.
- ``pack_base_min`` / ``pack_line_min`` / ``pack_unit_min``: least-squares
  pack coefficients (defaults 0.6 / 0.12 / 0.04); not consumed by the
  scenario builder yet.
- ``volume_detail``: ``{"sd_orders_per_day", "n_days", "weekday_factor"``
  (keys ``"0"``..``"6"`` Mon..Sun, mean 1.0), ``"seasonal_factor"`` (keys
  ``"1"``..``"12"`` Jan..Dec, month mean / overall mean, 1.0 for months never
  seen in training), ``"seasonal_detail"`` (per-month ``{"mean", "n_days"}``),
  ``"date_min"``/``"date_max"`` (ISO dates), ``"target_daily_volume"``
  (None = use observed)``}``. The top level carries a copy of
  ``seasonal_factor`` under the same name so ``volume_for_date`` can use it.
- ``volume_for_date(profile, day)`` = ``daily_volume``
  x ``weekday_factor[dow]`` x ``seasonal_factor[month]``: the predicted orders
  for one calendar date (weekday handles the weekly cycle, the seasonal index
  the pre-Christmas-style annual ramp; the forecast month's factor comes from
  that month in the training history, i.e. the prior year when forecasting
  forward).
- ``hourly_detail``: ``{"labels", "hourly_24"`` (24 shares summing to 1),
  ``"in_window_share"`` (fraction of orders inside 06:00-14:00)``}``.
- ``lines_per_order``: empirical pmf over capped line counts (keys are
  strings ``"1"``..``"10"``, ``cap`` is 10; mass above the cap folds into
  ``"10"``), plus ``mean``/``median``/``p90`` (capped) and
  ``frac_orders_gt_cap`` (tail share, for wholesale-like data).
- ``units_per_line``: empirical pmf over per-line quantities (string keys),
  plus ``mean``. Quantities are capped at 12 (piece-pick units assumption).
- ``sku_popularity``: ``n_skus``, ``total_lines``, ``counts`` (sku -> line
  count), ``top20_share`` (share of lines from the top 20% of SKUs).
- ``service_detail``: ``{"express_share", "source"}`` (``"data"``/``"default"``).
- ``absence_detail``: ``{"rate", "n_records", "source"}``.
- ``equipment_detail``: ``{"by_type": {type -> {"mtbf_min"`` (total observed
  span / failures, exponential MLE), ``"mttr_mean_min"``, ``"mttr_sigma"``
  (sd of log-durations), ``"mttr_mu"``, ``"n_failures"``,
  ``"estimated"`` (False when falling back to defaults)``}``,
  ``"pack_station"``, ``"conveyor"`` (aliases)``}``.
- ``pick_pack_detail``: ``{"source"`` (``"default"``/``"fitted"``),
  ``"n_pick"``/``"n_pack"`` (task counts behind the fit)``}``.
- ``scaling_note``: how volume scaling works (shapes kept, rate scaled).

Volume scaling: the profile keeps the data's shapes (hourly/weekday/lines/
units/sku mix); the scenario scales the rate to its target via
``scenario_overrides_from_profile`` (``demand_multiplier =
target / daily_volume``).
"""

import csv
import math
import random
from datetime import date, datetime, timedelta

PROFILE_VERSION = "site-profile-1"
TOLERANCE = 0.15  # acceptance band for validate_profile (SPEC_DC 9, r4 practice)

SHIFT_HOURS = list(range(6, 14))  # 06:00-14:00 -> 8 hourly bins
HOURLY_LABELS = ["%02d:00-%02d:00" % (h, h + 1) for h in SHIFT_HOURS]
LINES_CAP = 10
QTY_CAP = 12

DC_DEFAULTS = {
    "pick_line_min": 0.15,
    "pick_unit_min": 0.05,
    "pack_base_min": 0.6,
    "pack_line_min": 0.12,
    "pack_unit_min": 0.04,
    "express_share": 0.25,
    "absence_p": 0.05,
    "mtbf_pack_min": 2400.0,
    "mttr_pack_mean_min": 40.0,
    "mtbf_conv_min": 7200.0,
    "mttr_conv_mean_min": 60.0,
    "mttr_sigma": 0.5,
}

# ---------------------------------------------------------------------------
# parsing helpers
# ---------------------------------------------------------------------------

def _parse_dt(value):
    """Parse an ISO timestamp / date / datetime to a naive datetime."""
    if value is None:
        raise ValueError("missing timestamp")
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    text = str(value).strip()
    if not text:
        raise ValueError("missing timestamp")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.strptime(text, "%Y-%m-%d")
        except ValueError:
            raise ValueError("unparseable timestamp: %r" % (value,))
    if parsed.tzinfo is not None:
        parsed = parsed.replace(tzinfo=None)
    return parsed


def _parse_date(value):
    return _parse_dt(value).date()


def _parse_int(value, field):
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        raise ValueError("bad integer for %s: %r" % (field, value))


def _parse_float(value, field):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("bad number for %s: %r" % (field, value))


def _mean(values):
    values = list(values)
    if not values:
        return 0.0
    return sum(values) / len(values)


def _sd(values):
    values = list(values)
    if len(values) < 2:
        return 0.0
    mu = _mean(values)
    return math.sqrt(sum((v - mu) ** 2 for v in values) / len(values))


def _quantile(sorted_values, q):
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    pos = q * (len(sorted_values) - 1)
    low = int(math.floor(pos))
    high = int(math.ceil(pos))
    if low == high:
        return float(sorted_values[low])
    frac = pos - low
    return sorted_values[low] * (1 - frac) + sorted_values[high] * frac


def _as_rows(source, reader):
    """Accept a path or an iterable of dicts; always return a list of dicts."""
    if isinstance(source, (str, bytes)) or hasattr(source, "__fspath__"):
        return reader(str(source))
    return list(source)


def _resolve_bound(value, name):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return _parse_dt(str(value).strip())

# ---------------------------------------------------------------------------
# CSV readers for the canonical inputs (SPEC_DC 9)
# ---------------------------------------------------------------------------

def iter_order_lines(path):
    """Stream ``order_lines.csv`` rows as dicts (for ~1M-row files)."""
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        _require_columns(reader.fieldnames, ("order_id", "created_at", "sku", "qty"),
                         "order_lines.csv")
        for raw in reader:
            if not raw or all((v is None or str(v).strip() == "")
                              for v in raw.values()):
                continue  # blank line
            try:
                order_id = str(raw["order_id"]).strip()
                sku = str(raw["sku"]).strip()
                created_at = _parse_dt(raw["created_at"])
                qty = _parse_int(raw["qty"], "qty")
            except (ValueError, KeyError, TypeError):
                continue  # untrusted data: skip malformed rows
            if not order_id or not sku:
                continue
            row = {"order_id": order_id, "created_at": created_at,
                   "sku": sku, "qty": qty}
            service = (raw.get("service") or "").strip().lower() or None
            if service:
                row["service"] = service
            carrier = (raw.get("carrier") or "").strip() or None
            if carrier:
                row["carrier"] = carrier
            yield row


def read_order_lines(path):
    """Load ``order_lines.csv`` fully (small files; stream otherwise)."""
    return list(iter_order_lines(path))


def read_roster(path):
    """Load ``roster.csv``: date, worker_id, skills, present, [speed]."""
    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        _require_columns(reader.fieldnames, ("date", "worker_id", "skills", "present"),
                         "roster.csv")
        for raw in reader:
            if not raw or all((v is None or str(v).strip() == "")
                              for v in raw.values()):
                continue
            try:
                day = _parse_date(raw["date"])
                worker_id = str(raw["worker_id"]).strip()
                skills = str(raw["skills"]).strip()
                present = _parse_present(raw["present"])
            except (ValueError, KeyError, TypeError):
                continue
            if not worker_id:
                continue
            row = {"date": day, "worker_id": worker_id, "skills": skills,
                   "present": present}
            if raw.get("speed") not in (None, ""):
                try:
                    row["speed"] = _parse_float(raw["speed"], "speed")
                except ValueError:
                    pass
            rows.append(row)
    return rows


def read_equipment_events(path):
    """Load ``equipment_events.csv``: equipment_id, type, down_start, down_end."""
    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        _require_columns(reader.fieldnames,
                         ("equipment_id", "type", "down_start", "down_end"),
                         "equipment_events.csv")
        for raw in reader:
            if not raw or all((v is None or str(v).strip() == "")
                              for v in raw.values()):
                continue
            try:
                start = _parse_dt(raw["down_start"])
                end = _parse_dt(raw["down_end"])
                equipment_id = str(raw["equipment_id"]).strip()
                kind = str(raw["type"]).strip()
            except (ValueError, KeyError, TypeError):
                continue
            if not equipment_id or end <= start:
                continue
            rows.append({"equipment_id": equipment_id, "type": kind,
                         "down_start": start, "down_end": end})
    return rows


def read_wms_tasks(path):
    """Load ``wms_tasks.csv``: task_type, worker_id, start, end, lines, ..."""
    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        _require_columns(reader.fieldnames,
                         ("task_type", "worker_id", "start", "end", "lines",
                          "units", "distance_m"), "wms_tasks.csv")
        for raw in reader:
            if not raw or all((v is None or str(v).strip() == "")
                              for v in raw.values()):
                continue
            try:
                task = _parse_task_row(raw)
            except (ValueError, KeyError, TypeError):
                continue
            rows.append(task)
    return rows


def _require_columns(fieldnames, required, label):
    missing = [c for c in required if not fieldnames or c not in fieldnames]
    if missing:
        raise ValueError("%s is missing columns: %s" % (label, ", ".join(missing)))


def _parse_present(value):
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "y", "present"):
        return 1
    if text in ("0", "false", "no", "n", "absent"):
        return 0
    return _parse_int(value, "present")


def _parse_task_moment(value):
    """Task start/end are shift minutes (float) or ISO timestamps."""
    try:
        return _parse_float(value, "start/end")
    except ValueError:
        return None  # resolved against the pair below


def _parse_task_row(raw):
    task_type = str(raw["task_type"]).strip().lower()
    if task_type not in ("pick", "pack", "replenish"):
        raise ValueError("unknown task_type: %r" % (raw["task_type"],))
    start_raw, end_raw = raw["start"], raw["end"]
    start = _parse_task_moment(start_raw)
    end = _parse_task_moment(end_raw)
    if start is None or end is None:
        start_dt, end_dt = _parse_dt(start_raw), _parse_dt(end_raw)
        start = 0.0
        end = (end_dt - start_dt).total_seconds() / 60.0
    duration = end - start
    if duration <= 0:
        raise ValueError("non-positive task duration")
    lines = _parse_int(raw["lines"], "lines")
    units = _parse_int(raw["units"], "units")
    distance = _parse_float(raw.get("distance_m") or 0.0, "distance_m")
    if lines < 0 or units < 0 or distance < 0:
        raise ValueError("negative task measure")
    return {"task_type": task_type,
            "worker_id": str(raw["worker_id"]).strip(),
            "start": start, "end": end, "duration_min": duration,
            "lines": lines, "units": units, "distance_m": distance}

# ---------------------------------------------------------------------------
# least squares (normal equations + Gauss-Jordan; stdlib only)
# ---------------------------------------------------------------------------

def _ols(x_rows, y):
    """Fit y ~= X b. Returns (coeffs, r_squared)."""
    n = len(x_rows)
    p = len(x_rows[0])
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for i in range(n):
        row = x_rows[i]
        yi = y[i]
        for a in range(p):
            xty[a] += row[a] * yi
            for b in range(a, p):
                xtx[a][b] += row[a] * row[b]
    for a in range(p):
        for b in range(a):
            xtx[a][b] = xtx[b][a]
    # augment and eliminate with partial pivoting
    aug = [xtx[a] + [xty[a]] for a in range(p)]
    for col in range(p):
        pivot = max(range(col, p), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) < 1e-12:
            raise ValueError("singular regression matrix")
        aug[col], aug[pivot] = aug[pivot], aug[col]
        scale = aug[col][col]
        aug[col] = [v / scale for v in aug[col]]
        for r in range(p):
            if r != col and aug[r][col] != 0.0:
                factor = aug[r][col]
                aug[r] = [rv - factor * cv for rv, cv in zip(aug[r], aug[col])]
    coeffs = [aug[a][p] for a in range(p)]
    y_mean = _mean(y)
    ss_tot = sum((v - y_mean) ** 2 for v in y)
    ss_res = sum((y[i] - sum(x_rows[i][a] * coeffs[a] for a in range(p))) ** 2
                 for i in range(n))
    r_squared = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return coeffs, r_squared


def _fit_lognormal(durations):
    """Lognormal MTTR fit: (mu, sigma, arithmetic mean) of durations."""
    logs = [math.log(d) for d in durations if d > 0]
    if not logs:
        raise ValueError("no positive durations")
    mu = _mean(logs)
    sigma = _sd(logs) if len(logs) > 1 else 0.0
    return mu, sigma, math.exp(mu + 0.5 * sigma * sigma)

# ---------------------------------------------------------------------------
# demand statistics (single pass; shared by fit and validate)
# ---------------------------------------------------------------------------

def _demand_stats(order_lines):
    """Aggregate order lines into demand statistics in one pass."""
    orders = {}  # order_id -> [created_min, n_lines, service]
    sku_counts = {}
    units_hist = {}
    total_lines = 0
    for row in order_lines:
        created = row["created_at"]
        if isinstance(created, str):
            created = _parse_dt(created)
        qty = row.get("qty", 1)
        try:
            qty = int(qty)
        except (TypeError, ValueError):
            qty = 1
        if qty < 1:
            continue
        entry = orders.get(row["order_id"])
        if entry is None:
            orders[row["order_id"]] = [created, 1, (row.get("service") or "").lower()]
        else:
            if created < entry[0]:
                entry[0] = created
            entry[1] += 1
            if not entry[2] and row.get("service"):
                entry[2] = str(row["service"]).lower()
        sku_counts[row["sku"]] = sku_counts.get(row["sku"], 0) + 1
        capped_qty = min(qty, QTY_CAP)
        units_hist[str(capped_qty)] = units_hist.get(str(capped_qty), 0) + 1
        total_lines += 1
    if not orders:
        raise ValueError("no usable order lines")
    return {"orders": orders, "sku_counts": sku_counts,
            "total_lines": total_lines, "units_hist": units_hist}


def _daily_volume(order_created):
    dates = sorted(d.date() for d in order_created)
    start, end = dates[0], dates[-1]
    counts = {}
    for d in order_created:
        day = d.date()
        counts[day] = counts.get(day, 0) + 1
    span_days = (end - start).days + 1
    per_day = []
    weekday_totals = {i: [] for i in range(7)}
    for offset in range(span_days):
        day = start + timedelta(days=offset)
        count = counts.get(day, 0)
        per_day.append(count)
        weekday_totals[day.weekday()].append(count)
    overall = _mean(per_day)
    factors = {}
    for i in range(7):
        bucket = weekday_totals[i]
        factors[str(i)] = (_mean(bucket) / overall) if bucket and overall > 0 else 1.0
    return {"per_day": per_day, "mean": overall, "sd": _sd(per_day),
            "n_days": span_days, "weekday_factor": factors,
            "date_min": start.isoformat(), "date_max": end.isoformat()}


def _seasonal_index(order_created, overall_mean):
    """Month-of-year seasonal index from zero-filled training daily counts.

    ``factor[m]`` = mean daily orders over the training-span days falling in
    month m (zero-filled, pooled across years) divided by the overall mean
    daily orders; 1.0 for months never seen in training (short histories).
    The day-weighted mean of the factors over the training span is 1.0 by
    construction. Because training ends before any forecast date, the factor
    for a forecast month comes from that month in earlier year(s) -- e.g.
    October/November 2010 when forecasting October/November 2011 -- which is
    what lets the pre-Christmas ramp carry forward. Month-of-year (rather
    than week-of-year) is used: 12 factors stay stable on ~2 years of retail
    history, while 52 weekly factors would be noisy and would overfit year-
    specific calendar shifts (Easter, bank holidays).
    """
    counts = {}
    for created in order_created:
        day = created.date() if isinstance(created, datetime) else _parse_date(created)
        counts[day] = counts.get(day, 0) + 1
    factor = {str(m): 1.0 for m in range(1, 13)}
    monthly_mean = {str(m): 0.0 for m in range(1, 13)}
    n_days = {str(m): 0 for m in range(1, 13)}
    if not counts:
        return {"factor": factor, "monthly_mean": monthly_mean, "n_days": n_days}
    start, end = min(counts), max(counts)
    month_days = {m: [] for m in range(1, 13)}
    cursor = start
    while cursor <= end:
        month_days[cursor.month].append(counts.get(cursor, 0))
        cursor += timedelta(days=1)
    for m in range(1, 13):
        days = month_days[m]
        n_days[str(m)] = len(days)
        if not days:
            continue
        mu_month = _mean(days)
        monthly_mean[str(m)] = mu_month
        if overall_mean and overall_mean > 0:
            factor[str(m)] = mu_month / overall_mean
        else:
            factor[str(m)] = 1.0
    return {"factor": factor, "monthly_mean": monthly_mean, "n_days": n_days}


def volume_for_date(profile, day):
    """Predict orders for one calendar date.

    Formula: ``daily_volume x weekday_factor[dow] x seasonal_factor[month]``,
    where ``daily_volume`` is the profile's observed mean orders/day,
    ``weekday_factor`` the day-of-week multiplier (``"0"``..``"6"`` Mon..Sun)
    and ``seasonal_factor`` the month-of-year multiplier (``"1"``..``"12"``).
    Missing factors (e.g. profiles fitted before seasonality existed) default
    to 1.0. ``day`` accepts a date, datetime or ISO string.
    """
    if isinstance(day, datetime):
        day = day.date()
    elif isinstance(day, str):
        day = _parse_date(day)
    base = float(profile.get("daily_volume", 0.0))
    detail = profile.get("volume_detail", {}) or {}
    weekday = detail.get("weekday_factor", {}) or {}
    seasonal = profile.get("seasonal_factor", None)
    if not isinstance(seasonal, dict):
        seasonal = detail.get("seasonal_factor", {}) or {}
    weekday_f = float(weekday.get(str(day.weekday()), 1.0))
    seasonal_f = float(seasonal.get(str(day.month), 1.0))
    return base * weekday_f * seasonal_f


def _hourly_profiles(order_created):
    in_window = [0] * len(SHIFT_HOURS)
    full = [0] * 24
    n_window = 0
    for created in order_created:
        full[created.hour] += 1
        if 6 <= created.hour < 14:
            in_window[created.hour - 6] += 1
            n_window += 1
    if n_window:
        profile = [(c / n_window) * len(SHIFT_HOURS) for c in in_window]
    else:
        profile = [1.0] * len(SHIFT_HOURS)
    total = sum(full)
    share24 = [c / total for c in full] if total else [0.0] * 24
    return profile, share24, (n_window / total if total else 0.0)


def _lines_units_pmfs(orders):
    line_counts = [entry[1] for entry in orders.values()]
    capped = [min(n, LINES_CAP) for n in line_counts]
    pmf = {}
    for n in capped:
        pmf[str(n)] = pmf.get(str(n), 0.0) + 1.0
    for key in pmf:
        pmf[key] /= len(capped)
    ordered = sorted(capped)
    gt_cap = sum(1 for n in line_counts if n > LINES_CAP) / len(line_counts)
    return ({"pmf": pmf, "mean": _mean(capped),
             "median": _quantile(ordered, 0.5), "p90": _quantile(ordered, 0.9),
             "cap": LINES_CAP, "frac_orders_gt_cap": gt_cap}, line_counts)


def _top20_share(sku_counts):
    counts = sorted(sku_counts.values(), reverse=True)
    total = sum(counts)
    if not counts or total <= 0:
        return 0.0, None, 1.0
    k = max(1, math.ceil(0.2 * len(counts)))
    share = sum(counts[:k]) / total
    try:
        logs = [math.log(c) for c in counts if c > 0]
        ranks = [math.log(r) for r in range(1, len(counts) + 1)
                 if counts[r - 1] > 0]
        coeffs, _r2 = _ols([[1.0, r] for r in ranks], logs)
        exponent_ols = -coeffs[1]
    except (ValueError, ZeroDivisionError):
        exponent_ols = None
    return share, exponent_ols, _zipf_for_share(share)


def _zipf_share_at_exponent(exponent, n=2000):
    """Top-20 % line share of a Zipf(exponent) catalogue with n SKUs."""
    k = max(1, math.ceil(0.2 * n))
    head = sum(float(i) ** -exponent for i in range(1, k + 1))
    tail = sum(float(i) ** -exponent for i in range(k + 1, n + 1))
    return head / (head + tail) if (head + tail) > 0 else 0.0


def _zipf_for_share(share, n=2000):
    """Exponent whose Zipf(n) catalogue reproduces the observed top-20 share.

    The scenario samples SKUs by Zipf, so this is the scenario-facing skew;
    the plain log-log OLS slope is descriptive of the full catalogue tail
    (including unit-count SKUs) and usually much steeper. Share-matching
    targets the SPEC default catalogue (n = 2000); small layouts trim the
    catalogue further (their documented behaviour) and realise a slightly
    lower share.
    """
    if share <= 0.2:
        return 0.0
    low, high = 0.0, 3.0
    for _ in range(40):
        mid = 0.5 * (low + high)
        if _zipf_share_at_exponent(mid, n) < share:
            low = mid
        else:
            high = mid
    return 0.5 * (low + high)

# ---------------------------------------------------------------------------
# fit_site_profile
# ---------------------------------------------------------------------------

def _canon_equipment_type(kind):
    text = str(kind).strip()
    low = text.lower()
    if low in ("c1", "conveyor", "conv") or "conveyor" in low:
        return "conveyor"
    if low.startswith("p") or "pack" in low or "station" in low:
        return "pack_station"
    return text or "unknown"


def _fit_equipment(events):
    by_type = {}
    if events:
        grouped = {}
        for event in events:
            key = _canon_equipment_type(event.get("type", ""))
            grouped.setdefault(key, []).append(event)
        for key, items in grouped.items():
            durations = [(e["down_end"] - e["down_start"]).total_seconds() / 60.0
                         for e in items
                         if e["down_end"] > e["down_start"]]
            durations = [d for d in durations if d > 0]
            starts = sorted(e["down_start"] for e in items)
            ends = sorted(e["down_end"] for e in items)
            span = (ends[-1] - starts[0]).total_seconds() / 60.0 if items else 0.0
            if durations and span > 0 and len(items) >= 2:
                mu, sigma, _ = _fit_lognormal(durations)
                by_type[key] = {
                    "mtbf_min": span / len(items),
                    "mttr_mean_min": _mean(durations),
                    "mttr_sigma": sigma, "mttr_mu": mu,
                    "n_failures": len(items), "estimated": True,
                }
            else:
                by_type[key] = dict(_default_equipment(key), n_failures=len(items),
                                    estimated=False)
    for key in ("pack_station", "conveyor"):
        if key not in by_type:
            by_type[key] = dict(_default_equipment(key), n_failures=0,
                                estimated=False)
    return by_type


def _default_equipment(key):
    if key == "conveyor":
        return {"mtbf_min": DC_DEFAULTS["mtbf_conv_min"],
                "mttr_mean_min": DC_DEFAULTS["mttr_conv_mean_min"],
                "mttr_sigma": DC_DEFAULTS["mttr_sigma"]}
    return {"mtbf_min": DC_DEFAULTS["mtbf_pack_min"],
            "mttr_mean_min": DC_DEFAULTS["mttr_pack_mean_min"],
            "mttr_sigma": DC_DEFAULTS["mttr_sigma"]}


def _fit_pick_pack(tasks):
    result = {"pick_line_min": DC_DEFAULTS["pick_line_min"],
              "pick_unit_min": DC_DEFAULTS["pick_unit_min"],
              "pick_intercept_min": 0.0,
              "pick_distance_coef": 1.0 / 60.0,
              "pack_base_min": DC_DEFAULTS["pack_base_min"],
              "pack_line_min": DC_DEFAULTS["pack_line_min"],
              "pack_unit_min": DC_DEFAULTS["pack_unit_min"],
              "source": "default", "n_pick": 0, "n_pack": 0}
    if not tasks:
        return result
    picks = [t for t in tasks if t.get("task_type") == "pick"]
    packs = [t for t in tasks if t.get("task_type") == "pack"]
    result["n_pick"] = len(picks)
    result["n_pack"] = len(packs)
    fitted = False
    if len(picks) >= 6:
        try:
            x = [[1.0, float(t["lines"]), float(t["units"]),
                  float(t.get("distance_m", 0.0))] for t in picks]
            y = [float(t["duration_min"]) for t in picks]
            (intercept, line, unit, dist), _ = _ols(x, y)
            result["pick_intercept_min"] = intercept
            result["pick_line_min"] = max(0.0, line)
            result["pick_unit_min"] = max(0.0, unit)
            result["pick_distance_coef"] = max(0.0, dist)
            fitted = True
        except ValueError:
            pass
    if len(packs) >= 4:
        try:
            x = [[1.0, float(t["lines"]), float(t["units"])] for t in packs]
            y = [float(t["duration_min"]) for t in packs]
            (base, line, unit), _ = _ols(x, y)
            result["pack_base_min"] = max(0.0, base)
            result["pack_line_min"] = max(0.0, line)
            result["pack_unit_min"] = max(0.0, unit)
            fitted = True
        except ValueError:
            pass
    if fitted:
        result["source"] = "fitted"
    return result


def fit_site_profile(order_lines, roster=None, equipment=None, tasks=None,
                     train_until=None, source=""):
    """Fit a JSON-safe site profile from canonical inputs.

    ``order_lines`` is an iterable of reader-style dicts (or a CSV path).
    Only rows with ``created_at < train_until`` are used when ``train_until``
    (datetime, date or ISO string) is given. ``roster`` / ``equipment`` /
    ``tasks`` each accept an iterable of dicts, a CSV path, or None (which
    falls back to the SPEC_DC 3 defaults for that block).
    """
    if order_lines is None:
        raise ValueError("order_lines is required")
    if isinstance(order_lines, (str, bytes)) or hasattr(order_lines, "__fspath__"):
        order_lines = iter_order_lines(str(order_lines))
    bound = _resolve_bound(train_until, "train_until")

    def _filtered():
        for row in order_lines:
            created = row["created_at"]
            if isinstance(created, str):
                created = _parse_dt(created)
            if bound is not None and created >= bound:
                continue
            yield dict(row, created_at=created)

    # single-pass demand aggregation (streaming-safe for ~1M rows)
    stats = _demand_stats(_filtered())
    orders = stats["orders"]
    created_list = [entry[0] for entry in orders.values()]
    daily = _daily_volume(created_list)
    seasonal = _seasonal_index(created_list, daily["mean"])
    hourly, hourly24, in_window = _hourly_profiles(created_list)
    lines_info, _ = _lines_units_pmfs(orders)
    units_hist = stats["units_hist"]
    units_total = sum(units_hist.values())
    units_pmf = {k: v / units_total for k, v in units_hist.items()}
    units_mean = sum(int(k) * v for k, v in units_pmf.items())
    share, exponent_ols, zipf = _top20_share(stats["sku_counts"])
    known = [e[2] for e in orders.values() if e[2]]
    if known:
        express = sum(1 for s in known if s == "express") / len(known)
        service_source = "data"
    else:
        express = DC_DEFAULTS["express_share"]
        service_source = "default"
    roster_rows = _as_rows(roster, read_roster) if roster is not None else []
    if roster_rows:
        absent = sum(1 for r in roster_rows if not r["present"])
        absence = {"rate": absent / len(roster_rows),
                   "n_records": len(roster_rows), "source": "data"}
    else:
        absence = {"rate": DC_DEFAULTS["absence_p"], "n_records": 0,
                   "source": "default"}
    equipment_rows = (_as_rows(equipment, read_equipment_events)
                      if equipment is not None else [])
    by_type = _fit_equipment(equipment_rows)
    if tasks is not None:
        if isinstance(tasks, (str, bytes)) or hasattr(tasks, "__fspath__"):
            task_rows = read_wms_tasks(str(tasks))
        else:
            task_rows = [dict(t) for t in tasks]
            for task in task_rows:
                if "duration_min" not in task:
                    task["duration_min"] = float(task["end"]) - float(task["start"])
    else:
        task_rows = []
    pick_pack = _fit_pick_pack(task_rows)
    pack_entry = by_type["pack_station"]
    conv_entry = by_type["conveyor"]
    if zipf is None:
        zipf = 1.0
    return {
        "version": PROFILE_VERSION,
        "source": source,
        "train_from": min(created_list).isoformat(),
        "train_until": bound.isoformat() if bound is not None else None,
        # -- flat scenario keys (mirror DC_BASE names) --
        "daily_volume": daily["mean"],
        "hourly_profile": hourly,
        "express_share": express,
        "absence_p": absence["rate"],
        "zipf_exponent": zipf,
        "station_mtbf": pack_entry["mtbf_min"],
        "station_mttr": pack_entry["mttr_mean_min"],
        "conveyor_mtbf": conv_entry["mtbf_min"],
        "conveyor_mttr": conv_entry["mttr_mean_min"],
        "pick_line_min": pick_pack["pick_line_min"],
        "pick_unit_min": pick_pack["pick_unit_min"],
        "pick_intercept_min": pick_pack["pick_intercept_min"],
        "pick_distance_coef": pick_pack["pick_distance_coef"],
        "pack_base_min": pick_pack["pack_base_min"],
        "pack_line_min": pick_pack["pack_line_min"],
        "pack_unit_min": pick_pack["pack_unit_min"],
        # -- audit / validation detail --
        "seasonal_factor": seasonal["factor"],
        "volume_detail": {
            "sd_orders_per_day": daily["sd"],
            "n_days": daily["n_days"],
            "weekday_factor": daily["weekday_factor"],
            "seasonal_factor": seasonal["factor"],
            "seasonal_detail": {"monthly_mean": seasonal["monthly_mean"],
                                "n_days": seasonal["n_days"]},
            "date_min": daily["date_min"],
            "date_max": daily["date_max"],
            "target_daily_volume": None,
        },
        "hourly_detail": {"labels": HOURLY_LABELS,
                          "hourly_24": hourly24,
                          "in_window_share": in_window},
        "lines_per_order": lines_info,
        "units_per_line": {"pmf": units_pmf, "mean": units_mean, "cap": QTY_CAP},
        "sku_popularity": {"n_skus": len(stats["sku_counts"]),
                           "total_lines": stats["total_lines"],
                           "counts": {str(k): int(v)
                                      for k, v in stats["sku_counts"].items()},
                           "top20_share": share,
                           "zipf_exponent_ols": exponent_ols},
        "service_detail": {"express_share": express, "source": service_source},
        "absence_detail": absence,
        "equipment_detail": {"by_type": by_type,
                             "pack_station": by_type["pack_station"],
                             "conveyor": by_type["conveyor"]},
        "pick_pack_detail": {"source": pick_pack["source"],
                             "n_pick": pick_pack["n_pick"],
                             "n_pack": pick_pack["n_pack"]},
        "scaling_note": ("Shapes (hourly/weekday/lines/units/sku mix) are kept "
                         "from the data; the scenario scales the rate to its "
                         "target volume via demand_multiplier = "
                         "target_daily_volume / daily_volume."),
    }

# ---------------------------------------------------------------------------
# validate_profile
# ---------------------------------------------------------------------------

def _rel_error(predicted, actual):
    if actual is None or actual == 0:
        if predicted in (None, 0):
            return 0.0
        return None  # undefined
    return (predicted - actual) / actual


def validate_profile(profile, order_lines, test_from, test_to, tolerance=TOLERANCE):
    """Compare a fitted profile against held-out order lines.

    ``test_from`` (inclusive) and ``test_to`` (exclusive) bound the holdout.
    The profile's expected demand statistics are compared with the actual
    holdout statistics: orders per day and lines per order and top-20 % share
    by relative error, the hourly profile by total-variation distance between
    the normalised distributions (robust to near-empty bins); each passes
    within ``+-tolerance``. The orders-per-day prediction applies
    ``volume_for_date`` to each test day (that day's weekday and month), so a
    seasonal ramp learned from the training history carries into the forecast.
    No simulator run is needed: the scenario
    consumes these demand statistics, so validating them *is* validating
    what the simulation will be fed. Returns a JSON-safe report dict.
    """
    start = _resolve_bound(test_from, "test_from")
    end = _resolve_bound(test_to, "test_to")
    if isinstance(order_lines, (str, bytes)) or hasattr(order_lines, "__fspath__"):
        order_lines = iter_order_lines(str(order_lines))

    def _in_window():
        for row in order_lines:
            created = row["created_at"]
            if isinstance(created, str):
                created = _parse_dt(created)
            if start is not None and created < start:
                continue
            if end is not None and created >= end:
                continue
            yield dict(row, created_at=created)

    stats = _demand_stats(_in_window())
    orders = stats["orders"]
    created_list = [entry[0] for entry in orders.values()]
    actual_daily = _daily_volume(created_list)
    actual_hourly, _, _ = _hourly_profiles(created_list)
    actual_lines, _ = _lines_units_pmfs(orders)
    actual_top20, _, _ = _top20_share(stats["sku_counts"])
    # predicted demand from the profile: each test day gets that day's
    # weekday and month via volume_for_date (base x weekday x seasonal).
    first = date.fromisoformat(actual_daily["date_min"])
    last = date.fromisoformat(actual_daily["date_max"])
    expected_days = []
    cursor = first
    while cursor <= last:
        expected_days.append(volume_for_date(profile, cursor))
        cursor += timedelta(days=1)
    predicted_daily = _mean(expected_days)
    predicted_hourly = list(profile["hourly_profile"])
    predicted_lines = profile["lines_per_order"]["mean"]
    predicted_top20 = profile["sku_popularity"]["top20_share"]
    hourly_errors = [_rel_error(p, a) for p, a in zip(predicted_hourly, actual_hourly)]
    # Total-variation distance between the normalised hourly distributions:
    # near-empty bins (e.g. 06:00 with ~0 orders) make max-relative-error
    # meaningless, while TV measures whether the shapes agree.
    pred_total = sum(predicted_hourly)
    act_total = sum(actual_hourly)
    if pred_total > 0 and act_total > 0:
        hourly_error = 0.5 * sum(abs(p / pred_total - a / act_total)
                                 for p, a in zip(predicted_hourly, actual_hourly))
    else:
        hourly_error = 0.0 if pred_total == act_total else 1.0
    metrics = {
        "orders_per_day": {
            "actual": actual_daily["mean"],
            "predicted": predicted_daily,
            "rel_error": _rel_error(predicted_daily, actual_daily["mean"]),
            "pass": (abs(_rel_error(predicted_daily, actual_daily["mean"]) or 0.0)
                     <= tolerance),
        },
        "hourly_profile": {
            "actual": actual_hourly,
            "predicted": predicted_hourly,
            "per_bin_rel_error": hourly_errors,
            "rel_error": hourly_error,
            "pass": hourly_error <= tolerance,
        },
        "lines_per_order": {
            "actual": actual_lines["mean"],
            "predicted": predicted_lines,
            "rel_error": _rel_error(predicted_lines, actual_lines["mean"]),
            "pass": (abs(_rel_error(predicted_lines, actual_lines["mean"]) or 0.0)
                     <= tolerance),
        },
        "top20_share": {
            "actual": actual_top20,
            "predicted": predicted_top20,
            "rel_error": _rel_error(predicted_top20, actual_top20),
            "pass": (abs(_rel_error(predicted_top20, actual_top20) or 0.0)
                     <= tolerance),
        },
    }
    for entry in metrics.values():
        if entry["rel_error"] is None:
            entry["pass"] = False
    overall = all(entry["pass"] for entry in metrics.values())
    return {"profile_source": profile.get("source", ""),
            "test_from": start.isoformat() if start else None,
            "test_to": end.isoformat() if end else None,
            "n_test_days": actual_daily["n_days"],
            "n_test_orders": len(orders),
            "n_test_lines": stats["total_lines"],
            "tolerance": tolerance,
            "metrics": metrics,
            "pass": overall}

# ---------------------------------------------------------------------------
# synthesize_wms_tasks + scenario helper
# ---------------------------------------------------------------------------

def synthesize_wms_tasks(scenario=None, policy=None, n_pick=300, n_pack=300,
                         pick_coeffs=None, pack_coeffs=None, seed=0,
                         noise=0.05, out_path=None):
    """Write a WMS task log with known pick/pack coefficients plus noise.

    When ``scenario``/``policy`` are given *and* ``opsr.dc.engine`` is
    importable, the log is derived from a simulator run (durations recomputed
    with the known coefficients plus multiplicative Gaussian noise); without
    the engine (e.g. while DC-SIM is still being written) the same log shape
    is generated analytically. Either way ``fit_site_profile(tasks=log)``
    must recover the coefficients within 10 % at low noise. Known parameters
    default to the SPEC_DC 3 handling numbers. Returns the task list and
    writes CSV (``task_type,worker_id,start,end,lines,units,distance_m``)
    when ``out_path`` is given.
    """
    if pick_coeffs is None:
        pick_coeffs = (DC_DEFAULTS["pick_line_min"], DC_DEFAULTS["pick_unit_min"])
    if pack_coeffs is None:
        pack_coeffs = (DC_DEFAULTS["pack_base_min"], DC_DEFAULTS["pack_line_min"],
                       DC_DEFAULTS["pack_unit_min"])
    pick_line, pick_unit = pick_coeffs
    pack_base, pack_line, pack_unit = pack_coeffs
    tasks = _try_engine_task_log(scenario, policy, n_pick, n_pack, pick_line,
                                 pick_unit, pack_base, pack_line, pack_unit,
                                 seed, noise)
    if tasks is None:
        tasks = _analytic_task_log(n_pick, n_pack, pick_line, pick_unit,
                                   pack_base, pack_line, pack_unit, seed, noise)
    if out_path is not None:
        with open(out_path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle,
                                    fieldnames=("task_type", "worker_id", "start",
                                                "end", "lines", "units",
                                                "distance_m"))
            writer.writeheader()
            for task in tasks:
                writer.writerow({k: task[k] for k in writer.fieldnames})
    return tasks


def _analytic_task_log(n_pick, n_pack, pick_line, pick_unit, pack_base,
                       pack_line, pack_unit, seed, noise):
    rng = random.Random(seed)
    tasks = []
    clock = 0.0
    for i in range(n_pick):
        lines = rng.randint(1, 8)
        units = sum(rng.choices((1, 2, 3), weights=(0.7, 0.2, 0.1))[0]
                    for _ in range(lines))
        distance = rng.uniform(40.0, 500.0)
        clean = distance / 60.0 + pick_line * lines + pick_unit * units
        duration = max(0.2, clean * (1.0 + rng.gauss(0.0, noise)))
        clock += rng.uniform(0.5, 3.0)
        tasks.append({"task_type": "pick",
                      "worker_id": "W%02d" % rng.randint(1, 14),
                      "start": clock, "end": clock + duration,
                      "duration_min": duration, "lines": lines,
                      "units": units, "distance_m": distance})
        clock += duration
    for _ in range(n_pack):
        lines = rng.randint(1, 6)
        units = sum(rng.choices((1, 2, 3), weights=(0.7, 0.2, 0.1))[0]
                    for _ in range(lines))
        clean = pack_base + pack_line * lines + pack_unit * units
        duration = max(0.2, clean * (1.0 + rng.gauss(0.0, noise)))
        clock += rng.uniform(0.5, 3.0)
        tasks.append({"task_type": "pack",
                      "worker_id": "W%02d" % rng.randint(1, 18),
                      "start": clock, "end": clock + duration,
                      "duration_min": duration, "lines": lines,
                      "units": units, "distance_m": 0.0})
    return tasks


def _try_engine_task_log(scenario, policy, n_pick, n_pack, pick_line,
                         pick_unit, pack_base, pack_line, pack_unit, seed,
                         noise):
    """Derive task covariates from a simulator trace; None if unavailable.

    The trace supplies realistic task structure (which tours ran, their
    lines/units, the simulated route length); durations are stamped with the
    given known coefficients plus multiplicative Gaussian noise, so
    ``fit_site_profile(tasks=log)`` must recover them.
    """
    if scenario is None or policy is None:
        return None
    if not callable(policy):
        return None
    try:
        from opsr.dc.engine import simulate_dc  # written by DC-SIM in parallel
        from opsr.dc.scenarios import make_dc_scenario
        from opsr.dc import layout as layout_mod
    except ImportError:
        return None
    try:
        built = (make_dc_scenario(scenario)
                 if not hasattr(scenario, "orders") else scenario)
        result = simulate_dc(built, policy, record_trace=True)
    except Exception:
        return None
    trace = result.get("trace") or {}
    events = trace.get("events", []) if isinstance(trace, dict) else []
    if not events:
        return None
    try:
        lay = layout_mod.build_layout(built.layout)
    except Exception:
        return None
    orders_by_id = {o.id: o for o in built.orders}
    slot_xy = {sid: (info["x"], info["y"]) for sid, info in built.slots.items()}
    depot = tuple(lay.depot)
    pack_drop = tuple(lay.pack_drop)
    rng = random.Random(seed)
    # group pick_line events into their tours: tours per worker are sequential,
    # so a line at time t belongs to the open tour with start <= t <= end.
    starts = {}   # worker -> list of [start_t, end_t|None, route, [(slot, qty)]]
    open_tour = {}
    for event in events:
        kind = event.get("type")
        worker = event.get("worker")
        if kind == "pick_start":
            open_tour[worker] = [float(event["t"]), None,
                                 str(event.get("route", "s_shape")), []]
            starts.setdefault(worker, []).append(open_tour[worker])
        elif kind == "pick_line":
            tour = open_tour.get(worker)
            if tour is not None:
                tour[3].append((event.get("slot"), int(event.get("qty", 1))))
        elif kind == "pick_end":
            tour = open_tour.pop(worker, None)
            if tour is not None:
                tour[1] = float(event["t"])
    tasks = []
    for worker, tours in starts.items():
        for (start, end, method, pick_lines) in tours:
            if end is None or not pick_lines:
                continue
            points = [slot_xy[s] for (s, _) in pick_lines if s in slot_xy]
            if not points:
                continue
            try:
                route = lay.route(list(points), depot, pack_drop, method)
                distance = float(route.length)
            except Exception:
                continue
            lines = len(pick_lines)
            units = sum(q for _, q in pick_lines)
            clean = distance / 60.0 + pick_line * lines + pick_unit * units
            duration = max(0.2, clean * (1.0 + rng.gauss(0.0, noise)))
            tasks.append({"task_type": "pick", "worker_id": worker,
                          "start": start, "end": start + duration,
                          "duration_min": duration, "lines": lines,
                          "units": units, "distance_m": distance})
            if len(tasks) >= n_pick:
                break
        if len(tasks) >= n_pick:
            break
    n_got_pick = len(tasks)
    for event in events:
        if event.get("type") != "pack_start":
            continue
        order = orders_by_id.get(event.get("order"))
        if order is None:
            continue
        lines = len(order.lines)
        units = int(order.units)
        clean = pack_base + pack_line * lines + pack_unit * units
        duration = max(0.2, clean * (1.0 + rng.gauss(0.0, noise)))
        start = float(event["t"])
        tasks.append({"task_type": "pack",
                      "worker_id": str(event.get("worker", "W01")),
                      "start": start, "end": start + duration,
                      "duration_min": duration, "lines": lines,
                      "units": units, "distance_m": 0.0})
        if len(tasks) >= n_got_pick + n_pack:
            break
    if n_got_pick == 0:
        return None
    return tasks


def scenario_overrides_from_profile(profile, target_daily_volume=2200.0):
    """Build ``make_dc_scenario`` overrides for a fitted profile.

    Shapes come from the profile; the rate is scaled to ``target`` via
    ``demand_multiplier`` (the Online Retail data is wholesale-like with far
    fewer, far bigger orders than a 2,200-order e-commerce DC day, so the
    default target keeps the data's shapes at the DC's operating volume).
    """
    observed = float(profile["daily_volume"])
    multiplier = (target_daily_volume / observed) if observed > 0 else 1.0
    return {"site_profile": profile, "demand_multiplier": multiplier}


def dc_volume_for_date(profile, day, dc_volume=None) -> float:
    """DC-scale target orders for one calendar date.

    Returns ``dc_volume`` (default ``DC_BASE["daily_volume"]``) times the
    date's factor ``volume_for_date(profile, day) / profile["daily_volume"]``
    (weekday x seasonal). Shapes (hourly profile, mix, handling, ...) still
    come from the profile; only the rate is re-based to the DC's operating
    volume. ``day`` accepts a date, datetime or ISO string. The scenarios
    import is lazy so this module stays importable while DC-SIM is written.
    """
    from opsr.dc.scenarios import DC_BASE  # lazy: avoids import cycle

    base = float(dc_volume) if dc_volume is not None else float(DC_BASE["daily_volume"])
    observed = float(profile.get("daily_volume", 0.0) or 0.0)
    if observed <= 0:
        return base
    predicted = float(volume_for_date(profile, day))
    return base * predicted / observed


def make_site_spec(profile, day, seed=1, layout="classic_1block_U",
                   family="normal", dc_volume=None):
    """Build a ``DCScenarioSpec`` rehearsing one calendar date at DC scale.

    The target volume is ``dc_volume_for_date(profile, day,
    dc_volume=dc_volume)`` (the DC's normal volume ``DC_BASE["daily_volume"]``
    by default, times the date's weekday x seasonal factor
    ``volume_for_date(profile, day) / profile["daily_volume"]``); the rate is
    scaled via ``scenario_overrides_from_profile``
    (``demand_multiplier`` = target / ``daily_volume``) while the profile's
    other shapes (hourly profile, express share, absence, MTBF/MTTR, handling
    times, Zipf exponent) are kept. The scenario keeps the DC's synthetic
    order-line and unit mix (about 1.6 lines per order); the profile's fitted
    lines/units distributions are not used by ``make_dc_scenario``.
    ``day`` accepts a date, datetime or ISO string. The scenarios import is
    lazy so this module stays importable while DC-SIM is being written.
    """
    from opsr.dc.scenarios import DCScenarioSpec  # lazy: avoids import cycle

    target = dc_volume_for_date(profile, day, dc_volume=dc_volume)
    overrides = scenario_overrides_from_profile(profile, target)
    return DCScenarioSpec(family=family, seed=int(seed), layout=layout,
                          overrides=overrides)

