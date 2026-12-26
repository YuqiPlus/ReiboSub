import pytest

from video_translate.subtitle.inplace import speech_guard as guard


def evidence(**more):
    c = {
        "id": 5,
        "voiced": 0,
        "wh": "다시 해 볼까요",
        "q": "",
        "local": ["", ""],
        "q_cut": "",
        "ko": "다시 해 볼까요",
        "zh": "再试一次吗",
        "zero_wh": 0,
        "related": [4, 6],
        "master": "",
        "ms": [100, 1300],
        "flags": [],
    }
    return {**c, **more}


def decide(**kwargs):
    return guard.verdict(evidence(**kwargs), [5, "reject", 98, "", "", "no"])[0]


def test_decoder_loop_when_semantic_review_believes_it():
    assert guard.verdict(evidence(), [5, "keep", 99, "", "", "yes"])[0] == "suppress"


@pytest.mark.parametrize(
    "e",
    [
        {"voiced": 800},
        {"master": "다시 해 볼까요"},
        {"q_cut": "다시 해 볼까요?"},
        {"local": ["다시 해 볼까요", ""]},
        {"q": "다시 해 볼까요"},
        {"ko": "네"},
        {"ko": "좋아요"},
    ],
)
def test_real_repetition_or_insufficient_evidence(e):
    assert decide(**e) == "keep"


def test_timing_collapse_does_not_take_out_a_reply():
    stutter = "아" * 10
    assert decide(ko=stutter, zero_wh=10) == "suppress"
    assert (
        decide(ko=stutter + "우리 같이 가자", zero_wh=10, local=["우리 같이 가자", ""])
        == "restore_tail"
    )


def test_prefix_requires_positive_next_window_and_no_left_support():
    left = evidence(master="다시", ko="다시", zh="我跑", wh="")
    right = evidence(
        ko="뛸게",
        zh="我跑",
        voiced=700,
        ms=[1400, 2200],
        wh="다시 뛸게",
        local=["다시 뛸게", ""],
    )
    assert guard.misplaced_prefix(left, right)
    assert not guard.misplaced_prefix(dict(left, q="다시"), right)
    assert not guard.misplaced_prefix(left, dict(right, local=["", ""]))
    assert not guard.misplaced_prefix(dict(left, voiced=800), right)


def test_screen_row_is_not_a_voice_and_repeats_cross_short_replies():
    rows = [
        {
            "cues": [n],
            "start": n * 900,
            "end": n * 900 + 800,
            "ko": t,
            "text": z,
            "box": None,
        }
        for n, t, z in [
            (1, "같이 가자", "一起走吧"),
            (2, "네", "好"),
            (3, "같이 가자", "一块走"),
        ]
    ]
    entries = {
        n: {"item": {"source": "master", "ms": [r["start"], r["end"]], "ko": r["ko"]}}
        for n, r in enumerate(rows, 1)
    }
    rows.append(dict(rows[0], box=[1, 2, 3, 4], cues=[9]))
    checks = guard.inspect(
        rows, entries, {"wh": [[930, 930, "같이"], [930, 930, "가자"]], "q": []}, []
    )
    assert len(checks) == 3
    assert checks[0]["related"] == [3]
    assert not checks[0]["wh"] and "zero_words" in checks[0]["flags"]
    assert checks[1]["related"] == []
