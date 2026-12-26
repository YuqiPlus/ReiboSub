"""Independent spatial and temporal evidence. Boxes in 960 x 540, times in ms."""

from collections import Counter
from statistics import median

from video_translate.hybrid23.evidence import sim
from video_translate.ocr4.lines import key
from video_translate.subtitle.positioned import _region


def box_mean(boxes):
    return [round(median(v)) for v in zip(*boxes)]


def center(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def close(a, b):
    x, y = center(a)
    u, v = center(b)
    return abs(y - v) < max(17, 0.57 * min(a[3] - a[1], b[3] - b[1])) and abs(
        x - u
    ) < max(32, 0.22 * max(a[2] - a[0], b[2] - b[0]))


def alike(a, b):
    return key(a) == key(b) or (
        min(len(key(a)), len(key(b))) >= 3 and sim(a, b) >= 0.78
    )


def group(frames):
    fixed = {}
    for t, items in frames:
        for word, l, u, r, b, _ in items:
            cell = (key(word), round((l + r) / 110), round((u + b) / 90))
            fixed.setdefault(cell, []).append(t)
    persistent = {
        c
        for c, ts in fixed.items()
        if len(ts) >= max(4, len(frames) * 0.08)
        and ts[-1] - ts[0] > max(18000, frames[-1][0] * 0.5)
    }
    runs = []
    for idx, (t, items) in enumerate(frames):
        for word, l, u, r, b, role in items:
            if (
                not word.strip()
                or (key(word), round((l + r) / 110), round((u + b) / 90)) in persistent
            ):
                continue
            box = [round(l * 0.96), round(u * 0.54), round(r * 0.96), round(b * 0.54)]
            if box[2] - box[0] < 4 or box[3] - box[1] < 4:
                continue
            for row in reversed(runs):
                if t - row[-1][0] > 2400 or idx - row[-1][1] > 2:
                    continue
                if close(box, row[-1][2]) and alike(word, row[-1][3]):
                    if t != row[-1][0]:
                        row.append((t, idx, box, word, role))
                    break
            else:
                runs.append([(t, idx, box, word, role)])
    return runs, persistent


def inventory(data, ev):
    frames = data["frames"]
    runs, _logos = group(frames)
    rows = []
    used = set()
    lines = data["tracks"]
    for run in runs:
        first, i = run[0][:2]
        last, j = run[-1][:2]
        box = box_mean([x[2] for x in run])
        word = Counter(x[3] for x in run).most_common(1)[0][0]
        # Anchor confirmed lettering to OCR, including characters rejected as noise.
        x, y = center(box)
        links = []
        for k, p in enumerate(lines):
            if k in used or p["h"] <= first or p["l"] > last:
                continue
            if abs(p["y"] - y) > max(15, (box[3] - box[1]) * 0.58) or abs(
                p["x"] - x
            ) > max(40, (box[2] - box[0]) * 0.26):
                continue
            if sim(word, p["t"]) >= 0.55 or (
                len(key(word)) <= 2 and len(key(p["t"])) <= 2
            ):
                links.append(k)
        a = round((first + frames[i - 1][0]) / 2) if i else max(0, first - 125)
        b = (
            round((last + frames[j + 1][0]) / 2)
            if j + 1 < len(frames)
            else min(ev.times[-1] + 125, last + 125)
        )
        if links:
            a = min(min(lines[k]["l"] for k in links), first - 125)
            b = max(max(lines[k]["h"] for k in links), last + 125)
            used.update(links)
        variants = [lines[k]["t"] for k in links]
        # OCR boxes are more precise than vision coordinates for thin small print.
        for s in dict.fromkeys([word] + variants):
            found, status = _region(ev, s, max(0, a), b, (x, y))
            if (
                found
                and status in ("located", "moving")
                and close(found, box)
                and 0.70 < (found[2] - found[0]) / (box[2] - box[0]) < 1.42
            ):
                box = found
                break
        rows.append(
            {
                "start": max(0, a),
                "end": b,
                "ko": word,
                "box": box,
                "role": Counter(z[-1] for z in run).most_common(1)[0][0],
                "origin": "both" if links else "vision",
                "ocr": variants,
                "seen": [z[0] for z in run],
            }
        )
    for k, p in enumerate(lines):
        if k in used:
            continue
        a, b = p["l"], p["h"]
        box, status = _region(ev, p["t"], a, b, (p["x"], p["y"]))
        if not box:
            continue
        if any(
            q["start"] < b
            and q["end"] > a
            and close(q["box"], box)
            and (alike(q["ko"], p["t"]) or len(key(p["t"])) <= 2)
            for q in rows
        ):
            continue
        rows.append(
            {
                "start": a,
                "end": b,
                "ko": p["t"],
                "box": box,
                "origin": "ocr",
                "role": "note",
                "ocr": [p["t"]],
                "seen": [],
            }
        )
    return sorted(rows, key=lambda r: (r["start"], r["box"][1], r["box"][0]))
