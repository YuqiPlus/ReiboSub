import hashlib
from types import SimpleNamespace

import pytest
import yaml

from video_translate import glossary_memory as gm
from video_translate import web_agent as web


def snapshot(value="译名", program="节目", scope="history", **kwargs):
    data = {"program": {"source": program}, "characters": [
        {"source": "이름", "type": "person", "reviewed": True, "zh": value,
         "memory_scope": scope, "aliases": ["模型别名"]}]}
    return data, gm.context(data, language="ko", **kwargs)


def match(memory, ctx, name="이름"):
    item = dict(source=name, section="characters", zh="手填", reviewed=False)
    gm.recommend([item], ctx, memory.read())
    assert item["zh"] == "手填" and not item["reviewed"]
    return item.get("memory")


def test_only_confirmations_and_one_vote_per_video(tmp_path):
    data, ctx = snapshot(video="episode1")
    data["terms"] = [
        {"source": "draft", "suggested_zh": "草稿", "zh": "推荐"},
        {"source": "skip", "reviewed": True, "zh": ""},
        {"source": "once", "reviewed": True, "zh": "一次", "memory_scope": "once"},
    ]
    mem = gm.Memory(tmp_path)
    assert mem.ingest([(data, ctx, 10, "a"), (data, ctx, 11, "b")]) == 2
    assert len(mem.manage({})["items"]) == 1
    assert match(mem, ctx)["choices"][0]["count"] == 1
    assert not match(mem, ctx, "模型别名")
    assert not match(mem, dict(ctx, language="japanese"))
    assert not match(mem, dict(ctx, target="zh-hant"))
    assert match(mem, ctx)["reliable"]
    assert not match(mem, dict(ctx, program="其他"))["reliable"]


def test_program_pin_overrides_global_and_history_conflicts(tmp_path):
    mem = gm.Memory(tmp_path)
    mem.ingest([(*snapshot(value=v, video=v), i, v) for i, v in enumerate(["甲", "乙"])])
    ctx = snapshot()[1]
    result = match(mem, ctx)
    assert result["conflict"] and not result["reliable"]
    mem.ingest([(*snapshot("全局", scope="global"), 3, "c"),
                (*snapshot("本节目", scope="program"), 4, "d")])
    result = match(mem, ctx)
    assert result["reliable"] and result["choices"][0]["value"] == "本节目"
    other = match(mem, dict(ctx, program="其他"))
    assert other["choices"][0]["value"] == "全局"
    assert "本节目" not in [c["value"] for c in other["choices"]]


def test_edit_alias_delete_and_receipts_survive_restart(tmp_path):
    mem = gm.Memory(tmp_path)
    data, ctx = snapshot()
    history = [(data, ctx, 1, "snapshot")]
    mem.ingest(history)
    row = mem.manage({})["items"][0]
    result = mem.manage(dict(action="save", id=row["id"], revision=1, scope="global",
                             value="新译名", aliases=["Manual"]))
    assert match(mem, ctx, "manual")["choices"][0]["value"] == "新译名"
    ident = result["items"][0]["id"]
    with pytest.raises(ValueError, match="刷新"):
        mem.manage(dict(action="delete", id=ident, revision=1))
    mem.manage(dict(action="delete", id=ident, revision=2))
    restarted = gm.Memory(tmp_path)
    assert restarted.ingest(history) == 0 and not match(restarted, ctx)


def test_web_import_verifies_snapshot_and_ignores_progress(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "ROOT", tmp_path)
    monkeypatch.setattr(web, "JOB_DIR", tmp_path)
    data, ctx = snapshot()
    path = tmp_path / ("glossary." + "a" * 32 + ".yaml")
    path.write_text(yaml.safe_dump(data))
    session = SimpleNamespace(payload={"source_language": "korean"}, result={"glossary_path": str(path)})
    assert web._import_glossary_memory(session) == 0
    session.result.update(translation_glossary_path=str(path), glossary_digest="bad")
    assert web._import_glossary_memory(session) == 0
    session.result["glossary_digest"] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert web._import_glossary_memory(session) == 1
    assert web._import_glossary_memory(session) == 0
    assert match(gm.Memory(tmp_path), ctx)["reliable"]
    web._apply_glossary_item_updates(data, [dict(section="characters", index=0, memory_scope="once")])
    assert web._glossary_items(data)[1]["memory_scope"] == "once"


def test_missing_pins_use_literal_cues_and_still_require_review(tmp_path):
    memory = gm.Memory(tmp_path)
    memory.ingest([(*snapshot(program="우리방송", scope="program"), 1, "a")])
    ctx = gm.context({}, title="우리방송 EP.5", language="ko")
    cues = {1: "별이름", 2: "이름이 있다", 3: "이름!"}
    data = {}
    book = memory.read()
    assert not gm.add_missing_pins(data, dict(ctx, program="其他"), book, cues)
    assert gm.add_missing_pins(data, ctx, book, cues) == 1
    assert not gm.add_missing_pins(data, ctx, book, cues)
    item = web._glossary_items(data)[0]
    assert item["evidence_ids"] == [2, 3]
    assert not item["zh"] and not item["reviewed"]
    assert match(memory, ctx)["reliable"]
