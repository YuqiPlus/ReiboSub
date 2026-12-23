"""Screen-first V133 port. Screen words stay on their original visual interval."""

import re
from collections import Counter
from difflib import SequenceMatcher

from .lines import key, match
from .review import SPAN
from .witness import speaker, support


def plain(t):
    t = t.strip().replace("【", "[").replace("】", "]")
    if t.startswith("[") and t.endswith("]"):
        t = t[1:-1]
    return t.replace("[", "").replace("]", "").strip()


def decide(row, vote, speech, memory):
    t = row["t"]
    l, h = row["l"], row["h"]
    role, proposal = vote or ("", "")
    proposal = plain(proposal)
    proof = support(t, speech, l - 420, h + 420)
    best = proof[0][0] if proof else 0
    # A word repair needs a close visual reading, not just topical similarity.
    if proposal and key(proposal) != key(t):
        near = max(match(key(proposal), key(s)) for s in [t, *row["alt"]])
        evidence = support(proposal, speech, l - 500, h + 500)
        if near >= 0.65 and (
            near >= 0.87
            or any(x[0] >= 0.85 for x in evidence)
            or (memory[key(proposal)] >= 2 and near >= 0.72)
        ):
            t = proposal
            best = max(best, evidence[0][0] if evidence else 0)
    elif proposal:
        t = proposal
    if not key(t):
        return "N", t
    strong = best >= 0.8 and len(key(t)) >= 3 or best == 1 and len(key(t)) == 2
    if strong and row["n"] >= 2 and (row["y"] >= 350 or role != "N"):
        role = "D"
    if not role:
        if row["n"] == 1 and best < 0.7:
            role = "N"
        else:
            role = "D" if best >= 0.67 or row["y"] >= 412 and row["size"] < 42 else "C"
    return role, plain(t)


def collapse(lines):
    # Do not merge by simple substring: one line may remain as a second appears.
    out = []
    for d in lines:
        for prev in reversed(out):
            if prev["h"] < d["l"] - 80:
                continue
            if abs(d["y"] - prev["y"]) > 24 or abs(d["x"] - prev["x"]) > 95:
                continue
            a, b = key(prev["t"]), key(d["t"])
            if a == b or (match(a, b) >= 0.78 and min(d["n"], prev["n"]) <= 2):
                if d["n"] > prev["n"]:
                    prev["t"] = d["t"]
                prev.update(h=max(prev["h"], d["h"]), n=prev["n"] + d["n"])
                break
            if 0 < prev["h"] - d["l"] <= 50 and d["l"] > prev["l"]:
                prev["h"] = d["l"]
        else:
            out.append(d.copy())
    return out


def redundant(text, neighbors):
    w = key(text)
    context = "".join(key(t) for t in neighbors)
    if w in context:
        return True
    hits = SequenceMatcher(None, w, context, autojunk=False).get_matching_blocks()
    return sum(b.size for b in hits) >= 0.73 * len(w)


def addition(text, start, end, speech, existing):
    w = key(text)
    if not w or re.search(r"(.{3,})\1{3,}", w):
        return None, "empty_or_loop"
    proofs = support(text, speech, start - 550, end + 2400)
    short = len(w) <= 4
    floor = 1 if short else 0.74
    if not proofs or proofs[0][0] < floor:
        return None, "no_word_support"
    # Multiple reads of a single separated stem are not independent witnesses.
    if short and (
        len(proofs) < 2 or proofs[1][0] < 1 or abs(sum(proofs[0][1:]) - sum(proofs[1][1:])) > 1450
    ):
        return None, "no_short_consensus"
    _, l, h = proofs[0]
    if h <= l or h - l > min(8000, 650 * len(w) + 650) or l >= end + 220:
        return None, "invalid_span"
    who = speaker(speech["turns"], l, h)
    if not who:
        return None, "no_speaker"
    nearby = [d["t"] for d in existing if d["l"] < h + 220 and d["h"] > l - 220]
    if redundant(text, nearby):
        return None, "already_present"
    if h - l < 280:
        h = min(speech["duration"], l + 280)
    return dict(t=text, l=l, h=h, source="audio", speaker=who, proof=proofs), "accepted"


def word_gaps(speech, dialogue):
    # Use a second, independent engine for missing word runs. Do not extend
    # an OCR cue to absorb a word just outside its boundary.
    run = []
    for a, b, t, p in speech["wh"]:
        available = (
            p >= 0.52 and key(t) and not any(d["l"] - 80 <= (a + b) / 2 <= d["h"] + 80 for d in dialogue)
        )
        if run and (not available or a - run[-1][1] > 410 or b - run[0][0] > 4100):
            yield run
            run = []
        if available:
            run.append((a, b, t))
    if run:
        yield run


def background(row, lines):
    # Detect a page or board of small print, not just a fixed corner logo.
    if (
        row["size"] <= 32
        and sum(z["size"] <= 32 and z["l"] < row["h"] and row["l"] < z["h"] for z in lines) >= 8
    ):
        return "dense"
    peers = [
        z
        for z in lines
        if abs(z["x"] - row["x"]) <= 26 and abs(z["y"] - row["y"]) <= 16 and key(z["t"]) == key(row["t"])
    ]
    if len(peers) >= 6 and peers[-1]["l"] - peers[0]["l"] > 30000:
        return "stationary"
    return None


def fuse(rows, speech, decisions, *, screen_only=False):
    votes = {int(k): v for group, _ in decisions for k, v in group.items()}
    memory = Counter(key(r["t"]) for r in rows if r["p"] >= 0.93 and r["n"] >= 3)
    lanes = {"C": [], "D": [], "N": []}
    for i, row in enumerate(rows, 1):
        role, text = decide(row, votes.get(i), speech, memory)
        lanes[role].append(dict(row, t=text, source="screen", line=i))
    dialogue, captions = collapse(lanes["D"]), []
    for r in collapse(lanes["C"]):
        reason = background(r, lanes["C"])
        if reason:
            lanes["N"].append(dict(r, reason=reason))
        else:
            captions.append(r)
    audit = []
    if screen_only:
        return dict(track=dialogue, caps=captions, ignored=lanes["N"], review=audit, reviewed=len(votes))

    def suggest(t, a, b, source):
        new, status = addition(t, a, b, speech, dialogue)
        audit.append(dict(t=t, start=a, source=source, status=status))
        if new:
            dialogue.append(new)

    for i, (_, additions) in enumerate(decisions):
        for t in additions:
            suggest(t, i * SPAN, (i + 1) * SPAN, "review")
    for gap in list(word_gaps(speech, dialogue)):
        a, b = gap[0][0], gap[-1][1]
        t = "".join(z[2] for z in gap).strip()
        if len(key(t)) < 2 or b - a < 200:
            continue
        proof = support(t, speech, a - 420, b + 420)
        if len(proof) == 2 and proof[1][0] >= 0.85:
            suggest(t, a, b, "consensus")
    dialogue.sort(key=lambda d: (d["l"], d["h"]))
    return dict(track=dialogue, caps=captions, ignored=lanes["N"], review=audit, reviewed=len(votes))
