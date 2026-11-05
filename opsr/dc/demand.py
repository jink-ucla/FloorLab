"""FloorLab v4 demand: day refs, synthetic days, replay days, catalog, day sets.

Standard library only. All randomness uses ``random.Random`` streams keyed
``f"v4:{type}:{seed}:{stream}"``; the same inputs give byte-identical JSON.

Shift and carrier shapes (shared with the compile step):
- shift: ``{"start": "HH:MM", "end": "HH:MM"}`` (``length_min`` may replace
  ``end``; the default length is 510 minutes, an 8.5 h shift).
- carriers: ``[{"name", "pickup": "HH:MM", "cutoff": "HH:MM", "share"}]``.
  ``pickup``/``cutoff`` are clock times; promise ranks (``T1``..) follow the
  pickup order and ``promised_departs_min`` is minutes from shift start.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from bisect import bisect_left
from datetime import date, datetime, time, timedelta
from pathlib import Path

from opsr.dc.data import _parse_dt, _quantile, _zipf_for_share, _zipf_share_at_exponent

DAY_TYPES = ("march", "november", "off_sick", "monday_backlog")
QTY_CAP = 12
DAY_VERSION = "opsr-day-1"
CATALOG_VERSION = "opsr-catalog-1"

#: Multipliers for synthetic held-out seeds 101..105 (§1.1).
HELD_OUT_MULTIPLIERS = {101: 0.85, 102: 0.95, 103: 1.00, 104: 1.05, 105: 1.15}

#: Streams drawn per synthetic/bootstrap day.
_STREAMS = ("arrivals", "lines", "carrier", "sick", "monday", "boot")


# ---------------------------------------------------------------------------
# day refs
# ---------------------------------------------------------------------------

def parse_day_ref(ref):
    """Parse ``"<type>:<seed>"`` or ``"<type>:<YYYY-MM-DD>"``.

    Returns ``{"type", "seed", "date"}`` with the unused field None.
    A bad ref raises ``ValueError`` naming ``day.ref``.
    """
    try:
        day_type, rest = str(ref).split(":", 1)
    except ValueError:
        raise ValueError("bad day.ref %r: expected '<type>:<seed|date>'" % (ref,))
    if day_type not in DAY_TYPES:
        raise ValueError("bad day.ref %r: unknown day type %r" % (ref, day_type))
    try:
        day_date = datetime.strptime(rest, "%Y-%m-%d").date()
    except ValueError:
        day_date = None
    if day_date is not None:
        return {"type": day_type, "seed": None, "date": day_date.isoformat()}
    try:
        seed = int(rest, 10)
    except (TypeError, ValueError):
        raise ValueError("bad day.ref %r: seed is not an int date" % (ref,))
    if seed < 0:
        raise ValueError("bad day.ref %r: seed must be >= 0" % (ref,))
    return {"type": day_type, "seed": seed, "date": None}


def _rng(day_type, seed, stream):
    return random.Random("v4:%s:%s:%s" % (day_type, seed, stream))


# ---------------------------------------------------------------------------
# clocks, shifts, carriers
# ---------------------------------------------------------------------------

def _clock_to_min(value):
    """Clock ``"HH:MM"`` to minutes after midnight."""
    try:
        hours, minutes = str(value).split(":")
        total = int(hours) * 60 + int(minutes)
    except (TypeError, ValueError):
        raise ValueError("bad clock time %r: expected HH:MM" % (value,))
    if not (0 <= total < 24 * 60):
        raise ValueError("bad clock time %r: out of range" % (value,))
    return total


def _shift_start_min(shift):
    return _clock_to_min(shift["start"])


def _shift_len_min(shift):
    if "length_min" in shift:
        return float(shift["length_min"])
    if "end" in shift:
        return float(_clock_to_min(shift["end"]) - _clock_to_min(shift["start"]))
    return 510.0


def _normalise_carriers(carriers, shift_start):
    """Carriers sorted by pickup, with minute fields and T-tags attached."""
    normed = []
    for carrier in carriers:
        pickup = _clock_to_min(carrier["pickup"])
        cutoff = _clock_to_min(carrier["cutoff"])
        normed.append({
            "name": carrier["name"],
            "pickup_min": pickup,
            "cutoff_min": cutoff,
            "share": float(carrier.get("share", 1.0)),
        })
    normed.sort(key=lambda c: (c["pickup_min"], c["name"]))
    for index, carrier in enumerate(normed):
        carrier["tag"] = "T%d" % (index + 1)
        carrier["departs_min"] = float(carrier["pickup_min"] - shift_start)
        carrier["cutoff_after_start"] = float(carrier["cutoff_min"] - shift_start)
    return normed


def _draw_carrier(rng, carriers, carrier_of, ext_id):
    """Carrier for one order: ``carrier_of`` name match first, else by share."""
    if carrier_of:
        wanted = carrier_of.get(ext_id)
        if wanted is not None:
            for carrier in carriers:
                if carrier["name"].lower() == str(wanted).lower():
                    return carrier
    total = sum(c["share"] for c in carriers)
    if total <= 0:
        return carriers[0]
    draw = rng.random() * total
    for carrier in carriers:
        draw -= carrier["share"]
        if draw <= 0:
            return carrier
    return carriers[-1]


def _promise_for(carrier, arrival_min):
    if arrival_min >= carrier["cutoff_after_start"]:
        return "NEXT", None
    return carrier["tag"], carrier["departs_min"]


# ---------------------------------------------------------------------------
# orders block
# ---------------------------------------------------------------------------

_FAMILY_DEFAULTS = {
    # A: Sam's wholesaler room (synthetic fallback when his days are missing).
    "A": {"per_day": 68, "lines": {"min": 1, "max": 200, "mean": 25.0},
          "units_per_line": 5.5, "n_sku": 3826, "top20_share": 0.64,
          "busiest_hour": 12, "backlog_share": 0.25},
    "B": {"per_day": 800, "lines": {"min": 1, "max": 3, "mean": 1.55},
          "units_per_line": 1.1, "n_sku": 9565, "top20_share": 0.80,
          "busiest_hour": 10, "backlog_share": 0.25},
    "C": {"per_day": 150, "lines": {"min": 8, "max": 15, "mean": 11.5},
          "units_per_line": 3.0, "n_sku": 560, "top20_share": 0.70,
          "busiest_hour": 9, "backlog_share": 0.40},
    "D": {"per_day": 90, "lines": {"min": 10, "max": 30, "mean": 18.0},
          "units_per_line": 2.0, "n_sku": 2400, "top20_share": 0.70,
          "busiest_hour": 8, "backlog_share": 0.50},
}


def _family_letter(layout_family):
    letter = str(layout_family).upper().replace("FLOOR_", "")
    if letter not in _FAMILY_DEFAULTS:
        raise ValueError("unknown layout family %r" % (layout_family,))
    return letter


def default_orders_block(layout_family):
    """Default orders block for layout family ``A``..``D`` (§1.5 orders row)."""
    letter = _family_letter(layout_family)
    spec = _FAMILY_DEFAULTS[letter]
    return {
        "source": "synthetic",
        "csv_id": None,
        "layout_family": letter,
        "per_day": spec["per_day"],
        "lines": dict(spec["lines"]),
        "units_per_line": spec["units_per_line"],
        "n_sku": spec["n_sku"],
        "top20_share": spec["top20_share"],
        "busiest_hour": spec["busiest_hour"],
        "backlog_share": spec["backlog_share"],
        "monday_extra_share": 0.5,
        "peak_factor": 2.0,
    }


def validate_orders_block(block):
    """Check an orders block against the §1.3 bounds; return a clean copy."""
    clean = dict(block)
    source = clean.get("source")
    if source not in ("synthetic", "uci_sam", "csv"):
        raise ValueError("orders.source must be synthetic|uci_sam|csv")
    if source == "csv" and not clean.get("csv_id"):
        raise ValueError("csv orders need csv_id")
    per_day = clean.get("per_day")
    if not (isinstance(per_day, (int, float)) and 1 <= per_day <= 5000):
        raise ValueError("per_day out of bounds 1-5000: %r" % (per_day,))
    lines = clean.get("lines", {})
    try:
        lo, mean, hi = lines["min"], lines["mean"], lines["max"]
    except (TypeError, KeyError):
        raise ValueError("lines needs min/mean/max")
    if not (1 <= lo <= mean <= hi):
        raise ValueError("lines need 1 <= min <= mean <= max")
    if source == "synthetic" and hi > 200:
        raise ValueError("synthetic lines max is 200")
    units = clean.get("units_per_line")
    if not (isinstance(units, (int, float)) and 1 <= units <= QTY_CAP):
        raise ValueError("units_per_line out of bounds 1-12: %r" % (units,))
    n_sku = clean.get("n_sku")
    if not (isinstance(n_sku, int) and 50 <= n_sku <= 20000):
        raise ValueError("n_sku out of bounds 50-20000: %r" % (n_sku,))
    share = clean.get("top20_share")
    if not (isinstance(share, (int, float)) and 0.2 <= share <= 0.95):
        raise ValueError("top20_share out of bounds 0.2-0.95: %r" % (share,))
    busiest = clean.get("busiest_hour")
    if not (isinstance(busiest, int) and 0 <= busiest <= 23):
        raise ValueError("busiest_hour must be a clock hour: %r" % (busiest,))
    for field in ("backlog_share",):
        value = clean.get(field)
        if not (isinstance(value, (int, float)) and 0 <= value <= 0.9):
            raise ValueError("%s out of bounds 0-0.9: %r" % (field, value))
    monday_extra = clean.get("monday_extra_share", 0.5)
    if not (isinstance(monday_extra, (int, float)) and 0 <= monday_extra <= 2):
        raise ValueError("monday_extra_share out of bounds 0-2")
    peak = clean.get("peak_factor", 2.0)
    if not (isinstance(peak, (int, float)) and 1 <= peak <= 4):
        raise ValueError("peak_factor out of bounds 1-4")
    clean["lines"] = {"min": lo, "max": hi, "mean": mean}
    return clean


# ---------------------------------------------------------------------------
# synthetic sampling helpers
# ---------------------------------------------------------------------------

def _truncated_geometric_mean(log_r, lo, hi):
    """Mean of the truncated geometric P(k) ~ r^(k-lo) on [lo, hi]."""
    if abs(log_r) < 1e-12:
        return (lo + hi) / 2.0
    r = math.exp(log_r)
    # Rescale by the largest weight for numerical safety.
    top = (hi - lo) * log_r if log_r > 0 else 0.0
    total = 0.0
    weighted = 0.0
    for index in range(hi - lo + 1):
        weight = math.exp(index * log_r - top)
        total += weight
        weighted += (lo + index) * weight
    return weighted / total


def _truncated_geometric(rng, lo, hi, mean):
    """Draw a line count: truncated geometric on [lo, hi] with E = mean."""
    if mean <= lo:
        return lo
    if mean >= hi:
        return hi
    low, high = -20.0, 20.0
    for _ in range(200):
        mid = 0.5 * (low + high)
        if _truncated_geometric_mean(mid, lo, hi) < mean:
            low = mid
        else:
            high = mid
    log_r = 0.5 * (low + high)
    top = (hi - lo) * log_r if log_r > 0 else 0.0
    weights = [math.exp(index * log_r - top) for index in range(hi - lo + 1)]
    draw = rng.random() * sum(weights)
    for index, weight in enumerate(weights):
        draw -= weight
        if draw <= 0:
            return lo + index
    return hi


def _zipf_cumulative(exponent, n):
    total = 0.0
    cumulative = []
    for rank in range(1, n + 1):
        total += rank ** -exponent
        cumulative.append(total)
    return cumulative


def _sample_zipf(rng, cumulative):
    return bisect_left(cumulative, rng.random() * cumulative[-1])


def _poisson(rng, lam):
    """Poisson draw by Knuth's method."""
    if lam <= 0:
        return 0
    threshold = math.exp(-lam)
    count = 0
    product = 1.0
    while True:
        count += 1
        product *= rng.random()
        if product <= threshold:
            return count - 1


def _sample_arrivals(rng, count, busiest_hour, shift_start_clock, window_min):
    """Arrival minutes in [0, window), weighted around the busiest hour."""
    rel = busiest_hour - shift_start_clock
    bands = []
    hour = 0
    while hour * 60 < window_min:
        low = hour * 60
        high = min((hour + 1) * 60, window_min)
        if hour == rel:
            weight = 2.0
        elif abs(hour - rel) == 1:
            weight = 1.5
        else:
            weight = 1.0
        bands.append((low, high, weight * (high - low)))
        hour += 1
    total = sum(weight for _, _, weight in bands)
    draws = []
    for _ in range(count):
        pick = rng.random() * total
        for low, high, weight in bands:
            pick -= weight
            if pick <= 0:
                draws.append(rng.uniform(low, high))
                break
    draws.sort()
    return draws


# ---------------------------------------------------------------------------
# day assembly
# ---------------------------------------------------------------------------

def _finish_day(ref, day_type, kind, source, day_date, seed, volume_factor,
                effects, built_orders, stats_extra=None):
    """Number, sort and summarise built orders into an ``opsr-day-1`` dict."""
    built_orders.sort(key=lambda o: (o["arrival_min"], o["created_min"], o["ext_id"]))
    for index, order in enumerate(built_orders):
        order["id"] = index
        order["lines"] = sorted(order["lines"])
    sizes = sorted(len(order["lines"]) for order in built_orders)
    n_orders = len(built_orders)
    total_lines = sum(sizes)
    stats = {
        "orders": n_orders,
        "backlog": sum(1 for o in built_orders if o["backlog"]),
        "lines": total_lines,
        "units": sum(order["units"] for order in built_orders),
        "lines_per_order": {
            "mean": round(total_lines / n_orders, 2) if n_orders else 0.0,
            "median": _quantile(sizes, 0.5) if sizes else 0.0,
            "p90": _quantile(sizes, 0.9) if sizes else 0.0,
            "max": sizes[-1] if sizes else 0,
        },
        "merged_duplicate_lines": sum(o.pop("_merged", 0) for o in built_orders),
        "qty_capped_lines": sum(o.pop("_capped", 0) for o in built_orders),
    }
    if stats_extra:
        stats.update(stats_extra)
    return {
        "version": DAY_VERSION,
        "ref": ref,
        "type": day_type,
        "kind": kind,
        "source": source,
        "date": day_date,
        "seed": seed,
        "volume_factor": volume_factor,
        "effects": effects,
        "orders": built_orders,
        "stats": stats,
    }


def _merge_lines(raw_lines):
    """Merge duplicate SKUs (quantities summed); return (lines, n_merged)."""
    merged = {}
    for sku, qty in raw_lines:
        merged[sku] = merged.get(sku, 0) + qty
    return merged, len(raw_lines) - len(merged)


def _cap_lines(merged):
    """Cap merged quantities at QTY_CAP; return (lines, units, n_capped)."""
    lines = []
    units = 0
    capped = 0
    for sku, qty in merged.items():
        final = min(QTY_CAP, qty)
        if qty > QTY_CAP:
            capped += 1
        lines.append([sku, final])
        units += final
    return lines, units, capped


def _synthetic_day(orders, shift, carriers, ref, day_type, seed, n_pickers=None):
    """Generated day (§4.2 item 3): exact counts, never a Poisson draw."""
    block = validate_orders_block(orders)
    shift_start = _shift_start_min(shift)
    shift_len = _shift_len_min(shift)
    start_clock = _clock_to_min(shift["start"])
    carriers = _normalise_carriers(carriers, shift_start)
    busiest = block["busiest_hour"]
    if not (shift_start <= busiest * 60 < shift_start + shift_len):
        raise ValueError("busiest_hour outside the shift")
    per_day = block["per_day"]
    multiplier = HELD_OUT_MULTIPLIERS.get(seed, 1.00) if seed is not None else 1.00
    lines_spec = block["lines"]
    n_sku = block["n_sku"]
    exponent = _zipf_for_share(block["top20_share"], n=n_sku)
    cumulative = _zipf_cumulative(exponent, n_sku)
    units_mean = block["units_per_line"]
    window = max(60.0, shift_len - 60.0)

    if day_type == "november":
        factor = block.get("peak_factor", 2.0)
    else:
        factor = 1.0
    base_n = int(round(per_day * factor * multiplier))
    extra_n = 0
    if day_type == "monday_backlog":
        extra_n = int(round(block.get("monday_extra_share", 0.5) * per_day))
    n_backlog = int(round(base_n * block["backlog_share"]))

    rng_arrivals = _rng(day_type, seed, "arrivals")
    rng_lines = _rng(day_type, seed, "lines")
    rng_carrier = _rng(day_type, seed, "carrier")
    rng_monday = _rng(day_type, seed, "monday")
    rng_sick = _rng(day_type, seed, "sick")

    arrivals = _sample_arrivals(rng_arrivals, max(0, base_n - n_backlog),
                                busiest, start_clock, window)
    built = []
    counter = 0

    def make_order(created_min, arrival_min, backlog):
        nonlocal counter
        counter += 1
        n_lines = _truncated_geometric(rng_lines, lines_spec["min"],
                                       lines_spec["max"], lines_spec["mean"])
        skus = set()
        tries = 0
        while len(skus) < n_lines and tries <= 20 * max(1, n_lines):
            skus.add(_sample_zipf(rng_lines, cumulative))
            tries += 1
        while len(skus) < n_lines:
            # Paranoia path: practically unreachable; keep distinctness exact.
            skus.add((_sample_zipf(rng_lines, cumulative) + len(skus)) % n_sku)
        merged = {}
        for sku in skus:
            merged[sku] = 1 + _poisson(rng_lines, units_mean - 1)
        lines, units, capped = _cap_lines(merged)
        ext_id = "#%d" % (1000 + counter)
        carrier = _draw_carrier(rng_carrier, carriers, None, ext_id)
        promised, departs = _promise_for(carrier, arrival_min)
        return {
            "id": 0, "ext_id": ext_id,
            "created_min": created_min, "arrival_min": arrival_min,
            "backlog": backlog, "carrier": carrier["name"],
            "promised": promised, "promised_departs_min": departs,
            "lines": lines, "units": units,
            "_merged": 0, "_capped": capped,
        }

    for _ in range(n_backlog):
        created = rng_arrivals.uniform(-180.0, 0.0)
        built.append(make_order(created, 0.0, True))
    for arrival in arrivals:
        built.append(make_order(arrival, arrival, False))
    for _ in range(extra_n):
        created = rng_monday.uniform(-2880.0, -180.0)
        built.append(make_order(created, 0.0, True))

    effects = {"picker_out_index": None}
    if day_type == "off_sick" and n_pickers:
        effects["picker_out_index"] = rng_sick.randrange(n_pickers)
    return _finish_day(ref, day_type, "synthetic", block["source"], None, seed,
                       factor * multiplier, effects, built)


def _replay_orders(source, day_orders, orders, shift, carriers, rng_carrier,
                   sick_index=None):
    """Assemble picked orders from stored ``[ext_id, midnight_min, rows]``."""
    shift_start = _shift_start_min(shift)
    carriers = _normalise_carriers(carriers, shift_start)
    carrier_of = source.get("carrier_of") or {}
    built = []
    for ext_id, midnight_min, raw_rows in day_orders:
        created_min = float(midnight_min) - shift_start
        backlog = created_min < 0
        arrival_min = max(0.0, created_min)
        merged, n_merged = _merge_lines(raw_rows)
        lines, units, capped = _cap_lines(merged)
        carrier = _draw_carrier(rng_carrier, carriers, carrier_of, ext_id)
        promised, departs = _promise_for(carrier, arrival_min)
        built.append({
            "id": 0, "ext_id": ext_id,
            "created_min": created_min, "arrival_min": arrival_min,
            "backlog": backlog, "carrier": carrier["name"],
            "promised": promised, "promised_departs_min": departs,
            "lines": lines, "units": units,
            "_merged": n_merged, "_capped": capped,
        })
    effects = {"picker_out_index": sick_index}
    return built, effects


def replay_day(source, day_date, orders, shift, carriers):
    """Replay one real day as ``opsr-day-1`` (kind ``replay``)."""
    day_key = day_date if isinstance(day_date, str) else day_date.isoformat()
    try:
        day_orders = source["days"][day_key]
    except KeyError:
        raise ValueError("replay source has no day %r" % (day_key,))
    day_type = _infer_replay_type(source, day_key)
    rng_carrier = random.Random("v4:replay:%s:carrier" % day_key)
    sick_map = source.get("sick_index") or {}
    built, effects = _replay_orders(source, day_orders, orders, shift,
                                    carriers, rng_carrier,
                                    sick_index=sick_map.get(day_key))
    return _finish_day("%s:%s" % (day_type, day_key), day_type, "replay",
                       source.get("kind", "uci_sam"), day_key, None, 1.0,
                       effects, built)


def _infer_replay_type(source, day_key):
    """Best-effort day type for a replay date (used for the ref prefix)."""
    selection = (source.get("selection") or {})
    for day_type, groups in selection.items():
        for group in groups.values() if isinstance(groups, dict) else []:
            if day_key in group:
                return day_type
    try:
        weekday = datetime.strptime(day_key, "%Y-%m-%d").date().weekday()
    except ValueError:
        weekday = -1
    if weekday == 0:
        return "monday_backlog"
    return "march"


def _csv_day_floor(days):
    """Smallest order count a csv test day may have: 20% of the median
    open-day volume (days with orders), and never below 1."""
    sizes = sorted(len(v) for v in days.values() if v)
    if not sizes:
        return 1
    mid = len(sizes) // 2
    median = sizes[mid] if len(sizes) % 2 else (sizes[mid - 1] + sizes[mid]) / 2.0
    return max(1, int(math.ceil(0.2 * median)))


def _redraw_anchor(days, subpool, pool_dates, factor, floor, rng):
    """Re-draw a day anchor from the ref's own pool only: a date of the day
    type's sub-pool that reaches the floor, else any date of the pool, else
    the pool's busiest date (the top-up then brings the day to the floor).
    A date outside the pool is never used."""
    for candidates in (subpool, pool_dates):
        ok = [d for d in sorted(candidates)
              if len(days.get(d, [])) * factor >= floor]
        if ok:
            return ok[rng.randrange(len(ok))]
    return max(sorted(pool_dates), key=lambda d: len(days.get(d, [])))


def bootstrap_day(source, ref, orders, shift, carriers, n_pickers=None):
    """Bootstrap day: resample whole orders from the ref's pool (§4.2 item 4)."""
    parsed = parse_day_ref(ref)
    day_type, seed = parsed["type"], parsed["seed"]
    if seed is None:
        raise ValueError("bad day.ref %r: bootstrap needs a seed ref" % (ref,))
    block = validate_orders_block(orders)
    pools = source.get("pools") or {}
    pool_name = "early" if seed < 100 else "late"
    pool_dates = sorted(pools.get(pool_name, []))
    if not pool_dates:
        raise ValueError("replay source pool %r is empty" % (pool_name,))
    days = source.get("days", {})
    factor = 1.0
    subpool = list(pool_dates)
    if day_type == "november":
        nov_days = [d for d in pool_dates if int(d.split("-")[1]) == 11]
        if len(nov_days) >= 2:
            subpool = nov_days
        else:
            factor = block.get("peak_factor", 2.0)
    elif day_type == "monday_backlog":
        mondays = [d for d in pool_dates
                   if datetime.strptime(d, "%Y-%m-%d").date().weekday() == 0]
        if len(mondays) >= 2:
            subpool = mondays
    pool_orders = []
    for day_key in subpool:
        for entry in days.get(day_key, []):
            pool_orders.append((day_key, entry))
    if not pool_orders:
        raise ValueError("replay source pool %r has no orders" % (pool_name,))
    rng_boot = _rng(day_type, seed, "boot")
    rng_monday = _rng(day_type, seed, "monday")
    rng_carrier = _rng(day_type, seed, "carrier")
    rng_sick = _rng(day_type, seed, "sick")
    anchor = subpool[rng_boot.randrange(len(subpool))]
    count = len(days.get(anchor, []))
    if block["source"] == "csv":
        # A real file has closed or quiet dates; never let one set the size
        # of a test day. The date's own count is checked before any peak or
        # backlog factor. Only an anchor below the floor is re-drawn (own rng
        # stream, so every day that was already fine is unchanged).
        floor = _csv_day_floor(days)
        if count < floor:
            anchor = _redraw_anchor(days, subpool, pool_dates, 1.0, floor,
                                    _rng(day_type, seed, "floor"))
            count = len(days.get(anchor, []))
    if day_type == "monday_backlog" and len(
            [d for d in pool_dates
             if datetime.strptime(d, "%Y-%m-%d").date().weekday() == 0]) < 2:
        base_n = int(round(count * factor))
        extra_n = int(round(block.get("monday_extra_share", 0.5)
                            * block["per_day"]))
    else:
        base_n = int(round(count * factor))
        extra_n = 0
    shift_start = _shift_start_min(shift)
    carriers = _normalise_carriers(carriers, shift_start)
    carrier_of = source.get("carrier_of") or {}
    built = []
    counter = 0

    def add_resampled(entry, created_override=None):
        nonlocal counter
        orig_id, midnight_min, raw_rows = entry
        ext_id = "%s~%d" % (orig_id, counter)
        counter += 1
        if created_override is not None:
            created_min = created_override
        else:
            created_min = float(midnight_min) - shift_start
        backlog = created_min < 0
        arrival_min = max(0.0, created_min)
        merged, n_merged = _merge_lines(raw_rows)
        lines, units, capped = _cap_lines(merged)
        carrier = _draw_carrier(rng_carrier, carriers, carrier_of, orig_id)
        promised, departs = _promise_for(carrier, arrival_min)
        built.append({
            "id": 0, "ext_id": ext_id,
            "created_min": created_min, "arrival_min": arrival_min,
            "backlog": backlog, "carrier": carrier["name"],
            "promised": promised, "promised_departs_min": departs,
            "lines": lines, "units": units,
            "_merged": n_merged, "_capped": capped,
        })

    for _ in range(base_n):
        _, entry = pool_orders[rng_boot.randrange(len(pool_orders))]
        add_resampled(entry)
    for _ in range(extra_n):
        _, entry = pool_orders[rng_boot.randrange(len(pool_orders))]
        add_resampled(entry, created_override=rng_monday.uniform(-2880.0, -180.0))

    stats_extra = None
    if block["source"] == "csv":
        # The floor counts orders that go on today's truck (promised is not
        # NEXT), not every order of the day: carry-overs from the evening
        # before arrive after the cutoff. If the day is still short (also a
        # whole quiet late pool), draw more whole orders from the same pool
        # (the day type's sub-pool first), using its own rng stream so
        # already-fine days are unchanged.
        due_now = sum(1 for o in built if o["promised"] != "NEXT")
        added = 0
        if due_now < floor:
            latest_cut = max(c["cutoff_after_start"] for c in carriers)

            def _due_entries(dates):
                found = []
                for day_key in dates:
                    for entry in days.get(day_key, []):
                        if max(0.0, float(entry[1]) - shift_start) < latest_cut:
                            found.append(entry)
                return found

            candidates = _due_entries(subpool) or _due_entries(pool_dates)
            rng_top = _rng(day_type, seed, "topup")
            tries = 0
            while candidates and due_now < floor and tries < 50 * floor + 1000:
                tries += 1
                before = len(built)
                add_resampled(candidates[rng_top.randrange(len(candidates))])
                added += 1
                if built[before]["promised"] != "NEXT":
                    due_now += 1
        if added:
            stats_extra = {"floor_topped_up": added, "floor": floor}

    effects = {"picker_out_index": None}
    if day_type == "off_sick" and n_pickers:
        effects["picker_out_index"] = rng_sick.randrange(n_pickers)
    return _finish_day(ref, day_type, "bootstrap",
                       source.get("kind", "csv"), None, seed, factor,
                       effects, built, stats_extra=stats_extra)


def build_day(orders, shift, carriers, ref, n_pickers=None):
    """Build an ``opsr-day-1`` for any ref (no layout parameter by design)."""
    parsed = parse_day_ref(ref)
    day_type, seed, day_date = parsed["type"], parsed["seed"], parsed["date"]
    block = validate_orders_block(orders)
    if day_date is not None and block["source"] == "synthetic":
        raise ValueError("bad day.ref %r: synthetic floors take seed refs" % (ref,))
    if day_date is not None:
        source = _replay_source_for(block)
        return replay_day(source, day_date, block, shift, carriers)
    if block["source"] == "synthetic":
        return _synthetic_day(block, shift, carriers, ref, day_type, seed,
                              n_pickers=n_pickers)
    source = _replay_source_for(block)
    return bootstrap_day(source, ref, block, shift, carriers,
                          n_pickers=n_pickers)


def _replay_source_for(block):
    source = block["source"]
    if source == "uci_sam":
        return load_sam()
    if source == "csv":
        from opsr.dc import orders_csv  # lazy: avoids an import cycle

        return orders_csv.get_source(block.get("csv_id"))
    raise ValueError("unknown orders source %r" % (source,))


def day_digest(day):
    """Deterministic hex digest of a day dict."""
    blob = json.dumps(day, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


# ---------------------------------------------------------------------------
# picking-day rule (shared with the CSV intake)
# ---------------------------------------------------------------------------

def assign_picking_days(rows, work_weekdays, shift_start, day_cutoff):
    """Group order rows into picking days.

    ``rows`` is a list of ``{"ext_id", "created_at", "sku", "qty"}`` where
    ``created_at`` is a datetime or ISO string. An open day is a weekday in
    ``work_weekdays`` (Mon=0) with at least one order created. An order
    belongs to the first open day D with ``created < D at day_cutoff``
    (exclusive, ``"HH:MM"``). Orders with no later open day are dropped.

    Returns ``{"open_days": [ISO, ...], "days": {ISO: [order, ...]}}`` where
    an order is ``{"ext_id", "created": datetime, "lines": [(sku, qty)]}``.
    """
    open_days = sorted({ _parse_dt(row["created_at"]).date() for row in rows
                        if _parse_dt(row["created_at"]).date().weekday()
                        in tuple(work_weekdays)})
    cutoff_min = _clock_to_min(day_cutoff)
    orders = {}
    order_created = {}
    for row in rows:
        created = _parse_dt(row["created_at"])
        ext_id = str(row["ext_id"])
        if ext_id not in orders:
            orders[ext_id] = []
            order_created[ext_id] = created
        else:
            if created < order_created[ext_id]:
                order_created[ext_id] = created
        orders[ext_id].append((row["sku"], row["qty"]))
    days = {day.isoformat(): [] for day in open_days}
    cutoffs = [datetime.combine(day, time(0, 0)) + timedelta(minutes=cutoff_min)
               for day in open_days]
    for ext_id in sorted(orders):
        created = order_created[ext_id]
        target = None
        for day, cutoff in zip(open_days, cutoffs):
            if created < cutoff:
                target = day
                break
        if target is None:
            continue  # created after the last open cutoff; dropped
        days[target.isoformat()].append({
            "ext_id": ext_id,
            "created": created,
            "lines": list(orders[ext_id]),
        })
    return {"open_days": [day.isoformat() for day in open_days], "days": days}


# ---------------------------------------------------------------------------
# catalog
# ---------------------------------------------------------------------------

_SYNTHETIC_NOUNS = {
    "A": ["mug", "vase", "candle", "frame", "ornament", "plush",
          "puzzle", "clock", "lamp", "throw", "basket", "tin"],
    "B": ["tee", "hoodie", "jeans", "dress", "cap", "socks",
          "jacket", "scarf", "shorts", "skirt", "polo", "beanie"],
    "C": ["beans", "soup", "pasta", "rice", "oil", "coffee",
          "tea", "cereal", "sauce", "tuna", "oats", "flour"],
    "D": ["bolt", "nut", "washer", "screw", "bracket", "hinge",
          "pin", "clip", "gasket", "spring", "rivet", "spacer"],
}
_SYNTHETIC_VARIANTS = ["Classic", "Everyday", "Pro", "Mini", "Max",
                       "Eco", "Bright", "Solid"]


def _synthetic_catalog(block):
    letter = _family_letter(block.get("layout_family", "B"))
    block = validate_orders_block(block)
    n_sku = block["n_sku"]
    nouns = _SYNTHETIC_NOUNS[letter]
    variants = _SYNTHETIC_VARIANTS
    exponent = _zipf_for_share(block["top20_share"], n=n_sku)
    cumulative = _zipf_cumulative(exponent, n_sku)
    total = cumulative[-1]
    nominal_lines = max(n_sku, int(round(block["per_day"] * block["lines"]["mean"])))
    arrival = list(range(n_sku))
    rng = random.Random("v4:catalog:%s:arrival" % letter)
    rng.shuffle(arrival)
    items = []
    for sku in range(n_sku):
        weight = (cumulative[sku] - (cumulative[sku - 1] if sku else 0.0)) / total
        lines = max(1, int(round(weight * nominal_lines)))
        noun = nouns[(sku // len(variants)) % len(nouns)]
        variant = variants[sku % len(variants)]
        items.append({
            "sku": sku,
            "code": "%s%05d" % (letter, sku + 1),
            "name": "%s %s" % (variant, noun),
            "family": noun,
            "family_index": nouns.index(noun),
            "supplier": None,
            "lines": lines,
            "units": max(1, int(round(lines * block["units_per_line"]))),
            "arrival": arrival[sku],
        })
    return {
        "version": CATALOG_VERSION,
        "source": "synthetic",
        "n_sku": n_sku,
        "rank_basis": "zipf rank for top20_share %s" % (block["top20_share"],),
        "families": list(nouns),
        "items": items,
    }


def get_catalog(orders):
    """Catalog ``opsr-catalog-1`` for an orders block (D2 owns CSV)."""
    block = validate_orders_block(orders)
    if block["source"] == "synthetic":
        return _synthetic_catalog(block)
    if block["source"] == "uci_sam":
        return dict(load_sam()["catalog"])
    from opsr.dc import orders_csv  # lazy: avoids an import cycle

    return orders_csv.get_catalog(block.get("csv_id"))


# ---------------------------------------------------------------------------
# Sam's replay source and day sets
# ---------------------------------------------------------------------------

def _project_root(root=None):
    if root is None:
        return Path(__file__).resolve().parents[2]
    return Path(root)


def _read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def load_sam(root=None):
    """Sam's §1.6 replay source, built from this run's precomputed JSON."""
    base = _project_root(root) / "data" / "processed"
    selection = _read_json(base / "sam_days.json")["selection"]
    catalog_doc = _read_json(base / "sam_catalog.json")
    raw_days = _read_json(base / "sam_day_orders.json")
    code_to_index = {item["code"]: item["sku"] for item in catalog_doc["items"]}
    days = {}
    for day_key, entries in raw_days.items():
        converted = []
        for ext_id, midnight_min, rows in entries:
            converted.append([ext_id, float(midnight_min),
                              [[code_to_index[code], qty] for code, qty in rows]])
        days[day_key] = converted
    early = set()
    for day_type in ("march", "off_sick", "monday_backlog"):
        groups = selection[day_type]
        early.update(groups["training"])
        early.update(groups["calibration"])
    early.update(selection["november"]["training"])
    early.update(selection["november"]["calibration"])
    late = set()
    for day_type in DAY_TYPES:
        late.update(selection[day_type]["held_out"])
    sick_index = {}
    for group_name, indices in (("held_out", [0, 1, 2, 0, 1]),
                                ("training", [2, 0]),
                                ("calibration", [0, 1, 2])):
        for day_key, index in zip(sorted(selection["off_sick"][group_name]),
                                  indices):
            sick_index[day_key] = index
    return {
        "kind": "uci_sam",
        "days": days,
        "pools": {"early": sorted(early), "late": sorted(late)},
        "held_out_kind": "real",
        "n_late_days": None,
        "catalog": catalog_doc,
        "carrier_of": None,
        "selection": selection,
        "sick_index": sick_index,
    }


def _sam_selection():
    base = _project_root() / "data" / "processed"
    return _read_json(base / "sam_days.json")["selection"]


def default_day_sets(orders):
    """Calibration/training/held-out refs plus the held-out display kind."""
    block = validate_orders_block(orders)
    source = block["source"]
    calibration = {}
    training = []
    held_out = []
    if source == "synthetic":
        for day_type in DAY_TYPES:
            calibration[day_type] = ["%s:%d" % (day_type, seed)
                                     for seed in (31, 32, 33)]
        for day_type in DAY_TYPES:
            training.extend(["%s:1" % day_type, "%s:2" % day_type])
            held_out.extend(["%s:%d" % (day_type, seed) for seed in
                             (101, 102, 103, 104, 105)])
        return {"calibration": calibration, "training": training,
                "held_out": held_out, "held_out_kind": "generated",
                "n_late_days": None}
    if source == "uci_sam":
        selection = _sam_selection()
        for day_type in DAY_TYPES:
            groups = selection[day_type]
            calibration[day_type] = ["%s:%s" % (day_type, day_key) for day_key
                                     in groups["calibration"]]
        for day_type in DAY_TYPES:
            groups = selection[day_type]
            training.extend("%s:%s" % (day_type, day_key) for day_key
                            in groups["training"])
            held_out.extend("%s:%s" % (day_type, day_key) for day_key
                            in groups["held_out"])
        return {"calibration": calibration, "training": training,
                "held_out": held_out, "held_out_kind": "real",
                "n_late_days": None}
    if source == "csv":
        from opsr.dc import orders_csv  # lazy: avoids an import cycle

        info = orders_csv.get_source(block.get("csv_id"))
        for day_type in DAY_TYPES:
            calibration[day_type] = ["%s:%d" % (day_type, seed)
                                     for seed in (31, 32, 33)]
        for day_type in DAY_TYPES:
            training.extend(["%s:1" % day_type, "%s:2" % day_type])
            held_out.extend(["%s:%d" % (day_type, seed) for seed in
                             (101, 102, 103, 104, 105)])
        return {"calibration": calibration, "training": training,
                "held_out": held_out,
                "held_out_kind": info.get("held_out_kind", "resampled_same"),
                "n_late_days": info.get("n_late_days")}
    raise ValueError("unknown orders source %r" % (source,))
