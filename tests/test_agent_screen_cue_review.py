import base64
import json
from pathlib import Path

import pytest

from video_translate.agent import screen_cue_review as visual
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt


def observation(frame_id, cue_id, quote, keep=()):
    return {'frame_id':frame_id,'cue_id':cue_id,'object_spans':[{'quote':quote,'object':'bib',
            'seen_text':'팀 이름','reason_zh':'印在衣服上的号码布'}], 'protected_quotes':list(keep)}


def test_review_supplies_image_bytes_and_only_cleans_two_frame_agreement(tmp_path):
    src=tmp_path/'source.srt';final=tmp_path/'clean.srt'
    write_srt([SubtitleCue(1,0,1,'잘 가요\n팀 이름'),SubtitleCue(2,2,3,'팀 이름'),
               SubtitleCue(3,3,4,'안녕하세요')],src)
    before=src.read_bytes()
    def extract(p):
        assert p['analyze_ocr'] is False
        return {'time_seconds':p['time_seconds'],'image_data_url':'data:image/jpeg;base64,'+
                base64.b64encode(str(p['time_seconds']).encode()).decode()}
    def request(content):
        assert sum(item['type']=='image_url' for item in content)==4
        assert all(item['image_url']['url'].startswith('data:image/jpeg;base64,') for item in content if item['type']=='image_url')
        rows=[observation(i,1 if i<2 else 2,'팀 이름',['잘 가요'] if i<2 else []) for i in range(4)]
        return json.dumps({'observations':rows}), 'fake-vision'
    result=visual.review(src,[1,2],tmp_path/'input.mp4',4,tmp_path/'review',extract=extract,request=request)
    assert result['findings'][0]['after']=='잘 가요'
    receipt=json.loads(Path(result['report']).read_text())
    assert len(receipt['observations'])==4 and all(Path(f['path']).exists() for f in receipt['frames'])
    changes=visual.apply(src,[result],final)
    assert changes['changed_cue_ids']==[1,2] and changes['removed_cue_ids']==[2]
    assert [(c.index,c.start,c.end,c.text) for c in read_srt(final)]==[(1,0,1,'잘 가요'),(2,3,4,'안녕하세요')]
    assert src.read_bytes()==before
    with pytest.raises(FileExistsError):visual.apply(src,[result],final)
    with pytest.raises(ValueError,match='版本已变化'):visual.apply(final,[result],tmp_path/'bad.srt')


def test_independent_translation_reading_does_not_leak_ocr_or_pick_another_cue(tmp_path):
    cue=SubtitleCue(3,4,6,'OCR-bad')
    def extract(p):
        assert not p['analyze_ocr'] and 4<=p['time_seconds']<6
        return {'time_seconds':p['time_seconds'],'image_data_url':'data:image/jpeg;base64,YQ=='}
    def request(content):
        assert 'OCR-bad' not in str(content)
        assert sum(c['type']=='image_url' for c in content)==2
        return json.dumps({'readings':[{'frame_id':0,'text':'오'},{'frame_id':1,'text':'오늘'}]}),'test'
    result=visual.read_for_translation(cue,'video',10,tmp_path/'frames',extract=extract,request=request)
    assert [f['text'] for f in result['frames']]==['오','오늘']
    assert result['frames'][1]['time_seconds']>5.5
    with pytest.raises(ValueError):
        visual.read_for_translation(cue,'video',10,tmp_path/'bad',extract=extract,
            request=lambda c:('{"readings":[{"frame_id":1,"text":"x"},{"frame_id":0,"text":"y"}]}','test'))


def test_single_frame_or_protected_overlap_never_authorizes_deletion():
    cues=[SubtitleCue(1,0,2,'잘 가요\n팀 이름')]
    frames=[{'frame_id':i,'cue_id':1,'sha256':str(i)} for i in range(2)]
    first=observation(0,1,'팀 이름')
    second=observation(1,1,'팀 이름',['이름'])
    for rows in ([first,second],[first,{**second,'object_spans':[],'protected_quotes':[]}]):
        assert visual.validate({'observations':rows},frames,cues)[1][0]['object_quotes']==[]
    with pytest.raises(ValueError,match='引用必须唯一'):
        visual.validate({'observations':[first,observation(1,1,'invented')]},frames,cues)
    with pytest.raises(ValueError,match='不对应'):
        visual.validate({'observations':[first,observation(1,2,'팀 이름')]},frames,cues)


def test_repeated_text_is_a_hint_not_permission():
    cues=[SubtitleCue(i,i,i+.9,'사장님이 누구니') for i in range(1,5)]
    assert visual.suggest(cues)==[{'sample_text':'사장님이 누구니','cue_ids':[1,2,3,4],'count':4}]


def test_removing_all_object_text_does_not_leave_stray_punctuation():
    assert visual.clean_text('[진짜 자막]\n[ABCD]', ['ABCD'])=='[진짜 자막]'
    assert visual.clean_text('첫번째, 두번째',['첫번째','두번째'])==''
    assert visual.clean_text('말: [웃음 물체]대화',['물체'])=='말: [웃음]대화'


def test_neighboring_variants_require_fresh_frames_and_respect_author():
    rows=[dict(index=i,text=text,start=i,end=i+1) for i,text in enumerate(
        ['BRNO','BRND','[BRN0]','[한국어]','BRAND','매장'],1)]
    rows.append(dict(index=7,text='BRND',start=50,end=51))
    reports=[{'findings':[dict(cue_id=2,object_quotes=['BRND'],
              object_evidence=[dict(quote='BRND',seen_text='BRAND')])]}]
    assert visual.neighboring_candidates(rows,reports,excluded={5})==[1,3]
    assert visual.neighboring_candidates(rows,[])==[]
