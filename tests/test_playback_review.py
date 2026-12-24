from dataclasses import replace

import pytest

from video_translate.agent import playback_review as pr
from video_translate.models import SubtitleCue


def scene():
    voice = {
        "order": 1,
        "role": "D",
        "source": "asr310",
        "cue": 80,
        "a": 0,
        "b": 1800,
        "t": "어제 산책을 했어요",
    }
    overlay = {"order": 2, "role": "D", "a": 0, "b": 2000, "t": "산책을 했어요"}
    note = {"order": 3, "role": "C", "a": 0, "b": 2000, "t": "[아침]"}
    timeline = [(0, 1800, [note, voice, overlay]), (1800, 2000, [note, overlay])]
    src = [
        SubtitleCue(i + 1, a / 1000, b / 1000, "\n".join(r["t"] for r in rows))
        for i, (a, b, rows) in enumerate(timeline)
    ]
    dst = [
        replace(src[0], text="[早晨]\n昨天去散步了\n去散步了"),
        replace(src[1], text="[早晨]\n去散步了"),
    ]
    return timeline, src, dst, {"turns": [[0, 1000, "A"], [900, 2000, "B"]]}


def model(monkeypatch, case="accept"):
    from scripts import asr_review_agent

    seen = []

    def answer(root, name, task, prompt, data):
        seen.append(name)
        if case == "offline":
            raise RuntimeError
        if name.startswith("playback"):
            row = {"row": 2, "action": "echo", "voices": [1], "confidence": 98}
            if case == "missing":
                row["voices"] = [999]
            lines = [row, row] if case == "duplicate" else [row]
            return {"decisions": [{"id": "1", "lines": lines}]}
        return {"decisions": [{"id": 1, "accept": case == "accept", "confidence": 97}]}

    monkeypatch.setattr(asr_review_agent, "llm_json", answer)
    return seen


def test_review_two_speakers_is_not_prefiltered_and_tail_stays_stable(
    monkeypatch, tmp_path
):
    seen = model(monkeypatch)
    args = scene()
    changes, groups = pr.review(*args, set(), tmp_path)
    assert changes == {1: "[早晨]\n昨天去散步了", 2: "[早晨]\n昨天去散步了"}
    assert len(seen) == 2 and groups[0]["status"] == "accepted"
    assert args[2][0].text.endswith("\n去散步了")


@pytest.mark.parametrize(
    "case",
    [
        "offline",
        "duplicate",
        "missing",
        "reject",
        "locked",
        "drift",
        "extra",
        "short",
        "number",
        "mismatch",
    ],
)
def test_keep_if_unsafe(monkeypatch, tmp_path, case):
    seen = model(
        monkeypatch,
        case if case in ("offline", "duplicate", "missing", "reject") else "accept",
    )
    tl, src, dst, speech = scene()
    if case == "drift":
        src[0] = replace(src[0], start=0.4)
    if case == "mismatch":
        src[0] = replace(src[0], text="不对应的底稿")
    if case in ("extra", "short", "number"):
        t = {"extra": "独自去散步了", "short": "嗯", "number": "散步了两次"}[case]
        dst = [replace(c, text=c.text.rsplit("\n", 1)[0] + "\n" + t) for c in dst]
    changes, _ = pr.review(
        tl, src, dst, speech, {2} if case == "locked" else set(), tmp_path
    )
    assert seen and not changes


def test_merged_neighbour_is_not_a_group_veto():
    tl, src, dst, speech = scene()
    tl[1][2].append({"order": 4, "role": "D", "a": 1800, "b": 2000, "t": "다른 자막"})
    src[1] = replace(src[1], text=src[1].text + "\n다른 자막")
    (group,) = pr.collect(tl, src, dst, speech)
    assert group["slots"] == [0, 1] and len(group["screen"]) == 2
    assert pr._evidence(tl, src, dst)[3][1] == {2: 1}


def test_unknown_screen_and_nonliteral_are_still_reviewed():
    tl, src, dst, speech = scene()
    dst[0] = replace(dst[0], text="[早晨]\n走了几步\n出门散心")
    tl[0][2].pop()
    (group,) = pr.collect(tl[:1], src[:1], dst[:1], speech)
    assert not group["screen"] and "出门散心" in group["display"][0][2]


def test_many_voices_required_for_both_halves():
    row = [1, 0, 2000, "오늘 행복한 날이에요", "今天是幸福的一天"]
    parts = [
        [2, 0, 900, "오늘", "今天是"],
        [3, 900, 2000, "행복한 날이에요", "幸福的一天"],
    ]
    assert pr._covered(row, parts)
    assert not pr._covered(row, parts[:1])
