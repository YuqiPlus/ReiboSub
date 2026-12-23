from copy import deepcopy

import pytest

from video_translate.hybrid23.layout import paired_srt
from video_translate.hybrid23.context import SceneReview
from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.pair import fuse
from video_translate.hybrid23.playback import render


def screen(*items):
    rows = [dict(order=i, ids=[i], a=a, b=b, role="C" if t.startswith("[") else "D", t=t)
            for i, (a, b, t) in enumerate(items)]
    return dict(rows=rows, spans=[dict(r, id=r["order"]) for r in rows], edits=[])


def audio(result):
    return [(r["a"], r["b"], r["t"]) for r in result["rows"] if r.get("source") == "asr310"]


def test_captions_never_split_speech_or_consume_a_reply():
    src = screen((400, 4120, "[웃음]"), (1190, 2023, "[네]"))
    original = deepcopy(src)
    cues = [(100, 1200, "오늘은 좋은데?"), (1200, 2000, "네"), (2000, 4400, "저도요\n진짜요?")]
    result = fuse(src, cues, lambda *_: pytest.fail("No OCR dialogue to compare"))
    assert audio(result) == cues and src == original
    files = render(result)
    assert files["stable.ko.ass"].count("오늘은 좋은데?") == 1
    assert "[웃음]\n[네]\n네" in files["play.ko.srt"]
    assert all(b-a >= 100 for a, b, _ in paired_srt(result["rows"]))


def test_two_lines_cover_one_turn_not_a_later_repeat():
    src = screen((0, 2400, "어디"), (0, 2400, "가세요?"))
    cues = [(0, 1200, "어디 가세요?"), (1200, 2400, "어디 가세요?")]
    result = fuse(src, cues)
    assert audio(result) == cues[1:]
    assert result["dialogue_audit"]["counts"] == {"covered": 1, "kept": 1}


def test_drop_only_a_proven_ocr_fragment_never_words_from_speech():
    def vote(_, batch):
        return {"decisions": [dict(id=b["id"], action="prefer_audio", confidence=98) for b in batch]}
    cues = [(0, 1500, "오늘은 그냥 집에 갑니다")]
    result = fuse(screen((100, 1200, "집에 갑니다"), (0, 1800, "[출발]")), cues, vote)
    assert audio(result) == cues
    assert [r["t"] for r in result["rows"]] == ["[출발]", cues[0][2]]
    assert result["dialogue_audit"]["replaced_screen"] == [0]


def test_invalid_votes_unrelated_dialogue_and_changed_negation_are_safe():
    src = screen((0, 1200, "오늘은 그냥 갈게요"))
    cues = [(0, 1200, "오늘은 그냥 안 갈게요")]
    def down(*args):
        raise RuntimeError("Unavailable")
    for reviewer in (down, lambda *_: {"decisions": [dict(id=1, action="covered", confidence=100)]},
                     lambda *_: {"decisions": [dict(id=2, action="covered", confidence=100)]}):
        assert audio(fuse(src, cues, reviewer)) == cues


def test_audio_only_fallback_and_close_crossings():
    cues = [(1000, 1800, "누구세요?")]
    assert audio(fuse(screen(), cues)) == cues
    with pytest.raises(ValueError):
        fuse(screen(), [])
    # Snapping 910 to 1000 must not leave a 20 ms flash at 1020.
    src = screen((0, 910, "[문 앞]"), (910, 1020, "[헉]"))
    result = fuse(src, cues)
    assert audio(result) == cues
    assert all(b-a >= 100 for a, b, _ in paired_srt(result["rows"]))
    assert "[헉]" in render(result)["play.ko.srt"]


def split_event():
    src = screen((100, 1900, "어"), (100, 1900, "우리 집에 갈까"), (0, 1500, "[퇴근]"))
    src["spans"][0]["xy"], src["spans"][1]["xy"] = [85, 410], [165, 410]
    raw = Evidence([(t, [([75, 400, 95, 420], "어", .96),
                         ([100, 400, 240, 420], "우리 집에 갈까?", .98)])
                    for t in (300, 1600)])
    return src, raw


def test_exact_short_prefix_joins_only_when_physically_adjacent():
    src, raw = split_event()
    ctx = SceneReview(raw, {}, "", lambda *_: pytest.fail("Not disputed"))
    cues = [(100, 1900, "어 우리 집에 갈까?")]
    assert [x["t"] for x in fuse(src, cues, context=ctx)["rows"]] == ["[퇴근]", "어 우리 집에 갈까"]
    src["spans"][1]["xy"][1] = 350
    assert len(fuse(src, cues, context=ctx)["rows"]) == 3


def test_disputed_reading_needs_attested_text_and_preserves_second_turn():
    src, raw = split_event()
    spoken = "어 우리 집에 갈까?"
    src["rows"][1]["t"] = "우리 짐에 갈까"
    original = deepcopy(src)
    calls = []

    def ask(name, prompt, data):
        calls.append(name)
        if name == "overview":
            return dict(summary="친구들", scenes=[dict(start=0, topic="퇴근")])
        item = data["items"][0]
        if name == "scene-0":
            assert data["title"] == "방송" and item["scene"] == "퇴근"
            assert item["q"] and item["wh"] and [0, "C", "[퇴근]"] in item["nearby"]
            return dict(decisions=[dict(id=1, action="inspect", confidence=40, text="가짜")])
        assert item["verified"] == spoken
        return dict(decisions=[dict(id=item["id"], action="same", confidence=95)])

    def visual(name, kind, panels, index):
        assert kind == "verify_dialogue" and len(panels[0]["views"]) == 2
        return dict(lines=[dict(id=1, choice=0, confidence=99)])
    words = [(0, 1500, spoken), (3000, 3900, spoken)]
    voice = dict(q=words, wh=words, turns=[(0, 4100, "speaker")])
    ctx = SceneReview(raw, voice, "방송", ask, visual)
    cues = [(0, 1800, "어 우리 집에 갈가"), (3000, 4000, "어 우리 집에 갈가")]
    result = fuse(src, cues, context=ctx)
    assert [r["t"] for r in result["rows"]] == ["[퇴근]", spoken, spoken]
    assert audio(result) == [(3000, 4000, spoken)]
    assert calls == ["overview", "scene-0", "reconcile-0", "repeat-0"]
    assert result["dialogue_audit"]["calls"] == 5
    assert src == original


def test_multiple_turns_preserve_question_and_answer_without_duplicate():
    src = screen((0, 1500, "친구랑 같이 가세요?"), (850, 1500, "네!"))
    ctx = SceneReview(Evidence(), dict(turns=[(0, 850, "a"), (850, 1500, "b")]), "",
                      lambda *_: dict(decisions=[dict(id=1, action="separate", confidence=99)]))
    for reply in ("네", "아니요"):
        cues = [(0, 1500, "친구랑 같이 가셔요? " + reply)]
        result = fuse(src, cues, context=ctx)
        assert audio(result) == ([] if reply == "네" else cues)
        assert result["rows"][0]["t"] == "친구랑 같이 가세요?"


def test_missing_id_retries_once_and_abstains_when_image_unavailable():
    src, raw = split_event()
    def ask(name, *args):
        if name.startswith("retry-"):
            return dict(decisions=[dict(id=1, action="inspect", confidence=20)])
        return {}
    def down(*args):
        raise RuntimeError("network")
    ctx = SceneReview(raw, {}, "", ask, down)
    cues = [(0, 1800, "어 우리 집에 갈가")]
    result = fuse(src, cues, context=ctx)
    assert ctx.report["calls"] == 3 and ctx.report["errors"] == ["RuntimeError"]
    assert audio(result) == cues and len(result["rows"]) == 4


def test_visual_disagreement_requires_a_second_decision():
    src, raw = split_event()
    raw.samples[0][1][1] = ([100, 400, 240, 420], "우리 집에 갈게", .98)
    def ask(name, prompt, data):
        if name.startswith("reconcile"):
            return dict(decisions=[dict(id=1, action="keep", confidence=100)])
        return dict(decisions=[dict(id=1, action="ocr", choice=0, text="없는 말", confidence=100)])
    ctx = SceneReview(raw, {}, "", ask, lambda *_: dict(lines=[dict(id=1, choice=1, confidence=99)]))
    cues = [(0, 1800, "어 우리 집에 갈가")]
    result = fuse(src, cues, context=ctx)
    assert result["dialogue_audit"]["checks"][0]["reconciled"]["action"] == "keep"
    assert audio(result) == cues
    assert all("없는 말" not in r["t"] for r in result["rows"])
