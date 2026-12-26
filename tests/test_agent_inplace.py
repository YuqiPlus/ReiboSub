import json
from types import SimpleNamespace

import pytest

from video_translate import web_agent as app
from video_translate.agent import autonomous, inplace
from video_translate.subtitle.inplace import fusion, bound_layout
from video_translate.hybrid23 import semantic_review


def test_route_bypasses_probe_and_planner(monkeypatch):
    session = SimpleNamespace(payload={"extraction_preference": "inplace"})
    seen = []
    monkeypatch.setattr(inplace, "run", lambda s, a: seen.append(s))
    autonomous.run(session, app)
    autonomous.retry(session, app)
    assert seen == [session, session]


def test_new_generation_does_not_touch_normal_history(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "TASK_DIR", tmp_path)
    args = dict(normalized_url="https://www.youtube.com/watch?v=abcdefghijk",
                payload={}, title="test")
    old = app._ensure_agent_task(**args)
    extra = app._ensure_agent_task(**args, isolated_inplace_id="a" * 12)
    assert extra["id"] != old["id"]
    assert app._read_task(old["id"])["run_generation"] == 1
    assert app._find_task_dir(old["video_key"]).name == old["id"]


def test_publish_does_not_replace_existing_files(tmp_path):
    video = tmp_path / "片.mp4"
    ass = tmp_path / "fresh.ass"
    old = tmp_path / "片.zh.固定轨道.ass"
    old.write_text("previous")
    ass.write_text("new")
    published = inplace.publish(video, ass, "1")
    assert inplace.publish(video, ass, "1") == published
    ass.write_text("other")
    with pytest.raises(FileExistsError):
        inplace.publish(video, ass, "1")
    assert old.read_text() == "previous" and published.read_text() == "new"


def test_lower_lane_avoids_dense_band_and_stays_below_center():
    row = {"cues": [1]}
    bound_layout.lower_lane(row, "你好", [{"rect": [0, 850, 1920, 1080]}], lambda s: 80)
    assert 540 < row["rect"][1] < row["rect"][3] < 850
    with pytest.raises(ValueError):
        bound_layout.lower_lane(row, "你好", [{"rect": [0, 500, 1920, 1080]}], lambda s: 80)


def test_unreferenced_same_must_be_rejudged(tmp_path, monkeypatch):
    prompts = []
    class Mock:
        def __init__(self, *args, **kwargs):
            pass
        def semantic(self, prompt, payload):
            prompts.append(prompt)
            return {"rows": [[1, "안녕", "你好", "different" if "retry" in payload else "same", [], "判断"]]}
    monkeypatch.setattr(fusion, "VisualReview", Mock)
    result = fusion.batches(tmp_path, tmp_path, 1, {"overview": {}, "terms": {}},
                            fusion.PROMPT, [{"id": 1, "simultaneous": []}], fusion.valid_vote)
    assert result[1][3] == "different"
    assert "没有同屏字幕" in prompts[-1]


def test_dense_positioned_source_still_validates_times(monkeypatch, tmp_path):
    monkeypatch.setattr(semantic_review, "collect", lambda *a: [{"id": 1}])
    monkeypatch.setattr(semantic_review, "shortlist", lambda *a: [])
    for name in ("scan", "examine", "arbitrate", "reread"):
        monkeypatch.setattr(semantic_review, name, lambda *a: None)
    monkeypatch.setattr(semantic_review, "apply", lambda t,*a,**kw: dict(t, source_semantics={"counts": {}}))
    trace = {"rows": [{"a": 0, "b": 200, "t": "ㅋ"} for _ in range(34)]}
    assert not semantic_review.audit(trace, {}, None, tmp_path, positioned=True)["source_semantics"].get("skipped")
    trace["rows"][0]["b"] = 0
    assert semantic_review.audit(trace, {}, None, tmp_path, positioned=True)["source_semantics"]["skipped"]


def test_agent_retry_resumes_only_current_generation(tmp_path, monkeypatch):
    from video_translate import llm_config

    monkeypatch.setattr(llm_config, "load_llm_task_config",
                        lambda key: SimpleNamespace(api_key=True, base_url=True, model=True))
    source = tmp_path / "original.mp4"
    source.write_bytes(b"test media")
    source.with_suffix(".ko.srt").write_text("not input")
    root = tmp_path / "isolated"
    seen = []
    session = SimpleNamespace(status="running", id="demo")

    def steps(video, folder):
        assert folder == root and video.name == "video.mp4"
        assert video.read_bytes() == source.read_bytes()
        assert not list(folder.glob("*.srt"))
        yield "first", ["python", "-m", "test", "first", "input"], ["raw.jsonl"]
        yield "second", ["python", "-m", "test", "second", "input"], ["result/positioned.zh.ass"]

    def execute(job, command, **kwargs):
        seen.append(command[3])
        if command[3] == "first":
            (root / "raw.jsonl").write_text("fresh")
        elif len(seen) == 2:
            raise RuntimeError("interrupted")
        else:
            folder = root / "result"
            folder.mkdir()
            (folder / "positioned.zh.ass").write_text("Dialogue: 自动翻译")
            (folder / "positions.json").write_text(json.dumps([{"status": "located", "box": [2, 3, 4, 5]}]))

    monkeypatch.setattr(inplace, "commands", steps)
    api = SimpleNamespace(_session_task_is_current=lambda s: True,
                          _agent_update_result=lambda *a: None, _append_log=lambda *a: None,
                          _run_command=execute)
    with pytest.raises(RuntimeError, match="interrupted"):
        inplace.generate(api, session, root, source, "first")
    result = inplace.generate(api, session, root, source, "second")
    assert seen == ["first", "second", "second"]
    assert result["inplace_screen_count"] == 1 and result["inplace_voice_count"] == 0
    assert source.read_bytes() == b"test media"
    assert not (root / "video.mp4").exists()
