import pytest

from video_translate.ocr4 import runner
from video_translate.ocr4.export import layout, snap
from video_translate.ocr4.fusion import addition
from video_translate.ocr4.lines import fixed_regions
from video_translate.ocr4.recheck import parse_gaps
from video_translate.ocr4.review import parse


def test_independent_endpoints_and_blank_interval():
    rows = [dict(l=0, h=1500, t="안녕"), dict(l=1800, h=2000, t="네")]
    notes = [dict(l=800, h=1200, t="웃음")]
    assert [z["t"] for z in layout(rows, notes)] == ["안녕", "[웃음]\n안녕", "안녕", "네"]
    assert snap([dict(l=0, h=500), dict(l=534, h=800)])[1]["l"] == 534
    assert snap([dict(l=0, h=500), dict(l=484, h=800)])[0]["h"] == 484


def test_logo_needs_recurring_text_not_just_a_fixed_box():
    frames = [
        (i * 1000, [([350, 410, 500, 440], str(i), 1), ([330, 140, 460, 176], "로고", 0.98)])
        for i in range(40)
    ]
    assert list(fixed_regions(frames).values()) == ["로고"]


def test_v133_short_reply_requires_two_engines_and_own_time():
    speech = dict(q=[[100, 460, "맞아", 0.8]], wh=[], turns=[[50, 700, "second"]], duration=1200)
    assert addition("맞아", 0, 700, speech, [])[0] is None
    speech["wh"] = [[140, 470, " 맞아", 0.9]]
    row, reason = addition("맞아", 0, 700, speech, [])
    assert reason == "accepted" and row["speaker"] == "second"
    assert addition("맞아", 0, 700, speech, [row])[0] is None


def test_review_cannot_invent_ids_or_invalid_word_ranges():
    packet = {"screen": [[4]], "q": [[1], [2]]}
    assert parse("4 C 와\n5 N", packet)[0] == {4: ("C", "와")}
    assert parse_gaps("+1 2 네 맞아요\n=4 1 7 아니요\n+ 2 2 네", packet)[0] == [
        [None, 1, 2, "네 맞아요"],
        [None, 2, 2, "네"],
    ]


def test_existing_experiment_is_never_reused(tmp_path):
    video = tmp_path / "clip.mp4"
    video.touch()
    with pytest.raises(FileExistsError):
        runner.run(video, tmp_path, review=False)


def test_playback_limits_graphic_density_without_changing_full_result():
    speech = [dict(l=100, h=900, t="안녕하세요")]
    notes = [dict(l=0, h=1000, t=str(i), size=24 + i) for i in range(9)]
    play = layout(speech, notes, limit=3)
    assert all(len(row["t"].splitlines()) <= 3 for row in play)
    assert "안녕하세요" in play[1]["t"]
    assert len(layout(speech, notes)[1]["t"].splitlines()) == 10
