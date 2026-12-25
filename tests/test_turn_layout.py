import hashlib
import json
from pathlib import Path

import pytest

from video_translate.agent import turn_layout as tl
from video_translate.models import SubtitleCue
from video_translate.subtitle.delivery import export_playback
from video_translate.subtitle.srt import read_srt


def sample():
    return [
        SubtitleCue(1, 0, 2.5, "[开学第一天]\n准备好了吗？好了"),
        SubtitleCue(2, 2.5, 4, "[开学第一天]\n那出发吧"),
    ]


def group():
    turns = [[0, 1500, "A"], [1500, 2500, "B"], [2500, 4000, "A"]]
    (g,) = tl.collect(sample(), {"turns": turns})
    g["vote"] = {"confidence": 95, "stable": True, "sides": ["R", "L", "R"]}
    for u, sides in zip(g["units"], [["R", "L"], ["R"]]):
        u["check"] = {"confidence": 95, "sides": sides, "split": True}
        u["paired"] = [{"counts": [2, 2], "pair": True} for _ in sides]
    return g


def test_serial_reply_split_and_display_only(tmp_path):
    cues = sample()
    edits = tl._approved(group())
    assert len(edits) == 2
    displayed = tl.apply(cues, edits)
    assert [c.start for c in displayed] == [0, 1.5, 2.5]
    assert all(c.text.startswith("[开学第一天]\n") for c in displayed)
    lines = [c.text.splitlines()[-1] for c in displayed]
    assert lines[1].index("好了") < lines[0].index("准备好了吗") and lines[1].index(
        "好了"
    ) < lines[2].index("那出发吧")
    src = tmp_path / "translated.srt"
    src.write_text(
        "1\n00:00:00,000 --> 00:00:02,500\n"
        + cues[0].text
        + "\n\n2\n00:00:02,500 --> 00:00:04,000\n"
        + cues[1].text
        + "\n"
    )
    data = tmp_path / "layout.json"
    data.write_text(json.dumps({"changes": {}, "turn_layout": {"edits": edits}}))
    layout = {
        "path": str(data),
        "sha256": hashlib.sha256(src.read_bytes()).hexdigest(),
        "plan_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
    }
    out = export_playback(
        src, tmp_path / "display.srt", layout=layout, version="test", viewing=True
    )
    assert "playback_warning" not in out
    assert [c.text for c in read_srt(Path(out["translated_sidecar"]))] == [
        c.text for c in displayed
    ]
    assert "好了" in Path(out["playback_ass"]).read_text()
    assert read_srt(src)[0].text == cues[0].text


def test_no_turns_locks_and_no_false_split():
    assert not tl.collect(sample(), {})
    assert not tl.collect(sample(), {"turns": [[0, 4000, "A"]]})
    assert not tl.collect(sample(), {"turns": [[0, 1500, "A"], [1500, 4000, "B"]]}, {1})
    g = group()
    g["units"][0]["check"]["split"] = False
    assert not tl._approved(g)
    g = group()
    g["units"][0]["paired"][0] = {"pair": False, "counts": [1, 1]}
    assert not tl._approved(g)
    g = group()
    g["vote"]["stable"] = False
    assert not tl._approved(g)
    with pytest.raises(ValueError):
        tl.apply([SubtitleCue(1, 0, 2.5, "用户另改的句子")], tl._approved(group()))


def test_echo_requires_independent_semantic_support():
    g = group()
    g["units"][0]["echo"] = "准备好了吗？"
    assert not tl._approved(g)
    g["units"][0]["repeat"] = {"action": "same", "confidence": 97}
    assert tl._approved(g)


def test_last_cutaway_returns_to_centre():
    g = group()
    g["units"].reverse()
    g["units"][0]["parts"][0][3] = "B"
    g["units"][0]["check"]["sides"] = ["L"]
    g["vote"]["sides"] = ["L", "R", "L"]
    g["units"][1]["paired"][-1] = {"pair": False, "counts": [1, 1]}
    assert tl._approved(g)[-1]["blocks"][-1][2] == "好了"
