"""Fresh, timestamp-based whole-picture OCR. Run in a separate Paddle process."""

import json
import os
import sys
from pathlib import Path

from video_translate.cache import cuda_library_dirs, prepend_library_path


def probe_masks(video, recognize):
    """Probe before the full scan. Missing seek/duration falls back to unmasked OCR."""
    import av
    import cv2

    from .overlays import learn_masks

    samples, images = [], []
    try:
        with av.open(str(video)) as container:
            stream = container.streams.video[0]
            stream.thread_count = 2
            offset = stream.start_time or 0
            if not stream.duration or stream.duration * stream.time_base < 35:
                return []
            for i in range(24):
                target = offset + int((i + .5) * stream.duration / 24)
                container.seek(target, stream=stream)
                frame = next((f for f in container.decode(stream)
                              if f.pts is not None and f.pts >= target), None)
                if frame is None:
                    return []
                ms = round((frame.pts - offset) * stream.time_base * 1000)
                image = cv2.resize(frame.to_ndarray(format="bgr24"), (960, 540),
                                   interpolation=cv2.INTER_AREA)
                images.append(image)
                samples.append((ms, recognize(image, ms, i)))
    except av.error.FFmpegError:
        return []
    return learn_masks(samples, images)


def scan(video, output, fps, *, mask_logos=False):
    import av
    import cv2

    from .overlays import masked_frame
    from video_translate.ocr.extractor import (
        ExtractConfig,
        _load_paddle_ocr,
        _ocr_region,
    )

    engine = _load_paddle_ocr("korean", "gpu:0")
    cfg = ExtractConfig(auto_trim_side_noise=False, min_confidence=0.42)

    def recognize(image, now, count):
        return [
            [list(map(round, box.bbox)), box.text, round(box.confidence, 4)]
            for box in _ocr_region(engine, image, now / 1000, count, cfg, "full", 0, 0, 540, 960)
        ]

    masks = probe_masks(video, recognize) if mask_logos else []
    if mask_logos:
        with output.with_suffix(".overlays.json").open("x", encoding="utf8") as log:
            json.dump([anchor for anchor, _ in masks], log, ensure_ascii=False)
        print(f"OCR · {len(masks)} 个常驻文字区域，逐帧确认后遮挡", flush=True)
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
            boxes = recognize(masked_frame(image, masks) if masks else image, now, count)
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
    scan(Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]),
         mask_logos="--mask-logos" in sys.argv[4:])
