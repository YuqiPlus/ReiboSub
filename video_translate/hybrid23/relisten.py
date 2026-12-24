"""Re-decode only flagged audio windows, without conditioning on earlier text."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from video_translate.cache import cuda_library_dirs, prepend_library_path


def listen(video, windows):
    if not windows:
        return {}
    env = dict(os.environ)
    prepend_library_path(env, cuda_library_dirs())
    proc = subprocess.run(
        [sys.executable, "-m", __name__, str(Path(video).resolve())],
        input=json.dumps(windows),
        text=True,
        capture_output=True,
        check=True,
        timeout=120 + len(windows) * 25,
        env=env,
    )
    return json.loads(proc.stdout)


def decode(video, windows):
    import numpy as np

    from video_translate.ocr4.speech import whisper_engine

    model = whisper_engine()
    ffmpeg = shutil.which("ffmpeg") or str(Path(sys.executable).with_name("ffmpeg"))
    result = {}
    for key, a, b in windows:
        views = []
        for pad in (450, 1800):
            start = max(0, a - pad)
            audio = subprocess.check_output(
                [
                    ffmpeg,
                    "-nostdin",
                    "-v",
                    "error",
                    "-ss",
                    str(start / 1000),
                    "-i",
                    video,
                    "-t",
                    str((b + pad - start) / 1000),
                    "-map",
                    "0:a:0",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-f",
                    "f32le",
                    "-",
                ]
            )
            segments, _ = model.transcribe(
                np.frombuffer(audio, dtype="float32"),
                language="ko",
                beam_size=5,
                word_timestamps=True,
                temperature=0.0,
                condition_on_previous_text=False,
            )
            views.append(
                [
                    [
                        start + round(w.start * 1000),
                        start + round(w.end * 1000),
                        w.word,
                        round(w.probability, 3),
                    ]
                    for seg in segments
                    if seg.no_speech_prob < 0.65 or seg.avg_logprob > -0.85
                    for w in seg.words or []
                    if w.word.strip()
                ]
            )
        result[str(key)] = views
    return result


if __name__ == "__main__":
    print(json.dumps(decode(sys.argv[1], json.load(sys.stdin))))
