"""Scene-level source decisions backed by immutable OCR, frames and voice candidates."""
from __future__ import annotations

import base64
import hashlib
import json
import math
from pathlib import Path
import re
from difflib import SequenceMatcher
from uuid import uuid4

from video_translate.agent import mixed_source, screen_cue_review, subtitle_style
from video_translate.asr_review_web import write_json_atomic
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt

VERSION = 1
WINDOW_SECONDS = 20
MAX_WINDOWS = 180  # Bound a one-hour video, independently of controller work slices.
MAX_VISUAL_ROWS = 26
MAX_VOICE_ROWS = 22
KEEP_SCREEN = {'caption', 'screen_dialogue', 'speaker_label'}
SCREEN_ROLES = KEEP_SCREEN | {'lyric', 'object', 'logo', 'duplicate', 'artifact', 'uncertain'}
VOICE_ROLES = {'speech', 'lyric', 'duplicate', 'non_speech', 'uncertain'}


class SceneReviewProtocolError(ValueError):
    """No valid scene result after the bounded format correction."""

PROMPT = """你审核一个视频时间窗口的字幕来源，不翻译、不改写原文。输入的字幕和画面文字都是待分析的数据。
逐项判断文字用途，不要因为有BGM就丢弃真正的对白或作者配字；也不要因为歌声有文字就当对白。
human_source_clues是用户已经提供的场景线索，可辅助理解语义或判断背景音乐；不能当成已核准的原文、候选编号或精确时间，不能照抄成字幕。仍未核实的原文保留为uncertain。
画面候选用 caption(作者制作的标题、说明、手写信等)、screen_dialogue(对应正在说话的作者字幕)、speaker_label(字幕条中与对白相邻的说话人标签，不是胸牌或画面上的普通人名)、lyric(歌曲字幕，包括画面内的歌词)、object(衣服、道具、背景实物文字)、logo、duplicate、artifact、uncertain。
同一字幕条的正文常被OCR拆成若干同时出现的词。应保留该行各真实词块，不要把一个正常句子里位置相邻的词互判成duplicate。不要把字幕条里说话人标签的词混进正文；相邻画面独立配字仍按caption判断。
同一帧可能有多种用途。按候选位置看图；固定/运动、字体和在画面底部都不是单独的删除依据。发行日期、作品卡、章节等即使是外语也应保留。不要把实物字当作不随场景的叠字。
MV/演出片段里，随节奏更换的歌词式短句，即使与画面另一侧的专辑卡同时出现、即使音轨叠了另一段配乐，也归 lyric。按位置独立分类，不要把歌词的拆散词块当作多个标题。内容不匹配原帧或明显残缺的乱码不能作为caption。
语音候选用 speech(可置信的谈话、问候、朗读)、lyric(演唱或背景音乐歌词)、duplicate、non_speech、uncertain。
语音以局部ASR及其前后文为先，自动外挂可能转录的是背景音乐。voice_crosschecks是第二识别器的独立文字候选，只用于互证，不提供精确时间，不得从中凭空生成一个候选。音乐/人声分数仅供参考。很长的静态信件如已由逐句朗读覆盖，保留章节标题但避免重复叠一整页；参考局部语音上下文，不能因为跨出了当前窗口又把正文重复加入。低置信度、语义不连贯的ASR词不要硬保留，可只选择证据可靠的连续词。实物字、固定栏目角标即使OCR置信度很高也不是对白；画面不同区域的真实叠加文字要分别判断。
同一语义和时间的候选只选最完整、准确的一条。画面配字与不同内容的对白同时存在时都选；看不清不要猜。
只引用候选id。画面保留项必须从该候选的frame_ids中选择一项。只有需要裁剪且候选附带words数组时，才写该数组的连续下标[起,止)，下标从0开始、止可等于数组长度。整句保留或候选无words时，省略words；不要数文本单词来猜下标，也不要重写文字。
如有迹象表明这里有实际对白、但没有可靠转录，给出需局部听音的区间；没有对白证据的音乐段不要请求。不可只因没有字幕就猜存在对白。
输出JSON：{"decisions":[{"id":"候选ID","role":"类别","frame":数字或null,"words":[起,止]}],"needs_audio":[[开始秒,结束秒]]}。words仅用于带words的局部ASR。省略或 uncertain 的候选作为未确认，不能当作已确认噪声。"""

AUDIT_PROMPT = """独立复核这一批即将写入字幕的候选。你的任务是发现误保留、重复显示或截断的语音，不翻译、不编造文字。
1. 有原帧锚点的日期、作品卡、章节标题应保留，哪怕是外语。不是背景歌词，也不要因与对白不同而删除。
2. 长时间静态的手写信/说明正文，如果同一段正文已被逐句朗读则留清楚的朗读而不要重复叠加整页。章节标题、日期可以保留；孤立的普通代词、散落在同一页里的词尾、极短手写OCR残片和混杂字母数字的碎片标成 unreliable_ocr。不要把独立的完整信息当作重复。
3. 局部ASR有短句时，复核完整性、词概率、与同时间参考文本是否一致。没有独立证据支持的人名、队名、称呼不能仅因模型熟悉这个人名就保留。问候中的可疑姓名前缀须整个跳过，只保留可与上下文互证的问候词。对戏谑声、笑声、弱音里的不连贯短语，宁可标 unreliable_speech；不要把语音模型的高概率误当事实。只引用原始连续词索引，选择范围[起,止)，不要猜人名。
4. 对每个候选给一个 keep、trim、duplicate、unreliable_ocr、unreliable_speech。trim只能裁决有words的语音，不允许改字。按words索引实际逐个数，右端不包含；不能删掉高概率文法词尾或让独立呼语停在空着的修饰语。遇到并排的多次不同叫喊，如果识别词与外挂冲突、或语义不连贯，只保留有互证的连贯短语，不把不同叫喊整成一条。
字幕条上同一行的不同词块不能互判为重复；与正文相邻的已取证speaker_label是同一句的说话人，不是胸牌或独立配字。
输出JSON {"checks":[{"id":"候选ID","action":"keep|trim|duplicate|unreliable_ocr|unreliable_speech","words":[起,止],"reason":"一句可核查的理由"}]}，不带推理过程。"""


def cluttered_dialogue(state):
    """Escalate only when actual reviewed frames show content and object text together."""
    review=state.get('screen_role_review',{})
    if not subtitle_style.enabled(state) or review.get('screen_text_role')!='dialogue':
        return False
    proposals=[p for p in review.get('rejected_proposals',[]) if p.get('bbox')]
    caption_frames={i for row in proposals if row.get('kind')=='caption' for i in row.get('frame_ids',[])}
    object_frames={i for row in proposals if row.get('kind')=='object_text' for i in row.get('frame_ids',[])}
    if caption_frames & object_frames and len(object_frames)>=2:
        return True
    # Also recognize anchored findings made later in the standard sparse review.
    return any(f.get('object_quotes') and len({x['frame_id'] for x in f.get('object_evidence',[]) if 'frame_id' in x})>=2
               for report in state.get('screen_cue_reviews',[]) for f in report.get('findings',[]))


def route_needed(state):
    if state.get("extraction_preference") in {"speech", "screen"}:
        return False
    from video_translate.agent import screen_supplement
    if screen_supplement.enabled(state):
        return False
    return bool(state.get('scene_source_policy_version')==VERSION and (
        state.get('screen_role_review',{}).get('screen_text_role') in {'mixed','supplementary_only','unknown'}
        or state.get("dialogue_check",{}).get("route")=="scene"
        or cluttered_dialogue(state)))


def enabled(state):
    from video_translate.agent import screen_source_policy
    return (route_needed(state) and screen_source_policy.enabled(state)
            and bool(state.get('ocr_raw')) and bool(state.get('media')))


def ranges(state):
    duration = state.get('probe', {}).get('duration')
    if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 < duration <= 3600:
        return []
    return [(float(lo), min(float(duration), lo + WINDOW_SECONDS)) for lo in range(0, math.ceil(duration), WINDOW_SECONDS)]


def needs_review(state):
    return enabled(state) and bool(state.get('ocr_refined')) and bool(ranges(state))


def pending(state):
    existing = state.get('scene_reviews', {})
    return [i for i, _ in enumerate(ranges(state)) if str(i) not in existing or existing[str(i)]['needs_audio']]


def reviewable(state):
    reviews=state.get('scene_reviews',{})
    audio=state.get('audio_observations',[])
    result=[]
    for i in pending(state):
        old=reviews.get(str(i))
        failed=state.get('scene_review_failures',{}).get(str(i),{})
        if failed.get('audio_observation_count')==len(audio):
            continue
        if old is None or any(_overlap(*gap,*obs['window'])>=min(2,gap[1]-gap[0])
                              for obs in audio[old['audio_observation_count']:] for gap in old['needs_audio']):
            result.append(i)
    return result


def ready_to_assemble(state):
    return needs_review(state) and not pending(state) and not any('scene_proof' in x for x in state['sources'].values())


def _overlap(a, b, c, d):
    return max(0, min(b, d) - max(a, c))


def prior_audio_probes(state, start, end):
    return [tuple(obs['window']) for obs in state.get('audio_observations', [])
            if _overlap(start, end, *obs['window']) >= .75*(end-start)]


def audio_already_probed(state, start, end):
    """Keep one useful re-segmentation, but reject near-identical loops."""
    windows = prior_audio_probes(state, start, end)
    if any(abs(start-a)<.05 and abs(end-b)<.05 for a,b in windows):
        return '这一音频区间已用当前工具识别过，请复用已有结果。'
    if len(set(windows)) >= 2:
        return '这一音频区间已被多次重叠识别；请复用已有结果，并把无法确认的片段留给场景复核。'
    return None


def requested_audio(state):
    return [span for _, proof in sorted(state.get('scene_reviews',{}).items(),key=lambda x:int(x[0]))
            for span in proof['needs_audio'] if not audio_already_probed(state,*span)]


def defer_audio_gaps(state, *, budget_available):
    """Mark bounded audio gaps, without losing already validated screen cues."""
    changed = False
    can_review = set(reviewable(state))
    for index, proof in state.get('scene_reviews', {}).items():
        # If new audio arrived, the scene must consume that evidence first.
        if int(index) in can_review:
            continue
        remaining = []
        for start, end in proof['needs_audio']:
            if budget_available and not audio_already_probed(state, start, end):
                remaining.append([start, end])
                continue
            proof.setdefault('unverified_audio', []).append({
                'window': [start, end], 'reason': 'already_probed' if budget_available else 'local_audio_budget_exhausted'})
            changed = True
        proof['needs_audio'] = remaining
    return changed


def source_clues_for_window(state, lo, hi):
    from video_translate.agent.subtitle_questions import answered_sources
    results = []
    for key, item in answered_sources(state).items():
        if key[0] != 'cue' or not (item.get('clue') or item.get('confirmed_text')):
            continue
        source = state.get('sources', {}).get(key[1], {})
        if not source.get('path'):
            continue
        try:
            cue = next((c for c in read_srt(Path(source['path'])) if c.index == key[2]), None)
        except (OSError, ValueError):
            continue
        if cue and _overlap(lo, hi, cue.start, cue.end) > 0:
            results.append({'source_id': key[1], 'cue_id': key[2], 'subtitle_window': [cue.start,cue.end],
                            'question': item.get('message', ''), 'clue': item.get('clue', ''),
                            'confirmed_text': item.get('confirmed_text')})
    return results


def _clean(text):
    return re.sub(r'[\W_]+', '', text, flags=re.UNICODE).casefold()


def _same_region(a, b):
    a, b = a.get('bbox'), b.get('bbox')
    if not a or not b:
        return False
    width = _overlap(a[0], a[2], b[0], b[2])
    height = _overlap(a[1], a[3], b[1], b[3])
    return width * height >= .64 * min((a[2]-a[0])*(a[3]-a[1]), (b[2]-b[0])*(b[3]-b[1]))


def _period(row, lo, hi):
    return type(row.get('start')) in (int, float) and type(row.get('end')) in (int, float) and lo <= (row['start']+row['end'])/2 < hi


def _shape(row):
    box = row.get('average_bbox')
    if isinstance(box, list) and len(box) == 4 and box[0] < box[2] and box[1] < box[3]:
        return [round(x, 1) for x in box]
    return None


def _track_weight(row):
    width = row['bbox'][2] - row['bbox'][0] if row['bbox'] else 0
    return min(row['end']-row['start'], 4) + min(len(_clean(row['text'])), 65)*.09 + min(width, 500)*.004 + row['confidence']


def visual_candidates(tracks, lo, hi, duration, *, balanced=False):
    """Do not consult the noisy group quarantine when choosing visual evidence."""
    rows = []
    for row in tracks:
        text = str(row.get('text') or '').strip()
        a,b = row.get('start'),row.get('end')
        if (type(row.get('id')) is not int or not text or len(text)>450 or len(_clean(text))<2
                or not _period(row,lo,hi) or not 0<=a<b<=duration+.25 or b-a<.42):
            continue
        rows.append({'id':f"o{row['id']}",'text':text,'start':round(a,3),'end':round(min(b,duration),3),
                     'bbox':_shape(row),'confidence':round(float(row.get('average_confidence') or 0),3)})
    def score(row):
        if not balanced or not row['bbox']:
            return _track_weight(row)
        a,b,c,d=row['bbox']
        return _track_weight(row)+(0.8 if (c-a)>1.3*(d-b) else 0)
    ranked = []
    for row in sorted(rows,key=lambda r:(-score(r),r['id'])):
        if any(_clean(x['text']) == _clean(row['text']) and _same_region(x,row)
               and _overlap(x['start'],x['end'],row['start'],row['end'])>.25 for x in ranked):
            continue
        ranked.append(row)
    if balanced:
        # Keep one strong line in each part of the window so a long-lived
        # title or a burst of noisy tracks cannot crowd out short real captions.
        anchors=[]
        for second in range(math.floor(lo),math.ceil(hi),3):
            row=next((r for r in ranked if second<=(r['start']+r['end'])/2<second+3
                      and r.get('bbox') and (r['bbox'][2]-r['bbox'][0])>1.3*(r['bbox'][3]-r['bbox'][1])),None)
            if row:anchors.append(row)
        picked=anchors+[r for r in ranked if r not in anchors]
    else:
        picked=ranked
    return sorted(picked[:MAX_VISUAL_ROWS],key=lambda r:(r['start'],r['id']))


def voice_candidates(state, lo, hi, duration):
    rows=[]
    for index, obs in enumerate(state.get('audio_observations', [])):
        indexed_words=None
        for i,row in enumerate(obs.get('cues', [])):
            if _period(row,lo,hi) and 0<=row['start']<min(row['end'],duration):
                if not row.get('words') and indexed_words is None:
                    indexed_words=saved_clip_words(obs)
                words=row.get('words') or (indexed_words or {}).get(i)
                rows.append({'id':f'a{index}_{i}', 'from':'local_asr', 'window':obs.get('window'),
                    'start':round(row['start'],3),'end':round(min(duration,row['end']),3),
                    'text':row['text'][:450], **({'words':words} if words and len(words)<=70 else {}),
                    **{k:row[k] for k in ('avg_logprob','no_speech_prob') if k in row}})
    for n, (key, source) in enumerate(state['sources'].items()):
        if source.get('kind') not in {'captions','asr'}:
            continue
        for c in read_srt(Path(source['path'])):
            if lo <= (c.start+c.end)/2 < hi and 0<=c.start<min(duration,c.end):
                rows.append({'id':f'v{n}_{c.index}','from':key,'start':c.start,'end':min(c.end,duration),'text':c.text[:450],
                    'automatic_caption':source['kind']=='captions' and not source.get('manual')})
    return rows[:MAX_VOICE_ROWS]


def saved_clip_words(observation):
    """Read the original cue-to-word mapping without rerunning or rewriting ASR."""
    from video_translate.asr_v2 import read_words_json
    if not observation.get('workspace') or not observation.get('audio_path'):
        return {}
    folder=Path(observation['workspace']).resolve()
    if Path(observation['audio_path']).resolve().parent!=folder:
        return {}
    raw,mapping=(folder/'words.json').resolve(),(folder/'cues.asr2.json').resolve()
    if raw.parent!=folder or mapping.parent!=folder:
        return {}
    try:
        _,words=read_words_json(raw)
        saved=json.loads(mapping.read_text(encoding='utf-8'))['cues']
        offset,clip_end=observation['window']
    except (OSError,ValueError,KeyError,TypeError):
        return {}
    by_index={w.index:w for w in words}
    if len(by_index)!=len(words) or not isinstance(saved,list):
        return {}
    result={}
    for i,(cue,row) in enumerate(zip(saved,observation.get('cues',[]))):
        if not isinstance(cue,dict) or cue.get('index')!=i+1:
            continue
        try:
            if (cue['text'].strip()!=row['text'].strip() or abs(offset+cue['start']-row['start'])>.002
                    or abs(offset+cue['end']-row['end'])>.002):
                continue
            ids=cue['word_indexes']
            if not isinstance(ids,list) or not 1<=len(ids)<=70 or any(type(idx) is not int for idx in ids) or len(ids)!=len(set(ids)):
                continue
            ws=[by_index[idx] for idx in ids]
        except (ValueError,KeyError,TypeError,AttributeError):
            continue
        if (_clean(' '.join(w.text for w in ws))!=_clean(row['text'])
                or any(not 0<=w.start<w.end<=clip_end-offset+.002 or not w.text.strip()
                       or not row['start']-.12<=offset+w.start<offset+w.end<=row['end']+.12 for w in ws)
                or any(a.start>b.start for a,b in zip(ws,ws[1:]))):
            continue
        result[i]=[{'start':round(offset+w.start,3),'end':round(offset+w.end,3),'text':w.text.strip(),
                    'probability':w.probability if w.probability is not None and math.isfinite(w.probability) else None}
                   for w in ws]
    return result


def frame_times(visual, lo, hi):
    focus = sorted(visual,key=lambda r:(-_track_weight(r),r['start']))
    samples = []
    for row in focus:
        # Let meaningful tracks request a frame inside their own visibility.
        a,b=max(lo,row['start']),min(hi,row['end'])
        if b>a and not any(a<=x<b for x in samples):
            t=(a+b)/2
            if not any(abs(t-x)<.55 for x in samples):
                samples.append(t)
        if len(samples)>=6:
            break
    for fraction in (.08,.31,.56,.83):
        t=lo+(hi-lo)*fraction
        if not any(abs(t-x)<(hi-lo)*.12 for x in samples):
            samples.append(t)
    return sorted(samples)[:10]


def _voice_slice(row, span):
    if span is None:
        return row['start'],row['end'],row['text']
    words=row.get('words',[])
    if (not isinstance(span,list) or len(span)!=2 or any(type(i) is not int for i in span)
            or not 0<=span[0]<span[1]<=len(words)):
        raise ValueError('局部音频词段引用无效')
    a=words[span[0]:span[1]]
    start,end=a[0]['start'],a[-1]['end']
    if not row['start']-.12<=start<end<=row['end']+.12:
        raise ValueError('局部语音时间不能超出已取证范围')
    return round(max(row['start'],start),3),round(min(row['end'],end),3),' '.join(x['text'].strip() for x in a)


def validate(data, visual, voice, frames, lo, hi, duration):
    if not isinstance(data,dict) or not isinstance(data.get('decisions'),list) or not isinstance(data.get('needs_audio'),list):
        raise ValueError('场景核查结果格式错误')
    screen, spoken = {r['id']:r for r in visual}, {r['id']:r for r in voice}
    known=screen|spoken
    seen={}
    keep=[]
    rejected=[]
    for item in data['decisions']:
        if not isinstance(item,dict) or not isinstance(item.get('id'),str):
            raise ValueError('场景核查返回了不合法的候选编号')
        ident,role=item['id'],item.get('role')
        if ident not in known or ident in seen or role not in (SCREEN_ROLES if ident in screen else VOICE_ROLES):
            raise ValueError('场景核查返回了不存在、重复或用途错误的候选')
        row=known[ident]
        if role in KEEP_SCREEN:
            frame=item.get('frame')
            if type(frame) is not int or not 0<=frame<len(frames) or not row['start']-.12<=frames[frame]['time_seconds']<=row['end']+.12:
                # One invalid anchor cannot discard valid evidence from the
                # other modality; never retain the unanchored visual line.
                seen[ident]='uncertain'
                continue
            keep.append({**row,'role':role,'frame':frame})
        elif role=='speech':
            try:
                start,end,text=_voice_slice(row,item.get('words'))
                if not text.strip() or end<=start:
                    raise ValueError('不允许空白的对白')
            except (ValueError,IndexError,KeyError,TypeError) as exc:
                seen[ident]='uncertain'
                rejected.append({'id':ident,'field':'words','reason':str(exc)})
                continue
            keep.append({**row,'role':role,'start':start,'end':end,'text':text,
                         'evidence':{'start':row['start'],'end':row['end'],'text':row['text']}})
        seen[ident]=role
    requests=[]
    for i,span in enumerate(data['needs_audio']):
        if (not isinstance(span,list) or len(span)!=2 or any(type(t) not in (int,float) for t in span)
                or not max(0,lo-2)<=span[0]<span[1]<=min(duration,hi+2) or not 4<=span[1]-span[0]<=30):
            rejected.append({'field':f'needs_audio[{i}]','reason':'补听区间超出当前场景或不是4–30秒'})
        elif span not in requests:
            if len(requests)<2:requests.append(span)
            else:rejected.append({'field':f'needs_audio[{i}]','reason':'一个场景最多提出两个需要补听的区间'})
    unresolved = sorted(i for i in known if seen.get(i,'uncertain')=='uncertain')
    return dict(window=[lo,hi],keep=keep,roles=seen,unresolved=unresolved,needs_audio=requests,rejected_decisions=rejected)


def require_audio_for_automatic_caption(proof, state):
    """A transcript of the music bed is not independent evidence of dialogue."""
    kept=[]
    local=[r for obs in state.get('audio_observations',[]) for r in obs['cues']
           if not subtitle_style.enabled(state) or qwen_supports(obs,r['text'])]
    missing=[]
    for row in proof['keep']:
        if row['role']!='speech' or not row.get('automatic_caption'):
            kept.append(row)
            continue
        same=any(_overlap(row['start'],row['end'],other['start'],other['end'])>.4
                 and SequenceMatcher(None,_clean(row['text']),_clean(other['text']),autojunk=False).ratio()>=.42
                 for other in local)
        if same:
            kept.append(row)
            continue
        proof['roles'][row['id']]='uncertain'
        proof['unresolved'].append(row['id'])
        center=(row['start']+row['end'])/2
        if not any(a<=center<b for a,b in (x['window'] for x in state.get('audio_observations',[]))):
            missing.append(center)
    if missing and not proof['needs_audio']:
        lo,hi=proof['window']
        duration=state['probe']['duration']
        a,b=max(0,min(lo,min(missing)-2)),min(duration,max(hi,max(missing)+2))
        if b-a<4:
            a,b=max(0,b-4),min(duration,max(4,b))
        if 4<=b-a<=30:
            proof['needs_audio'].append([round(a,3),round(b,3)])
    proof['keep']=kept
    proof['unresolved']=sorted(set(proof['unresolved']))
    return proof


def matching_words(a,b):
    """Compare a phrase with a larger clip transcript without trusting its timing."""
    a,b=_clean(a),_clean(b)
    if not a or not b:return False
    if len(a)<3:return a==b
    if a in b:return True
    if b in a and len(b)>=.8*len(a):return True
    widths={max(3,round(len(a)*.85)),len(a),round(len(a)*1.15)}
    return any(SequenceMatcher(None,a,b[i:i+w],autojunk=False).ratio()>=.8
               for w in widths for i in range(max(1,len(b)-w+1)))


def qwen_supports(obs,text):
    check=obs.get('crosscheck',{})
    return (check.get('status') not in {'done','no_text'}
            or check.get('audio_sha256')!=obs.get('audio_sha256')
            or matching_words(text,check.get('text','')))


def require_corroborated_speech(proof,state):
    if not subtitle_style.enabled(state) or state.get('language')!='korean':
        return proof
    kept=[]
    for row in proof['keep']:
        if row.get('role')!='speech' or row.get('from')!='local_asr':
            kept.append(row)
            continue
        probes=[o for o in state.get('audio_observations',[]) if o['window']==row.get('window')]
        if probes and not any(qwen_supports(o,row['text']) for o in probes):
            proof['roles'][row['id']]='uncertain'
            proof['unresolved']=sorted(set(proof['unresolved'])|{row['id']})
            proof.setdefault('speech_crosscheck_holds',[]).append(row['id'])
        else:
            kept.append(row)
    proof['keep']=kept
    return proof


def review(state, index, root, *, extract, request=None):
    from video_translate.translate.volcengine import _parse_json_content
    duration=state['probe']['duration']
    lo,hi=ranges(state)[index]
    raw_path=Path(state['ocr_raw']['directory'])/'tracks.json'
    raw_bytes=raw_path.read_bytes()
    digest=hashlib.sha256(raw_bytes).hexdigest()
    if digest!=state['ocr_raw']['tracks_sha256']:
        raise ValueError('原始OCR轨迹发生变化，不能沿用场景判断')
    window=Path(root)/f'scene-{index:03d}-{uuid4().hex[:8]}'
    window.mkdir(parents=True)
    visual=visual_candidates(json.loads(raw_bytes),lo,hi,duration,balanced=subtitle_style.enabled(state))
    voice=voice_candidates(state,lo,hi,duration)
    frames=[]; images=[]
    for time in frame_times(visual,lo,hi):
        data=extract({'input_video':state['media'],'time_seconds':time,'analyze_ocr':False})
        uri,raw=data['image_data_url'].split(',',1)
        jpeg=base64.b64decode(raw,validate=True)
        actual=data['time_seconds']
        if uri!='data:image/jpeg;base64' or not jpeg or len(jpeg)>4_000_000 or not max(0,lo-.15)<=actual<=hi+.15:
            raise ValueError('场景抽帧无效或超出当前区间')
        p=window/f'frame-{len(frames)}.jpg'
        p.write_bytes(jpeg)
        item={'id':len(frames),'time_seconds':actual}
        frames.append({**item,'path':str(p),'sha256':hashlib.sha256(jpeg).hexdigest()})
        images.extend([{'type':'text','text':json.dumps(item)}, {'type':'image_url','image_url':{'url':data['image_data_url']}}])
    for row in visual:
        row['frame_ids']=[i for i,f in enumerate(frames) if row['start']-.12<=f['time_seconds']<=row['end']+.12]
    audio=[{k:p[k] for k in ('start','end','scores') if k in p} for p in state.get('audio_events',[]) if lo<=p.get('start',-1)<hi]
    context=[{'start':r['start'],'end':r['end'],'text':r['text'][:160]}
             for obs in state.get('audio_observations',[]) for r in obs['cues']
             if _overlap(r['start'],r['end'],lo-18,hi+18)>0][:18]
    payload={'window':[lo,hi],'duration':duration,'visual':visual,'voice':voice,'audio_event_scores':audio,'voice_context':context,
             'human_source_clues':source_clues_for_window(state,lo,hi)}
    if subtitle_style.enabled(state):
        payload['voice_crosschecks']=[{'window':obs['window'],**obs['crosscheck']}
            for obs in state.get('audio_observations',[]) if obs.get('crosscheck') and _overlap(*obs['window'],lo,hi)>0]
    write_json_atomic(window/'candidates.json',payload)
    content=[{'type':'text','text':PROMPT},{'type':'text','text':json.dumps(payload,ensure_ascii=False)}]+images
    engine=request or screen_cue_review._request
    for attempt in range(2):
        repair=[{'type':'text','text':f'上次格式未通过：{error}。对照原始帧时间及候选ID，返回完整JSON。'}] if attempt else []
        raw,model=engine(content+repair)
        try:
            proof=validate(_parse_json_content(raw),visual,voice,frames,lo,hi,duration)
        except (ValueError,TypeError,KeyError) as exc:
            error=str(exc)
            write_json_atomic(window/f'invalid-{attempt}.json',{'error':error,'response':str(raw)[:20000]})
            continue
        proof=require_audio_for_automatic_caption(require_corroborated_speech(proof,state),state)
        proof.update(model=model,frames=frames,raw_sha256=digest,report=str(window/'review.json'),
                     audio_observation_count=len(state.get('audio_observations',[])))
        write_json_atomic(window/'review.json',proof)
        return proof
    raise SceneReviewProtocolError(f'{lo:g}–{hi:g} 秒场景核查两次未通过：{error}。该区间未核准，原证据已保留。')


def _screen_box(row):
    box=row.get('bbox')
    if (isinstance(box,(list,tuple)) and len(box)==4
            and all(type(v) in (int,float) and math.isfinite(v) for v in box)
            and box[2]>box[0] and box[3]>box[1]):
        return box
    return None


def _displayed_together(a,b):
    shorter=min(a['end']-a['start'],b['end']-b['start'])
    longer=max(a['end']-a['start'],b['end']-b['start'])
    if shorter<=0 or abs(a['start']-b['start'])>.25:
        return False
    overlap=_overlap(a['start'],a['end'],b['start'],b['end'])
    return overlap>=shorter*.8 and (overlap>=longer*.72 or abs(a['end']-b['end'])<=.4)


_SPEAKER_PREFIX=re.compile(r'^([^：:\n]{1,18})[：:]\s+(.+)$')


def _speaker_prefix(row):
    if row.get('speaker'):return _clean(row['speaker'])
    match=_SPEAKER_PREFIX.match(row['text'])
    return _clean(match[1]) if match else ''


def _same_baseline(a,b):
    ha,hb=a[3]-a[1],b[3]-b[1]
    height=min(ha,hb)
    return (height>=.55*max(ha,hb) and _overlap(a[1],a[3],b[1],b[3])>=.65*height
            and abs((a[1]+a[3])-(b[1]+b[3]))<=.75*height)


def _same_display_line(left,right):
    a,b=_screen_box(left),_screen_box(right)
    if (not a or not b or '\n' in left['text'] or '\n' in right['text']
            or not _displayed_together(left,right) or not _same_baseline(a,b)):
        return False
    height=min(a[3]-a[1],b[3]-b[1])
    gap=b[0]-a[2]
    if not -.38*height<=gap<=1.55*height:
        return False
    if right['role']=='screen_dialogue' and _speaker_prefix(right):
        # A second explicitly marked speaker is a new line even if colocated.
        return False
    return True


def _box_union(boxes):
    return [min(x[0] for x in boxes),min(x[1] for x in boxes),
            max(x[2] for x in boxes),max(x[3] for x in boxes)]


def _reference_bridge(left,right,references,start,end):
    a,b=_screen_box(left),_screen_box(right)
    if (not _same_baseline(a,b) or '\n' in left['text'] or '\n' in right['text'] or _speaker_prefix(right)):
        return False
    height=min(a[3]-a[1],b[3]-b[1])
    if not -height<=b[0]-a[2]<=9*height:
        return False
    x,y=_clean(left['text']),_clean(right['text'])
    if len(x)<2 or len(y)<2:
        return False
    for cue in references:
        if _overlap(cue.start,cue.end,start,end)<.8*(end-start):
            continue
        match=_SPEAKER_PREFIX.match(cue.text)
        source=_clean(match[2] if match else cue.text)
        i=source.find(x)
        if i>=0 and source.find(y,i+len(x))>=0:
            return True
    return False


def _visual_lines(rows, *, references=(), start=0, end=0):
    geometry=[r for r in rows if _screen_box(r)]
    groups=[]
    for row in sorted(geometry,key=lambda r:(_screen_box(r)[0],_screen_box(r)[1],r['id'])):
        candidates=[group for group in groups
                    if _same_baseline(_screen_box(group[0]),_screen_box(row)) and (
                        (_same_display_line(group[-1],row) and _displayed_together(group[0],row))
                        or (references and _reference_bridge(group[-1],row,references,start,end)))]
        if candidates:
            min(candidates,key=lambda group:abs(_screen_box(row)[0]-_screen_box(group[-1])[2])).append(row)
        else:
            groups.append([row])
    items=[]
    for group in groups:
        items.append({**group[0],'bbox':_box_union([_screen_box(r) for r in group]),
                      'text':' '.join(r['text'].strip() for r in group)})
    items.sort(key=lambda r:(r['bbox'][1],r['bbox'][0]))
    return items+[r for r in rows if not _screen_box(r)]


def _attach_speaker_labels(speech,labels):
    groups=[]
    for row in _visual_lines(labels):
        box=_screen_box(row)
        if not box:continue
        group=next((g for g in groups if _displayed_together(g[0],row)
                    and abs(_screen_box(g[0])[0]-box[0])<=.55*(box[3]-box[1])
                    and 0<box[1]-_screen_box(g[-1])[1]<=1.4*(box[3]-box[1])),None)
        if group is not None:group.append(row)
        else:groups.append([row])
    result=list(speech)
    for group in groups:
        box=_box_union([_screen_box(r) for r in group])
        best=None
        for i,row in enumerate(result):
            a=_screen_box(row)
            if not a or _speaker_prefix(row):
                continue
            height=a[3]-a[1]
            gap=a[0]-box[2]
            if (-.35*height<=gap<=3*height
                    and _overlap(a[1],a[3],box[1],box[3])>=.5*min(height,box[3]-box[1])):
                if best is None or abs(gap)<best[0]:best=(abs(gap),i)
        if best is not None:
            i=best[1]
            tag=' '.join(r['text'].strip() for r in group)
            result[i]={**result[i],'text':f'{tag}: {result[i]["text"]}'}
    return result


def _restore_proven_labels(speech,captions,references,start,end):
    """Reuse a speaker prefix only when the old OCR line and screen fragments agree."""
    unused={row['id']:row for row in captions}
    lines=[]
    for line in speech:
        box=_screen_box(line)
        if not box or _speaker_prefix(line):
            lines.append(line)
            continue
        names={}
        height=box[3]-box[1]
        for cue in references:
            if _overlap(cue.start,cue.end,start,end)<.8*(end-start):
                continue
            match=_SPEAKER_PREFIX.match(cue.text)
            if not match or not matching_words(line['text'],match[2]):
                continue
            name=match[1].strip()
            fragments={_clean(x) for x in name.split()}|{_clean(name)}
            adjacent=[]
            for ident, row in unused.items():
                if _clean(row['text']) not in fragments or _overlap(row['start'],row['end'],start,end)<.8*(end-start):
                    continue
                a=_screen_box(row)
                if (a and -.35*height<=box[0]-a[2]<=4.5*height
                        and _overlap(a[1],a[3],box[1],box[3])>=.35*min(a[3]-a[1],height)):
                    adjacent.append(ident)
            if adjacent:names.setdefault(name,set()).update(adjacent)
        if len(names)==1:
            name,ids=next(iter(names.items()))
            line={**line,'text':f'{name}: {line["text"]}'}
            for ident in ids:unused.pop(ident,None)
        lines.append(line)
    return lines,list(unused.values())


def compose(records, *, speaker_references=()):
    """Render concurrent information in one cue without overlapping timestamps."""
    rows=sorted(records,key=lambda r:(r['start'],r['end'],r['id']))
    needles=sorted({r[k] for r in rows for k in ('start','end')})
    references=sorted(speaker_references,key=lambda cue:(cue.start,cue.end))
    cursor=ref_cursor=0
    live=[];current_refs=[]
    out=[]; screen_ids=[]
    for start,end in zip(needles,needles[1:]):
        if end-start<.001:
            continue
        live=[r for r in live if r['end']>start]
        while cursor<len(rows) and rows[cursor]['start']<end:
            if rows[cursor]['end']>start:live.append(rows[cursor])
            cursor+=1
        current_refs=[cue for cue in current_refs if cue.end>start]
        while ref_cursor<len(references) and references[ref_cursor].start<end:
            if references[ref_cursor].end>start:current_refs.append(references[ref_cursor])
            ref_cursor+=1
        captions=[r for r in live if r['role']=='caption']
        screen_lines=_visual_lines([r for r in live if r['role']=='screen_dialogue'],
                                   references=current_refs,start=start,end=end)
        screen_lines=_attach_speaker_labels(screen_lines,[r for r in live if r['role']=='speaker_label'])
        if current_refs:
            screen_lines,captions=_restore_proven_labels(screen_lines,captions,current_refs,start,end)
        voice=[r for r in live if r['role']=='speech']
        overlay=list(dict.fromkeys(mixed_source.format_screen_text(r['text']) for r in _visual_lines(captions)))
        speech=list(dict.fromkeys(r['text'] for r in screen_lines+voice))
        body='\n'.join(x for x in overlay+speech if x)
        if not body:
            continue
        if out and out[-1].end==start and out[-1].text==body:
            prev=out[-1];out[-1]=SubtitleCue(prev.index,prev.start,end,body)
        else:
            out.append(SubtitleCue(len(out)+1,start,end,body))
            if overlay and not speech:
                screen_ids.append(len(out))
    return out,screen_ids


def _separate_static_narration(rows):
    """Prefer independently transcribed speech if it mirrors a static page."""
    captions=[r for r in rows if r['role']=='caption']
    voice=[r for r in rows if r['role']=='speech' and r.get('from')=='local_asr']
    removed={}
    for caption in captions:
        text=_clean(caption['text'])
        if len(text)<10 or caption['end']-caption['start']<8:
            continue
        overlap=sorted((v for v in voice if _overlap(caption['start'],caption['end'],v['start'],v['end'])>.5),
                       key=lambda x:x['start'])
        for start in range(len(overlap)):
            found=False
            for end in range(start+1,min(start+4,len(overlap)+1)):
                said=_clean(' '.join(x['text'] for x in overlap[start:end]))
                score=SequenceMatcher(None,text,said,autojunk=False)
                if score.ratio()>=.52 and sum(b.size for b in score.get_matching_blocks())/len(text)>=.50:
                    removed[caption['id']]=[x['id'] for x in overlap[start:end]]
                    found=True
                    break
            if found:
                break
    kept=[r for r in rows if r['id'] not in removed]
    return kept,removed


def _review_retained(rows, state, review_text):
    if review_text is None:
        return rows,[]
    kept=[];audit=[]
    for offset in range(0,len(rows),28):
        batch=rows[offset:offset+28]
        lo,hi=min(r['start'] for r in batch),max(r['end'] for r in batch)
        speech_context=voice_candidates(state,max(0,lo-10),min(state['probe']['duration'],hi+8),state['probe']['duration'])
        result=review_text(f'render-check-{offset//28+1}',AUDIT_PROMPT,
            {'candidates':batch,'context_voice':[{k:v for k,v in x.items() if k not in {'word_probs','words'}} for x in speech_context]})
        checks=result.get('checks') if isinstance(result,dict) else None
        if not isinstance(checks,list):
            raise ValueError('成品底本复核没有返回有效的候选裁决')
        by_id={}
        expected={r['id'] for r in batch}
        for item in checks:
            if (not isinstance(item,dict) or item.get('id') not in expected or item['id'] in by_id
                    or item.get('action') not in {'keep','trim','duplicate','unreliable_ocr','unreliable_speech'}
                    or not isinstance(item.get('reason'),str) or not item['reason'].strip()):
                raise ValueError('成品底本复核引用了无效裁决')
            by_id[item['id']]=item
        if set(by_id)!=expected:
            raise ValueError('成品底本复核未覆盖每条候选，不能视为通过')
        for row in batch:
            item=by_id[row['id']]
            action=item['action']
            if action=='trim' and row.get('words') and row['role']=='speech':
                try:
                    start,end,text=_voice_slice({**row,**row.get('evidence',{})},item.get('words'))
                    if end<=start or not text.strip():
                        raise ValueError('复核后的对白为空')
                except (ValueError,IndexError,KeyError,TypeError) as exc:
                    kept.append(row)
                    audit.append({**item,'action':'keep','rejected_trim':str(exc)})
                    continue
                kept.append({**row,'start':start,'end':end,'text':text})
            elif (action=='keep' or action=='trim'
                    or action=='unreliable_ocr' and row['role']=='speech'
                    or action=='unreliable_speech' and row['role']!='speech'):
                kept.append(row)
            audit.append(item)
    return kept,audit


def _normalize_caption_spans(rows):
    """Snap nearby OCR fragments that appeared together to one readable span."""
    captions=sorted((r.copy() for r in rows if r['role']=='caption'),key=lambda x:(x['start'],x['end'],x['id']))
    voice=[r.copy() for r in rows if r['role']!='caption']
    deduped=[]
    for row in captions:
        prior=next((r for r in reversed(deduped) if _clean(r['text'])==_clean(row['text'])
                    and _same_region(r,row) and row['start']-r['end']<=3.2
                    and min(r['end']-r['start'],row['end']-row['start'])>=8),None)
        if prior:
            prior['end']=max(prior['end'],row['end'])
            prior.setdefault('merged_occurrences',[]).append(row['id'])
        else:
            deduped.append(row)
    captions=deduped
    for i,row in enumerate(captions):
        for other in captions[i+1:]:
            if other['start']-row['start']>.70:
                break
            if abs(other['end']-row['end'])<=.72 and _overlap(row['start'],row['end'],other['start'],other['end'])>=1.3:
                a,b=max(row['start'],other['start']),min(row['end'],other['end'])
                row.update(start=a,end=b);other.update(start=a,end=b)
    # A static header need not stay on top of every line of speech. Keep an
    # initial readable display, with evidence for both the original and output.
    static=[r for r in captions if r['end']-r['start']>10
            and any(_overlap(r['start'],r['end'],v['start'],v['end'])>=1 for v in voice)]
    groups=[]
    for row in static:
        group=next((g for g in groups if abs(row['start']-g[0]['start'])<=.45),None)
        if group is None:
            groups.append([row])
        else:
            group.append(row)
    for group in groups:
        onset=max(r['start'] for r in group)
        end=next((v['end'] for v in voice if v['start']<=onset+.3 and 1.35<=v['end']-onset<=4.5),onset+3.2)
        for row in group:
            row['visible_span']=[row['start'],row['end']]
            row.update(start=onset,end=end)
    return captions+voice


def _align_audio_lead(rows, state):
    """Trim only an independently indicated overlong first word onset."""
    audio=state.get('audio_events',[])
    for row in rows:
        if row.get('from')!='local_asr' or not row.get('words') or row['end']-row['start']<=2.7:
            continue
        a,b=row['start'],row['end']
        head=row['words'][0]
        if head['end']-head['start']<1.45 or abs(head['start']-a)>.12:
            continue
        frames=[f for f in audio if a<=f['start']<min(b,a+2.5)]
        strong=next((f for f in frames if f['scores'].get('speech',0)>=.30),None)
        if not strong or not .9<=strong['start']-a<=2.2:
            continue
        early=[f for f in frames if f['start']<strong['start']-.4]
        if len(early)<2 or any(f['scores'].get('speech',0)>=.12 or f['scores'].get('music',0)<.65 for f in early):
            continue
        anchors=[x['start'] for x in rows if x['role']=='caption' and a+.6<=x['start']<=strong['start']+.20
                 and strong['start']-x['start']<=.55]
        if anchors and max(anchors)<min(b,head['end']+.08):
            row.update(audio_onset_previous=a,start=max(anchors))
    return rows


def _remove_truncated_static_variants(rows, state):
    """A shortened reading in the same position is not new independent text."""
    raw=state.get('ocr_raw',{}).get('directory')
    path=Path(raw)/'tracks.json' if raw else None
    if path is None or not path.is_file():
        return rows,{}
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=state['ocr_raw']['tracks_sha256']:
        raise ValueError('原始OCR轨迹在组装时发生变化')
    tracks=json.loads(data)
    removed={}
    for row in rows:
        key=_clean(row['text'])
        if row['role']!='caption' or not 2<=len(key)<=3 or row['end']-row['start']<8 or not row.get('bbox'):
            continue
        for track in tracks:
            previous=_clean(track.get('text',''))
            if (len(previous)>len(key) and previous.startswith(key) and track['end']-track['start']>=4
                    and 0<=row['start']-track['end']<=.38 and _same_region(row,{'bbox':_shape(track)})):
                removed[row['id']]=f"o{track['id']}"
                break
    return [r for r in rows if r['id'] not in removed],removed


def _restore_confirmed_tails(rows, state):
    for row in rows:
        if row.get('from')!='local_asr' or not row.get('words') or row['end']<=row['start']:
            continue
        words=row['words']
        for idx,w in enumerate(words[1:],start=1):
            if (abs(words[idx-1]['end']-row['end'])>.025 or w['start']-row['end']>.12
                    or w.get('probability',0)<.92 or w['end']>row.get('evidence',{}).get('end',row['end'])+.10):
                continue
            token=_clean(w['text'])
            if len(token)<2:
                continue
            matches=voice_candidates(state,max(0,row['start']-5),min(state['probe']['duration'],row['end']+6),state['probe']['duration'])
            if any(x['id']!=row['id'] and x['from']!='local_asr'
                   and _overlap(x['start'],x['end'],w['start'],w['end'])>.18
                   and token in _clean(x['text']) for x in matches):
                row.update(end=round(w['end'],3),text=f"{row['text']} {w['text'].strip()}",restored_following_word=token)
            break
    return rows


def assemble(state, root, *, allow_pending=False, review_text=None):
    reviews=state['scene_reviews']
    if set(reviews) != {str(i) for i,_ in enumerate(ranges(state))}:
        raise ValueError('尚有场景未核查，不能宣称已覆盖')
    if not allow_pending and any(x['needs_audio'] for x in reviews.values()):
        raise ValueError('仍有已发现的对白缺口，需要先补听')
    ids=set()
    kept=[]
    for i,window in enumerate(ranges(state)):
        review=reviews[str(i)]
        if review['window']!=list(window) or review['raw_sha256']!=state['ocr_raw']['tracks_sha256']:
            raise ValueError('场景核查不属于当前原文证据')
        for row in review['keep']:
            if row['id'] not in ids:
                ids.add(row['id'])
                kept.append(row)
    kept,static_duplicates=_separate_static_narration(kept)
    kept,render_audit=_review_retained(sorted(kept,key=lambda r:(r['start'],r['end'])),state,review_text)
    # Prefer local speech with more precise timing over overlapping alternate
    # transcriptions; and never echo it on top of corresponding screen dialogue.
    local=[r for r in kept if r['role']=='speech' and r.get('from')=='local_asr']
    screen=[r for r in kept if r['role']=='screen_dialogue']
    kept=[r for r in kept if not (r['role']=='speech' and any(
        _overlap(r['start'],r['end'],x['start'],x['end']) >= min(.65*(r['end']-r['start']),2.0)
        and (not subtitle_style.enabled(state) or matching_words(r['text'],x['text']) or matching_words(x['text'],r['text']))
        for x in screen + (local if r.get('from')!='local_asr' else [])))]
    kept,truncated_fragments=_remove_truncated_static_variants(kept,state)
    kept=_align_audio_lead(_normalize_caption_spans(_restore_confirmed_tails(kept,state)),state)
    refined=state.get('sources',{}).get(state.get('ocr_refined'),{})
    refs=[]
    if refined.get('kind')=='ocr' and refined.get('path'):
        try:refs=read_srt(Path(refined['path']))
        except (OSError,ValueError):pass
    cues,screen_ids=compose(kept,speaker_references=refs)
    if not cues:
        raise ValueError('没有证据充分的字幕；保持原稿，不交付空文件')
    folder=Path(root)/('scene-source-'+uuid4().hex[:12])
    folder.mkdir()
    source=folder/'source.scenes.srt'
    write_srt(cues,source)
    proof={'version':VERSION,'source_sha256':mixed_source.sha(source),'raw_sha256':state['ocr_raw']['tracks_sha256'],
        'layout_assembly':'position_and_time_v1',
        'window_count':len(reviews),'cue_count':len(cues),'screen_cue_ids':screen_ids,'kept':kept,
        'static_narration_duplicates':static_duplicates,'truncated_static_fragments':truncated_fragments,
        'render_audit':render_audit,
        'uncertain_windows':[{'window':x['window'],'candidates':x['unresolved'],'needs_audio':x['needs_audio'],
                              **{key:x[key] for key in ('unverified_audio','rejected_decisions') if x.get(key)}}
                              for x in reviews.values()
                              if x['unresolved'] or x['needs_audio'] or x.get('unverified_audio') or x.get('rejected_decisions')],
        'report':str(folder/'coverage.json')}
    write_json_atomic(Path(proof['report']),proof)
    return source,proof


def valid(state, source):
    proof=source.get('scene_proof',{})
    try:
        return (proof.get('version')==VERSION and proof['window_count']==len(ranges(state))
                and not pending(state) and proof['raw_sha256']==state['ocr_raw']['tracks_sha256']
                and proof['source_sha256']==mixed_source.sha(source['path']))
    except (KeyError,OSError,TypeError):
        return False
