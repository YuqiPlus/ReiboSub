"""Fixed ASS lanes and chronological SRT from the same ordered row events."""

from itertools import groupby

from .timing import states


def width(s):
    return sum(1 if ord(c) > 127 else 0.65 for c in s)


def pack(spans):
    # Reading order is chronological across cohorts, then top-to-bottom,
    # left-to-right within the same visual row. Keep speech order when unlocated.
    rows = []
    fused = []
    last = {}
    for s in sorted(spans, key=lambda z: z["a"]):
        prev = last.get(s["t"])
        if prev and prev["b"] == s["a"]:
            prev["b"] = s["b"]
            prev["members"].append(s["id"])
        else:
            last[s["t"]] = dict(s, members=[s["id"]])
            fused.append(last[s["t"]])
    for a, cohort in groupby(fused, lambda z: z["a"]):
        ss = list(cohort)

        def baseline(s):
            return s["xy"][1] if s["xy"] else (540 if s["role"] == "D" else 500)

        pending = sorted(ss, key=lambda s: (baseline(s), s["idx"]))
        while pending:
            y = baseline(pending[0])
            same = [
                z
                for z in pending
                if baseline(z) <= y + 36 and bool(z["xy"]) == bool(pending[0]["xy"])
            ]
            pending = [z for z in pending if z not in same]
            for z in sorted(same, key=lambda s: s["xy"][0] if s["xy"] else s["idx"]):
                # Only glue simultaneous labels with exactly the same lifespan.
                if (
                    rows
                    and rows[-1]["a"] == a
                    and rows[-1]["b"] == z["b"]
                    and z["role"] == rows[-1]["role"] == "C"
                    and width(rows[-1]["t"] + " " + z["t"]) <= 24
                ):
                    rows[-1]["t"] += " " + z["t"]
                    rows[-1]["ids"].extend(z["members"])
                else:
                    rows.append(
                        {
                            "a": a,
                            "b": z["b"],
                            "role": z["role"],
                            "t": z["t"],
                            "ids": z["members"],
                            "order": len(rows),
                        }
                    )
    return rows


def flatten(rows):
    return [
        (a, b, "\n".join(z["t"] for z in sorted(live, key=lambda z: z["order"])))
        for a, b, live in states(rows)
    ]


def paired_srt(rows):
    return [(a, b, "\n".join(z["t"] for z in live)) for a, b, live in paired_states(rows)]


def paired_states(rows):
    """Snap only the flat SRT projection. Keep both independent tracks intact."""
    from collections import defaultdict

    edges = defaultdict(list)
    voice = set()
    for i, row in enumerate(rows):
        for field in ("a", "b"):
            t = row[field]
            edges[t].append((i, field))
            if row.get("source") == "asr310":
                voice.add(t)
    # A cut a few ms either side of an ASR boundary is one playback change.
    # Never collapse both ends of a cue or join through a genuine blank.
    clusters, active = [], 0
    for t in sorted(edges):
        if (not active or t-clusters[-1][0] >= 100
                or any(k == "b" and rows[i]["a"] >= clusters[-1][0] for i, k in edges[t])):
            clusters.append([])
        clusters[-1].append(t)
        active += sum(1 if field == "a" else -1 for _, field in edges[t])
    mapping = {}
    for index, group in enumerate(clusters):
        # Prefer the speech clock, but don't shift a cluster so late that the
        # next boundary leaves a new flash. Never move across a blank.
        point = next((t for t in group if t in voice), group[0])
        if index + 1 < len(clusters):
            point = min(point, max(group[0], clusters[index+1][0]-100))
        mapping.update(dict.fromkeys(group, point))
    projected = [dict(r, a=mapping[r["a"]], b=mapping[r["b"]]) for r in rows]
    return [(a, b, sorted(live, key=lambda r: r["order"])) for a, b, live in states(projected)]


def wrap(t, maxw):
    lines = []
    while width(t) > maxw:
        lim = max(i for i in range(1, len(t)) if width(t[:i]) <= maxw)
        target = min(maxw, width(t) / 2) if width(t) <= maxw * 2 else maxw
        splits = [
            i
            for i in range(1, lim + 1)
            if t[i] == " "
            and width(t[:i]) > maxw * 0.35
            and (width(t) > maxw * 2 or width(t[i + 1 :]) <= maxw)
        ]
        ix = min(splits, key=lambda i: abs(width(t[:i]) - target)) if splits else lim
        lines.append(t[:ix])
        t = t[ix:].lstrip()
    return lines + [t]


def lanes(rows, maxw):
    # All rows in an overlap chain get a fixed baseline, even if other lines enter/leave.
    stack = []
    active = []
    height = 0
    for row in rows:
        active = [q for q in active if q["b"] > row["a"]]
        if not active and stack:
            yield height, stack
            stack = []
            height = 0
        start = max([q["end"] for q in active] + [0])
        lines = wrap(row["t"], maxw)
        q = dict(row, start=start, end=start + len(lines), lines=lines)
        active.append(q)
        stack.append(q)
        height = max(height, q["end"])
    if stack:
        yield height, stack


def stamp(ms):
    c = (ms + 5) // 10
    return f"{c // 360000}:{c // 6000 % 60:02}:{c // 100 % 60:02}.{c % 100:02}"


def header(w, h, fs=46):
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Base,Noto Sans CJK KR,{fs},&H00FFFFFF,&HFFFFFF,&H00100D0A,&H0,0,0,0,0,100,100,0,0,1,2,0,5,0,0,0,1
Style: Note,Noto Sans CJK SC,26,&H00EEEDE6,&HFFFFFF,&H0,&H0,0,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""


def event(a, b, x, y, t, style="Base", tag=""):
    if stamp(a) == stamp(b):
        return ""
    safe = t.replace("{", "｛").replace("}", "｝").replace("\\", "＼")
    return f"Dialogue: 0,{stamp(a)},{stamp(b)},{style},,0,0,0,,{{\\pos({x},{int(y)}){tag}}}{safe}\n"


def paired_lanes(rows, maxw):
    """Reserve fixed, reusable dialogue slots below the caption slots."""
    stack = []
    until = -1
    for row in rows:
        if row["a"] >= until and stack:
            yield _stack(stack, maxw)
            stack = []
        stack.append(row)
        until = max(until, row["b"])
    if stack:
        yield _stack(stack, maxw)


def _stack(rows, maxw):
    slots, placed = [], []
    for role in ("C", "D"):
        first = len(slots)
        for row in rows:
            if row["role"] != role:
                continue
            lines = [part for line in row["t"].splitlines() for part in wrap(line, maxw)]
            start = first
            while any(t > row["a"] for t in slots[start:start+len(lines)]):
                start += 1
            slots[start:start+len(lines)] = [row["b"]] * len(lines)
            placed.append(dict(row, start=start, lines=lines))
    return len(slots), placed


def ass(rows, *, paired=False):
    txt = header(1920, 1080)
    for h, group in (paired_lanes if paired else lanes)(rows, 36):
        if h > 17:
            raise ValueError(
                "More than 17 stacked lines in ASS; check input for long overlays"
            )
        for q in group:
            for i, t in enumerate(q["lines"]):
                txt += event(
                    q["a"],
                    q["b"],
                    960,
                    995 - 55 * (h - q["start"] - i - 1),
                    t,
                    tag=r"\c&HD8F6A8&" if q["role"] == "C" else "",
                )
    return txt


def srtstamp(i):
    return f"{i // 3600000:02}:{i // 60000 % 60:02}:{i // 1000 % 60:02},{i % 1000:03}"
