"""Plain-word rule cards (FloorLab v4, SPEC §4.6)."""

from __future__ import annotations

import copy

from opsr.work.rules import RULE_ORDER, VOCAB

MESSAGES = {
    "en": {
        "badge_default": "default - confirm",
        "badge_owner": "you said",
        "badge_photo": "from your photo",
        "badge_file": "from your file",
        "badge_muse": "Muse proposed",
        "badge_textbook": "textbook rule",
        "badge_confirmed_suffix": " \u00b7 confirmed",
        "label_storage": "Where items live",
        "label_cart": "Orders per cart",
        "label_walk": "Walking order",
        "label_zones": "Who works where",
        "label_release": "When work is released",
        "label_restock": "Restocking",
        "label_crew": "Crew",
        "info_restock": "Shelves are topped up before the shift.",
        "info_crew": ("{n_pickers} pickers and {n_packers} packers. "
                      "After the shift, the crew finishes orders "
                      "for trucks still to come."),
    },
}


def msg(mid: str, lang: str = "en", **slots) -> str:
    """Look up a message id with English fallback and format slots."""
    table = MESSAGES.get(lang, MESSAGES["en"])
    text = table.get(mid, MESSAGES["en"].get(mid, mid))
    if slots:
        return text.format(**slots)
    return text


def _eff_lang(lang: str) -> str:
    return lang if lang in MESSAGES else "en"


def _badge(frm: str, confirmed: bool, lang: str = "en") -> str:
    _ = _eff_lang(lang)
    base_map = {
        "owner": msg("badge_owner", "en"),
        "photo": msg("badge_photo", "en"),
        "file": msg("badge_file", "en"),
        "muse": msg("badge_muse", "en"),
        "textbook": msg("badge_textbook", "en"),
    }
    if frm == "default" and not confirmed:
        return msg("badge_default", "en")
    if frm == "default":
        base = "default"
    else:
        base = base_map.get(frm, frm)
    if confirmed:
        base += msg("badge_confirmed_suffix", "en")
    return base


def _render(rule: str, method: str, params: dict) -> tuple:
    """Return (text, short, practice) in plain words."""
    practice = VOCAB[rule]["methods"][method].get("practice", "")
    short_tpl = VOCAB[rule]["methods"][method].get("short", "")
    try:
        short = short_tpl.format(**params)
    except (KeyError, IndexError):
        short = short_tpl
    if rule == "storage":
        if method == "by_arrival":
            text = "Items go wherever there is room on the shelf."
        elif method == "by_category":
            text = "Items are grouped by family so look-alikes sit together."
        elif method == "popularity":
            text = "Fast-moving items sit nearest PACK to cut walking."
        elif method == "abc":
            text = ("Best-sellers sit in the nearest bins "
                    "and the rest sit further back.")
        else:  # top_n
            text = (f"The top {params.get('n')} best-sellers sit "
                    "in the bins nearest PACK.")
    elif rule == "cart":
        if method == "one":
            text = "Each cart carries one order per trip."
        elif method == "k":
            text = f"Each cart carries up to {params.get('k')} orders per trip."
        else:  # small_only
            text = (f"Small orders ({params.get('max_lines')} lines or fewer) "
                    f"share a cart, up to {params.get('k')} per trip.")
    elif rule == "walk":
        if method == "as_printed":
            if params.get("print_order") == "address":
                text = "Pick in the printed list order by shelf address."
            else:
                text = "Pick in the printed list order by item code."
        elif method == "s_shape":
            text = "Snake up and down every aisle without skipping ends."
        elif method == "largest_gap":
            text = "Skip the far ends of aisles with the biggest gap."
        elif method == "combined":
            text = "Snake where it pays and skip far ends where it does not."
        else:  # return
            text = "Walk in and out of each aisle from the same end."
    elif rule == "zones":
        if method == "free":
            text = "Anyone picks anywhere on the floor."
        else:
            text = (f"The floor is split into {params.get('k')} zones "
                    "with one picker each.")
    else:  # release
        if method == "on_arrival":
            text = "Orders start as they arrive, first come first served."
        elif method == "waves":
            text = (f"Orders are released together "
                    f"every {params.get('wave_min')} minutes.")
        else:  # by_truck
            text = "Pick the earliest truck's orders first."
    return text, short, practice


def rule_lines(rules, floor=None, *, lang: str = "en") -> list:
    """Five rule lines in canonical order with badges."""
    _ = _eff_lang(lang)
    lines = []
    for rule in RULE_ORDER:
        entry = rules[rule]
        method = entry.get("method")
        params = entry.get("params", {})
        frm = entry.get("from", "default")
        confirmed = bool(entry.get("confirmed", False))
        text, short, practice = _render(rule, method, params)
        lines.append({
            "rule": rule,
            "label": msg(f"label_{rule}", "en"),
            "text": text,
            "short": short,
            "practice": practice,
            "from": frm,
            "confirmed": confirmed,
            "badge": _badge(frm, confirmed),
            "show_with_truck": rule == "zones",
        })
    return lines


def _crew_counts(floor) -> tuple:
    if isinstance(floor, dict) and isinstance(floor.get("people"), list):
        people = floor["people"]
        n_pick = sum(1 for p in people
                     if isinstance(p, dict) and p.get("role") == "picker")
        n_pack = sum(1 for p in people
                     if isinstance(p, dict) and p.get("role") == "packer")
        return n_pick, n_pack
    return 2, 1


def info_lines(floor, lang: str = "en") -> list:
    """Restock and crew info lines."""
    _ = _eff_lang(lang)
    n_pickers, n_packers = _crew_counts(floor)
    return [
        {"id": "restock", "label": msg("label_restock", "en"),
         "text": msg("info_restock", "en")},
        {"id": "crew", "label": msg("label_crew", "en"),
         "text": msg("info_crew", "en", n_pickers=n_pickers,
                     n_packers=n_packers)},
    ]


def change_lines(base, new) -> list:
    """One entry per changed rule with before/after texts."""
    from opsr.work.rules import changed_rules

    out = []
    for rule in changed_rules(base, new):
        b = base[rule]
        n = new[rule]
        b_text, b_short, _ = _render(rule, b.get("method"),
                                     b.get("params", {}))
        n_text, n_short, practice = _render(rule, n.get("method"),
                                            n.get("params", {}))
        out.append({
            "rule": rule,
            "label": msg(f"label_{rule}", "en"),
            "from_text": b_text,
            "to_text": n_text,
            "from_short": b_short,
            "to_short": n_short,
            "practice": practice,
        })
    return out


def _default_params(rule: str, method: str) -> dict:
    out = {}
    for key, spec in VOCAB[rule]["methods"][method]["params"].items():
        out[key] = copy.deepcopy(spec["default"])
    return out


def vocabulary(lang: str = "en") -> list:
    """All rules with every method option and default params."""
    _ = _eff_lang(lang)
    out = []
    for rule in RULE_ORDER:
        options = []
        for method in VOCAB[rule]["methods"]:
            params = _default_params(rule, method)
            text, short, _ = _render(rule, method, params)
            options.append({
                "method": method,
                "params": params,
                "text": text,
                "short": short,
                "proposable": bool(
                    VOCAB[rule]["methods"][method].get("proposable", True)),
            })
        out.append({"rule": rule, "options": options})
    return out
