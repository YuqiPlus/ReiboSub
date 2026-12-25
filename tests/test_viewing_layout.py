import pytest

from video_translate.agent import viewing_layout as layout
from video_translate.models import SubtitleCue


def seq(*texts):
    return [SubtitleCue(i + 1, i, i + 1, t) for i, t in enumerate(texts)]


def width(text):
    return 50 * len(text)


def test_three_row_budget_and_stable_partial_overlap():
    cues = seq("[景象]", "[景象]\n甲", "[景象]\n甲\n乙\n丙", "[景象]\n乙", "乙")
    views, tiles = layout.plan(cues, width)
    assert len(tiles) == 4
    assert all(0 <= t.lane <= 2 for t in tiles)
    assert all(v[0].note for v in views[:-1])
    assert [(t.start, t.end) for t in tiles if t.text == "乙"] == [(2000, 5000)]
    srt, ass = layout.render(cues, width)
    assert ",72," in ass and ass.count("[景象]") == 1
    assert max(len(part.splitlines()) - 2 for part in srt.strip().split("\n\n")) <= 3


def test_only_adjacent_coextensive_labels_share_a_slash():
    cues = seq("[先]", "[左]\n[先]\n好\n好", "[迟]\n[到]\n嗯")
    views, tiles = layout.plan(cues, width)
    assert [t.text for t in views[1][:2]] == ["[左]", "[先]"]
    assert sum(t.text == "好" for t in tiles) == 2
    assert views[2][0].text == "[迟 / 到]"
    assert len({t.lane for t in views[2]}) == 2


def test_roman_words_and_silence_are_preserved():
    text = "字" * 18 + "，Hello World " + "长" * 12
    cs = [SubtitleCue(1, 0, 1, text), SubtitleCue(2, 1.2, 2, text)]
    _, tiles = layout.plan(cs, width)
    assert len(tiles) == 4
    assert sum("Hello" in t.text for t in tiles) == 2
    assert all(t.end <= 1000 or t.start >= 1200 for t in tiles)


def test_excess_information_never_truncated():
    with pytest.raises(layout.LayoutOverflow):
        layout.render(seq("\n".join(["长" * 22] * 4)), width)
    with pytest.raises(ValueError):
        layout.render(seq("短", "另一句")[::-1], width)


def test_overlap_is_not_speaker_evidence():
    cues = seq("前句", "[说明]\n前句\n下句", "下句")
    srt, ass = layout.render(cues, width)
    assert layout.MARK not in srt
    assert ass.count("pos(960,") == 3
    assert ass.count("前句") == ass.count("下句") == 1
    srt, ass = layout.render(seq("[说明]\n甲\n乙\n丙"), width)
    assert layout.MARK not in srt
    assert ass.count("pos(960,") == 3


def test_swapped_continuing_labels_match_the_stable_preview():
    from video_translate.agent.stable_lanes import stable_srt

    cues = seq("[甲]", "[甲]\n[乙]", "[甲]\n[乙]\n[甲]", "[乙]\n[甲]", "[乙]")
    normalized = seq("[甲]", "[甲]\n[乙]", "[甲]\n[乙]\n[甲]", "[甲]\n[乙]", "[乙]")
    assert stable_srt(cues) == stable_srt(normalized)
    assert layout.render(cues, width) == layout.render(normalized, width)
