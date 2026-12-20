"""Bounded local dialogue check at the same timestamps as the Agent's frame survey."""

import json
import os
import subprocess
import sys
from pathlib import Path

from video_translate.cache import cuda_library_dirs, prepend_library_path

from .speech import whisper_engine


def probe(video, times):
    import numpy as np

    engine = whisper_engine()
    for t in times:
        start = max(0, t - 3)
        raw = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-ss",
                str(start),
                "-i",
                video,
                "-t",
                "6",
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
        if not raw:
            yield ""
            continue
        segments, _ = engine.transcribe(
            np.frombuffer(raw, dtype=np.float32),
            language="ko",
            word_timestamps=True,
            beam_size=3,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=True,
        )
        yield " ".join(
            w.word
            for seg in segments
            if seg.no_speech_prob < 0.65
            for w in seg.words or []
            if w.probability >= 0.2 and start + w.start < t + 2.25 and start + w.end > t - 2.25
        ).strip()


if __name__ == "__main__":
    if not os.environ.get("OCR4_PROBE_LIBS"):
        env = dict(os.environ, OCR4_PROBE_LIBS="1", HF_HUB_OFFLINE="1")
        prepend_library_path(env, cuda_library_dirs())
        os.execve(
            sys.executable, [sys.executable, "-u", "-m", "video_translate.ocr4.probe", *sys.argv[1:]], env
        )
    with Path(sys.argv[2]).open("x", encoding="utf8") as fp:
        json.dump(list(probe(sys.argv[1], list(map(float, sys.argv[3:11])))), fp, ensure_ascii=False)
