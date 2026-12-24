from copy import deepcopy

import pytest

from video_translate.hybrid23 import reply_guard as guard
from video_translate.hybrid23.layout import paired_srt


def row(i, a, b, t, caption=False):
    return dict(
        order=i,
        ids=[i],
        a=a,
        b=b,
        t=t,
        role="C" if caption else "D",
        **({} if caption else {"cue": i, "source": "asr310"}),
    )


def example():
    rows = [
        row(1, 0, 1400, "언제 가요? 네, 네."),
        row(2, 1400, 2200, "네네네."),
        row(3, 2200, 3050, "네. 네. 네."),
        row(6, 1500, 2900, "[내일 아침 출발]", True),
        row(7, 1500, 2900, "[두근두근]", True),
        row(8, 3800, 4600, "아 그래요?"),
    ]
    trace = {
        "rows": rows,
        "spans": [dict(r, id=r["order"]) for r in rows],
        "dialogue_audit": {"engine": "asr310"},
    }
    words = [
        [100, 600, "언제"],
        [600, 950, " 가요?"],
        [1000, 1220, " 네,"],
        [1320, 1700, " 내일"],
        [1700, 2070, " 아침"],
        [2100, 2750, " 출발해요."],
    ]
    return trace, {"wh": words, "q": deepcopy(words)}


def decide(name, prompt, data):
    if name.startswith("relisten-check"):
        return {"action": "repair", "confidence": 96}
    assert "draft" not in data
    return {
        "kind": "speech",
        "mirror": 6,
        "confidence": 95,
        "answer": "네, 내일 아침 출발해요.",
    }


def run(trace, speech, ask=decide):
    return guard.audit(
        trace,
        speech,
        "video",
        ask,
        listen=lambda *_: {"1": [speech["wh"], speech["wh"]]},
    )


def test_unrelated_caption_question_and_real_reply_survive():
    trace, speech = example()
    old = deepcopy(trace)
    out = run(trace, speech)
    assert trace == old
    assert out["reply_audit"]["counts"] == {"repaired": 1}
    assert [(r["a"], r["b"], r["t"]) for r in out["rows"][:2]] == [
        (0, 1000, "언제 가요?"),
        (1000, 2900, "네, 내일 아침 출발해요."),
    ]
    assert out["rows"][-2:] == trace["rows"][-2:]
    assert len(out["spans"]) == 4
    assert all("네네" not in t for _, _, t in paired_srt(out["rows"]))


@pytest.mark.parametrize("source", ["wh", "q", "stems", "separate"])
def test_evidence_of_real_repetition_vetoes_edit(source):
    trace, speech = example()
    if source == "stems":
        speech["stems"] = [[1000, 2300, ["네, 바로", "네"]]]
    elif source == "separate":
        speech["q"].append([2300, 2700, "네"])
    else:
        speech[source].append([2050, 2350, "네네네"])
    out = run(
        trace, speech, lambda *_: pytest.fail("do not overrule supported responses")
    )
    assert out["reply_audit"]["counts"] == {"repeat_supported": 1}
    assert out["rows"] == trace["rows"]


@pytest.mark.parametrize(
    "mode",
    ["unrelated", "invented", "quiet", "confidence", "gap", "multi", "empty", "both"],
)
def test_weak_or_unrelated_evidence_never_costs_a_turn(mode):
    trace, speech = example()

    def ask(name, prompt, data):
        answer = decide(name, prompt, data)
        if mode == "invented":
            answer["answer"] = "네, 다음 주 토요일에 출발해요."
        if mode == "unrelated":
            answer["mirror"] = 7
        if mode == "confidence" and "action" in answer:
            answer["confidence"] = 85
        if mode == "empty":
            return {}
        return answer

    if mode == "quiet":
        speech["wh"] = []
    if mode == "gap":
        trace["rows"][2]["a"] += 300
    if mode == "multi":
        trace["rows"][0]["t"] = "언제 가요?\n- 네 네"
    if mode == "both":
        speech["q"] = []
    assert run(trace, speech, ask)["rows"] == trace["rows"]


def test_no_loop_across_real_gap_or_missing_asr_turn():
    rows = [
        row(1, 0, 1000, "네 네"),
        row(2, 1800, 2300, "네"),
        row(4, 2300, 2600, "네 네"),
    ]
    assert not list(guard.runs(rows))


def test_independent_speakers_are_not_a_single_turn():
    trace, speech = example()
    speech["turns"] = [[0, 1000, "host"], [1000, 1900, "A"], [1900, 3000, "B"]]
    assert run(trace, speech)["rows"] == trace["rows"]


def test_pure_loop_requires_both_screen_and_single_speaker():
    trace, speech = example()
    trace["rows"][0]["t"] = "네 네"
    trace["rows"][3]["a"] = 0
    for k in ("wh", "q"):
        speech[k] = speech[k][2:]
    assert run(trace, speech)["rows"] == trace["rows"]
    speech["turns"] = [[0, 3050, "A"]]
    out = run(trace, speech)
    assert out["reply_audit"]["counts"] == {"repaired": 1}
    assert out["rows"][0]["b"] == 3050


def test_rejected_decoder_and_real_mixed_sentence():
    trace, speech = example()

    def failed(*_):
        raise OSError()

    out = guard.audit(trace, speech, "video", decide, listen=failed)
    assert out["rows"] == trace["rows"]
    assert out["reply_audit"]["counts"] == {"uncertain": 1}
    trace["rows"][2]["t"] += " 아직 몰라요."
    assert run(trace, speech)["reply_audit"]["counts"] == {"mixed_or_long": 1}
