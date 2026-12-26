"""Verify only brief same-region handovers, never trim on a timer alone."""


def frames(cap, lo, hi):
    import cv2

    if not cap.set(cv2.CAP_PROP_POS_MSEC, max(0, lo)):
        return {}
    result = {}
    previous = -1
    while cap.grab():
        # Floor before ASS centisecond quantization: rounding 9.99 ms up to
        # 10 ms would miss the first visible frame in libass.
        ms = int(cap.get(cv2.CAP_PROP_POS_MSEC))
        if ms > hi or ms <= previous:
            break
        previous = ms
        if ms >= lo:
            ok, img = cap.retrieve()
            if not ok:
                return {}
            result[ms] = cv2.cvtColor(
                cv2.resize(img, (960, 540), interpolation=cv2.INTER_AREA),
                cv2.COLOR_BGR2GRAY,
            )
    return result


def scores(sample, row):
    """Normalized oriented edge agreement with a stable frame inside the caption."""
    import cv2
    import numpy as np

    l, t, r, d = row["box"]

    def gradient(gray):
        roi = gray[t:d, l:r].astype(np.float32)
        edges = np.stack([cv2.Sobel(roi, -1, 1, 0), cv2.Sobel(roi, -1, 0, 1)])
        return np.clip(edges, -320, 320)

    anchor = min(sample, key=lambda ms: abs(ms - (row["start"] + row["end"]) / 2))
    ref = gradient(sample[anchor])
    return [
        float((ref * g).sum() / max(1, np.sqrt((ref * ref).sum() * (g * g).sum())))
        for g in map(gradient, sample.values())
    ]


def handover(times, old, new):
    """Accept only a clean, one-way switch. Keep cross-fades and ambiguous overlaps."""
    if len(times) < 6:
        return None
    last = max((i for i, v in enumerate(old) if v > 0.18), default=-1)
    first = next((i for i, v in enumerate(new) if v > 0.18), len(times))
    if last < 2 or first > len(times) - 3 or last >= first:
        return None
    if min(old[last - 2 : last + 1]) < 0.32 or min(new[first : first + 3]) < 0.32:
        return None
    return times[last + 1], times[first]


def transitions(rows):
    tracks = sorted((r for r in rows if r.get("box")), key=lambda r: r["start"])
    for i, a in enumerate(tracks):
        for b in tracks[i + 1 :]:
            if b["start"] >= a["end"]:
                break
            if (
                a["end"] - b["start"] > 350
                or b["start"] - a["start"] < 450
                or b["end"] - a["end"] < 450
            ):
                continue
            l, t, r, d = a["box"]
            x, y, u, v = b["box"]
            if min(u, r) > max(x, l) and min(v, d) > max(y, t):
                yield a, b


def verify(rows, video):
    """Use different prototypes on the two sides; never assume an edit by duration."""
    import cv2

    pairs = list(transitions(rows))
    if not pairs:
        return
    cap = cv2.VideoCapture(str(video))
    proposals = {}
    try:
        for a, b in pairs:
            sample = frames(cap, b["start"] - 600, a["end"] + 600)
            times = list(sample)
            if not times or times[0] > b["start"] - 300 or times[-1] < a["end"] + 300:
                continue
            new = scores(sample, b)
            for old in rows:
                if (
                    not old.get("box")
                    or abs(old["end"] - a["end"]) > 160
                    or old["start"] > times[0]
                ):
                    continue
                # A second line of the outgoing caption may end at the cut too.
                if old is not a:
                    l, t, r, d = old["box"]
                    x, y, u, v = b["box"]
                    if min(u, r) <= max(x, l) or min(v, d) <= max(y, t):
                        continue
                edges = handover(times, scores(sample, old), new)
                if not edges:
                    continue
                end, start = edges
                if abs(end - old["end"]) > 350 or abs(start - b["start"]) > 350:
                    continue
                for row, key, target in ((old, "end", end), (b, "start", start)):
                    proposals.setdefault((id(row), key), set()).add(target)
    finally:
        cap.release()
    for row in rows:
        for key in ("start", "end"):
            values = proposals.get((id(row), key), set())
            if len(values) != 1:
                continue
            target = next(iter(values))
            if target != row[key]:
                row.setdefault("edge_check", {})[key] = {
                    "previous": row[key],
                    "frame": target,
                }
                row[key] = target
