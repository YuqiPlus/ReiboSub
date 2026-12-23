from types import SimpleNamespace

import pytest
import yaml

from video_translate import glossary_memory as gm, ocr_corrections as oc, web_agent as web
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt
from video_translate.translate import volcengine


def case():
    row = dict(source="아람", type="person", always=True, zh="", reviewed=True, memory_scope="once",
               ocr_corrections=[dict(id=1, original="[한 아람]", corrected="[한 사람]", translation="[一个人]")])
    return dict(source_language="korean", characters=[row])


def test_separate_memory_recall_is_advisory_and_never_stores_translation(tmp_path):
    data = case()
    ctx = gm.context(data, video="video")
    memory = oc.Memory(tmp_path)
    memory.learn(data, ctx, 1, "approved")
    memory.learn(data, ctx, 2, "approved")
    row, = memory.manage({})["items"]
    assert row["corrected"] == "[한 사람]" and "translation" not in row
    assert gm.Memory(tmp_path).ingest([(data,ctx,1,"approved")])
    assert not gm.Memory(tmp_path).read()["records"]
    draft = {}
    assert memory.recall(draft, ctx, {2: "[한 아람]", 3: "아람"}) == 1
    item, = draft["terms"]
    memory.suggest([item], ctx)
    assert not item["zh"] and not item["reviewed"] and item["ocr_examples"] == [row]
    assert memory.recall({}, dict(ctx, language="english"), {2: "[한 아람]"}) == 0
    memory.manage(dict(action="delete", id=row["id"], revision=memory.read()["revision"]))
    memory.learn(data, ctx, 1, "approved")
    assert not memory.read()["records"]


def test_edit_reaches_translation_without_changing_raw_file_or_another_occurrence(tmp_path, monkeypatch):
    src, out, gl = (tmp_path / name for name in ("raw.srt", "out.srt", "glossary.yaml"))
    write_srt([SubtitleCue(1, 1, 2, "[한 아람]"), SubtitleCue(2, 3, 4, "[한 아람]")], src)
    gl.write_text(yaml.safe_dump(case()))
    corrected = oc.corrected_copy(src, case(), tmp_path)
    assert read_srt(src)[0].text == "[한 아람]" and corrected != src
    assert oc.corrected_copy(corrected, case(), tmp_path) == corrected
    monkeypatch.setattr(volcengine, "load_llm_task_config", lambda *a, **k:
        SimpleNamespace(model="model", base_url="https://example.test", fallback_models=[]))
    def translate(batch, glossary, **kwargs):
        assert [c.text for c in batch] == ["[한 사람]", "[한 아람]"]
        assert not glossary.entries
        return {1: "机器译文", 2: "另一句"}
    monkeypatch.setattr(volcengine, "_request_batch_translation_mapping", translate)
    volcengine.translate_srt_with_volcengine(corrected, out, api_key="test", glossary_path=gl)
    assert [c.text for c in read_srt(out)] == ["[一个人]", "另一句"]


def test_draft_roundtrip_undo_and_stale_guard():
    data = case()
    item, = web._glossary_items(data, cue_texts={1: "[한 아람]"})
    assert item["source_lines"][0]["id"] == 1
    web._apply_glossary_item_updates(data, [dict(item, reviewed=False)])
    assert not oc.edits(data)
    web._apply_glossary_item_updates(data, [item])
    with pytest.raises(ValueError, match="原文已变化"):
        oc.edits(data, {1: "其他"})
    web._apply_glossary_item_updates(data, [dict(item, ocr_corrections=[], zh="普通译名", memory_scope="history")])
    assert not oc.edits(data) and data["characters"][0]["zh"] == "普通译名"
    with pytest.raises(ValueError, match="整句配字"):
        web._apply_glossary_item_updates(data, [dict(item, ocr_corrections=[], zh="[一个人]", memory_scope="history")])


def test_regrouped_review_replays_old_browser_save_without_editing_neighbor(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(web, "ROOT", tmp_path)
    old, new = tmp_path / "old.srt", tmp_path / "new.srt"
    prev, active = tmp_path / "before.yaml", tmp_path / "active.yaml"
    write_srt([SubtitleCue(1, 4, 5, "[한 아람]")], old)
    write_srt([SubtitleCue(1, 1, 2, "다른 문장"), SubtitleCue(2, 4, 6, "[한 사람]")], new)
    prev.write_text(f"# source_srt: {old}\n" + yaml.safe_dump(case()))
    active.write_text(f"# source_srt: {new}\n" + yaml.safe_dump(case()))
    (tmp_path / "state.json").write_text(json.dumps({
        "glossary_history": [{"path": str(prev)}], "glossary_review": {"path": str(active)},
        "sources": {"current": {"path": str(new)}}, "selected": "current",
    }))
    task = {"stages": {"probe": {"autonomous_workspace": str(tmp_path)}}}
    monkeypatch.setattr(web, "_find_agent_task_by_glossary_path", lambda path: task)
    data = case()
    assert web._validate_source_changes(data, new, glossary_path=active)
    assert data["characters"][0]["evidence_ids"] == [2]
    assert oc.edits(data)[2]["translation"] == "[一个人]"
    assert oc.corrected_copy(new, data, tmp_path) == new
    assert not web._validate_source_changes(data, new, glossary_path=active)
    assert read_srt(new)[0].text == "다른 문장"
    changed = case()
    changed["characters"][0]["ocr_corrections"][0]["translation"] = "新内容"
    with pytest.raises(ValueError, match="原文已变化"):
        web._validate_source_changes(changed, new, glossary_path=active)


@pytest.mark.parametrize("current", [
    [SubtitleCue(2, 5, 6, "[한 사람]")],
    [SubtitleCue(2, 1, 2, "[한 사람]"), SubtitleCue(3, 2, 3, "[한 사람]")],
    [SubtitleCue(2, 1, 3, "[한 사람]\n다른 문장")],
])
def test_never_move_correction_by_text_or_time_alone(current):
    data = case()
    assert not oc.rebind_reviewed(data, case(), [SubtitleCue(1, 1, 3, "[한 아람]")], current)
    with pytest.raises(ValueError, match="原文已变化"):
        oc.apply(current, data)
