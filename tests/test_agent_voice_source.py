import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from video_translate.agent import autonomous, screen_source_policy, voice_source
from video_translate.agent.models import AgentSession
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import write_srt,read_srt


def observed_state():
    return {'controller_version':2,'screen_source_policy_version':1,'voice_source_policy_version':1,'media':'present',
        'probe':{'duration':25},'language':'korean','counts':{},'evidence':{},'user_confirmations':{},
        'screen_observations':[{'has_burned_subtitles':False,'subtitle_regions':[],
                                'frames':[{'time_seconds':t} for t in (1,8,17,24)]}]}


def test_rolling_caption_cannot_seed_glossary_but_manual_and_clean_tracks_can(tmp_path):
    path=tmp_path/'source.srt'
    write_srt([SubtitleCue(i,i,i+4,f'문장 {i}') for i in range(1,10)],path)
    report=voice_source.caption_report(path,read_srt(path),25)
    assert report['needs_local_asr'] and report['overlaps']==8
    s={**observed_state(),'sources':{'captions_1':{'kind':'captions','path':str(path),'voice_caption_quality':report}},
       'selected':'captions_1','inspection':{'cues':[]}}
    assert voice_source.use_continuous_primary(s)
    assert screen_source_policy.block_reason(s,'glossary')
    assert 'select_source' not in {t.name for t in autonomous.ready(s)}
    s['sources']['captions_1']['manual']=True
    assert not screen_source_policy.block_reason(s,'glossary')

    write_srt([SubtitleCue(1,0,2,'첫 인사'),SubtitleCue(2,15,17,'다른 인사')],path)
    clean=voice_source.caption_report(path,read_srt(path),25)
    assert not clean['needs_local_asr']  # A quiet stretch isn't a proven omission.
    s['sources']['captions_1'].update(manual=False,voice_caption_quality=clean)
    assert not screen_source_policy.block_reason(s,'glossary')
    path.write_text('changed')
    assert screen_source_policy.block_reason(s,'glossary')


@pytest.mark.parametrize('qwen_ready',[True,False])
def test_local_engines_use_same_bounded_crops_and_glossary_waits(tmp_path,monkeypatch,qwen_ready):
    source=tmp_path/'source.srt'
    write_srt([SubtitleCue(1,1,2,'앞 문장'),SubtitleCue(2,3,5,'다음 문장')],source)
    session=AgentSession(id='test-local-voice',payload={'source_language':'korean'})
    app=SimpleNamespace(ROOT=tmp_path,PYTHON=sys.executable,_agent_workspace=lambda _:tmp_path/'work',
        _ensure_under_root=lambda path:Path(path).resolve().relative_to(tmp_path.resolve()),
        _agent_update_result=lambda sid,values:session.result.update(values),get_agent_session=lambda _:session)
    runtime=autonomous.Runtime(app,session)
    runtime.state.update(observed_state(),sources={'asr_1':{'kind':'asr','path':str(source),
                                      'word_timeline_sha256':voice_source.digest(source)}},selected='asr_1')
    runtime.state['inspection']={'cues':[{'index':1,'start':1,'end':2,'text':'앞 문장'},
                                        {'index':2,'start':3,'end':5,'text':'다음 문장'}],
                                  'voice_risk_cues':[{'id':1}]}
    assert voice_source.word_timeline_valid(runtime.state)
    assert 'glossary' not in {t.name for t in autonomous.ready(runtime.state)}
    with pytest.raises(ValueError,match='1到3条'):
        voice_source.review_windows(runtime.state,[1,1])
    monkeypatch.setenv('REIBOSUB_AGENT_ASR_DEVICE','cpu')
    monkeypatch.setattr(voice_source,'qwen_environment',lambda *_:(Path(sys.executable),tmp_path,'cpu') if qwen_ready else None)
    calls=[]
    def command(label,args,env=None):
        if args[0]=='ffmpeg':
            Path(args[-1]).write_bytes(args[args.index('-ss')+1].encode())
            return
        engine=args[args.index('--engine')+1]
        job_folder=Path(args[args.index('--output')+1])
        manifest=json.loads(Path(args[args.index('--requests')+1]).read_text())
        assert env['HF_HUB_OFFLINE']=='1' and env['REIBOSUB_LOCAL_ASR_JOB']=='1'
        calls.append((engine,manifest))
        for unit in manifest['jobs']:
            output=job_folder/'clips/retries'/f"{unit['id']}.{engine}.json"
            output.parent.mkdir(parents=True,exist_ok=True)
            i=unit['target_ids'][0]
            output.write_text(json.dumps({**unit,'candidates':[{'variant':'original','text':f'{engine} cue {i}'}]}))
    runtime.command=command
    result=runtime.execute('review_audio',{'cue_ids':[1,2]})
    assert result['engines']=={'whisper':'done','qwen':'done' if qwen_ready else 'not_configured'}
    assert not result['audio_uploaded'] and Path(result['report_path']).is_file()
    assert result['evidence']['1'][0]['text']=='whisper cue 1'
    assert result['evidence']['2'][0]['window']==[3,5]
    if qwen_ready:
        assert calls[0][1]==calls[1][1] and result['evidence']['1'][1]['text']=='qwen cue 1'
    context=voice_source.glossary_context(runtime.state)
    assert context[0]['cue_id']==1 and context[0]['local_readings']['whisper']=='whisper cue 1'
    assert 'audio_path' not in json.dumps(context)
    assert not voice_source.glossary_needs_recheck(runtime.state)
    with pytest.raises(autonomous.EvidenceRequired,match='单模型'):
        runtime.execute('patch',{'cue_id':1,'text':'whisper cue 1'})
    assert read_srt(source)[0].text=='앞 문장'


def test_qwen_configuration_is_local_optional(tmp_path,monkeypatch):
    monkeypatch.delenv('REIBOSUB_QWEN_PYTHON',raising=False)
    monkeypatch.delenv('REIBOSUB_QWEN_MODEL',raising=False)
    assert voice_source.qwen_environment(tmp_path/'env/bin/python',tmp_path) is None
    py=tmp_path/'python';py.touch()
    cfg=tmp_path/'checkpoint';cfg.mkdir();(cfg/'config.json').write_text('{}')
    monkeypatch.setenv('REIBOSUB_QWEN_PYTHON',str(py))
    monkeypatch.setenv('REIBOSUB_QWEN_MODEL',str(cfg))
    monkeypatch.delenv('REIBOSUB_QWEN_DEVICE',raising=False)
    assert voice_source.qwen_environment(sys.executable,tmp_path)==(py,cfg,'cpu')
