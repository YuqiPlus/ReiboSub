from dataclasses import replace

import pytest

from video_translate.agent.column_srt import _width, compose, render
from video_translate.agent.stable_lanes import stable_srt
from video_translate.hybrid23.layout import paired_states
from video_translate.models import SubtitleCue


def panel(n, start, end, x, ko, zh, role="D", **extra):
    return dict(order=n, a=start, b=end, ids=[n], t=ko, role=role, x=x, zh=zh, **extra)


def fixture(rows, turns):
    trace = {
        "rows": rows,
        "spans": [
            {"id": r["order"], "xy": [r["x"], 400] if r["x"] else None} for r in rows
        ],
    }

    def cues(field):
        return [
            SubtitleCue(i + 1, a / 1000, b / 1000, "\n".join(r[field] for r in live))
            for i, (a, b, live) in enumerate(paired_states(rows))
        ]

    return cues("zh"), cues("t"), trace, {"turns": turns}


def three():
    return fixture(
        [
            panel(1, 0, 3600, 820, "거기요", "那边"),
            panel(2, 1000, 4400, 180, "여기요", "这边"),
            panel(3, 2000, 4800, 500, "가운데", "中间"),
            panel(4, 0, 4800, 720, "[모두]", "[众人]", role="C"),
        ],
        [(0, 1000, "one"), (1000, 2000, "two"), (2000, 4800, "three")],
    )


def test_three_speakers_stay_aligned_below_caption():
    args = three()
    srt, review = render(*args)
    assert review[0]["status"] == "columns"
    chunks = srt.strip().split("\n\n")
    assert len(chunks) == 5
    offsets = {}
    for chunk in chunks:
        _, _, note, line = chunk.splitlines()
        assert note == "[众人]" and _width(line) == 96
        for name in ("这边", "中间", "那边"):
            if name in line:
                offsets.setdefault(name, set()).add(_width(line.split(name)[0]))
    assert all(len(x) == 1 for x in offsets.values())
    assert offsets["这边"].pop() < offsets["中间"].pop() < offsets["那边"].pop()


def test_pair_uses_existing_voice_text_and_keeps_its_edges():
    rows = [
        panel(0, 0, 1600, None, "어제부터 왔어요", "从昨天就来了", source="asr310"),
        panel(1, 200, 3400, 710, "어제부터", "从昨天"),
        panel(2, 200, 3400, 750, "왔어요", "就来了"),
        panel(
            3, 1600, 3600, None, "네 진짜 놀랐어요", "是的真的吓到了", source="asr310"
        ),
        panel(4, 1900, 3400, 230, "진짜 놀랐어요", "真的吓到了"),
    ]
    args = fixture(rows, [(0, 1600, "a"), (1600, 3600, "b")])
    srt, report = render(*args)
    assert report[0]["status"] == "columns"
    lines = [c.splitlines()[2] for c in srt.strip().split("\n\n")]
    assert lines[0] == lines[1] and lines[2] == lines[3]
    assert lines[2].count("真的吓到了") == 1 and lines[2].count("从昨天") == 1
    assert "从昨天" not in lines[-1] and "是的真的吓到了" in lines[-1]
    rows[1]["zh"] = "从去年"
    changed = fixture(rows, args[-1]["turns"])
    assert render(*changed)[0] == stable_srt(changed[0])


@pytest.mark.parametrize("reason", ["same", "locked", "missing", "stale", "crowded"])
def test_whole_scene_falls_back(reason):
    args = three()
    locked = set()
    if reason == "same":
        args[3]["turns"] = [(0, 4800, "one")]
    elif reason == "locked":
        locked.add(3)
    elif reason == "missing":
        args[2]["spans"][0]["xy"] = None
    elif reason == "stale":
        args[1][1] = replace(args[1][1], text="changed")
    else:
        for i, cue in enumerate(args[0]):
            args[0][i] = replace(cue, text=cue.text.replace("中间", "长句" * 13))
    assert render(*args, locked=locked)[0] == stable_srt(args[0])


def test_column_capacity_never_cuts_text():
    assert compose([("一", "二", "三", "四")]) is None
    assert compose([("长" * 12, "长" * 11)]) is None
    assert compose([("我", "你"), ("我", "")])[0].startswith("\u2060")
