"""Fit a transparent ASS translation to the original lettering, once per track."""

from __future__ import annotations

import math

DISPLAY_SCALE = 0.80


def fit_tracks(rows):
    """Grow from the verified layout. Never push a neighbour or a speech lane."""
    from video_translate.agent.stable_lanes import DEFAULT_FONT_SIZE
    from video_translate.agent.viewing_layout import _default_measure
    from video_translate.subtitle.positioned import _touches

    measure = _default_measure()
    targets = []
    for row in rows:
        if (
            not row.get("ink")
            or not row.get("box")
            or row.get("original_print_partner")
        ):
            continue
        left, top, right, bottom = row["box"]
        width, height = 2 * (right - left), 2 * (bottom - top)
        em = measure(row["display"]) / DEFAULT_FONT_SIZE
        if not em:
            continue
        # CJK ink plus outline occupies about 85% of the ASS em. Height is
        # the target; width only constrains a long translation, never stretches it.
        current = row["size"]
        ideal = max(current, min(246, round(height / 0.85), int((width - 10) / em)))
        neighbours = [
            p
            for p in rows
            if p is not row and p["start"] < row["end"] and p["end"] > row["start"]
        ]
        targets.append((row, neighbours, em, current, ideal))

    # Reserve the bold outline and descenders even for tightly packed rows
    # from older editions. Start with a compact fallback for these neighbours.
    steps = 24
    for step in range(-4, steps + 1):
        for row, neighbours, em, current, ideal in targets:
            x, y = row["x"], row["y"]
            fs = (
                max(32, round(current * (1 + step * 0.07)))
                if step < 0
                else round(current + (ideal - current) * step / steps)
            )
            border = min(17, max(4, round(fs * 0.09)))
            w = math.ceil(em * fs * 1.035 / 2) + border + 4
            up = math.ceil(0.335 * fs) + border + 2
            down = math.ceil(0.425 * fs) + border + 2
            if w > min(x, 1920 - x) or up > y or down > 1080 - y:
                continue
            ink = [x - w, y - up, x + w, y + down]
            if any(
                _touches(ink, other.get("ink", other["rect"])) for other in neighbours
            ):
                continue
            row.update(ink=ink, size=fs, outline_width=border)

    # Apply the viewing scale only after all neighbours have negotiated space.
    # Otherwise later tracks grow into the newly freed space.
    for row, *_ in targets:
        size = row["size"]
        border = row.get("outline_width", max(4, min(9, round(size * 0.09))))
        row["size"] = max(1, round(size * DISPLAY_SCALE))
        row["outline_width"] = max(1, round(border * DISPLAY_SCALE))
        scale = row["size"] / size
        row["ink"] = [
            round(center + (edge - center) * scale)
            for center, edge in zip((row["x"], row["y"]) * 2, row["ink"])
        ]


def swatches(crop):
    """Estimate lettering colours near dark strokes, not the colour of a banner."""
    import cv2
    import numpy as np

    h, w = crop.shape[:2]
    if h < 8 or w < 8:
        return []
    # Inspect only small neighbourhoods, independent of resolution.
    crop = cv2.resize(
        crop, (max(20, min(720, round(w * 72 / h))), 72), interpolation=cv2.INTER_AREA
    )
    hue, sat, value = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    dark = (gray < 80).astype(np.uint8)
    near = cv2.dilate(dark, np.ones((9, 9), np.uint8)) > 0
    contrast = (
        cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((7, 7), np.uint8)) > 64
    )
    bright = (value >= 155) & near & contrast
    # A solid, colourful background touching black text is not coloured ink.
    flat = (
        (sat > 77)
        & (value > 140)
        & (cv2.boxFilter((sat > 77).astype("float32"), -1, (19, 19)) > 0.79)
    )
    bright[:6] = False
    bright[-6:] = False
    chroma = bright & ~flat & (sat > 73)
    # Reject large solid fields, including coloured lower thirds.
    if ((sat > 75) & (value > 145)).mean() > 0.52:
        return []
    count = max(1, min(8, crop.shape[1] // 42))
    samples = []
    for indices in np.array_split(np.arange(crop.shape[1]), count):
        section = slice(indices[0], indices[-1] + 1)
        colors = chroma[:, section]
        total = bright[:, section].sum()
        if colors.sum() < max(25, total * 0.26):
            samples.append(None)
            continue
        hues = hue[:, section][colors].astype(int)
        peak = int(np.bincount(((hues + 5) % 180) // 10, minlength=18).argmax()) * 10
        close = np.abs((hues - peak + 90) % 180 - 90) <= 12
        if close.mean() < 0.65:
            samples.append(None)
            continue
        pixels = crop[:, section][colors][close]
        samples.append(tuple(map(int, np.median(pixels, axis=0))))
    return samples


def stable_colors(samples):
    """Require colour agreement over time and over a run of adjacent strokes."""
    from statistics import median

    n = max(map(len, samples), default=0)
    result = []
    for i in range(n):
        valid = [s[i] for s in samples if len(s) == n and s[i]]
        cluster = max(
            (
                [b for b in valid if max(abs(x - y) for x, y in zip(b, a)) < 55]
                for a in valid
            ),
            key=len,
            default=[],
        )
        if len(cluster) < 2:
            result.append(None)
        else:
            result.append(tuple(round(median(channel)) for channel in zip(*cluster)))
    # Tiny isolated regions tend to be background objects.
    if sum(bool(c) for c in result) < max(1, math.ceil(n * 0.25)):
        return []
    colors = []
    for i, c in enumerate(result):
        peers = [
            b
            for b in result[max(0, i - 1) : i + 2]
            if b and c and max(abs(x - y) for x, y in zip(b, c)) < 75
        ]
        if not c or len(peers) < min(2, n):
            colors.append("FFFFFF")
        else:
            # Raise luminance for contrast against the black border.
            colors.append(
                "".join(f"{round(255 * (0.29 + 0.71 * v / max(c))):02X}" for v in c)
            )
    return colors if any(c != "FFFFFF" for c in colors) else []


def sample_colors(rows, video):
    import cv2

    cap = cv2.VideoCapture(str(video))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not cap.isOpened() or not fps > 0:
            raise ValueError("无法读取原视频")
        todo = []
        for i, row in enumerate(rows):
            if not row["box"] or row.get("original_print_partner"):
                continue
            for fraction in (0.24, 0.5, 0.76):
                ms = row["start"] + (row["end"] - row["start"]) * fraction
                todo.append((round(ms * fps / 1000), i))
        seen = {}
        frame_no = -1
        for target, i in sorted(todo):
            while frame_no < target:
                if not cap.grab():
                    raise ValueError("取色时间超出原片")
                frame_no += 1
            ok, frame = cap.retrieve()
            if not ok:
                continue
            h, w = frame.shape[:2]
            l, t, r, b = rows[i]["box"]
            roi = frame[
                round(t * h / 540) : round(b * h / 540),
                round(l * w / 960) : round(r * w / 960),
            ]
            seen.setdefault(i, []).append(swatches(roi))
        for i, samples in seen.items():
            colors = stable_colors(samples)
            if colors:
                rows[i]["accent"] = colors
    finally:
        cap.release()


def paint(text, colors):
    """Map stable horizontal accent bands onto glyph runs, not individual frames."""
    if not colors:
        return text
    import re
    from statistics import median
    from unicodedata import east_asian_width

    # Merge similar samples to avoid rainbow edges on adjacent letters.
    groups = []
    bands = []
    for c in colors:
        if c == "FFFFFF":
            bands.append(None)
            continue
        rgb = tuple(bytes.fromhex(c))
        group = next(
            (g for g in groups if max(abs(a - b) for a, b in zip(rgb, g[0])) < 55), None
        )
        if group is None:
            group = []
            groups.append(group)
        group.append(rgb)
        bands.append(group)
    units = re.findall(r"[a-zA-Z0-9]+|.", text)
    widths = [
        sum(1 if east_asian_width(ch) in "WF" else 0.6 for ch in unit) for unit in units
    ]
    width = sum(widths)
    current = "FFFFFF"
    offset = 0
    result = []
    for unit, w in zip(units, widths):
        group = bands[int((offset + w / 2) * len(bands) / width)]
        offset += w
        color = (
            "FFFFFF"
            if group is None
            else "".join(f"{round(median(ch)):02X}" for ch in zip(*group))
        )
        if not unit.isspace() and color != current:
            result.append(r"{\1c&H" + color + "&}")
            current = color
        result.append(unit)
    return "".join(result)
