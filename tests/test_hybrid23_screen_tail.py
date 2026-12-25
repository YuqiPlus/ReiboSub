import pytest

from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.playback import baseline, flatten


def example(case="stable"):
    head, tail = "우리 팀은 두", "명이라는"
    if case == "unrelated":
        head = "이제 출발"
    seq = [(0, 800, head + "\n" + tail), (800, 2000, head)]
    tracks = [
        dict(l=0, h=2000, t=head, x=120, y=300, source="screen"),
        dict(l=0, h=800, t=tail, x=228, y=300, source="screen"),
    ]
    if case == "voice":
        tracks[1]["source"] = "audio"
    ignored = [dict(l=0, h=2000, t="사실", x=290, y=300, source="screen")]
    samples = []
    for t in range(0, 2000, 200):
        boxes = [([60, 280, 185, 320], head, .99)]
        if not (case == "disappear" and t >= 800 or case == "gap" and 800 <= t <= 1200):
            word = "명입니다" if case == "changed" and t >= 800 else tail
            boxes += [([190, 280, 265, 320], word, .99)]
            if case != "no_extra":
                boxes += [([270, 280, 310, 320], "사실", .99)]
        samples.append((t, boxes))
    ev = Evidence(samples, dict(track=tracks, ignored=[] if case == "unlocated" else ignored))
    return baseline(seq, ev)


@pytest.mark.parametrize("case,expected", [("stable", "우리 팀은 두 명이라는 사실"),
                                           ("no_extra", "우리 팀은 두 명이라는")])
def test_recover_only_the_sustained_suffix(case, expected):
    result = example(case)
    assert flatten(result["rows"]) == [(0, 2000, expected)]
    assert result["edits"][-1]["after"] == 6


@pytest.mark.parametrize("case", ["gap", "disappear", "changed", "voice", "unrelated", "unlocated"])
def test_never_extend_an_unproven_suffix(case):
    result = example(case)
    assert len(result["rows"]) == 2
    assert not any(e["kind"] == "screen_tail" for e in result["edits"])
