"""LOOP2: Muse sees each round's trial results before the next round (mock only)."""

from opsr.lab import improve as imp
from tests.improve_stubs import (StubDeps, StubMuse, idea_node, make_calibration,
                                 make_config, reply_text)

ROUND_NODES = [
    [("storage", "abc", {"split": [30, 70]}), ("storage", "abc", {"split": [40, 60]}),
     ("storage", "top_n", {"n": 100}), ("storage", "top_n", {"n": 200})],
    [("cart", "k", {"k": 4}), ("cart", "k", {"k": 6}),
     ("zones", "zones", {"k": 2, "split": "picks"}), ("release", "by_truck", {})],
    [("cart", "small_only", {"k": 4, "max_lines": 2}),
     ("cart", "small_only", {"k": 4, "max_lines": 3}),
     ("storage", "top_n", {"n": 300}), ("walk", "combined", {})],
]


def _reply(nodes, tag):
    return reply_text([
        {"lever": "lever-%s%d" % (tag, i), "label": "%s %d" % (tag, i),
         "patch": {"rules": {rule: idea_node(rule, method, params)}},
         "explanation": "The crew keeps orders moving."}
        for i, (rule, method, params) in enumerate(nodes)])


class CountingDeps(StubDeps):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.screened_ids = []

    def screen_many(self, config, proposals, **kwargs):
        self.screened_ids.extend(p["id"] for p in proposals or [])
        return super().screen_many(config, proposals, **kwargs)


def _run():
    muse = StubMuse(rounds=[_reply(n, t) for n, t in
                            zip(ROUND_NODES, ("a", "b", "c"))])
    screen = {}
    for rnd in (1, 2, 3):
        for i in range(1, 5):
            screen["r%di%d" % (rnd, i)] = {"wins": 7 - i, "n": 8, "d_late": -i,
                                           "d_ph_pct": -1.5 * i, "d_p90": -0.5 * i}
    # r1i4 loses on the trial days (wins 3/8).
    screen["r1i4"]["wins"] = 3
    deps = CountingDeps(muse=muse, screen=screen)
    result = imp.run_improvement(make_config(), make_calibration(deps.base_hash),
                                 deps=deps)
    return result, deps, muse


def test_round2_prompt_has_round1_results():
    _, _, muse = _run()
    user2 = muse.prompts[1]["user"]
    assert "wins 6/8" in user2 and "wins 5/8" in user2 and "wins 4/8" in user2
    assert "wins 3/8" in user2
    assert user2.count("Earlier idea lever") == 4
    assert "screened in" in user2 and "screened out" in user2
    assert "won on the trial days" in user2 and "lost on the trial days" in user2
    assert "Earlier idea" not in muse.prompts[0]["user"]


def test_round3_prompt_has_rounds_1_and_2():
    _, _, muse = _run()
    user3 = muse.prompts[2]["user"]
    assert user3.count("Earlier idea lever") == 8
    assert "lever-a0" in user3 and "lever-b3" in user3


def test_no_prompt_leaks_verification_or_days():
    _, _, muse = _run()
    for p in muse.prompts:
        text = (p["system"] + p["user"]).lower()
        for bad in ("held", "verified", "november:", "march:", "not tested"):
            assert bad not in text, bad


def test_each_idea_screened_once():
    result, deps, muse = _run()
    assert muse.calls == 3
    assert deps.screen_calls == 3
    assert len(deps.screened_ids) == 12
    assert len(set(deps.screened_ids)) == 12
    assert result["counts"]["proposed"] == 12
