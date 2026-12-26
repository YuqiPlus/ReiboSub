from copy import deepcopy
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from video_translate.agent import inplace
from video_translate.subtitle.inplace import recovery, fusion, v2


def example():
    screen = dict(sid=4, role="dialogue", text="明天发给你", ko="내일 보내 줄게",
                  start=0, end=1300, box=[1,2,3,4])
    p = dict(id=1, ms=[100,1200], ko="제가 내일 보내 줄게", before=[], after=[], memory=[],
             simultaneous=[[4, "dialogue", screen["ko"], screen["text"]]])
    vote = [1, p["ko"], "我明天发给你", "same", [4], "同句"]
    return screen, dict(item=p, first=vote, second=vote, dispute=vote, selected=vote, action="bottom")


def test_subject_requires_agreement_coverage_and_real_dialogue():
    screen, entry = example()
    assert fusion.implicit_subject(entry, [screen]) == 4
    for changed in [dict(role="note"), dict(start=1000), dict(text="")]:
        assert not fusion.implicit_subject(entry, [dict(screen, **changed)])
    assert not fusion.implicit_subject(dict(entry, dispute=None), [screen])
    entry["item"]["ko"] = entry["first"][1] = "아니 내일 보내 줄게"
    assert not fusion.implicit_subject(entry, [screen])


def test_unusable_rewrite_does_not_replace_translation_or_break_siblings(monkeypatch):
    _, e = example()
    rows = [dict(box=None, cues=[1], ko=e["item"]["ko"], text="我明天发给你")]
    class Client:
        def __init__(self, *args, **kwargs):
            pass
        def semantic(self, prompt, payload):
            return {"rows":[[1, "missing placeholder", "明天发给你"]]}
    monkeypatch.setattr(fusion, "VisualReview", Client)
    fusion.references(Path("demo.mp4"), Path("."), 1, {"overview":{}, "terms":{}}, rows, [e], True)
    assert rows[0]["text"] == "我明天发给你"
    assert e["reference_rejected"] == "kept_valid_translation"


def test_manual_response_persisted_and_bound_to_question(tmp_path):
    screen, e = example()
    e.update(action="pending", unresolved="没有有效候选")
    log = dict(utterances=[e])
    root = tmp_path / ".work/inplace-1"
    folder = root / "review/human"
    folder.mkdir(parents=True)
    assert not recovery.resolve(folder, "fusion", [screen], log)
    item, = inplace.pending_reviews(root)
    session = SimpleNamespace(status="waiting", phase="inplace_review", result={"task_id":"demo"},
        id="test", payload={"extraction_preference":"inplace"}, logs=[])
    resumed = []
    app = SimpleNamespace(_session_task_is_current=lambda s: True, _session_run_generation=lambda s:1,
        _task_yaml_path=lambda t:tmp_path/"task.yaml", _ensure_under_root=lambda p:None,
        _LOCK=threading.RLock(), _run_agent_async=lambda i,fn: resumed.append(i))
    payload = dict(action="inplace_decision", choice="edit", text="明天我发给你", token=item["token"])
    with pytest.raises(ValueError):
        inplace.answer(session,app,dict(payload,token="stale"))
    with pytest.raises(ValueError):
        inplace.answer(session,app,dict(payload,text="{bad}"))
    inplace.answer(session,app,payload)
    assert resumed == ["test"] and not inplace.pending_reviews(root)
    with pytest.raises(ValueError):
        inplace.answer(session,app,payload)
    for _ in range(2):
        rows, copy = [screen], deepcopy(log)
        assert recovery.resolve(folder,"fusion",rows,copy)
        v2.validate(rows,copy)
        assert rows[1]["text"] == "明天我发给你"
        assert copy["utterances"][0]["item"]["human"]["choice"] == "edit"


def test_caption_cannot_be_used_as_voice_by_accident():
    _, e = example()
    e["item"]["simultaneous"][0][1] = "note"
    item = recovery.ticket("fusion",dict(e,unresolved="missing"),None)
    for action in ("keep", "covered"):
        with pytest.raises(ValueError):
            recovery.decision(item,action,"")


def test_full_title_has_priority_over_shorter_names_only_on_standalone_cards():
    row = dict(ko="··민수의 하루··", text="民秀的一天", box=[1,2,3,4])
    cards = [row, dict(row, human=True), dict(row, ko="민수의 하루에서"),
             dict(row, tile=True), dict(row, box=None)]
    fusion.enforce_standalone_titles(cards, {"민수의 하루":"《民秀日记》", "민수":"民秀"})
    assert [r["text"] for r in cards] == ["《民秀日记》"] + ["民秀的一天"] * 4
