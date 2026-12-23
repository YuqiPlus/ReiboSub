"""Check apparent OCR dropouts against the pixels before closing a gap."""

from .evidence import nearby, norm, split


def _matches(frames, boxes, *, fading):
    import cv2
    import numpy as np

    first = next(frames, None)
    if first is None:
        return False
    refs = []
    for x, y, r, b in boxes:
        tile = first[y:b, x:r]
        if b-y < 12 or r-x < 24 or tile.size == 0 or tile.std() < 15:
            return False
        refs.append((x, y, r, b, tile))
    count = 0
    for frame in frames:
        count += 1
        for x, y, r, b, tile in refs:
            region = frame[max(y-16, 0):b+16, max(x-5, 0):r+5]
            _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(
                region, tile, cv2.TM_CCOEFF_NORMED))
            if score < (.60 if fading else .90):
                return False
            # Require support across the whole word, not just the background
            # or a surviving prefix. All thirds must move together.
            patch = region[v:v+b-y, u:u+r-x]
            for left, right in zip(np.array_split(tile, 3, 1), np.array_split(patch, 3, 1)):
                if left.std() < 8 or right.std() < 5 or cv2.matchTemplate(
                        left, right, cv2.TM_CCOEFF_NORMED)[0, 0] < (.60 if fading else .82):
                    return False
    return count >= 2


def timed_frames(video, lo, hi):
    import av
    import cv2

    with av.open(str(video)) as f:
        stream = f.streams.video[0]
        start = stream.start_time or 0
        f.seek(start + int(max(0, lo-100) / 1000 / stream.time_base), stream=stream)
        last = None
        for frame in f.decode(stream):
            if frame.pts is None:
                continue
            t = round((frame.pts-start) * stream.time_base * 1000)
            if t < lo:
                continue
            if t > hi:
                break
            if t - (lo if last is None else last) > 100:
                raise ValueError("Missing video evidence")
            last = t
            yield t, cv2.resize(frame.to_ndarray(format="gray"), (960, 540),
                                interpolation=cv2.INTER_AREA)
        if last is None or hi-last > 100:
            raise ValueError("Incomplete video evidence")


def _frames(video, lo, hi):
    return (image for _, image in timed_frames(video, lo, hi))


def _anchor(evidence, row, xy, *, last):
    # Never use an extrapolated box or the partial read itself as a template.
    a, b = row["a"], row["b"]
    samples = nearby(evidence, max(a, b-1200) if last else a, b if last else min(b, a+1200))
    for t, boxes in reversed(samples) if last else samples:
        hits = [box for box, word, p in boxes if p >= .8 and norm(word) == norm(row["t"])]
        if len(hits) != 1:
            continue
        x, y, r, bottom = hits[0]
        if (0 <= x < r <= 960 and 0 <= y < bottom <= 540 and r-x >= 36 and bottom-y >= 16
                and x <= xy[0] <= r and y <= xy[1] <= bottom):
            return t, tuple(map(int, hits[0]))
    return None


def _support(frame, tile, box, pieces):
    """Follow the word first, then allow small relative motion of each glyph."""
    import cv2

    x, y, r, b = box
    area = frame[max(0, y-26):b+26, max(0, x-26):r+26]
    _, whole, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(area, tile, cv2.TM_CCOEFF_NORMED))
    weakest = 1.
    for i in range(pieces):
        l, h = i*(r-x)//pieces, (i+1)*(r-x)//pieces
        glyph = tile[:, l:h]
        if glyph.std() < 10:
            return 0., 0.
        search = area[max(0, v-6):v+b-y+6, max(0, u+l-7):u+h+7]
        score = cv2.minMaxLoc(cv2.matchTemplate(search, glyph, cv2.TM_CCOEFF_NORMED))[1]
        weakest = min(weakest, score)
    return whole, weakest


def _measure(video, anchors, end, length):
    import cv2

    first = anchors[0]
    # Keep only the local search window, even for high frame rate video.
    x = max(0, min(box[0] for _, box in anchors)-26)
    y = max(0, min(box[1] for _, box in anchors)-26)
    r = max(box[2] for _, box in anchors)+26
    b = max(box[3] for _, box in anchors)+26
    try:
        frames = {t: im[y:b, x:r].copy() for t, im in
                  timed_frames(video, max(0, first[0]-50), end-1)}
        refs = []
        for t, (l, top, right, bottom) in anchors:
            at = min(frames, key=lambda k: abs(k-t))
            if abs(at-t) > 50:
                return []
            inset = (bottom-top)//10
            box = l-x, top-y+inset, right-x, bottom-y-inset
            tile = frames[at][box[1]:box[3], box[0]:box[2]]
            refs.append((tile, box))
        scores = []
        for t, frame in frames.items():
            if first[0] <= t < end:
                # Both the complete word and its weakest part must match the SAME reference.
                matches = (_support(frame, tile, box, min(8, length)) for tile, box in refs)
                scores.append((t, max(min(w/.70, g/.35) for w, g in matches)))
        return scores
    except (OSError, ValueError, cv2.error):
        return []


def _fragment_run(captions, n, spans, evidence):
    """Find full → fragment(s) → full, optionally followed by a short fragment."""
    left = captions[n]
    word = norm(left["t"])
    if len(word) < 3 or len(left["ids"]) != 1:
        return
    run = [left]
    right = None
    for row in captions[n+1:n+6]:
        if len(row["ids"]) != 1 or not 0 <= row["a"]-run[-1]["b"] <= 600:
            break
        part = norm(row["t"])
        if row["t"] == left["t"] and right is None and len(run) > 1:
            if row["a"]-left["b"] > 1500:
                return
            right = row
        elif (not 0 < len(part) < len(word) or not (word.startswith(part) or word.endswith(part))
              or row["b"]-row["a"] > (400 if right else 900)):
            break
        run.append(row)
        if right and row is not right:
            break
    if not right:
        return
    positions = [spans.get(row["ids"][0], {}).get("xy") for row in run]
    if not all(positions):
        return
    first = _anchor(evidence, left, positions[0], last=True)
    last = _anchor(evidence, right, positions[run.index(right)], last=False)
    if not first or not last:
        return
    x, y, r, b = first[1]
    if (any(abs(a-c) > 32 for a, c in zip(first[1], last[1]))
            or any(not (x-12 <= u <= r+12 and y-12 <= v <= b+12) for u, v in positions)):
        return
    return run, right, (first, last)


def repair_fragments(trace, evidence, video, reviewer=None):
    """Repair only the caption lane; simultaneous dialogue may change independently."""
    from .layout import flatten

    rows = list(trace["rows"])
    spans = {s["id"]: s for s in trace["spans"]}
    edits = list(trace.get("edits", []))
    captions = sorted((r for r in rows if r["role"] == "C"), key=lambda r: r["a"])
    for n, left in enumerate(captions):
        candidate = _fragment_run(captions, n, spans, evidence)
        if not candidate:
            continue
        run, right, anchors = candidate
        if any(c["b"] > left["a"] for c in captions[:n]):
            continue
        end = min(run[-1]["b"], right["a"]+2400)
        scores = _measure(video, anchors, end, len(norm(left["t"])))
        bridge = [(t, s) for t, s in scores if left["b"]-100 <= t < right["a"]+100]
        if not any(left["b"] <= t < right["a"] for t, _ in bridge):
            continue
        weakest, score = min(bridge, key=lambda item: item[1])
        if score < .8:
            continue  # A missing stroke region or a real gap vetoes any model guess.
        if score < 1:
            if reviewer is None:
                continue
            if getattr(reviewer, "adaptive", False):
                reviewer.allocate("fragment_continuity", 1)
            if reviewer.calls >= reviewer.limit:
                continue
            item = dict(times=[anchors[0][0], weakest, anchors[1][0]], box=anchors[0][1])
            vote = reviewer("fragment_continuity", "continuity", item, 0)
            if (not isinstance(vote, dict) or vote.get("choice") != "same"
                    or type(vote.get("confidence")) is not int or not 95 <= vote["confidence"] <= 100):
                continue
        # A true exit at the tail must not veto a proven repair in the middle.
        if run[-1] is not right:
            tail = [s for t, s in scores if t >= right["b"]-100]
            if end != run[-1]["b"] or not tail or min(tail) < 1:
                run.pop()
        ids = [row["ids"][0] for row in run]
        removed = set(ids[1:])
        merged = dict(left, b=run[-1]["b"])
        trial = [merged if r is left else r for r in rows if removed.isdisjoint(r["ids"])]
        if any(b-a < 100 for a, b, _ in flatten(trial)):
            continue
        rows = trial
        spans[ids[0]] = dict(spans[ids[0]], b=merged["b"])
        for i in removed:
            del spans[i]
        edits.append(dict(kind="caption_fragment", ids=ids, before=run, now=merged["t"],
                          a=merged["a"], b=merged["b"], anchors=anchors,
                          weakest=weakest, visual_review=score < 1))
    return dict(trace, rows=rows, spans=list(spans.values()), edits=edits)


def stabilize(trace, evidence, video):
    """Only extend a verified overlay into an otherwise empty interval."""
    spans = {s["id"]: dict(s) for s in trace["spans"]}
    rows, edits = [], list(trace["edits"])
    for row in sorted(trace["rows"], key=lambda r: (r["a"], r["order"])):
        left = next((p for p in reversed(rows) if p["role"] == "C"), None)
        rows.append(dict(row))
        if not left or row["role"] != "C" or len(row["ids"]) != 1:
            continue
        gap = row["a"] - left["b"]
        text, old = norm(row["t"]), norm(left["t"])
        repeat = 100 <= gap <= 900 and len(text) >= 4 and old == text
        parts = [norm(p) for p in split(left["t"])]
        fade = (0 <= gap <= 40 and row["b"]-row["a"] <= 400 and len(text) >= 2
                and left["b"]-left["a"] >= 1000 and any(
                    part.startswith(text) and part != text for part in parts))
        if (not (repeat or fade) or len(parts) != len(left["ids"]) or not all(parts)
                or len(set(parts)) != len(parts)):
            continue
        if any(other is not row and other["b"] > left["b"] and other["a"] < row["b"]
               for other in trace["rows"]):
            continue
        tail = spans[row["ids"][0]]
        if not tail.get("xy"):
            continue
        samples = nearby(evidence, max(left["a"], left["b"]-320), left["b"])
        if not samples:
            continue
        lo, boxes = samples[-1]
        refs = []
        for part in parts:
            hits = [box for box, word, p in boxes if norm(word) == part and p >= .8]
            if len(hits) != 1:
                break
            refs.extend(hits)
        if len(refs) != len(parts):
            continue
        x, y = tail["xy"]
        if not any(part.startswith(text) and l-10 <= x <= r+10 and t-10 <= y <= b+10
                   for part, (l, t, r, b) in zip(parts, refs)):
            continue
        hi = row["b"]-1 if fade else row["a"]+min(160, row["b"]-row["a"]-1)
        try:
            if not _matches(_frames(video, lo, hi), refs, fading=fade):
                continue
        except (ValueError, OSError):
            continue
        edits.append(dict(kind="fade_tail" if fade else "ocr_gap", a=left["b"],
                          b=row["b"], was=row["t"], now=left["t"], boxes=refs))
        rows.pop()
        left["b"] = row["b"]
        for i in left["ids"]:
            spans[i]["b"] = row["b"]
        del spans[tail["id"]]
    return dict(trace, rows=rows, spans=list(spans.values()), edits=edits)
