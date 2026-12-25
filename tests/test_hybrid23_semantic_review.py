from video_translate.hybrid23 import semantic_review as sm


def example():
    text = "그냥 자막 끄시고 갑니다"
    trace = dict(
        rows=[dict(a=0, b=3000, t=text, order=0, role="D", cue=1, source="asr310", ids=[5])],
        spans=[dict(id=5, t=text)],
        dialogue_audit=dict(engine="asr310", checks=[dict(a=0, b=3000, t=text, id=1)]),
    )
    speech = dict(wh=[[500, 2500, text]], q=[[500, 2500, "그냥 잡아 끄지 갑니다"]])
    return trace, speech


def candidate():
    trace, speech = example()
    items = sm.collect(trace, speech)
    p = items[0]
    p["vote"] = dict(action="ok")
    assert sm.shortlist(items, trace) == items
    p["vision"] = dict(action="repair", evidence="gesture", confidence=93,
                       before="자막 끄시고", after="잡아 끄지")
    p["verdict"] = dict(action="keep")
    p["arbitration"] = dict(evidence="action", confidence=96, word="잡아끄지")
    return trace, p


def test_internal_dispute_requires_frames_even_when_text_passes():
    trace, p = candidate()
    result = sm.apply(trace, [p])
    expected = "그냥 잡아끄시고 갑니다"
    assert result["rows"][0]["t"] == result["spans"][0]["t"] == expected
    check = result["dialogue_audit"]["checks"][0]
    assert check["t"] == expected and check["before_semantics"] == trace["rows"][0]["t"]
    assert result["rows"][0]["b"] == 3000 and p["evidence"] == "motion"


def test_no_action_proof_or_unrelated_guess_keeps_original():
    trace, p = candidate()
    for patch in [dict(confidence=80), dict(word="내려가다"), dict(evidence="none")]:
        q = dict(p, arbitration={**p["arbitration"], **patch})
        assert sm.apply(trace, [q])["rows"] == trace["rows"]


def test_manual_and_multi_source_lines_are_protected():
    trace, p = candidate()
    assert sm.apply(trace, [p], locked={1})["edits"] == []
    trace["rows"][0]["ids"].append(7)
    assert sm.apply(trace, [p])["edits"] == []


def test_when_speech_is_missing_or_replaced_by_screen():
    trace, speech = example()
    assert sm.collect(trace, {"wh": speech["wh"]}) == []
    trace["rows"][0].pop("source")
    assert not sm.shortlist(sm.collect(trace, speech), trace)


def test_screen_text_alone_is_not_dialogue():
    trace, p = candidate()
    p.pop("arbitration")
    p["verdict"] = dict(action="repair", confidence=99, before="자막 끄시고", after="오늘 방송")
    p["vision"].update(after="오늘 방송")
    p["screen"] = ["오늘 방송"]
    assert sm.apply(trace, [p])["edits"] == []
