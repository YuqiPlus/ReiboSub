import pytest

from video_translate.hybrid23.evidence import Evidence
from video_translate.ocr_corrections import GlyphHints, review_examples
from video_translate.subtitle.inplace import glyph_review as g


def make(ko, zh, literal, new, target, action="edge"):
    row = dict(box=[10, 20, 80, 40], sid=1, ko=ko, text=zh, display=zh,
               role="note", start=100, end=800, cues=[8])
    case = dict(old=[ko, zh], flags=g.flags(row, [], []), sid=1, locked=False, ms=[100, 800],
                samples=[], blind=dict(kind="caption", literal=literal, confidence=.95),
                judge=dict(action=action, ko=new, zh=target, confidence=.95, reason="复核原帧"))
    return row, case


def test_memory_is_only_a_hint_and_sanitized():
    pair = dict(original="두아람", corrected="두 사람")
    examples = review_examples([dict(pair, language="korean", title="private", at=1),
                                dict(pair, language="english", at=2)], "korean")
    assert examples == [pair]
    assert GlyphHints(examples).matches("오늘 두 아람!") == examples
    row, case = make("두아람", "两人", "두 사람", "두 사람", "两个人", "correct")
    case["history"] = examples
    assert g.decide(case, row, set(), {}) == "uncertain"
    case["samples"] = [[200, "두 사람", .95], [500, "두 사람", .97]]
    assert g.decide(case, row, set(), {}) == "correct"
    assert g.decide(case, row, set(), {"두아람": "两人"}) == "protected"
    ctx = {"corrections": {"screen": {"8": pair}}}
    _, hint = next(g.candidates([row], ctx, Evidence(), examples))
    assert hint["locked"] and "history" in hint["flags"]


def test_edge_requires_agreement_and_preserves_body_and_voice():
    row, case = make("예쁜 옷 12", "漂亮衣服 12", "예쁜 옷", "예쁜 옷", "漂亮衣服")
    assert "number" in case["flags"]
    voice = dict(box=None, start=90, end=840, text="好看", cues=[7])
    log = {"utterances": [dict(item=dict(id=7, ms=[90, 840]), action="bottom")]}
    result = g.apply_report([row, voice], log, {"terms": {}}, [case])
    assert result[0]["display"] == "漂亮衣服" and result[1] == voice
    assert row["display"] == "漂亮衣服 12"
    case["blind"]["literal"] = row["ko"]
    assert g.decide(case, row, set(), {}) == "uncertain"
    case["blind"] = None
    assert g.decide(case, row, set(), {}) == "uncertain"
    row["start"] += 1
    with pytest.raises(ValueError):
        g.apply_report([row], log, {"terms": {}}, [case])


def test_letter_requires_visible_bracket_if_readers_disagree():
    row, case = make("C오늘의 패션", "C今日穿搭", "ㄷ오늘의 패션", "오늘의 패션", "今日穿搭")
    assert "single_latin" in case["flags"]
    assert g.decide(case, row, set(), {}) == "uncertain"
    case["samples"] = [[200, "[오늘의 패션", .91], [510, "[오늘의 패션]", .96]]
    assert g.decide(case, row, set(), {}) == "edge"
    assert g.decide(case, row, {1}, {}) == "protected"
    case["judge"]["zh"] = "今日"
    assert g.decide(case, row, set(), {}) == "uncertain"


def test_ui_leak_never_suppresses_real_number_or_dialogue():
    row, case = make("000017", "说的是邻句内容", "00:00:17", "", "", "noise")
    case["blind"]["kind"] = "ui"
    assert g.decide(case, row, set(), {}) == "noise"
    row["role"] = "dialogue"
    assert g.decide(case, row, set(), {}) == "uncertain"
    row, case = make("17", "17", "17", "", "", "noise")
    case["blind"]["kind"] = "ui"
    assert g.decide(case, row, set(), {}) == "uncertain"


def test_footnote_needs_matching_frames_and_bracketed_ocr():
    row, case = make("지명[2]", "地名2", "지명[2]", "지명[2]", "地名[2]", "correct")
    proof = dict(action="footnote", ko="지명", zh="地名", confidence=.96, reason="引用")
    case["checks"] = [proof, proof.copy()]
    assert g.decide(case, row, set(), {}) == "uncertain"
    case["samples"] = [[120, "지명[2]", .99]]
    assert g.decide(case, row, set(), {}) == "footnote"
    case["checks"][1]["action"] = "keep"
    assert g.decide(case, row, set(), {}) == "uncertain"


def test_mixed_word_requires_independent_usage():
    row, case = make("오늘의 K ㅔ이크", "今天的K蛋糕", "오늘의 K ㅔ이크", "오늘의 케이크", "今天的蛋糕", "correct")
    vote = dict(action="stylized", ko="오늘의 케이크", zh="今天的蛋糕", confidence=.99, reason="混排")
    case["checks"] = [vote, vote.copy()]
    assert g.decide(case, row, set(), {}) == "uncertain"
    case["word_evidence"] = g.corroboration(row, [dict(start=900, end=980, ko="케이크가 여기")], vote["ko"])
    assert g.decide(case, row, set(), {}) == "stylized"
