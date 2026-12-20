import pytest

from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.layout import flatten
from video_translate.hybrid23.playback import baseline, load_srt, render, save


def test_later_caption_does_not_displace_dialogue(tmp_path):
    seq = [(0, 1500, "안녕"), (1500, 3000, "[웃음]\n안녕"), (3300, 4100, "네")]
    tr = baseline(seq, Evidence())
    assert flatten(tr["rows"]) == [
        (0, 1500, "안녕"),
        (1500, 3000, "안녕\n[웃음]"),
        (3300, 4100, "네"),
    ]
    assert render(tr)["stable.ko.ass"].count("안녕") == 1
    dest = tmp_path / "result"
    save(dest, tr)
    assert load_srt(dest / "play.ko.srt") == flatten(tr["rows"])
    with pytest.raises(FileExistsError):
        save(dest, tr)


def test_protect_short_speech_and_gap():
    seq = [
        (0, 600, "먼저"),
        (600, 770, "먼저\n네"),
        (770, 1400, "먼저"),
        (1417, 2000, "다음"),
    ]
    assert flatten(baseline(seq, Evidence())["rows"]) == seq


def test_same_glyph_run_resolves_spelling_only_with_evidence():
    seq = [(0, 1350, "[하나둘]"), (1350, 1600, "[하나들]")]
    assert len(baseline(seq, Evidence())["spans"]) == 2
    boxes = [([10, 10, 80, 30], "하나둘", 0.96)]
    tr = baseline(seq, Evidence([(1200, boxes), (1400, boxes)]))
    assert flatten(tr["rows"]) == [(0, 1600, "[하나둘]")]
    assert tr["edits"][0]["kind"] == "tail"


def test_flash_rejected_before_writing(tmp_path):
    with pytest.raises(ValueError, match="100 ms"):
        save(tmp_path / "out", baseline([(0, 20, "아")], Evidence()))
    assert not (tmp_path / "out").exists()
