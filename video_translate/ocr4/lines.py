"""Per-line tracking. Match geometry and recurring spelling, not entire frames."""

import json
import re
from collections import Counter
from difflib import SequenceMatcher


def key(text):
    return re.sub("[^가-힣ㄱ-ㅎㅏ-ㅣ0-9a-z]", "", text.lower())


def match(a, b):
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def center(rect):
    x, y, r, b = rect
    return (x + r) / 2, (y + b) / 2, b - y


def fixed_regions(frames):
    # A stationary box alone is insufficient: dialogue often shares an anchor.
    cells = {}
    for ms, boxes in frames:
        for rect, text, confidence in boxes:
            x, y, h = center(rect)
            if confidence < 0.7 or not key(text):
                continue
            cell = (round(x / 32), round(y / 24), round((rect[2] - rect[0]) / 48))
            cells.setdefault(cell, []).append((ms, key(text)))
    masks = {}
    if not frames or frames[-1][0] < 30000:
        return masks
    for cell, records in cells.items():
        if len(records) < len(frames) * 0.14:
            continue
        for word, count in Counter(w for _, w in records).most_common(4):
            if count < len(frames) * 0.04:
                break
            times = {t for t, w in records if match(word, w) >= 0.65}
            if len(times) >= len(frames) * 0.14 and max(times) - min(times) > frames[-1][0] * 0.55:
                masks[cell] = word
                break
    return masks


def observations(boxes, masks):
    groups = []
    for rect, text, conf in sorted(boxes):
        x, y, height = center(rect)
        word = key(text)
        if not word or height < 12 or (height < 18 and not re.search("[가-힣]", text)):
            continue
        if any(
            abs(x - u * 32) < 38
            and abs(y - v * 24) < 25
            and abs(rect[2] - rect[0] - w * 48) < 54
            and match(word, logo) >= 0.49
            for (u, v, w), logo in masks.items()
        ):
            continue
        for row in reversed(groups):
            last = row[-1][0]
            _, cy, h = center(last)
            if (
                abs(y - cy) < 0.34 * min(h, height)
                and 0.54 < h / height < 1.85
                and -min(height, h) <= rect[0] - last[2] <= max(26, 0.95 * h)
            ):
                row.append((rect, text, conf))
                break
        else:
            groups.append([(rect, text, conf)])
    for group in groups:
        x, y, r, b = zip(*(z[0] for z in group))
        rect = min(x), min(y), max(r), max(b)
        yield rect, " ".join(t.strip() for _, t, _ in group), sum(z[2] for z in group) / len(group)


def tracks(path, duration, fps):
    with path.open(encoding="utf8") as f:
        frames = [json.loads(line) for line in f]
    masks = fixed_regions(frames)
    active, finished = [], []
    for ms, boxes in frames:
        for row in active[:]:
            if ms - row[-1][0] > 2200 / fps:
                finished.append(row)
                active.remove(row)
        for rect, text, conf in observations(boxes, masks):
            x, y, height = center(rect)
            word = key(text)
            best, rank = None, 0
            for row in active:
                t, last, s, _ = row[-1]
                cx, cy, h = center(last)
                if (
                    t == ms
                    or abs(y - cy) > 0.85 * max(h, height)
                    or abs(x - cx) > max(100, rect[2] - rect[0]) * 0.7
                ):
                    continue
                similarity = max(match(key(v[2]), word) for v in row[-3:])
                if similarity < 0.71 or (len(word) < 4 and similarity < 1 and conf > 0.95):
                    continue
                score = similarity - abs(y - cy) / 540 - (ms - t) / 4000
                if score > rank:
                    best, rank = row, score
            if best is None:
                best = []
                active.append(best)
            best.append((ms, rect, text, conf))
    results = []
    for row in finished + active:
        counts = Counter(key(z[2]) for z in row)
        choices = sorted(row, key=lambda z: z[3] + counts[key(z[2])] / len(row) * 0.32, reverse=True)
        _, rect, text, confidence = choices[0]
        if (len(row) == 1 and (confidence < 0.86 or len(key(text)) < 2)) or confidence < 0.59:
            continue
        x, y, height = center(rect)
        l = max(0, row[0][0] - round(500 / fps))
        h = min(duration, row[-1][0] + round(500 / fps))
        if h <= l:
            continue
        alternatives = list(dict.fromkeys(z[2] for z in choices if z[2] != text))[:2]
        results.append(
            dict(
                l=l,
                h=h,
                t=text,
                x=int(x),
                y=int(y),
                size=height,
                n=len(row),
                p=round(confidence, 2),
                alt=alternatives,
            )
        )
    return sorted(results, key=lambda z: (z["l"], z["y"], z["x"])), list(masks.values())
