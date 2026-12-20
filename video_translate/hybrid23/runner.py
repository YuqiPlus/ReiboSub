"""Produce a Hybrid 2.3 source in a new Agent job, using only this video's evidence."""

from __future__ import annotations

import hashlib
import json
import sys
from functools import partial

from video_translate.ocr4.runner import launch_worker, raw_stages, run_stages

from . import VERSION


def stages(video, root, review):
    jobs = raw_stages(video, root)
    draft = root / "draft"
    cmd = [sys.executable, "-u", "-m"]
    flags = ["--review"] if review else []
    jobs.append(
        (
            "画面与口语独立追踪、融合去重",
            [
                *cmd,
                "video_translate.hybrid1",
                "--raw",
                str(root / "raw"),
                "--out",
                str(draft),
                *flags,
            ],
        )
    )
    jobs.append(
        (
            "稳定组轴、排版及视觉去噪",
            [
                *cmd,
                "video_translate.hybrid23",
                "--srt",
                str(draft / "result/play.ko.srt"),
                "--tracks",
                str(draft / "result/tracks.json"),
                "--raw",
                str(root / "raw.jsonl"),
                "--video",
                str(video),
                "--out",
                str(root / "result"),
                "--max-calls",
                "30",
                *flags,
            ],
        )
    )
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


def run(video, root, *, review, execute, role_review):
    root = root.resolve()

    def dispatch(stage, args, env):
        if args[3] == "video_translate.hybrid23" and review:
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
        stages,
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
        "review_coverage": report.get("usage", {}),
        "filtered": len(report.get("filtered", [])),
    }


def launch(payload, app):
    worker = partial(run, role_review=payload.get("screen_role_review", {}))
    return launch_worker(payload, app, "Hybrid 2.3", "hybrid23", worker, review=True)
