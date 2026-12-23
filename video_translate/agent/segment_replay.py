"""Opt-in replay of reviewed segment-routing evidence into a fresh Agent source.

Registrations are local operator artifacts, never request-supplied file paths.
This experiment deliberately does not auto-classify arbitrary new videos.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

from video_translate.agent.mixed_source import format_screen_text
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt
from video_translate.video_source import normalize_video_url


VERSION = 1
MAX_DURATION = 300
MAX_CUES = 120
_VISUAL_KINDS = {'album_card', 'dialogue_overlay', 'other_caption', 'letter'}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def registry_path(job_dir: Path, task_id: str) -> Path:
    if not re.fullmatch(r'[\w-]{1,180}', task_id):
        raise ValueError('分段重跑须使用已有的任务编号')
    return job_dir / 'segment_registry' / f'{task_id}.json'


def available(job_dir: Path, task: dict) -> bool:
    payload=task.get('payload')
    if task.get('workflow_status') != 'completed' or (isinstance(payload,dict) and payload.get('segmented_experiment')):
        return False
    try:
        return registry_path(job_dir, str(task.get('id') or '')).is_file()
    except (OSError, ValueError):
        return False


def _number(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('分段时间必须为有限数字')
    return float(value)


def _at(rows, index):
    if type(index) is not int or not 0 <= index < len(rows):
        raise ValueError('分段引用了不存在的证据条目')
    return rows[index]


def _bounded_file(raw, *, under: Path, digest: str, max_bytes: int) -> Path:
    if not isinstance(raw,str) or not raw.strip():raise ValueError('分段证据缺少文件')
    path=Path(raw).resolve()
    if not path.is_relative_to(under.resolve()) or not path.is_file() or path.stat().st_size>max_bytes:
        raise ValueError('分段证据缺失、越界或文件过大')
    if sha256(path)!=digest:
        raise ValueError('分段证据已变化，请重新核查，未启动实验任务')
    return path


def load(job_dir: Path, root: Path, task: dict, *, video: Path) -> tuple[dict, dict]:
    path=registry_path(job_dir,str(task['id']))
    if not available(job_dir,task) or path.stat().st_size>128_000:
        raise ValueError('此任务没有可复用的分段取证记录')
    plan=json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(plan,dict) or plan.get('version')!=VERSION or plan.get('original_task_id')!=task['id']
            or plan.get('source_generation')!=task.get('run_generation')
            or normalize_video_url(plan.get('url',''))!=normalize_video_url(task['url'])):
        raise ValueError('分段证据不是这个任务当前轮次的记录')
    duration=_number(plan.get('duration'))
    if not 0<duration<=MAX_DURATION:raise ValueError('分段重跑实验仅支持5分钟内已取证的视频')
    binding=plan.get('video',{})
    if str(video.resolve())!=binding.get('path') or sha256(video)!=binding.get('sha256'):
        raise ValueError('本地视频与原分段证据不一致，未沿用旧判断')
    loaded={}
    for key in ('ocr','vision','asr','audio_events'):
        spec=plan.get('evidence',{}).get(key,{})
        p=_bounded_file(spec.get('path'),under=root/'outputs',digest=spec.get('sha256'),max_bytes=4_000_000)
        loaded[key]=read_srt(p) if key=='ocr' else json.loads(p.read_text(encoding='utf-8'))
    if len(loaded['audio_events'].get('frames',[]))<1:
        raise ValueError('缺少本地音频事件记录')
    return plan,loaded


def resolve(plan, evidence):
    """Derive all content from indexed immutable evidence, not from the plan's prose."""
    rows=plan.get('select');duration=_number(plan['duration'])
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_CUES:
        raise ValueError('分段原文条数不符合实验限制')
    selected=[]
    for spec in rows:
        ref=spec.get('ref');index=spec.get('index');src_layer=spec.get('layer')
        if ref=='ocr':
            cue=_at(evidence['ocr'],index)
            text=spec.get('quote',cue.text)
            if not isinstance(text,str) or not text.strip() or text not in cue.text:
                raise ValueError('OCR片段必须引用已有原文')
            start,end=_number(spec.get('start',cue.start)),_number(spec.get('end',cue.end))
            if start<cue.start or end>cue.end or src_layer not in {'screen','speech'}:
                raise ValueError('OCR片段不得超出原有显示时间')
        elif ref=='vision':
            frame=_at(evidence['vision']['frames'],index)
            if frame.get('kind') not in _VISUAL_KINDS:
                raise ValueError('未确认的画面内容不能直接写进字幕')
            options={'screen','speech'} if frame['kind']=='dialogue_overlay' else {'screen'}
            if src_layer not in options:raise ValueError('视觉字幕来源类型与输出层冲突')
            text=frame['visible_text'];start,end=_number(spec.get('start')),_number(spec.get('end'))
            if not start<=_number(frame['time'])<end or end-start>12:
                raise ValueError('补查的画面字幕时段须包含取证帧，最多12秒')
        elif ref=='asr':
            if src_layer!='speech':raise ValueError('音频识别不能当作画面文字')
            clip=_at(evidence['asr']['clips'],spec.get('clip'))
            segment=_at(clip['segments'],index)
            text=segment['text'];start,end=_number(segment['start']),_number(segment['end'])
            if 'words' in spec:
                begin,limit=spec['words']; words=segment.get('words',[])
                if type(begin) is not int or type(limit) is not int or not 0<=begin<limit<=len(words):
                    raise ValueError('ASR词段范围无效')
                fragment=words[begin:limit];text=' '.join(w['text'].strip() for w in fragment)
                start,end=_number(fragment[0]['start']),_number(fragment[-1]['end'])
            # A measured scene boundary can trim duration, never extend speech.
            start=max(start,_number(spec.get('not_before',start)))
            end=min(end,_number(spec.get('not_after',end)))
        else:raise ValueError('分段原文引用了未知的证据种类')
        if not isinstance(text,str) or not 0<len(text.strip())<=550 or not 0<=start<end<=duration or end-start>18:
            raise ValueError('分段正文或时间范围无效')
        selected.append((start,end,format_screen_text(text) if src_layer=='screen' else text.strip(),src_layer,spec))
    selected.sort(key=lambda item:(item[0],item[1]))
    if any(a[1]>b[0] for a,b in zip(selected,selected[1:])):
        raise ValueError('分段实验底本含重叠，请先确认各区间归属，不自动截断')
    return selected


def build(plan, evidence, workspace: Path):
    rows=resolve(plan,evidence)
    workspace.mkdir(parents=True,exist_ok=False)
    path=workspace/'source.segmented.srt'
    write_srt([SubtitleCue(i,lo,hi,text) for i,(lo,hi,text,_,_) in enumerate(rows,1)],path)
    screen_ids=[i for i,row in enumerate(rows,1) if row[3]=='screen']
    report={'version':VERSION,'source_sha256':sha256(path),'original_task_id':plan['original_task_id'],
            'cue_count':len(rows),'screen_cue_ids':screen_ids,'speech_count':len(rows)-len(screen_ids),
            'uncertain_spans':plan.get('uncertain_spans',[]),'decisions':plan.get('decisions',[]),
            'selected':[{'id':i,'start':row[0],'end':row[1],'layer':row[3],'evidence_ref':row[4]} for i,row in enumerate(rows,1)]}
    audit=workspace/'segment-decisions.json'
    with audit.open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=False,indent=2)
    return path,audit,report
