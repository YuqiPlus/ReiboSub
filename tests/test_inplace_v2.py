import pytest

from video_translate.subtitle.inplace import fusion, v2


def fragment():
    return {
        "id": 1,
        "ko": "비가 와서 집에 갔어",
        "ms": [100, 900],
        "simultaneous": [[5, "dialogue", "집에 갔어", "回家了"]],
    }


def test_suffix_cannot_erase_full_speech_even_after_correction():
    p = fragment()
    v = [1, "집에 갔어", "回家了", "same", [5], "similar"]
    assert fusion.decide(p, v, v)[0] == "bottom"
    assert fusion.settle(p, v, v, v, [{"sid": 5}])[0] == "bottom"
    assert not fusion.valid_vote(p, [1, v[1], v[2], "same", [15], "wrong id"])


def test_caption_and_speech_both_stay_when_meaning_overlaps():
    p = fragment()
    p["simultaneous"] = [[1, "note", "귀가 중", "回家路上"]]
    v = [1, p["ko"], "下雨了我就回家了", "different", [], "description"]
    assert fusion.decide(p, v, v)[0] == "bottom"
    n = [1, "", "", "noise", [], "music"]
    assert fusion.decide(p, n, v)[0] == "bottom"


def test_speech_subset_of_long_dialogue_not_the_reverse():
    p = fragment()
    p["ko"] = "집에 갔어"
    p["simultaneous"] = [
        [7, "dialogue", "친구 : 집에 갔어 혼자", "朋友：我一个人回家了"]
    ]
    v = [1, p["ko"], "回家了", "partial", [7], "part"]
    assert fusion.decide(p, v, v)[0] == "covered"


def test_gap_does_not_move_master_or_duplicate():
    master = [(2000, 4000, "안녕")]
    rows = [{"l": 1800, "h": 3910, "t": "안녕"}, {"l": 5010, "h": 5910, "t": "잘 가"}]
    assert fusion.utterances(master, rows) == [
        (2000, 4000, "안녕", "master"),
        (5010, 5910, "잘 가", "gap"),
    ]


def test_extract_interjection_after_covered_clause(monkeypatch):
    p = fragment()
    p["ko"] = "집에 갔어 누구랑?"
    log = [
        {
            "item": p,
            "action": "bottom",
            "selected": [1, p["ko"], "我回家了 和谁？", "partial", [5], ""],
        }
    ]
    screen = [
        {
            "sid": 5,
            "start": 50,
            "end": 1000,
            "role": "dialogue",
            "ko": "집에 갔어",
            "text": "我回家了",
        }
    ]

    def respond(video, root, workers, ctx, prompt, items, valid, *, fallback):
        assert fallback(items[0])[1] == "keep"
        assert len(items) == 1
        return {1: [1, "extra", "누구랑?", "和谁？", "another speaker"]}

    monkeypatch.setattr(fusion, "batches", respond)
    fusion.adjacent(None, None, 1, {}, log, screen)
    assert log[0]["selected"][2] == "和谁？"


def test_final_guard_rejects_lost_or_truncated_speech():
    expected = {"utterances": [{"item": fragment(), "action": "bottom"}]}
    row = {
        "start": 100,
        "end": 900,
        "text": "下雨了我就回家了",
        "cues": [1],
        "box": None,
    }
    v2.validate([row], expected)
    for rows in ([], [dict(row, end=750)], [row, row], [dict(row, text="[下雨了]")]):
        with pytest.raises(ValueError):
            v2.validate(rows, expected)


def test_rehearsal_is_only_context_not_a_witness():
    screen = [
        {
            "start": 0,
            "end": 2200,
            "sid": 1,
            "role": "dialogue",
            "ko": "어제 학교에서 재밌었어",
            "text": "昨天在学校很开心",
        }
    ]
    checks = [
        {
            "a": 25000,
            "b": 27000,
            "id": 1,
            "t": "오늘 학교에서 재밌었어",
            "origin": "master",
        }
    ]
    (item,) = fusion.evidence(checks, screen, {"q": [], "wh": []}, {})
    assert item["memory"] and not item["simultaneous"]
    assert not fusion.valid_vote(
        item, [1, checks[0]["t"], "今天在学校很开心", "same", [1], "旧台词"]
    )


def test_missing_vote_is_retried_not_silently_accepted(monkeypatch, tmp_path):
    class Reviewer:
        calls = 0

        def __init__(self, *args, **kwargs):
            pass

        def semantic(self, *args):
            Reviewer.calls += 1
            return (
                {"rows": []}
                if Reviewer.calls == 1
                else {"rows": [[1, "비", "雨", "different", [], "未显示"]]}
            )

    monkeypatch.setattr(fusion, "VisualReview", Reviewer)
    result = fusion.batches(
        tmp_path,
        tmp_path,
        1,
        {"terms": {}, "overview": {}},
        "",
        [fragment()],
        fusion.valid_vote,
    )
    assert Reviewer.calls == 2 and result[1][2] == "雨"


def test_word_repair_needs_matching_image_ocr_and_speech():
    current = "오늘 보낸 편지를 봤어"
    revised = "오늘 받은 편지를 봤어"
    report = {
        "current": current,
        "status": "hold",
        "vision": {
            "before": current,
            "after": revised,
            "action": "repair",
            "confidence": 96,
            "evidence": "text",
        },
        "verdict": {
            "before": "보낸",
            "after": "받은",
            "action": "repair",
            "confidence": 95,
        },
    }
    assert (
        fusion.corroborated(current, report, ["받은 편지"], [revised, current])
        == revised
    )
    assert fusion.corroborated(current, report, [], [revised]) == current
    assert fusion.corroborated(current, report, [revised], [current]) == current
    report["vision"]["after"] = "어제 받은 편지를 봤어"
    assert fusion.corroborated(current, report, [revised], [revised]) == current


def test_anchor_is_only_for_real_dialogue_suffix():
    p = fragment()
    assert fusion.subtitle_anchor(p, p["ko"]) == ["집에 갔어", "回家了"]
    assert fusion.subtitle_anchor(p, "집에 갔어 그리고") is None
    p["simultaneous"][0][1] = "note"
    assert fusion.subtitle_anchor(p, p["ko"]) is None


def test_vocalization_preserves_words_and_normal_repetition():
    assert fusion.vocalize("哦 " * 30 + "好了") == "哦… 好了"
    assert fusion.vocalize("嗯嗯嗯 我知道") == "嗯嗯嗯 我知道"
