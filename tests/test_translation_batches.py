from __future__ import annotations

import json
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
import requests

from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt
from video_translate.translate import volcengine as engine
from video_translate.translate.glossary import Glossary, GlossaryEntry


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    source = tmp_path / "input.srt"
    write_srt([SubtitleCue(i, i, i + 1, f"문장 {i}") for i in range(1, 9)], source)
    monkeypatch.setattr(engine, "_load_dotenv", lambda *_: None)
    model = SimpleNamespace(model="doubao-seed-2-1-lite-test", base_url="https://example.test",
                            api_key="private-token", fallback_models=[])
    monkeypatch.setattr(engine, "load_llm_task_config", lambda *a, **kw: model)
    return source, tmp_path / "result.srt"


def fake_mapping(payload):
    job = json.loads(payload["messages"][1]["content"])
    return {row["id"]: f"翻译 {row['id']}" for row in reversed(job["subtitles"])}


def test_out_of_order_is_ordered_and_uses_source_neighbours(inputs, monkeypatch):
    barrier, finished = Barrier(2, timeout=5), Event()
    prompts = {}

    def request(endpoint, key, payload, label, **kwargs):
        prompts[label] = json.loads(payload["messages"][1]["content"])
        assert payload["thinking"] == {"type": "disabled"}
        barrier.wait()
        if label == "1/2":
            assert finished.wait(5)
        else:
            finished.set()
        return fake_mapping(payload)

    monkeypatch.setattr(engine, "_request_translation_mapping", request)
    engine.translate_srt_with_volcengine(*inputs, batch_size=4, workers=2)
    assert prompts["1/2"]["context"]["after"] == ["문장 5", "문장 6", "문장 7"]
    assert prompts["2/2"]["context"]["before"] == ["문장 2", "문장 3", "문장 4"]
    assert [c.text for c in read_srt(inputs[1])] == [f"翻译 {i}" for i in range(1, 9)]
    assert [c.start for c in read_srt(inputs[1])] == list(range(1, 9))
    assert "thinking" not in engine._build_payload([], {}, "other", "英语", [])


def test_resume_after_failure_invalidates_damaged_or_changed_inputs(inputs, monkeypatch, tmp_path):
    source, output = inputs
    calls = []

    interrupt = True

    def request(endpoint, key, payload, label, **kwargs):
        calls.append(label)
        if interrupt and len(calls) == 3:
            raise RuntimeError("interrupted")
        return fake_mapping(payload)

    monkeypatch.setattr(engine, "_request_translation_mapping", request)

    def run(**kw):
        engine.translate_srt_with_volcengine(source, output, batch_size=2, workers=1, **kw)

    with pytest.raises(RuntimeError, match="interrupted"):
        run()
    assert not output.exists()
    cache_files = sorted(tmp_path.glob(".translation-checkpoints/*/*.json"))
    assert len(cache_files) == 2
    assert all("private-token" not in p.read_text() for p in cache_files)
    cache_files[0].write_text('{"truncated"')
    interrupt = False
    calls.clear()
    output = tmp_path / "another-attempt.srt"
    run()
    assert calls == ["1/4", "3/4", "4/4"]
    calls.clear()
    run()
    assert not calls
    run(resume=False)
    assert len(calls) == 4
    run(extra_prompt="test")
    assert len(calls) == 8
    glossary = tmp_path / "names.yaml"
    glossary.write_text("terms: [{source: 문장, zh: 短句}]")
    run(glossary_path=glossary)
    assert len(calls) == 12
    glossary.write_text("terms: [{source: 문장, zh: 句子}]")
    run(glossary_path=glossary)
    assert len(calls) == 16
    source.write_text(source.read_text().replace("문장 1", "새로운 문장"))
    run(glossary_path=glossary)
    assert len(calls) == 20


def test_retry_missing_does_not_overwrite_accepted_ids(inputs, monkeypatch):
    calls = []

    def request(endpoint, key, payload, label, **kwargs):
        calls.append(label)
        if len(calls) == 1:
            return {**fake_mapping(payload), 1: ""}
        return {1: "补回", 2: "不应覆盖"}

    monkeypatch.setattr(engine, "_request_translation_mapping", request)
    engine.translate_srt_with_volcengine(*inputs)
    assert calls == ["1/1", "1/1 missing"]
    assert [c.text for c in read_srt(inputs[1])][:2] == ["补回", "翻译 2"]


def test_parallel_failure_preserves_in_flight_success(inputs, monkeypatch):
    barrier = Barrier(2, timeout=5)
    calls = []
    failing = True

    def request(endpoint, key, payload, label, **kwargs):
        calls.append(label)
        if failing:
            barrier.wait()
            if label == "1/2":
                raise RuntimeError("first failed")
        return fake_mapping(payload)

    monkeypatch.setattr(engine, "_request_translation_mapping", request)
    with pytest.raises(RuntimeError, match="first failed"):
        engine.translate_srt_with_volcengine(*inputs, batch_size=4, workers=2)
    assert not inputs[1].exists()
    calls.clear()
    failing = False
    engine.translate_srt_with_volcengine(*inputs, batch_size=4, workers=1)
    assert calls == ["1/2"]
    assert [c.text for c in read_srt(inputs[1])] == [f"翻译 {i}" for i in range(1, 9)]


def test_untranslated_never_silently_falls_back_to_source(inputs, monkeypatch):
    monkeypatch.setattr(engine, "_request_translation_mapping", lambda *a, **kw: {})
    with pytest.raises(ValueError, match="仍缺字幕"):
        engine.translate_srt_with_volcengine(*inputs, batch_size=4)
    assert not inputs[1].exists()
    assert not list(inputs[1].parent.rglob("*.json"))


def test_invalid_or_duplicate_ids_and_blank_srt_blocks_are_not_checkpointed():
    assert engine._parse_translation_mapping(json.dumps([
        {"id": 1, "zh": "配字\n\n对白"}, {"id": 2, "zh": "  "},
        {"id": True, "zh": "错误"}, {"id": 3, "zh": "配字\r\n对白"},
    ])) == {3: "配字\n对白"}
    with pytest.raises(ValueError, match="conflicting"):
        engine._parse_translation_mapping('[{"id":1,"zh":"甲"},{"id":1,"zh":"乙"}]')


def test_compact_term_context_preserves_bindings_and_excludes_unused_review_notes():
    show = GlossaryEntry("쇼", "秀", note="review only")
    used = GlossaryEntry("길동", "吉童", aliases=["길동이", "홍길"], note="review only")
    unused = GlossaryEntry("영희", "英姬", always=True)
    gl = Glossary(program=show, entries=[used, unused])
    context = gl.translation_context(["홍길입니다"])
    assert context["program"]["zh"] == "秀"
    assert context["glossary"] == [dict(source="길동", zh="吉童", type="term", aliases=used.aliases)]
    assert "review only" not in str(context)
    assert gl.to_context([])["glossary"] == [unused.to_dict()]


def test_stable_lines_do_not_move_between_roles_or_reverse_corrections():
    source = ["[첫 장면]", "[첫 장면]\n맞아요", "맞아요", "하나씩 해볼까요",
              "하나씩 해볼까요\n- 좋아요", "하나씩 해볼까요", "하나씩 해볼까요"]
    target = ["[开场]", "[开始了]\n没错", "对", "逐个试试？",
              "一个个试试？\n- 好啊", "人工确认", "又试一次？"]

    def cues(lines):
        return [SubtitleCue(i, i, i + 1, t) for i, t in enumerate(lines, 1)]

    gl = Glossary(corrections={6: {"translation": "人工确认"}})
    fixed = engine._stabilize_continuous_lines(cues(source), cues(target), gl)
    assert [x.text for x in fixed] == ["[开场]", "[开场]\n没错", "对", "逐个试试？",
                                      "逐个试试？\n- 好啊", "人工确认", "又试一次？"]


def test_korean_name_not_manufactured_across_words_or_cues():
    gl = Glossary(entries=[GlossaryEntry("은하", "银河", type="person", always=True)])
    assert not gl.translation_context(["오늘은 하루"])["glossary"]
    assert not gl.translation_context(["은", "하"])["glossary"]
    assert gl.translation_context(["은 하 씨"])["glossary"]
    assert gl.translation_context(["은하에게도"])["glossary"]


def test_locked_qa_rechecks_only_faulty_rows_and_preserves_confirmations(tmp_path):
    gl = Glossary(entries=[GlossaryEntry("홍길동", "洪吉童"), GlossaryEntry("길동", "吉童")],
                  corrections={4: {"translation": "指定译法"}})
    src = [SubtitleCue(i, i, i+1, s) for i, s in enumerate(
        ["[무대]\n안녕", "홍길동입니다", "정말?", "홍길동", "[다음]"], 1)]
    dst = [SubtitleCue(i, i, i+1, s) for i, s in enumerate(
        ["[舞\n台]\n你好", "是我", "真的？", "指定译法", "下一个"], 1)]
    calls = []

    def check(group, label, prompt):
        calls.append([c.index for c in group])
        assert "洪吉童" in prompt
        return {1: "[舞台]\n你好", 2: "我是洪吉童", 5: "仍然错行"}

    for _ in range(2):
        fixed = engine._audit_translation_lines(src, dst, gl, check, "", 2, tmp_path)
        assert [c.text for c in fixed] == ["[舞台]\n你好", "我是洪吉童", "真的？", "指定译法", "下一个"]
    assert calls == [[1, 2, 5]]


def test_qa_does_not_force_a_duplicate_or_turn_speech_into_caption():
    source = [SubtitleCue(1, 0, 1, "오늘 정말 좋아요\n좋아요"), SubtitleCue(2, 1, 2, "네")]
    draft = [SubtitleCue(1, 0, 1, "今天真不错"), SubtitleCue(2, 1, 2, "[是的]")]
    fixed = engine._audit_translation_lines(
        source, draft, Glossary(), lambda *_: {1: "今天真不错\n今天真不错", 2: "[没错]"},
        "", 1, None)
    assert [c.text for c in fixed] == ["今天真不错", "是的"]


def test_rate_limit_backs_off_without_splitting(inputs, monkeypatch):
    delays = []
    attempts = []

    def request(endpoint, key, payload, label, **kwargs):
        attempts.append(label)
        if len(attempts) == 1:
            response = requests.Response()
            response.status_code = 429
            response.headers["Retry-After"] = "7"
            raise RuntimeError("limited") from requests.HTTPError(response=response)
        return fake_mapping(payload)

    monkeypatch.setattr(engine, "_request_translation_mapping", request)
    monkeypatch.setattr(engine.time, "sleep", delays.append)
    engine.translate_srt_with_volcengine(*inputs)
    assert attempts == ["1/1", "1/1"]
    assert delays == [7]
