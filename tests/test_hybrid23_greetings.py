from video_translate.hybrid23 import greetings as g
from video_translate.hybrid23.crosscheck import cases
from video_translate.hybrid23.layout import paired_states
from video_translate.models import SubtitleCue
from video_translate.translate.volcengine import _build_payload


def data():
    rows = [
        dict(a=0,b=1000,t='감사합니다.',source='asr310',cue=1,role='D'),
        dict(a=1000,b=2000,t='[방송 종료]',role='C'),
        dict(a=1000,b=2000,t='아니,',source='asr310',cue=2,role='D'),
        dict(a=2700,b=4000,t='지금 뭐예요?',source='asr310',cue=3,role='D'),
    ]
    for i, row in enumerate(rows):
        row.update(order=i,ids=[i])
    trace={'rows':rows,'dialogue_audit':{'checks':[{'id':i} for i in (1,2,3)]}}
    words={'wh':[[1900,2450,'아니']], 'q':[[2650,2850,'아니']]}
    return trace,words


def observe(*args):
    return dict(gesture='wave',different_scene=True,confidence=96)


def decide(name,prompt,item):
    assert '아뇨' in prompt and '안녕' in prompt
    return dict(id=item['id'],intent='farewell',confidence=95)


def test_next_scene_does_not_supply_this_word():
    trace,words=data()
    case=next(c for c in cases(trace,words,[]) if c['id']==2)
    assert case['wh']==case['q']==[]
    result=g.review(trace,words,observe,decide)
    assert result[0]['status']=='farewell'
    words['q'].append([1130,1400,'아니요'])
    assert not g.review(trace,words,observe,decide)


def test_thanks_is_not_enough():
    trace,words=data()
    for answer in (None,dict(gesture='other',different_scene=True,confidence=99),
                   dict(gesture='wave',different_scene=False,confidence=98)):
        assert g.review(trace,words,lambda *args:answer,decide)[0]['status']!='farewell'
    assert g.review(trace,words,observe,lambda *a:dict(id=9,intent='farewell',confidence=100))[0]['status']!='farewell'
    trace['rows'][2]['t']='아니, 잠깐만요'
    assert not g.review(trace,words,observe,decide)


def test_correct_only_one_unlocked_answer_preserving_caption():
    trace,words=data()
    rows=g.review(trace,words,observe,decide)
    timeline=paired_states(trace['rows'])
    raw=[SubtitleCue(i,a/1000,b/1000,'\n'.join(r['t'] for r in live))
         for i,(a,b,live) in enumerate(timeline,1)]
    dst=[raw[0],SubtitleCue(2,1,2,'[直播结束]\n不是'),raw[2]]
    assert g.project(rows,timeline,raw,dst)=={2:'[直播结束]\n再见'}
    assert not g.project(rows,timeline,raw,dst,{2})
    assert g.project(rows,timeline,raw,dst,traditional=True)=={2:'[直播结束]\n再見'}
    dst[1]=SubtitleCue(2,1,2,'[直播结束]\n不是\n- 等等')
    assert not g.project(rows,timeline,raw,dst)


def test_prompt_examples_only_for_short_replies():
    def prompt(text):
        body=_build_payload([SubtitleCue(1,0,1,text)],{},'doubao-seed-2-1-lite','简体中文',[])
        assert body['thinking']=={'type':'disabled'}
        return body['messages'][1]['content']
    assert '短句辨义示例' in prompt('[마지막]\n안녕!')
    assert '短句辨义示例' not in prompt('아니요, 감사합니다.')
