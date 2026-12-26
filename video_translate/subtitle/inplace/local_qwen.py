"""Fresh, isolated audio cuts. No transcript, prefix, screen text or language model history."""

import json
import subprocess
import sys


def transcribe(video, windows):
    import numpy as np
    import torch
    from qwen_asr import Qwen3ASRModel

    from video_translate.cache import default_cache_dir

    torch.set_num_threads(2)
    model = Qwen3ASRModel.from_pretrained(
        str(default_cache_dir() / "asr3/Qwen3-ASR-1.7B"),
        dtype=torch.bfloat16,
        device_map="cuda:0",
        attn_implementation="sdpa",
        max_inference_batch_size=6,
        max_new_tokens=80,
    )
    result = {}
    for n in range(0, len(windows), 6):
        batch = windows[n : n + 6]
        samples = []
        for i, a, b in batch:
            start = max(0, a - 120)
            pcm = subprocess.check_output(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-ss",
                    str(start / 1000),
                    "-i",
                    video,
                    "-t",
                    str((b + 120 - start) / 1000),
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-f",
                    "f32le",
                    "-",
                ],
                timeout=30,
            )
            samples.append((np.frombuffer(pcm, dtype="<f4").copy(), 16000))
        with torch.inference_mode():
            predictions = model.transcribe(audio=samples, language="Korean")
        for (i, _, _), p in zip(batch, predictions, strict=True):
            result[str(i)] = p.text.strip()
    return result


if __name__ == "__main__":
    import contextlib

    with contextlib.redirect_stdout(sys.stderr):
        result = transcribe(sys.argv[1], json.load(sys.stdin))
    print(json.dumps(result))
