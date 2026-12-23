import json
from pathlib import Path

import pytest

from video_translate import web_agent as web
from video_translate.agent import autonomous, segment_replay
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt


@pytest.fixture
def registered(monkeypatch, tmp_path):
    outputs = tmp_path / "outputs"
    evidence = outputs / "evidence"
    evidence.mkdir(parents=True)
    job_dir = outputs / "jobs"
    task_dir = outputs / "tasks"
    downloads = tmp_path / "media"
    project = downloads / "video"
    project.mkdir(parents=True)
    video = project / "video.mp4"
    video.write_bytes(b"original video")
    old_files = [video]
    for name in ("video.zh.srt", "video.zh.bcc", "project.yaml"):
        old_files.append(project / name)
        old_files[-1].write_text("old delivery")

    workers = []
    monkeypatch.setattr(web, "ROOT", tmp_path)
    monkeypatch.setattr(web, "JOB_DIR", job_dir)
    monkeypatch.setattr(web, "TASK_DIR", task_dir)
    monkeypatch.setattr(web, "DOWNLOAD_DIR", downloads)
    monkeypatch.setattr(web, "_AGENT_SESSIONS", {})
    monkeypatch.setattr(web, "_run_agent_async", lambda session_id, runner: workers.append(runner))
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    parent = web._ensure_agent_task(normalized_url=url, title="Original", payload={
        "url": url, "agent_mode": "autonomous", "source_language": "korean", "target_language": "zh",
    })
    web._update_task_stage(parent["id"], "probe", "done", input_video=str(video))
    web._update_task_stage(parent["id"], "translate", "done", current_stage="done", completion_status="completed_manually")
    parent = web.get_agent_task(parent["id"])
    old_files.append(Path(parent["task_dir"]) / "task.yaml")

    bindings = {}
    def bind(key, path):
        bindings[key] = {"path": str(path), "sha256": segment_replay.sha256(path)}
    ocr = evidence / "ocr.srt"
    write_srt([SubtitleCue(1, 0, 2, "화면 제목"), SubtitleCue(2, 3, 4, "불필요한 노이즈")], ocr)
    bind("ocr", ocr)
    for key, data in {
        "vision": {"frames": [{"time": 5, "kind": "album_card", "visible_text": "앨범"}]},
        "audio_events": {"frames": [{"start": 0, "scores": {"music": 0.9}}]},
        "asr": {"clips": [{"segments": [{"start": 7, "end": 9, "text": "안녕하세요"}]}]},
    }.items():
        path = evidence / f"{key}.json"
        path.write_text(json.dumps(data))
        bind(key, path)

    plan = {"version": 1, "original_task_id": parent["id"], "source_generation": parent["run_generation"],
            "url": url, "duration": 10, "video": {"path": str(video), "sha256": segment_replay.sha256(video)},
            "evidence": bindings,
            "select": [{"ref": "ocr", "index": 0, "layer": "screen"},
                       {"ref": "vision", "index": 0, "layer": "screen", "start": 4.5, "end": 6},
                       {"ref": "asr", "clip": 0, "index": 0, "layer": "speech"}],
            "uncertain_spans": [{"start": 2, "end": 4, "reason": "音乐"}]}
    path = segment_replay.registry_path(job_dir, parent["id"])
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(plan))
    return parent, plan, path, workers, {p: p.read_bytes() for p in old_files}


def test_segmented_run_rebuilds_evidence_and_pauses_before_translation(registered, monkeypatch):
    parent, _, _, workers, original = registered
    assert web.get_agent_task(parent["id"])["segment_rerun_available"]
    session = web.start_segmented_agent_task(parent["id"])
    task_id = session.result["task_id"]
    assert task_id.startswith("segmentexp_") and task_id != parent["id"]
    assert web._find_task_dir(parent["video_key"]) == Path(parent["task_dir"])
    assert web.start_segmented_agent_task(parent["id"]) is session and len(workers) == 1
    assert web.get_agent_task(task_id)["can_restart"] is False
    with pytest.raises(ValueError, match="分段重跑"):
        web.restart_agent_task(task_id)
    with pytest.raises(ValueError, match="分段实验"):
        web.answer_agent_session(session.id, {"action": "autonomous_fallback"})
    cues = read_srt(Path(session.result["source_srt"]))
    assert [(c.start, c.end, c.text) for c in cues] == [
        (0, 2, "[화면 제목]"), (4.5, 6, "[앨범]"), (7, 9, "안녕하세요"),
    ]
    report = json.loads(Path(session.result["segment_report"]).read_text())
    assert report["screen_cue_ids"] == [1, 2] and report["speech_count"] == 1

    def no_planner(*args, **kwargs):
        pytest.fail("the replay must reach glossary without planner decisions or network tools")

    def fake_glossary(job_payload):
        path = Path(job_payload["out"])
        path.write_text("version: 1\n")
        return {"glossary_path": str(path)}

    from scripts import asr_review_agent
    monkeypatch.setattr(asr_review_agent, "llm_json", no_planner)
    monkeypatch.setattr(web, "generate_glossary_job", fake_glossary)
    monkeypatch.setattr(web, "_wait_for_job", lambda result, **_: result)
    monkeypatch.setattr(web, "_agent_prepare_glossary_candidates", lambda *_: None)
    workers[0](session)
    assert (session.status, session.phase) == ("waiting", "review_glossary")
    assert Path(session.question["glossary_path"]).is_file()
    state = autonomous.Runtime(web, session).state
    assert [event["tool"] for event in state["events"]] == ["replay_segment_evidence", "inspect", "glossary"]
    assert not state["inspection"]["issues"]
    assert not autonomous.glossary_approved(state)
    assert "translated_srt" not in session.result
    assert web.continue_agent_task(task_id) is session and len(workers) == 1
    assert all(p.read_bytes() == content for p, content in original.items())


@pytest.mark.parametrize("failure", ["tampered", "overlap", "arbitrary_text"])
def test_invalid_evidence_fails_before_creating_task(registered, failure):
    parent, plan, path, workers, original = registered
    if failure == "tampered":
        Path(plan["evidence"]["asr"]["path"]).write_text("{}")
    elif failure == "overlap":
        plan["select"][1]["start"] = 1
    else:
        plan["select"][0]["quote"] = "do not invent"
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="已变化|含重叠|引用已有原文"):
        web.start_segmented_agent_task(parent["id"])
    assert not workers and not list(web.TASK_DIR.glob("segmentexp_*"))
    assert all(p.read_bytes() == content for p, content in original.items())


def test_segmented_delivery_exports_only_inside_experiment(registered, monkeypatch):
    parent, _, _, _, original = registered
    session = web.start_segmented_agent_task(parent["id"])
    from video_translate import app_settings
    monkeypatch.setattr(app_settings, "get_delivery_settings", lambda *_: {"youtube_bcc": True})
    translated = Path(session.result["source_srt"]).with_name("zh.segment.srt")
    write_srt([SubtitleCue(1, 0, 2, "[画面标题]")], translated)
    web._agent_done(session.id, {"translated_srt": str(translated)})
    assert session.status == "done"
    bcc = Path(session.result["translated_bcc"])
    assert bcc.is_relative_to(session.result["task_dir"])
    assert json.loads(bcc.read_text())["body"][0]["content"] == "[画面标题]"
    assert "translated_sidecar" not in session.result and "bcc_sidecar" not in session.result
    from video_translate.project_subtitles import task_subtitle_links
    task = web.get_agent_task(session.result["task_id"])
    _, links = task_subtitle_links(task, task_dir=Path(task["task_dir"]), media_root=web.DOWNLOAD_DIR,
                                  validate_path=web._ensure_under_root)
    assert translated.is_relative_to(session.result["task_dir"])
    assert not session.result.get("playback_ass") and not session.result.get("playback_srt")
    assert {link["path"] for link in links} == {str(translated), str(bcc)}
    assert all(link["experimental"] and "分段实验" in link["version_label"] for link in links)
    assert all(p.read_bytes() == content for p, content in original.items())
