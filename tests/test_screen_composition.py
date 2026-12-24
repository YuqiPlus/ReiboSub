from dataclasses import replace

import pytest

from video_translate.agent import screen_composition as sc
from video_translate.models import SubtitleCue


def scene():
    rows = [
        dict(order=1, a=0, b=2000, role="C", t="[축하]"),
        dict(
            order=2,
            a=0,
            b=2000,
            role="D",
            source="asr310",
            cue=8,
            t="제가 두 번 우승했어요",
        ),
        dict(order=3, a=0, b=2000, role="D", t="전국 대회에서"),
        dict(order=4, a=0, b=2000, role="D", t="두 번 우승했어요"),
    ]
    src = [SubtitleCue(9, 0, 2, "\n".join(r["t"] for r in rows))]
    dst = [SubtitleCue(9, 0, 2, "[祝贺]\n我拿了两次冠军\n全国大赛\n拿了两次冠军")]
    speech = dict(turns=[[0, 2000, "A"]], wh=[[0, 2000, rows[1]["t"]]])
    return [(0, 2000, rows)], src, dst, speech


def test_partial_keeps_note_and_voice_with_no_new_words(tmp_path, monkeypatch):
    from scripts import asr_review_agent

    def choose(*args):
        (item,) = args[-1]["items"]
        assert set(item["options"]) == {"compact", "keep"}
        return {
            "decisions": [
                dict(id=item["id"], action="compact", confidence=96, text="伪造")
            ]
        }

    monkeypatch.setattr(asr_review_agent, "llm_json", choose)
    args = scene()
    edits, groups = sc.review(*args, set(), tmp_path)
    assert edits == {9: "[祝贺]\n[全国大赛]\n我拿了两次冠军"}
    assert groups[0]["status"] == "compact"
    assert not sc.candidates(
        args[0], args[1], [replace(args[2][0], text=edits[9])], args[3]
    )


@pytest.mark.parametrize(
    "failure",
    [
        "speaker",
        "partial",
        "no_audio",
        "distinct",
        "lock",
        "different",
        "stale",
        "weak",
        "missing",
    ],
)
def test_no_unsafe_deletion(failure):
    tl, src, dst, speech = scene()
    locked = set()
    checks = []
    if failure == "speaker":
        speech["turns"] = [[0, 1400, "A"], [1400, 2000, "B"]]
    if failure == "partial":
        tl[0][2][1]["b"] = 1800
    if failure == "no_audio":
        speech["wh"] = []
    if failure == "distinct":
        checks = [dict(slices=[0], picture=dict(role="distinct"))]
    if failure == "lock":
        locked = {9}
    if failure == "different":
        dst[0] = replace(dst[0], text=dst[0].text.replace("我拿", "我没拿"))
    groups = sc.candidates(tl, src, dst, speech, locked, role_checks=checks)
    if failure == "stale":
        dst[0] = replace(dst[0], text=dst[0].text.replace("我拿", "我刚拿"))
    for g in groups:
        if failure != "missing":
            g["vote"] = dict(
                action="compact", confidence=89 if failure == "weak" else 98
            )
    assert sc.apply(groups, dst) == {}


def test_chinese_wrap_requires_speech_and_fits_one_line():
    tl, src, dst, speech = scene()
    del tl[0][2][:2]
    src[0] = replace(src[0], text="전국 대회에서\n두 번 우승했어요")
    dst[0] = replace(dst[0], text="全国大赛上\n拿了两次冠军")
    speech["wh"] = [[0, 2000, src[0].text]]
    (g,) = sc.candidates(tl, src, dst, speech)
    g["vote"] = dict(action="join", confidence=95)
    assert sc.apply([g], dst) == {9: "全国大赛上拿了两次冠军"}
    dst[0] = replace(dst[0], text="获奖" * 15 + "\n拿了两次冠军")
    assert not sc.candidates(tl, src, dst, speech)


def test_screen_description_needs_independent_support():
    tl, src, dst, speech = scene()
    dst[0] = replace(dst[0], text="[祝贺]\n我拿了两次冠军\n全国大赛上\n两度折桂的他")
    assert not sc.candidates(tl, src, dst, speech)
    checks = [dict(slices=[0], picture=dict(role="caption"))]
    (g,) = sc.candidates(tl, src, dst, speech, role_checks=checks)
    g["vote"] = dict(action="caption", confidence=95)
    assert sc.apply([g], dst, role_checks=checks) == {
        9: "[祝贺]\n[全国大赛上两度折桂的他]\n我拿了两次冠军"
    }
