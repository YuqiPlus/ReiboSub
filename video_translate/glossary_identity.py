"""Ground glossary candidates in this video; a name is not an identity."""
from __future__ import annotations

from collections import Counter
import re
import unicodedata

from video_translate import glossary_memory as memory


def clean(text):
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


def occurrence(source):
    """Keep word boundaries, with attached Korean particles and address forms."""
    name = clean(source).strip()
    if not name or len(name) > 128:
        return re.compile(r"(?!)")
    if re.fullmatch(r"[가-힣\s]+", name):
        body = r"[ \t]*".join(map(re.escape, "".join(name.split())))
        ending = (r"(?:씨|님|형|누나|언니|오빠|아|야|이)?"
                  r"(?:은|는|이|가|을|를|도|만|의|과|와|랑|이랑|한테|에게|에서|에|"
                  r"으로|로|부터|까지|처럼|하고|보고|입니다|이에요|예요|라고|이라고|야|아)?")
        return re.compile(r"(?<!\w)" + body + ending + r"(?!\w)")
    body = r"[ \t]+".join(map(re.escape, name.split()))
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff]", name):
        return re.compile(body)
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9])")


def title_label(name, title):
    """Require the work label, not a guest's name somewhere in the title."""
    label = memory.key(name)
    if len(label) < 2:
        return False
    title = clean(title)
    episode = r"(?:\bep(?:isode)?\.?\s*#?\d|#\d|제?\d+(?:\s*[-~–]\s*\d+)?\s*(?:회|화|편))"
    for match in re.finditer(r"[\[《【〈]([^\]》】〉]+)[\]》】〉]", title):
        if memory.key(match[1]) != label or label in {"en","eng","ko","sub","cc","中字"}:
            continue
        # A leading [guest] or [channel] tag alone is not a show.
        rest = title[match.end():].strip()
        if match[0][0] in "《〈" or re.match(episode, rest) or not rest or rest[0] in "|ᅵ·":
            return True
    for part in re.split(r"[|ㅣᅵ｜·]", title):
        part = re.sub(r"^\s*(?:\[(?:en|ko|sub|eng|cc)\]\s*)+", "", part)
        parts = re.split(episode, part, maxsplit=1)
        if len(parts) == 2 and memory.key(parts[0]) == label:
            return True
    return False


class VideoEvidence:
    def __init__(self, cues, metadata, book, language, target):
        self.title = str(metadata.get("title") or "")[:300]
        self.channel = str(metadata.get("channel") or "")[:120]
        self.description = str(metadata.get("description") or "")[:600]
        counts = Counter(c.index for c in cues)
        self.text = {c.index: clean(c.text.split("英文参考：")[0]) for c in cues
                     if c.index > 0 and counts[c.index] == 1}
        self._matches = {}
        self._positions = {k: i for i, k in enumerate(self.text)}
        self._lines = list(self.text.values())
        ctx = memory.context({}, language=language, target=target)
        records = [r for r in book["records"].values()
                   if (r["language"], r["target"]) == (ctx["language"], ctx["target"])]
        works = {memory.key(r["program"]): r["program"] for r in records
                 if r["program"] and title_label(r["program"], self.title)}
        self.ambiguous = len(works) > 1
        self.work = next(iter(works.values())) if len(works) == 1 else ""
        self.history = []
        for r in records:
            if not self.work or memory.key(r["program"]) != memory.key(self.work):
                continue
            if r["kind"] == "program":
                if memory.key(r["source"]) != memory.key(self.work):
                    continue
            elif not self.ids(r["source"]) or memory.key(r["source"]) == memory.key(self.work):
                continue
            self.history.append(dict(source=r["source"], value=r["value"], kind=r["kind"],
                                     role=r.get("role", "")))

    def ids(self, source):
        if source not in self._matches:
            pattern = occurrence(source)
            self._matches[source] = [i for i, t in self.text.items() if pattern.search(t)]
        return self._matches[source]

    def profile(self):
        return dict(title=self.title, channel=self.channel, description=self.description,
                    work_from_history=self.work, multiple_works=self.ambiguous,
                    reviewed_same_work=self.history[:50])

    def review_cases(self, draft):
        """Collect independent contexts, not eight frames of the same sign."""
        for section in ("characters", "terms"):
            for row in draft[section]:
                name = row["source"]
                positions = [self._positions[i] for i in self.ids(name)]
                scenes = [p for i, p in enumerate(positions) if not i or p - positions[i-1] > 3]
                phonetic = self._sung_neighbours(name, positions)
                if section == "characters" and len(scenes) > 1 and not row.get("identity_conflict") and not phonetic:
                    continue
                context = [[line[:150] for line in self._lines[max(0, p-1):p+2]]
                           for p in scenes[:3]]
                yield row, dict(source=name, section=section, scenes=len(scenes), context=context,
                                phonetic=phonetic)

    def _sung_neighbours(self, name, positions):
        """Flag possible sung fragments, not names merely sounding alike."""
        if not re.fullmatch("[가-힣]{2,5}", name):
            return []
        from video_translate.hybrid23.crosscheck import sound
        matches = set()
        for pos in positions:
            nearby = " ".join(self._lines[max(0,pos-3):pos+4])
            for word in re.findall(r"([가-힣]{3,16})[~～♪♫]+", nearby):
                if len(word)>len(name) and not word.endswith(name) and sound(word).endswith(sound(name)):
                    matches.add(word)
        return sorted(matches)[:4]

    def apply_audit(self, draft, cases, decisions, hint):
        """An auditor can veto a guess, never introduce a new entity/translation."""
        remove = set()
        for i, (row, case) in enumerate(cases):
            decision = decisions.get(i)
            if decision == "keep":
                continue
            name = row["source"]
            if memory.key(name) in memory.key(hint) or row.get("reviewed") or row.get("zh"):
                continue
            ids = self.ids(name)
            # A single visual gag or OCR fragment is not independent support
            # for a new cast member. Do not drop spoken names or recurring ones.
            pattern = occurrence(name)
            only_visual = all(any(pattern.search(fragment) for fragment in
                              re.findall(r"\[([^\]]+)\]", self.text[j]))
                              and not pattern.search(re.sub(r"\[[^\]]+\]", "", self.text[j]))
                              for j in ids)
            protected = any(memory.key(h["source"]) == memory.key(name) for h in self.history)
            if (not protected and
                    (case["section"] == "terms" and decision in ("noise", "ordinary") or
                     decision == "noise" and only_visual and case["scenes"] == 1)):
                remove.add(id(row))
                continue
            row.pop("suggested_zh", None)
            if decision in ("conflict", "noise", "ordinary", "uncertain") or case.get("phonetic"):
                row.update(identity_conflict=True, note="身份或原文仍有疑点，请核实；不确定可以留空。")
        for section in ("characters", "terms"):
            draft[section] = [row for row in draft[section] if id(row) not in remove]

    def validate(self, draft):
        # Rebuild from original cues, not the model's IDs, aliases or confidence.
        result = {"program": None, "characters": [], "terms": []}
        proposal = draft.get("program")
        candidate = str(proposal.get("source") or "").strip() if isinstance(proposal, dict) else ""
        work = self.work
        if not work and not self.ambiguous and title_label(candidate, self.title):
            work = candidate
        if work:
            result["program"] = dict(source=work, type="program", evidence_ids=self.ids(work)[:8],
                                     note="作品名来自视频标题，请确认正式译名。", basis="title")
        for section in ("characters", "terms"):
            for row in draft.get(section, []):
                name = str(row.get("source") or row.get("name") or "").strip()
                if not name or memory.key(name) == memory.key(work):
                    continue
                ids = self.ids(name)
                if not ids:
                    continue
                person = memory.kind(row, section) == "person"
                role = row.get("role")
                if role not in ("actor", "character", "host", "guest", "member", "speaker"):
                    role = "unknown"
                item = dict(source=name, evidence_ids=ids[:8], basis="subtitle",
                            type="person" if person else str(row.get("type") or "term"),
                            note="原字幕中出现的称呼，身份及译法待确认。" if person else "请结合原句确认固定译法。")
                if person:
                    item["role"] = role
                suggested = row.get("suggested_zh")
                if isinstance(suggested, str) and suggested.strip() and not row.get("identity_conflict"):
                    # A bare Korean name cannot prove a celebrity's surname.
                    if not (person and re.fullmatch(r"[가-힣 ]+", name)
                            and len(re.findall(r"[\u3400-\u9fff]", suggested)) > len(memory.key(name))):
                        item["suggested_zh"] = suggested.strip()
                if row.get("identity_conflict"):
                    item.update(identity_conflict=True, note="同一写法有不同身份或译名候选，请逐段核实，必要时留空。")
                dest = "characters" if person else section
                existing = next((x for x in result[dest] if memory.key(x["source"]) == memory.key(name)), None)
                if existing is None:
                    result[dest].append(item)
                elif person and (item.get("identity_conflict") or
                        (role != "unknown" and existing["role"] not in ("unknown", role))):
                    existing.update(identity_conflict=True, role="unknown")
                    existing.pop("suggested_zh", None)
        return result
