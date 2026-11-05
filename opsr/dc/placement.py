"""v2 storage placement (SPEC_FLOORLAB_V4 section 1.6)."""

from __future__ import annotations

import random
from typing import Any

STORAGE_METHODS = ("by_arrival", "by_category", "popularity", "abc", "top_n")

_ABC_SPLITS = ([30, 70], [40, 60], [20, 30, 50])


def nearness(layout, b) -> float:
    """Travel distance depot -> bin -> pack drop."""
    if isinstance(b, dict):
        bx, by = float(b["x"]), float(b["y"])
    else:
        bx, by = float(b.x), float(b.y)
    return float(layout.distance(layout.depot, (bx, by)) + layout.distance((bx, by), layout.pack_drop))


def _bins_info(bins: list) -> list[dict]:
    out = []
    for i, b in enumerate(bins):
        if isinstance(b, dict):
            out.append({"id": str(b["id"]), "x": float(b["x"]), "y": float(b["y"]),
                        "index": i})
        else:
            out.append({"id": str(b.id), "x": float(b.x), "y": float(b.y), "index": i})
    return out


def validate_storage(method: str, params: dict | None,
                     catalog: dict | None = None) -> dict:
    """Validate a storage method; return normalized params."""
    if method not in STORAGE_METHODS:
        raise ValueError(f"rules.storage.method: unknown method {method!r}")
    p = dict(params or {})
    unknown = sorted(k for k in p if k not in ("split", "n"))
    if unknown:
        raise ValueError(f"rules.storage.params: unknown keys {unknown}")
    if method == "abc":
        split = p.get("split", [30, 70])
        if list(split) not in [list(s) for s in _ABC_SPLITS]:
            raise ValueError("rules.storage.params.split: must be one of "
                             "[30, 70], [40, 60], [20, 30, 50]")
        return {"split": [int(x) for x in split]}
    if method == "top_n":
        n = p.get("n", 100)
        if isinstance(n, bool) or not isinstance(n, (int, float)):
            raise ValueError("rules.storage.params.n: must be within 10..1000")
        if not 10 <= int(n) <= 1000:
            raise ValueError(f"rules.storage.params.n: must be within 10..1000 (got {n})")
        if catalog is not None:
            nsku = int(catalog.get("n_sku", len(catalog.get("items", []))))
            if int(n) > nsku:
                raise ValueError(f"rules.storage.params.n: must be within 10..{nsku} (got {n})")
        return {"n": int(n)}
    if p:
        raise ValueError(f"rules.storage.params: no params for {method}")
    return {}


def _catalog_items(catalog: dict) -> list[dict]:
    items = list(catalog.get("items", []))
    if not items and int(catalog.get("n_sku", 0)):
        n = int(catalog["n_sku"])
        items = [{"sku": i, "code": f"SKU{i:05d}", "name": f"Item SKU{i:05d}",
                  "family": "OTHER", "lines": max(0, n - i), "arrival": i}
                 for i in range(n)]
    return items


def place(catalog: dict, bins: list, method: str, params: dict | None = None,
          *, layout=None, skus_per_bin: int = 2, base: dict | None = None) -> dict:
    """Place every SKU into bins; return opsr-placement-1."""
    norm = validate_storage(method, params, catalog)
    items = _catalog_items(catalog)
    n_sku = len(items)
    infos = _bins_info(bins)
    n_bins = len(infos)
    if layout is not None:
        near = [nearness(layout, b) for b in bins]
    else:
        near = [0.0] * n_bins
    addr_order = list(range(n_bins))
    near_order = sorted(range(n_bins), key=lambda i: (near[i], i))
    by_sku = {int(it.get("sku", i)): it for i, it in enumerate(items)}

    def _code(sku: int) -> str:
        it = by_sku.get(int(sku), {})
        return str(it.get("code", f"SKU{int(sku):05d}"))

    if method == "by_arrival":
        item_order = sorted([int(it.get("sku", i)) for i, it in enumerate(items)],
                            key=lambda s: (int(by_sku[s].get("arrival", s)), _code(s)))
        bin_order = list(addr_order)
    elif method == "by_category":
        item_order = sorted([int(it.get("sku", i)) for i, it in enumerate(items)],
                            key=lambda s: (str(by_sku[s].get("family", "OTHER")), _code(s)))
        bin_order = list(addr_order)
    elif method == "popularity":
        item_order = sorted([int(it.get("sku", i)) for i, it in enumerate(items)])
        bin_order = list(near_order)
    elif method == "abc":
        split = norm.get("split", [30, 70])
        nb = len(split) + 1
        bounds = [0] + list(split) + [100]
        shares = [(bounds[i + 1] - bounds[i]) / 100.0 for i in range(nb)]
        ranked = sorted([int(it.get("sku", i)) for i, it in enumerate(items)])
        n = len(ranked)
        # Bin bands from near-first order.
        bands: list[list[int]] = []
        pos = 0
        for k, sh in enumerate(shares):
            cnt = int(round(sh * n_bins)) if k < nb - 1 else n_bins - pos
            cnt = max(0, min(n_bins - pos, cnt))
            bands.append(near_order[pos:pos + cnt])
            pos += cnt
        if pos < n_bins:
            bands[-1].extend(near_order[pos:])
        # SKU classes.
        classes: list[list[int]] = []
        sp = 0
        for k, sh in enumerate(shares):
            cnt = int(round(sh * n)) if k < nb - 1 else n - sp
            classes.append(ranked[sp:sp + cnt])
            sp += cnt
        rng = random.Random(f"v4:place:abc:{n_sku}")
        for cl in classes:
            rng.shuffle(cl)
        item_order = []
        bin_order = []
        lo = 0
        for cl, band in zip(classes, bands):
            item_order.extend(cl)
            bin_order.extend(band)
        # Any leftover bins (rounding) appended.
        used = set(bin_order)
        for bi in near_order:
            if bi not in used:
                bin_order.append(bi)
        classes_out = []
        cpos = 0
        for cl in classes:
            classes_out.append([cpos, cpos + len(cl)])
            cpos += len(cl)
    elif method == "top_n":
        n = int(norm.get("n", 100))
        n = max(0, min(n, n_sku, n_bins))
        if base is None:
            base = place(catalog, bins, "by_arrival", {}, layout=layout,
                         skus_per_bin=skus_per_bin)
        base_sku_bin = list(base.get("sku_bin", []))
        ranked = sorted([int(it.get("sku", i)) for i, it in enumerate(items)])
        top = ranked[:n]
        top_bins = near_order[:n]
        # SKU currently in each top bin (address order mapping).
        bin_of = {}
        for sku, baddr in enumerate(base_sku_bin):
            if baddr not in bin_of:
                bin_of[baddr] = []
            bin_of[baddr].append(sku)
        # Address of bin index.
        addr_of = [infos[i]["id"] for i in range(n_bins)]
        idx_of = {a: i for i, a in enumerate(addr_of)}
        occ: dict[str, int] = {}
        for baddr in base_sku_bin:
            occ[baddr] = occ.get(baddr, 0) + 1
        # Build new assignment: top SKUs -> nearest bins.
        new_bin_of_sku: dict[int, str] = {}
        vacated: list[str] = []
        old_of_top = [base_sku_bin[s] for s in top]
        for s, bi in zip(top, top_bins):
            new_bin_of_sku[s] = addr_of[bi]
        # Displaced SKUs: those (non-top) sitting in top bins, in address order.
        top_bin_set = {addr_of[bi] for bi in top_bins}
        displaced = []
        for baddr in sorted(top_bin_set):
            for s in bin_of.get(baddr, []):
                if s not in new_bin_of_sku:
                    displaced.append(s)
        displaced.sort(key=lambda s: addr_of.index(base_sku_bin[s]))
        old_sorted = sorted(old_of_top)
        for s, baddr in zip(displaced, old_sorted):
            new_bin_of_sku[s] = baddr
        for s in range(n_sku):
            if s not in new_bin_of_sku:
                new_bin_of_sku[s] = base_sku_bin[s]
        # Convert to method order form: item_order/bin_order pairs.
        item_order = list(range(n_sku))
        # Order pairs by bin address so assignment below matches.
        pairs = sorted(new_bin_of_sku.items(), key=lambda kv: addr_of.index(kv[1]))
        # Rebuild as parallel lists.
        item_order = [s for s, _a in pairs]
        bin_order = [idx_of[a] for _s, a in pairs]
        classes_out = None
    else:  # pragma: no cover
        raise ValueError(f"rules.storage.method: unknown method {method!r}")

    if method != "top_n":
        classes_out = None if method != "abc" else classes_out
    # Capacity assignment.
    per = max(1, int(skus_per_bin))
    total_cap = per * n_bins
    if n_sku > total_cap:
        raise ValueError(f"not enough bins: need {n_sku}, have {total_cap}")
    sku_bin: list[str] = [""] * n_sku
    bin_skus: dict[str, list[int]] = {infos[i]["id"]: [] for i in range(n_bins)}
    addr_of = [infos[i]["id"] for i in range(n_bins)]
    if method == "top_n":
        for s, bi in zip(item_order, bin_order):
            a = addr_of[bi]
            sku_bin[s] = a
            bin_skus[a].append(s)
        # Overflow pass for doubled occupancy beyond first fill.
        for a, lst in bin_skus.items():
            lst.sort()
    else:
        first = min(n_sku, n_bins)
        for rank in range(first):
            s = item_order[rank]
            bi = bin_order[rank]
            a = addr_of[bi]
            sku_bin[s] = a
            bin_skus[a].append(s)
        # Leftover SKUs: last in method order, into bins from end of bin order.
        leftover = item_order[first:]
        # leftover are "the last in the method's item order": take from end.
        tail = list(reversed(bin_order))
        ti = 0
        for s in leftover:
            placed = False
            while ti < len(tail) * per:
                bi = tail[(ti) % len(tail)]
                a = addr_of[bi]
                if len(bin_skus[a]) < per:
                    sku_bin[s] = a
                    bin_skus[a].append(s)
                    placed = True
                    ti += 1
                    break
                ti += 1
            if not placed:  # pragma: no cover
                raise ValueError(f"not enough bins: need {n_sku}, have {total_cap}")
        for a, lst in bin_skus.items():
            lst.sort()
    crowded = sum(1 for a, lst in bin_skus.items() if len(lst) > 1)
    empty = sum(1 for a, lst in bin_skus.items() if not lst)
    tot_lines = sum(int(by_sku[s].get("lines", 0)) for s in range(n_sku))
    wsum = 0.0
    near_by_addr = {addr_of[i]: near[i] for i in range(n_bins)}
    for s in range(n_sku):
        wsum += int(by_sku[s].get("lines", 0)) * near_by_addr[sku_bin[s]]
    lwd = (wsum / tot_lines) if tot_lines else 0.0
    out: dict[str, Any] = {
        "version": "opsr-placement-1",
        "method": method,
        "params": norm,
        "n_sku": n_sku,
        "n_bins": n_bins,
        "skus_per_bin_max": per,
        "sku_bin": sku_bin,
        "bin_skus": bin_skus,
        "stats": {"crowded_bins": crowded, "empty_bins": empty,
                  "lines_weighted_dist_m": lwd},
    }
    if method == "abc":
        out["classes"] = classes_out
    return out


def moves(before: dict, after: dict, catalog: dict | None = None) -> dict:
    """Diff two placements."""
    bb = list(before.get("sku_bin", []))
    ab = list(after.get("sku_bin", []))
    n = max(len(bb), len(ab))
    code_of: dict[int, str] = {}
    name_of: dict[int, str] = {}
    if catalog is not None:
        for i, it in enumerate(catalog.get("items", [])):
            s = int(it.get("sku", i))
            code_of[s] = str(it.get("code", f"SKU{s:05d}"))
            name_of[s] = str(it.get("name", code_of[s]))
    out = []
    for s in range(n):
        f = bb[s] if s < len(bb) else None
        t = ab[s] if s < len(ab) else None
        if f != t:
            out.append({"sku": s, "code": code_of.get(s, f"SKU{s:05d}"),
                        "name": name_of.get(s, code_of.get(s, f"SKU{s:05d}")),
                        "from": f, "to": t})
    out.sort(key=lambda m: (str(m["to"]), m["sku"]))
    return {"n_moves": len(out), "moves": out}
