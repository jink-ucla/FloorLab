"""GOAL_AB2: the goal planner, keyword matcher and POST /api/v4/goal/plan."""

import io
import json
from types import SimpleNamespace

import pytest

from opsr.lab import goals, muse
from opsr.studio import v4_routes


@pytest.mark.parametrize("text,goal", [
    ("I want shorter walks", "walking"),
    ("reduce the travel distance", "walking"),
    ("동선을 줄이고 싶어요", "walking"),
    ("이동 거리", "walking"),
    ("too many orders are late", "turnaround"),
    ("ship faster", "turnaround"),
    ("shorter lead time", "turnaround"),
    ("납기를 맞추고 싶다", "turnaround"),
    ("리드타임 단축", "turnaround"),
    ("cut the cost", "cost"),
    ("save money", "cost"),
    ("비용 절감", "cost"),
    ("원가", "cost"),
    ("we have too many people", "crew"),
    ("fewer staff", "crew"),
    ("인원 줄이기", "crew"),
    ("인력", "crew"),
    ("more productivity", "labour"),
    ("fewer hours", "labour"),
    ("효율을 높이고 싶다", "labour"),
    ("시간 절약", "labour"),
    ("make it better", "everything"),
    ("calculate everything", "everything"),
    ("", "everything"),
])
def test_keyword_matcher(text, goal):
    assert goals.match_goal(text) == goal


def test_mock_mode_uses_keywords_without_muse(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("Muse must not be called in mock mode")
    monkeypatch.setattr(muse, "call_muse", boom)
    for mode in ("mock", "off"):
        plan = goals.plan_goal("shorter walks", mode=mode)
        assert plan["source"] == "keywords" and plan["goal"] == "walking"
        assert plan["levers"] == ["storage", "cart", "walk", "zones"]
        assert plan["why"] == goals.detail_sentence("walking")


def test_mock_reply_passes_the_validator():
    raw = json.loads(muse.MOCK_REPLIES["goal"][0])
    plan = goals.check_plan_reply(raw)
    assert plan == {"goal": "walking", "levers": ["storage", "walk"],
                    "why": raw["why"]}
    assert muse.ROLE_SETTINGS["goal"] == {"effort": "low",
                                          "max_output_tokens": 1500}


def _live(monkeypatch, text, error=None):
    seen = {}

    def fake(role, system, user, **kw):
        seen.update(role=role, system=system, user=user)
        return SimpleNamespace(text=text, error=error, mode="live")
    monkeypatch.setattr(muse, "call_muse", fake)
    return seen


def test_live_reply_is_used(monkeypatch):
    reply = json.dumps({"goal": "labour", "levers": ["walk", "storage"],
                        "why": "Fewer wasted steps frees time."})
    seen = _live(monkeypatch, reply)
    plan = goals.plan_goal("do more with the same hours", mode="live")
    assert plan == {"goal": "labour", "levers": ["storage", "walk"],
                    "why": "Fewer wasted steps frees time.",
                    "source": "muse"}
    assert seen["role"] == "goal"
    assert "do more with the same hours" in seen["user"]
    assert "nothing else" in seen["system"]


@pytest.mark.parametrize("text", [
    "not json at all",
    json.dumps({"goal": "teleport", "levers": ["walk"], "why": "x"}),
    json.dumps([1, 2]),
    "",
])
def test_bad_reply_falls_back(monkeypatch, text):
    _live(monkeypatch, text)
    plan = goals.plan_goal("shorter walks", mode="live")
    assert plan["source"] == "keywords" and plan["goal"] == "walking"


TRUCK = ("We keep missing the 4 pm truck in November and customers "
         "complain. Don't touch our crew.")


def test_off_goal_lever_is_dropped():
    raw = {"goal": "turnaround",
           "levers": ["storage", "cart", "walk", "zones", "release"],
           "why": "Orders leave sooner."}
    plan = goals.check_plan_reply(raw)
    assert plan["goal"] == "turnaround"
    assert plan["levers"] == ["cart", "walk", "zones", "release"]


@pytest.mark.parametrize("levers", [["storage"], ["crew"], [], "walk"])
def test_only_off_goal_levers_get_the_full_list(levers):
    plan = goals.check_plan_reply({"goal": "turnaround", "levers": levers,
                                   "why": "x"})
    assert plan["levers"] == goals._full_levers("turnaround")


def test_invalid_goal_is_still_rejected():
    assert goals.check_plan_reply({"goal": "teleport", "levers": ["walk"]}) is None


@pytest.mark.parametrize("text", [TRUCK, "출고가 자주 늦어요"])
def test_lateness_words_map_to_turnaround(text):
    assert goals.match_goal(text) == "turnaround"


def test_prompt_lists_levers_per_goal():
    _, user = goals._plan_prompt("x", None)
    assert ("- turnaround: Faster turnaround (orders ready sooner and fewer "
            "late); may change: release, cart, walk, zones, pickup") in user
    assert "Choose levers only from the chosen goal's list." in user


def test_error_falls_back(monkeypatch):
    _live(monkeypatch, "", error="cache miss")
    plan = goals.plan_goal("cut the cost", mode="live")
    assert plan["source"] == "keywords" and plan["goal"] == "cost"


def test_why_with_digits_uses_the_goal_detail(monkeypatch):
    reply = json.dumps({"goal": "walking", "levers": ["walk"],
                        "why": "Saves 40 percent of steps."})
    _live(monkeypatch, reply)
    plan = goals.plan_goal("walk less", mode="live")
    assert plan["source"] == "muse"
    assert plan["why"] == goals.detail_sentence("walking")


def test_everything_always_gets_all_six_levers(monkeypatch):
    reply = json.dumps({"goal": "everything", "levers": ["walk"],
                        "why": "Look at the whole floor."})
    _live(monkeypatch, reply)
    plan = goals.plan_goal("anything", mode="live")
    assert plan["levers"] == ["storage", "cart", "walk", "zones", "release",
                              "pickup"]


# --- route ---------------------------------------------------------------

class _Headers(dict):
    def get(self, key, default=None):
        for k, v in self.items():
            if k.lower() == key.lower():
                return v
        return default


class _Handler:
    def __init__(self, body):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.path = "/api/v4/goal/plan"
        self.headers = _Headers({"Content-Length": str(len(data))})
        self.rfile = io.BytesIO(data)
        self.sent = None

    def _send_json(self, obj, status=200):
        self.sent = (status, obj)


def _post(body):
    h = _Handler(body)
    v4_routes.dispatch(h, "POST", "/api/v4/goal/plan")
    return h.sent


def test_route_shape():
    status, obj = _post({"text": "shorter walks please", "mode": "mock"})
    assert status == 200
    assert set(obj) == {"goal", "label", "detail", "metric_label", "levers",
                        "locked", "why", "source"}
    assert obj["goal"] == "walking" and obj["label"] == "Shorter walks"
    assert obj["metric_label"] == "Walked a day"
    assert obj["source"] == "keywords"
    assert [x["id"] for x in obj["levers"]] == ["storage", "cart", "walk",
                                                "zones"]
    assert [x["id"] for x in obj["locked"]] == ["release", "pickup", "crew"]
    assert all(set(x) == {"id", "label"} for x in obj["levers"] + obj["locked"])


def test_route_everything_locks_crew():
    status, obj = _post({"text": "just make it better", "mode": "mock"})
    assert status == 200 and obj["goal"] == "everything"
    assert [x["id"] for x in obj["locked"]] == ["crew"]


def test_route_accepts_config_and_story():
    from opsr.lab.floor_config import preset_config
    status, obj = _post({"text": "fewer people", "mode": "mock",
                         "config": preset_config("B")})
    assert status == 200 and obj["goal"] == "crew"
    status, obj = _post({"text": "fewer people", "mode": "mock",
                         "story": "no-such-story"})
    assert status == 200


@pytest.mark.parametrize("body", [
    {"text": ""},
    {"text": "   "},
    {},
    {"text": 5},
    {"text": "x" * 601},
    {"text": "walk", "config": "not an object"},
])
def test_route_rejects_bad_text(body):
    status, obj = _post(body)
    assert status == 400 and "error" in obj


def test_route_text_at_the_limit_is_fine():
    status, _ = _post({"text": "w" * 600, "mode": "mock"})
    assert status == 200


def test_route_body_limit():
    route = [r for r in v4_routes.ROUTES if r[1] == r"^/api/v4/goal/plan$"]
    assert route and route[0][0] == "POST" and route[0][3] == "json"
    assert route[0][4] == 1_000_000
