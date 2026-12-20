"""Resolve persistent overlay regions and unstable one-frame readings by geometry."""

import re

from video_translate.ocr4.lines import key, match


def same_box(x, y):
    return abs(x["x"] - y["x"]) < max(25, x["size"] * 0.55) and abs(x["y"] - y["y"]) < max(
        8, min(x["size"], y["size"]) * 0.32
    )


def static_overlay(row, long_rows):
    # Look for slow-changing blocks of small text, irrespective of corner.
    if row["size"] > 26:
        return False
    peers = [r for r in long_rows if same_box(row, r)]
    if not peers:
        return False
    if row["h"] - row["l"] >= 12000 and (
        len(peers) >= 3 or any(key(r["t"]) == key(row["t"]) and r is not row for r in peers)
    ):
        return True
    return any(match(key(r["t"]), key(row["t"])) >= 0.85 for r in peers if row is not r)


def stable(rows):
    result = []
    for row in sorted(rows, key=lambda r: r["l"]):
        if row["n"] == 1:
            better = next(
                (
                    r
                    for r in rows
                    if r["n"] >= 3
                    and abs(r["y"] - row["y"]) < 14
                    and -50 <= r["l"] - row["h"] < 90
                    and abs(row["x"] - r["x"]) < 240
                    and (key(row["t"]) in key(r["t"]) or match(key(row["t"]), key(r["t"])) >= 0.59)
                ),
                None,
            )
            if better:
                continue
        if row["n"] <= 3 and any(
            r["n"] >= 5
            and r["l"] <= row["l"]
            and row["h"] <= r["h"]
            and len(key(row["t"])) >= 3
            and key(row["t"]) in key(r["t"])
            for r in rows
        ):
            continue
        prev = next(
            (p for p in reversed(result) if -65 <= row["l"] - p["h"] <= 140 and same_box(row, p)), None
        )
        if prev is not None and min(prev["n"], row["n"]) <= 2:
            a, b = key(prev["t"]), key(row["t"])
            if (
                len(a) >= 2
                and a in b
                or len(b) >= 2
                and b in a
                or min(len(a), len(b)) >= 4
                and match(a, b) >= 0.69
            ):
                if row["n"] > prev["n"]:
                    prev.update(t=row["t"], line=row["line"])
                prev.update(h=row["h"], n=prev["n"] + row["n"])
                continue
        if prev and len(result) >= 2:
            before = next(
                (
                    p
                    for p in reversed(result)
                    if p is not prev and -65 <= prev["l"] - p["h"] <= 140 and same_box(p, prev)
                ),
                None,
            )
            if (
                before
                and key(before["t"]) == key(row["t"])
                and len(key(row["t"])) >= 3
                and match(key(prev["t"]), key(row["t"])) >= 0.65
                and prev["n"] < min(row["n"], before["n"])
            ):
                before.update(h=row["h"], n=before["n"] + prev["n"] + row["n"])
                result.remove(prev)
                continue
        result.append(row.copy())
    return result


def clean(data, screen, speech, voice):
    from video_translate.ocr4.witness import speaker

    long_rows = [r for r in screen if r["h"] - r["l"] >= 12000 and r["size"] <= 26]
    dialogue, notes = [], []
    for lane in ("track", "caps"):
        for row in data[lane]:
            if row["source"] == "screen":
                if static_overlay(screen[row["line"] - 1], long_rows):
                    data["ignored"].append(dict(row, reason="persistent_banner"))
                    continue
                spoken = speaker(speech["turns"], row["l"], row["h"])
                silent = not any(
                    v["l"] < row["h"] and v["h"] > row["l"] and v.get("review") != "M" for v in voice
                )
                if row["n"] <= 3 and row["p"] < 0.75 and re.fullmatch(r"[a-z]{2,5}", row["t"]):
                    data["ignored"].append(dict(row, reason="weak_latin"))
                    continue
                if (
                    lane == "caps"
                    or silent
                    and (
                        not spoken
                        or any(
                            v["review"] == "M" and v["l"] < row["h"] and v["h"] > row["l"] for v in voice
                        )
                    )
                ):
                    notes.append(row)
                    continue
            else:
                heard = [v for v in voice if v["l"] < row["h"] and v["h"] > row["l"]]
                if heard and all(v["review"] == "M" for v in heard):
                    data["ignored"].append(dict(row, reason="non_dialogue_audio"))
                    continue
            dialogue.append(row)
    data["caps"] = stable(notes)
    data["track"] = sorted(
        stable([r for r in dialogue if r["source"] == "screen"])
        + [r for r in dialogue if r["source"] != "screen"],
        key=lambda r: r["l"],
    )


def playback(data):
    """Suppress stale, already-spoken dialogue only in the compact projection."""
    from video_translate.ocr4.export import layout, snap

    raw = data["track"]
    shown = []
    for r in raw:
        row = dict(r)
        if r["source"] == "screen":
            for turn in data["voice"]:
                if turn["l"] < row["l"] + 1300 or turn["l"] >= row["h"] or turn["review"] != "A":
                    continue
                if not any(t["source"] != "screen" and abs(t["l"] - turn["l"]) <= 300 for t in raw):
                    continue
                spoken = any(
                    row["l"] - 600 <= v["h"] <= turn["l"] + 200
                    and v["l"] < turn["l"]
                    and v["l"] < row["h"]
                    and match(key(v["t"]), key(row["t"])) > 0.69
                    for v in data["voice"]
                )
                if spoken:
                    row["h"] = turn["l"]
                    break
        shown.append(row)
    synced = snap(shown + data["caps"])
    return layout(synced[: len(shown)], synced[len(shown) :], limit=3)
