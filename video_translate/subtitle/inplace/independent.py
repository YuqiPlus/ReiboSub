"""Isolated video-only stages of the Agent's Korean in-place route."""
from __future__ import annotations

import argparse
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

from video_translate import asr310
from video_translate.asr_review_web import write_json_atomic
from . import v2


def recognize(video, root):
    # Retain word evidence before the ASR scratch tree is released. Do not
    # decode the same audio again or import another job's transcripts.
    with tempfile.TemporaryDirectory(dir=root, prefix="pair310-") as tmp:
        work = Path(tmp)
        duration = asr310.prepare(work, video)
        asr310.infer(work, quota_retries=3)
        asr310.export(work, work, duration)
        for engine, name in (("qwen", "q"), ("wh", "wh")):
            src = work / "stages/s0/audio30" / engine / "a01.json"
            if not v2.read(src)["words"]:
                raise ValueError(f"{engine} 没有返回词级证据")
            shutil.copyfile(src, root / f"raw.{name}.json")
        (root / "asr310").mkdir(exist_ok=True)
        (work / "source.asr310.srt").replace(root / "asr310/source.asr310.srt")


def inspect_source(video, root):
    from .scan import scan
    from .source import build

    raw = root / "raw.jsonl"
    inventory = root / "scan/inventory.json"
    if not inventory.exists():
        inventory.parent.mkdir(exist_ok=True)
        scan(video, raw, inventory.parent, 4)
    build(video, root)


def inspect_screen(video, root):
    from .fusion import screen_pass
    from .source import approved_input

    raw = root / "raw.jsonl"
    inventory = root / "scan/inventory.json"
    binding = approved_input(root)
    tracks = root / "draft/result/tracks.json"
    work = root / "inplace"
    if not (work / "screen.json").exists():
        # Never overwrite a partial attempt. Reuse the content-addressed
        # vision replies only inside this task and generation.
        if work.exists():
            previous = root / ("screen-incomplete-" + uuid4().hex)
            work.rename(previous)
            if (previous / "visual").exists():
                (previous / "visual").rename(root / "screen-cache")
        v2.prepare(video, work, raw, tracks, binding["terms"], 4, inventory,
                   checkpoint=root / "screen-cache", binding=binding)
    if not (work / "reviewed-screen.json").exists():
        checked = screen_pass(video, work, 4, v2.read(work / "context.json"),
                              v2.read(work / "screen.json"), v2.read(tracks)["voice"])
        write_json_atomic(work / "reviewed-screen.json", checked)


def finish(video, root):
    from . import glyph_review
    from .recovery import resolve
    from .source import approved_input
    from .outline_layout import layout_advisor
    from .fusion import combine, enforce_standalone_titles
    from .speech_guard import apply
    from .residual import review

    work = root / "inplace"
    out = root / "review"
    out.mkdir(exist_ok=True)
    ctx = v2.read(work / "context.json")
    binding = approved_input(root)
    if (ctx["video"] != str(video) or ctx["terms"] != binding["terms"]
            or ctx.get("review_sha256") != binding["digest"] or ctx["raw"] != str(root / "raw.jsonl")):
        raise ValueError("独立任务输入不一致")
    master = root / "asr310/source.asr310.srt"
    stages = (
        ("fusion", "原声纠错、画面与语音交叉复核",
         lambda: combine(video, work, root, master, 6)),
        ("guard", "复听疑似重复和短对白",
         lambda: (apply(video, out, root, ctx, rows, log, 6), log)),
        ("final", "整句去重与对白完整性验收",
         lambda: (review(video, out, root, ctx, rows, log, 6), log)),
    )
    for key, label, run in stages:
        path = out / (key + ".json")
        if path.exists():
            data = v2.read(path)
            rows, log = data["rows"], data["log"]
        else:
            print("原位翻译 ·", label, flush=True)
            rows, log = run()
            v2.validate(rows, log)
            write_json_atomic(path, {"rows": rows, "log": log})
        if not resolve(out / "human", key, rows, log):
            print("原位翻译 · 疑点已保存，等待人工处理", flush=True)
            return
        v2.validate(rows, log)
    enforce_standalone_titles(rows, binding["terms"])
    history = root / "korean/ocr-examples.json"
    rows = glyph_review.review(video, out / "glyphs", rows, log, ctx, root / "raw.jsonl",
                               v2.read(history) if history.is_file() else [])
    print("原位翻译 · 白字黑边等比排版与坐标验收", flush=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / "result"
        staged.mkdir()
        v2.validate(rows, log)
        v2.export(video, staged, rows, typography="fit",
                  layout_chooser=layout_advisor(video, out / "layout"))
        print("排版验收 · 模型选位", sum("layout_choice" in r for r in rows),
              "拥挤提示", sum(bool(r.get("layout_warning")) for r in rows), flush=True)
        v2.validate(rows, log)
        v2.save(staged / "coverage.json", log)
        staged.rename(root / "result")


def main():
    import cv2
    cv2.setNumThreads(2)
    parser = argparse.ArgumentParser()
    stages = {"asr": recognize, "source": inspect_source, "screen": inspect_screen, "finish": finish}
    parser.add_argument("stage", choices=stages)
    parser.add_argument("video", type=Path)
    args = parser.parse_args()
    video = args.video.resolve(strict=True)
    stages[args.stage](video, video.parent)


if __name__ == "__main__":
    main()
