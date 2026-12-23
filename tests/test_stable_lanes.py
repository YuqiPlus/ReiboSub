import pytest

from video_translate.agent.stable_lanes import FILLER, plan, stable_ass, stable_srt
from video_translate.models import SubtitleCue


def cues(*texts):
    return [SubtitleCue(i+1, i, i+1, text) for i, text in enumerate(texts)]


def test_reserve_only_for_the_lifetime_of_a_continuing_line():
    seq = cues("[看表]", "[看表]\n等等", "[看表]", "[出发]")
    srt = stable_srt(seq)
    assert srt.count("[看表]\n" + FILLER) == 2
    assert "[看表]\n等等" in srt and srt.endswith("[出发]\n")
    ass = stable_ass(seq)
    assert ass.count("[看表]") == 1
    assert "0:00:00.00,0:00:03.00" in ass
    assert r"\pos(960,907)}[看表]" in ass
    assert r"\pos(960,985)}等等" in ass
    assert r"\pos(960,985)}[出发]" in ass


def test_overlapping_dialogues_and_late_caption_use_the_same_baselines():
    seq = cues("甲", "甲\n[惊讶]\n乙", "[惊讶]\n乙", "乙")
    _, rows = plan(seq)
    assert {r.text: r.lane for r in rows} == {"[惊讶]": 2, "甲": 1, "乙": 0}
    assert "[惊讶]\n" + FILLER + "\n乙" in stable_srt(seq)


def test_equal_text_after_a_gap_is_a_new_event_and_duplicate_lines_survive():
    seq = cues("[笑]\n好\n好")
    seq.append(SubtitleCue(2, 1.5, 2, "[笑]"))
    _, tracks = plan(seq)
    assert [r.lane for r in tracks] == [2, 1, 0, 0]
    assert stable_ass(seq).count("[笑]") == 2
    assert FILLER not in stable_srt(seq)


def test_bad_input_never_silently_removes_a_line():
    with pytest.raises(ValueError):
        stable_ass(cues("甲", "乙")[::-1])
    with pytest.raises(ValueError):
        stable_srt(cues("[配字]\n" + FILLER))
    with pytest.raises(ValueError):
        stable_ass([SubtitleCue(1, 0, .002, "短")])


def test_rolling_dialogues_reuse_slots_and_never_force_caption_to_move(tmp_path):
    from video_translate.agent.chinese_layout import fixed_lanes_ass
    from video_translate.subtitle.srt import read_srt
    from video_translate.subtitle.delivery import export_playback

    seq = cues(*(f"[介绍]\n发言{i}\n发言{i+1}" for i in range(30)))
    frames, tracks = plan(seq)
    assert [r.text for r in tracks].count("[介绍]") == 1
    for (_, _, live), cue in zip(frames, seq):
        assert [r.text for r in live] == cue.text.splitlines()
        assert 6 > live[0].lane > live[1].lane > live[2].lane >= 0
    raw = tmp_path / "raw.srt"
    from video_translate.subtitle.srt import write_srt
    write_srt(seq, raw)
    exported = export_playback(raw, tmp_path/"standard.srt", version="v1")
    assert read_srt(tmp_path/"standard.srt") == seq
    assert exported["playback_ass"]
    assert (tmp_path/"standard.固定轨道.ass").read_text(encoding="utf-8-sig") == fixed_lanes_ass(seq)


def test_wrapped_parts_stay_together_and_actual_overflow_is_not_truncated():
    seq = cues("甲乙丙丁", "甲乙丙丁\n谢谢")
    frames, _ = plan(seq, wrap_at=2)
    assert [[r.lane for r in live] for _,_,live in frames] == [[2,1],[2,1,0]]
    with pytest.raises(ValueError, match="同屏需要 7 行"):
        stable_ass(cues("一\n二\n三\n四\n五\n六\n七"))
