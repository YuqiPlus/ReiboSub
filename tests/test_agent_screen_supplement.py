import hashlib
import json
from pathlib import Path

import pytest

from video_translate.agent import autonomous, screen_source_policy, screen_supplement, voice_source
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt


def state(tmp_path, role='supplementary_only'):
    (tmp_path/'media.mp4').write_bytes(b'local media fixture')
    frames = [{'time_seconds':t,'width':1920,'height':1080,'path':str(tmp_path/f'frame-{t}.jpg')}
              for t in (2,100,190,290)]
    return {'controller_version':2,'screen_source_policy_version':1,'scene_source_policy_version':1,
            'probe':{'duration':300}, 'language':'korean','media':str(tmp_path/'media.mp4'),
            'frames':frames,'sources':{},'counts':{},'events':[],'evidence':{},'user_confirmations':{},
            'vision':{'has_burned_subtitles':True},
            'screen_observations':[{'frames':frames,'has_burned_subtitles':True,'subtitle_regions':[[.1,.6,.8,.9]]}],
            'screen_role_review':{'screen_text_role':role,'reviewed_frame_times':[f['time_seconds'] for f in frames]}}


def track(ident, text, start, end):
    return {'id':ident,'text':text,'start':start,'end':end,
            'average_bbox':[230,740,630,790],'average_confidence':.96}


def add_voice(s, tmp_path):
    voice = [SubtitleCue(1,1,4,'Welcome to the show'),SubtitleCue(2,5,8,'만나서 반갑습니다')]
    path = tmp_path/'voice.srt'
    write_srt(voice,path)
    s['sources']['asr_1']={'kind':'asr','multilingual':True,'voice_engine':'whisper','path':str(path),
                           'word_timeline_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    return voice, path


def save_tracks(s,tmp_path,tracks):
    raw = tmp_path/'tracks.json'
    raw.write_text(json.dumps(tracks),encoding='utf-8')
    s['ocr_raw']={'directory':str(tmp_path),'tracks_sha256':hashlib.sha256(raw.read_bytes()).hexdigest()}
    return raw


def test_ocr_remains_primary_for_actual_embedded_dialogue(tmp_path):
    for role in ('dialogue','mixed','unknown'):
        s=state(tmp_path,role)
        s['trial']={'accepted':True}
        names={t.name for t in autonomous.ready(s)}
        assert 'asr' not in names and 'ocr' in names
        assert autonomous.supplementary_progress_call(s,names) is None
    s.pop('screen_role_review')
    names={t.name for t in autonomous.ready(s)}
    assert 'review_screen_roles' in names and 'ocr' not in names


@pytest.mark.parametrize("preference", ["auto","speech","screen"])
def test_preference_with_only_caption_samples(tmp_path, preference):
    from video_translate.agent import link_routing
    s=state(tmp_path)
    if preference == "speech":
        for k in ("frames","vision","screen_observations","screen_role_review"):
            s.pop(k)
    s.update(extraction_preference=preference,link_routing_version=link_routing.VERSION,
             captions=[dict(kind="manual",lang="zh")])
    tools={t.name for t in autonomous.ready(s)}
    choice=link_routing.call(s, tools)
    if preference == "auto":
        assert choice["tool"] == "inspect_target"
        s["target_caption_checks"]={"0":{"status":"rejected"}}
        choice=link_routing.call(s, {t.name for t in autonomous.ready(s)})
    assert choice["tool"] == ("asr" if preference=="speech" else "hybrid23")
    if preference=="auto":
        s["counts"]["hybrid23"]=1
        assert autonomous.supplementary_progress_call(s,{t.name for t in autonomous.ready(s)})["tool"]=="asr"
        s["sources"]["ocr_1"]=dict(kind="ocr",pipeline="hybrid23")
        s["ocr_refined"]="ocr_1"
        assert not screen_supplement.enabled(s)
        assert link_routing.call(s,{t.name for t in autonomous.ready(s)})["tool"]=="select_source"
    else:
        assert not tools.intersection({"inspect_target","captions","deliver_target","anchor_ocr"})
        assert ("asr" in tools) == (preference=="speech")


def test_supplement_only_routes_to_local_multilingual_first(tmp_path):
    s=state(tmp_path)
    s['counts']={'ocr':1,'refine_screen_ocr':2}
    save_tracks(s,tmp_path,[track(1,'Title',1,4)])
    s['sources']['captions_1']={'kind':'captions'}
    names={t.name for t in autonomous.ready(s)}
    assert autonomous.supplementary_progress_call(s,names)['tool']=='asr'
    assert not names.intersection({'select_source','ocr','refine_screen_ocr','ocr_trial','glossary'})
    assert screen_source_policy.assessment(s)['primary_source_required']=='voice_with_screen_supplement'
    assert screen_source_policy.block_reason(s,'select_source',{'source_id':'captions_1'})
    add_voice(s,tmp_path)
    names={t.name for t in autonomous.ready(s)}
    assert 'asr' not in names
    assert autonomous.supplementary_progress_call(s,names)['tool']=='screen_supplement'
    s['screen_supplement']={'status':'unavailable','confirmed_tracks':0}
    action=autonomous.supplementary_progress_call(s,{t.name for t in autonomous.ready(s)})
    assert action['tool']=='select_source' and action['args']['source_id']=='asr_1'
    s.update(selected='asr_1',inspection={'cues':[]},execution_policy={'stop_at_glossary':True})
    assert autonomous.supplementary_progress_call(s,{t.name for t in autonomous.ready(s)})['tool']=='glossary'


def test_long_raw_ocr_bypasses_noise_cap_and_preserves_spoken_timing(tmp_path):
    s=state(tmp_path)
    voice,path = add_voice(s,tmp_path)
    raw=save_tracks(s,tmp_path,[track(1,'Guest introduction',1.7,2.8),track(2,'Badge',1.7,2.8),
        track(3,'New chapter',99,104)]+[track(i,'tiny false candidate',2,2.2) for i in range(4,4010)])
    before=raw.read_bytes(),path.read_bytes()
    extract=lambda args:{'time_seconds':args['time_seconds'],'image_data_url':'data:image/jpeg;base64,AA=='}
    def request(content):
        frames=[json.loads(item['text']) for item in content[1:] if item['type']=='text']
        keep=[{'frame':f['frame'],'ids':[row['id'] for row in f['candidates'] if row['id'] in (1,3)],
               'reference_ids':[row['id'] for row in f['candidates'] if row['id']==2]} for f in frames]
        return json.dumps({'keep':keep}),'fixture'
    report,output,proof=screen_supplement.build(s,tmp_path,extract=extract,request=request)
    result=read_srt(output)
    assert report['confirmed_tracks']==2 and report['dialogue_reference_tracks']==1 and proof['screen_cue_ids']==[3]
    assert json.loads(Path(report['report']).read_text())['dialogue_references'][0]['id']==2
    assert [(x.start,x.end) for x in result[:2]]==[(x.start,x.end) for x in voice]
    assert [x.text for x in result]==['[Guest introduction]\nWelcome to the show','만나서 반갑습니다','[New chapter]']
    assert (raw.read_bytes(),path.read_bytes())==before
    source={'kind':'mixed','path':str(output),'mixed_provenance':proof}
    assert screen_source_policy.source_allowed(s,source)
    output.write_text('changed')
    assert not screen_source_policy.source_allowed(s,source)


def test_unavailable_vision_does_not_replace_or_drop_dialogue(tmp_path):
    s=state(tmp_path)
    voice,path=add_voice(s,tmp_path)
    save_tracks(s,tmp_path,[track(1,'Chapter',1,4)])
    def failing_model(_):
        raise RuntimeError('vision timeout')
    report,mixed,proof=screen_supplement.build(s,tmp_path,
        extract=lambda args:{'time_seconds':args['time_seconds'],'image_data_url':'data:image/jpeg;base64,AA=='},
        request=failing_model)
    assert (report['status'],mixed,proof)==('partial',None,None)
    assert read_srt(path)==voice and Path(report['report']).is_file()
    with pytest.raises(ValueError,match='不在该帧'):
        screen_supplement.validated_keeps({'keep':[{'frame':0,'ids':[1]}]},[{'time':1,'candidates':[]}])


def test_repair_millisecond_seams_without_losing_cues_or_allowing_real_overlap():
    before=[SubtitleCue(18,4,5.01,'English'),SubtitleCue(19,5,7.01,'한국어')]
    after, changes=voice_source.repair_tiny_seams(before,7.0)
    assert after==[SubtitleCue(18,4,5.005,'English'),SubtitleCue(19,5.005,7.0,'한국어')]
    assert [c['id'] for c in changes]==[18,19]
    assert before[0].end==5.01 and before[1].start==5
    with pytest.raises(ValueError,match='重叠过多'):
        voice_source.repair_tiny_seams([before[0],SubtitleCue(19,4.8,7,'한국어')],7)
