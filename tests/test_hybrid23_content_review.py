import pytest

from video_translate.hybrid23 import content_review as cr
from video_translate.hybrid23.evidence import Evidence


class Reader:
    video = None
    calls = 0
    limit = 10
    words = ("어머나", "어머나")

    def allocate(self, *args):
        pass

    def __call__(self, name, kind, batch, index):
        self.calls += 1
        if kind == "content":
            return {"lines": [dict(id=z["id"], text=self.words[index],
                                   confidence=98, role="editorial") for z in batch]}
        return {"lines": [dict(id=z["id"], choice=z["choices"].index(self.words[0]),
                               confidence=98) for z in batch]}


def test_mixed_script_word_needs_two_views_and_an_ocr_witness():
    p = dict(before="[onky 오늘]", views=[[100,None],[450,None]], variants=[["only오늘",1]],
             reads=[dict(text=s,role="editorial",confidence=98) for s in ["only 오늘","only 오눌"]])
    assert cr.latin_consensus(p) == "[only 오늘]"
    assert not cr.latin_consensus(dict(p, variants=[]))
    assert not cr.latin_consensus(dict(p, views=[[100,None],[100,None]]))
    p["reads"][0]["text"] = "once 오늘"
    assert not cr.latin_consensus(p)


def inputs():
    ev = Evidence([[t, [[[100,100,190,155], "7", .56]]] for t in (100,300,1600,1800)])
    spans = [dict(id=i, a=t, b=t+500, role="C", t="[7]", xy=[145,127])
             for i,t in enumerate([0,1500])]
    spans.append(dict(id=2, a=500, b=1400, role="D", t="여기", xy=[145,127]))
    rows = [dict(ids=[s["id"]], order=s["id"], **s) for s in spans]
    return dict(rows=rows, spans=spans, edits=[]), ev


@pytest.mark.parametrize("bridge", [True, False])
def test_reread_preserves_dialogue_and_requires_visible_gap(monkeypatch, bridge):
    trace, ev = inputs()
    monkeypatch.setattr(cr, "continuous_window", lambda *_: (0,2000) if bridge else None)
    result = cr.review_content(trace, ev, Reader())
    assert result["rows"][-1] == trace["rows"][-1]
    assert len(result["rows"]) == (2 if bridge else 3)
    assert result["rows"][0]["b"] == (2000 if bridge else 500)
    assert result["rows"][0]["t"] == "[어머나]"
    assert trace["rows"][0]["t"] == "[7]"


@pytest.mark.parametrize("words", [("어머", "어머나"), ("[삭제]", "[삭제]"),
                                  ("17", "17"), ("어머\n새말", "어머\n새말")])
def test_disagreement_or_malformed_text_cannot_replace_captions(words):
    trace, ev = inputs()
    reviewer = Reader()
    reviewer.words = words
    assert cr.review_content(trace, ev, reviewer)["rows"] == trace["rows"]


def test_budget_is_shared_and_real_numbers_survive():
    trace, ev = inputs()
    reviewer = Reader()
    reviewer.limit = 2
    assert cr.review_content(trace, ev, reviewer)["rows"] == trace["rows"]
    assert reviewer.calls == 2
    for _, boxes in ev.samples:
        boxes[0][-1] = .99
    assert cr.review_content(trace, ev, Reader())["rows"] == trace["rows"]


@pytest.mark.parametrize("blank", [False, True])
def test_real_pixel_gap_blocks_even_identical_reads(monkeypatch, blank):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from video_translate.hybrid23 import continuity
    tile = np.random.default_rng(7).integers(0, 255, (55, 90), dtype=np.uint8)

    def frames(*_):
        for t in range(0, 2401, 40):
            image = np.zeros((540, 960), dtype=np.uint8)
            if t < 2040 and not (blank and t == 1000):
                image[100:155, 100:190] = tile
            yield t, image

    monkeypatch.setattr(continuity, "timed_frames", frames)
    result = cr.review_content(*inputs(), Reader())
    assert len(result["rows"]) == (3 if blank else 2)
    assert result["rows"][0]["b"] == (500 if blank else 2040)
