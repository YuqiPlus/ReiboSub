"""Independent ASR passes with overlapping context; do not prompt from subtitles."""

import json
import os
import subprocess
import sys

from video_translate.cache import (
    cuda_library_dirs,
    default_cache_dir,
    prepend_library_path,
)


def windows(x, width, pad=2100):
    duration = len(x) // 16
    for a in range(0, duration, width):
        b = min(duration, a + width)
        start = max(0, a - pad)
        yield a, b, start, x[start * 16 : (b + pad) * 16]


def whisper_engine():
    from faster_whisper import WhisperModel

    models = default_cache_dir() / "huggingface/hub/models--Systran--faster-whisper-large-v3/snapshots"
    weights = next(models.glob("*/model.bin"), None)
    if not weights:
        raise FileNotFoundError("需要本地 faster-whisper-large-v3 权重")
    return WhisperModel(str(weights.parent), device="cuda", compute_type="float16", local_files_only=True)


def whisper(x):
    engine = whisper_engine()
    for a, b, start, audio in windows(x, 19000):
        segments, _ = engine.transcribe(
            audio,
            language="ko",
            word_timestamps=True,
            beam_size=4,
            temperature=0.0,
            condition_on_previous_text=False,
        )
        for seg in segments:
            if seg.no_speech_prob > 0.65 and seg.avg_logprob < -0.85:
                continue
            for w in seg.words or []:
                yield a, b, start, w.word, w.start, w.end, w.probability
        print(f"Whisper {b / 1000:g}s", flush=True)


def qwen(x):
    from itertools import islice

    import torch
    from qwen_asr import Qwen3ASRModel

    torch.set_num_threads(2)
    cfg = dict(dtype=torch.bfloat16, device_map="cuda:0", attn_implementation="sdpa")
    root = default_cache_dir() / "asr3"
    engine = Qwen3ASRModel.from_pretrained(
        str(root / "Qwen3-ASR-1.7B"),
        **cfg,
        max_inference_batch_size=6,
        max_new_tokens=280,
        forced_aligner=str(root / "Qwen3-ForcedAligner-0.6B"),
        forced_aligner_kwargs=cfg,
    )
    it = windows(x, 14200)
    while batch := list(islice(it, 6)):
        with torch.inference_mode():
            results = engine.transcribe(
                audio=[(z.copy(), 16000) for _, _, _, z in batch],
                language="Korean",
                return_time_stamps=True,
            )
        for (a, b, start, _), result in zip(batch, results, strict=True):
            for w in result.time_stamps or []:
                yield a, b, start, w.text, w.start_time, w.end_time, 0.8
        print(f"Qwen {batch[-1][1] / 1000:g}s", flush=True)


def run(video, target, method):
    import numpy as np

    signal = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            video,
            "-map",
            "0:a:0",
            "-ar",
            "16000",
            "-ac",
            "1",
            "-f",
            "f32le",
            "-",
        ]
    )
    x = np.frombuffer(signal, dtype="float32")
    rows = []
    for a, b, offset, word, start, end, prob in method(x):
        l, h = offset + round(start * 1000), min(len(x) // 16, offset + round(end * 1000))
        if word.strip() and a <= (l + h) / 2 < b and h >= l:
            rows.append([l, h, word, round(prob, 4)])
    with open(target, "x", encoding="utf8") as f:
        json.dump(dict(duration=len(x) // 16, words=rows), f, ensure_ascii=False)


if __name__ == "__main__":
    if sys.argv[3] == "wh" and not os.getenv("OCR4_LIBS"):
        env = dict(os.environ, OCR4_LIBS="1")
        prepend_library_path(env, cuda_library_dirs())
        os.execve(
            sys.executable, [sys.executable, "-u", "-m", "video_translate.ocr4.speech", *sys.argv[1:]], env
        )
    run(sys.argv[1], sys.argv[2], {"wh": whisper, "q": qwen}[sys.argv[3]])
