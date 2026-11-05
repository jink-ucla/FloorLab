"""Demo entry point: ``python -m opsr.work``.

Prints the default rule card, the textbook ruleset ids, and an A/B on
preset B at march:1 (the current way against the textbook
abc/batch/largest_gap/arrival ruleset). Exits 0.
"""

from __future__ import annotations


def _summarize(name, out):
    metrics = out.get("metrics", {})
    return (f"{name}: violations={metrics.get('violations')} "
            f"errors={metrics.get('policy_errors')} "
            f"due={metrics.get('n_orders_due')} "
            f"on_time={metrics.get('n_on_time')} "
            f"late={metrics.get('n_late')} "
            f"unshipped={metrics.get('n_unshipped')} "
            f"reward={out.get('reward'):.3f}")


def main():
    from opsr.work.cards import rule_lines
    from opsr.work.rules import default_rules
    from opsr.work.textbook import textbook_rulesets

    print("default card")
    for line in rule_lines(default_rules()):
        print(f"- {line['label']}: {line['text']} [{line['badge']}]")
    print("textbook rulesets")
    base = default_rules()
    entries = textbook_rulesets(base)
    for entry in entries:
        print(f"- {entry['id']}: {entry['name']}")
    print("A/B on preset B at march:1")
    try:
        from opsr.dc.engine import simulate_dc
        from opsr.dc.scenarios import DCScenarioSpec, make_dc_scenario
        from opsr.lab.floor_config import floor_to_spec, preset_config
        from opsr.work.prepare import prepare_run
    except ImportError as exc:
        print(f"cannot build floor scenarios yet: {exc}")
        return 0
    cfg = preset_config("B")
    spec = DCScenarioSpec.from_dict(floor_to_spec(cfg))
    current = prepare_run(make_dc_scenario(spec), default_rules())
    wanted = None
    for entry in textbook_rulesets(default_rules()):
        rules = entry["rules"]
        if (rules["storage"]["method"] == "abc"
                and rules["cart"]["method"] == "k"
                and rules["walk"]["method"] == "largest_gap"
                and rules["release"]["method"] == "on_arrival"):
            wanted = entry
            break
    if wanted is None:
        print("textbook tb-abc-k-largest_gap-arrival not available")
        return 0
    print(f"textbook: {wanted['id']}")
    challenger = prepare_run(make_dc_scenario(spec), wanted["rules"])
    out_current = simulate_dc(current["scenario"], current["decide"],
                              policy_label="current-way")
    out_challenger = simulate_dc(challenger["scenario"], challenger["decide"],
                                 policy_label=wanted["id"])
    print(_summarize("current way", out_current))
    print(_summarize(wanted["id"], out_challenger))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
