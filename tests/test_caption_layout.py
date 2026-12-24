import json
from dataclasses import replace
from pathlib import Path

import pytest

from video_translate.agent import caption_layout as cl
from video_translate.agent.stable_lanes import stable_ass
from video_translate.models import SubtitleCue


def test_caption_only_scene_reaches_delivery(tmp_path, monkeypatch):
    from video_translate.agent import scene_layout
    from video_translate.agent.stable_lanes import stable_srt
    from video_translate.subtitle.delivery import export_playback
    from video_translate.subtitle.srt import read_srt

    trace = tmp_path / "trace.json"
    trace.write_text(
        json.dumps(
            {
                "rows": [
                    {"order": i, "role": "C", "a": 0, "b": 2000, "ids": [i], "t": t}
                    for i, t in enumerate(["[우]", "[좌]"])
                ],
                "spans": [{"id": 0, "xy": [780, 430]}, {"id": 1, "xy": [150, 430]}],
            }
        )
    )
    src, dst = tmp_path / "ko.srt", tmp_path / "zh.srt"
    src.write_text(stable_srt([SubtitleCue(1, 0, 2, "[우]\n[좌]")]))
    dst.write_text(stable_srt([SubtitleCue(1, 0, 2, "[右]\n[左]")]))
    monkeypatch.setattr(cl, "review", lambda items, root: None)
    source = {
        "path": src,
        "trace": trace,
        "speech_timing": trace,
        "media": tmp_path / "video.mp4",
    }
    layout = scene_layout.prepare(source, dst, tmp_path, set())
    assert layout["caption_groups_merged"] == 1
    paths = export_playback(dst, tmp_path / "display.srt", version="new", layout=layout)
    assert read_srt(Path(paths["translated_sidecar"]))[0].text == "[左 / 右]"
    assert read_srt(dst)[0].text == "[右]\n[左]"


def scene(points=((155, 455), (173, 421)), text="[下行]\n[上行]"):
    cues = [
        SubtitleCue(1, 0, 1, text),
        SubtitleCue(2, 1, 3, text + "\n\u2060甲　　　乙\u2060"),
    ]
    trace = {"spans": [{"id": k, "xy": xy} for k, xy in enumerate(points)]}
    rows = [{"order": k, "ids": [k], "t": str(k)} for k in range(len(points))]
    return cues, trace, [(0, 1000, rows), (1000, 3000, rows)]


def test_stack_order_uses_whole_lifetime_across_speaker_slices():
    cues, trace, timeline = scene()
    items = cl.collect(cues, trace, timeline)
    assert items[0]["order"] == [2, 1]
    result = cl.apply(cues, items)
    assert result[0].text == "[上行 / 下行]"
    assert result[1].text == result[0].text + "\n\u2060甲　　　乙\u2060"
    assert stable_ass(result).count(result[0].text) == 1
    assert not cl.collect(cues, trace, timeline, {2})
    assert cl.apply(cues, items, {2}) == cues


def test_column_major_and_horizontal_order():
    cues, trace, timeline = scene(
        ((720, 430), (180, 360), (180, 410), (718, 371)),
        "[右下]\n[左上]\n[左下]\n[右上]",
    )
    items = cl.collect(cues, trace, timeline)
    assert items[0]["order"] == [2, 3, 4, 1]
    assert cl.apply(cues, items)[0].text == "[左上 / 左下 / 右上 / 右下]"
    cues, trace, timeline = scene(((730, 434), (200, 448)), "[右边]\n[左边]")
    assert cl.collect(cues, trace, timeline)[0]["order"] == [2, 1]


def test_no_merge_across_partially_overlapping_captions_or_dialogue():
    cues, trace, timeline = scene()
    cues[0] = replace(cues[0], text="[下行]")
    assert not cl.collect(cues, trace, timeline)
    cues, trace, timeline = scene(text="[甲] 你好\n[乙] 再见")
    assert not cl.collect(cues, trace, timeline)
    cues, trace, timeline = scene()
    cues[1] = replace(cues[1], text="[下行]\n[后来出现]\n[上行]")
    assert cl.apply(cues, cl.collect(cues, trace, timeline)) == cues


@pytest.mark.parametrize(
    "vote",
    [
        {},
        {"order": [1, 1], "links": ["join"], "confidence": 99},
        {"order": [1, 2], "links": ["插入其他译文"], "confidence": 100},
        {"order": [1, 2], "links": ["slash"], "confidence": 55},
    ],
)
def test_missing_coordinates_and_invalid_order_never_guess(vote):
    cues, trace, timeline = scene((None, None))
    items = cl.collect(cues, trace, timeline)
    items[0]["vote"] = vote
    assert cl.apply(cues, items) == cues


def test_model_can_select_separators_but_not_rewrite(monkeypatch, tmp_path):
    from video_translate.agent import sentence_overlap

    def choose(requests, *args, **kwargs):
        requests[0]["vote"] = {
            "order": [1, 2],
            "links": ["join"],
            "confidence": 95,
            "text": "无关文字",
        }

    monkeypatch.setattr(sentence_overlap, "inspect", choose)
    cues, trace, timeline = scene(((350, 380), (512, 439)), "[令人期待的]\n[新舞台]")
    out, items = cl.layout(cues, trace, timeline, set(), tmp_path)
    assert out[0].text == "[令人期待的新舞台]"
    assert items[0]["status"] == "merged"


def test_long_captions_do_not_force_a_wrap():
    cues, trace, timeline = scene(
        ((350, 380), (512, 439)), "[" + "甲" * 12 + "]\n[" + "乙" * 12 + "]"
    )
    assert cl.apply(cues, cl.collect(cues, trace, timeline)) == cues


def test_new_brief_display_rolls_back_whole_group():
    cues, trace, timeline = scene()
    items = cl.collect(cues, trace, timeline)
    output = cl.apply(cues, items)
    output[0] = replace(output[0], end=0.2)
    assert cl.verify(cues, output, items) == cues
    assert items[0]["status"] == "rollback"
