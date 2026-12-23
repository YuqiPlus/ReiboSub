import json
from pathlib import Path

import pytest

from video_translate.agent import subtitle_style
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt


def pair(tmp_path, original="오늘은\n집에 갈게요", target="我今天\n就回家了"):
    src, zh = tmp_path / "ko.srt", tmp_path / "zh.srt"
    write_srt([SubtitleCue(1, 1, 3, original)], src)
    write_srt([SubtitleCue(1, 1, 3, target)], zh)
    return {"path": str(src)}, zh


def allow(prompt, rows):
    return {"decisions": [{"id": q["id"], "action": "join", "confidence": 98} for q in rows]}


def never(*args):
    pytest.fail("protected cues must not go to the reviewer")


def test_continuous_overlay_keeps_one_rendering_not_other_speech_or_later_shots(tmp_path):
    src, zh = pair(tmp_path)
    for p, lines in [(Path(src["path"]), ["[연습]", "[연습]\n네", "[연습]", "[연습]"]),
                     (zh, ["[练习]", "嗯\n[错误]", "[错误]", "[排练]"])]:
        write_srt([SubtitleCue(i+1,a,b,t) for i,((a,b),t) in enumerate(
            zip([(0,4),(4,5),(5,6),(7,8)], lines))], p)
    audit = {}
    out = Path(subtitle_style.format_chinese_file(zh,source=src,review=never,audit=audit))
    assert [x.text for x in read_srt(out)] == ["[练习]", "[练习]\n嗯", "[练习]", "[排练]"]
    assert [e["id"] for e in audit["caption_consistency"]] == [2,3]
    assert subtitle_style.format_chinese_file(out,source=src,review=never) == str(out)


def test_joins_only_the_break_preserving_source_times_text_and_input(tmp_path):
    src, zh = pair(tmp_path)
    old = zh.read_bytes()
    audit = {}
    out = Path(subtitle_style.format_chinese_file(zh, source=src, review=allow, audit=audit))
    assert audit == {"candidates": [1], "joined": [1], "wrapped": []}
    assert out != zh and zh.read_bytes() == old
    assert out.read_bytes() == old.replace("今天\n就".encode(), "今天就".encode())
    assert subtitle_style.format_chinese_file(out, source=src, review=never) == str(out)


@pytest.mark.parametrize("target", [
    "[微笑]\n我回家了", "我回家了\n【关门】", "姐姐：我回家了\n弟弟：再见",
    "- 走吗\n- 好", "小明）\n我们走", "你去吗？\n我也去", "好\n好",
    "今年我们准备在家里过年\n明年再一起去外面走一走",
])
def test_protect_distinct_lines(tmp_path, target):
    src, zh = pair(tmp_path, target=target)
    assert subtitle_style.format_chinese_file(zh, source=src, review=never) == str(zh)


@pytest.mark.parametrize("case", ["speakers", "different_end", "caption", "wrong_time", "no_trace"])
def test_hybrid_evidence_can_veto_join(tmp_path, case):
    src, zh = pair(tmp_path)
    trace, speech = tmp_path / "trace.json", tmp_path / "speech.json"
    src.update(pipeline="hybrid23", trace=str(trace), speech_timing=str(speech))
    turns = [[1000, 2100, "a"], [1900, 2900, "b" if case == "speakers" else "a"]]
    speech.write_text(json.dumps({"turns": turns}))
    if case != "no_trace":
        trace.write_text(json.dumps({"spans": [
            {"a": 1000, "b": 3200 if case == "different_end" else 3000, "role": "D"},
            {"a": 1000, "b": 3000, "role": "C" if case == "caption" else "D"},
        ]}))
    if case == "wrong_time":
        write_srt([SubtitleCue(1, 1, 4, "我今天\n就回家了")], zh)
    assert subtitle_style.format_chinese_file(zh, source=src, review=never) == str(zh)


@pytest.mark.parametrize("response", [
    None, {}, {"decisions": [{"id": 1, "action": "join", "confidence": 89}]},
    {"decisions": [{"id": 1, "action": "join", "confidence": 99, "replacement": "乱改"}]},
    {"decisions": [{"id": 7, "action": "join", "confidence": 99}]},
    {"decisions": [{"id": 1, "action": "keep", "confidence": 100}]},
    {"decisions": [{"id": 1, "action": "join", "confidence": 100}]*2},
])
def test_bad_or_unconfident_response_is_a_noop(tmp_path, response):
    src, zh = pair(tmp_path)
    def review(*args):
        if response is None:
            raise RuntimeError("model unavailable")
        return response
    assert subtitle_style.format_chinese_file(zh, source=src, review=review) == str(zh)


def test_clause_wrap_and_rolling_line_protection(tmp_path):
    src, zh = pair(tmp_path)
    long = "我本来以为今天不用出门但是后来他们又叫我一起去了"
    texts = [long, "我们想要\n一起过日子", "一起过日子"]
    for p in [Path(src["path"]), zh]:
        write_srt([SubtitleCue(i+1, i, i+1, t) for i, t in enumerate(texts)], p)
    out = Path(subtitle_style.format_chinese_file(zh, source=src, review=never))
    assert [x.text for x in read_srt(out)] == [long.replace("但是", "\n但是"), *texts[1:]]


def test_late_caption_never_pushes_dialogue_up_or_changes_speaker_order(tmp_path):
    src, zh = pair(tmp_path, "가자\n[웃음]\n네\n[출발]",
                   "甲：走吧\n[笑] [鼓掌]\n乙：好\n【出发】")
    before = zh.read_bytes()
    audit = {}
    out = Path(subtitle_style.format_chinese_file(zh, source=src, review=never, audit=audit))
    assert audit == {"captions_first": [1], "joined": [], "wrapped": [], "candidates": []}
    first, = read_srt(out)
    assert (first.start, first.end, first.text) == (1, 3, "[笑] [鼓掌]\n【出发】\n甲：走吧\n乙：好")
    assert zh.read_bytes() == before
    assert subtitle_style.format_chinese_file(out, source=src, review=never) == str(out)


def test_caption_order_needs_no_asr_and_does_not_split_speaker_prefix(tmp_path):
    src, zh = pair(tmp_path, "네\n[웃음]", "[甲] 是啊\n［笑］")
    src.update(pipeline="hybrid23", trace=str(tmp_path/"missing.json"))
    out = Path(subtitle_style.format_chinese_file(zh, source=src, review=never))
    assert read_srt(out)[0].text == "［笑］\n[甲] 是啊"


@pytest.mark.parametrize("text, expected", [
    ("你好[挥手]", "[挥手]你好"),
    ("你好 [挥手] [笑]", "[挥手] [笑] 你好"),
    ("［挥手］你好", "［挥手］你好"),
    ("你好\n【挥手】", "【挥手】\n你好"),
    ("甲：你来了[挥手]\n乙：是啊", "[挥手]\n甲：你来了\n乙：是啊"),
    ("[甲] 你来了\n[乙] 是啊", "[甲] 你来了\n[乙] 是啊"),
])
def test_caption_position_inline_and_stacked(text, expected):
    from video_translate.agent.chinese_layout import captions_first

    assert captions_first("안녕\n[인사]", text) == expected
    assert captions_first("안녕\n[인사]", expected) == expected


def test_bottom_stack_keeps_dialogue_at_bottom_and_caption_just_above():
    from video_translate.agent.chinese_layout import fixed_lanes_ass

    cues = [SubtitleCue(1, 0, 1, "你好"), SubtitleCue(2, 1, 2, "你好\n[挥手]"),
            SubtitleCue(3, 2, 3, "[挥手]")]
    result = fixed_lanes_ass(cues)
    assert "Style: Base,Noto Sans CJK SC,72," in result
    assert r"\pos(960,907)}[挥手]" in result
    assert result.count("[挥手]") == 1
    assert result.count(r"\pos(960,985)}你好") == 1
    with pytest.raises(ValueError, match="不重叠"):
        fixed_lanes_ass(cues[::-1])
