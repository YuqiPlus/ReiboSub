"""Malformed visual observations must not bypass screen-first extraction."""
import json
from types import SimpleNamespace

import pytest

from video_translate.agent import vision


def observation(present=True):
    return {'has_burned_subtitles':present,'summary_zh':'frame_id=0: 혜연: 각자 메시지를 쓰자고',
            'subtitle_regions':[[0,.8,1,.95]] if present else [],'regions':[]}


@pytest.fixture
def setup(monkeypatch):
    from video_translate import llm_config
    from video_translate.translate import volcengine
    config=SimpleNamespace(api_key='private-test-key-not-for-records',base_url='https://example.invalid/v1',model='vision-test')
    monkeypatch.setattr(llm_config,'load_llm_task_config',lambda task:config)
    frames=[{'time_seconds':t,'image_data_url':'data:image/jpeg;base64,dGVzdA=='} for t in (10,50,100,160)]
    return volcengine,frames,config


def test_strict_json_request_and_one_bounded_correction_preserve_raw(setup,tmp_path,monkeypatch):
    client,frames,config=setup;calls=[]
    invalid='{"has_burned_subtitles":true,"summary_zh": 没有引号,"subtitle_regions":[],"regions":[]}'
    replies=iter([invalid,json.dumps(observation(),ensure_ascii=False)])
    def request(url,key,payload,**kwargs):
        assert key==config.api_key and kwargs['max_attempts']==1
        assert payload['response_format']=={'type':'json_object'}
        calls.append(payload);return next(replies)
    monkeypatch.setattr(client,'_request_translation',request)
    result=vision.analyze(frames,tmp_path)
    assert result['has_burned_subtitles'] is True and result['request_attempts']==2
    assert len(calls)==2 and len(calls[1]['messages'])==len(calls[0]['messages'])+1
    receipts=[json.loads(p.read_text()) for p in tmp_path.glob('vision-*/*/*.json')]
    assert {r['status'] for r in receipts}=={'invalid_observation','validated'}
    assert any(r['raw_content']==invalid for r in receipts)
    assert all(config.api_key not in p.read_text() for p in tmp_path.rglob('*.json'))
    # The validated observation is reused without another API call.
    assert vision.analyze(frames,tmp_path)==result and len(calls)==2


@pytest.mark.parametrize('bad',[
    'not JSON', '{}', '{"has_burned_subtitles":true,"summary_zh":null,"subtitle_regions":[],"regions":[]}',
    json.dumps(observation(True)|{'subtitle_regions':[]}),
    json.dumps(observation(False)|{'subtitle_regions':[[0,.8,1,.95]]}),
    json.dumps(observation()|{'has_burned_subtitles':'false'}),
    json.dumps(observation()|{'subtitle_regions':[[0,0,2,1]]}),
])
def test_invalid_observations_stop_after_two_requests_without_caching_absence(setup,tmp_path,monkeypatch,bad):
    client,frames,_=setup;calls=[]
    monkeypatch.setattr(client,'_request_translation',lambda *a,**k:(calls.append(1) or bad))
    with pytest.raises(vision.VisionAnalysisError,match='不能据此认定没有内嵌字幕'):
        vision.analyze(frames,tmp_path)
    assert len(calls)==2 and not list(tmp_path.glob('vision-*.json'))
    assert len(list(tmp_path.glob('vision-*/*/*.json')))==2


def test_optional_bad_logo_does_not_discard_valid_subtitles(setup,tmp_path,monkeypatch):
    client,frames,_=setup;calls=[]
    logo={'kind':'logo','certainty':'high','bbox':[.8,0,1,.1],'frame_ids':[0,1]}
    value=observation()|{'regions':[
        logo|{'bbox':[.015,.30,.11,.11]},logo|{'frame_ids':[99]},logo]}
    monkeypatch.setattr(client,'_request_translation',lambda *a,**k:(calls.append(1) or json.dumps(value)))
    result=vision.analyze(frames,tmp_path)
    assert result['has_burned_subtitles'] is True and result['subtitle_regions']==value['subtitle_regions']
    assert calls==[1] and len(result['exclusion_proposals'])==1
    assert result['exclusion_proposals'][0]['bbox']==logo['bbox']
    assert [r['field'] for r in result['rejected_proposals']]==['regions[0].bbox','regions[1].frame_ids']


def test_repair_identifies_bad_required_subtitle_box(setup,tmp_path,monkeypatch):
    client,frames,_=setup;calls=[]
    replies=iter([observation()|{'subtitle_regions':[[.015,.30,.11,.11]]},observation()])
    monkeypatch.setattr(client,'_request_translation',lambda *a,**k:(calls.append(a[2]) or json.dumps(next(replies))))
    assert vision.analyze(frames,tmp_path)['request_attempts']==2
    correction=calls[1]['messages'][-1]['content']
    assert 'subtitle_regions[0]' in correction and 'y0<y1' in correction


def test_network_failure_is_not_retried_or_recorded_with_credentials(setup,tmp_path,monkeypatch):
    client,frames,config=setup;calls=[]
    def request(*a,**k):
        calls.append(1);raise RuntimeError('upstream body '+config.api_key)
    monkeypatch.setattr(client,'_request_translation',request)
    with pytest.raises(vision.VisionAnalysisError,match='服务请求失败') as exc:
        vision.analyze(frames,tmp_path)
    assert len(calls)==1 and config.api_key not in str(exc.value)
    assert all(config.api_key not in p.read_text() for p in tmp_path.rglob('*.json'))


def test_same_frames_with_new_ocr_evidence_are_a_distinct_observation(setup,tmp_path,monkeypatch):
    client,frames,_=setup;calls=[]
    def request(*a,**kw):
        calls.append(a[2]);return json.dumps(observation())
    monkeypatch.setattr(client,'_request_translation',request)
    vision.analyze(frames,tmp_path)
    data={'frames':[{'texts':[{'text':'각자 메시지를 쓰자고','bbox':[0,80,100,95]}]}]}
    vision.analyze(frames,tmp_path,data)
    assert len(calls)==2 and '각자 메시지를 쓰자고' in calls[-1]['messages'][0]['content'][-1]['text']
    assert len(list(tmp_path.glob('vision-*.json')))==2


def test_unknown_is_preserved_and_receipts_never_overwrite_previous_failure(setup,tmp_path,monkeypatch):
    client,frames,_=setup
    monkeypatch.setattr(client,'_request_translation',lambda *a,**k:'invalid')
    with pytest.raises(vision.VisionAnalysisError):vision.analyze(frames,tmp_path)
    before={p:p.read_bytes() for p in tmp_path.rglob('*.json')}
    monkeypatch.setattr(client,'_request_translation',lambda *a,**k:json.dumps(observation(None)))
    result=vision.analyze(frames,tmp_path)
    assert result['has_burned_subtitles'] is None
    assert all(p.read_bytes()==value for p,value in before.items())
