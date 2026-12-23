"""Local audio quality policy for new speech-only autonomous tasks."""
from __future__ import annotations

import hashlib
from dataclasses import replace
import math
import os
from pathlib import Path
import re

VERSION = 1
MAX_CROP_SECONDS = 18
MAX_BATCH_SECONDS = 30
MAX_REVIEW_CUES = 3


def repair_tiny_seams(cues, duration, *, tolerance=.050):
    """Only repair millisecond-scale boundary drift; never discard recognized text."""
    if not cues or type(duration) not in (float,int) or not math.isfinite(duration) or duration<=0:
        raise ValueError('本地语音结果为空或缺少有效时长。')
    # Floor the upper edge to an SRT millisecond so serialization cannot
    # round past the end of the media.
    limit=math.floor(duration*1000)/1000
    fixed=[]
    for cue in cues:
        a,b=cue.start,cue.end
        if (not math.isfinite(a) or not math.isfinite(b) or a < -tolerance
                or b > limit+tolerance or b <= a or not cue.text.strip()):
            raise ValueError(f'第{cue.index}条语音字幕超出可安全校正的时间范围。')
        cue=replace(cue,start=max(0,a),end=min(limit,b))
        if fixed and fixed[-1].end>cue.start:
            prev=fixed[-1]
            if prev.end-cue.start>tolerance+1e-8:
                raise ValueError(f'第{prev.index}、{cue.index}条重叠过多，不能自动移动合法对白。')
            seam=round((prev.end+cue.start)/2,3)
            if not prev.start<seam<cue.end:
                raise ValueError(f'第{cue.index}条校正后会变成零时长，未删除任何文字。')
            fixed[-1]=replace(prev,end=seam)
            cue=replace(cue,start=seam)
        if cue.end<=cue.start:
            raise ValueError(f'第{cue.index}条校正后会变成零时长，未删除任何文字。')
        fixed.append(cue)
    changes=[{'id':a.index,'before':[a.start,a.end],'after':[b.start,b.end]}
             for a,b in zip(cues,fixed) if (a.start,a.end)!=(b.start,b.end)]
    return fixed,changes


def enabled(state):
    from video_translate.agent import screen_source_policy
    if state.get("extraction_preference") in {"speech", "screen"}:
        return state["extraction_preference"] == "speech" and state.get("voice_source_policy_version") == VERSION
    return (state.get('voice_source_policy_version') == VERSION
            and screen_source_policy.enabled(state)
            and screen_source_policy.assessment(state)['status'] == 'not_seen_in_samples')


def caption_report(path, cues, duration):
    """Find rolling/out-of-bounds captions; never infer speech from silence gaps."""
    valid = [c for c in cues if math.isfinite(c.start) and math.isfinite(c.end)
             and 0 <= c.start < c.end and c.text.strip()]
    ordered = sorted(valid, key=lambda c:(c.start,c.end))
    overlaps = 0
    prior_end = 0.0
    for cue in ordered:
        overlaps += cue.start < prior_end - .15
        prior_end = max(prior_end,cue.end)
    out_of_range = (sum(c.end > duration+.75 for c in valid)
                    if type(duration) in (int,float) and 0<duration and math.isfinite(duration) else 0)
    reasons = []
    if not valid or len(valid) != len(cues):
        reasons.append('存在空字幕、倒序或无效时间')
    if overlaps >= max(2,math.ceil((len(valid)-1)*.20)):
        reasons.append('大量字幕相互重叠，疑似滚动自动字幕')
    if out_of_range:
        reasons.append('字幕时间超过视频范围')
    return {'sha256':digest(path),'cue_count':len(cues),'overlaps':overlaps,'out_of_range':out_of_range,
            'needs_local_asr':bool(reasons),'reasons':reasons}


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def auto_caption_block(state, name, args=None):
    if not enabled(state) or name not in {'select_source','glossary','translate','finish'}:
        return None
    ident=(args or {}).get('source_id') if name=='select_source' else state.get('selected')
    source=state.get('sources',{}).get(ident,{})
    if source.get('kind')!='captions' or source.get('manual'):
        return None
    report=source.get('voice_caption_quality')
    if not report:
        return '现成自动字幕尚未经结构检查，不能直接使用。'
    if report['needs_local_asr']:
        return '自动字幕时间轴不可靠，保留作为参考；请使用本地 Whisper 重建原文，再复核疑句。'
    try:
        unchanged=digest(source['path'])==report['sha256']
    except (OSError,KeyError):
        unchanged=False
    if not unchanged:
        return '自动字幕在检查后发生变化，不能沿用旧检查。'
    return None


def risky_cues(metadata, cues, language):
    """A small ranked shortlist, not a claim that other words are correct."""
    rows={x['index']:x for x in metadata.get('cues',[])}
    results=[]
    for cue in cues:
        if not .40 <= cue.end-cue.start <= MAX_CROP_SECONDS:
            continue
        row=rows.get(cue.index,{})
        p=row.get('minimum_probability')
        avg=row.get('average_probability')
        if type(p) not in (int,float) or p>=.64:
            continue
        sensitive=(bool(re.search(r'\d|[A-Z]{2,}|[가-힣]{2,5}\s*(?:님|씨|오빠|언니|감독)|(?:^|\s)(?:안|못)\s',cue.text))
                   if language=='korean' else bool(re.search(r'\d|[A-Z]{2,}',cue.text)))
        score=(1-p)+(.45 if sensitive else 0)+(.2 if type(avg) in (float,int) and avg<.75 else 0)
        results.append({'id':cue.index,'start':cue.start,'end':cue.end,'text':cue.text[:180],
                        'minimum_probability':p,'reason':'重要词或专名的识别置信度偏低' if sensitive else '语音识别置信度偏低',
                        '_score':score})
    results.sort(key=lambda x:(-x['_score'],x['id']))
    return [{k:v for k,v in row.items() if k!='_score'} for row in results[:6]]


def review_windows(state, ids):
    rows={c['index']:c for c in state.get('inspection',{}).get('cues',[])}
    duration=state.get('voice_media_duration') or state.get('probe',{}).get('duration')
    if type(duration) not in (int,float) or not 0<duration<=3601:
        raise ValueError('没有有效的本地音频时长，不能重听')
    if (not isinstance(ids,list) or not 1<=len(ids)<=MAX_REVIEW_CUES or
            any(type(i) is not int or i not in rows for i in ids) or len(set(ids))!=len(ids)):
        raise ValueError('只允许重听1到3条实际存在的字幕')
    windows=[]
    for ident in ids:
        row=rows[ident]
        start,end=max(0,row['start']),min(duration,row['end'])
        if not .30<=end-start<=MAX_CROP_SECONDS:
            raise ValueError('单条重听区间须为0.3到18秒')
        windows.append((ident,round(start,3),round(end,3)))
    if sum(end-start for _,start,end in windows)>MAX_BATCH_SECONDS:
        raise ValueError('一批局部重听合计最多30秒')
    return windows


def qwen_environment(project_python, root):
    """No downloads or automatic switch to a hosted ASR."""
    python=Path(os.getenv('REIBOSUB_QWEN_PYTHON') or (Path(project_python).parent.parent.parent/'reibosub-asr3/bin/python'))
    weights=Path(os.getenv('REIBOSUB_QWEN_MODEL') or (Path(root)/'models/asr3/Qwen3-ASR-1.7B'))
    if not python.is_file() or not (weights/'config.json').is_file():
        return None
    device=os.getenv('REIBOSUB_QWEN_DEVICE','cpu').strip()
    if device!='cpu' and not re.fullmatch(r'cuda(?::[0-9]+)?',device):
        raise ValueError('REIBOSUB_QWEN_DEVICE 必须是 cpu 或 cuda:N')
    return python,weights,device


def applied_review_ids(state):
    selected=state.get('selected')
    original=state.get('sources',{}).get(selected,{}).get('evidence_source_id',selected)
    return {i for receipt in state.get('local_voice_reviews',[])
            if receipt['source_id'] in {selected,original} for i in receipt['cue_ids']}


def glossary_needs_recheck(state):
    if (not enabled(state) or state.get('language')!='korean' or state.get('execution_policy',{}).get('stop_at_glossary')
            or state.get('sources',{}).get(state.get('selected'),{}).get('kind')!='asr'):
        return False
    risky={x['id'] for x in state.get('inspection',{}).get('voice_risk_cues',[])}
    return bool(risky and not (risky & applied_review_ids(state)))


def word_timeline_valid(state):
    if not enabled(state):
        return False
    source=state.get('sources',{}).get(state.get('selected'),{})
    expected=source.get('word_timeline_sha256')
    try:
        return bool(expected and source.get('kind')=='asr' and digest(source['path'])==expected)
    except (OSError,KeyError):
        return False


def use_continuous_primary(state):
    """Use the fuller local pass only for short recordings with a broken reference."""
    duration=state.get('probe',{}).get('duration')
    return (enabled(state) and type(duration) in (int,float) and 0<duration<=180
            and any(row.get('voice_caption_quality',{}).get('needs_local_asr')
                    for row in state.get('sources',{}).values()))


def glossary_context(state):
    """Text-only phonetic clues for review; never turn alternatives into approvals."""
    ids=applied_review_ids(state)
    selected=state.get('selected')
    original=state.get('sources',{}).get(selected,{}).get('evidence_source_id',selected)
    result=[]
    for row in state.get('inspection',{}).get('cues',[]):
        ident=row['index']
        if ident not in ids:
            continue
        results={x['engine']:x['text'][:180] for x in state.get('evidence',{}).get(str(ident),[])
                 if x.get('source_id') in {selected,original} and x.get('engine') in {'whisper','qwen'} and x.get('audio_sha256')}
        if results:
            result.append({'cue_id':ident,'source':row['text'][:180],'local_readings':results})
    return result[:8]
