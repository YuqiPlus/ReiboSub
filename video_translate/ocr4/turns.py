"""Local speech activity, speaker and overlap evidence."""

import json
import os
import subprocess
import sys

from video_translate.cache import default_cache_dir


def audio(video):
    import numpy as np

    data = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(video),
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
    return np.frombuffer(data, dtype="float32").copy()


def diarize(video, dest):
    os.environ.update(HF_HUB_OFFLINE="1", PYANNOTE_METRICS_ENABLED="0")
    import torch
    from pyannote.audio import Pipeline

    model = default_cache_dir() / "pyannote-speaker-diarization-community-1"
    pipe = Pipeline.from_pretrained(str(model), token=None).to(torch.device("cuda"))
    with torch.inference_mode():
        result = pipe({"waveform": torch.from_numpy(audio(video)[None, :]), "sample_rate": 16000})
    turns = [
        [round(x.start * 1000), round(x.end * 1000), sp]
        for x, _, sp in result.speaker_diarization.itertracks(yield_label=True)
    ]
    with open(dest, "x") as f:
        json.dump(turns, f)
    print(f"Speaker activity: {len(turns)} turns")


if __name__ == "__main__":
    diarize(*sys.argv[1:])
