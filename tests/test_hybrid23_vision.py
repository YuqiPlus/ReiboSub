from types import SimpleNamespace

import pytest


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
    reviewer = vision.VisualReview(tmp_path, 5)
    for i in range(3):
        assert (
            reviewer("case", "single", {"a": 0, "b": 1000, "box": [20, 20, 80, 50]}, i)
            is None
        )
    assert (
        reviewer.calls == len(calls) == 1
        and reviewer.errors == 1
        and reviewer.skipped == 2
    )
    reviewer = vision.VisualReview(tmp_path, 0)
    assert reviewer("case", "single", {}, 0) is None
    assert len(calls) == 1
