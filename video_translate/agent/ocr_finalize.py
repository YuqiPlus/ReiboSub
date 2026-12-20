"""Isolated, bounded request policy around unchanged OCR V3 final refiners."""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
from pathlib import Path
from threading import Lock, local
from uuid import uuid4

from video_translate.agent import ocr_windows


def bounded_payload(payload):
    value = {**payload, 'max_tokens': 8192}
    if str(value.get('model', '')).startswith('doubao-seed-2-1-'):
        value['thinking'] = {'type': 'disabled'}
    return value


def refine_part(debug_dir, output_dir):
    from video_translate.ocr import llm_refine, layered_refine
    refined = output_dir/'source.v3.refined.srt'
    machine = debug_dir/'source.machine.srt'
    boxes = debug_dir/'ocr_boxes.json'
    llm_refine.refine_ocr_source_with_llm(machine, boxes, refined,
        config=llm_refine.OCRRefinementConfig(batch_size=12, window_padding_seconds=.5, max_boxes_per_frame=16))
    layered_refine.refine_ocr_layers_with_llm(refined, boxes, output_dir/'source.v3.layered.srt',
        output_dir/'ocr_v3_layers.json', recovery_srt=machine,
        config=layered_refine.LayeredOCRRefinementConfig(pipeline_version='v3'),
        progress_callback=lambda message: print(message, flush=True))


ARTIFACTS = ('source.v3.refined.srt', 'source.v3.layered.srt', 'ocr_v3_layers.json')


def refine_windows(root, out, manifest, refine, policy):
    from video_translate.asr_review_web import write_json_atomic
    from video_translate.subtitle.srt import write_srt
    windows = manifest['windows']
    plan_hash = ocr_windows.digest(root/ocr_windows.MANIFEST)
    cache = root/'window-results'
    cache.mkdir(exist_ok=True)

    def one(w):
        i = w['index']
        name = f'window-{i:03d}'
        inputs, attempts = root/name, cache/name
        attempts.mkdir(exist_ok=True)
        key = [plan_hash, policy, i]
        for receipt in sorted(attempts.glob('*/complete.json')):
            try:
                data = json.loads(receipt.read_bytes())
                valid = data.get('input') == key and all(
                    ocr_windows.digest(receipt.parent/f) == data['outputs'].get(f) for f in ARTIFACTS)
            except (ValueError, OSError, KeyError, AttributeError, TypeError):
                valid = False
            if valid:
                print(f'agent_ocr_window: {i+1}/{len(windows)} 已校验，复用已完成分段', flush=True)
                return receipt.parent
        attempt = attempts/uuid4().hex
        attempt.mkdir()
        print(f"agent_ocr_window: {i+1}/{len(windows)} {w['lo_ms']/1000:g}–{w['hi_ms']/1000:g} 秒，开始精修", flush=True)
        refine(inputs, attempt)
        hashes = {f: ocr_windows.digest(attempt/f) for f in ARTIFACTS}
        write_json_atomic(attempt/'complete.json', {'input': key, 'outputs': hashes})
        print(f'agent_ocr_window: {i+1}/{len(windows)} 完成并保存', flush=True)
        return attempt

    # Fixed concurrency and an independent transport ceiling: a long video must
    # not fan out to hundreds of simultaneous requests.
    paths = [None] * len(windows)
    waiting = iter(windows[3:])
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = {pool.submit(one, w): w for w in windows[:3]}
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                paths[pending.pop(future)['index']] = future.result()
            # On failure, finish only the already in-flight segments; do not
            # launch the rest against a potentially unavailable provider.
            for _ in done:
                if (w := next(waiting, None)) is not None:
                    pending[pool.submit(one, w)] = w
    merged = {n: ocr_windows.stitch(windows, [p/n for p in paths]) for n in ARTIFACTS[:2]}
    if not merged[ARTIFACTS[1]]:
        raise ValueError('所有分段精修后均无可用文字，未发布空底本')
    for n, cues in merged.items():
        write_srt(cues, out/n)
    write_json_atomic(out/ARTIFACTS[2], {'version': 3, 'mode': 'agent_windowed_layered_v3',
        'plan_sha256': plan_hash, 'windows': [{**w, 'receipt': str(p/'complete.json'),
        'layers': str(p/ARTIFACTS[2])} for w,p in zip(windows, paths)], 'output_cues': len(merged[ARTIFACTS[1]])})


def run(debug_dir, output_dir):
    # Only this dedicated subprocess replaces these bindings; the web and Lab
    # processes keep the stable V3 implementation and provider settings.
    from video_translate.ocr import llm_refine, layered_refine
    from video_translate.translate.volcengine import _request_translation
    root, out = Path(debug_dir), Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.glob('*.srt')):
        raise FileExistsError('成品目录已有字幕，拒绝覆盖')
    manifest = ocr_windows.load_plan(root) if (root/ocr_windows.MANIFEST).is_file() else None
    limit = min(480, len(manifest['windows'])*160) if manifest else 160
    count, lock, part = 0, Lock(), local()

    def request(endpoint, key, payload, **kwargs):
        nonlocal count
        if manifest and part.transport_error is not None:
            raise RuntimeError(f'{part.name} 已出现请求失败，保留证据等待续跑') from part.transport_error
        try:
            with lock:
                if count >= limit or part.count >= 160:
                    raise RuntimeError(f'OCR 精修达到单段或整次请求上限（{count}/{limit}）；已完成分段可续跑')
                count += 1
                part.count += 1
                print(f'agent_ocr_request: {count}/{limit}; {part.name} #{part.count}', flush=True)
            return _request_translation(endpoint, key, bounded_payload(payload), max_attempts=1, timeout_seconds=90)
        except Exception as exc:
            part.transport_error = exc
            raise

    def refine(inputs, dest):
        part.name, part.count, part.transport_error = inputs.name, 0, None
        refine_part(inputs, dest)
        if manifest and part.transport_error is not None:
            raise RuntimeError(f'{part.name} 请求未完成，不能把网络回退结果记作已完成分段') from part.transport_error

    old = llm_refine._request_translation, layered_refine._request_translation
    llm_refine._request_translation = layered_refine._request_translation = request
    try:
        if manifest:
            conf = llm_refine.load_llm_task_config('ocr_source_refinement')
            # Only a fingerprint, never credentials or a provider URL on disk.
            policy = hashlib.sha256(json.dumps([ocr_windows.VERSION, layered_refine.OCR_V3_POLICY_REVISION,
                                                conf.model, conf.base_url]).encode()).hexdigest()
            refine_windows(root, out, manifest, refine, policy)
        else:
            refine(root, out)
    finally:
        llm_refine._request_translation, layered_refine._request_translation = old


def launch(app, candidate):
    debug_dir = Path(candidate['debug_dir']).resolve(); app._ensure_under_root(debug_dir)
    if not (debug_dir/'source.machine.srt').is_file() or not (debug_dir/'ocr_boxes.json').is_file():
        raise ValueError('候选OCR尚未核查完整，不能启动成品精修')
    def target(job_id):
        output = app.JOB_DIR/job_id
        app._run_command(job_id, [app.PYTHON, '-u', '-m', 'video_translate.agent.ocr_finalize',
            '--debug-dir', str(debug_dir), '--output-dir', str(output)])
        layered = output/'source.v3.layered.srt'
        if not layered.is_file():
            raise RuntimeError('V3成品精修未生成字幕，不能把原始OCR冒充成品')
        evidence = {}
        if (debug_dir/ocr_windows.MANIFEST).is_file():
            audited = json.loads((debug_dir/'candidate-review.json').read_text())
            evidence['ocr_windows'] = ocr_windows.check_final(debug_dir, output, audited['raw_sha256'])
        return {'v3_layered_srt': str(layered), 'v3_refined_srt': str(output/'source.v3.refined.srt'),
                'ocr_v3_layers': str(output/'ocr_v3_layers.json'), 'debug_dir': str(debug_dir), **evidence}
    return app.start_job('Agent · OCR 3.0 成品精修', target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--debug-dir', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    args = parser.parse_args()
    run(args.debug_dir, args.output_dir)
