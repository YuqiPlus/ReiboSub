from copy import deepcopy
from types import SimpleNamespace

import pytest

from video_translate.hybrid23 import continuity as c
from video_translate.hybrid23.evidence import Evidence
from video_translate.hybrid23.layout import flatten


def scene(monkeypatch, *, missing=None, fragment="앞쪽"):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    full = "앞쪽 뒤쪽"
    cues = [(0, 500, "C", full), (500, 1100, "D", "대화"),
            (650, 1000, "C", fragment), (1000, 1500, "C", full),
            (1500, 1800, "C", fragment)]
    spans = [dict(id=i, role=k, t=f"[{s}]" if k == "C" else s,
                  a=a, b=b, xy=[160, 120]) for i, (a, b, k, s) in enumerate(cues)]
    rows = [dict(ids=[s["id"]], order=s["id"], a=s["a"], b=s["b"], role=s["role"], t=s["t"])
            for s in spans]
    ev = Evidence([(t, [([100, 100, 220, 140], full, .95)]) for t in [300, 1200]])
    rng = np.random.default_rng(23)
    tile = rng.integers(30, 240, (40, 120), dtype=np.uint8)

    def frames(video, lo, hi):
        for t in range(lo, hi+1, 50):
            im = np.zeros((540, 960), dtype=np.uint8)
            x = 100 + (t//50 % 3)*10
            im[100:140, x:x+120] = tile
            if t == missing:
                im[100:140, x+60:x+120] = 0
            yield t, im
    monkeypatch.setattr(c, "timed_frames", frames)
    return dict(rows=rows, spans=spans, edits=[]), ev


@pytest.mark.parametrize("fragment", ["앞쪽", "뒤쪽"])
def test_shaking_caption_survives_ocr_gaps_and_dialogue(monkeypatch, fragment):
    trace, ev = scene(monkeypatch, fragment=fragment)
    original = deepcopy(trace)
    result = c.repair_fragments(trace, ev, None)
    assert flatten(result["rows"]) == [(0, 500, "[앞쪽 뒤쪽]"), (500, 1100, "[앞쪽 뒤쪽]\n대화"),
                                       (1100, 1800, "[앞쪽 뒤쪽]")]
    assert result["spans"] == [dict(trace["spans"][0], b=1800), trace["spans"][1]]
    assert trace == original
    assert result == c.repair_fragments(result, ev, None)


@pytest.mark.parametrize("missing", [550, 850])
def test_real_gap_or_missing_half_cannot_be_overruled(monkeypatch, missing):
    trace, ev = scene(monkeypatch, missing=missing)
    assert c.repair_fragments(trace, ev, None, reviewer=object()) == trace


def test_exit_at_end_does_not_prevent_middle_repair(monkeypatch):
    trace, ev = scene(monkeypatch, missing=1650)
    result = c.repair_fragments(trace, ev, None)
    assert result["rows"][0]["b"] == 1500
    assert result["rows"][-1] == trace["rows"][-1]


def test_changed_text_unrelated_box_and_missing_anchor_stay_separate(monkeypatch):
    trace, ev = scene(monkeypatch, fragment="다른")
    assert c.repair_fragments(trace, ev, None) == trace
    trace, ev = scene(monkeypatch)
    assert c.repair_fragments(trace, Evidence(ev.samples[:1]), None) == trace
    trace["spans"][2]["xy"] = [460, 160]
    assert c.repair_fragments(trace, ev, None) == trace


def test_weak_strokes_require_explicit_three_frame_confirmation(monkeypatch):
    from video_translate.hybrid23.content_review import review_content

    trace, ev = scene(monkeypatch)
    monkeypatch.setattr(c, "_measure", lambda *args: [(650, 1.2), (850, .9), (1600, 1.1)])

    class Reviewer(SimpleNamespace):
        def __call__(self, name, kind, item, index):
            assert kind == "continuity" and item["times"] == [300, 850, 1200]
            self.calls += 1
            return {"choice": self.choice, "confidence": 99}

    reviewer = Reviewer(calls=0, limit=1, choice="changed", video="test")
    assert c.repair_fragments(trace, ev, None, reviewer) == trace
    reviewer.choice = "same"
    assert c.repair_fragments(trace, ev, None, reviewer) == trace  # request cap
    reviewer.calls = 0
    monkeypatch.setattr("video_translate.hybrid23.content_review.candidates", lambda *a, **kw: [])
    result = review_content(trace, ev, reviewer)
    assert len(result["rows"]) == 2 and result["content_audit"]["calls"] == 1
