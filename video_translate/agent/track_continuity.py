"""Project verified edits only along a continuous, uniquely attributed Hybrid track."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from pathlib import Path
import hashlib
import json

from video_translate.hybrid23.caption_consistency import display_rows
from video_translate.hybrid23.layout import paired_states
from video_translate.subtitle.srt import read_srt
from video_translate.utils.text import comparable_text

from .chinese_layout import is_caption
from .sentence_overlap import _read


def key(row):
    return row.get("source"), tuple(row["ids"]), row["role"], row["t"]


def parts(trace, original, translated):
    """Map line blocks, not visual line numbers. A translation can wrap independently."""
    states = paired_states(display_rows(trace))
    if len(states) != len(original) or len(original) != len(translated):
        return []
    anchors = defaultdict(set)
    for (a, b, live), src, dst in zip(states, original, translated):
        if ((round(src.start*1000), round(src.end*1000)) != (a, b)
                or (src.index, src.start, src.end) != (dst.index, dst.start, dst.end)
                or src.text != "\n".join(r["t"] for r in live)):
            return []
        if len(live) == 1:
            anchors[key(live[0])].add(dst.text)
    result = []
    for (a, b, live), src, dst in zip(states, original, translated):
        slots = _read(a, b, live, src, dst)
        if slots:
            result.append({key(r): slots[r["order"]][2] for r in live})
        elif len(live) == 1:
            result.append({key(live[0]): dst.text})
        elif len(live) == 2 and all(r["role"] == "D" for r in live):
            left, right = map(key, live)
            lines = dst.text.splitlines()
            cuts = [i for i in range(1, len(lines))
                    if "\n".join(lines[:i]) in anchors[left] or "\n".join(lines[i:]) in anchors[right]]
            if len(cuts) == 1 and not any(map(is_caption, lines)):
                i = cuts[0]
                result.append({left: "\n".join(lines[:i]), right: "\n".join(lines[i:])})
            else:
                result.append({})
        else:
            result.append({})
    return result


def inherit(trace, original, target, decisions, locked=()):
    changes = {d["id"]: d for d in decisions if d.get("action") == "revise"
               and d.get("independent_review", {}).get("verdict") == "approve"
               and d.get("after") and not d.get("suppressed_in_delivery")}
    if not changes:
        return target, []
    before = [replace(c, text=changes[c.index]["before"]) if c.index in changes else c for c in target]
    old, new = parts(trace, original, before), parts(trace, original, target)
    blocked = set(locked) | {d["id"] for d in decisions}
    proposals = defaultdict(set)
    for i, (prior, current) in enumerate(zip(old, new)):
        if target[i].index not in changes:
            continue
        for k, stale in prior.items():
            fixed = current.get(k)
            if not fixed or stale == fixed or k[2] != "D" or not k[1]:
                continue
            for step in (-1, 1):
                j = i + step
                while 0 <= j < len(target):
                    left, right = sorted((j, j-step))
                    if (target[left].end != target[right].start or target[j].index in blocked
                            or new[j].get(k) != stale):
                        break
                    proposals[j, k].add(fixed)
                    j += step
    log = []
    for (j, k), options in proposals.items():
        if len(options) == 1:
            value = next(iter(options))
            log.append(dict(id=target[j].index, track=list(k[1]), before=new[j][k], after=value))
            new[j][k] = value
    touched = {p["id"] for p in log}
    return [replace(c, text="\n".join(new[i].values())) if c.index in touched else c
            for i, c in enumerate(target)], log


def issues(trace, original, target, omitted=()):
    """Full pass; protect genuine repeated speech, captions and short reactions."""
    decisions = trace.get("track_review", {}).get("decisions", [])
    suspect = {d["id"] for d in decisions if d["action"] == "suspect"}
    partial = {d["id"] for d in decisions if d["action"] == "keep"
               and all((d.get(k) or {}).get("action") == "partial" for k in ("vote", "second"))}
    seen = set()
    problems = []
    for (a, b, live), src, dst, blocks in zip(paired_states(display_rows(trace)), original, target,
                                              parts(trace, original, target)):
        if src.index in omitted:
            continue
        screen = [r for r in live if not r.get("source") and r["role"] == "D"]
        for r in live:
            if r.get("source") != "asr310":
                continue
            reason = None
            if r.get("cue") in suspect and r["cue"] not in seen:
                seen.add(r["cue"])
                reason = "融合稿缺乏同期两路听写与画面支持，请核实原声，不能仅因译文流畅通过。"
            if screen and r.get("cue") in partial and r["cue"] not in seen:
                seen.add(r["cue"])
                reason = "两轮复核均判断有部分重复，但未能安全分离插话；保留两轨，请核对说话人。"
            voice = comparable_text(blocks.get(key(r), ""))
            if len(voice) >= 5 and any(
                voice == comparable_text(line)
                for row in screen for line in blocks.get(key(row), "").splitlines()
                if not is_caption(line)
            ):
                reason = "同一中文长句同时出现于画面对白和语音轨，请核查是否为独立发言。"
            if reason:
                problems.append(dict(id=src.index, kind="semantic_uncertain", source_quote=src.text,
                                     translation_quote=dst.text, reason_zh=reason))
                break
    return problems


def load_trace(source):
    if source.get("pipeline") != "hybrid23" or not source.get("trace"):
        return None
    trace = json.loads(Path(source["trace"]).read_bytes())
    if isinstance(trace, dict) and trace.get("dialogue_audit", {}).get("engine") == "asr310":
        return trace


def validate_layout(before, after):
    """Fail before publishing a new repeated line; never remove real repeats."""
    from collections import Counter

    def counts(cue):
        return Counter(comparable_text(line) for line in cue.text.splitlines()
                       if not is_caption(line))

    for prior, final in zip(before, after, strict=True):
        old = counts(prior)
        if any(len(line) >= 5 and n > max(1, old[line]) for line, n in counts(final).items()):
            raise ValueError(f"排版在第 {prior.index} 条引入重复对白，拒绝使用该方案")


def check(state, source, issues_before, omitted=()):
    if state.get("execution_policy", {}).get("targeted_translation_review"):
        return
    trace = load_trace(source)
    if not trace:
        return
    done = {i.get("id") for i in issues_before}
    done.update(source.get("patched_ids", ()))
    done.update(source.get("protected_ids", ()))
    done.update(int(i) for i in state.get("user_confirmations", {}) if str(i).isdigit())
    original, target = read_srt(Path(source["path"])), read_srt(Path(state["translated"]))
    issues_before.extend(issues(trace, original, target, set(omitted) | done))


def carry_review(state, source, result):
    from .translation_review import replace_only_cue_text

    if (not result.get("changed_ids") or state.get("pending_reply_review")
            or state.get("execution_policy", {}).get("targeted_translation_review")):
        return result
    trace = load_trace(source)
    if not trace:
        return result
    locked = set(source.get("patched_ids", ())) | set(source.get("protected_ids", ()))
    locked.update(state.get("reviewed_translation_ids", ()))
    locked.update(int(i) for i in state.get("user_confirmations", {}) if str(i).isdigit())
    locked.update(x["id"] for x in state.get("approved_suppressions", ()))
    path = Path(result["translated_srt"])
    original, target = read_srt(Path(source["path"])), read_srt(path)
    updated, log = inherit(trace, original, target, result["decisions"], locked)
    if not log:
        return result
    replacements = {x.index: y.text for x, y in zip(target, updated) if x.text != y.text}
    data = replace_only_cue_text(path.read_bytes(), replacements)
    dest = path.with_suffix(".continuous.srt")
    with dest.open("xb") as f:
        f.write(data)
    if read_srt(dest) != updated:
        raise ValueError("跨轨纠错改变了非目标字幕或时间轴")
    return dict(result, reviewed_srt=str(path), translated_srt=str(dest),
                output_sha256=hashlib.sha256(data).hexdigest(), inherited=log,
                changed_ids=sorted(set(result["changed_ids"]) | set(replacements)))
