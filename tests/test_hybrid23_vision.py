from types import SimpleNamespace
from fractions import Fraction

import pytest


def test_rounded_ocr_time_does_not_advance_to_the_next_shot(monkeypatch):
    pytest.importorskip("av")
    pytest.importorskip("cv2")
    from video_translate.hybrid23 import vision
    class Container:
        streams = SimpleNamespace(video=[SimpleNamespace(start_time=0, time_base=Fraction(1, 10000))])
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def seek(self, *args, **kwargs):
            pass
        def decode(self, stream):
            yield SimpleNamespace(pts=9998, to_ndarray=lambda **kwargs: "text")
            yield SimpleNamespace(pts=10415, to_ndarray=lambda **kwargs: "new shot")
    monkeypatch.setattr(vision.av, "open", lambda path: Container())
    assert vision.read_frame(None, 1000, nearest=True) == "text"


def test_wide_and_detail_stay_on_ocr_frame_at_cut(monkeypatch):
    pytest.importorskip("av")
    pytest.importorskip("cv2")
    from video_translate.hybrid23 import vision
    seen = []
    def frame(video, ms, *, nearest):
        assert nearest
        seen.append(ms)
        return vision.np.zeros((540, 960, 3), dtype="uint8")
    monkeypatch.setattr(vision, "read_frame", frame)
    for j in range(3):
        vision.flash(None, dict(a=900,b=1150,when=1000,box=[450,200,500,240]), j)
    assert seen[1::3] == [1000, 1000, 1000]


def test_request_cap_and_error_keep_evidence(monkeypatch, tmp_path):
    pytest.importorskip("av")
    pytest.importorskip("cv2")
    from video_translate.hybrid23 import vision

    config = SimpleNamespace(
        model="fixture", base_url="https://example.invalid/v1", api_key="unused"
    )
    monkeypatch.setattr(vision, "load_llm_task_config", lambda name: config)

    def frame(*args):
        return vision.np.zeros((540, 960, 3), dtype="uint8")

    monkeypatch.setattr(vision, "read_frame", frame)
    calls = []

    def respond(url, **kw):
        assert not kw["allow_redirects"]
        calls.append(url)
        return SimpleNamespace(status_code=429)

    monkeypatch.setattr(vision.requests, "post", respond)
    monkeypatch.setattr(vision.time, "sleep", lambda delay: None)
    reviewer = vision.VisualReview(tmp_path, 5)
    for i in range(3):
        assert (
            reviewer("case", "single", {"a": 0, "b": 1000, "box": [20, 20, 80, 50]}, i)
            is None
        )
    assert (
        reviewer.calls == len(calls) == 5
        and reviewer.errors == 5
        and reviewer.skipped == 1
    )
    reviewer = vision.VisualReview(tmp_path, 0)
    assert reviewer("case", "single", {}, 0) is None
    assert len(calls) == 5

    success = SimpleNamespace(status_code=200, json=lambda: {"choices": [
        {"message": {"content": '{"suspects":[]}'}}]})
    sequence = iter([SimpleNamespace(status_code=429), success])
    monkeypatch.setattr(vision.requests, "post", lambda *a, **kw: next(sequence))
    reviewer = vision.VisualReview(tmp_path, None, checkpoint=tmp_path / "cache")
    reviewer.allocate("semantic", 1)
    assert reviewer.semantic("review", []) == {"suspects": []}
    assert reviewer.calls == 2 and reviewer.errors == 1 and not reviewer.unavailable
    replay = vision.VisualReview(tmp_path, 1, checkpoint=tmp_path / "cache")
    assert replay.semantic("review", []) == {"suspects": []}
    assert replay.calls == 0 and replay.reused == 1
