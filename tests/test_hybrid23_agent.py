"""The Agent must publish the final playback file, not the upstream draft."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from video_translate.agent import link_routing
from video_translate.hybrid23 import runner
from video_translate.hybrid23.__main__ import main
from video_translate.subtitle.srt import read_srt


def test_mixed_program_expands_even_if_initial_dialogue_matches(monkeypatch):
    samples = []

    def listen(runtime, frames):
        samples.append(len(frames))
        return ["안녕하세요" if len(samples) == 1 else "오늘은 놀러가자"] * len(frames)

    monkeypatch.setattr(link_routing, "compare_frames", listen)
    frames = [{"time": t, "protected_texts": ["안녕하세요"]} for t in (0, 50, 100, 150)]
    state = {
        "probe": {"duration": 200},
        "trial": {"frames": frames},
        "screen_role_review": {"screen_text_role": "mixed"},
        "vision": {"subtitle_regions": [[0, 0.6, 1, 1]]},
    }
    app = SimpleNamespace(
        ocr_preview_frame=lambda payload: {
            "time_seconds": payload["time_seconds"],
            "width": 100,
            "height": 100,
            "ocr_analysis": {"accepted": [{"text": "신나는 하루", "bbox": [0, 70, 90, 80]}]},
        }
    )
    result = link_routing.check_dialogue(SimpleNamespace(state=state, app=app, ocr_params=dict))
    assert samples == [4, 8] and len(frames) == 4
    assert result["route"] == "hybrid23" and result["matched"] == 4 and result["voiced"] == 12


@pytest.mark.parametrize("mode", ["legacy", "screen", "paired"])
def test_queued_hybrid_worker_and_fresh_outputs(tmp_path, monkeypatch, mode):
    video = tmp_path / "input.mp4"
    video.touch()
    worker = tmp_path / "job" / "hybrid23"
    calls = []
    commands = ["scan", "turns", "speech", "speech", "overlap"]
    monkeypatch.setattr(
        runner,
        "raw_stages",
        lambda *args: [(m, ["python", "-u", "-m", "video_translate.ocr4." + m]) for m in commands],
    )
    monkeypatch.setattr("video_translate.ocr4.runner.shutil.which", lambda *a, **kw: "ffmpeg")
    monkeypatch.setattr(
        "video_translate.llm_config.load_llm_task_config",
        lambda _: SimpleNamespace(api_key=True, model=True, base_url=True),
    )

    def execute(job_id, args, env_overrides):
        assert job_id == "job"
        module = args[3].split(".")[-1]
        calls.append(module)
        assert bool(env_overrides.get("REIBOSUB_LOCAL_ASR_JOB")) == (module in {"speech", "turns", "overlap", "asr310"})
        if module == "scan":
            assert "--mask-logos" in args
            (worker / "raw.overlays.json").write_text("[]")
            samples = [
                [t, [[[0, 0, 80, 30], "광고", 1], [[350, 400, 600, 450], "안녕하세요", 1]]]
                for t in [0, 250, 500, 750]
            ]
            (worker / "raw.jsonl").write_text("".join(json.dumps(s) + "\n" for s in samples))
        if module == "hybrid1":
            assert "--review" in args and Path(args[args.index("--raw") + 1]) == worker / "raw"
            assert ("--screen-only" in args) == (mode != "legacy")
            draft = Path(args[args.index("--out") + 1]) / "result"
            draft.mkdir(parents=True)
            (draft.parent / "evidence").mkdir()
            (draft.parent / "evidence/speech.json").write_text(json.dumps(
                {"wh": [], "q": [], "turns": [], "duration": 1000}))
            (draft / "tracks.json").write_text("{}")
            (draft / "play.ko.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n안녕하세요\n\n")
        if module == "hybrid23":
            assert ("--screen-only" in args) == (mode != "legacy")
            assert ("--scene-coverage" in args) == (mode == "legacy")
            assert Path(args[args.index("--overlays") + 1]) == worker / "raw.overlays.json"
            assert Path(args[args.index("--speech") + 1]) == worker / "draft/evidence/speech.json"
            assert "--review" in args and "--review-roles" in args
            assert "--max-calls" not in args
            audit = json.loads(Path(args[args.index("--audit") + 1]).read_bytes())
            assert [v["text"] for v in audit.values()] == ["광고"]
            main([arg for arg in args[4:] if arg != "--review"])  # real CLI, no network
        if module == "asr310":
            dest = Path(args[args.index("--output-dir")+1])
            dest.mkdir()
            (dest/"source.asr310.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n안녕하세요\n\n")
        if module == "pair":
            from video_translate.hybrid23.pair import main as merge
            merge(args[4:])

    app = SimpleNamespace(
        JOB_DIR=tmp_path,
        _required_str=lambda p, k: p[k],
        _resolve_project_path=Path,
        _ensure_under_root=lambda p: p.relative_to(tmp_path),
        _ensure_web_readable=lambda p: None,
        _append_log=lambda *a: None,
        _run_command=execute,
        start_job=lambda label, target: target("job"),
    )
    payload = {
        "input_video": str(video),
        "use_asr310": mode != "legacy",
        "screen_only": mode == "screen",
        "screen_role_review": {
            "reviewed_frame_times": [0.25],
            "rejected_proposals": [
                {"kind": "object_text", "bbox": [0, 0, 0.1, 0.1], "frame_ids": [0], "reason_zh": "墙面海报"}
            ],
        },
    }
    result = runner.launch(payload, app)
    assert calls == [*commands, "hybrid1", "hybrid23"] + (["asr310", "pair"] if mode == "paired" else [])
    if mode == "paired":
        assert result["dialogue_coverage"] == {"covered": 1}
        assert Path(result["asr310_srt"]).is_file() and Path(result["screen_trace"]).is_file()
    assert Path(result["source_srt"]) == worker / "result/play.ko.srt"
    assert read_srt(Path(result["play_srt"]))[0].text == "안녕하세요"
    assert Path(result["trace"]).is_file()
    with pytest.raises(FileExistsError):
        runner.launch(payload, app)
    with pytest.raises(ValueError, match="韩语"):
        runner.launch(dict(payload, source_language="ja"), app)
