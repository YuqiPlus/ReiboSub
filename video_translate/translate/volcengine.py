from __future__ import annotations

from dataclasses import asdict, replace
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import requests

from video_translate.models import SubtitleCue
from video_translate.llm_config import load_llm_task_config
from video_translate.subtitle.srt import read_srt, write_srt
from video_translate.translation_languages import generated_target_text, target_language_code
from video_translate.translate import batches
from video_translate.translate.glossary import Glossary, GlossaryEntry, load_glossary
from video_translate.utils.text import comparable_text, text_similarity


DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"


def translate_srt_with_volcengine(
    source_srt: Path,
    out_srt: Path,
    *,
    glossary_path: Path | None = None,
    batch_size: int = 40,
    workers: int = 4,
    resume: bool = True,
    model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    target_language: str = "简体中文",
    ignored_texts: list[str] | None = None,
    ignored_patterns: list[str] | None = None,
    extra_prompt: str = "",
    dedupe_translated: bool = False,
    dedupe_exact_translated: bool = True,
    dedupe_similarity: float = 0.88,
    dedupe_max_gap_seconds: float = 1.2,
    llm_cleanup_translated: bool = False,
    llm_cleanup_max_gap_seconds: float = 1.8,
    llm_cleanup_max_window_size: int = 6,
    cleanup_residual_fragments: bool = False,
    residual_max_gap_seconds: float = 3.0,
    residual_short_text_chars: int = 6,
    retime_translated: bool = False,
    retime_chars_per_second: float = 7.5,
    retime_max_extension_seconds: float = 2.5,
) -> Path:
    _load_dotenv(source_srt)
    task_llm = load_llm_task_config(
        "subtitle_translation",
        explicit_model=model,
        explicit_base_url=base_url,
    )
    key = api_key or getattr(task_llm, "api_key", None) or os.environ.get("LLM_API_KEY") or os.environ.get("ARK_API_KEY")
    selected_model = task_llm.model
    fallback_models = [item for item in task_llm.fallback_models if item and item != selected_model]
    endpoint = _chat_completions_url(task_llm.base_url or DEFAULT_BASE_URL)

    if not key:
        raise RuntimeError("缺少 LLM_API_KEY，请先配置 OpenAI-compatible API Key。")
    if not selected_model:
        raise RuntimeError("缺少 LLM_MODEL 或任务专用模型配置。")

    cues = read_srt(source_srt)
    glossary = load_glossary(glossary_path)
    if glossary.corrections:
        for cid, fix in glossary.corrections.items():
            if cid > len(cues) or cues[cid-1].text not in (fix["original"], fix["corrected"]):
                raise ValueError(f"第 {cid} 条原文与已审核纠错不一致，请核对字幕版本")
            cues[cid-1] = replace(cues[cid-1], text=fix["corrected"])
    if batch_size < 1:
        raise ValueError("每批字幕数必须大于 0")
    groups = [cues[i:i + batch_size] for i in range(0, len(cues), batch_size)]
    checkpoint = None
    if resume and len(groups) > 1:
        # Agent retries use a fresh output filename in the same workspace.
        # Hash the complete source (including neighbour context) and settings,
        # never the credentials. Bump the schema when the prompt changes.
        identity = batches.digest([
            "translation-v2", endpoint, selected_model, fallback_models, target_language,
            extra_prompt, ignored_texts or [], batch_size, asdict(glossary),
            [(cue.index, cue.start, cue.end, cue.text) for cue in cues],
        ])
        checkpoint = out_srt.parent / ".translation-checkpoints" / identity

    def translate(batch, label, instruction=extra_prompt):
        def request(part, suffix=""):
            return _request_batch_translation_mapping(
                part, glossary=glossary, endpoint=endpoint, api_key=key,
                model=selected_model, fallback_models=fallback_models,
                target_language=target_language, ignored_texts=ignored_texts or [],
                extra_prompt=instruction, batch_label=label + suffix, source=cues,
            )

        mapping = request(batch)
        missing = [c for c in batch if not mapping.get(c.index, "").strip()]
        if missing:
            print(f"translate_batch_missing: {label} retry ids {[c.index for c in missing]}", flush=True)
            mapping.update(request(missing, " missing"))
            for cue in missing:
                if not mapping.get(cue.index, "").strip():
                    print(f"translate_single_retry: id {cue.index}", flush=True)
                    mapping.update(request([cue], f" single {cue.index}"))
        return mapping

    mappings = batches.run(groups, translate, workers=workers, checkpoint=checkpoint)
    translated = [replace(cue, text=mapping[cue.index])
                  for batch, mapping in zip(groups, mappings) for cue in batch]
    locked = not (dedupe_translated or dedupe_exact_translated or retime_translated or llm_cleanup_translated)
    if locked and target_language_code(target_language) in {"zh", "zh-hant"}:
        translated = _audit_translation_lines(
            cues, translated, glossary, translate, extra_prompt, workers, checkpoint)

    translated = enforce_glossary_translations(
        source_cues=cues,
        translated_cues=translated,
        glossary=glossary,
    )

    translated = drop_noise_cues(
        source_cues=cues,
        translated_cues=translated,
        ignored_texts=ignored_texts or [],
        ignored_patterns=ignored_patterns or [],
    )

    if cleanup_residual_fragments:
        translated = cleanup_residual_fragment_cues(
            translated,
            max_gap_seconds=residual_max_gap_seconds,
            short_text_chars=residual_short_text_chars,
        )

    if llm_cleanup_translated:
        translated = cleanup_translated_cues_with_llm(
            source_cues=cues,
            translated_cues=translated,
            endpoint=endpoint,
            api_key=key,
            model=selected_model,
            target_language=target_language,
            extra_prompt=extra_prompt,
            glossary=glossary,
            max_gap_seconds=llm_cleanup_max_gap_seconds,
            max_window_size=llm_cleanup_max_window_size,
        )

    if cleanup_residual_fragments:
        translated = cleanup_residual_fragment_cues(
            translated,
            max_gap_seconds=residual_max_gap_seconds,
            short_text_chars=residual_short_text_chars,
        )

    if dedupe_translated:
        translated = dedupe_adjacent_translated_cues(
            translated,
            similarity_threshold=dedupe_similarity,
            max_gap_seconds=dedupe_max_gap_seconds,
            source_cues=cues,
            source_max_gap_seconds=max(dedupe_max_gap_seconds, llm_cleanup_max_gap_seconds, 3.5),
        )

    if dedupe_exact_translated:
        translated = dedupe_exact_adjacent_translated_cues(translated, max_gap_seconds=0.20)

    if retime_translated:
        translated = retime_translated_cues_for_readability(
            translated,
            chars_per_second=retime_chars_per_second,
            max_extension_seconds=retime_max_extension_seconds,
        )

    translated = enforce_glossary_translations(
        source_cues=cues,
        translated_cues=translated,
        glossary=glossary,
    )

    translated = strip_plain_sentence_periods(translated)
    code=target_language_code(target_language)
    if code in {'zh','zh-hant'}:
        translated=[SubtitleCue(c.index,c.start,c.end,generated_target_text(c.text,code)) for c in translated]
        if locked:
            translated = _stabilize_continuous_lines(cues, translated, glossary)

    for cid, fix in glossary.corrections.items():
        if fix["translation"]:
            src = cues[cid-1]
            matches = [j for j, t in enumerate(translated) if (t.start, t.end) == (src.start, src.end)]
            if len(matches) != 1:
                raise ValueError(f"第 {cid} 条已被合并或改轴，无法安全写入指定译文")
            j, = matches
            translated[j] = replace(translated[j], text=fix["translation"])
    write_srt(translated, out_srt)
    return out_srt


def dialogue_collisions(original, draft):
    """Two independent Korean lines translated identically need a local check, not deletion."""
    from difflib import SequenceMatcher
    from video_translate.agent.chinese_layout import is_caption
    src, dst = original.splitlines(), draft.splitlines()
    conflicts = set()
    if len(src) != len(dst):
        return conflicts
    for j, line in enumerate(dst):
        for i in range(j):
            if any(is_caption(s) for s in (src[i], src[j], line, dst[i])):
                continue
            x, y = comparable_text(src[i]), comparable_text(src[j])
            if (min(len(x),len(y)) >= 4 and comparable_text(line)
                    and comparable_text(line) == comparable_text(dst[i])
                    and (SequenceMatcher(None,x,y).ratio() < .64 or
                         (x != y and min(len(x),len(y)) <= 5))):
                conflicts.update((i,j))
    return conflicts


def _audit_translation_lines(source, target, glossary, translate, prompt, workers, checkpoint):
    """Recheck only damaged roles, split rows and missing approved terms, once."""
    from video_translate.agent.chinese_layout import is_caption

    bindings = glossary.line_bindings()
    requirements, suspects, collisions = {}, [], set()

    def valid(cid, text):
        lines = text.splitlines()
        rules = requirements[cid]
        return len(lines) == len(rules) and all(
            bool(line.strip()) and is_caption(line) == rule["caption"]
            and all(comparable_text(name) in comparable_text(line) for name in rule["names"])
            for line, rule in zip(lines, rules))

    for src, dst in zip(source, target):
        if src.index in glossary.corrections:
            continue
        requirements[src.index] = [
            {"caption": is_caption(s), "names": bindings(s)} for s in src.text.splitlines()]
        if dialogue_collisions(src.text, dst.text):
            collisions.add(src.index)
        if not valid(src.index, dst.text) or src.index in collisions:
            suspects.append(src)
    if not suspects:
        return target

    def check(group, label):
        rules = {c.index: requirements[c.index] for c in group}
        instruction = (prompt + "\n局部复核：原译有漏名或错行。每个id按以下数组逐行完整翻译，"
                       "行数和顺序必须严格相同，即使另一行或邻句已出现也不能省略。"
                       "caption=true整行用[]；false禁止加[]。names为该行必须保留的审核译名。"
                       "同一行内绝对不能换行。不同发言被误译成同一句时，逐行恢复各自含义；"
                       "确实重复说了同一句则保持重复。不要补充原文之外的信息。"
                       + json.dumps(rules, ensure_ascii=False))
        return translate(group, "audit " + label, instruction)

    groups = []
    for cue in suspects:
        if not groups or len(groups[-1]) >= 12 or cue.start - groups[-1][-1].end > 10:
            groups.append([])
        groups[-1].append(cue)
    cache = checkpoint / batches.digest(["line-audit-v2", [c.index for c in suspects]]) if checkpoint else None
    results = batches.run(groups, check, workers=workers, checkpoint=cache, stage="translation_audit")
    candidates = {cid: text for batch in results for cid, text in batch.items()}
    approved = {}
    for src, dst in zip(source, target):
        cid = src.index
        if cid not in candidates:
            continue
        candidate = candidates[cid]
        # Don't expand one natural sentence into repeated speech, or force
        # a fragment of a word onto its own line just to match the row count.
        original = src.text.splitlines()
        draft = dst.text.splitlines()
        repaired = candidate.splitlines()
        if len(original) == len(draft) and not valid(cid, candidate):
            # The model sometimes styles unbracketed quotations as captions.
            # Undo only a single unambiguous outer wrapper on an aligned row.
            candidate = "\n".join(
                b[1:-1].strip() if not re.search(r"[\[\]【】]", a)
                and re.fullmatch(r"\[[^\[\]]+\]", b) else b
                for a, b in zip(original, draft))
            repaired = candidate.splitlines()
        if not valid(cid, candidate) or dialogue_collisions(src.text, candidate):
            continue
        if len(draft) < len(original) and not any(map(is_caption, original)):
            keys = [comparable_text(s) for s in repaired]
            if (len(keys) != len(set(keys)) or any(len(k) < 2 for k in keys)
                    or any(len(comparable_text(s)) < 4 for s in original)):
                continue
        approved[cid] = candidate
    print(f"translation_audit: accepted {len(approved)}/{len(suspects)} "
          f"unresolved={[c.index for c in suspects if c.index not in approved]}", flush=True)
    return [replace(c, text=approved[c.index]) if c.index in approved else c for c in target]


def _stabilize_continuous_lines(source, target, glossary):
    """Keep a continuous line stable when another track appears or disappears."""
    from collections import Counter
    from video_translate.agent.chinese_layout import is_caption

    if len(source) != len(target):
        return target
    active = {}
    runs = []
    lines = [cue.text.splitlines() for cue in target]
    for i, cue in enumerate(source):
        if i and abs(source[i - 1].end - cue.start) > .0011:
            active = {}
        original = cue.text.splitlines()
        if (len(original) != len(lines[i]) or cue.index in glossary.corrections or
                any(is_caption(a) != is_caption(b) for a, b in zip(original, lines[i]))):
            active = {}
            continue
        current = {}
        for slot, text in enumerate(original):
            # Don't unify separate short responses, lyrics repeated in place
            # or multiple speakers with the same words.
            if original.count(text) > 1 or (not is_caption(text) and len(comparable_text(text)) < 5):
                continue
            if text not in active:
                runs.append([])
                active[text] = runs[-1]
            run = current[text] = active[text]
            run.append((i, slot))
        active = current
    changed = 0
    for run in runs:
        if len(run) < 2 or len({source[i].text for i, _ in run}) < 2:
            continue
        if len({lines[i][slot] for i, slot in run}) < 2:
            continue
        # Prefer a standalone translation over a line that might have
        # borrowed content from a neighbour. Don't displace a reviewed name.
        i, slot = run[0]
        original = source[i].text.splitlines()[slot]
        terms = [e.zh for e in glossary.entries if e.matches(original)]
        durations = Counter()
        standalone = set()
        for i, slot in run:
            value = lines[i][slot]
            durations[value] += round(1000 * (source[i].end - source[i].start))
            if len(lines[i]) == 1:
                standalone.add(value)
        winner = max(durations, key=lambda value: (
            sum(term in value for term in terms), value in standalone, durations[value]))
        for i, slot in run:
            changed += lines[i][slot] != winner
            lines[i][slot] = winner
    if changed:
        print(f"translate_stabilized: {changed} lines", flush=True)
    return [replace(c, text="\n".join(row)) for c, row in zip(target, lines)]



_HANGUL_RE = re.compile(r"[\uac00-\ud7a3\u3130-\u318f]")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]")


_TRAILING_CLOSERS = "”\"’'」』）》】）]}"
_PLAIN_SENTENCE_PERIODS = {"。", "."}


def strip_plain_sentence_periods(cues: list[SubtitleCue]) -> list[SubtitleCue]:
    return [
        SubtitleCue(
            cue.index,
            cue.start,
            cue.end,
            _strip_plain_sentence_periods_from_text(cue.text),
            cue.source_track_id,
        )
        for cue in cues
    ]


def _strip_plain_sentence_periods_from_text(text: str) -> str:
    return "\n".join(_strip_plain_sentence_period_from_line(line) for line in str(text or "").split("\n"))


def _strip_plain_sentence_period_from_line(line: str) -> str:
    if not line:
        return line
    right_ws = line[len(line.rstrip()):]
    core = line.rstrip()
    if not core:
        return line
    closers = ""
    while core and core[-1] in _TRAILING_CLOSERS:
        closers = core[-1] + closers
        core = core[:-1].rstrip()
    if not core or core[-1] not in _PLAIN_SENTENCE_PERIODS:
        return line
    if _ends_with_ellipsis(core):
        return line
    return core[:-1].rstrip() + closers + right_ws


def _ends_with_ellipsis(text: str) -> bool:
    return text.endswith("……") or text.endswith("...") or text.endswith("…")


def cleanup_residual_fragment_cues(
    cues: list[SubtitleCue],
    *,
    max_gap_seconds: float = 3.0,
    short_text_chars: int = 6,
) -> list[SubtitleCue]:
    # Keep this local pass deliberately conservative. Semantic cleanup belongs to the LLM
    # because short words, repeated words, and partial-looking phrases can be intentional speech.
    return [_copy_cue(cue) for cue in cues if not _is_local_visual_noise(cue.text)]


def _is_local_visual_noise(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if _looks_like_plate_or_random_code(stripped):
        return True
    return False


def _looks_like_plate_or_random_code(text: str) -> bool:
    compact = comparable_text(text)
    if not compact:
        return True
    if _HAN_RE.search(text):
        return False
    digits = sum(char.isdigit() for char in compact)
    hangul = len(_HANGUL_RE.findall(compact))
    latin = sum(("a" <= char <= "z") or ("A" <= char <= "Z") for char in compact)
    if digits >= 2 and hangul <= 2 and latin <= 2:
        return True
    if digits >= 4 and hangul + latin <= 4:
        return True
    return False




def enforce_glossary_translations(
    *,
    source_cues: list[SubtitleCue],
    translated_cues: list[SubtitleCue],
    glossary: Glossary,
) -> list[SubtitleCue]:
    source_by_index = {cue.index: cue for cue in source_cues}
    result: list[SubtitleCue] = []
    for cue in translated_cues:
        source = _matching_source_cue(source_cues, cue) or source_by_index.get(cue.index)
        text = cue.text
        if source:
            for entry in glossary.entries:
                if entry.matches(source.text):
                    text = _enforce_glossary_entry(text, entry)
            if glossary.program and glossary.program.matches(source.text):
                text = _enforce_glossary_entry(text, glossary.program)
        result.append(
            SubtitleCue(
                index=cue.index,
                start=cue.start,
                end=cue.end,
                text=text,
                source_track_id=cue.source_track_id,
            )
        )
    return result


def _enforce_glossary_entry(text: str, entry: GlossaryEntry) -> str:
    if not entry.zh:
        return text
    key = comparable_text(text)
    zh_key = comparable_text(entry.zh)
    if zh_key and zh_key in key:
        return text
    fixed = text
    for variant in _glossary_zh_variants(entry):
        if variant and variant != entry.zh:
            fixed = fixed.replace(variant, entry.zh)
    if fixed != text:
        return fixed
    return text


def _glossary_zh_variants(entry: GlossaryEntry) -> list[str]:
    variants: list[str] = []
    for name in entry.names():
        stripped = name.strip().strip("'\"“”‘’《》<>「」『』")
        if stripped and stripped != entry.zh:
            variants.append(stripped)
    return _dedupe_strings(variants)


def _dedupe_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        if value and value not in result:
            result.append(value)
    return result


def drop_noise_cues(
    *,
    source_cues: list[SubtitleCue],
    translated_cues: list[SubtitleCue],
    ignored_texts: list[str],
    ignored_patterns: list[str],
) -> list[SubtitleCue]:
    source_by_index = {cue.index: cue for cue in source_cues}
    compiled_patterns = [re.compile(pattern) for pattern in ignored_patterns]
    dropped: list[int] = []
    result: list[SubtitleCue] = []
    for cue in translated_cues:
        source = source_by_index.get(cue.index)
        texts = [cue.text]
        if source:
            texts.append(source.text)
        if _is_noise_text(texts, ignored_texts, compiled_patterns):
            dropped.append(cue.index)
            continue
        result.append(_copy_cue(cue))
    if dropped:
        print(f"dropped_noise_cues: {dropped}")
    return result


def _is_noise_text(texts: list[str], ignored_texts: list[str], patterns: list[re.Pattern[str]]) -> bool:
    ignored_keys = {comparable_text(text) for text in ignored_texts if comparable_text(text)}
    for text in texts:
        stripped = text.strip()
        key = comparable_text(stripped)
        if key and key in ignored_keys:
            return True
        if any(pattern.search(stripped) for pattern in patterns):
            return True
    return False


def retime_translated_cues_for_readability(
    cues: list[SubtitleCue],
    *,
    chars_per_second: float = 7.5,
    max_extension_seconds: float = 2.5,
    min_gap_seconds: float = 0.04,
) -> list[SubtitleCue]:
    result = [_copy_cue(cue) for cue in cues]
    for index, cue in enumerate(result):
        readable_chars = len(comparable_text(cue.text))
        current_duration = cue.end - cue.start
        if readable_chars <= 0 or current_duration <= 0:
            continue
        desired_duration = readable_chars / max(chars_per_second, 1.0)
        if desired_duration <= current_duration + 0.15:
            continue
        desired_end = cue.start + desired_duration
        extension_limit = cue.end + max_extension_seconds
        if index + 1 < len(result):
            extension_limit = min(extension_limit, result[index + 1].start - min_gap_seconds)
        cue.end = max(cue.end, min(desired_end, extension_limit))
    return result


def cleanup_translated_cues_with_llm(
    *,
    source_cues: list[SubtitleCue],
    translated_cues: list[SubtitleCue],
    endpoint: str,
    api_key: str,
    model: str,
    target_language: str,
    extra_prompt: str = "",
    glossary: Glossary | None = None,
    max_gap_seconds: float = 1.8,
    max_window_size: int = 6,
) -> list[SubtitleCue]:
    source_by_index = {cue.index: cue for cue in source_cues}
    cleaned: list[SubtitleCue] = []
    index = 0
    while index < len(translated_cues):
        end = _llm_cleanup_window_end(source_by_index, translated_cues, index, max_gap_seconds, max_window_size)
        window = translated_cues[index : end + 1]
        if len(window) < 2:
            cleaned.append(_copy_cue(window[0]))
            index += 1
            continue

        print(
            f"llm_cleanup_window: cues {index + 1}-{end + 1}/{len(translated_cues)} ids {window[0].index}-{window[-1].index}",
            flush=True,
        )
        cleaned.extend(
            _cleanup_window_with_llm(
                source_by_index=source_by_index,
                window=window,
                endpoint=endpoint,
                api_key=api_key,
                model=model,
                target_language=target_language,
                extra_prompt=extra_prompt,
                glossary=glossary,
            )
        )
        index = end + 1

    for new_index, cue in enumerate(cleaned, start=1):
        cue.index = new_index
    return cleaned


def _llm_cleanup_window_end(
    source_by_index: dict[int, SubtitleCue],
    cues: list[SubtitleCue],
    start: int,
    max_gap_seconds: float,
    max_window_size: int,
) -> int:
    end = start
    while end + 1 < len(cues) and end - start + 1 < max_window_size:
        if not _is_llm_cleanup_candidate_pair(source_by_index, cues[end], cues[end + 1], max_gap_seconds):
            break
        end += 1
    return end


def _is_llm_cleanup_candidate_pair(
    source_by_index: dict[int, SubtitleCue],
    left: SubtitleCue,
    right: SubtitleCue,
    max_gap_seconds: float,
) -> bool:
    gap = right.start - left.end
    if gap < -0.5 or gap > max_gap_seconds:
        return False

    left_key = comparable_text(left.text)
    right_key = comparable_text(right.text)
    if not left_key or not right_key:
        return False

    left_source = source_by_index.get(left.index)
    right_source = source_by_index.get(right.index)
    source_similarity = 0.0
    if left_source and right_source:
        source_similarity = text_similarity(left_source.text, right_source.text)

    return bool(
        len(left_key) <= 24
        or len(right_key) <= 24
        or text_similarity(left.text, right.text) >= 0.25
        or source_similarity >= 0.25
        or _longest_common_substring_length(left_key, right_key) >= 4
    )


def _cleanup_window_with_llm(
    *,
    source_by_index: dict[int, SubtitleCue],
    window: list[SubtitleCue],
    endpoint: str,
    api_key: str,
    model: str,
    target_language: str,
    extra_prompt: str,
    glossary: Glossary | None,
) -> list[SubtitleCue]:
    payload = _build_cleanup_payload(source_by_index, window, model, target_language, extra_prompt, glossary)
    try:
        content = _request_translation(endpoint, api_key, payload)
        parsed = _parse_json_content(content)
        items = parsed if isinstance(parsed, list) else parsed.get("items") or parsed.get("subtitles") or parsed.get("result")
        return _apply_llm_cleanup_items(window, items)
    except Exception as exc:
        print(f"LLM cleanup skipped for ids {[cue.index for cue in window]}: {exc}")
        return [_copy_cue(cue) for cue in window]


def _build_cleanup_payload(
    source_by_index: dict[int, SubtitleCue],
    window: list[SubtitleCue],
    model: str,
    target_language: str,
    extra_prompt: str,
    glossary: Glossary | None = None,
) -> dict[str, Any]:
    items = []
    for cue in window:
        source = source_by_index.get(cue.index)
        items.append(
            {
                "id": cue.index,
                "start": cue.start,
                "end": cue.end,
                "source": source.text if source else "",
                "zh": cue.text,
            }
        )

    glossary_context = glossary.to_context([item["source"] for item in items]) if glossary else {}

    system = (
        "你是专业字幕校对。判断相邻字幕是否因为 OCR 闪烁、残句、重复片段或同一句话的不同译法造成重复。"
        "只在非常确定时合并；不确定就保持原样。只输出 JSON，不要解释。"
    )
    rules = [
        '输入是一小段连续字幕，包含原文 source 和当前中文字幕 zh。',
        '你的职责是语义校对：判断相邻字幕是否为同一句 OCR 变体、重复尾巴、残句，或明显非对白视觉噪声。',
        '不要因为字幕短、只有一两个词、或看起来像重复就删除；综艺/花絮里人物可能故意重复、停顿、接话，这种要保留。',
        '只有在非常确定某条不是人物说话/旁白，而是车牌、门牌、背景招牌、角标、界面字、随机数字字母时，才返回 drop=true。',
        '如果 source 是可读韩文/日文/中文词句，即使很短，也优先保留或合并翻译；不要把真实台词当噪声删掉。',
        '如果多条相邻字幕表达同一句话，后一条只是前一条的 OCR 改写、重复尾巴或残片，可以合并这些 id。',
        '同一画面字幕的 OCR 变体即使隔了几秒，只要表达同一句话，也要合并成一条。',
        '合并时 start 取第一个 id 的 start，end 取最后一个 id 的 end，zh 写成一条自然、完整、简洁的中文字幕。',
        '严格遵守 context.program 和 context.glossary；清洗合并时不得改动固定译名。',
        '不确定是不是噪声、不确定是不是重复时，必须保留，不要合并或删除。',
        '必须覆盖每一个输入 id，且每个 id 只能出现一次。',
        '返回格式：{"items":[{"ids":[1,2],"zh":"合并后的字幕"},{"ids":[3],"drop":true},{"ids":[4],"zh":"原字幕"}]}',
    ]
    if extra_prompt.strip():
        rules.append(f"额外要求：{extra_prompt.strip()}")

    return {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "target_language": target_language,
                        "context": glossary_context,
                        "rules": [r.replace('中文字幕', f'{target_language}字幕') for r in rules] + ['zh是历史兼容字段名，内容必须使用target_language指定语言。'],
                        "subtitles": items,
                    },
                    ensure_ascii=False,
                ),
            },
        ],
        "temperature": 0.0,
    }


def _apply_llm_cleanup_items(window: list[SubtitleCue], items: Any) -> list[SubtitleCue]:
    if not isinstance(items, list):
        raise ValueError("cleanup response items must be a list")

    cue_by_id = {cue.index: cue for cue in window}
    expected_ids = [cue.index for cue in window]
    id_order = {cue_id: position for position, cue_id in enumerate(expected_ids)}
    seen: list[int] = []
    parsed_items: list[tuple[int, list[int], dict[str, Any]]] = []

    for item in items:
        if not isinstance(item, dict):
            raise ValueError("cleanup item must be an object")
        raw_ids = item.get("ids") or item.get("id")
        ids = [int(raw_ids)] if isinstance(raw_ids, int) else [int(value) for value in raw_ids or []]
        if not ids or any(cue_id not in cue_by_id for cue_id in ids):
            raise ValueError(f"invalid cleanup ids: {ids}")
        ordered_ids = sorted(ids, key=id_order.__getitem__)
        seen.extend(ordered_ids)
        parsed_items.append((id_order[ordered_ids[0]], ordered_ids, item))

    ordered_seen = sorted(seen, key=id_order.__getitem__)
    if ordered_seen != expected_ids or len(seen) != len(set(seen)):
        raise ValueError(f"cleanup ids must cover window once: got {seen}, expected {expected_ids}")

    cleaned: list[SubtitleCue] = []
    for _, ids, item in sorted(parsed_items, key=lambda parsed: parsed[0]):
        if bool(item.get("drop", False)):
            continue
        text = str(item.get("zh") or item.get("text") or item.get("translation") or "").strip()
        if not text:
            raise ValueError("cleanup item missing zh text")
        first = cue_by_id[ids[0]]
        last = cue_by_id[ids[-1]]
        cleaned.append(
            SubtitleCue(
                index=first.index,
                start=first.start,
                end=last.end,
                text=_clean_repeated_translation(text),
                source_track_id=first.source_track_id,
            )
        )
    return cleaned


def _parse_json_content(content: str) -> Any:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        candidate = _extract_json_candidate(text)
        if candidate == text:
            raise
        return json.loads(candidate)


def _copy_cue(cue: SubtitleCue) -> SubtitleCue:
    return SubtitleCue(
        index=cue.index,
        start=cue.start,
        end=cue.end,
        text=cue.text,
        source_track_id=cue.source_track_id,
    )


def dedupe_adjacent_translated_cues(
    cues: list[SubtitleCue],
    *,
    similarity_threshold: float = 0.88,
    max_gap_seconds: float = 1.2,
    source_cues: list[SubtitleCue] | None = None,
    source_similarity_threshold: float = 0.65,
    source_max_gap_seconds: float | None = None,
) -> list[SubtitleCue]:
    source_context = source_cues or []
    merged: list[SubtitleCue] = []
    for cue in cues:
        cleaned_text = _clean_repeated_translation(cue.text)
        cleaned = SubtitleCue(
            index=cue.index,
            start=cue.start,
            end=cue.end,
            text=cleaned_text,
            source_track_id=cue.source_track_id,
        )
        if merged and _should_merge_translated_cues(
            merged[-1],
            cleaned,
            similarity_threshold,
            max_gap_seconds,
            left_source=_matching_source_cue(source_context, merged[-1]),
            right_source=_matching_source_cue(source_context, cleaned),
            source_similarity_threshold=source_similarity_threshold,
            source_max_gap_seconds=source_max_gap_seconds,
        ):
            previous = merged[-1]
            previous.end = max(previous.end, cleaned.end)
            previous.text = _choose_merged_translation(previous.text, cleaned.text)
            continue
        merged.append(cleaned)

    for index, cue in enumerate(merged, start=1):
        cue.index = index
    return merged


def dedupe_exact_adjacent_translated_cues(cues: list[SubtitleCue], *, max_gap_seconds: float = 0.20) -> list[SubtitleCue]:
    merged: list[SubtitleCue] = []
    for cue in cues:
        cleaned = _copy_cue(cue)
        cleaned.text = _clean_repeated_translation(cleaned.text)
        if merged and _should_merge_exact_duplicate(merged[-1], cleaned, max_gap_seconds):
            previous = merged[-1]
            previous.end = max(previous.end, cleaned.end)
            previous.text = _choose_merged_translation(previous.text, cleaned.text)
            continue
        merged.append(cleaned)
    for index, cue in enumerate(merged, start=1):
        cue.index = index
    return merged


def _should_merge_exact_duplicate(left: SubtitleCue, right: SubtitleCue, max_gap_seconds: float) -> bool:
    gap = right.start - left.end
    if gap < -0.20 or gap > max_gap_seconds:
        return False
    left_key = comparable_text(left.text)
    right_key = comparable_text(right.text)
    return bool(left_key and right_key and left_key == right_key)


def _matching_source_cue(source_cues: list[SubtitleCue], cue: SubtitleCue) -> SubtitleCue | None:
    tolerance = 0.05
    matches = [
        source
        for source in source_cues
        if source.end >= cue.start - tolerance and source.start <= cue.end + tolerance
    ]
    if not matches:
        return None
    return SubtitleCue(
        index=matches[0].index,
        start=matches[0].start,
        end=matches[-1].end,
        text="\n".join(source.text for source in matches if source.text.strip()),
        source_track_id=matches[0].source_track_id,
    )


def _should_merge_translated_cues(
    left: SubtitleCue,
    right: SubtitleCue,
    similarity_threshold: float,
    max_gap_seconds: float,
    *,
    left_source: SubtitleCue | None = None,
    right_source: SubtitleCue | None = None,
    source_similarity_threshold: float = 0.65,
    source_max_gap_seconds: float | None = None,
) -> bool:
    gap = right.start - left.end
    if gap < -0.5:
        return False
    left_key = comparable_text(left.text)
    right_key = comparable_text(right.text)
    if not left_key or not right_key:
        return False

    source_gap_limit = source_max_gap_seconds if source_max_gap_seconds is not None else max_gap_seconds
    short_pair = (left.end - left.start) <= 4.0 and (right.end - right.start) <= 4.0
    if short_pair and left_source and right_source and gap <= source_gap_limit:
        left_source_key = comparable_text(left_source.text)
        right_source_key = comparable_text(right_source.text)
        if _is_fragment_variant(left_source_key, right_source_key):
            return True
        if _longest_common_substring_length(left_source_key, right_source_key) >= 8:
            return True
        if text_similarity(left_source.text, right_source.text) >= source_similarity_threshold:
            return True

    if _is_fragment_variant(left_key, right_key):
        return gap <= max(max_gap_seconds, 2.0)
    if gap > max_gap_seconds:
        return False
    return text_similarity(left.text, right.text) >= similarity_threshold


def _is_fragment_variant(left_key: str, right_key: str) -> bool:
    shorter, longer = sorted([left_key, right_key], key=len)
    if len(shorter) < 4:
        return False
    if shorter in longer:
        return True
    return _longest_common_substring_length(left_key, right_key) >= max(5, int(len(shorter) * 0.75))


def _choose_merged_translation(left: str, right: str) -> str:
    left_clean = _clean_repeated_translation(left)
    right_clean = _clean_repeated_translation(right)
    left_key = comparable_text(left_clean)
    right_key = comparable_text(right_clean)
    if left_key == right_key:
        return left_clean if len(left_clean) >= len(right_clean) else right_clean
    if left_key and left_key in right_key:
        return right_clean
    if right_key and right_key in left_key:
        return left_clean
    return left_clean if len(left_key) >= len(right_key) else right_clean


def _clean_repeated_translation(text: str) -> str:
    lines = [_clean_repeated_line(line.strip()) for line in text.splitlines() if line.strip()]
    result: list[str] = []
    for line in lines:
        key = comparable_text(line)
        if not key:
            continue
        if any(key == comparable_text(existing) or key in comparable_text(existing) for existing in result):
            continue
        result = [existing for existing in result if comparable_text(existing) not in key]
        result.append(line)
    return "\n".join(result)


def _clean_repeated_line(text: str) -> str:
    pieces = [piece.strip() for piece in re.split(r"[，,、；;。.!！?？]+", text) if piece.strip()]
    if len(pieces) <= 1:
        return text

    cleaned: list[str] = []
    for piece in pieces:
        key = comparable_text(piece)
        if not key:
            continue
        if any(key == comparable_text(existing) or key in comparable_text(existing) for existing in cleaned):
            continue
        cleaned = [existing for existing in cleaned if comparable_text(existing) not in key]
        cleaned.append(piece)
    if not cleaned:
        return text
    return "，".join(cleaned)


def _longest_common_substring_length(left: str, right: str) -> int:
    if not left or not right:
        return 0
    previous = [0] * (len(right) + 1)
    best = 0
    for left_char in left:
        current = [0] * (len(right) + 1)
        for index, right_char in enumerate(right, start=1):
            if left_char == right_char:
                current[index] = previous[index - 1] + 1
                best = max(best, current[index])
        previous = current
    return best


def _build_payload(
    cues: list[SubtitleCue],
    context: dict[str, Any],
    model: str,
    target_language: str,
    ignored_texts: list[str],
    extra_prompt: str = "",
) -> dict[str, Any]:
    subtitles = [
        {
            "id": cue.index,
            "start": cue.start,
            "end": cue.end,
            "source": cue.text,
        }
        for cue in cues
    ]
    system = (
        f"你是专业影视字幕翻译。把输入原文（包括中文、韩语、日语、英语等）翻译成自然、简洁、口语化的{target_language}。"
        "必须保持 id 不变，不要增删字幕条目，不要解释。只输出 JSON 数组。"
    )
    rules = [
        '严格遵守 context.program 和 context.glossary；source 或 aliases 命中时，必须使用对应 zh。',
        'aliases 包含别名、简称、助词形态和 OCR 误识；命中 aliases 也按同一 zh 翻译。',
        '人物名、角色名、节目名、固定术语不得自行改译、音译或使用近义词。',
        '修复明显 OCR 断字或多余空格，但不要凭空补剧情。',
        '如果相邻字幕明显是同一句话的 OCR 变体，请尽量使用一致译法，避免只改一个小词造成闪烁感。',
        'ignored_texts 中的内容是 logo、水印、固定角标或不应进入字幕正文的噪声；如果输入中残留这些内容，请删除而不是翻译。',
        '不要翻译 logo、水印或节目固定标题，输入里若出现也保持克制处理。',
        '保留原文语气；源文是疑问、反问或请求确认时，译文使用目标语言的问句和标点（中文“？”，英语“?”），不要翻成陈述句。',
        '括号、引号、书名号等成对符号必须成对出现；如果无法确认另一半，删除装饰性符号，不要输出半边括号或半边引号。',
        '输出格式为 [{"id": 1, "zh": "目标语言译文"}]。zh是兼容字段名，不代表中文；context中的zh同样是用户审核的目标语言译名。',
    ]
    if extra_prompt.strip():
        rules.append(f"额外要求：{extra_prompt.strip()}")

    from video_translate.hybrid23.greetings import EXAMPLES, short_reply
    if any(short_reply(line) for cue in cues for line in cue.text.splitlines()):
        rules.append(EXAMPLES + "示例仅说明语境，不是本片证据。只使用指定目标语言。")
    if context.get("before") or context.get("after"):
        rules.append("context.before/after 是本批前后原文，仅供判断指代、语气和断句，"
                     "绝不输出或拼入本批。只翻译 subtitles 的 id，每个恰好一次。")
    rules.append("同一句原文持续显示时译法必须一致。逐条保留同屏配字和对白，"
                 "整行 [配字] 译后仍单独成行，不要因相邻条重复而省略或串行。")
    user = {
        "context": context,
        "ignored_texts": ignored_texts,
        "rules": rules,
        "subtitles": subtitles,
    }
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(user, ensure_ascii=False, separators=(",", ":"))},
        ],
        "temperature": 0.2,
    }
    if model.startswith("doubao-seed-2-1-"):
        payload["thinking"] = {"type": "disabled"}
    return payload


def _print_glossary_context(context: dict[str, Any]) -> None:
    entries = context.get("glossary") or []
    names = [str(entry.get("source", "")) for entry in entries if isinstance(entry, dict)]
    program = context.get("program") or {}
    program_name = program.get("source") if isinstance(program, dict) else None
    parts = []
    if program_name:
        parts.append(f"program={program_name}")
    if names:
        parts.append(f"glossary={len(names)}:{','.join(names[:12])}")
    else:
        parts.append("glossary=0")
    print("translate_rag: " + " ".join(parts), flush=True)


def _request_batch_translation_mapping(
    batch: list[SubtitleCue],
    *,
    glossary: Glossary,
    endpoint: str,
    api_key: str,
    model: str,
    target_language: str,
    ignored_texts: list[str],
    extra_prompt: str,
    batch_label: str,
    fallback_models: list[str] | tuple[str, ...] = (),
    source: list[SubtitleCue] | None = None,
) -> dict[int, str]:
    before, after = [], []
    if source:
        start, end = batch[0].index - 1, batch[-1].index
        before = [c.text for c in source[max(0, start - 3):start] if batch[0].start - c.end <= 10]
        after = [c.text for c in source[end:end + 3] if c.start - batch[-1].end <= 10]
    context = glossary.translation_context([*before, *(cue.text for cue in batch), *after])
    if before or after:
        context.update(before=before, after=after)
    _print_glossary_context(context)
    payload = _build_payload(batch, context, model, target_language, ignored_texts, extra_prompt)
    try:
        # Keep timeout splitting/fallback, but back off on provider congestion
        # instead of splitting one overloaded request into several more.
        for attempt in range(1, 4):
            try:
                mapping = _request_translation_mapping(endpoint, api_key, payload, batch_label, max_attempts=1)
                break
            except RuntimeError as exc:
                response = getattr(exc.__cause__, "response", None)
                status = getattr(response, "status_code", None)
                if attempt == 3 or status not in {429, 500, 502, 503, 504}:
                    raise
                retry_after = response.headers.get("Retry-After", "")
                seconds = min(int(retry_after), 60) if retry_after.isdigit() else 2 ** attempt
                print(f"translate_rate_retry: {batch_label} status={status} wait={seconds}s", flush=True)
                time.sleep(seconds)
        return {cue.index: mapping[cue.index] for cue in batch if cue.index in mapping}
    except (requests.Timeout, requests.ConnectionError) as exc:
        remaining_fallbacks = list(fallback_models)
        if remaining_fallbacks:
            fallback_model = remaining_fallbacks.pop(0)
            print(
                f"translate_model_fallback: {batch_label} {model} -> {fallback_model} after {type(exc).__name__}: {exc}",
                flush=True,
            )
            return _request_batch_translation_mapping(
                batch,
                glossary=glossary,
                endpoint=endpoint,
                api_key=api_key,
                model=fallback_model,
                fallback_models=remaining_fallbacks,
                target_language=target_language,
                ignored_texts=ignored_texts,
                extra_prompt=extra_prompt,
                batch_label=f"{batch_label} fallback {fallback_model}",
                source=source,
            )
        if len(batch) <= 1:
            raise
        midpoint = max(1, len(batch) // 2)
        left = batch[:midpoint]
        right = batch[midpoint:]
        print(
            f"translate_batch_split: {batch_label} size={len(batch)} -> {len(left)}+{len(right)} after {type(exc).__name__}: {exc}",
            flush=True,
        )
        mapping = _request_batch_translation_mapping(
            left,
            glossary=glossary,
            endpoint=endpoint,
            api_key=api_key,
            model=model,
            fallback_models=fallback_models,
            target_language=target_language,
            ignored_texts=ignored_texts,
            extra_prompt=extra_prompt,
            batch_label=f"{batch_label}a",
            source=source,
        )
        mapping.update(
            _request_batch_translation_mapping(
                right,
                glossary=glossary,
                endpoint=endpoint,
                api_key=api_key,
                model=model,
                fallback_models=fallback_models,
                target_language=target_language,
                ignored_texts=ignored_texts,
                extra_prompt=extra_prompt,
                batch_label=f"{batch_label}b",
                source=source,
            )
        )
        return mapping


def _request_translation(
    url: str,
    api_key: str,
    payload: dict[str, Any],
    *,
    max_attempts: int | None = None,
    timeout_seconds: float | None = None,
) -> str:
    timeout = _request_timeout_seconds() if timeout_seconds is None else max(0.1,float(timeout_seconds))
    max_attempts = max(1, max_attempts or _request_max_attempts())
    for attempt in range(1, max_attempts + 1):
        try:
            response = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=timeout,
            )
            try:
                response.raise_for_status()
            except requests.HTTPError as exc:
                status = response.status_code
                if attempt < max_attempts and (status == 429 or 500 <= status < 600):
                    _sleep_before_retry(attempt, max_attempts, f"status={status}")
                    continue
                body = response.text.strip()
                model = payload.get("model", "")
                raise RuntimeError(f"Volcengine request failed: status={status}, model={model}, url={url}, body={body}") from exc
            data = response.json()
            return str(data["choices"][0]["message"]["content"])
        except (requests.Timeout, requests.ConnectionError) as exc:
            if attempt >= max_attempts:
                raise
            _sleep_before_retry(attempt, max_attempts, repr(exc))
    raise RuntimeError("Volcengine request failed after retries")


def _request_timeout_seconds() -> float:
    return float(os.environ.get("LLM_REQUEST_TIMEOUT") or os.environ.get("ARK_REQUEST_TIMEOUT", "240"))


def _request_max_attempts() -> int:
    return max(1, int(os.environ.get("LLM_REQUEST_RETRIES") or os.environ.get("ARK_REQUEST_RETRIES", "3")))


def _sleep_before_retry(attempt: int, max_attempts: int, reason: str) -> None:
    wait_seconds = min(2 ** (attempt - 1), 8)
    print(f"translate_request_retry: attempt {attempt}/{max_attempts} wait={wait_seconds}s {reason}", flush=True)
    time.sleep(wait_seconds)


def _request_translation_mapping(
    url: str,
    api_key: str,
    payload: dict[str, Any],
    batch_label: str,
    *,
    max_attempts: int | None = None,
) -> dict[int, str]:
    if max_attempts is None:
        result = _request_translation(url, api_key, payload)
    else:
        result = _request_translation(url, api_key, payload, max_attempts=max_attempts)
    try:
        return _parse_translation_mapping(result)
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"translate_json_retry: {batch_label} {exc}", flush=True)
        repair_payload = _build_json_repair_payload(payload, result, str(exc))
        repair_result = _request_translation(url, api_key, repair_payload)
        try:
            return _parse_translation_mapping(repair_result)
        except (json.JSONDecodeError, ValueError) as repair_exc:
            print(f"translate_json_retry_failed: {batch_label} {repair_exc}; retry original batch", flush=True)
            retry_result = _request_translation(url, api_key, payload)
            return _parse_translation_mapping(retry_result)


def _build_json_repair_payload(payload: dict[str, Any], bad_content: str, error: str) -> dict[str, Any]:
    messages = list(payload.get("messages") or [])
    return {
        **payload,
        "messages": messages
        + [
            {"role": "assistant", "content": bad_content[:12000]},
            {
                "role": "user",
                "content": (
                    "你上一次回复不是合法 JSON，解析错误为："
                    f"{error}\n"
                    "请只修复 JSON 格式，不要改写、增删或解释翻译内容。"
                    "输出必须是合法 JSON 数组，格式严格为 "
                    '[{"id": 1, "zh": "原有目标语言译文"}]。zh是兼容字段名，不得把非中文译文改成中文。'
                ),
            },
        ],
        "temperature": 0,
    }


def _parse_translation_mapping(content: str) -> dict[int, str]:
    parsed = _parse_json_content(content)
    if isinstance(parsed, dict):
        parsed = parsed.get("translations") or parsed.get("items") or []
    if not isinstance(parsed, list):
        raise ValueError("translation response must be a JSON array or object containing translations/items")
    mapping: dict[int, str] = {}
    for item in parsed:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id") or item.get("index")
        raw_text = item.get("zh") or item.get("text") or item.get("translation")
        if not isinstance(raw_text, str) or not str(raw_id).isdecimal():
            continue
        raw_text = raw_text.replace("\r\n", "\n").strip()
        if not raw_text or re.search(r"\n\s*\n|\x00|\r", raw_text):
            # A blank line would start another SRT block. Retry only this id.
            continue
        cid = int(raw_id)
        if cid in mapping and mapping[cid] != raw_text:
            raise ValueError(f"conflicting translations for id {cid}")
        mapping[cid] = raw_text
    return mapping


def _extract_json_candidate(text: str) -> str:
    start = -1
    opening = ""
    for index, char in enumerate(text):
        if char in "[{":
            start = index
            opening = char
            break
    if start < 0:
        return text

    closing = "]" if opening == "[" else "}"
    stack = [closing]
    in_string = False
    escaped = False
    for index in range(start + 1, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "[{":
            stack.append("]" if char == "[" else "}")
        elif char in "]}":
            if not stack or char != stack[-1]:
                return text[start:]
            stack.pop()
            if not stack:
                return text[start : index + 1]
    return text[start:]


def _chat_completions_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return f"{base}/chat/completions"


def _load_dotenv(anchor: Path) -> None:
    from video_translate.env import load_dotenv

    load_dotenv(anchor)
