"""Bounded translation work queue. Only complete batches are reusable."""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time


def digest(value) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def _read(path, ids):
    try:
        record = json.loads(path.read_bytes())
        values = record["translations"]
        if (record["digest"] == digest([path.parent.name, ids, values])
                and isinstance(values, list) and len(values) == len(ids)
                and all(isinstance(v, str) and v.strip() for v in values)):
            return dict(zip(ids, values))
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return None


def _write(path, ids, mapping):
    values = [mapping[i] for i in ids]
    record = {"translations": values, "digest": digest([path.parent.name, ids, values])}
    with NamedTemporaryFile(dir=path.parent, delete=False, encoding="utf-8", mode="w") as fp:
        tmp = Path(fp.name)
        try:
            json.dump(record, fp, ensure_ascii=False)
            fp.flush()
            os.fsync(fp.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def run(batches, translate, *, workers: int, checkpoint: Path | None, stage="translate"):
    """Return in input order, even when work finishes out of order.

    On failure, stop feeding the pool. Other in-flight requests can still
    finish their checkpoints before the exception reaches the caller.
    """
    if not 1 <= workers <= 6:
        raise ValueError("翻译并发数应为 1–6")
    if checkpoint:
        checkpoint.mkdir(mode=0o700, parents=True, exist_ok=True)
    started = time.monotonic()
    total = len(batches)
    results = {}
    outstanding = []

    def progress():
        print(f"{stage}_progress: {len(results)}/{total} reused={reused} "
              f"elapsed={time.monotonic() - started:.1f}s", flush=True)

    def work(number, batch, path, ids):
        start = time.monotonic()
        print(f"{stage}_batch: {number}/{total} cues {ids[0]}-{ids[-1]}", flush=True)
        mapping = translate(batch, f"{number}/{total}")
        missing = [i for i in ids if not mapping.get(i, "").strip()]
        if missing:
            raise ValueError(f"翻译第 {number} 批仍缺字幕 {missing}，未交付；重试将复用已完成批次")
        if path:
            _write(path, ids, mapping)
        print(f"{stage}_batch_done: {number}/{total} mapped {len(ids)}/{len(ids)} "
              f"seconds={time.monotonic() - start:.2f}", flush=True)
        return mapping

    for number, batch in enumerate(batches, 1):
        ids = [cue.index for cue in batch]
        path = checkpoint / f"{number:05d}.json" if checkpoint else None
        cached = _read(path, ids) if path else None
        if cached:
            results[number] = cached
        else:
            outstanding.append((number, batch, path, ids))

    reused = len(results)
    progress()
    if outstanding:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            pending = {}
            queue = iter(outstanding)
            while True:
                while len(pending) < workers:
                    task = next(queue, None)
                    if task is None:
                        break
                    pending[pool.submit(work, *task)] = task[0]
                if not pending:
                    break
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    results[pending.pop(future)] = future.result()
                    progress()
    return [results[i] for i in range(1, total + 1)]
