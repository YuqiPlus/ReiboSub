"""Durable, scoped receipts: human translation clues must be reviewed before re-asking."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def guidance(state, cue_id):
    return [row for row in state.get('translation_guidance', []) if row.get('cue_id') == cue_id]


def signature(state, cue_id):
    source = state.get('sources', {}).get(state.get('selected'), {})
    payload = {'cue_id': cue_id, 'source_id': state.get('selected'), 'source_sha256': sha(source['path']),
               'target_language': state.get('target_language', 'zh'), 'guidance': guidance(state, cue_id)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def completed(state, cue_id=None):
    for record in reversed(state.get('human_reply_reviews', [])):
        if cue_id is not None and record['cue_id'] != cue_id:
            continue
        if (record['signature'] == signature(state, record['cue_id'])
                and record['output_sha256'] == sha(state['translated'])):
            return record
    return None


def queue(state, cue_id, review_limit=2):
    if type(cue_id) is not int or not guidance(state, cue_id):
        raise ValueError('没有这条字幕已提交的译文线索，不能伪造用户回复')
    issues = state.get('verification', {}).get('issues', [])
    if not any(row.get('id') == cue_id for row in issues):
        raise ValueError('线索对应的字幕不在当前疑点中')
    allowed = state.get('execution_policy', {}).get('allowed_repair_cue_ids')
    if allowed is not None and cue_id not in allowed:
        raise ValueError('该条字幕不在本轮授权的局部复核范围内')
    existing = completed(state, cue_id)
    if existing:
        return existing
    state['pending_reply_review'] = {'cue_id': cue_id, 'signature': signature(state, cue_id),
                                     'input_sha256': sha(state['translated'])}
    # Preserve total tool history. One new human reply grants at most one extra
    # attempt if the ordinary budget is exhausted; it never resets counters.
    count = state.get('counts', {}).get('review_translation', 0)
    allowances = state.setdefault('recovery_allowances', {})
    allowances['review_translation'] = max(allowances.get('review_translation', 0), count + 1 - review_limit, 0)
    state.pop('reply_review_hold', None)
    return None


def assert_pending(state):
    pending = state['pending_reply_review']
    if (pending['signature'] != signature(state, pending['cue_id'])
            or pending['input_sha256'] != sha(state['translated'])):
        raise ValueError('回复后的复核输入发生变化；未重用旧结论或修改其他字幕')
    return pending


def _overlapping_window(window, cue):
    return (isinstance(window, (list, tuple)) and len(window) == 2
            and all(type(value) in (int, float) and math.isfinite(value) for value in window)
            and window[0] < window[1] and min(window[1], cue.end) > max(window[0], cue.start))


def source_context(state, cue_id):
    """Reuse recorded observations, clearly separated from verified original text."""
    from video_translate.subtitle.srt import read_srt
    source=state['sources'][state['selected']]
    cue=next(c for c in read_srt(Path(source['path'])) if c.index==cue_id)
    audio=[]
    for observation in state.get('audio_observations', []):
        window=observation.get('window')
        if not _overlapping_window(window,cue):continue
        audio.append({'kind':'local_asr_candidate','window':window,'cues':observation.get('cues', []),
                      'notice':'已有局部ASR候选，不是经过确认的听音真值。'})
    # review_audio stores per-cue candidates separately from transcribe_clip.
    # A padded audio window is not a timestamp for every word it contains.
    valid_sources={state['selected'],source.get('evidence_source_id',state['selected'])}-{None}
    scoped={}
    for row in state.get('evidence', {}).get(str(cue_id), []):
        engine=row.get('engine');window=row.get('window');text=row.get('text')
        if (engine not in {'whisper','qwen'} or row.get('source_id') not in valid_sources
                or not _overlapping_window(window,cue) or not isinstance(text,str) or not text.strip()):
            continue
        text=text.strip()
        key=(engine,tuple(window),text)
        scoped[key]={'kind':'cue_audio_review_candidate','engine':engine,'window':window,'text':text,
                     'notice':'已有局部重听候选；window是取音窗口，不是候选正文的逐字时间。可能包含邻条内容，不是已确认原文。'}
    visual=[]
    for observation in state.get('screen_observations', []):
        times=[f['time_seconds'] for f in observation.get('frames', []) if cue.start<=f['time_seconds']<=cue.end]
        if times:visual.append({'kind':'recorded_visual_observation','time_seconds':times,'summary_zh':observation.get('summary_zh'),
                                'notice':'已有视觉模型摘要，不是本轮亲自看图，也不能据此补出未识别文字。'})
    return {'source_kind':source.get('kind'),'cue_id':cue_id,'start':cue.start,'end':cue.end,
            'local_asr_candidates':audio[-4:]+list(scoped.values())[-4:],'recorded_visual_observations':visual[-4:]}


def collect_evidence(runtime, ids, screen_ids):
    """Only inspect authorized cues. Reuse successful observations across retries."""
    from uuid import uuid4
    from video_translate.agent import screen_cue_review, mixed_source
    from video_translate.jobs.models import JobCancelled
    from video_translate.subtitle.srt import read_srt
    s=runtime.state
    source=runtime.selected()
    duration=s.get('probe',{}).get('duration')
    media=s.get('media')
    if not media or not Path(media).is_file() or not isinstance(duration,(int,float)) or duration<=0:
        return None
    cues={c.index:c for c in read_srt(Path(source['path']))}
    overlays=set(mixed_source.overlay_only_ids(cues.values())) | set(screen_ids)
    readings=s.setdefault('translation_frame_readings',{})
    digest=sha(source['path'])
    evidence=[]
    for i in ids:
        cue=cues[i]
        context=source_context(s,i)
        errors={}
        confirmed=any(row.get('preferred_zh') for row in guidance(s,i))
        if (i in overlays or source.get('kind') in {'ocr','mixed'}) and hasattr(runtime.app,'ocr_preview_frame'):
            key=f'{digest}:{i}'
            try:
                if key not in readings:
                    readings[key]=screen_cue_review.read_for_translation(cue,media,duration,
                        runtime.root/f'cue-frames-{i}-{uuid4().hex[:10]}',extract=runtime.app.ocr_preview_frame)
                    runtime.save()
                context['frame_readings']=readings[key]
            except JobCancelled:raise
            except (RuntimeError,OSError,ValueError,TypeError,KeyError) as exc:
                errors['frames']=type(exc).__name__
        if (not confirmed and i not in overlays and not context['local_asr_candidates']
                and 0<=cue.start<cue.end<=duration and cue.end-cue.start<=20
                and s.get('language') not in {None,'auto'} and hasattr(runtime.app,'start_job')):
            try:
                runtime.transcribe_clip({'start':max(0,cue.start-1),'end':min(duration,cue.end+1)})
                context['local_asr_candidates']=source_context(s,i)['local_asr_candidates']
                runtime.save()
            except JobCancelled:raise
            except (RuntimeError,OSError,ValueError,TypeError,KeyError) as exc:
                errors['audio']=type(exc).__name__
        if errors:context['unavailable']=errors
        evidence.append(context)
    return evidence[0] if len(evidence)==1 else {'cues':evidence}


def record(state, result):
    pending = state.get('pending_reply_review')
    if not pending:
        return None
    cue_id = pending['cue_id']
    if result.get('target_ids') != [cue_id] or result.get('translation_sha256') != pending['input_sha256']:
        raise ValueError('回复复核必须只处理收到线索的这一条字幕')
    row = next(row for row in result['decisions'] if row['id'] == cue_id)
    record = {**pending, 'outcome': 'unresolved' if cue_id in result.get('unresolved_ids', []) else row['action'],
              'guidance': guidance(state, cue_id), 'source': row['source'], 'before': row['before'], 'after': row['after'],
              'reason_zh': row['reason_zh'], 'independent_reason_zh': row['independent_review']['reason_zh'],
              'audit': result['audit'], 'output_sha256': result['output_sha256'], 'translated_srt': result['translated_srt']}
    state.setdefault('human_reply_reviews', []).append(record)
    state.pop('pending_reply_review', None)
    return record
