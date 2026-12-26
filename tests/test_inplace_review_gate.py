import hashlib
import json
from types import SimpleNamespace

import pytest

from video_translate.agent import inplace
from video_translate.subtitle.inplace import fusion, source, speech_guard


def test_roles_use_synchronous_words_not_a_model_guess():
    p = dict(ko="같이 가자", master=["같이 가자"], q="같이 가자", wh="가", visual="note")
    assert source.reconcile(p, [0, p["ko"], "note", ""])[0] == "dialogue"
    p.update(ko="어느 날 아침", visual="dialogue")
    assert source.reconcile(p, [0, p["ko"], "dialogue", "없는 말"])[0] == "uncertain"


def test_consensus_on_caption_cannot_hide_voice():
    p = dict(ko="아침이야", simultaneous=[[7, "note", "이른 아침", "清晨"]])
    vote = [1, p["ko"], "早上了", "same", [7], "topic"]
    assert fusion.settle(p, vote, vote, vote, [{"sid": 7}])[0] == "bottom"


def test_new_translation_cannot_borrow_a_different_turn(monkeypatch):
    items = [dict(id=1, ko="밥 먹자", draft="吃饭吧"), dict(id=2, ko="잘 자요", draft="晚安啦")]
    log = [dict(item=dict(ms=[i*20000,i*20000+1500]), selected=[i+1, p["ko"], p["draft"]])
           for i, p in enumerate(items)]
    def reject(*args, **kwargs):
        assert [p["id"] for p in args[5]] == [2]
        return {2: [2, "잘 자요", "keep", "unrelated"]}
    monkeypatch.setattr(fusion, "batches", reject)
    assert not fusion.check_rewrites(None,None,1,{"terms":{}},items,
                                     {1:"晚安啦！", 2:"回去睡吧"},log,"audit")
    assert log[0]["audit_acceptance"][3] == "copied_other_turn"


def test_guard_verifies_chinese_when_korean_is_supported():
    c = dict(ko="같이 가자", master="같이 가자", related=[], voiced=1000, zh="吃饭吧",
             q="같이 가자", q_cut="", local=[])
    vote = [1, "repair", "95", c["ko"], "一起走吧", "wrong meaning"]
    assert speech_guard.verdict(c, vote)[0] == "check_translation"


def test_approval_required_for_screen_and_resume(tmp_path, monkeypatch):
    from video_translate import llm_config
    monkeypatch.setattr(llm_config, "load_llm_task_config",
                        lambda _: SimpleNamespace(api_key=True, base_url=True, model=True))
    # Recognition checkpoints are already complete. Building this plan must
    # not require local OCR weights or additional interpreter environments.
    def staged_recognition(video, root):
        for module, ext in (("scan", "jsonl"), ("turns", "turns.json"), ("overlap", "sep.json")):
            yield module, ["python", "-u", "-m", "video_translate.ocr4." + module,
                           str(video), str(root / ("raw." + ext))]

    monkeypatch.setattr(inplace, "raw_stages", staged_recognition)
    root = tmp_path / "fresh"
    video = tmp_path / "original.mp4"
    video.write_bytes(b"media")
    steps = list(inplace.commands(root / "video.mp4", root))
    for i, (_, args, paths) in enumerate(steps, 1):
        if args[4] == "screen":
            break
        for name in paths:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"counts":{"note":1}}))
        (root / f"step-{i}.done").touch()
    app = SimpleNamespace(_session_task_is_current=lambda s:True)
    result = inplace.generate(app, SimpleNamespace(status="running"), root, video, "test")
    assert result["inplace_roles"] == {"note":1}
    assert not (root/"result").exists()
    with pytest.raises(FileNotFoundError):
        source.approved_input(root)
    path = root / "korean"
    digest = hashlib.sha256((path/"source.ko.srt").read_bytes()).hexdigest()
    (path/"evidence.json").write_text(json.dumps({"sha256": digest}))
    snap = tmp_path / "approved.yaml"
    snap.write_text("program: {source: '여행', zh: '旅行', reviewed: true}")
    source.bind_review(root, snap, hashlib.sha256(snap.read_bytes()).hexdigest())
    assert source.approved_input(root)["terms"] == {"여행":"旅行"}
    (path/"source.ko.srt").write_text("changed")
    with pytest.raises(ValueError, match="证据"):
        source.approved_input(root)
