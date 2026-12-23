from dataclasses import replace

import pytest

from video_translate.agent import sentence_overlap as so
from video_translate.models import SubtitleCue


def example():
    first = {"order": 1, "a": 0, "b": 3000, "role": "D", "t": "친구가 어제"}
    last = {"order": 2, "a": 1000, "b": 3000, "role": "D", "t": "결혼했어요"}
    speech = {
        "order": 3,
        "a": 0,
        "b": 2300,
        "role": "D",
        "t": "친구가 어제 결혼했어요",
        "source": "asr310",
        "cue": 41,
    }
    caption = {"order": 4, "a": 1000, "b": 2300, "role": "C", "t": "[축하]"}
    reply = {
        "order": 5,
        "a": 2600,
        "b": 3000,
        "role": "D",
        "t": "정말?",
        "source": "asr310",
        "cue": 42,
    }
    rows = [
        (0, 1000, [first, speech]),
        (1000, 2300, [caption, first, last, speech]),
        (2300, 2600, [first, last]),
        (2600, 3000, [first, last, reply]),
    ]
    zh = ["朋友昨天", "结婚了", "朋友昨天结婚了", "[恭喜]", "真的吗？"]

    def cues(text):
        return [
            SubtitleCue(i + 1, a / 1000, b / 1000, "\n".join(text(r) for r in live))
            for i, (a, b, live) in enumerate(rows)
        ]

    return (
        rows,
        cues(lambda r: r["t"]),
        cues(lambda r: zh[r["order"] - 1]),
        {"wh": [[0, 2300, speech["t"]]], "turns": [[0, 2300, "A"], [2600, 3000, "B"]]},
    )


def voted(args):
    (item,) = so.collect(*args)
    item["vote"] = {"action": "covered", "voice": 41, "confidence": 98}
    return item


def test_progressive_sentence_preserves_caption_tail_and_other_voice():
    args = example()
    item = voted(args)
    assert so.apply([item], args[2]) == {
        1: "朋友昨天结婚了",
        2: "[恭喜]\n朋友昨天结婚了",
        3: "朋友昨天结婚了",
        4: "真的吗？",
    }
    assert args[2][0].text == "朋友昨天\n朋友昨天结婚了"


def test_one_locked_or_unmapped_slice_protects_whole_group():
    args = example()
    assert not so.collect(*args, locked={3})
    args[2][1] = replace(args[2][1], text="[恭喜]\n朋友昨天结婚了")
    assert not so.collect(*args)


def test_other_speaker_vote_protects_entire_sentence():
    args = example()
    item = voted(args)
    roles = [{"status": "dialogue", "semantic": {"role": "distinct"}, "slices": [1]}]
    assert not so.apply([item], args[2], role_checks=roles)
    assert item["status"] == "role_conflict"


@pytest.mark.parametrize(
    "case",
    [
        "missing",
        "wrong_id",
        "low",
        "different_turns",
        "negation",
        "question",
        "no_audio",
        "stale",
        "answer",
        "number",
    ],
)
def test_veto_unsafe_suppression(case):
    args = example()
    item = voted(args)
    if case == "missing":
        del item["vote"]
    elif case == "wrong_id":
        item["vote"]["voice"] = 999
    elif case == "low":
        item["vote"]["confidence"] = 89
    elif case == "different_turns":
        item["turns"] = [[0, 1100, "A"], [1100, 2300, "B"]]
    elif case == "negation":
        item["voices"][0]["zh"] = "朋友昨天没结婚"
    elif case == "question":
        item["screen"][0]["ko"] += "?"
    elif case == "no_audio":
        item["wh"] = ""
    elif case == "stale":
        args[2][2] = replace(args[2][2], text="朋友昨天\n订婚了")
    elif case == "answer":
        item["screen"][-1]["ko"] = "네"
    elif case == "number":
        item["screen"][0]["ko"] += " 2명"
    assert not so.apply([item], args[2])


def test_duplicate_response_ids_cannot_authorize_edit(tmp_path, monkeypatch):
    from scripts import asr_review_agent

    args = example()
    items = so.collect(*args)
    vote = {"id": 1, "action": "covered", "voice": 41, "confidence": 100}
    monkeypatch.setattr(
        asr_review_agent, "llm_json", lambda *args: {"decisions": [vote, vote]}
    )
    so.inspect(items, tmp_path)
    assert not so.apply(items, args[2])
