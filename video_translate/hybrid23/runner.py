"""Produce a Hybrid 2.3 source in a new Agent job, using only this video's evidence."""

from __future__ import annotations

import hashlib
import json
import sys
from functools import partial

from video_translate.ocr4.runner import launch_worker, raw_stages, run_stages

from . import VERSION


def stages(video, root, review, *, screen_only=False, use_asr310=False):
    paired = use_asr310 and not screen_only
    jobs = raw_stages(video, root)
    for _, args in jobs:
        if args[3] == "video_translate.ocr4.scan":
            args.append("--mask-logos")
    draft = root / "draft"
    cmd = [sys.executable, "-u", "-m"]
    flags = ["--review"] if review else []
    if screen_only or paired:
        flags.append("--screen-only")
    jobs.append(
        (
            "独立提取画面对白与配字" if paired else "画面与口语独立追踪、融合去重",
            [
                *cmd,
                "video_translate.hybrid1",
                "--raw",
                str(root / "raw"),
                "--out",
                str(draft),
                *(["--allow-empty-screen"] if paired else []),
                *flags,
            ],
        )
    )
    jobs.append(
        (
            "独立校准画面轴、视觉去噪和花字复核" if paired else "交叉校准语音时间、稳定组轴、排版及视觉去噪",
            [
                *cmd,
                "video_translate.hybrid23",
                "--srt",
                str(draft / "result/play.ko.srt"),
                "--tracks",
                str(draft / "result/tracks.json"),
                "--speech",
                str(draft / "evidence/speech.json"),
                "--raw",
                str(root / "raw.jsonl"),
                "--video",
                str(video),
                "--out",
                str(root / ("screen" if paired else "result")),
                *(["--review-roles"] if review else []),
                *([] if screen_only or paired else ["--scene-coverage"]),
                *flags,
            ],
        )
    )
    if paired:
        jobs.append(("ASR 3.10 · 独立识别整片对白", [
            *cmd, "video_translate.asr310", str(video), "--output-dir", str(root / "asr310"),
        ]))
        jobs.append(("按场景核对画面和语音，整句纠错与去重", [
            *cmd, "video_translate.hybrid23.pair", "--screen", str(root / "screen"),
            "--asr", str(root / "asr310/source.asr310.srt"), "--out", str(root / "result"),
            "--raw", str(root / "raw.jsonl"), "--speech", str(draft / "evidence/speech.json"),
            "--video", str(video),
            *(["--review"] if review else []),
        ]))
    return jobs


def surface_audit(review, raw):
    """Tie sampled object regions to observed text, never turn them into static masks."""
    times = review.get("reviewed_frame_times", [])
    regions = []
    for item in review.get("rejected_proposals", []):
        if item.get("kind") != "object_text" or not item.get("bbox"):
            continue
        x, y, r, b = item["bbox"]
        for i in item.get("frame_ids", []):
            if 0 <= i < len(times):
                regions.append(
                    (
                        round(1000 * times[i]),
                        x * 960,
                        y * 540,
                        r * 960,
                        b * 540,
                        item["reason_zh"],
                    )
                )
    audit = {}
    if not regions:
        return audit
    with raw.open(encoding="utf8") as f:
        for line in f:
            t, boxes = json.loads(line)
            for ms, x, y, r, b, desc in regions:
                if abs(t - ms) > 150:
                    continue
                for box, text, _ in boxes:
                    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                    if x <= cx <= r and y <= cy <= b:
                        audit[str(len(audit))] = {
                            "l": t,
                            "h": t + 1,
                            "text": text,
                            "box": box,
                            "x": cx,
                            "y": cy,
                            "surfaces": [[ms, desc, 1]],
                        }
    return audit


def run(video, root, *, review, execute, role_review, screen_only=False, use_asr310=False, title=""):
    root = root.resolve()

    def dispatch(stage, args, env):
        if args[3] == "video_translate.asr310":
            env = {**env, "REIBOSUB_LOCAL_ASR_JOB": "1"}
        if args[3] == "video_translate.hybrid23.pair" and title:
            args = [*args, "--title=" + " ".join(title.split())[:200]]
        if args[3] == "video_translate.hybrid23" and review:
            overlays = root / "raw.overlays.json"
            if overlays.is_file():
                args = [*args, "--overlays", str(overlays)]
            audit = surface_audit(role_review, root / "raw.jsonl")
            if audit:
                path = root / "surfaces.json"
                with path.open("x", encoding="utf8") as f:
                    json.dump(audit, f, ensure_ascii=False)
                args = [*args, "--audit", str(path)]
        execute(stage, args, env)

    run_stages(
        video.resolve(),
        root,
        partial(stages, screen_only=screen_only, use_asr310=use_asr310),
        version="hybrid-" + VERSION,
        review=review,
        execute=dispatch,
    )
    folder = root / "result"
    seal = json.loads((folder / "sealed.json").read_bytes())
    play, trace = folder / "play.ko.srt", folder / "trace.json"
    if seal["version"] != VERSION or any(
        hashlib.sha256(path.read_bytes()).hexdigest() != seal["sha256"][path.name] for path in (play, trace)
    ):
        raise ValueError("Hybrid 2.3 产物校验失败")
    report = json.loads(trace.read_bytes())
    return {
        "kind": "hybrid23",
        "output_dir": str(folder),
        "source_srt": str(play),
        "play_srt": str(play),
        "trace": str(trace),
        **({"asr310_srt": str(root / "asr310/source.asr310.srt"),
            "screen_trace": str(root / "screen/trace.json")} if use_asr310 and not screen_only else {}),
        "speech_timing": str(root / "draft/evidence/speech.json"),
        "review_coverage": report.get("usage", {}),
        "dialogue_coverage": report.get("dialogue_audit", {}).get("counts", {}),
        "filtered": len(report.get("filtered", [])),
    }


def launch(payload, app):
    worker = partial(run, role_review=payload.get("screen_role_review", {}),
                     title=payload.get("video_title") or "",
                     use_asr310=payload.get("use_asr310") is True,
                     screen_only=payload.get("screen_only") is True)
    return launch_worker(payload, app, "Hybrid 2.3", "hybrid23", worker, review=True)
