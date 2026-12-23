"""Keep speech turns and screen events independent until both have been decoded.

All intervals are half-open, in milliseconds. A screen caption never occupies
a speech slot. ASR-only speech must have a speaker and acoustic corroboration.
"""

import re
from difflib import SequenceMatcher

from video_translate.ocr4.fusion import fuse
from video_translate.ocr4.lines import key, match
from video_translate.ocr4.witness import evidence, speaker


def overlap(x, y):
    return max(0, min(x["h"], y["h"]) - max(x["l"], y["l"]))


def segments(speech):
    """Partition the entire voice channel, without using any screen timestamps."""
    turns = speech["turns"]
    run = []
    who = None
    for i, (a, b, t, p) in enumerate(speech["wh"]):
        if not key(t) or b < a:
            continue
        name = speaker(turns, a, max(a + 1, b))
        if run and (
            a - run[-1][1] > 480
            or (who and name and who != name)
            or re.search(r"[.!?。！？]$", run[-1][2].strip())
            or b - run[0][0] > 4300
        ):
            yield run
            run = []
            who = None
        run.append((a, b, t, p, i))
        who = name or who
    if run:
        yield run


def voice_turn(run, speech):
    a, b = run[0][0], run[-1][1]
    text = "".join(w[2] for w in run).strip()
    phrase = key(text)
    witness = evidence(text, speech["q"], a - 400, b + 400)
    near = witness and witness[1] < b + 100 and witness[2] > a - 100
    prob = sum(w[3] * len(key(w[2])) for w in run) / len(phrase)
    return dict(
        l=a,
        h=b,
        t=text,
        source="voice",
        speaker=speaker(speech["turns"], a, b),
        word_ids=[run[0][-1], run[-1][-1]],
        p=round(prob, 3),
        agreement=witness[0] if near else 0.0,
    )


def reliability(row):
    size = len(key(row["t"]))
    if row["h"] - row["l"] < 140 or not row["speaker"]:
        return False
    if re.search(r"(.{2,})\1{3,}", key(row["t"])):
        return False
    # Avoid hallucinations in applause, jingles and crowd reactions.
    if size <= 3:
        return row["agreement"] == 1 and row["p"] >= 0.72
    return row["agreement"] >= 0.68 and row["p"] >= 0.55


def related(a, b):
    """Similarity in context, tolerant to one OCR substitution or dropped particle."""
    x, y = key(a["t"]), key(b["t"])
    if not x or not y:
        return False
    if x == y:
        return True
    if min(len(x), len(y)) < 3:
        return False
    return match(x, y) >= 0.73 or min(len(x), len(y)) >= 4 and (x in y or y in x)


def uncovered(run, nearby):
    """Partition on word boundaries. A shared clock is not a text match."""
    text, owners = "", []
    for j, w in enumerate(run):
        part = key(w[2])
        text += part
        owners.extend([j] * len(part))
    covered = set()
    for line in nearby:
        ref = key(line["t"])
        # Align only within this line's time neighbourhood. Avoid matching
        # a repeated reply belonging to another speaker further down the turn.
        eligible = [
            k
            for k, j in enumerate(owners)
            if line["l"] - 300 <= (run[j][0] + run[j][1]) / 2 <= line["h"] + 300
        ]
        if not eligible:
            continue
        stream = "".join(text[k] for k in eligible)
        blocks = SequenceMatcher(None, stream, ref, autojunk=False).get_matching_blocks()[:-1]
        count = sum(z.size for z in blocks)
        if not count or (count < 2 and stream != ref and max(len(stream), len(ref)) > 2):
            continue
        if count >= 0.58 * min(len(ref), len(stream)) or max(z.size for z in blocks) >= 3:
            for z in blocks:
                covered.update(owners[eligible[k]] for k in range(z.a, z.a + z.size))
    start = 0
    for end in sorted(covered) + [len(run)]:
        if end > start:
            yield run[start:end]
        start = end + 1


def one_copy(rows):
    kept, dropped = [], []
    # Strong visual readings get first refusal. Different screen lines
    # (including gradual reveals) retain their own exact intervals.
    for row in sorted(rows, key=lambda r: (r["source"] != "screen", -len(key(r["t"])), r["l"])):
        duplicate = None
        if row["source"] != "screen":
            for ref in kept:
                shared = overlap(row, ref)
                if shared < 0.35 * min(row["h"] - row["l"], ref["h"] - ref["l"]):
                    continue
                if ref.get("speaker") and row.get("speaker") and row["speaker"] != ref["speaker"]:
                    continue
                a, b = key(row["t"]), key(ref["t"])
                same_tail = (
                    len(a) == len(b)
                    and len(a) >= 7
                    and a[2:] == b[2:]
                    and shared >= 0.8 * min(row["h"] - row["l"], ref["h"] - ref["l"])
                )
                if (
                    a == b
                    or len(a) >= 2
                    and a in b
                    or (match(a, b) >= 0.78 or same_tail)
                    and len(a) <= len(b) + 1
                ):
                    duplicate = ref
                    break
        if duplicate:
            dropped.append(dict(row, reason="duplicate", kept=duplicate["t"]))
        else:
            kept.append(row)
    return sorted(kept, key=lambda x: x["l"]), dropped


def covered_scene(row, lines, speech):
    """Estimate local spoken-word coverage, not a global programme type."""
    a, b = row["l"] - 11000, row["h"] + 11000
    text = [r for r in lines if r["source"] == "screen" and r["l"] < b and r["h"] > a]
    words = [(l + h) // 2 for l, h, t, p in speech["wh"] if a <= (l + h) // 2 < b and p > 0.5 and key(t)]
    if len(words) < 6:
        return False
    return sum(any(d["l"] - 100 <= m < d["h"] + 100 for d in text) for m in words) >= 0.80 * len(words)


def combine(screen, speech, decisions, *, proposals=None, base=None, roles=None, screen_only=False):
    runs = list(segments(speech))
    voice = [voice_turn(run, speech) for run in runs]
    for i, v in enumerate(voice):
        v["review"] = (roles or {}).get(str(i))
    # V4's on-screen decisions and corroborated suggestions remain candidates,
    # not a veto on the independent speech timeline.
    data = dict(base) if base is not None else fuse(screen, speech, decisions, screen_only=screen_only)
    if not screen_only and proposals is not None and base is None:
        from video_translate.ocr4.recheck import apply

        apply(data, speech, proposals)
    if base is None:
        from .visual import clean

        clean(data, screen, speech, voice)
    if screen_only:
        data.update(voice=voice, arbitration=[], duplicates=[])
        return data
    lines, dropped = one_copy(data["track"])
    audit = []
    for idx, (run, utterance) in enumerate(zip(runs, voice, strict=True)):
        role = (roles or {}).get(str(idx))
        nearby = [r for r in lines if r["l"] < utterance["h"] + 150 and r["h"] > utterance["l"] - 150]
        if any(related(utterance, r) and len(key(r["t"])) >= len(key(utterance["t"])) - 1 for r in nearby):
            audit.append(dict(utterance, status="matched"))
            continue
        for part in uncovered(run, nearby):
            row = voice_turn(part, speech)
            if role == "M":
                status = "non_dialogue"
            elif role == "D" and nearby:
                # This is a turn-level vote, not proof that the remaining
                # words were shown. Hybrid 2.3 checks the final visible rows.
                status = "coverage_unverified"
            elif not reliability(row):
                status = "weak"
            elif (
                role != "A"
                and any(overlap(row, r) for r in nearby)
                and (len(key(row["t"])) < 7 or row["agreement"] < 0.85)
                and covered_scene(row, lines, speech)
            ):
                status = "dense_dialogue"
            elif len(part) < len(run) and len(key(row["t"])) < 4:
                status = "fragment"
            elif any(related(row, r) for r in nearby):
                status = "matched"
            elif role != "A" and any(related(row, c) and overlap(row, c) > 0 for c in data["caps"]):
                status = "in_caption"
            else:
                lines.append(row)
                status = "added"
            audit.append(dict(row, status=status))
    lines, more = one_copy(lines)
    data.update(
        track=name_consensus(lines, data["caps"]), voice=voice, arbitration=audit, duplicates=dropped + more
    )
    return data


def name_consensus(rows, caps):
    """Only repair near-homophones before an explicit honorific with one clear local reading."""
    screen = [r for r in rows + caps if r["source"] == "screen" and r["n"] >= 4 and r["p"] >= 0.94]
    results = []
    for row in rows:
        if row["source"] == "screen":
            results.append(row)
            continue

        def fix(m):
            name = m[1]
            readings = {
                t
                for r in screen
                if overlap(r, row) > 0
                for t in re.findall(r"(?<![가-힣])[가-힣]{3}(?![가-힣])", r["t"])
                if t[:2] == name[:2] and (ord(t[2]) - 44032) // 28 == (ord(name[2]) - 44032) // 28
            }
            return next(iter(readings)) if len(readings) == 1 else name

        changed = re.sub(r"(?<![가-힣])([가-힣]{3})(?=\s*(?:씨|님|선생님))", fix, row["t"])
        results.append(dict(row, t=changed, asr_original=row["t"]) if changed != row["t"] else row)
    return results
