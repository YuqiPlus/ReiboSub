"""Local glossary memory. Only human confirmations and explicit edits are durable."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import threading
import time
import unicodedata

from video_translate.asr_review_web import write_json_atomic
from video_translate.translation_languages import target_language_code

_LOCK = threading.RLock()
SCOPES = {"history", "program", "global", "once"}
_LANG = {"ko": "korean", "ja": "japanese", "zh": "chinese", "en": "english"}


def key(value):
    return "".join(unicodedata.normalize("NFKC", str(value or "")).casefold().split())


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def context(data, *, title="", video="", channel="", language="", target=""):
    source = str(data.get("source_language") or language or "").lower()
    if source == "auto":
        source = language
    program = (data.get("program") or {}).get("source", "")
    identity = data.get("identity") or {}
    if identity.get("version") == 2:
        title = identity.get("title") or title
        channel = identity.get("channel_id") or channel
    return dict(language=_LANG.get(source, source), target=target_language_code(data.get("target_language") or target),
                program=str(program or "").strip(), channel=str(channel or ""), title=str(title or "")[:300],
                video=digest(video), grounded=identity.get("version")==2,
                ambiguous=bool(identity.get("ambiguous")))


def entries(data):
    if data.get("program"):
        yield "program", data["program"]
    for section in ("characters", "terms"):
        for item in data.get(section) or []:
            if isinstance(item, dict):
                yield section, item


def kind(item, section):
    if section == "program" or item.get("type") in ("program", "show_title", "channel"):
        return "program"
    if item.get("type") in ("person", "nickname", "character") or section == "characters":
        return "person"
    return item.get("type") or "term"


def set_scope(records, row, scope):
    if scope not in SCOPES - {"once"} or (scope == "program" and not row["program"]):
        raise ValueError("请先指定节目，或选择其他记忆范围")
    if scope in {"program", "global"}:
        for other in records.values():
            if (other["language"] == row["language"] and other["target"] == row["target"]
                    and key(other["source"]) == key(row["source"]) and other["scope"] == scope
                    and (scope == "global" or key(other["program"]) == key(row["program"]))):
                other["scope"] = "history"
    row["scope"] = scope


def learn(book, data, ctx, stamp, receipt):
    """Deduplicate by video, not task attempts. Never use suggested_zh or model aliases."""
    if not ctx["language"] or ctx["language"] == "auto" or receipt in book["seen"]:
        return False
    records = book["records"]
    for section, item in entries(data):
        if item.get("ocr_corrections"):
            continue
        source = str(item.get("source") or "").strip()
        value = str(item.get("zh") or "").strip()
        scope = item.get("memory_scope", "history")
        if (item.get("reviewed") is not True or not source or not value or scope not in SCOPES
                or scope == "once" or (scope == "program" and not ctx["program"])):
            continue
        role = item.get("role") or "unknown"
        ident = record_id(ctx["language"], ctx["target"], ctx["program"], source, value, role)
        row = records.setdefault(ident, dict(id=ident, language=ctx["language"], target=ctx["target"],
            source=source, value=value, program=ctx["program"], kind=kind(item, section), role=role, aliases=[],
            scope="history", origins={}, updated=stamp))
        row["origins"][ctx["video"]] = dict(title=ctx["title"], channel=ctx["channel"], at=stamp)
        row["updated"] = max(row["updated"], stamp)
        if scope != "history":
            set_scope(records, row, scope)
    book["seen"].append(receipt)
    return True


def record_id(language, target, program, name, value, role):
    parts = [language, target, key(program), key(name), value]
    if role and role != "unknown":
        parts.append(role)
    return digest(*parts)


class Memory:
    """Single web writer. Same revision-aware Redis cache as other project documents."""
    def __init__(self, root):
        self.path = Path(root) / "configs/glossary_memory.json"

    def read(self):
        data = json.loads(self.path.read_bytes()) if self.path.exists() else None
        return data or {"records": {}, "seen": [], "revision": 0}

    def save(self, book):
        book["revision"] += 1
        write_json_atomic(self.path, book)

    def ingest(self, snapshots):
        with _LOCK:
            book = self.read()
            before = len(book["seen"])
            for data, ctx, stamp, receipt in snapshots:
                learn(book, data, ctx, stamp, receipt)
            if len(book["seen"]) != before:
                self.save(book)
            return len(book["seen"]) - before

    def manage(self, payload):
        with _LOCK:
            book = self.read()
            records = book["records"]
            action = payload.get("action", "list")
            if action != "list":
                if action not in ("save", "delete") or book["revision"] != payload.get("revision"):
                    raise ValueError("记忆库已变化，请刷新后重试")
                ident = payload.get("id")
                if ident not in records:
                    raise ValueError("记录不存在")
                if action == "delete":
                    del records[ident]
                else:
                    row = records[ident]
                    value = payload.get("value")
                    aliases = payload.get("aliases", [])
                    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 300:
                        raise ValueError("译名不能为空，最长 300 字")
                    if not isinstance(aliases, list) or len(aliases) > 20 or any(
                            not isinstance(a, str) or not 1 <= len(a.strip()) <= 100 for a in aliases):
                        raise ValueError("最多添加 20 个别名，每个不超过 100 字")
                    row.update(value=value.strip(), aliases=list(dict.fromkeys(a.strip() for a in aliases)),
                               updated=time.time())
                    new_id = record_id(row["language"],row["target"],row["program"],row["source"],row["value"],row.get("role"))
                    if new_id != ident:
                        if new_id in records:
                            raise ValueError("该译法已存在，请直接固定已有记录")
                        row["id"] = new_id
                        records[new_id] = records.pop(ident)
                    set_scope(records, row, payload.get("scope"))
                self.save(book)
            return {"revision": book["revision"], "items": [
                {**row, "origins": sorted(row["origins"].values(), key=lambda o: -o["at"])}
                for row in sorted(records.values(), key=lambda r: -r["updated"])]}


def applicable(ctx, book):
    program = key(ctx["program"])
    if not program and ctx["title"] and not ctx.get("grounded"):
        title = key(ctx["title"])
        names = {key(r["program"]) for r in book["records"].values()
                 if (r["language"], r["target"]) == (ctx["language"], ctx["target"])
                 and len(key(r["program"])) >= 4 and key(r["program"]) in title}
        if len(names) == 1:
            program = names.pop()
    for row in book["records"].values():
        if (row["language"], row["target"]) != (ctx["language"], ctx["target"]):
            continue
        same = bool(program and key(row["program"]) == program)
        if row["scope"] == "program" and not same:
            continue
        channel = bool(ctx["channel"] and any(o["channel"] == ctx["channel"] for o in row["origins"].values()))
        rank = {"program": 5, "global": 4}.get(row["scope"], 3 if same else 2 if channel else 1)
        yield rank, row


def add_missing_pins(data, ctx, book, cues):
    """Only augment fresh drafts, with literal evidence. Never insert a translation."""
    found = {key(item.get("source")) for _, item in entries(data)}
    added = 0
    for rank, row in sorted(applicable(ctx, book), key=lambda pair: -pair[0]):
        names = [row["source"], *row["aliases"]]
        if rank < 4 or any(key(name) in found for name in names):
            continue
        for name in names:
            if len(key(name)) < 2:
                continue
            pattern = re.compile(r"(?<!\w)" + re.escape(name) +
                                 r"(?=$|\W|(?:은|는|이|가|을|를|와|과|도|의|에게|에서|님|씨)(?!\w))", re.I)
            evidence = [i for i, text in cues.items() if pattern.search(text)][:5]
            if not evidence:
                continue
            section = "characters" if row["kind"] == "person" else "terms"
            if not data.get(section):
                data[section] = []
            data[section].append(dict(source=name, type=row["kind"], zh="", reviewed=False,
                                      evidence_ids=evidence, note="原句命中已固定的译名，请核对语境"))
            found.update(key(n) for n in names)
            added += 1
            break
    return added


def recommend(items, ctx, book):
    """Rank exact labels and explicitly curated aliases. Never mutate approval fields."""
    items = list(items)
    index = defaultdict(list)
    for rank, row in applicable(ctx, book):
        for name in {key(s) for s in [row["source"], *row["aliases"]]}:
            index[name].append((rank, row))
    people = {key(i["source"]) for i in items if i["section"]=="characters"}
    for item in items:
        name = key(item["source"])
        expected = kind(item,item["section"])
        role = item.get("role") or "unknown"
        candidates = []
        for rank,row in index.get(name, []):
            if expected != row["kind"] and {expected,row["kind"]} & {"program","person"}:
                continue
            other = row.get("role","unknown")
            if role != "unknown" and other != "unknown" and role != other:
                continue
            candidates.append((rank,row))
        matches = sorted(candidates, key=lambda pair: (
            pair[0], key(pair[1]["source"]) == name, pair[1]["kind"] == kind(item,item["section"]),
            pair[1]["updated"]), reverse=True)
        if not matches:
            continue
        grouped = {}
        for rank, row in matches:
            candidate = grouped.setdefault(row["value"], dict(value=row["value"], rank=rank, source=row["source"],
                program=row["program"], scope=row["scope"], origins={}, kind=row["kind"]))
            if candidate["rank"] == rank and key(candidate["program"]) == key(row["program"]):
                candidate["origins"].update(row["origins"])
        best = next(iter(grouped.values()))
        fixed = best["rank"] >= 4
        conflict = any(x["value"] != best["value"] and (best["rank"] < 3 or x["rank"] == best["rank"])
                       for x in grouped.values())
        consistent = (best["kind"] == kind(item,item["section"]) and
            (best["rank"] == 3 or (len(best["origins"]) >= 2 and best["kind"] not in {"person","phrase","term"})))
        peers = []
        if ctx.get("grounded") and expected == "person" and not fixed:
            # Recurring co-stars from the same reviewed episode, not merely
            # the same channel or a frequently seen first name.
            peers = sorted({r["source"] for n in people - {name} for score,r in index.get(n, [])
                            if score >= 3 and r["kind"]=="person"
                            and key(r["source"]) != key(best["source"])
                            and key(r["program"]) == key(ctx["program"])
                            and best["origins"].keys() & r["origins"].keys()})
            consistent = consistent and bool(peers)
        for candidate in grouped.values():
            origins = candidate.pop("origins")
            candidate.update(count=len(origins), title=max(origins.values(),key=lambda o:o["at"],default={}).get("title",""))
        uncertain = item.get("identity_conflict") or ctx.get("ambiguous")
        item["memory"] = dict(choices=list(grouped.values()), conflict=bool(conflict or uncertain),
                              peers=peers[:3], reliable=not (conflict or uncertain) and (fixed or consistent))
