"""Place the original mask and the Chinese glyphs as a single stable unit."""

import math


def anchored(row):
    return bool(row.get("box")) and row.get("status", "located") in {
        "located",
        "moving",
        "recovered",
        "nearby",
        "collision",
        "original_print",
    }


def fit(row, occupied, text, size, measure):
    from video_translate.agent.stable_lanes import DEFAULT_FONT_SIZE
    from video_translate.subtitle.positioned import _touches

    left, top, right, bottom = [2 * v for v in row["box"]]
    cx, cy = (left + right) // 2, (top + bottom) // 2
    width = measure(text) / DEFAULT_FONT_SIZE
    # OCR boxes include glow and padding. Only foreground ink competes for space.
    # Reserve one position for the full lifetime, including staggered line reveals.
    for offset in range(0, size + 25, 4):
        for fs in range(size, max(36, round(size * 0.72)) - 1, -1):
            half_w = math.ceil(width * fs / 2) + 5
            half_h = math.ceil(0.38 * fs) + 4
            for dy in (-offset, offset) if offset else (0,):
                x = max(half_w, min(1920 - half_w, cx))
                y = max(half_h, min(1080 - half_h, cy + dy))
                ink = [x - half_w, y - half_h, x + half_w, y + half_h]
                if any(_touches(ink, other) for other in occupied):
                    continue
                # Grow the same plate symmetrically as a last resort, never move
                # just the label or expose the original characters underneath it.
                w = max(half_w, x - left, right - x)
                h = max(half_h, y - top, bottom - y)
                if w > min(x, 1920 - x) or h > min(y, 1080 - y):
                    continue
                w = min(w + 5, x, 1920 - x)
                h = min(h + 4, y, 1080 - y)
                plate = [x - w, y - h, x + w, y + h]
                row.update(
                    plate=plate,
                    rect=plate.copy(),
                    ink=ink,
                    x=x,
                    y=y,
                    size=fs,
                    display=text,
                    mask=True,
                )
                if row.get("status") in (None, "nearby", "collision"):
                    row["status"] = "located"
                return
    raise ValueError(f"无法同时保留原字遮罩和译文：{row.get('cues')}")


def lower_lane(row, text, concurrent, measure, *, optional=False, previous_x=960):
    """Reserve one bottom-centred position for the entire spoken turn."""
    from video_translate.agent.stable_lanes import DEFAULT_FONT_SIZE
    from video_translate.hybrid23.layout import wrap
    from video_translate.subtitle.positioned import _touches

    lines = [
        s
        for line in text.splitlines()
        for s in (
            [line] if measure(line) * 68 / DEFAULT_FONT_SIZE < 1800 else wrap(line, 28)
        )
    ]
    obstacles = [p.get("ink", p["rect"]) for p in concurrent]
    width = max(map(measure, lines)) / DEFAULT_FONT_SIZE
    # Move above the blocking line before looking sideways. In a packed
    # lower third, prefer the previous side to zig-zagging between turns.
    offsets = (80, 180, 320, 480, 640)
    sides = sorted((960 + sign * d for d in offsets for sign in (1, -1)),
                   key=lambda x: (abs(x - previous_x), abs(x - 960)))
    # Allow the full-height voice line to sit immediately above a stack of
    # bottom captions, but keep its centre in the lower 35% of the frame.
    for xs, floor in (((960,), 702), (sides, 702), ((960, *sides), 600)):
        for fs in (68, 64, 60):
            half = round(width * fs / 2) + 22
            h = round(fs * len(lines) * 0.5) + 4
            for x in xs:
                if x - half < 24 or x + half > 1896:
                    continue
                y = 1056 - h
                while y >= floor:
                    rect = [x - half, y - h, x + half, y + h]
                    blockers = [o for o in obstacles if _touches(rect, o)]
                    if not blockers:
                        row.update(rect=rect, x=x, y=y, size=fs, display="\n".join(lines), mask=False)
                        return True
                    y = min(o[1] for o in blockers) - h - 6
    if optional:
        return False
    raise ValueError(f"No free lower lane for {row['cues']}")


def validate(rows):
    from video_translate.subtitle.positioned import _touches

    placed = []
    for row in rows:
        if row.get("outline_only"):
            ink = row.get("ink", row["rect"])
            if row["mask"] or not (0 <= ink[0] < ink[2] <= 1920 and 0 <= ink[1] < ink[3] <= 1080):
                raise ValueError("透明字幕超出可视范围或意外启用遮罩")
            for other in placed:
                if (other["start"] < row["end"] and row["start"] < other["end"]
                        and _touches(ink, other.get("ink", other["rect"]))):
                    row["layout_warning"] = "crowded"
            placed.append(row)
            continue
        if not anchored(row):
            continue
        l, t, r, d = row["plate"]
        a, b, c, e = [v * 2 for v in row["box"]]
        if not (
            (
                row["mask"]
                or row.get("status") == "original_print"
                and row.get("original_print_partner")
            )
            and l + r == 2 * row["x"]
            and t + d == 2 * row["y"]
            and 0 <= l <= a < c <= r <= 1920
            and 0 <= t <= b < e <= d <= 1080
        ):
            raise ValueError("遮罩和译文未绑定或未覆盖原字")
        for other in placed:
            if (
                other["start"] < row["end"]
                and row["start"] < other["end"]
                and _touches(row["ink"], other["ink"])
            ):
                raise ValueError("同屏译文发生重叠")
        placed.append(row)
