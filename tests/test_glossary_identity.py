from types import SimpleNamespace

from video_translate import glossary_memory as gm
from video_translate.glossary_identity import VideoEvidence, title_label
from video_translate.tools.generate_glossary import merge_candidate_drafts


def evidence(title="", book=None):
    cues = [SimpleNamespace(index=i, text=s) for i, s in enumerate([
        "지우기", "[우기와 희주]", "우기야!", "한글\n英文参考：Group",
        "도경도 도착", "우기다",
    ], 1)]
    return VideoEvidence(cues, {"title": title}, book or {"records": {}}, "ko", "zh")


def test_a_first_name_is_not_a_show_or_a_celebrity():
    ev = evidence("[게스트] 새해 인터뷰")
    bad = dict(source="(여자)아이들", aliases=["우기"], evidence_ids=[2], confidence=1)
    draft = ev.validate(dict(program=bad, terms=[bad, dict(source="Group")],
        characters=[dict(source="우기", evidence_ids=[1, 6, 999], suggested_zh="宋雨琦",
                         aliases=["无依据"], note="该人物是女团成员")]))
    assert not draft["program"] and not draft["terms"]
    person, = draft["characters"]
    assert person["evidence_ids"] == [2, 3]
    assert "suggested_zh" not in person and "aliases" not in person and "女团" not in person["note"]
    assert not title_label("게스트", ev.title)
    assert title_label("프로그램", "주인공ㅣ프로그램 EP.123")


def history():
    book = dict(records={}, seen=[])
    for title, value in [("作品甲", "甲"), ("作品乙", "乙")]:
        data = dict(program=dict(source=title, zh="剧", reviewed=True),
                    characters=[dict(source="우기", zh=value, reviewed=True, role="character"),
                                dict(source="희주", zh="同伴", reviewed=True)])
        gm.learn(book, data, gm.context(data, language="ko", video=title), 1, title)
    return book


def test_same_work_requires_an_independent_co_occurrence_and_compatible_role():
    book = history()
    ev = evidence("[作品甲] 5-6회 비하인드", book)
    assert ev.work == "作品甲"
    assert [r["value"] for r in ev.history if r["source"] == "우기"] == ["甲"]
    data = ev.validate(dict(program=dict(source="别的节目")))
    assert data["program"]["basis"] == "title" and not data["program"]["evidence_ids"]
    ctx = gm.context(dict(data, identity=dict(version=2)), language="ko")
    row = dict(source="우기", section="characters")
    gm.recommend([row], ctx, book)
    assert not row["memory"]["reliable"]
    peer = dict(source="희주", section="characters")
    actor = dict(source="우기", section="characters", role="actor")
    gm.recommend([row, peer, actor], ctx, book)
    assert row["memory"]["reliable"] and row["memory"]["choices"][0]["value"] == "甲"
    assert row["memory"]["peers"] == ["희주"]
    assert "memory" not in actor
    gm.recommend([row, peer], dict(ctx, program="其他"), book)
    assert row["memory"]["conflict"] and not row["memory"]["reliable"]


def test_no_program_guess_on_crossovers_and_no_batch_vote_on_conflicting_roles():
    ev = evidence("《作品甲》 x 《作品乙》", history())
    assert ev.ambiguous and not ev.work and not ev.history
    drafts = [dict(program=dict(source="作品甲"), characters=[
        dict(source="우기", role=role, suggested_zh="甲")]) for role in ("character", "actor")]
    result = ev.validate(merge_candidate_drafts(*drafts))
    assert not result["program"]
    person, = result["characters"]
    assert person["identity_conflict"] and "suggested_zh" not in person


def test_auditor_can_exclude_a_sign_but_not_a_spoken_name_or_add_new_entities(monkeypatch):
    from video_translate.tools import generate_glossary as gen
    ev = evidence("《节目录制》")
    draft = ev.validate(dict(characters=[dict(source="도경", suggested_zh="猜测")],
                             terms=[dict(source="희주")]))
    def classify(*args, **kwargs):
        assert "猜测" not in args[2]["messages"][1]["content"]
        return '{"decisions":[{"id":0,"action":"noise"},{"id":1,"action":"noise","source":"made up"}]}'
    monkeypatch.setattr(gen, "_request_chat_completion", classify)
    gen._audit_glossary(draft, ev, "", "", "model", "")
    assert not draft["terms"]
    spoken, = draft["characters"]
    assert spoken["source"] == "도경" and spoken["identity_conflict"]
    assert "suggested_zh" not in spoken


def test_invalid_audit_preserves_evidence_without_auto_suggesting(monkeypatch):
    from video_translate.tools import generate_glossary as gen
    ev = evidence("《访谈》")
    draft = ev.validate(dict(terms=[dict(source="희주", suggested_zh="错误")]))
    monkeypatch.setattr(gen, "_request_chat_completion", lambda *a, **k: '{"decisions":[{"id":-1,"action":"noise"}]}')
    gen._audit_glossary(draft, ev, "", "", "model", "")
    assert draft["terms"][0]["source"] == "희주"
    assert "suggested_zh" not in draft["terms"][0]
