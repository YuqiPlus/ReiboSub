"""Render an in-place edition into a new MP4 without changing its source."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def sidecar(video: Path, accent: bool = False) -> Path:
    style = "等比取色80" if accent else "等比白字80"
    path = video.with_suffix(f".zh.原位翻译2.6.{style}.ass")
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError(f"请先在原片旁生成原位字幕：{path.name}")
    return path


def burn(video: Path, output: Path, *, accent=False, edition=None, nvenc=False):
    video = video.resolve(strict=True)
    if output.suffix.lower() != ".mp4":
        raise ValueError("输出文件必须是 MP4")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Fixed relative filter name: arbitrary video titles never enter the filter graph.
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".burn-") as tmp:
        workspace = Path(tmp)
        if edition is not None:
            from .reflow import reflow

            layout = workspace / "layout"
            reflow(video, edition, layout, typography="accent" if accent else "fit")
            source = layout / "positioned.zh.ass"
        else:
            source = sidecar(video, accent)
        script = workspace / "titles.ass"
        shutil.copyfile(source, script)
        text = script.read_text(encoding="utf-8-sig")
        if "; ReiboSub-Positioned: 1" not in text or "\nDialogue:" not in text:
            raise ValueError("原位 ASS 格式不符或没有字幕事件")
        encoder = (
            ["h264_nvenc", "-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"]
            if nvenc else ["libx264", "-preset", "medium", "-crf", "18"]
        )
        subprocess.run([
            "ffmpeg", "-hide_banner", "-nostdin", "-n", "-loglevel", "warning",
            "-progress", "pipe:1", "-stats_period", "5", "-i", str(video),
            "-map", "0:v:0", "-map", "0:a?", "-vf", "ass=titles.ass",
            "-fps_mode:v", "passthrough", "-enc_time_base:v", "demux",
            "-c:v", *encoder, "-pix_fmt", "yuv420p", "-c:a", "copy",
            "-movflags", "+faststart", "render.mp4",
        ], cwd=workspace, check=True)
        # Publish only a completed file, without replacing any concurrent output.
        os.link(workspace / "render.mp4", output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--edition", type=Path, help="从原位 2.x 目录重新排版，默认读取同名 2.6 ASS")
    parser.add_argument("--accent", action="store_true", help="使用原画面取色，默认白字黑边")
    parser.add_argument("--nvenc", action="store_true", help="使用 NVIDIA 硬件编码")
    burn(**vars(parser.parse_args()))
