import hashlib
import json
from pathlib import Path

import pytest

from video_translate.agent import autonomous, ocr_candidates, scene_sources, screen_source_policy, subtitle_questions
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt


def test_coherent_foreign_language_caption_is_not_group_quarantined():
    card = {'id':1,'text':'MUSEUM TOUR - ROOM TWO', 'start':10,'end':13,
            'average_bbox':[0,70,60,85],'average_confidence':.96,'boxes':[{}, {}, {}]}
    noise = {**card,'id':2,'text':'HP 2','end':10.15,'boxes':[{}]}
    protected,groups = ocr_candidates.candidate_groups([card,noise],'japanese',100,100)
    assert protected=={1}
    assert all(1 not in group['track_ids'] for group in groups)


def test_scene_evidence_is_modality_specific_and_does_not_invent_text():
    card={'id':'o1','start':1.1,'end':3.2,'text':'新章节'}
    lyric={'id':'o2','start':1.1,'end':3.2,'text':'曲之副歌'}
    label={'id':'o3','start':1.4,'end':4.0,'text':'徽章上的字'}
    speech={'id':'a0_0','start':1.8,'end':4.0,'text':'真正的对白','from':'local_asr'}
    passed=scene_sources.validate({'decisions':[
        {'id':'o1','role':'caption','frame':1,'text':'模型不得编造替换'},
        {'id':'o2','role':'lyric','frame':1},
        {'id':'o3','role':'object','frame':1},
        {'id':'a0_0','role':'speech','frame':None},
    ],'needs_audio':[]},[card,lyric,label],[speech],[{'time_seconds':0.2},{'time_seconds':2.0}],0,9,9)
    cues,_=scene_sources.compose(passed['keep'])
    assert [(c.start,c.end,c.text) for c in cues]==[(1.1,1.8,'[新章节]'),(1.8,3.2,'[新章节]\n真正的对白'),(3.2,4.0,'真正的对白')]
    unanchored=scene_sources.validate({'decisions':[{'id':'o1','role':'caption','frame':0}], 'needs_audio':[]},
        [card,lyric,label],[],[{'time_seconds':.2}],0,9,9)
    assert unanchored['unresolved']==['o1','o2','o3'] and not unanchored['keep']
    with pytest.raises(ValueError):
        scene_sources.validate({'decisions':[{'id':'o1','role':'speech'}], 'needs_audio':[]},[card],[],[],0,9,9)


def _screen_track(ident,text,l,t,r,b,role='screen_dialogue',start=4.2,end=7.3):
    return {'id':ident,'start':start,'end':end,'role':role,'text':text,'bbox':[l,t,r,b]}


def test_scene_joins_ocr_words_left_to_right_not_in_track_id_order():
    rows=[_screen_track('o1','할까요?',313,311,374,352),
          _screen_track('o2','한명씩',180,310,252,354),
          _screen_track('o3','일단',88,309,170,353),
          _screen_track('o4','싸인을',261,312,305,351)]
    result,_=scene_sources.compose(rows)
    assert [(cue.text,cue.start,cue.end) for cue in result]==[('일단 한명씩 싸인을 할까요?',4.2,7.3)]


def test_scene_does_not_flatten_separate_speakers_overlay_or_audio():
    rows=[_screen_track('o1','别走！',100,200,170,235),
          _screen_track('o2','这边凉快！',420,200,540,235),
          _screen_track('o3','过了一会儿',100,60,250,98,'caption'),
          _screen_track('o4','乙： 我也来',181,202,284,236),
          {'id':'a1','start':4.2,'end':7.3,'role':'speech','text':'听得见吗？'}]
    cues,_=scene_sources.compose(rows)
    assert cues[0].text.splitlines()==['[过了一会儿]','别走！','这边凉快！','乙： 我也来','听得见吗？']


def test_scene_joins_speaker_tag_and_preserves_unrelated_caption():
    rows=[_screen_track('o4','RYEONG',40,308,94,330,'speaker_label'),
          _screen_track('o3','HAE',39,288,66,309,'speaker_label'),
          _screen_track('o1','준비',111,297,151,334),
          _screen_track('o2','됐어요!',155,298,198,335),
          _screen_track('o5','标题',110,203,177,228,'caption')]
    cues,_=scene_sources.compose(rows)
    assert cues[0].text=='[标题]\nHAE RYEONG: 준비 됐어요!'
    # Old observations classified a partial tag as a caption. Recover only when
    # the complete OCR line at the same time corroborates both name and text.
    legacy=[{**r,'role':'caption'} if r['id']=='o3' else r for r in rows if r['id']!='o4']
    refs=[SubtitleCue(1,4.2,7.3,'HAE RYEONG: 준비 됐어요!')]
    assert scene_sources.compose(legacy,speaker_references=refs)[0][0].text==cues[0].text
    wrong=[SubtitleCue(1,4.2,7.3,'HAE RYEONG: 아무도 없어요!')]
    assert '[HAE]' in scene_sources.compose(legacy,speaker_references=wrong)[0][0].text


def test_scene_can_bridge_word_gaps_only_with_corroborating_ocr_line():
    a=_screen_track('o9','추첨자를 뽑아서',100,300,195,337,start=4.2)
    b=_screen_track('o1','하겠습니다.',420,302,580,337,start=4.7)
    unrelated=_screen_track('o2','저도요!',405,45,500,78,start=4.7)
    refs=[SubtitleCue(1,4.2,7.3,'HAE RYEONG: 추첨자를 뽑아서 4분께 드리도록 하겠습니다.')]
    cues,_=scene_sources.compose([b,a,unrelated],speaker_references=refs)
    assert cues[-1].text=='저도요!\n추첨자를 뽑아서 하겠습니다.'  # No missing words inserted.
    assert scene_sources.compose([a,b])[0][-1].text=='추첨자를 뽑아서\n하겠습니다.'


def test_scene_reads_saved_word_mapping_in_video_time(tmp_path):
    words=tmp_path/'words.json'
    cues=tmp_path/'cues.asr2.json'
    words.write_text(json.dumps({'words':[{'index':7,'start':1,'end':1.3,'text':'보고'},
                                        {'index':9,'start':1.4,'end':1.8,'text':'싶어'}]}))
    cues.write_text(json.dumps({'cues':[{'index':1,'start':1,'end':1.8,'text':'보고 싶어','word_indexes':[7,9]}]}))
    observation={'workspace':str(tmp_path),'audio_path':str(tmp_path/'audio.wav'),
                 'window':[10,20],'cues':[{'start':11,'end':11.8,'text':'보고 싶어'}]}
    state={'audio_observations':[observation],'sources':{}}
    before=words.read_bytes(),cues.read_bytes()
    voice=scene_sources.voice_candidates(state,10,20,30)
    assert [(w['start'],w['end']) for w in voice[0]['words']]==[(11,11.3),(11.4,11.8)]
    proof=scene_sources.validate({'decisions':[{'id':'a0_0','role':'speech','words':[1,2]}],
                                 'needs_audio':[]},[],voice,[],10,20,30)
    assert (proof['keep'][0]['start'],proof['keep'][0]['text'])==(11.4,'싶어')
    assert (words.read_bytes(),cues.read_bytes())==before and 'words' not in observation['cues'][0]
    observation['cues'][0]['text']='다른 말'
    assert 'words' not in scene_sources.voice_candidates(state,10,20,30)[0]


def test_bad_trim_or_audio_request_does_not_discard_valid_scene_evidence():
    card={'id':'o1','start':1.1,'end':3.2,'text':'新章节'}
    voice=[{'id':'a0_0','start':1.8,'end':4.0,'text':'缺少词轴'},
           {'id':'a0_1','start':3.2,'end':5.0,'text':'有效整句'}]
    report=scene_sources.validate({'decisions':[{'id':'o1','role':'caption','frame':0},
        {'id':'a0_0','role':'speech','words':[0,3]},{'id':'a0_1','role':'speech'}],
        'needs_audio':[[3,4],[4,8]]},[card],voice,[{'time_seconds':2}],0,10,10)
    assert [r['id'] for r in report['keep']]==['o1','a0_1']
    assert report['unresolved']==['a0_0'] and report['needs_audio']==[[4,8]]
    assert [r['field'] for r in report['rejected_decisions']]==['words','needs_audio[0]']


def test_malformed_scene_is_skipped_not_approved_after_same_evidence_failure():
    state={'probe':{'duration':60},'scene_reviews':{'0':{'needs_audio':[]}},
           'scene_review_failures':{'1':{'audio_observation_count':0}}}
    assert scene_sources.pending(state)==[1,2]
    assert scene_sources.reviewable(state)==[2]
    state['audio_observations']=[{'window':[20,28]}]
    assert scene_sources.reviewable(state)==[1,2]


def test_reused_scene_progress_does_not_reselect_the_same_source(monkeypatch):
    state={'execution_policy':{'reuse_scene_evidence':True},'sources':{'mixed_1':{'checked':True}}}
    monkeypatch.setattr(scene_sources,'valid',lambda state,source:bool(source.get('checked')))
    assert autonomous.reuse_scene_evidence_call(state,{'select_source'})['tool']=='select_source'
    state['selected']='mixed_1'
    assert autonomous.reuse_scene_evidence_call(state,{'select_source','inspect'})['tool']=='inspect'
    assert autonomous.reuse_scene_evidence_call(state,{'select_source','glossary'})['tool']=='glossary'


def test_scene_mixed_gate_requires_all_windows_and_genuine_evidence(tmp_path):
    old=tmp_path/'old.srt';old.write_text('1\n00:00:01,000 --> 00:00:03,000\n初始OCR\n')
    state={'screen_source_policy_version':1,'scene_source_policy_version':1,'controller_version':2,'counts':{},
        'probe':{'duration':32},'media':'test.mp4','ocr_raw':{'tracks_sha256':'raw-digest'},'ocr_refined':'ocr_1',
        'screen_role_review':{'screen_text_role':'mixed'},
        'screen_observations':[{'frames':[{'time_seconds':t} for t in (1,9,20,30)],'has_burned_subtitles':True}],
        'sources':{'ocr_1':{'path':str(old),'kind':'ocr'}},'selected':'ocr_1','inspection':{'cues':[]}}
    assert 'review_scene_source' in {t.name for t in autonomous.ready(state)}
    assert screen_source_policy.block_reason(state,'glossary')
    first={'window':[0,20],'raw_sha256':'raw-digest','needs_audio':[], 'unresolved':[],'keep':[
        {'id':'o1','role':'caption','start':1,'end':3,'text':'现场节目'}]}
    second={'window':[20,32],'raw_sha256':'raw-digest','needs_audio':[[23,28]],'unresolved':['a0_0'],'audio_observation_count':0,'keep':[]}
    state['scene_reviews']={'0':first,'1':second}
    assert scene_sources.reviewable(state)==[]
    state['audio_observations']=[{'window':[24,29],'cues':[]}]
    assert scene_sources.reviewable(state)==[1]
    with pytest.raises(ValueError,match='补听'):
        scene_sources.assemble(state,tmp_path)
    second.update(needs_audio=[],keep=[{'id':'a0_0','role':'speech','from':'local_asr','start':24,'end':28,'text':'现场发言'}])
    path,proof=scene_sources.assemble(state,tmp_path)
    assert [c.text for c in read_srt(path)]==['[现场节目]','现场发言']
    state['sources']['mixed_2']={'kind':'mixed','path':str(path),'scene_proof':proof}
    assert not screen_source_policy.block_reason(state,'select_source',{'source_id':'mixed_2'})
    state['selected']='mixed_2'
    assert not screen_source_policy.block_reason(state,'glossary')
    path.write_text('tampered')
    assert screen_source_policy.block_reason(state,'finish')


def test_dialogue_with_object_text_promotes_only_new_anchored_tasks():
    state={'controller_version':2,'evidence_translation_version':1,'scene_source_policy_version':1,
           'screen_source_policy_version':1,'language':'korean','media':'video.mp4','probe':{'duration':60},
           'ocr_raw':{'tracks_sha256':'raw'},'ocr_refined':True,'sources':{'ocr_1':{'kind':'ocr'}},'selected':'ocr_1',
           'screen_observations':[{'frames':[{'time_seconds':t} for t in (0,18,37,58)],'has_burned_subtitles':True}],
           'screen_role_review':{'screen_text_role':'dialogue','rejected_proposals':[
               {'kind':'caption','bbox':[0,.8,1,.9],'frame_ids':[1,2]},
               {'kind':'object_text','bbox':[.4,.3,.8,.8],'frame_ids':[1,2]}]}}
    assert scene_sources.needs_review(state)
    names={t.name for t in autonomous.ready(state)}
    assert 'review_scene_source' in names and 'transcribe_clip' not in names and 'glossary' not in names
    assert screen_source_policy.block_reason(state,'glossary')
    assert autonomous.scene_progress_call(state,names,True)['tool']=='review_scene_source'
    legacy={**state,'evidence_translation_version':None}
    assert not scene_sources.needs_review(legacy)
    clean={**state,'screen_role_review':{'screen_text_role':'dialogue','rejected_proposals':[]}}
    assert not scene_sources.needs_review(clean)
    scoped={**state,'execution_policy':{'verification_only':True}}
    assert not scene_sources.needs_review(scoped)


def test_scene_only_requests_declared_audio_and_uses_local_crosscheck():
    state={'controller_version':2,'evidence_translation_version':1,'language':'korean',
           'scene_source_policy_version':1,'screen_source_policy_version':1,
           'media':'video.mp4','probe':{'duration':20},'screen_role_review':{'screen_text_role':'mixed'},
           'screen_observations':[{'frames':[{'time_seconds':t} for t in (0,5,11,19)],'has_burned_subtitles':True}],
           'ocr_raw':{'tracks_sha256':'raw'},'ocr_refined':True,'sources':{},
           'scene_reviews':{'0':{'needs_audio':[[12,18]],'audio_observation_count':0}}}
    names={t.name for t in autonomous.ready(state)}
    call=autonomous.scene_progress_call(state,names,True)
    assert autonomous.validate_call(call,state)==('transcribe_clip',{'start':12,'end':18})
    with pytest.raises(autonomous.EvidenceRequired,match='具体对白缺口'):
        autonomous.validate_call({'tool':'transcribe_clip','args':{'start':7,'end':13}},state)
    state['audio_observations']=[{'window':[12,18],'audio_sha256':'same','cues':[],
                                'crosscheck':{'status':'done','audio_sha256':'same','text':'아 네 보고 싶어요 내일 봐요'}}]
    keep=[{'id':'a0_0','window':[12,18],'from':'local_asr','role':'speech','text':'보고 싶어요'},
          {'id':'a0_1','window':[12,18],'from':'local_asr','role':'speech','text':'전혀 다른 내용'},
          {'id':'o1','role':'caption','text':'标题'}]
    report=scene_sources.require_corroborated_speech({'keep':keep,'roles':{},'unresolved':[]},state)
    assert [row['id'] for row in report['keep']]==['a0_0','o1']
    assert report['unresolved']==['a0_1']


def test_static_narration_dedup_does_not_erase_independent_title():
    records=[
        {'id':'o1','role':'caption','start':1,'end':20,'text':'我们感谢每位观众一直以来的鼓励'},
        {'id':'o2','role':'caption','start':1,'end':20,'text':'观众问答会'},
        {'id':'a1_0','role':'speech','from':'local_asr','start':2,'end':5,'text':'感谢每位观众一直以来的鼓励'},
    ]
    kept,removed=scene_sources._separate_static_narration(records)
    assert removed=={'o1':['a1_0']}
    assert {r['id'] for r in kept}=={'o2','a1_0'}


def test_automatic_caption_is_not_voice_evidence_without_local_confirmation():
    row={'id':'v0_1','role':'speech','automatic_caption':True,'start':8,'end':11,'text':'对话文字'}
    proof={'window':[0,20],'keep':[row],'roles':{'v0_1':'speech'},'unresolved':[],'needs_audio':[]}
    fixed=scene_sources.require_audio_for_automatic_caption(proof,{'probe':{'duration':25}})
    assert fixed['unresolved']==['v0_1'] and fixed['needs_audio']==[[0,20]] and not fixed['keep']
    proof={'window':[0,20],'keep':[row],'roles':{'v0_1':'speech'},'unresolved':[],'needs_audio':[]}
    state={'probe':{'duration':25},'audio_observations':[{'window':[4,15],'cues':[{'start':8,'end':11,'text':'对话文字'}]}]}
    accepted=scene_sources.require_audio_for_automatic_caption(proof,state)
    assert accepted['keep']==[row] and not accepted['needs_audio']


def test_saved_source_answers_close_the_same_issue_and_stay_scoped(tmp_path):
    path=tmp_path/'source.srt';path.write_text('1\n00:00:11,000 --> 00:00:14,000\n보고 싶어\n')
    question={'source_id':'captions_1','cue_id':1,'message':'这里是歌词吗？','question_type':'source'}
    state={'controller_version':2,'sources':{'captions_1':{'path':str(path)},
           'captions_2':{'path':str(path)}},'user_clues':['这是很轻的说话声'],
           'events':[{'tool':'ask_user','status':'done','args':question},{'tool':'user_input','status':'received'}]}
    call=autonomous.normalize_call({'tool':'ask_user','args':{'source_id':'captions_1',
                                   'cue_ids':[1],'question':'这里是有人说话吗？'}})
    with pytest.raises(autonomous.EvidenceRequired,match='已经收到'):
        autonomous.validate_call(call,state)
    assert autonomous.validate_call({**call,'args':{**call['args'],'source_id':'captions_2'}},state)[0]=='ask_user'
    assert scene_sources.source_clues_for_window(state,10,20)[0]['clue']=='这是很轻的说话声'
    assert not scene_sources.source_clues_for_window(state,20,30)
    state['events'].append({'tool':'user_input','status':'received','question_type':'source','has_clue':False,
                           'source_reply':{**question,'source_id':'captions_2','confirmed_text':'보고 싶어'}})
    assert subtitle_questions.answered_sources(state)[('cue','captions_1',1)]['clue']=='这是很轻的说话声'
    assert subtitle_questions.answered_sources(state)[('cue','captions_2',1)]['confirmed_text']=='보고 싶어'


def test_audio_reuse_blocks_same_window_and_small_shifts_not_other_scenes():
    state={'controller_version':2,'media':'saved.mp4','probe':{'duration':100},'audio_observations':[
        {'window':[40,55],'cues':[]},{'window':[44,56],'cues':[]}]}
    def validate(a,b):
        return autonomous.validate_call({'tool':'transcribe_clip','args':{'start':a,'end':b}},state)
    with pytest.raises(autonomous.EvidenceRequired,match='已用当前工具'):
        validate(40,55)
    with pytest.raises(autonomous.EvidenceRequired,match='多次重叠'):
        validate(46,52)
    assert validate(60,66)[0]=='transcribe_clip'
    assert validate(29,54)[0]=='transcribe_clip'


def test_mixed_route_prefers_screen_evidence_before_repeating_audio():
    state={'controller_version':2,'screen_source_policy_version':1,'scene_source_policy_version':1,
           'probe':{'duration':20},'media':'video.mp4','language':'korean','frames':[{'path':'frame.jpg'}],
           'screen_observations':[{'frames':[{'time_seconds':t} for t in (1,6,12,18)],'has_burned_subtitles':True}],
           'screen_role_review':{'screen_text_role':'mixed'},'vision':{'has_burned_subtitles':True},
           'events':[{},{}]}
    def next_tool():
        names={t.name for t in autonomous.ready(state)}
        assert not names&{'transcribe_clip','ask_user'}
        return screen_source_policy.mixed_ocr_call(state,names)['tool']
    assert next_tool()=='ocr_trial'
    state['trial']={'accepted':True}
    assert next_tool()=='ocr'
    state['ocr_raw']={'tracks_sha256':'raw-digest'};state['counts']={'ocr':1}
    assert next_tool()=='refine_screen_ocr'
    state['ocr_candidate_review']={'ready':True}
    assert next_tool()=='finalize_screen_ocr'


def test_exhausted_audio_gap_is_audited_and_does_not_block_scene_assembly(tmp_path):
    state={'controller_version':2,'screen_source_policy_version':1,'scene_source_policy_version':1,
           'probe':{'duration':20},'media':'video.mp4','ocr_raw':{'tracks_sha256':'raw-digest'},'ocr_refined':True,
           'screen_role_review':{'screen_text_role':'mixed'},'sources':{},
           'audio_observations':[{'window':[12,18],'cues':[]}]}
    review={'window':[0,20],'raw_sha256':'raw-digest','needs_audio':[[12,18]],'unresolved':['v0_2'],
            'audio_observation_count':0,'keep':[{'id':'o1','role':'caption','start':1,'end':3,'text':'现场节目'}]}
    state['scene_reviews']={'0':review}
    assert not scene_sources.defer_audio_gaps(state,budget_available=False)  # New evidence must be consumed.
    review['audio_observation_count']=1
    assert scene_sources.defer_audio_gaps(state,budget_available=False)
    assert scene_sources.ready_to_assemble(state)
    assert autonomous.scene_progress_call(state,{'assemble_scene_source'},False)['tool']=='assemble_scene_source'
    path,proof=scene_sources.assemble(state,tmp_path)
    assert [cue.text for cue in read_srt(path)]==['[现场节目]']
    assert proof['uncertain_windows'][0]['unverified_audio']==[
        {'window':[12,18],'reason':'local_audio_budget_exhausted'}]
