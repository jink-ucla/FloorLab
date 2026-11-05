"""Animated, trace-driven browser replay.

Builds animation payloads (see :mod:`opsr.replay.anim`) from
``opsr-trace-1`` traces and writes a single self-contained HTML file that
plays them with the OpsFloor engine (inline CSS/JS, no external URLs).
"""

from __future__ import annotations

import argparse
import difflib
import html as _html
import json
from pathlib import Path
from typing import Any

from opsr.replay.anim import build_payload

SHIFT_START_HOUR = 8  # shift starts at 08:00 for the clock display

_ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _worker_kind(pick_speed: float, pack_speed: float) -> str:
    """Skill type used for colouring: picker / packer / flex."""
    try:
        ps = float(pick_speed)
    except (TypeError, ValueError):
        ps = 0.0
    try:
        qs = float(pack_speed)
    except (TypeError, ValueError):
        qs = 0.0
    if ps > 0 and not (qs > 0):
        return "picker"
    if qs > 0 and not (ps > 0):
        return "packer"
    return "flex"


def _load_asset(name: str) -> str:
    """Read an engine asset (floor.css / floor.js) for inlining."""
    return (_ASSETS_DIR / name).read_text(encoding="utf-8")


_PAGE_CSS = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body { font-family: Verdana, Geneva, Tahoma, sans-serif; background: #0b1220;
  color: #e7eefb; margin: 0 auto; padding: 10px 12px 24px; max-width: 1600px; }
header h1 { margin: 0; font-size: 20px; }
header p { margin: 2px 0 8px; color: #9db0cf; font-size: 12px; }
header p.subtitle { color: #e7eefb; font-size: 13px; margin: 2px 0 8px; }
section.card { background: #111c33; border: 1px solid #26365a;
  border-radius: 10px; padding: 10px; margin-top: 10px; }
section.card h2 { margin: 0 0 6px; font-size: 15px; }
table.metrics { border-collapse: collapse; font-size: 12px; width: 100%; }
table.metrics th, table.metrics td { border: 1px solid #26365a; padding: 4px 8px; text-align: right; }
table.metrics th:first-child, table.metrics td:first-child { text-align: left; }
table.metrics th { color: #9db0cf; }
table.diff { border-collapse: collapse; font-size: 12px; width: 100%; table-layout: fixed; }
table.diff th, table.diff td { border: 1px solid #26365a; padding: 2px 8px; text-align: left;
  overflow-wrap: anywhere; }
table.diff th { color: #9db0cf; width: 44px; }
table.diff td.add { background: rgba(34,197,94,.16); }
table.diff td.del { background: rgba(248,113,113,.16); }
table.diff tr.skip td { color: #5b6f93; text-align: center; font-style: italic; }
pre.code { font-size: 12px; white-space: pre-wrap; margin: 0; font-family: Consolas, monospace; }
"""

_BOOT_JS = """
(function () {
  function q(name, def) {
    var m = new RegExp("[?&]" + name + "=([^&]*)").exec(location.search);
    return m ? decodeURIComponent(m[1]) : def;
  }
  var payloads = JSON.parse(document.getElementById('replay-data').textContent).payloads;
  var t = parseFloat(q("t", "0")) || 0;
  var play = q("play", "0") === "1";
  var speed = parseInt(q("speed", "15"), 10) || 15;
  OpsFloor.mount(document.getElementById("replay"), payloads, { t: t, play: play, speed: speed });
})();
"""


def _metrics_rows(traces: list[dict[str, Any]], labels: list[str]) -> str:
    keys = [
        "reward",
        "n_orders",
        "n_done",
        "on_time_rate",
        "weighted_on_time_rate",
        "mean_cycle_time",
        "overtime_minutes",
        "operating_cost",
        "violations",
        "policy_errors",
    ]
    out = ['<table class="metrics"><tr><th>metric</th>']
    for lab in labels:
        out.append(f"<th>{_html.escape(str(lab))}</th>")
    out.append("</tr>")
    for k in keys:
        out.append(f"<tr><td>{_html.escape(k)}</td>")
        for tr in traces:
            if k == "reward":
                v = tr.get("reward")
            else:
                v = (tr.get("metrics") or {}).get(k)
            if v is None:
                cell = "&mdash;"
            elif isinstance(v, float):
                cell = f"{v:.4f}"
            else:
                cell = _html.escape(str(v))
            out.append(f"<td>{cell}</td>")
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def _diff_html(sources: list[str], labels: list[str]) -> str:
    """Side-by-side diff of first vs last source, long runs collapsed."""
    if not sources or len(sources) < 2:
        return ""
    a = sources[0].splitlines()
    b = sources[-1].splitlines()
    fa = labels[0] if labels else "before"
    fb = labels[-1] if labels else "after"
    if a == b:
        return '<section class="card"><h2>Code diff</h2><p>No differences.</p></section>'
    sm = difflib.SequenceMatcher(None, a, b)
    context = 3
    # Collect hunks (change blocks expanded with context), merge overlaps.
    groups: list[list[int]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        groups.append([max(0, i1 - context), min(len(a), i2 + context),
                       max(0, j1 - context), min(len(b), j2 + context)])
    merged: list[list[int]] = []
    for g in groups:
        if merged and g[0] <= merged[-1][1] and g[2] <= merged[-1][3]:
            merged[-1][1] = max(merged[-1][1], g[1])
            merged[-1][3] = max(merged[-1][3], g[3])
        else:
            merged.append(g)
    rows: list[str] = []
    la = lb = 0  # consumed line counts for skip accounting
    for gi, (i1, i2, j1, j2) in enumerate(merged):
        if gi == 0 and (i1 > 0 or j1 > 0):
            rows.append(
                f'<tr class="skip"><td colspan="4">&#8942; {max(i1, j1)} unchanged lines above &#8942;</td></tr>')
        elif gi > 0:
            gap_a = i1 - merged[gi - 1][1]
            gap_b = j1 - merged[gi - 1][3]
            gap = max(gap_a, gap_b)
            if gap > 0:
                rows.append(
                    f'<tr class="skip"><td colspan="4">&#8942; {gap} unchanged lines &#8942;</td></tr>')
        for tag, ai1, ai2, bj1, bj2 in sm.get_opcodes():
            if ai2 <= i1 or ai1 >= i2:
                continue
            lo_a, hi_a = max(ai1, i1), min(ai2, i2)
            lo_b, hi_b = max(bj1, j1), min(bj2, j2)
            if tag == "equal":
                for k in range(hi_a - lo_a):
                    rows.append(
                        f"<tr><td>{lo_a + k + 1}</td>"
                        f"<td><pre class=\"code\">{_html.escape(a[lo_a + k])}</pre></td>"
                        f"<td>{lo_b + k + 1}</td>"
                        f"<td><pre class=\"code\">{_html.escape(b[lo_b + k])}</pre></td></tr>")
            elif tag == "delete":
                for k in range(lo_a, hi_a):
                    rows.append(
                        f"<tr><td>{k + 1}</td><td class=\"del\"><pre class=\"code\">"
                        f"{_html.escape(a[k])}</pre></td><td></td><td></td></tr>")
            elif tag == "insert":
                for k in range(lo_b, hi_b):
                    rows.append(
                        f"<tr><td></td><td></td><td>{k + 1}</td><td class=\"add\"><pre class=\"code\">"
                        f"{_html.escape(b[k])}</pre></td></tr>")
            else:  # replace
                span = max(hi_a - lo_a, hi_b - lo_b)
                for k in range(span):
                    if lo_a + k < hi_a:
                        left = (f"<td>{lo_a + k + 1}</td><td class=\"del\"><pre class=\"code\">"
                                f"{_html.escape(a[lo_a + k])}</pre></td>")
                    else:
                        left = "<td></td><td></td>"
                    if lo_b + k < hi_b:
                        right = (f"<td>{lo_b + k + 1}</td><td class=\"add\"><pre class=\"code\">"
                                 f"{_html.escape(b[lo_b + k])}</pre></td>")
                    else:
                        right = "<td></td><td></td>"
                    rows.append(f"<tr>{left}{right}</tr>")
        la, lb = i2, j2
    tail = max(len(a) - la, len(b) - lb)
    if tail > 0:
        rows.append(
            f'<tr class="skip"><td colspan="4">&#8942; {tail} unchanged lines below &#8942;</td></tr>')
    return (
        '<section class="card"><h2>Code diff</h2>'
        f'<table class="diff"><tr><th></th><th>{_html.escape(str(fa))}</th>'
        f'<th></th><th>{_html.escape(str(fb))}</th></tr>'
        + "".join(rows) + "</table></section>"
    )


def build_replay(
    traces: list[dict[str, Any]],
    labels: list[str],
    out_path: str | Path,
    *,
    sources: list[str] | None = None,
    title: str = "Ops Rehearsal replay",
) -> Path:
    """Write a self-contained animated HTML replay for the given traces."""
    if len(traces) != len(labels):
        raise ValueError("traces and labels must have the same length")
    if not traces:
        raise ValueError("at least one trace is required")
    if sources is not None and len(sources) == len(traces):
        per_trace_sources: list[str | None] = list(sources)
    elif sources:
        per_trace_sources = [None] * len(traces)
        per_trace_sources[0] = sources[0]
        per_trace_sources[-1] = sources[-1]
    else:
        per_trace_sources = [None] * len(traces)
    payloads = [
        build_payload(tr, lab, source=src)
        for tr, lab, src in zip(traces, labels, per_trace_sources)
    ]
    payload = {"title": title, "payloads": payloads}
    data_json = json.dumps(payload, separators=(",", ":"))

    diff_section = _diff_html(sources, labels) if sources else ""
    metrics_table = _metrics_rows(traces, labels)
    scenarios = sorted({str((tr.get("meta") or {}).get("scenario", "?")) for tr in traces})
    if len(scenarios) == 1:
        subtitle = f"Comparing {' vs '.join(str(l) for l in labels)} on scenario {scenarios[0]}"
    else:
        subtitle = f"Comparing {' vs '.join(str(l) for l in labels)} (scenarios {', '.join(scenarios)})"
    engine_css = _load_asset("floor.css")
    engine_js = _load_asset("floor.js")
    page = (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_html.escape(title)}</title>\n<style>{_PAGE_CSS}\n{engine_css}</style>\n</head>\n<body>\n"
        f"<header><h1>{_html.escape(title)}</h1>"
        f'<p class="subtitle">{_html.escape(subtitle)}</p>'
        "<p>Animated replay. Press play, drag the scrubber, or use space / arrow keys.</p></header>\n"
        '<main id="replay"></main>\n'
        f'<section class="card"><h2>Metrics</h2>{metrics_table}</section>\n'
        f"{diff_section}\n"
        f'<script type="application/json" id="replay-data">{data_json}</script>\n'
        f"<script>{engine_js}</script>\n<script>{_BOOT_JS}</script>\n</body>\n</html>\n"
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> Path:
    """CLI: simulate programs or load trace files, then build the replay."""
    ap = argparse.ArgumentParser(description="Build an animated browser replay.")
    ap.add_argument("--scenario", default="base:101")
    ap.add_argument("--overrides", default="{}")
    ap.add_argument("--programs", nargs="*", default=[])
    ap.add_argument("--traces", nargs="*", default=[])
    ap.add_argument("--labels", nargs="*", default=[])
    ap.add_argument("--out", default="results/replay.html")
    ap.add_argument("--title", default="Ops Rehearsal replay")
    args = ap.parse_args(argv)
    labels = list(args.labels)
    sources: list[str] | None = None
    traces: list[dict[str, Any]] = []
    if args.traces:
        for p in args.traces:
            obj = json.loads(Path(p).read_text(encoding="utf-8"))
            if isinstance(obj, dict) and obj.get("schema") == "opsr-trace-1":
                traces.append(obj)
            elif isinstance(obj, dict) and isinstance(obj.get("trace"), dict):
                traces.append(obj["trace"])
            else:
                traces.append(obj)
        if not labels:
            labels = [Path(p).stem for p in args.traces]
    elif args.programs:
        from opsr.policy.sandbox import load_policy  # lazy: keeps import light
        from opsr.sim import engine as _engine
        from opsr.sim import scenarios as _scen

        overrides = json.loads(args.overrides) if args.overrides else {}
        spec = _scen.parse_spec(args.scenario)
        if overrides:
            base_over = dict(getattr(spec, "overrides", {}) or {})
            base_over.update(overrides)
            spec = _scen.ScenarioSpec(family=spec.family, seed=spec.seed, overrides=base_over)
        scenario = _scen.make_scenario(spec)
        sources = []
        for p in args.programs:
            src = Path(p).read_text(encoding="utf-8")
            sources.append(src)
        if not labels:
            labels = [Path(p).stem for p in args.programs]
        for src, lab in zip(sources, labels):
            decide = load_policy(src)
            result = _engine.simulate(scenario, decide, record_trace=True, policy_label=lab)
            assert result["trace"] is not None
            traces.append(result["trace"])
    else:
        raise SystemExit("provide --traces and/or --programs")
    if len(labels) != len(traces):
        raise SystemExit("labels must match traces/programs in number")
    return build_replay(traces, labels, args.out, sources=sources, title=args.title)


if __name__ == "__main__":
    main()
