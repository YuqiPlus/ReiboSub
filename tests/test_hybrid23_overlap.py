from video_translate.agent.dialogue_overlap import (
    candidates, apply_pairs, inspect_pairs, repeated_words, choose,
)
from video_translate.hybrid23.pair import fuse
from video_translate.hybrid23.context import SceneReview
from video_translate.hybrid23.evidence import Evidence
from video_translate.models import SubtitleCue
from video_translate.translate.volcengine import dialogue_collisions


def test_same_utterance_near_spelling_needs_coverage_not_just_a_vote():
    from copy import deepcopy
    line = dict(order=0, ids=[0], role="D", a=100, b=1800, t="오늘은 정말 재미있어")
    screen = dict(rows=[line], spans=[dict(line, id=0, xy=[110,400])])
    evidence = Evidence([(t, [([50,390,170,410], line['t'], .99)]) for t in (200,1200)])
    speech = dict(q=[(0,1800,"오늘은 정말 재밌어")], turns=[(0,1800,"A")])
    original = deepcopy(screen)
    def run(action):
        def ask(name, *_):
            vote = action if name.startswith("coverage-") else "audio"
            return dict(decisions=[dict(id=1,action=vote,confidence=95)])
        ctx = SceneReview(evidence,speech,"",ask)
        return fuse(screen,[(0,1900,"오늘은 정말 재밌어")],context=ctx)
    assert len(run("distinct")["rows"]) == 2
    assert len(run("same")["rows"]) == 1
    speech["turns"].append((300,1600,"B"))
    assert len(run("same")["rows"]) == 2
    assert screen == original


def test_only_the_matching_copy_is_hidden_not_captions_or_other_voices():
    slots = [("[화면]", "C"), ("어디 가셨어요?", "D"), ("어디 가셨어요", "D")]
    rows = [dict(order=i,ids=[i],t=t,role=r,a=0,b=2000) for i,(t,r) in enumerate(slots)]
    rows[2].update(source="asr310",cue=1)
    src=[SubtitleCue(1,0,2,"\n".join(t for t,_ in slots))]
    dst=[SubtitleCue(1,0,2,"[画面]\n去哪了？\n去哪了？")]
    def find(turns,excluded=()):
        return candidates(src,dst,dict(rows=rows), turns,excluded)
    solo=[(0,2000,'a')]
    assert apply_pairs(dst,find(solo))=={1:"[画面]\n去哪了？"}
    assert not apply_pairs(dst,find(solo+[(20,1500,'b')]))
    assert not find(solo,{1})
    items=find(solo)
    inspect_pairs(items,lambda *_:dict(decisions=[dict(id=1,action="keep",confidence=99)]))
    assert not apply_pairs(dst,items)
    rows[0]['t']='[不同版本]'
    assert not find(solo)


def test_same_translation_is_not_permission_to_delete_independent_lines():
    text = "저는 선생님입니다\n동생은 요리사예요"
    assert dialogue_collisions(text,"我是老师\n我是老师")=={0,1}
    assert not choose(dict(audio=["오늘은 안 가요","今天去"],screen=["오늘은 가요","今天去"],
                           speakers=1,score=.97,decision="same",confidence=100))
    assert repeated_words("가자 가자.", "走吧\n走吧")=="走吧，走吧"
    assert repeated_words("가자\n가자", "走吧\n走吧")=="走吧\n走吧"


def test_continuation_stops_at_gap_or_protected_cue():
    from video_translate.agent.dialogue_overlap import extend_line
    src = [SubtitleCue(i, i, i+1, "지금 어디가요") for i in range(1,5)]
    dst = [SubtitleCue(i, i, i+1, "现在去哪") for i in range(1,5)]
    edits = {}
    extend_line(src,dst,edits,{3},2,"지금 어디가요","现在去哪","现在去哪儿")
    assert edits == {1:["现在去哪儿"]}
    src[2] = SubtitleCue(3,3.2,4,"지금 어디가요")
    edits.clear()
    extend_line(src,dst,edits,set(),2,"지금 어디가요","现在去哪","现在去哪儿")
    assert edits == {1:["现在去哪儿"]}
