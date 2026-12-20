"""Fresh, timestamp-based whole-picture OCR. Run in a separate Paddle process."""

import json
import os
import sys
from pathlib import Path

from video_translate.cache import cuda_library_dirs, prepend_library_path


def scan(video, output, fps):
    import av
    import cv2

    from video_translate.ocr.extractor import (
        ExtractConfig,
        _load_paddle_ocr,
        _ocr_region,
    )

    engine = _load_paddle_ocr("korean", "gpu:0")
    cfg = ExtractConfig(auto_trim_side_noise=False, min_confidence=0.42)
    with av.open(str(video)) as container, output.open("x", encoding="utf8") as fp:
        stream = container.streams.video[0]
        stream.thread_count = 3
        step = 1000 / fps
        target = count = 0
        start = float((stream.start_time or 0) * stream.time_base)
        for frame in container.decode(stream):
            now = round((frame.time - start) * 1000)
            if now < target:
                continue
            target = (int(now / step) + 1) * step
            image = cv2.resize(frame.to_ndarray(format="bgr24"), (960, 540), interpolation=cv2.INTER_AREA)
            boxes = [
                [list(map(round, box.bbox)), box.text, round(box.confidence, 4)]
                for box in _ocr_region(engine, image, now / 1000, count, cfg, "full", 0, 0, 540, 960)
            ]
            print(json.dumps([now, boxes], ensure_ascii=False), file=fp)
            count += 1
            if count % 240 == 0:
                fp.flush()
                print(f"OCR {now / 1000:.1f}s · {count} frames", flush=True)
        if not count:
            raise ValueError("视频无法解码")
        print(f"OCR done: {count} frames", flush=True)


if __name__ == "__main__":
    if not os.getenv("OCR4_PADDLE"):
        env = dict(os.environ, OCR4_PADDLE="1", FLAGS_allocator_strategy="auto_growth")
        prepend_library_path(env, cuda_library_dirs())
        os.execve(
            sys.executable, [sys.executable, "-u", "-m", "video_translate.ocr4.scan", *sys.argv[1:]], env
        )
    scan(Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]))
