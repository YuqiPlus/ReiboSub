"""Evidence gates for screen-first extraction, not a prescribed tool sequence.

Only newly created autonomous sessions opt in. Saved experiments and explicitly
scoped continuations keep their original source and approval boundaries.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

VERSION = 1
SCOPED = ('verification_only', 'targeted_translation_review',
          'continue_existing_translation', 'reuse_existing_source')


def enabled(state):
    return (state.get('screen_source_policy_version') == VERSION
            and state.get("extraction_preference") != "speech"
            and state.get('controller_version', 1) >= 2
            and not any(state.get('execution_policy', {}).get(k) for k in SCOPED))


def text_probe_allowed(state):
    """Only recover a failed observation, never bypass the source decision."""
    from video_translate.agent.vision import failed_input
    paths=[f['path'] for f in state.get('frames',[])]
    return (enabled(state) and bool(paths) and failed_input(state)
            and state.get('frame_text_observations',{}).get('frame_paths')!=paths)


def vision_recovery_call(state, available):
    """Use fresh evidence after a failed visual observation, not audio detours."""
    if not enabled(state) or not state.get('failed_vision_inputs') or state.get('translated'):
        return None
    check=assessment(state)
    if check['surveyed'] and check['status']!='unknown':
        return None
    if 'analyze_frames' in available:
        reason=('沿用原帧并结合新取得的无遮罩OCR证据，重新判断画面字幕。'
                if state.get('frame_text_observations') else '先分析新补抽的画面，恢复字幕来源判断。')
        return {'tool':'analyze_frames','args':{},'reason':reason}
    if text_probe_allowed(state):
        if 'detect_language' in available:
            return {'tool':'detect_language','args':{},'reason':'先确定试读所需语言，不用这段音频替代画面判断。'}
        if 'ocr_trial' in available:
            last=state.get('events',[])[-1:]
            if not any(row.get('tool')=='ocr_trial' and row.get('status')=='rejected_or_failed' for row in last):
                return {'tool':'ocr_trial','args':{'use_exclusion':False},'reason':'画面分析未完成，先无遮罩试读这一批原帧，补充可见文字证据。'}
    if 'sample_frames' in available:
        duration=state.get('probe',{}).get('duration',0)
        history=state.get('frame_history',[])
        if not isinstance(duration,(int,float)) or duration<=0 or len(history)+4>12:
            return None
        previous=[f['time_seconds'] for f in history+state.get('frames',[])]
        times=[]
        for nominal in (.06,.31,.63,.92):
            for delta in (0,.025,-.025,.05,-.05):
                second=round(duration*(nominal+delta),3)
                if 0<=second<duration and all(abs(second-t)>=.05 for t in previous+times):
                    times.append(second)
                    break
        if len(times)==4:
            return {'tool':'sample_frames','args':{'times':times},'reason':'同一批画面无法形成有效观察，补抽前中后不同位置，保留之前的画面和记录。'}
    return None


def needs_mixed_ocr(state):
    from video_translate.agent import scene_sources, screen_supplement
    return (enabled(state) and scene_sources.route_needed(state)
            and not screen_supplement.enabled(state)
            and not state.get('ocr_refined') and not state.get('translated'))


def mixed_ocr_call(state, available):
    """Unlock the scene tools before treating an isolated audio gap as a blocker."""
    if not needs_mixed_ocr(state):
        return None
    sequence = (
        ('finalize_screen_ocr', {}, '整理已经核查的画面候选，随后分场景复核配字与对白。'),
        ('refine_screen_ocr', {}, '先核查原始OCR候选，保留后续分场景审核所需的画面证据。'),
        ('ocr', {}, '画面用途已核查，先提取已确认存在的配字，再核对局部对白。'),
        ('ocr_trial', {'use_exclusion': False}, '画面用途已核查，先无遮罩验证内容区域，不让个别语音疑点挡住画面提取。'),
        ('detect_language', {}, '先确定OCR试读所需语言。'),
    )
    for name, args, reason in sequence:
        if name in available:
            if name=='ocr_trial' and state.get('trial', {}).get('accepted'):
                continue
            last = state.get('events', [])[-1:]
            if any(e.get('tool') == name and e.get('status') != 'done' for e in last):
                return None  # Let the planner use the actual error and choose fresh evidence.
            return {'tool':name, 'args':args, 'reason':reason}
    return None


def observe(state, frames, vision):
    """Record actual analyzed frame evidence; sampling alone proves nothing."""
    state.setdefault('screen_observations', []).append({
        'frames': [{'time_seconds': f['time_seconds'], 'path': f['path']} for f in frames],
        'has_burned_subtitles': vision.get('has_burned_subtitles'),
        'subtitle_regions': vision.get('subtitle_regions', []),
        'summary_zh': vision.get('summary_zh', ''),
        'model': vision.get('model'),
    })


def assessment(state):
    from video_translate.agent import scene_sources, screen_supplement
    observations = state.get('screen_observations', [])
    times = sorted({f['time_seconds'] for row in observations for f in row.get('frames', [])
                    if type(f.get('time_seconds')) in (int, float) and math.isfinite(f['time_seconds'])})
    duration = state.get('probe', {}).get('duration')
    spread = (times[-1] - times[0]) / duration if len(times) >= 2 and isinstance(duration, (int, float)) and duration > 0 else 0
    surveyed = len(times) >= 4 and spread >= .6
    present = any(row.get('has_burned_subtitles') is True for row in observations)
    negative_times = {f['time_seconds'] for row in observations
                      if row.get('has_burned_subtitles') is False and not row.get('subtitle_regions')
                      for f in row.get('frames', []) if f.get('time_seconds') in times}
    absent = (surveyed and len(negative_times) >= 4 and duration
              and (max(negative_times) - min(negative_times)) / duration >= .6)
    status = 'present' if present else 'not_seen_in_samples' if absent else 'unknown'
    mixed = (present and state.get('screen_role_review',{}).get('screen_text_role')=='supplementary_only'
             and any(row.get('kind') in {'captions','asr'} for row in state.get('sources',{}).values()))
    role = state.get('screen_role_review', {}).get('screen_text_role')
    required = ('voice_with_screen_supplement' if screen_supplement.enabled(state) else
                'scene_review' if scene_sources.needs_review(state) else 'mixed' if mixed else 'ocr' if present else None)
    return {'enabled': enabled(state), 'status': status, 'surveyed': surveyed,
            'analyzed_frame_count': len(times), 'sample_times': times,
            'sample_span_ratio': round(spread, 3), 'primary_source_required': required,
            'screen_text_role': role,
            'notice': '有内嵌字幕时以画面原文为底本；无字幕结论仅适用于已抽查画面，不代表整片证明。'}


def protected_regions(state):
    return [box for row in state.get('screen_observations', []) for box in row.get('subtitle_regions', [])]


def role_review_possible(state):
    times=sorted(f.get('time_seconds') for f in state.get('frames',[]) if type(f.get('time_seconds')) in (int,float))
    duration=state.get('probe',{}).get('duration')
    return bool(len(set(times))>=4 and duration and (times[-1]-times[0])/duration>=.6)


def role_review_pending(state):
    return (enabled(state) and state.get('scene_source_policy_version')
            and role_review_possible(state) and state.get('vision',{}).get('has_burned_subtitles')
            and not state.get('screen_role_review'))


def verified_manual(state, source):
    ident = state.get("manual_ko_source")
    return bool(ident and state.get("extraction_preference", "auto") == "auto"
                and state.get("language") == "korean" and state.get("sources", {}).get(ident) == source
                and source.get("kind") == "captions" and source.get("manual")
                and source.get("pipeline") == "manual_ko")


def source_allowed(state, source):
    from video_translate.agent import scene_sources, screen_supplement
    check = assessment(state)
    if verified_manual(state, source):
        return True
    if state.get("extraction_preference") == "screen":
        return check["surveyed"] and check["status"] != "unknown" and source.get("kind") == "ocr"
    if state.get("extraction_preference") == "speech":
        return source.get("kind") == "asr"
    if screen_supplement.enabled(state):
        return check['surveyed'] and screen_supplement.source_valid(state, source)
    if scene_sources.needs_review(state):
        return check['surveyed'] and check['status']=='present' and scene_sources.valid(state,source)
    if source.get('kind')=='mixed':
        from video_translate.agent.mixed_source import valid
        return check['surveyed'] and check['status']=='present' and valid(state,source)
    if (check['status']=='present' and state.get('screen_role_review',{}).get('screen_text_role')=='supplementary_only'
            and any(row.get('kind') in {'captions','asr'} for row in state.get('sources',{}).values())):
        return False  # Both written content and available spoken content must survive.
    if source.get('kind') not in {'ocr', 'captions', 'asr'}:
        return False
    if not check['surveyed'] or check['status'] == 'unknown':
        return False
    return check['status'] != 'present' or source.get('kind') == 'ocr'


def target_matches_screen(state):
    """A Chinese label cannot bypass OCR when hard subtitles are present."""
    from video_translate.agent.target_captions import route
    from video_translate.agent import scene_sources
    target = route(state)
    if not target or target.get('stage') != 'deliver':
        return False
    from video_translate.agent import screen_supplement
    supplemental=screen_supplement.enabled(state)
    ocr_hashes = set()
    requires_scenes=scene_sources.needs_review(state)
    for source in state.get('sources', {}).values():
        if ((screen_supplement.source_valid(state,source) if supplemental else
             scene_sources.valid(state,source) if requires_scenes else source.get('kind')=='ocr')
                and Path(source.get('path', '')).is_file()):
            ocr_hashes.add(hashlib.sha256(Path(source['path']).read_bytes()).hexdigest())
    kinds = {'asr','mixed'} if supplemental else {'mixed'} if requires_scenes else {'ocr'}
    return any(review.get('source_kind') in kinds and review.get('source_sha256') in ocr_hashes
               and review.get('target_sha256') == report.get('sha256')
               and review.get('checked_ids') and not review.get('unmatched_ids') and not review.get('issues')
               for report in [state.get('target_caption_checks', {}).get(str(target['index']), {})]
               if report.get('status') == 'passed'
               for review in report.get('semantic_reviews', []))


def block_reason(state, name, args=None):
    preference = state.get("extraction_preference")
    if preference in {"screen", "speech"}:
        if name in {"deliver_target", "inspect_target", "review_target", "captions", "ask_target",
                    "assemble_scene_source", "assemble_mixed_source", "screen_supplement", "anchor_ocr", "manual_ko"}:
            return "提取偏好不允许使用外挂或混合底本。"
        if preference == "speech" and name in {"sample_frames", "analyze_frames", "review_screen_roles",
                "ocr_trial", "ocr", "refine_screen_ocr", "finalize_screen_ocr", "ocr4", "hybrid23",
                "check_dialogue", "review_screen_cues", "apply_screen_cue_review"}:
            return "仅语音模式不采集画面文字。"
        if preference == "screen" and name in {"asr", "ocr4", "check_dialogue", "align"}:
            return "仅内嵌模式不允许语音补句或改轴。"
        if name in {"select_source", "glossary", "translate", "finish"}:
            ident = (args or {}).get("source_id") if name == "select_source" else state.get("selected")
            if ident and state.get("sources", {}).get(ident, {}).get("kind") != {"screen":"ocr","speech":"asr"}[preference]:
                return "原文来源与本次提取偏好不一致。"
    if not enabled(state):
        return None
    args = args or {}
    check = assessment(state)
    if name=='ocr_trial' and text_probe_allowed(state):
        return '画面未确认前只可无遮罩试读原始帧，不能自动排除Logo。' if args.get('use_exclusion') else None
    final_source_tools = {'select_source', 'glossary', 'translate', 'finish', 'deliver_target'}
    if name in final_source_tools - {"deliver_target"}:
        ident = args.get("source_id") if name == "select_source" else state.get("selected")
        if verified_manual(state, state.get("sources", {}).get(ident, {})):
            return None
    if (check['status']=='present' and role_review_pending(state)
            and name in (final_source_tools-{'deliver_target'})|{'ocr','refine_screen_ocr','finalize_screen_ocr'}):
        return '先用画面用途复核区分作者配字、对白和物品文字，再决定原文路线。'
    if (not check['surveyed'] or check['status'] == 'unknown') and name in final_source_tools | {'asr', 'ocr_trial', 'ocr', 'refine_screen_ocr', 'finalize_screen_ocr'}:
        return '尚未完成画面字幕核查：请抽查至少4个跨越视频60%时长的时间点并分析画面，不能直接把音频或外挂字幕当作底本。'
    if (not check['surveyed'] or check['status']=='unknown') and name=='transcribe_clip':
        return '画面来源尚未核查完成。请先补画面证据；局部听音不能替代画面判断。'
    if name in {'transcribe_clip', 'ask_user'} and needs_mixed_ocr(state):
        return '已发现画面配字，先提取画面文字并进入分场景复核，不因单段语音疑点阻塞OCR。'
    from video_translate.agent import screen_supplement
    if screen_supplement.enabled(state):
        if name in {'refine_screen_ocr','finalize_screen_ocr','assemble_mixed_source','review_scene_source','assemble_scene_source'}:
            return '独立配字不运行整片对白OCR精修，先保留本地语音底本，再用原帧核验配字。'
        if name=='asr' and screen_supplement.voice_id(state):
            return '本地语音底本已就绪，不重复识别。'
        if name in {'select_source','review_target','glossary','translate','finish'} and (name!='review_target' or args):
            source=state.get('sources',{}).get(args.get('source_id') if name in {'select_source','review_target'} else state.get('selected'),{})
            if not screen_supplement.source_valid(state,source):
                return '抽样仅见画面配字：对白需使用本地多语种语音底本，自动外挂只作参考。'
        if name=='deliver_target' and not target_matches_screen(state):
            return '现成目标字幕仍需对照可靠的原声底本。'
        return None
    if check['status'] == 'present':
        from video_translate.agent import scene_sources
        if name == 'asr':
            return '已发现内嵌字幕，必须以OCR画面原文为底本；只能用局部音频工具核查缺口或疑句，不能改走整片ASR。'
        if name == 'select_source' and not source_allowed(state, state.get('sources', {}).get(args.get('source_id'), {})):
            if scene_sources.needs_review(state):
                return '画面配字与声音需分区间判断，请选择经场景核查组装的原文。'
            return '已发现内嵌字幕，只能选择本次OCR生成的原文；外挂字幕和ASR只能作参考。'
        if name in {'glossary', 'translate', 'finish'} and not source_allowed(state, state.get('sources', {}).get(state.get('selected'), {})):
            if scene_sources.needs_review(state):
                return '场景底本尚未完成，不能用仅有画面的一小部分通过验收。'
            return '当前底本不是内嵌字幕OCR结果，不能继续术语审核或正式翻译。'
        if name == 'deliver_target' and not target_matches_screen(state):
            return '现成中文字幕尚未与本次OCR画面原文对照，不能只凭中文标签交付。'
        if name == 'review_target':
            source=state.get('sources', {}).get(args.get('source_id'), {})
            if scene_sources.needs_review(state) and not scene_sources.valid(state,source):
                return '请以经过场景核查的原文对照目标字幕。'
            if not scene_sources.needs_review(state) and source.get('kind')!='ocr':
                return '有内嵌字幕时，现成中文必须对照OCR画面原文，而不是用另一份外挂或ASR自证。'
    if check['status']=='not_seen_in_samples':
        from video_translate.agent import link_routing
        if (preference != "screen" and link_routing.enabled(state) and state.get("language")=="korean"
                and name=="select_source" and state.get("sources",{}).get(args.get("source_id"),{}).get("kind")!="asr"):
            return "抽样未见内嵌对白，使用本地语音识别，平台字幕只能作参考。"
        from video_translate.agent import voice_source
        if problem:=voice_source.auto_caption_block(state,name,args):
            return problem
        if name=='glossary' and voice_source.glossary_needs_recheck(state):
            return '先用局部语音工具核查有风险的代表性条目，再准备人工审核术语。'
    return None


def filter_tools(state, allowed):
    if not enabled(state):
        if state.get("extraction_preference") == "speech":
            for name in allowed:
                if block_reason(state, name):
                    allowed[name] = False
        return
    for name in list(allowed):
        # Argument-specific checks are repeated at dispatch. Listing this tool
        # only when a valid source exists prevents an impossible planner choice.
        if name in {'select_source', 'review_target'}:
            check = assessment(state)
            allowed[name] = allowed[name] and any(
                (not block_reason(state, name, {'source_id': ident}) and
                 ((check['surveyed'] and check['status'] != 'unknown' and
                   (name=='review_target' or source_allowed(state, source)))
                  or (name=='select_source' and verified_manual(state, source))))
                for ident,source in state.get('sources', {}).items())
        elif block_reason(state, name):
            allowed[name] = False
