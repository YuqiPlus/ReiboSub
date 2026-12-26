"""Human source edits are bound to an exact cue, never to a translation term."""
from dataclasses import replace
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
import threading

from video_translate import glossary_memory as gm
from video_translate.asr_review_web import write_json_atomic
from video_translate.subtitle.srt import read_srt, write_srt

_LOCK = threading.RLock()


def review_examples(records, language):
    """Export only same-language source pairs, never translations or task metadata."""
    pairs = {}
    for r in sorted(records, key=lambda item: item.get("at", 0), reverse=True):
        if r.get("language") != language:
            continue
        old, new = r["original"].strip(), r["corrected"].strip()
        if old and new and old != new:
            pairs.setdefault((old, new), {"original": old, "corrected": new})
    return list(pairs.values())


class GlyphHints:
    """Index mistakes inside longer lines. A match only requests a fresh reading."""
    def __init__(self, examples):
        self.index = {}
        for pair in examples:
            old, new = map(self.key, (pair["original"], pair["corrected"]))
            if not old or old == new:
                continue
            anchors = {old}
            for op, a, b, _, _ in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
                if op == "equal":
                    continue
                if b - a >= 2:
                    anchors.add(old[a:b])
                # Never flag an isolated Korean syllable out of context.
                for start in range(max(0, a - 1), min(b, len(old) - 1)):
                    anchors.add(old[start:start + 2])
            for anchor in sorted(anchors):
                self.index.setdefault(anchor, []).append(pair)

    @staticmethod
    def key(s):
        return re.sub(r"[^\w]", "", s).casefold()

    def matches(self, text):
        word = self.key(text)
        hits = []
        for anchor, examples in self.index.items():
            if anchor == word or (len(anchor) >= 2 and anchor in word):
                for ex in examples:
                    if ex not in hits:
                        hits.append(ex)
        return hits[:3]


def edits(data, texts=None, *, allow_applied=False):
    changes = {}
    for _, item in gm.entries(data):
        rows = item.get("ocr_corrections")
        if not rows or item.get("reviewed") is not True:
            continue
        if not isinstance(rows, list) or item.get("zh"):
            raise ValueError("原文纠错不能同时作为固定译名")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("无效的原文纠错")
            cid = row.get("id")
            old, new, target = (row.get(k, "") for k in ("original", "corrected", "translation"))
            if (type(cid) is not int or cid < 1 or
                    any(not isinstance(t, str) or len(t) > 2000 or re.search(r"\r|\n\s*\n|-->|\x00", t)
                        for t in (old, new, target)) or not old or not new.strip() or new.strip() == old
                    or not gm.key(item.get("source")) or gm.key(item["source"]) not in gm.key(old)):
                raise ValueError("请填写这条字幕修正后的完整原文，不要填写时间轴或空行")
            if texts is not None and texts.get(cid) != old and not (allow_applied and texts.get(cid) == new.strip()):
                raise ValueError(f"第 {cid} 条原文已变化，请重新加载审核表")
            entry = dict(id=cid, original=old, corrected=new.strip(), translation=target.strip())
            if cid in changes and changes[cid] != entry:
                raise ValueError(f"第 {cid} 条有两份不同的修正，请统一为同一份完整原文")
            changes[cid] = entry
    return changes


def rebind_reviewed(data, previous, old_cues, new_cues):
    """Move only an unchanged human correction from a known earlier review.

    A cue number alone is not an identity after resegmentation. Require both
    time overlap and an exact full line, including any simultaneous captions.
    Never guess between repeated lines or apply a partial correction.
    """
    old = {c.index: c for c in old_cues}
    current = {c.index: c.text for c in new_cues}
    approved = {(section, item.get("source"), row["id"]): row
                for section, item in gm.entries(previous) if item.get("reviewed")
                for row in item.get("ocr_corrections") or []}
    changed = False
    for section, item in gm.entries(data):
        if not item.get("reviewed"):
            continue
        for row in item.get("ocr_corrections") or []:
            cid = row["id"]
            original, corrected = row["original"], row["corrected"].strip()
            if current.get(cid) in (original, corrected):
                continue
            prior = old.get(cid)
            if (not prior or prior.text != original or
                    approved.get((section, item.get("source"), cid)) != row):
                continue
            matches = [c for c in new_cues if c.text in (original, corrected)
                       and min(c.end, prior.end) > max(c.start, prior.start)]
            if len(matches) != 1:
                continue
            new_id = matches[0].index
            row["id"] = new_id
            evidence = [new_id if i == cid else i for i in item.get("evidence_ids") or []]
            item["evidence_ids"] = list(dict.fromkeys([*evidence, new_id]))
            changed = True
    return changed


def apply(cues, data):
    changes = edits(data, {c.index: c.text for c in cues}, allow_applied=True)
    return [replace(c, text=changes[c.index]["corrected"]) if c.index in changes else c for c in cues]


def corrected_copy(source, data, folder):
    if not edits(data):
        return Path(source)
    cues = read_srt(Path(source))
    corrected = apply(cues, data)
    if cues == corrected:
        return Path(source)
    path = Path(folder) / ("source.corrected." + gm.digest([(c.start, c.end, c.text) for c in corrected])[:20] + ".srt")
    if not path.exists():
        write_srt(corrected, path)
    if read_srt(path) != corrected:
        raise ValueError("原文纠错副本未通过校验")
    return path


def check_answer(item):
    value = str(item.get("zh") or "").strip()
    if (item.get("reviewed") and item.get("memory_scope", "history") != "once"
            and item.get("type") in {"person", "character", "nickname"}
            and re.fullmatch(r"(?:\[.+\]|【.+】)", value, re.S)):
        raise ValueError("人名里填了整句配字。请选「原文有误」或「仅本次」以免记成译名。")


class Memory:
    """One-way examples of OCR errors. Never apply a past fix automatically."""
    def __init__(self, root):
        self.path = Path(root) / "configs/ocr_corrections.json"

    def read(self):
        doc = json.loads(self.path.read_bytes()) if self.path.exists() else None
        return doc or {"revision": 0, "records": {}, "seen": []}

    def save(self, doc):
        doc["revision"] += 1
        write_json_atomic(self.path, doc)

    def learn(self, data, ctx, stamp, receipt):
        changes = edits(data)
        if not changes:
            return
        with _LOCK:
            doc = self.read()
            if receipt in doc["seen"]:
                return
            for _, item in gm.entries(data):
                if not item.get("reviewed"):
                    continue
                for row in item.get("ocr_corrections") or []:
                    fix = changes[row["id"]]
                    ident = gm.digest(ctx["language"], ctx["video"], row["id"], fix["original"], item["source"])
                    doc["records"][ident] = dict(id=ident, source=item["source"], language=ctx["language"],
                        program=ctx["program"], title=ctx["title"], cue_id=row["id"], at=stamp,
                        original=fix["original"], corrected=fix["corrected"])
            doc["seen"].append(receipt)
            self.save(doc)

    def suggest(self, items, ctx):
        records = sorted(self.read()["records"].values(), key=lambda r: (
            bool(ctx["program"]) and gm.key(r["program"]) == gm.key(ctx["program"]), r["at"]), reverse=True)
        for item in items:
            examples = [r for r in records if r["language"] == ctx["language"]
                        and gm.key(r["source"]) == gm.key(item["source"])]
            if examples:
                item["ocr_examples"] = examples[:3]
                item["suggested_zh"] = ""
                if item.get("memory"):
                    item["memory"]["reliable"] = False

    def recall(self, draft, ctx, texts):
        """Resurface a previously corrected full cue even if extraction skipped it."""
        found = {gm.key(item.get("source")) for _, item in gm.entries(draft)}
        index = {}
        for cid, text in texts.items():
            index.setdefault(gm.key(text), []).append(cid)
        added = 0
        for example in self.read()["records"].values():
            name = gm.key(example["source"])
            if name in found or example["language"] != ctx["language"]:
                continue
            ids = index.get(gm.key(example["original"]))
            if ids:
                if not draft.get("terms"):
                    draft["terms"] = []
                draft["terms"].append(dict(source=example["source"], type="term", basis="subtitle",
                                           zh="", reviewed=False, evidence_ids=ids[:8],
                                           note="此原句曾有 OCR 误读，请核对本次画面。"))
                found.add(name)
                added += 1
        return added

    def manage(self, payload):
        with _LOCK:
            doc = self.read()
            if payload.get("action", "list") != "list":
                if payload.get("action") != "delete" or doc["revision"] != payload.get("revision"):
                    raise ValueError("纠错记忆已更新，请刷新后重试")
                doc["records"].pop(payload.get("id"), None)
                self.save(doc)
            return dict(revision=doc["revision"], items=sorted(doc["records"].values(),
                                                               key=lambda r: -r["at"]))
