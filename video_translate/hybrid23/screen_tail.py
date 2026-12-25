"""Recover split Korean overlay lines before role assignment or translation."""
import re
from collections import defaultdict

from .content_review import line_at
from .evidence import nearby, norm


def _continuation(left, right, evidence):
    prefix, tail = norm(left["t"]), norm(right["t"])
    if len(prefix) < 3 or len(tail) < 2:
        return None
    samples = nearby(evidence, left["a"], left["b"])
    votes = defaultdict(list)
    for t, boxes in samples:
        hit = line_at(boxes, left["xy"])
        if not hit or hit[2] < .80:
            continue
        (x, y, r, b), text, _ = hit
        rx, ry = right["xy"]
        if not (x < rx < r and y < ry < b):
            continue
        raw = norm(text)
        # Preserve the selected spelling on the left, even if one glyph wobbles.
        if len(raw) < len(prefix) or raw[len(prefix)-1] != prefix[-1]:
            continue
        if sum(a != b for a, b in zip(prefix, raw)) > (len(prefix) >= 6):
            continue
        end = raw[len(prefix):]
        if not end.startswith(tail):
            continue
        extra = end[len(tail):]
        if extra and not re.fullmatch("[가-힣]{1,2}", extra):
            continue
        votes[extra].append(t)

    for extra, times in votes.items():
        early = [t for t in times if t < right["b"]]
        late = [t for t in times if t >= right["b"]]
        if (len(early) < 2 or len(late) < 3 or len(times) < .8 * len(samples)
                or times[0] - left["a"] > 350 or left["b"] - times[-1] > 350
                or max(b-a for a, b in zip(times, times[1:])) > 550):
            continue
        # A trailing short word must also have its own colocated screen track.
        if extra and not any(
            z.get("source") == "screen" and norm(z["t"]) == extra
            and z.get("x") is not None and z.get("y") is not None
            and 0 < z["x"] - right["xy"][0] <= 150
            and abs(z["y"] - right["xy"][1]) <= 14
            and z["l"] <= early[0] and z["h"] >= late[-1]
            for z in evidence.tracks.get("ignored", [])
        ):
            continue
        return extra, len(early), len(late)
    return None


def restore_tails(spans, evidence):
    """Join aligned screen fragments only with evidence beyond the shorter end."""
    tracks = {(z["t"], z["x"], z["y"], z["l"], z["h"])
              for z in evidence.tracks.get("track", [])
              if z.get("source") == "screen" and z.get("x") is not None}
    starts = defaultdict(list)
    for s in spans:
        if (s.get("xy") and not s.get("source") and
                (s["t"], *s["xy"], s["a0"], s["b0"]) in tracks):
            starts[s["a"]].append(s)
    replacements, removed, edits = {}, set(), []
    for group in starts.values():
        for left in group:
            stem = left["t"].strip("[]")
            if not re.search(r"(?:^|\s)(?:한|두|세|네|몇|여러|여섯|다섯|\d+)$", stem):
                continue
            row = [s for s in group if abs(s["xy"][1] - left["xy"][1]) <= 14]
            if len(row) != 2:
                continue
            right = next(s for s in row if s is not left)
            tail = right["t"].strip("[]")
            if (left["role"] != right["role"] or left["xy"][0] >= right["xy"][0]
                    or left["b"] - right["b"] < 500
                    or not re.match(r"(?:분|명|사람|번|개|마리|가지|장|팀|시간|곡|번째)", tail)):
                continue
            proof = _continuation(left, right, evidence)
            if not proof:
                continue
            extra, before, after = proof
            text = " ".join(filter(None, [stem, tail, extra]))
            if left["role"] == "C":
                text = f"[{text}]"
            replacements[left["id"]] = dict(left, t=text)
            removed.add(right["id"])
            edits.append(dict(kind="screen_tail", ids=[left["id"], right["id"]],
                              original=[left, right], text=text, before=before, after=after))
    return [replacements.get(s["id"], s) for s in spans if s["id"] not in removed], edits


def restore_dropouts(spans, evidence):
    """A complete line A becomes left + partial right, then left + right.

    Only bridge if the same ordered glyphs are present on BOTH sides of
    one defective sample. Neither voice tracks nor independent labels qualify.
    """
    if not evidence.samples:
        return spans, []
    screen = {(z["t"], z.get("x"), z.get("y")) for z in evidence.tracks.get("track", [])
              if z.get("source") == "screen"}
    located = [s for s in spans if s.get("xy") and not s.get("source") and
               (s["t"], *s["xy"]) in screen and s["role"] == "D"]
    changed, removed, edits = {}, set(), []
    for whole in located:
        cut = whole["b"]
        if len(norm(whole["t"])) < 6 or cut-whole["a"] < 700:
            continue
        parts = [s for s in located if cut <= s["a"] < s["b"] <= cut+800
                 and abs(s["xy"][1]-whole["xy"][1]) <= 12]
        if len(parts) != 3:
            continue
        left, partial, right = sorted(parts, key=lambda s: (s["a"], s["xy"][0]))
        if (left["a"] != cut or partial["a"] != cut or partial["b"] != right["a"]
                or left["b"] != right["b"] or left["xy"][0] >= right["xy"][0]
                or norm(left["t"] + right["t"]) != norm(whole["t"])
                or not norm(partial["t"]) or norm(partial["t"]) not in norm(right["t"])):
            continue
        def visible(boxes):
            line = sorted((box[0], t) for box, t, p in boxes
                          if abs((box[1]+box[3])/2-whole["xy"][1]) <= 12 and p >= .75)
            return norm("".join(t for x, t in line)) == norm(whole["t"])
        before = nearby(evidence, cut-400, cut)
        after = nearby(evidence, cut, left["b"])
        if (not before or not visible(before[-1][1]) or len(after) < 2
                or not visible(after[-1][1]) or sum(not visible(bs) for _, bs in after) > 1):
            continue
        changed[whole["id"]] = dict(whole, b=left["b"])
        removed.update(s["id"] for s in parts)
        edits.append(dict(kind="screen_dropout", id=whole["id"], before=cut,
                          after=left["b"], original=parts))
    return [changed.get(s["id"], s) for s in spans if s["id"] not in removed], edits
