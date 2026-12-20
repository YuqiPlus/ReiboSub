"""Map a proposed phrase back to acoustic word times, not generated seconds."""

from difflib import SequenceMatcher

from .lines import key


def evidence(text, words, l, h):
    wanted = key(text)
    if not wanted:
        return None
    chars = []
    # Qwen can produce zero-duration words. Keep them as text witnesses,
    # but never grant a zero-duration word a standalone subtitle.
    for a, b, s, p in words:
        if a > h or b < l or p < 0.14:
            continue
        w = key(s)
        for j, c in enumerate(w):
            chars.append((c, round(a + (b - a) * j / len(w)), round(a + (b - a) * (j + 1) / len(w)), p))
    stream = "".join(z[0] for z in chars)
    if not stream:
        return None
    k = stream.find(wanted)
    if k >= 0:
        first, last, ratio = k, k + len(wanted) - 1, 1.0
    else:
        hits = SequenceMatcher(None, wanted, stream, autojunk=False).get_matching_blocks()[:-1]
        if not hits:
            return None
        first, last = hits[0].b, hits[-1].b + hits[-1].size - 1
        ratio = 2 * sum(z.size for z in hits) / (len(wanted) + last - first + 1)
    return round(ratio, 3), chars[first][1], chars[last][2]


def support(text, speech, l, h):
    matches = [evidence(text, speech[k], l, h) for k in ("q", "wh")]
    return sorted([m for m in matches if m], reverse=True)


def speaker(turns, l, h):
    scores = {}
    for a, b, name in turns:
        if b > l and a < h:
            scores[name] = scores.get(name, 0) + min(b, h) - max(a, l)
    return max(scores, key=scores.get) if scores else None
