"""Run the frozen Korean Pair310 engine on a single media file, in isolation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from video_translate.subtitle.srt import read_srt

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "models"
BUNDLE = MODELS / "asr310"
ENGINE = ROOT / "scripts/asr310_engine"
EDIT = BUNDLE / "engine/s0/edit"
STEPS = {
    0: ("识别原声与词级对齐", "recognition incremental timing32/align32 timing32/activity32 timing32/retime32 timing32/guard32 seal"),
    3: ("上下文复核", "prepare overlap lattice review challenge compose timing32/align32 timing32/retime32 timing32/guard32 seal"),
    4: ("重叠语音分离", "common34 split +decode dual judge evidence binary freeze"),
    5: ("声纹与说话人", "lab wide diar35 voices bank +decode proposals verify35 seal35"),
    6: ("分窗复听与补漏", "+listen cases review confirm build seal guard"),
    7: ("整片语义纠错", "common local semantic retrieve repeated phon make judge pair soundcheck release protect"),
    8: ("称呼与多人对白", "lab38 cast +hearing propose verify necessary generate protect38"),
    9: ("抢话复核", "prep +listen39 detect extra +turn_asr judge39 independent restore release +reply final39"),
    10: ("双人语音融合与验收", "moss voice +decode pairs review judge build protect"),
}
SPEECHBRAIN = {(4, "split"), (5, "wide"), (9, "prep"), (9, "extra")}


def installed():
    return (ENGINE / "s10/protect.py").is_file() and (BUNDLE / "moss.pt").is_file() and os.access(EDIT, os.X_OK)


def prepare(work: Path, media: Path):
    shutil.copytree(ENGINE, work / "stages", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(EDIT, work / "stages/s0/edit")
    (work / "models").symlink_to(MODELS)
    for name in ("libs", "moss.pt"):
        (work / "stages/s10" / name).symlink_to(BUNDLE / name)
    stage = work / "stages/s0"
    audio = stage / "audio30/audio/a01.wav"
    audio.parent.mkdir()
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(media), "-map", "0:a:0",
                    "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", "-n", str(audio)], check=True)
    with wave.open(str(audio)) as f:
        duration = round(f.getnframes() / 16)
    item = dict(id="a01", channel="audio", duration_ms=duration, sha=hashlib.sha256(audio.read_bytes()).hexdigest())
    (stage / "validation.json").write_text(json.dumps({"a01": item}))
    return duration


def infer(work: Path, *, quota_retries=0):
    qwen = os.getenv("REIBOSUB_QWEN_PYTHON") or str(Path(sys.executable).parents[2] / "reibosub-asr3/bin/python")
    devices = os.environ.get("CUDA_VISIBLE_DEVICES", "0,1").split(",")
    def run(n, name, *args, second=False):
        cwd = work / "stages" / f"s{n}"
        exe = sys.executable
        if (n, name) in SPEECHBRAIN:
            exe = str(MODELS / "ocr4-speechbrain/bin/python")
        elif args == ("q",) or name == "timing32/align32":
            exe = qwen
        paths = (ROOT, ROOT / "packages/subtitles/src", cwd / "audio30", cwd / "segments31", cwd / "timing32")
        env = dict(os.environ, CUDA_VISIBLE_DEVICES=devices[int(second) % len(devices)],
                   PYTHONPATH=os.pathsep.join(map(str, paths)), QWEN_PYTHON=qwen,
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYANNOTE_METRICS_ENABLED="0",
                   OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="3")
        print(f"ASR 3.10 · {n}/{name}", *args, flush=True)
        # Keep transcripts, model traces and provider responses out of public job logs.
        for attempt in range(quota_retries + 1):
            with tempfile.TemporaryFile() as trace:
                result = subprocess.run([exe, "-Bu", name + ".py", *args], cwd=cwd, env=env,
                                        stdout=trace, stderr=subprocess.STDOUT)
                if not result.returncode:
                    return
                trace.seek(max(0, trace.tell() - 4096))
                tail = trace.read().lower()
                limited = b"quota" in tail or b"429" in tail and (b"http" in tail or b"rate" in tail)
                if limited and attempt < quota_retries:
                    delay = 30 * (attempt + 1)
                    print(f"ASR 3.10 · 模型限流，{delay} 秒后重试 {n}/{name}", flush=True)
                    time.sleep(delay)
                    continue
                reason = ("GPU 显存不足" if b"out of memory" in tail else
                          "模型服务额度不足" if limited else
                          "环境缺少依赖" if b"modulenotfounderror" in tail else
                          f"退出码 {result.returncode}")
                raise RuntimeError(f"ASR 3.10 · {n}/{name} 失败：{reason}")

    with ThreadPoolExecutor(1) as pool:
        for i, (n, (label, sequence)) in enumerate(STEPS.items(), 1):
            print(f"ASR 3.10 · {i}/{len(STEPS)} {label}", flush=True)
            for step in sequence.split():
                if step == "recognition":
                    task = pool.submit(run, n, "audio30/recognize", "v22")
                    run(n, "audio30/recognize", "qwen", second=True)
                    run(n, "audio30/recognize", "wh", second=True)
                    task.result()
                elif step.startswith("+"):
                    task = pool.submit(run, n, step[1:], "q", second=True)
                    run(n, step[1:], "wh")
                    task.result()
                else:
                    run(n, step)


def export(work: Path, output: Path, duration: int):
    last = work / "stages/s10"
    name = "release/Pair310/a01.srt"
    src = last / name
    checksum = hashlib.sha256(src.read_bytes()).hexdigest()
    if checksum != json.loads((last / "protected.json").read_bytes())["files"][name]:
        raise ValueError("ASR 3.10 成品校验不通过")
    cues = read_srt(src)
    if (not cues or any(not (0 <= c.start < c.end <= duration / 1000) or not c.text.strip() for c in cues)
            or any(a.end > b.start for a, b in zip(cues, cues[1:]))):
        raise ValueError("ASR 3.10 没有可用对白或时间轴异常")
    with (output / "source.asr310.srt").open("xb") as f:
        f.write(src.read_bytes())
    print(f"ASR 3.10 · 完成 {len(cues)} 条韩语字幕", flush=True)


def main():
    from video_translate.llm_config import load_llm_task_config

    parser = argparse.ArgumentParser()
    parser.add_argument("media", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    config = load_llm_task_config("asr_correction")
    if not config.api_key or config.model != "doubao-seed-2-1-lite-260915":
        parser.error("ASR 3.10 复核需要在设置中配置豆包 Seed 2.1 Lite (260915)")
    if not installed():
        parser.error("ASR 3.10 本地引擎尚未安装完整")
    args.output_dir.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="asr310-", dir=args.output_dir) as tmp:
        work = Path(tmp).resolve()
        duration = prepare(work, args.media.resolve(strict=True))
        infer(work)
        export(work, args.output_dir, duration)


if __name__ == "__main__":
    main()
