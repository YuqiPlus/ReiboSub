from copy import deepcopy
from types import SimpleNamespace

from video_translate.glossary_identity import VideoEvidence
from video_translate.hybrid23 import crosscheck as xc
from video_translate.hybrid23.evidence import Evidence


def test_korean_phonetic_key_is_not_a_rewrite():
    assert xc.sound("꽃이") == xc.sound("꼬치")
    assert xc.sound("산아") == xc.sound("사나")
    assert xc.sound("같이") == xc.sound("가치")
    assert xc.sound("국물") == xc.sound("궁물")
    assert xc.sound("신라") == xc.sound("실라")
    assert xc.sound("고향") != xc.sound("고양")


def fixture(rows):
    for i, r in enumerate(rows):
        r.update(ids=[i], order=i, role="D")
        if "cue" in r:
            r.update(source="asr310")
    return {
        "rows": rows,
        "spans": [dict(r, id=i) for i, r in enumerate(rows)],
        "edits": [],
        "usage": {},
        "dialogue_audit": {"checks": [{"id": r["cue"]} for r in rows if "cue" in r]},
    }


def test_sung_repetitions_require_two_readings_and_a_separate_vote():
    rows = [
        {"a": 0, "b": 2000, "t": "푸른산아~~"},
        {"a": 0, "b": 1800, "t": "푸른 사나 푸른", "cue": 21},
        {"a": 2020, "b": 3000, "t": "사나", "cue": 22},
    ]
    src = fixture(rows)
    original = deepcopy(src)
    ev = Evidence([(t, [([22, 100, 180, 170], "푸른산아", 0.94)]) for t in [200, 900]])
    wh = [[10, 1400, "푸른산아"], [1570, 2950, "푸른산아"]]
    votes = [{"id": 21, "action": "twice", "confidence": 96}]

    def apply(words, decisions, protected=()):
        return xc.apply(src, ev, {"wh": words}, [], {}, [], [], decisions, protected=protected)["rows"]

    assert [r["t"] for r in apply(wh, votes)] == ["푸른산아~~", "푸른산아"]
    assert apply(wh, []) == apply(wh[:1], votes) == apply(wh, votes, ["사나"]) == rows
    assert src == original


def test_aligned_reading_keeps_extra_spoken_information_and_ignores_fabricated_witness():
    src = fixture(
        [{"a": 0, "b": 2000, "t": "정말 아름갑다!", "cue": 12}, {"a": 600, "b": 2400, "t": "아름답다"}]
    )
    votes = [
        {
            "id": 12,
            "action": "repair",
            "screen_ids": [1],
            "text": "정말 아름답다",
            "q": "정말 아름답다",
            "confidence": 97,
        }
    ]

    def apply(q, protected=()):
        return xc.apply(src, Evidence(), {"q": q}, [], {}, [], votes, [], protected=protected)["rows"][0][
            "t"
        ]

    words = [[0, 800, "정말"], [800, 1800, "아름답다"]]
    assert apply(words) == "정말 아름답다!"
    assert apply([]) == apply(words, ["아름갑다"]) == "정말 아름갑다!"
    assert apply([[3000, 3600, "정말 아름답다"]]) == "정말 아름갑다!"
    assert not xc._safe("150만", "160만", [])
    assert not xc._safe("못 가요", "가요", [])


def test_a_real_name_is_not_erased_by_a_similar_sung_word():
    lines = ["사나", "푸른산아~~", "다른 장면", "마지막", "사나 씨가 왔어요"]
    ev = VideoEvidence(
        [SimpleNamespace(index=i, text=s) for i, s in enumerate(lines, 1)], {}, {"records": {}}, "ko", "zh"
    )
    draft = {"characters": [{"source": "사나"}], "terms": []}
    cases = list(ev.review_cases(draft))
    assert cases[0][1]["phonetic"] == ["푸른산아"]
    ev.apply_audit(draft, cases, {0: "noise"}, "")
    assert draft["characters"][0]["identity_conflict"]


def test_missing_reviews_cannot_remove_a_spoken_line():
    src = fixture([{"a": 0, "b": 1100, "t": "푸른 사나", "cue": 3}, {"a": 0, "b": 1100, "t": "푸른 산아"}])

    def ask(*args):
        raise RuntimeError("not available")

    ctx = SimpleNamespace(evidence=Evidence(), speech={}, ask=ask, visual=None, title="")
    result = xc.audit(src, ctx)
    assert result["rows"] == src["rows"]
    assert result["dialogue_crosscheck"]["stats"]["speech_missing"] == 1


def test_recheck_uses_local_frames_and_rejects_wrong_ids():
    src = fixture([{"a": 500, "b": 1500, "t": "다른 말", "cue": 3}])
    batch = [{"id": 3, "duration": 1000}]
    votes = [{"id": 3, "action": "inspect"}]

    def visual(name, kind, panel, index):
        assert panel["times"] == [700, 1000, 1300]
        return {"decisions": [{"id": 4, "action": "covered", "confidence": 99}]}

    assert xc.revisit(src, batch, votes, visual) == votes
