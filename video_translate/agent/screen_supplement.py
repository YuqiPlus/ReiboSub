"""A bounded, optional picture-text pass; it never supplies the dialogue track."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
from uuid import uuid4

from video_translate.agent import mixed_source, scene_sources
from video_translate.asr_review_web import write_json_atomic
from video_translate.jobs.models import JobCancelled
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt

BATCH_SIZE = 4
MAX_SAMPLES = 36
CLASSIFICATION_VERSION = 2
PROMPT = """只核查给定原帧中作者叠加的有意义配字，不翻译，不判断人声。
每张图后列出该帧实际在场的OCR文字，含归一化位置bbox。只返回原图上清晰可辨、确实属于作者配字的候选ID。
要保留标题、节目环节提示、解释、作者叠加的连线嘉宾身份等；同一标签里相邻的姓名/国家等词块可一并选择。
不要选择台标、实物胸牌、背景布景、衣服上的字、固定水印、歌词、普通逐句对白字幕或不完整乱码。
有光标、半句正在输入、句子尾部截断、或在固定对话框连续滚动的文字，是实时转录或现场译字幕。
这是对白参考，不是独立配字：放入reference_ids，即便标框看起来像节目卡。普通内嵌对白也不是本工具要增补的配字。
只有带独立信息（离开画面对白仍有用）的卡片或标签放入ids。不要把普通对白整句、末尾半句或它的词块放入ids。
只在图片中确实能读到候选的文字时选它；不改字、不补不存在的字。跨帧不要引用别帧的候选。
不确定可以不选。返回JSON {"keep":[{"frame":整数,"ids":[整数],"reference_ids":[整数]}]}，每张帧至多一个结果。"""


def enabled(state):
    from video_translate.agent import screen_source_policy
    return (screen_source_policy.enabled(state)
            and state.get("extraction_preference") != "screen"
            and state.get("sources", {}).get(state.get("ocr_refined"), {}).get("pipeline") != "hybrid23"
            and bool(state.get('scene_source_policy_version'))
            and not state.get('scene_reviews')
            and not state.get('execution_policy', {}).get('reuse_scene_evidence')
            and mixed_source.role_valid(state))


def voice_id(state):
    for key, row in state.get('sources', {}).items():
        if row.get('kind') == 'asr' and row.get('voice_engine') == 'whisper' and row.get('multilingual'):
            try:
                if mixed_source.sha(row['path']) == row.get('word_timeline_sha256'):
                    return key
            except (OSError, KeyError):
                continue
    return None


def source_valid(state, source):
    voice = voice_id(state)
    if voice is None:
        return False
    if source is state['sources'][voice]:
        return True
    proof = source.get('mixed_provenance', {})
    try:
        return (source.get('kind') == 'mixed' and proof.get('mode') == 'voice_with_screen_supplement'
                and proof.get('voice_source_id') == voice
                and proof.get('voice_sha256') == state['sources'][voice]['word_timeline_sha256']
                and mixed_source.sha(source['path']) == proof['output_sha256'])
    except (OSError, KeyError):
        return False


def _words(text):
    return re.sub(r'[\W_]+', '', text.casefold())


def _plausible_tracks(raw, duration, width, height):
    candidates = []
    for row in raw:
        if not isinstance(row, dict):
            continue
        ident, start, end, text = (row.get(k) for k in ('id', 'start', 'end', 'text'))
        box = scene_sources._shape(row)
        if (type(ident) is not int or type(start) not in (float, int) or type(end) not in (float, int)
                or not 0 <= start < end <= duration + .25 or end-start < .5 or not isinstance(text, str)
                or len(text) > 320 or not _words(text) or not box):
            continue
        confidence = float(row.get('average_confidence') or 0)
        if not math.isfinite(confidence) or confidence < .7:
            continue
        x0,y0,x1,y1 = box
        if (x1-x0)/width < .016 or (y1-y0)/height < .009:
            continue
        candidates.append({'id': ident, 'start': round(start,3), 'end': round(min(end,duration),3),
            'text': text.strip(), 'bbox': [round(v/side,4) for v,side in zip(box,(width,height,width,height))],
            'score': confidence + min(end-start, 5)*.14 + min(len(_words(text)), 40)*.025
                     + min((x1-x0)/width, .5)*2})
    return candidates


def sample_times(candidates, duration, anchors):
    # Favor new information in every part of the video, without paying for a
    # visual request per noisy track or asking the model to guess exact timing.
    times = set(round(t,3) for t in anchors if 0 <= t < duration)
    frequency = Counter(_words(r['text']) for r in candidates)
    bins = min(max(0, MAX_SAMPLES-len(times)), math.ceil(duration/75))
    for i in range(bins):
        lo,hi = duration*i/bins,duration*(i+1)/bins
        choices = []
        for r in candidates:
            time = (r['start']+r['end'])/2
            if lo<=time<hi and not any(r['start']<=t<=r['end'] for t in times):
                choices.append((r['score']-.27*math.log(frequency[_words(r['text'])]),time,-r['id']))
        if choices:
            times.add(round(max(choices)[1],3))
    return sorted(times)[:MAX_SAMPLES]


def validated_keeps(data, frames, *, references=None):
    if not isinstance(data, dict) or not isinstance(data.get('keep'), list) or len(data['keep'])>len(frames):
        raise ValueError('画面配字复核缺少有效的keep列表')
    seen, accepted = set(), {}
    for item in data['keep']:
        if not isinstance(item, dict) or type(item.get('frame')) is not int:
            raise ValueError('画面配字复核未引用原帧')
        frame = item['frame']
        if not 0 <= frame < len(frames) or frame in seen:
            raise ValueError('画面配字复核引用了未知或重复的帧')
        seen.add(frame)
        available = {r['id']:r for r in frames[frame]['candidates']}
        ids, reference_ids = item.get('ids'), item.get('reference_ids',[])
        for group in (ids,reference_ids):
            if (not isinstance(group, list) or len(group)>24
                    or any(type(i) is not int or i not in available for i in group)):
                raise ValueError('画面配字复核引用了不在该帧的OCR候选')
        if set(ids)&set(reference_ids):
            raise ValueError('同一文字不能同时是独立配字和对白参考')
        for i in ids:
            accepted[i] = {**available[i], 'role': 'caption', 'frame': frames[frame]['time']}
        if references is not None:
            for i in reference_ids:
                references[i]={**available[i],'role':'dialogue_reference','frame':frames[frame]['time']}
    return list(accepted.values())


def review(state, out, *, extract, request=None, check_cancel=lambda: None):
    from video_translate.agent import screen_cue_review
    from video_translate.translate.volcengine import _parse_json_content
    raw_path = Path(state['ocr_raw']['directory'])/'tracks.json'
    raw = raw_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != state['ocr_raw']['tracks_sha256']:
        raise ValueError('原始OCR证据已变化，不使用未核验的配字')
    duration = state['probe']['duration']
    first = state['frames'][0]
    candidates = _plausible_tracks(json.loads(raw), duration, first['width'], first['height'])
    anchors = state['screen_role_review']['reviewed_frame_times']
    times = sample_times(candidates, duration, anchors)
    selected, references, failures, reviewed_times = {}, {}, [], []
    engine = request or (lambda content: screen_cue_review._request(content,timeout_seconds=30))
    for start in range(0,len(times),BATCH_SIZE):
        check_cancel()
        content = [{'type':'text','text':PROMPT}]
        frames = []
        for time in times[start:start+BATCH_SIZE]:
            try:
                image = extract({'input_video':state['media'],'time_seconds':time,'analyze_ocr':False})
            except (ValueError, OSError, RuntimeError):
                failures.append({'time':time,'stage':'frame'})
                continue
            actual = image['time_seconds']
            if abs(actual-time)>.2:
                failures.append({'time':time,'stage':'frame_seek'})
                continue
            rows = sorted((r for r in candidates if r['start']-.08<=actual<=r['end']+.08),
                          key=lambda r:(-r['score'],r['id']))[:24]
            if not rows:
                continue
            item = {'frame':len(frames),'time':actual,'candidates':rows}
            frames.append(item)
            content += [{'type':'image_url','image_url':{'url':image['image_data_url']}},
                        {'type':'text','text':json.dumps(item,ensure_ascii=False)}]
        if not frames:
            continue
        try:
            raw_response, model = engine(content)
            batch_references={}
            kept = validated_keeps(_parse_json_content(raw_response), frames,references=batch_references)
        except (ValueError, OSError, RuntimeError):
            failures.append({'times':[f['time'] for f in frames],'stage':'visual_review'})
            write_json_atomic(out/f'batch-{start:02d}.json',{'frames':frames,'status':'unverified'})
            if len(failures)>=3:
                break  # Optional visual trouble must not hold up sound or glossary.
            continue
        selected.update((row['id'],row) for row in kept)
        references.update(batch_references)
        reviewed_times.extend(f['time'] for f in frames)
        write_json_atomic(out/f'batch-{start:02d}.json',{'frames':frames,'model':model,'keep':kept,
                                                        'dialogue_references':list(batch_references.values())})
    return {'status':'partial' if failures else 'sampled', 'planned_times':times, 'sampled_times':reviewed_times,
            'kept':[row for ident,row in selected.items() if ident not in references],
            'dialogue_references':list(references.values()),'failures':failures,
            'tracks_sha256':state['ocr_raw']['tracks_sha256']}


def assemble(voice, kept):
    """Overlay labels, preserving every spoken cue's original text and timing."""
    visual, _ = scene_sources.compose(kept)
    rows, screen_only = [], []
    for cue in visual:
        cursor = cue.start
        for line in voice:
            if line.end <= cue.start:
                continue
            if line.start >= cue.end:
                break
            if line.start-cursor >= .15:
                screen_only.append((cursor,line.start,cue.text))
            cursor = max(cursor,line.end)
        if cue.end-cursor>=.15:
            screen_only.append((cursor,cue.end,cue.text))
    for line in voice:
        active = max(visual, key=lambda c:scene_sources._overlap(c.start,c.end,line.start,line.end), default=None)
        overlap = scene_sources._overlap(active.start,active.end,line.start,line.end) if active else 0
        text = active.text+'\n'+line.text if active and overlap>=min(.2,(line.end-line.start)/2) else line.text
        rows.append((line.start,line.end,text,False))
    rows += [(start,end,text,True) for start,end,text in screen_only]
    rows.sort()
    return ([SubtitleCue(i,a,b,text) for i,(a,b,text,_) in enumerate(rows,1)],
            [i for i,(*_,screen) in enumerate(rows,1) if screen])


def build(state, root, *, extract, request=None, check_cancel=lambda: None):
    ident = voice_id(state)
    if not ident:
        raise ValueError('需要有效的本地语音时间轴才能补配字')
    voice = state['sources'][ident]
    out = Path(root)/f'screen-supplement-{uuid4().hex[:12]}'
    out.mkdir()
    try:
        report = review(state,out,extract=extract,request=request,check_cancel=check_cancel)
    except JobCancelled:
        raise
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        report = {'status':'unavailable','error_kind':type(exc).__name__,'kept':[]}
    check_cancel()
    report_path = out/'review.json'
    write_json_atomic(report_path,report)
    notice = {'status':report['status'],'confirmed_tracks':len(report['kept']),'report':str(report_path),
              'dialogue_reference_tracks':len(report.get('dialogue_references',[])),
              'classification_version':CLASSIFICATION_VERSION}
    if not report['kept']:
        return notice, None, None
    cues, ids = assemble(read_srt(Path(voice['path'])),report['kept'])
    output = out/'source.mixed.srt'
    write_srt(cues,output)
    proof = {'mode':'voice_with_screen_supplement','voice_source_id':ident,
             'voice_sha256':voice['word_timeline_sha256'],'output_sha256':mixed_source.sha(output),
             'screen_cue_ids':ids,'raw_ocr_sha256':report['tracks_sha256']}
    return notice, output, proof
