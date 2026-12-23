"""Single source of truth for the CLI and OCR Lab. Always allocate fresh outputs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from video_translate.cache import default_cache_dir, project_root


def raw_stages(video, root):
    prefix = root / "raw"
    qwen = Path(
        os.getenv(
            "REIBOSUB_QWEN_PYTHON",
            str(Path(sys.executable).parents[2] / "reibosub-asr3/bin/python"),
        )
    )
    sep = Path(
        os.getenv(
            "REIBOSUB_SEP_PYTHON",
            str(default_cache_dir() / "ocr4-speechbrain/bin/python"),
        )
    )
    for name, path in [("Qwen", qwen), ("SpeechBrain", sep)]:
        if not path.is_file():
            raise FileNotFoundError(f"未配置 {name} 独立环境：{path}")
    model_paths = [
        "asr3/Qwen3-ASR-1.7B/config.json",
        "asr3/Qwen3-ForcedAligner-0.6B/config.json",
        "pyannote-speaker-diarization-community-1/config.yaml",
        "sepformer-whamr16k/masknet.ckpt",
    ]
    for path in model_paths:
        if not (default_cache_dir() / path).is_file():
            raise FileNotFoundError(f"OCR 4.0 缺少模型：{path}")
    python = sys.executable
    jobs = [
        ("画面文字追踪", python, "scan", video, prefix.with_suffix(".jsonl"), 4),
        ("说话人及抢话检测", python, "turns", video, prefix.with_suffix(".turns.json")),
        (
            "Whisper 词级识别",
            python,
            "speech",
            video,
            prefix.with_suffix(".wh.json"),
            "wh",
        ),
        ("Qwen 词级识别", qwen, "speech", video, prefix.with_suffix(".q.json"), "q"),
        (
            "局部分轨",
            sep,
            "overlap",
            video,
            prefix.with_suffix(".turns.json"),
            prefix.with_suffix(".sep.json"),
        ),
    ]
    return [
        (
            label,
            [str(exe), "-u", "-m", "video_translate.ocr4." + module, *map(str, args)],
        )
        for label, exe, module, *args in jobs
    ]


def stages(video, root, review=True):
    jobs = raw_stages(video, root)
    result = str(root / "result")
    flags = ["--review"] if review else []
    cmd = [sys.executable, "-u", "-m"]
    jobs.append(
        (
            "对白与配字分层",
            [*cmd, "video_translate.ocr4.evidence", str(root / "raw"), result, *flags],
        )
    )
    if review:
        jobs.append(("检查漏句", [*cmd, "video_translate.ocr4.recheck", result]))
    jobs.append(("合并与验收", [*cmd, "video_translate.ocr4.export", result, *flags]))
    return jobs


def run_stages(video, root, build, *, version, review, execute):
    if not video.is_file():
        raise FileNotFoundError("找不到视频")
    if root.exists():
        raise FileExistsError("仅接受新目录，不覆盖已有结果")
    commands = build(video, root, review)
    if review:
        from video_translate.llm_config import load_llm_task_config

        cfg = load_llm_task_config("ocr_source_refinement")
        if not (cfg.base_url and cfg.model and cfg.api_key):
            raise ValueError("请先配置 OCR 精修模型，或关闭文本复核")
    env = dict(
        PATH=str(Path(sys.executable).parent) + os.pathsep + os.getenv("PATH", ""),
        HF_HUB_OFFLINE="1",
        OMP_NUM_THREADS="2",
        OPENBLAS_NUM_THREADS="1",
    )
    if not shutil.which("ffmpeg", path=env["PATH"]):
        raise FileNotFoundError("需要 FFmpeg")
    root.mkdir(parents=True)
    with (root / "run.json").open("x", encoding="utf8") as f:
        json.dump(
            dict(input_video=str(video), review=review, sample_fps=4, version=version),
            f,
            ensure_ascii=False,
        )
    for i, (label, command) in enumerate(commands, 1):
        stage = f"{i}/{len(commands)} {label}"
        if execute is None:
            print(stage, flush=True)
            subprocess.run(command, cwd=project_root(), env={**os.environ, **env}, check=True)
        else:
            execute(stage, command, env)


def run(video: Path, root: Path, *, review=True, execute=None):
    video, root = video.resolve(), root.resolve()
    run_stages(video, root, stages, version="ocr4-experiment", review=review, execute=execute)
    folder = root / "result"
    if review:
        folder = folder / "checked"
    seal = json.loads((folder / "sealed.json").read_bytes())
    return dict(
        kind="ocr4_lab",
        input_video=str(video),
        output_dir=str(folder),
        play_srt=str(folder / "play.ko.srt"),
        source_srt=str(folder / "combined.ko.srt"),
        dialogue_srt=str(folder / "dialogue.ko.srt"),
        caption_srt=str(folder / "caption.ko.srt"),
        cue_count=seal["counts"]["combined"],
        review_coverage=f"{seal['reviewed']}/{seal['lines']}" if review else "未启用",
    )


def launch(payload, app):
    return launch_worker(payload, app, "OCR 4.0", "ocr4", run, review=payload.get("llm_cleanup") is True)


def launch_worker(payload, app, label, directory, worker, *, review):
    video = app._resolve_project_path(app._required_str(payload, "input_video"))
    app._ensure_under_root(video)
    app._ensure_web_readable(video)
    if not video.is_file() or video.suffix.lower() not in {
        ".mp4",
        ".mov",
        ".webm",
        ".mkv",
        ".avi",
        ".m4v",
        ".ts",
        ".flv",
    }:
        raise ValueError("请选择本地视频文件")
    if payload.get("source_language", "korean") not in ("korean", "ko"):
        raise ValueError(f"{label} 仅支持韩语")

    def target(job_id):
        def execute(stage, args, env):
            app._append_log(job_id, label + " · " + stage)
            if args[3] == "video_translate.ocr4.export" and payload.get("scene_coverage") is True:
                args = [*args, "--scene-coverage"]
            if args[3].split(".")[-1] in {"speech", "turns", "overlap"}:
                env = {**env, "REIBOSUB_LOCAL_ASR_JOB": "1"}
            app._run_command(job_id, args, env_overrides=env)

        result = worker(video, app.JOB_DIR / job_id / directory, review=review, execute=execute)
        result["input_video"] = payload["input_video"]
        return result

    return app.start_job(f"{label} · {video.stem[:65]}", target)
