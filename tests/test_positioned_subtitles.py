import json
from pathlib import Path

import pytest

from video_translate import subtitle_toolbox
from video_translate.hybrid23.evidence import Evidence
from video_translate.models import SubtitleCue
from video_translate.subtitle.convert import read_subtitle_file
from video_translate.subtitle.positioned import compose, render


def test_screen_caption_survives_speech_and_voice_is_not_masked(tmp_path):
    trace = {"spans": [
        dict(id=0, t="[두근]", a=0, b=3000, role="C", xy=[150, 80]),
        dict(id=1, t="안녕", a=1000, b=2000, role="D", xy=None, source="asr310"),
    ]}
    evidence = Evidence([(ms, [([100, 60, 200, 100], "두근", .95),
                               ([450, 80, 520, 110], "안녕", .98)]) for ms in range(0, 3000, 250)])
    source = [SubtitleCue(i+1, i, i+1, "[두근]" + ("\n안녕" if i == 1 else "")) for i in range(3)]
    target = [SubtitleCue(i+1, i, i+1, "[心动]" + ("\n你好" if i == 1 else "")) for i in range(3)]
    rows = compose(trace, evidence, source, target)
    ass = render(rows)
    assert len(rows) == 2 and rows[0]["cues"] == [1, 2, 3]
    assert rows[0]["display"] == "心动" and rows[1]["y"] > 900
    assert ass.count("RS_Mask") == 1 and ass.count("你好") == 1
    info = subtitle_toolbox.save_upload(tmp_path, filename="test.ass", content=ass.encode())
    assert info["cue_count"] == 2
    result = subtitle_toolbox.run_mechanical(info, tmp_path/info["upload_id"], tmp_path/"out",
                                              operation="convert", output_format="bcc")
    body = json.loads(Path(result["output_path"]).read_bytes())["body"]
    assert [(s["location"], s["content"]) for s in body] == [(7, "[心动]"), (2, "你好")]


def test_adjacent_lines_form_one_block_in_bcc(tmp_path):
    from video_translate.subtitle.convert import convert_subtitle_file
    rows = [dict(start=0, end=2000, role="dialogue", box=[200, y, 600, y+35], text=t)
            for y, t in [(240, "上行"), (280, "下行")]]
    path = tmp_path/"layout.ass"
    path.write_text(render(rows), encoding="utf-8")
    assert len(read_subtitle_file(path)) == 2
    body = json.loads(convert_subtitle_file(path, output_format="bcc").read_bytes())["body"]
    assert len(body) == 1 and body[0]["content"] == "上行\n下行"


def test_weak_or_unrelated_recognition_never_covers_the_picture():
    source = [SubtitleCue(1, 0, 1, "오랜만입니다")]
    target = [SubtitleCue(1, 0, 1, "好久不见")]
    evidence = Evidence([(0, [([10, 10, 130, 30], source[0].text, .99)])])
    rows = compose({"spans": []}, evidence, source, target)
    ass = render(rows)
    assert "RS_Mask" not in ass and "好久不见" in ass
    with pytest.raises(ValueError):
        compose({"spans": []}, evidence, source, [SubtitleCue(1, 0, 2, "错轴")])


def test_large_split_caption_is_reviewed_as_one_word_and_stays_on_both_sides():
    from video_translate.subtitle.split_tiles import review

    source = [SubtitleCue(1, 0, 2, "[시]\n[작]")]
    target = [SubtitleCue(1, 0, 2, "[时间]\n[作品]")]
    boxes = [([120, 210, 220, 317], "시", .95), ([710, 212, 810, 315], "작", .96)]
    samples = Evidence([(0, boxes), (500, boxes), (1000, boxes)])
    rows = compose({"spans": []}, samples, source, target)

    def vote(prompt, data):
        assert data[0]["ko"] == ["시", "작"]
        return {"pairs": [dict(id=0, action="split", joined="시작", confidence=97, left="开", right="始")]}

    review(rows, samples, vote)
    ass = render(rows)
    assert [(r["display"], r["x"]) for r in rows] == [("开", 340), ("始", 1520)]
    assert r"\blur" in ass
    assert all(r["mask"] and r["y"] < 700 for r in rows)


def test_no_role_brackets_even_if_location_uncertain():
    rows = [dict(start=0, end=900, box=None, role="note", text="【危险】 [别动]")]
    render(rows)
    assert rows[0]["display"] == "危险 别动"
