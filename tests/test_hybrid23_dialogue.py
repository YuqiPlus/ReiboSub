import pytest

from video_translate.hybrid23.dialogue import audit_playback, complete, place, scene_coverage
from video_translate.hybrid23.layout import flatten


def sample():
    rows = [
        dict(a=1000, b=4000, role="C", t="[웃음]", ids=[0], order=0),
        dict(a=1000, b=2600, role="D", t="미안해 나라고 했어", ids=[1], order=1),
    ]
    words = [[1000, 1500, " 미안해", .95], [1500, 2100, " 나라고", .95],
             [2100, 2600, " 했어", .92], [2600, 2900, " 진짜", .87],
             [2900, 3500, " 미안해.", .95]]
    speech = dict(wh=words, q=list(words), turns=[[900, 3600, "s"]], duration=5000)
    tracks = dict(voice=[dict(word_ids=[0, 4], review="D")])
    return dict(rows=rows, spans=[dict(id=i, **r) for i, r in enumerate(rows)]), speech, tracks


def approve(prompt, batch):
    assert [item["candidate"] for item in batch] == ["진짜 미안해."]
    return {"decisions": [dict(id=item["id"], action="add", confidence=98) for item in batch]}


def active(a, b):
    return [(1000, 3550)]


def test_local_coverage_does_not_consume_the_next_caption_or_a_repeated_turn():
    spans = [
        dict(a=0,b=2100,t="[여기 서면 안 돼]",role="C",id=0,xy=[400,300]),
        dict(a=0,b=2100,t="이쪽에 서면 안 돼 내가",role="D",id=1),
        dict(a=2100,b=3400,t="내가 할게",role="D",id=2,xy=[400,450]),
        dict(a=3900,b=5200,t="내가 할게",role="D",id=3),
    ]
    rows = [dict(s, ids=[s["id"]],order=s["id"]) for s in spans]
    tracks = dict(track=[dict(t=s["t"], l=s["a"], h=s["b"], source="screen" if s.get("xy") else "voice")
                         for s in spans])
    def vote(prompt, batch):
        assert len(batch) == 1 and batch[0]["id"] == 1
        assert batch[0]["dialogue"] == ["내가 할게"]
        return {"decisions":[dict(id=1,action="covered",confidence=96)]}
    result = audit_playback(dict(spans=spans,rows=rows), tracks, {}, vote)
    assert result["scene_coverage"]["removed"] == [1]
    assert [s["id"] for s in result["spans"]] == [0,2,3]
    assert len(spans) == 4


def test_description_is_not_dialogue_and_bad_review_cannot_delete_anything():
    caption = dict(id=0,a=0,b=1000,t="[웃음]",role="C",audio=False)
    voice = dict(id=1,a=0,b=1000,t="뭐야",role="D",audio=True)
    def bad_vote(*args):
        return {"decisions":[dict(id=0,action="covered",confidence=100)]}
    report = scene_coverage([caption, voice], {}, bad_vote)
    assert report["counts"] == {"review":1}
    assert scene_coverage([dict(caption,t="[뭐야]"), voice], {}, None)["counts"] == {"covered":1}


def test_tail_of_covered_turn_survives_and_caption_never_moves():
    trace, speech, tracks = sample()
    result = complete(trace, speech, tracks, review=approve, activity=active)
    assert flatten(result["rows"]) == [
        (1000, 2600, "[웃음]\n미안해 나라고 했어"),
        (2600, 3500, "[웃음]\n진짜 미안해."),
        (3500, 4000, "[웃음]"),
    ]
    assert len(trace["rows"]) == 2
    again = complete(result, speech, tracks, review=approve, activity=active)
    assert again["rows"] == result["rows"]
    assert not again["dialogue_audit"]["calls"]


def test_visible_caption_and_other_dialogue_cannot_be_overwritten():
    trace, speech, tracks = sample()
    trace["rows"][0]["t"] = "[진짜 미안해!]"
    result = complete(trace, speech, tracks, review=approve, activity=active)
    assert not result["dialogue_audit"]["calls"]
    assert result["rows"] == trace["rows"]
    assert place(trace["rows"], 2300, 3200, "다른 말") is None
    assert place([dict(role="C", a=3000, b=3030, t="[표정]")], 2000, 4000, "다른 말") is None


@pytest.mark.parametrize("bad", [dict(id=42), dict(confidence=80), dict(t="new"), dict(action="replace")])
def test_untrusted_or_missing_decisions_do_not_add(bad):
    trace, speech, tracks = sample()
    def review(prompt, batch):
        response = approve(prompt, batch)
        response["decisions"][0].update(bad)
        return response
    for options in [dict(review=review, activity=active), dict(review=approve, max_calls=0, activity=active),
                    dict(review=approve, activity=lambda a, b: []), dict(activity=active)]:
        assert complete(trace, speech, tracks, **options)["rows"] == trace["rows"]


def test_qwen_only_sentence_is_flagged_not_inserted():
    trace, speech, tracks = sample()
    speech["wh"] = []
    result = complete(trace, speech, tracks, review=approve, activity=active)
    assert result["dialogue_audit"]["counts"] == {"single_source": 1}
    assert result["rows"] == trace["rows"]


def test_overlapping_speaker_blocks_addition():
    trace, speech, tracks = sample()
    speech["turns"].append([2900, 3200, "other"])
    result = complete(trace, speech, tracks, review=approve, activity=active)
    assert result["rows"] == trace["rows"]
    assert result["dialogue_audit"]["counts"]["speaker_conflict"] == 1


def test_prefix_rejoins_only_with_continuous_audio_and_word_clock():
    trace, speech, tracks = sample()
    trace["rows"][1].update(a=2900, b=3500, t="진짜 미안해.")
    speech["q"][3:] = [[2900, 3100, " 진짜", .9], [3100, 3500, " 미안해.", .9]]
    def vote(prompt, batch):
        assert batch[0]["candidate"] == "미안해 나라고 했어"
        return {"decisions": [dict(id=batch[0]["id"], action="add", confidence=99)]}
    result = complete(trace, speech, tracks, review=vote, activity=active)
    assert result["dialogue_audit"]["checks"][0]["interval"] == (1000, 2900)
    result = complete(trace, speech, tracks, review=vote, activity=lambda a,b: [(1000, 2600)])
    assert result["dialogue_audit"]["checks"][0]["interval"] == (1000, 2600)
