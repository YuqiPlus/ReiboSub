from types import SimpleNamespace

from video_translate.agent import sentence_qc as qc
from video_translate.hybrid23.screen_tail import restore_dropouts
from video_translate.models import SubtitleCue as Cue


def test_boundary_requires_both_clocks_and_no_real_repetition():
    cues = [Cue(1, 0, 2, "后来就分开了 那时"), Cue(2, 3, 5, "那时我还在读书")]
    trace = dict(dialogue_audit=dict(checks=[
        dict(a=0, b=2000, t="헤어졌어요. 그때"),
        dict(a=3000, b=5000, t="그때 학생이었어요")]))
    speech = dict(wh=[[3110, 3220, "그때"]], q=[[3020, 3180, "그때"]])
    edits = qc.boundary_edits(cues, trace, speech)
    assert qc.apply(cues, trace, speech, [], edits)[0].text == "后来就分开了"
    assert qc.apply(cues, trace, speech, [], edits, {1}) == cues
    speech["wh"].insert(0, [1500, 1850, "그때"])
    assert not qc.boundary_edits(cues, trace, speech)
    assert qc.apply(cues, trace, speech, [], edits) == cues


def test_combination_preserves_independent_notes_and_interjections(tmp_path, monkeypatch):
    cues = [Cue(1, 0, 1, "[鼓掌]\n今天来了"), Cue(2, 1, 2, "[鼓掌]\n今天来了\n我们今天来了")]
    trace = dict(rows=[dict(a=0, b=2000, t="우리 오늘 왔어요", role="D")],
                 dialogue_audit=dict(engine="asr310", checks=[
                     dict(a=0, b=2000, t="우리 오늘 왔어요", status="covered")]))
    def inspect(items, root, *, prefix, **kwargs):
        for item in items:
            item["vote"] = (dict(edits=[dict(kind="merge", ids=[2, 3], text="我们今天来了",
                                             confidence=97)]) if prefix == "flow-pass" else
                            dict(approve=True, confidence=98))
    monkeypatch.setattr("video_translate.agent.sentence_overlap.inspect", inspect)
    def run(speech, locked=()):
        return qc.review(cues, trace, speech, [], locked, tmp_path)[0]
    output = run({})
    assert [c.text for c in output] == ["[鼓掌]\n我们今天来了"] * 2
    assert qc.stitch_points(cues, output, ()) == [1000]
    assert run({}, {2}) == cues
    assert run(dict(turns=[[0, 1600, "a"], [1400, 2000, "b"]])) == cues
    cues[1].text += "\n是的"
    assert run({}) == cues
    monkeypatch.setattr("video_translate.agent.sentence_overlap.inspect", lambda *a, **kw: None)
    unchanged, audit = qc.review(cues, trace, {}, [], (), tmp_path)
    assert unchanged == cues and audit["missing"] == [1]


def test_screen_dropout_requires_full_line_on_both_sides():
    full = "우리는 오늘 왔어요"
    spans = [dict(id=i, t=t, a=a, b=b, xy=[x, 200], role="D")
             for i, (t, a, b, x) in enumerate([
                 (full, 0, 1000, 150), ("우리는", 1000, 1500, 55),
                 ("왔어요", 1000, 1250, 250), ("오늘 왔어요", 1250, 1500, 208)])]
    tracks = [dict(t=s["t"], x=s["xy"][0], y=200, source="screen") for s in spans]
    box = [([0, 180, 300, 220], full, .96)]
    ev = SimpleNamespace(samples=[(850, box), (1100, []), (1400, box)],
                         times=[850, 1100, 1400], tracks=dict(track=tracks))
    assert restore_dropouts(spans, ev)[0] == [dict(spans[0], b=1500)]
    ev.samples[-1] = (1400, [])
    assert restore_dropouts(spans, ev) == (spans, [])


def test_note_growth_requires_overlapping_screen_evidence_and_no_lock():
    cues = [Cue(1, 0, .25, "[一脸惊讶]\n你好"), Cue(2, .25, 2, "[一脸惊讶：真的吗]\n你好")]
    trace = dict(rows=[dict(a=0, b=2000), dict(a=250, b=2000)])
    output, log = qc.stabilize(cues, trace, ())
    assert log and output[0].text == output[1].text == cues[1].text
    assert qc.stabilize(cues, trace, {2}) == (cues, [])
    trace["rows"][0]["b"] = 250
    assert qc.stabilize(cues, trace, ()) == (cues, [])


def test_reversed_halves_need_one_visible_speaker_and_unbroken_audio():
    a, b = "今天下雨", "所以不出门"
    cues = [Cue(1, 0, .25, a), Cue(2, .5, 1, b), Cue(3, 1, 2, b+a), Cue(4, 2, 2.25, a+b)]
    scene = dict(states=[[1000, 2000]], rows=[[1, "screen", "비가 와서", a],
                                               [2, "screen", "안 나가", b]],
                 vote=dict(shared_view=True, lines=[
                     dict(role="say", side="L", confidence=97, join=1) for _ in range(2)]))
    trace = dict(rows=[dict(a=0, b=2000, role="D")],
                 dialogue_audit=dict(checks=[dict(a=0, b=2250, t="비가 와서 안 나가", status="covered")]))
    edits = [dict(ids=[1, 2, 3, 4], kind="merge", text=a+b, review=dict(approve=True, confidence=96))]
    speech = dict(turns=[[0, 2000, "A"], [1500, 2250, "B"]])
    output = qc.apply(cues, trace, speech, [scene], edits)
    assert all(c.text == a+b for c in output)
    assert 500 in qc.stitch_points(cues, output, (), edits)
    assert 500 not in qc.stitch_points(cues, output, ())
    scene["vote"]["lines"][1]["side"] = "R"
    assert qc.apply(cues, trace, speech, [scene], edits) == cues
    scene["vote"]["lines"][1]["side"] = "L"
    trace["dialogue_audit"]["checks"][0]["t"] += " 그치"
    assert qc.apply(cues, trace, speech, [scene], edits) == cues
