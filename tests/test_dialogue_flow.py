from video_translate.agent.dialogue_flow import reconcile
from video_translate.models import SubtitleCue


def scene(rows, votes):
    return dict(rows=rows, states=[[1500, 2500, list(range(1, len(rows)+1)), ["a"]]],
                vote=dict(shared_view=False, lines=[
                    dict(id=i, role="say", confidence=97, duplicate=ref)
                    for i, ref in enumerate(votes, 1)]))


def test_retire_only_already_spoken_prefix():
    cues = [SubtitleCue(1, 0, 1.5, "今天来了"),
            SubtitleCue(2, 1.5, 2.5, "[开心]\n今天来了\n我很高兴")]
    trace = dict(rows=[dict(a=0, b=2500, order=1, t="왔어요")],
                 dialogue_audit=dict(checks=[dict(status="covered", b=1500, id=1),
                                             dict(status="kept", a=1500, id=2)]))
    g = scene([[1, "spoken", "왔어요", "今天来了"], [2, "mic", "", "我很高兴"]], [0, 0])
    def run(*locked):
        return reconcile(cues, trace, [g], locked, roles={1: 1})[0]
    assert run()[1].text == "[开心]\n我很高兴"
    assert run(2) == cues
    g["states"][0][3].append("b")
    assert run() == cues
    assert reconcile(cues, trace, [g], roles={})[0] == cues


def test_combined_sentence_requires_both_duplicate_links_and_full_coverage():
    cues = [SubtitleCue(1, 0, 1.5, "大家一起"),
            SubtitleCue(2, 1.5, 2, "大家一起\n大家一起去吃饭"),
            SubtitleCue(3, 2, 2.5, "大家一起去吃饭\n去吃饭")]
    trace = dict(rows=[dict(a=1500, b=2500, order=1, t="같이 밥 먹어요")])
    g = scene([[1, "mic", "", "大家一起"], [2, "screen", "같이 밥 먹어요", "大家一起去吃饭"],
               [3, "mic", "", "去吃饭"]], [0, 1, 2])
    def run(*locked):
        return reconcile(cues, trace, [g], locked)[0]
    assert [c.text for c in run()] == ["大家一起去吃饭"] * 3
    assert run(1) == cues
    g["vote"]["shared_view"] = True
    assert run() == cues
    g["vote"]["shared_view"] = False
    g["vote"]["lines"][2]["duplicate"] = 0
    assert run() == cues
