"""Bound oversized Agent OCR by time, without discarding native text or re-decoding video."""
from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy
from pathlib import Path

from video_translate.asr_review_web import write_json_atomic
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt


VERSION = 1
TRACK_LIMIT = 3000
WINDOW_MS = 300_000
HALO_MS = 1000
MAX_WINDOWS = 48
MANIFEST = 'ocr-windows.json'


class WindowCapacityError(ValueError):
    """Subdivision cannot help; repeating the same paid review is not actionable."""


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            value.update(block)
    return value.hexdigest()


def ms(seconds):
    if isinstance(seconds, bool) or not math.isfinite(seconds):
        raise ValueError('OCR 时间轴含无效时间')
    return round(seconds * 1000)


def plan(rows, duration_ms, *, limit=TRACK_LIMIT, window_ms=WINDOW_MS):
    """Half-open cores; instantaneous samples (including the very last one) count."""
    if duration_ms <= 0 or limit < 1 or window_ms < 1:
        raise ValueError('OCR 分窗参数无效')
    periods = [(ms(row['start']), ms(row['end'])) for row in rows]
    if any(a < 0 or b < a for a, b in periods):
        raise ValueError('原始 OCR 轨迹时间倒置，不能分窗')
    windows = []

    def add(lo, hi):
        a, b = max(0, lo - HALO_MS), min(duration_ms, hi + HALO_MS)
        count = sum(x <= b and y >= a for x, y in periods)
        if count > limit:
            mid = (lo + hi) // 2
            if hi - lo <= 2 * HALO_MS or mid <= lo:
                raise WindowCapacityError(f'OCR 在 {lo/1000:g}–{hi/1000:g} 秒同时出现过多轨迹（{count}），分窗仍过密；未丢弃受保护文字')
            add(lo, mid)
            add(mid, hi)
            return
        if len(windows) >= MAX_WINDOWS:
            raise WindowCapacityError('OCR 超出单次可审核的分段数，审核记录已保存，未截断原文')
        windows.append({'index': len(windows), 'lo_ms': lo, 'hi_ms': hi, 'tracks_with_context': count})

    for lo in range(0, duration_ms, window_ms):
        add(lo, min(lo + window_ms, duration_ms))
    return windows


def write_inputs(root, rows, boxes, cues, raw_hash, duration):
    root = Path(root)
    duration_ms = ms(duration) if duration else max([ms(c.end) for c in cues] + [ms(r['end']) for r in rows])
    if any(ms(r['start']) > duration_ms + HALO_MS for r in rows):
        raise ValueError('OCR 轨迹与视频时长不一致，不能静默截断')
    windows = plan(rows, duration_ms, limit=TRACK_LIMIT)
    for w in windows:
        folder = root / f"window-{w['index']:03d}"
        folder.mkdir()
        lo = (w['lo_ms'] - HALO_MS) / 1000
        hi = (w['hi_ms'] + HALO_MS) / 1000
        # Absolute timestamps throughout. Cross-boundary cues are available in both
        # contexts; only the owning core can contribute to the final timeline.
        seed = [c for c in cues if c.start < hi and c.end > lo]
        evidence = [box for box in boxes if lo <= box['time'] <= hi]
        write_srt(seed, folder/'source.machine.srt')
        write_json_atomic(folder/'ocr_boxes.json', evidence)
        w.update(machine_cues=len(seed), boxes=len(evidence),
                 seed_sha256=digest(folder/'source.machine.srt'), boxes_sha256=digest(folder/'ocr_boxes.json'))
    write_json_atomic(root/MANIFEST, {'version': VERSION, 'raw_sha256': raw_hash, 'duration_ms': duration_ms,
                                      'halo_ms': HALO_MS, 'windows': windows})
    return windows


def load_plan(root):
    root = Path(root)
    manifest = json.loads((root/MANIFEST).read_text())
    windows = manifest['windows']
    if manifest.get('version') != VERSION or not 0 < len(windows) <= MAX_WINDOWS:
        raise ValueError('OCR 分窗清单版本或大小无效')
    end = 0
    for i, w in enumerate(windows):
        folder = root / f'window-{i:03d}'
        if (w['index'] != i or w['lo_ms'] != end or w['hi_ms'] <= end or
                digest(folder/'source.machine.srt') != w['seed_sha256'] or
                digest(folder/'ocr_boxes.json') != w['boxes_sha256']):
            raise ValueError(f'OCR 第 {i+1} 段输入发生变化或时间不连续，不能沿用精修')
        end = w['hi_ms']
    if end != manifest['duration_ms']:
        raise ValueError('OCR 分窗未覆盖视频尾部')
    return manifest


def stitch(windows, paths):
    """Clip away context; reunite identical text only at a real window seam."""
    if len(paths) != len(windows):
        raise ValueError('OCR 分段尚未全部完成')
    out = []
    previous_span = None
    for w, path in zip(windows, paths):
        seam, limit = w['lo_ms'], w['hi_ms']
        for cue in read_srt(path):
            raw_start, raw_end = ms(cue.start), ms(cue.end)
            start, end = max(seam, raw_start), min(limit, raw_end)
            if end <= start:
                continue
            if out and ms(out[-1].end) > start:
                raise ValueError(f'OCR 分段内仍有时间重叠：{start/1000:g} 秒')
            # Two people may genuinely say the same short word, e.g. 네 / 네,
            # exactly at the cut. A matching string alone is not duplicate evidence.
            crosses = previous_span and max(previous_span[0], raw_start) < min(previous_span[1], raw_end)
            if out and crosses and start == seam == ms(out[-1].end) and out[-1].text == cue.text:
                out[-1].end = end/1000
            else:
                out.append(SubtitleCue(len(out)+1, start/1000, end/1000, cue.text))
            previous_span = (raw_start, raw_end)
    return out


def check_final(root, out, raw_hash):
    """A raw SRT, partial run or an unrelated final file is not a glossary source."""
    root, out = Path(root).resolve(), Path(out).resolve()
    plan_data = load_plan(root)
    plan_hash = digest(root/MANIFEST)
    result = json.loads((out/'ocr_v3_layers.json').read_text())
    if (plan_data['raw_sha256'] != raw_hash or result.get('plan_sha256') != plan_hash or
            result.get('mode') != 'agent_windowed_layered_v3' or len(result['windows']) != len(plan_data['windows'])):
        raise ValueError('成品不属于这次原始 OCR 或未完成全部分段')
    segments, policies = [], set()
    name = 'source.v3.layered.srt'
    for w, log in zip(plan_data['windows'], result['windows']):
        rec = Path(log['receipt']).resolve()
        if (any(log.get(k) != v for k,v in w.items()) or rec.name != 'complete.json' or
                rec.parent.parent != root/'window-results'/f"window-{w['index']:03d}"):
            raise ValueError('分段成品位置或时间范围不符')
        info = json.loads(rec.read_bytes())
        key = info['input']
        if (len(key) != 3 or key[0] != plan_hash or key[-1] != w['index'] or
                digest(rec.parent/name) != info['outputs'][name]):
            raise ValueError('分段成品摘要不符')
        policies.add(key[1])
        segments.append(rec.parent/name)
    merged = stitch(plan_data['windows'], segments)
    final = out/name
    if (not merged or len(policies) != 1 or len(merged) != result['output_cues']
            or [(c.start,c.end,c.text) for c in merged] != [(c.start,c.end,c.text) for c in read_srt(final)]):
        raise ValueError('合并后的字幕与分段证据不一致')
    return {'raw_sha256':raw_hash, 'plan_sha256':plan_hash, 'source_sha256':digest(final),
            'window_count':len(segments), 'cue_count':len(merged), 'report':str(out/'ocr_v3_layers.json')}


def glossary_checkpoint(previous, candidate, final_dir):
    """Explicit user-selected screen source for glossary only, never a default mixed-media route.

    The ordinary source selector still requires scene evidence for mixed media. A
    user may separately request glossary on *this* frozen, completely refined OCR
    product. Never manufacture scene/voice coverage or mark a glossary approved.
    The caller must write the returned state into a new workspace.
    """
    if (not previous.get('ocr_raw') or not previous.get('internal_error') or previous.get('selected')
            or previous.get('translated') or previous.get('pending_question') or previous.get('glossary_review')):
        raise ValueError('只能从审核前失败、仍未选定原文的 OCR 任务另存恢复')
    root, out = Path(candidate['debug_dir']).resolve(), Path(final_dir).resolve()
    audited = json.loads((root/'candidate-review.json').read_bytes())
    raw = previous['ocr_raw']
    raw_path = Path(raw['directory']).resolve()/'tracks.json'
    if (digest(raw_path) != raw['tracks_sha256'] or Path(audited['raw_tracks']).resolve() != raw_path
            or audited['raw_sha256'] != raw['tracks_sha256']):
        raise ValueError('候选审核与旧任务 OCR 不是同一份，未恢复')
    proof = check_final(root, out, raw['tracks_sha256'])
    state = deepcopy(previous)
    state.pop('internal_error')
    state.pop('decision', None)
    state['consecutive_tool_errors'] = 0
    source = str(out/'source.v3.layered.srt')
    ident = f"ocr_{len(state['sources'])+1}"
    if ident in state['sources']:
        raise ValueError('原文版本标识冲突，未覆盖')
    state['sources'][ident] = {'kind':'ocr', 'path':source, 'trial':state.get('trial',{}),
                                'candidate_review':candidate, 'ocr_windows':proof}
    state.update(ocr_candidate_review=candidate, selected=ident, ocr_refined=ident)
    state['execution_policy'] = {**state.get('execution_policy',{}), 'reuse_existing_source':True,
        'preserve_existing_outputs':True, 'stop_at_glossary':True, 'source_sha256':proof['source_sha256']}
    state['events'] += [
        {'tool':'refine_screen_ocr','status':'done','reason':'分窗恢复：沿用相同原始 OCR 的候选审核，未重复下载或识别。',
         'result':{'candidate_review':candidate}},
        {'tool':'finalize_screen_ocr','status':'done','reason':'已逐段完成 V3 精修，校验分段回执并去除接缝重复。','result':proof},
        {'tool':'select_source','status':'done','reason':'按本轮授权以这份画面原文准备术语审核；这不是已听写全部对白的声明。',
         'result':{'selected':ident,'source_sha256':proof['source_sha256']}}]
    return state
