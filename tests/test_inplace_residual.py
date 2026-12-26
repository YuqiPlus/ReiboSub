from copy import deepcopy

import pytest

from video_translate.subtitle.inplace import panels, residual, v2
from video_translate.subtitle.positioned import render


def example():
    screen = {
        "start": 500,
        "end": 3900,
        "role": "dialogue",
        "ko": "학교에 갔어",
        "text": "去了学校",
        "sid": 3,
        "box": [160, 365, 740, 472],
    }
    voice = {
        "start": 0,
        "end": 4000,
        "role": "speech",
        "ko": "학교에 갔어. 진짜?",
        "text": "去了学校。真的？",
        "box": None,
        "cues": [1],
    }
    item = {
        "id": 1,
        "ms": [0, 4000],
        "ko": "학교에 갔어.\n- 진짜?",
        "before": [],
        "after": [],
        "wh": "",
        "q": "",
    }
    choice = {
        "id": 1,
        "proposal": [1, "subtract", "학교에 갔어", [3], "真的？", 99, "同句"],
        "review": [1, "yes", "插话保留"],
        "acceptance": [1, "pass", "通过"],
    }
    return (
        [screen, voice],
        {"utterances": [{"item": item, "action": "bottom"}]},
        [choice],
    )


def test_keep_other_speaker_only_and_verify_timing():
    rows, log, choices = example()
    old = deepcopy(rows[0])
    result = residual.apply(rows, log, choices, [[[3050, 3850, "진짜", 1]]])
    v2.validate(result, log)
    assert rows[0] == old
    assert rows[1]["text"] == "真的？" and rows[1]["start"] == 2950
    rows[1]["start"] += 10
    with pytest.raises(ValueError):
        v2.validate(result, log)


@pytest.mark.parametrize("risk", ["note", "unknown", "speaker", "review", "duplicate"])
def test_unsafe_cuts_keep_both(risk):
    rows, log, choices = example()
    if risk == "note":
        rows[0]["role"] = "note"
    if risk == "unknown":
        choices[0]["proposal"][3] = [999]
    if risk == "speaker":
        choices[0]["proposal"][2] = "학교에 갔어. 진짜?"
    if risk == "review":
        choices[0]["acceptance"][1] = "reject"
    if risk == "duplicate":
        rows[1]["ko"] = "학교에 갔어 학교에 갔어"
    before = deepcopy(rows)
    assert residual.apply(rows, log, choices, []) == before[::-1]


def test_anchor_cannot_double_translation_or_erase_real_repetition():
    anchor = ["준비됐나요", "准备好了吗？"]
    assert (
        residual.repair_anchor("现在准备好了吗@", anchor, "지금 준비됐나요")
        == "现在准备好了吗？"
    )
    assert (
        residual.repair_anchor("准备好了吗？@", anchor, "준비됐나요 준비됐나요")
        == "准备好了吗？准备好了吗？"
    )


def test_bottom_lane_is_not_pushed_by_plate():
    rows, _, _ = example()
    render(rows, independent_masks=True)
    assert rows[1]["y"] >= 950
    assert rows[1]["rect"][1] > rows[0]["ink"][3]


def test_program_caption_and_voices_survive_document():
    rows, _, _ = example()
    table = [
        dict(rows[0], sid=i, box=[100, 90 + i * 20, 400, 108 + i * 20])
        for i in range(10, 19)
    ]
    votes = [[i, "document", 98, "榜单"] for i in range(10, 19)]
    kept, removed, _ = panels.panels(rows + table, votes)
    assert kept == rows and len(removed) == 9


def test_bilingual_print_keeps_english_without_second_chinese_overlay(monkeypatch):
    rows, _, _ = example()
    english = dict(rows[0], sid=4, box=[160, 320, 740, 365], ko="I went to school.")
    rows = [rows[0], english]
    monkeypatch.setattr(
        residual, "batches", lambda *a, **kw: {4: [4, "pair", 99, "同一发言"]}
    )
    residual.bilingual(None, None, {}, rows, {}, 1)
    result = render(rows, independent_masks=True)
    assert result.count("去了学校") == 1
    assert not english["mask"] and rows[0]["mask"]


def test_preserve_answer_even_when_adjacent_to_promotion():
    rows, _, _ = example()
    caption = dict(rows[0], box=[120, 494, 630, 515])
    ads = [dict(caption, sid=i, ko="promo") for i in (7, 8)]
    kept, _, _ = panels.panels(
        [caption, *ads], [[7, "bug", 95, "角标"], [8, "bug", 99, "角标"]]
    )
    assert kept == [caption]


def echo_example(role="dialogue", ko="학교에 갔어", spoken=None, zh="去了学校"):
    rows, log, _ = example()
    rows[0].update(role=role, ko=ko, text=zh)
    rows[1].update(ko=spoken or ko, text=zh)
    log["utterances"][0]["item"]["ko"] = rows[1]["ko"]
    return rows, log


def echo_votes(monkeypatch, *, action="same", bottom="", review="pass"):
    def mock(video, root, workers, ctx, prompt, items, valid, **kwargs):
        results = {}
        for item in items:
            i = item["id"]
            vote = {residual.SAME: [i, "same", 3, 92, "same"],
                    residual.ECHO: [i, action, bottom, 98, "matched"],
                    residual.ECHO_CHECK: [i, review, "checked"]}[prompt]
            assert valid(item, vote)
            results[i] = vote
        return results
    monkeypatch.setattr(residual, "batches", mock)


def test_same_korean_and_question_use_the_correct_columns(monkeypatch):
    rows, log = echo_example(ko="학교에 갔어?", zh="去学校了？")
    rows[1]["text"] = "你去学校了？"
    echo_votes(monkeypatch)
    result = residual.exact_pass(None, None, {}, rows, log, 1)
    assert result == rows[:1]
    v2.validate(result, log)


def test_keep_leading_question_before_print_and_never_duplicate_it(monkeypatch):
    rows, log = echo_example(spoken="정말요? 학교에 갔어")
    rows[0]["start"] = 1300
    echo_votes(monkeypatch, action="split", bottom="真的吗？")
    result = residual.exact_pass(None, None, {}, rows, log, 1)
    assert result[1]["text"] == "真的吗？" and result[1]["end"] == 1300
    v2.validate(result, log)


def test_direct_bilingual_note_is_kept_and_binding_is_validated(monkeypatch):
    rows, log = echo_example("note", "My turn", "제 차례", "轮到我")
    log["utterances"][0]["second"] = [1, "제 차례", "轮到我", "same", [3], ""]
    echo_votes(monkeypatch)
    result = residual.exact_pass(None, None, {}, rows, log, 1)
    assert result == rows[:1] and result[0]["role"] == "note"
    v2.validate(result, log)
    result[0]["text"] = "轮到别人"
    with pytest.raises(ValueError):
        v2.validate(result, log)


@pytest.mark.parametrize("risk", ["description", "two", "repeat", "reply", "human", "reject", "far"])
def test_same_translation_is_not_blanket_permission(monkeypatch, risk):
    rows, log = echo_example()
    if risk == "description":
        rows[0].update(role="note", ko="등교 중")
    elif risk == "two":
        rows.append(dict(rows[1], cues=[2]))
        log["utterances"].append(dict(log["utterances"][0], item=dict(log["utterances"][0]["item"],id=2)))
    elif risk == "repeat":
        rows[1]["ko"] += " 학교에 갔어"
    elif risk == "reply":
        log["utterances"][0]["item"]["ko"] += "\n- 네"
    elif risk == "human":
        log["utterances"][0]["item"]["human"] = {"translation":"去了学校"}
    elif risk == "far":
        rows[0].update(start=3950, end=5200)
    before = deepcopy(rows)
    echo_votes(monkeypatch, review="reject" if risk == "reject" else "pass")
    assert residual.exact_pass(None, None, {}, rows, log, 1) == before
    v2.validate(rows, log)


def test_previous_partition_is_preserved_when_remainder_is_also_on_screen(monkeypatch):
    rows, log, choices = example()
    log["utterances"][0]["item"]["ko"] = rows[1]["ko"]
    rows = residual.apply(rows, log, choices, [[[3050, 3850, "진짜", 1]]])
    rows.append(dict(rows[0], start=2950, sid=4, ko="진짜?", text="真的？", role="note"))
    echo_votes(monkeypatch)
    result = residual.exact_pass(None, None, {}, rows, log, 1)
    assert [r["sid"] for r in result] == [3, 4]
    assert log["utterances"][0]["partition"]["refs"] == [3]
    v2.validate(result, log)
    with pytest.raises(ValueError):
        v2.validate(result[1:], log)


def test_late_echo_keeps_early_voice_until_print_appears(monkeypatch):
    rows, log = echo_example(role="note")
    rows[0]["start"] = 2100
    echo_votes(monkeypatch)
    result = residual.exact_pass(None, None, {}, rows, log, 1)
    assert result[1]["end"] == result[0]["start"]
    v2.validate(result, log)
    result[1]["end"] -= 20
    with pytest.raises(ValueError):
        v2.validate(result, log)
