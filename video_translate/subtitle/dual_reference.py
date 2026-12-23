from __future__ import annotations

import json
import re
from pathlib import Path

from video_translate.languages import normalize_source_language
from video_translate.models import SubtitleCue
from video_translate.subtitle.srt import read_srt, write_srt


DEFAULT_MIN_OVERLAP_SECONDS = 0.10


def context_path(source: Path) -> Path:
    if source.name.startswith("dual."):
        return source.with_name("dual.context.srt")
    if source.name == "manual.ko.srt":
        return source.with_suffix(".context.srt")
    return source.with_name("hybrid.context.srt")


def aligned_english(source: Path, cues=None) -> dict[int, str]:
    """Only attach the references for this timeline. Old Korean anchors were mislabelled English."""
    context = context_path(source)
    if not context.is_file() or source == context:
        return {}
    try:
        rows = read_srt(source) if cues is None else cues
        refs = read_srt(context)
        if len(rows) != len(refs) or any(
            a.index != b.index or abs(a.start-b.start) > .001 or abs(a.end-b.end) > .001
            for a, b in zip(rows, refs)
        ):
            return {}
        result = {}
        for cue in refs:
            text = cue.text.partition("英文参考：")[2].strip()
            if text:
                result[cue.index] = text
        body = " ".join(result.values())
        if not re.search("[a-zA-Z]", body) or len(re.findall("[가-힣]", body)) > len(re.findall("[a-zA-Z]", body)):
            return {}
        return result
    except (ValueError, OSError, UnicodeError):
        return {}


def attach_english(source: Path, reference: Path) -> int:
    """Write a separate context file; never mix English into the source used for translation."""
    rows = read_srt(source)
    dual, debug = build_dual_reference_cues(rows, read_srt(reference))
    count = sum(bool(item["reference_text"]) for item in debug)
    if count:
        write_srt(dual, context_path(source))
    return count


def _source_language_label(source_language: str) -> str:
    labels = {"korean": "韩文", "japanese": "日文", "english": "英文", "chinese": "中文", "auto": "原文"}
    return labels.get(normalize_source_language(source_language or "auto"), "原文")


def build_dual_reference_cues(
    source_cues: list[SubtitleCue],
    reference_cues: list[SubtitleCue],
    *,
    min_overlap_seconds: float = DEFAULT_MIN_OVERLAP_SECONDS,
    source_language: str = "korean",
) -> tuple[list[SubtitleCue], list[dict[str, object]]]:
    source_label = _source_language_label(source_language)
    dual_cues: list[SubtitleCue] = []
    debug: list[dict[str, object]] = []
    for source in source_cues:
        reference, overlap = _best_reference_cue(source, reference_cues, min_overlap_seconds=min_overlap_seconds)
        source_text = source.text.strip()
        reference_text = reference.text.strip() if reference else ""
        text = f"{source_label}原文：{source_text}"
        if reference_text:
            text += f"\n英文参考：{reference_text}"
        dual_cues.append(
            SubtitleCue(
                index=source.index,
                start=source.start,
                end=source.end,
                text=text,
                source_track_id=source.source_track_id,
            )
        )
        debug.append(
            {
                "index": source.index,
                "start": source.start,
                "end": source.end,
                "source_text": source_text,
                "reference_text": reference_text,
                "reference_index": reference.index if reference else None,
                "overlap_seconds": overlap,
            }
        )
    return dual_cues, debug


def write_dual_reference_outputs(
    source_cues: list[SubtitleCue],
    reference_cues: list[SubtitleCue],
    out_dir: Path,
    *,
    min_overlap_seconds: float = DEFAULT_MIN_OVERLAP_SECONDS,
    source_language: str = "korean",
) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    dual_cues, debug = build_dual_reference_cues(
        source_cues,
        reference_cues,
        min_overlap_seconds=min_overlap_seconds,
        source_language=source_language,
    )
    source_srt = out_dir / "dual.source.srt"
    context_srt = out_dir / "dual.context.srt"
    debug_json = out_dir / "dual.debug.json"
    write_srt(dual_cues, source_srt)
    write_srt(dual_cues, context_srt)
    debug_json.write_text(json.dumps(debug, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"source_srt": source_srt, "context_srt": context_srt, "debug_json": debug_json}


def _best_reference_cue(
    source: SubtitleCue,
    reference_cues: list[SubtitleCue],
    *,
    min_overlap_seconds: float,
) -> tuple[SubtitleCue | None, float]:
    best: SubtitleCue | None = None
    best_overlap = 0.0
    for reference in reference_cues:
        overlap = _overlap_seconds(source.start, source.end, reference.start, reference.end)
        if overlap > best_overlap:
            best = reference
            best_overlap = overlap
    if best is None or best_overlap < min_overlap_seconds:
        return None, 0.0
    return best, best_overlap


def _overlap_seconds(start_a: float, end_a: float, start_b: float, end_b: float) -> float:
    return max(0.0, min(end_a, end_b) - max(start_a, start_b))
