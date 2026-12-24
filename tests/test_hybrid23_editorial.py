import copy

from video_translate.hybrid23 import editorial as e
from video_translate.models import SubtitleCue


def evidence():
    rows = [
        dict(order=0, a=0, b=3000, role='D', ids=[4], t='드디어'),
        dict(order=1, a=0, b=3000, role='D', ids=[5], t='도착한 두 사람'),
        dict(order=2, a=1000, b=3000, role='D', ids=[6], source='asr310',
             cue=9, t='방금 왔어요\n- 진짜요?'),
    ]
    trace = dict(rows=rows, spans=[dict(r,id=r['ids'][0]) for r in rows])
    timeline, items = e.blocks(trace, {})
    src = [SubtitleCue(i+1,a/1000,b/1000,'\n'.join(r['t'] for r in live))
           for i,(a,b,live) in enumerate(timeline)]
    zh = [SubtitleCue(1,0,1,'终于\n到达的两人'),
          SubtitleCue(2,1,3,'终于\n到达的两人\n刚到\n- 真的吗？')]
    items[0].update(semantic=dict(role='caption',confidence=95),
                    picture=dict(role='caption',confidence=95))
    return trace,timeline,items,src,zh


def test_lifetime_and_interjection():
    trace,timeline,items,src,zh = evidence()
    assert len(items)==1 and items[0]['voice']==['방금 왔어요\n- 진짜요?']
    before = copy.deepcopy(trace)
    assert e.project(timeline,items,src,zh)=={
        1:'[终于到达的两人]',2:'[终于到达的两人]\n刚到\n- 真的吗？'}
    revised = e.change_roles(trace,items)
    assert revised['rows'][2]['t']==trace['rows'][2]['t']
    assert [s['role'] for s in revised['spans']]==['C','C','D']
    assert trace==before
    assert not e.project(timeline,items,src,zh,protected={2})
    assert not e.project(timeline,items,src,zh[:1]+[SubtitleCue(2,1,3,'混在一起\n- 真的吗？')])


def test_no_automatic_role_change_for_exact_speech_or_conflicting_visual_vote():
    _,tl,items,src,zh=evidence()
    item=items[0]
    item['q']='드디어 도착한 두 사람'
    assert not e.project(tl,items,src,zh)
    item['q']=''
    item['semantic']['role']='distinct'
    item['accept']=dict(role='caption',confidence=99)
    assert not e.project(tl,items,src,zh)
    item['semantic']['role']='caption'
    item['picture']['role']='spoken'
    assert not e.project(tl,items,src,zh)
    item.pop('picture')
    assert not e.project(tl,items,src,zh)


def test_duplicate_votes_and_text_injection_cannot_edit_speech():
    _,tl,items,src,zh=evidence()
    vote=dict(id=1,role='caption',confidence=99,text='overwrite')
    assert not e._votes(items,dict(decisions=[vote,vote]))
    assert 'text' not in e._votes(items,dict(decisions=[vote]))[1]
    zh[1]=SubtitleCue(2,1,3,'终于\n到达的两人\n我到了\n我到了')
    assert e.project(tl,items,src,zh)[2].endswith('我到了\n我到了')


def test_acceptance_recovers_missed_overlay_and_checks_later_edits(tmp_path,monkeypatch):
    from scripts import asr_review_agent
    monkeypatch.setattr(asr_review_agent, "llm_json", lambda *args: {"decisions":[]})
    trace,_,_,src,zh=evidence()
    def decide(stage,batch):
        role='spoken' if stage=='semantic' else 'caption'
        return dict(decisions=[dict(id=r['id'],role=role,confidence=90) for r in batch])
    monkeypatch.setattr(e,'text_reviewer',lambda *args:decide)
    monkeypatch.setattr(e,'visual_reviewer',lambda *args:decide)
    trace=e.source_review(trace,{},None,tmp_path)
    changes,audit=e.delivery_review(trace,{},None,tmp_path,src,zh)
    assert changes[2].endswith('刚到\n- 真的吗？')
    assert audit['changed']==[1,2] and audit['missing']==[]
    assert [r['id'] for r in e.role_issues(audit,src,zh,{1})]==[2]
