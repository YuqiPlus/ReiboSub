import pytest

from video_translate.subtitle.inplace import boundaries
from video_translate.subtitle.inplace.bound_layout import validate
from video_translate.subtitle.positioned import render, reflow_speech


def caption(text, y, a=0, b=3000):
    return {
        "start": a,
        "end": b,
        "box": [300, y, 660, y + 48],
        "text": text,
        "role": "note",
        "status": "located",
    }


def test_mask_and_translation_are_bound_even_when_captions_stack():
    rows = [
        caption("第一行", 295),
        caption("第二行", 335, 400),
        caption("第三行", 375, 1200),
    ]
    rows[1]["status"] = "nearby"
    ass = render(rows, independent_masks=True)
    assert ass.count("RS_note") == 3
    for r in rows:
        l, t, h, b = r["plate"]
        assert r["x"] * 2 == l + h and r["y"] * 2 == t + b
        assert r["text"] in ass
    rows[1]["y"] += 1
    with pytest.raises(ValueError):
        validate(rows)


def test_actual_shared_region_preserves_both_displays():
    rows = [caption("左边", 260), caption("右边", 260, 600)]
    render(rows, independent_masks=True)
    assert all(r["mask"] for r in rows)
    assert rows[0]["y"] != rows[1]["y"]
    assert rows[1]["start"] == 600 and rows[0]["end"] == 3000


def test_voice_stays_centred_above_print_even_when_sides_are_free():
    screen = caption("提示", 470, 500, 1300)
    voice = dict(start=0, end=1900, role="speech", text="你好", box=None)
    answer = dict(voice, start=1900, end=3000, text="好")
    rows = [screen, voice, answer]
    original = render(rows, independent_masks=True, outline_only=True, typography="fit")
    assert voice["x"] == answer["x"] == 960
    assert voice["size"] == answer["size"] == 68
    assert voice["rect"][3] < screen["ink"][1]
    assert answer["rect"][3] == 1056
    assert original.count("RS_speech") == 2
    voice["x"] = 320
    assert reflow_speech(rows) == original


def test_simultaneous_voices_use_separate_centred_rows():
    voice = dict(start=0, end=1200, role="speech", text="你好", box=None)
    reply = dict(voice, start=650, text="你好啊")
    render([voice, reply], independent_masks=True, outline_only=True)
    assert voice["x"] == reply["x"] == 960
    assert reply["rect"][3] < voice["rect"][1]


def test_blocked_centre_uses_preceding_side_then_returns_to_centre():
    from video_translate.subtitle.inplace.bound_layout import lower_lane

    obstacle = {"rect": [800, 500, 1120, 1080]}
    voice = {}
    for previous in (320, 1600):
        lower_lane(voice, "回答", [obstacle], lambda _: 90, previous_x=previous)
        assert (voice["x"] - 960) * (previous - 960) > 0
    lower_lane(voice, "回答", [], lambda _: 90, previous_x=320)
    assert voice["x"] == 960


def test_clean_cut_and_empty_frame_are_distinct():
    old = [0.9] * 4 + [0] * 5
    assert boundaries.handover(range(9), old, [0] * 4 + [1] * 5) == (4, 4)
    assert boundaries.handover(range(9), old, [0] * 5 + [1] * 4) == (4, 5)
    assert boundaries.handover(range(9), old, [0] * 3 + [1] * 6) is None
    assert boundaries.handover(range(9), [0.1] * 9, [0] * 5 + [1] * 4) is None


def test_only_brief_partial_intersections_trigger_inspection():
    a = caption("昨天", 310)
    b = caption("今天", 315, 2890, 5000)
    assert list(boundaries.transitions([b, a])) == [(a, b)]
    for other in [
        caption("远处", 60, 2810, 6000),
        caption("同时", 313, 1100, 5400),
        caption("插话", 311, 2820, 2890),
    ]:
        assert not list(boundaries.transitions([a, other]))


def test_reflow_refuses_existing_destination(tmp_path):
    from video_translate.subtitle.inplace.reflow import reflow

    with pytest.raises(FileExistsError):
        reflow(None, None, tmp_path)


def test_frame_edges_round_down_together_for_plate_and_text():
    row = caption("测试", 310, 1989, 3043)
    row["edge_check"] = {"start": {"previous": 1880, "frame": 1989}}
    lines = render([row], independent_masks=True).splitlines()
    events = [line for line in lines if line.startswith("Dialogue:")]
    assert len(events) >= 2
    assert all(",0:00:01.98,0:00:03.04," in line for line in events)


def test_outline_only_is_white_with_black_stroke_even_for_tiles():
    row = caption("惊讶", 250)
    row["tile"] = "left"
    ass = render([row], independent_masks=True, outline_only=True)
    assert not row["mask"] and "RS_Mask" not in ass
    assert r"\blur" not in ass and r"\1c&HFFFFFF&\3c&H000000&" in ass
    assert r"\bord" in ass and r"\shad0" in ass


def test_ocr_rejection_must_be_checked_when_visible_across_frames():
    from video_translate.hybrid23.evidence import Evidence
    from video_translate.subtitle.inplace.proof import missed_print

    row = dict(
        caption("", 300), ko="반갑습니다", origin="ocr", verdict=["drop", "画面未检出"]
    )
    sample = [
        ([310, 300, 390, 345], "반갑", 0.95),
        ([391, 300, 470, 345], "습니다", 0.96),
    ]
    assert not missed_print(row, Evidence([(200, sample)]), [])
    assert missed_print(row, Evidence([(200, sample), (510, sample)]), []) == [200, 510]


def test_recovered_line_only_replaces_matching_voice_and_keeps_early_audio():
    from video_translate.subtitle.inplace.reflow import restore_print
    from video_translate.subtitle.inplace.v2 import validate as check

    candidate = dict(
        caption("", 300, 1200, 4000),
        id=5,
        origin="ocr",
        ocr_witnesses=[1500, 1700],
        visual_check={"action": "keep"},
        ko="학교에 갔어요",
        verdict=["dialogue", "我去学校了", "학교에 갔어요"],
    )
    speech = dict(
        start=0, end=3800, ko="학교에 갔어요", text="我去学校了", box=None, cues=[1]
    )
    log = {
        "utterances": [
            {"action": "bottom", "item": {"id": 1, "ms": [0, 3800], "ko": speech["ko"]}}
        ]
    }
    rows = [speech]
    restore_print(rows, log, [candidate])
    check(rows, log)
    assert rows[0]["end"] == rows[1]["start"] == 1200
    assert not rows[0]["box"] and rows[1]["box"]
    with pytest.raises(ValueError):
        check(rows[:1], log)
