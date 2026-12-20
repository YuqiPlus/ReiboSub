import pytest

from video_translate.hybrid1.__main__ import output, parse_review
from video_translate.hybrid1.fusion import combine, name_consensus, one_copy
from video_translate.hybrid1.visual import playback, static_overlay


def line(t, **kw):
    return dict(dict(l=0, h=2100, t=t, n=6, p=0.97, x=300, y=400, size=32, source="screen", line=1), **kw)


def sample(roles=None):
    words = [[10, 950, "안녕하세요", 0.95], [1100, 1850, " 반가워요", 0.93]]
    speech = dict(wh=words, q=words, turns=[[0, 2000, "p"]], duration=2500)
    return combine([], speech, [], base=dict(track=[], caps=[line("긴장")]), roles=roles)


def test_caption_is_not_a_voice_veto(tmp_path):
    data = sample()
    assert [r["t"] for r in data["track"]] == ["안녕하세요 반가워요"]
    output(data, 2500, tmp_path / "out")
    assert "[긴장]\n안녕하세요 반가워요" in (tmp_path / "out" / "combined.ko.srt").read_text()
    with pytest.raises(FileExistsError):
        output(data, 2500, tmp_path / "out")


def test_reject_music_and_forged_vote():
    assert not sample({"0": "M"})["track"]
    assert parse_review("V 0 M\nV 1 A\nV 2 X", dict(screen=[], voice=[[0, 10, 20, "a"]])) == (
        {},
        ([], {0: "M"}),
    )


def test_keep_two_people_and_deduplicate_one():
    rows = [
        line("우리 처음 만났죠"),
        line("오늘 처음 만났죠", source="audio"),
        line("저도 처음이에요", source="voice"),
    ]
    kept, dropped = one_copy(rows)
    assert kept == [rows[0], rows[2]] and dropped[0]["kept"] == rows[0]["t"]


def test_name_correction_needs_unambiguous_nearby_screen():
    row = line("강혜영 씨의 가족", source="voice")
    assert name_consensus([row], [line("강혜연")])[0]["t"] == "강혜연 씨의 가족"
    assert name_consensus([row], [line("강혜연"), line("강혜영")]) == [row]
    assert name_consensus([row], [line("강혜연", l=3100, h=4300)]) == [row]


def test_persistent_board_not_dialogue():
    rows = [line(str(i), l=i * 15000, h=i * 15000 + 15000, size=18) for i in range(3)]
    assert static_overlay(rows[0], rows)
    assert not static_overlay(line("다음 대사", size=18), rows)


def test_transitions_keep_silence():
    data = dict(track=[line("하나", h=990), line("둘", l=1050)], caps=[], voice=[])
    assert [(r["l"], r["h"]) for r in playback(data)] == [(0, 990), (1050, 2100)]
