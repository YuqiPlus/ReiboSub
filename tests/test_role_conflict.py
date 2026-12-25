from dataclasses import replace

import pytest

from video_translate.agent import role_conflict as rc
from video_translate.agent import sentence_qc
from video_translate.models import SubtitleCue as Cue


def sample():
    checks = [dict(a=0, b=1900, t="그냥 오늘은", status="kept"),
              dict(a=1900, b=3500, t="날씨가 좋네요", status="kept")]
    trace = dict(dialogue_audit=dict(engine="asr310", checks=checks),
                 rows=[dict(a=500, b=3500, t="오늘은", role="D"),
                       dict(a=500, b=3500, t="날씨가 좋네요", role="D")])
    words = [[50, 400, "그냥"], [550, 1850, "오늘은"], [1950, 3400, "날씨가 좋네요"]]
    speech = dict(turns=[[0, 3550, "A"]], q=words, wh=words)
    cues = [Cue(1, 0, .5, "今天呢"), Cue(2, .5, 1.9, "[今天天气不错]\n今天呢"),
            Cue(3, 1.9, 3.5, "今天\n天气真不错")]
    return cues, trace, speech


def test_role_reversal_needs_raw_reading_and_independent_verification(tmp_path, monkeypatch):
    cues, trace, speech = sample()
    items = rc.collect(cues, trace, speech, ())
    p, = items
    assert not any("[" in t for _, _, lines in p["zh"] for t in lines)
    p["visual"] = dict(role="spoken", screen_text="오늘은 날씨가 좋네요", single_turn=True, confidence=99)
    p["vote"] = dict(action="spoken", text="今天天气真不错", confidence=96)

    def run():
        return rc.resolve(items, cues, trace, speech, (), tmp_path)

    monkeypatch.setattr("video_translate.agent.sentence_overlap.inspect", lambda *a, **kw: None)
    assert run() == cues

    def verify(requests, *args, **kwargs):
        for r in requests:
            r["vote"] = dict(approve=True, confidence=98)
    monkeypatch.setattr("video_translate.agent.sentence_overlap.inspect", verify)
    result = run()
    assert all(c.text == "今天天气真不错" for c in result)
    assert sentence_qc.stitch_points(cues, result, ()) == [500, 1900]
    p["visual"]["screen_text"] += " 이름"
    assert run() == cues
    assert rc.collect(cues, trace, speech, {2}) == []
    assert rc.collect(cues, trace, dict(speech, turns=speech["turns"]+[[600,1500,"B"]]), ()) == []
    trace["rows"].append(dict(a=1000, b=2000, role="C", t="[감탄]"))
    assert rc.collect(cues, trace, speech, ()) == []


def test_late_token_needs_two_clocks_and_no_real_repeat():
    late = [[3350, 3650, "우리"]]
    assert rc._late("우리", 1100, 1700, 3300, dict(q=late, wh=late))
    assert not rc._late("우리", 1100, 1700, 3300, dict(q=late))
    assert not rc._late("우리", 1100, 1700, 3300,
                        dict(q=late, wh=[[1200, 1500, "우리"]] + late))


def test_timing_only_for_verified_slices_and_empty_space():
    cues = [Cue(1, 1, 2, "其实……"), Cue(2, 5, 7, "我们都很开心")]
    moved = rc.retime(cues, [[1000, 2000, 3500, 4800, "其实……"]])
    assert moved == [replace(cues[0], start=3.5, end=4.8), cues[1]]
    for item in ([1000,2000,3800,5300,"其实……"], [1000,2000,3500,4800,"别的文本"]):
        with pytest.raises(ValueError):
            rc.retime(cues, [item])


def test_true_repeated_adverbs_not_removed():
    checks = [dict(a=1000, b=3100, t="너는 정말"), dict(a=5500, b=7000, t="대단해")]
    cues = [Cue(1, 1, 3.1, "我觉得你 真的"), Cue(2, 5.5, 7, "真的很棒")]
    trace = dict(dialogue_audit=dict(checks=checks))
    late = [[5550, 5800, "정말"]]
    speech = dict(turns=[[1000, 2800, "A"], [5500, 7000, "A"]], q=late, wh=late)
    assert rc.displaced_tails(cues, trace, speech, ())[0][0].text == "我觉得你"
    assert rc.displaced_tails(cues, trace, speech, {1})[0] == cues
    speech["wh"] = [[2700, 2900, "정말"]] + late
    assert rc.displaced_tails(cues, trace, speech, ())[0] == cues


def test_late_chain_needs_independent_speech_onsets_and_keeps_note(tmp_path, monkeypatch):
    checks = [dict(a=0, b=800, t="그래서", status="kept"),
              dict(a=3000, b=3700, t="항상", status="kept"),
              dict(a=5500, b=10000, t="그냥 생각을 했어요", status="kept")]
    trace = dict(dialogue_audit=dict(checks=checks))
    words = [[3000, 3400, "그래서"], [5500, 5900, "항상"], [8200, 8800, "생각을"]]
    speech = dict(q=words, wh=words, turns=[[3000, 3500, "A"], [5500, 6000, "A"], [8200, 9990, "A"]])
    cues = [Cue(1, 0, .2, "[沉思]\n所以"), Cue(2, .2, .8, "所以"), Cue(3, 3, 3.7, "总是"),
            Cue(4, 5.5, 8, "我一直在想"), Cue(5, 8, 10, "我一直在想")]
    item = dict(id=1, keys=[3, 4], start=5500, end=10000, ms=[8000, 10000],
                text=cues[-1].text, status="applied")
    def decide(requests, *args, **kwargs):
        requests[0]["vote"] = dict(approve=True, confidence=92, lead=["所以……", "总是……"])
    monkeypatch.setattr("video_translate.agent.sentence_overlap.inspect", decide)
    result, times = rc.timing(cues, trace, speech, (), [item], tmp_path)
    timed = rc.retime(result, times)
    assert timed[0].text == "[沉思]" and timed[1].start == 3 and timed[2].start == 5.5
    assert timed[2].end == timed[3].start and timed[3].end == 8
    assert rc.timing(cues, trace, speech, {1}, [item], tmp_path) == (cues, [])
    speech["turns"].append([50, 750, "B"])
    assert rc.timing(cues, trace, speech, (), [item], tmp_path) == (cues, [])
