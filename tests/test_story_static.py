"""Static checks for the FloorLab v4 story assets (run RV).

None of the story_*.js files, comments included, may contain hover-only
devices, remote loads, module syntax or emoji.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "opsr" / "replay" / "assets"

# "legend" is not banned: each stage has a legend in plain words under it
# (story_floor.js buildLegend), shown in the page, not a hover device.
BANNED = ["title=", ".title", "tooltip", "mouseover",
          "mousemove", "pointermove", "blink", "http", "import", "require"]


def _story_files() -> list:
    return sorted(ASSETS.glob("story_*.js"))


def test_story_files_exist() -> None:
    names = [p.name for p in _story_files()]
    assert "story_floor.js" in names
    assert "story_scenes.js" in names
    assert "story_views.js" in names


def test_no_banned_strings() -> None:
    bad: list = []
    for path in _story_files():
        text = path.read_text(encoding="utf-8")
        low = text.lower()
        for token in BANNED:
            if token in low:
                bad.append(f"{path.name}: {token}")
    assert not bad, "; ".join(bad)


def test_no_emoji() -> None:
    bad: list = []
    for path in _story_files():
        text = path.read_text(encoding="utf-8")
        for i, ch in enumerate(text):
            if ord(ch) >= 0x1F000:
                bad.append(f"{path.name}@{i}: U+{ord(ch):X}")
                break
    assert not bad, "; ".join(bad)


def test_no_band_draw_below_633() -> None:
    """Scene/view painters must not hard-code drawing into the band."""
    bad: list = []
    for name in ("story_scenes.js", "story_views.js"):
        text = (ASSETS / name).read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if s.startswith("//") or s.startswith("*"):
                continue
            for tok in ("633", "720"):
                if tok in line and ("fillRect" in line or "arc(" in line):
                    bad.append(f"{name}:{lineno}")
    assert not bad, "; ".join(bad)
