"""Lossless viewing layout for Chinese playback copies, never the translation master."""

import re
import subprocess
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import groupby, product

from video_translate.hybrid23.layout import event, header, srtstamp

from .chinese_layout import is_caption
from .stable_lanes import BASE_Y, DEFAULT_FONT_SIZE, FILLER, display_order, lifetimes

# 1080p reference canvas; leave room for outline and differences in font shaping.
LIMIT = 1710
GAP = 90
PITCH = DEFAULT_FONT_SIZE + 6
MARK = "\u2060"


class LayoutOverflow(ValueError):
    """Do not truncate, shrink, or silently drop material on infeasible screens."""


def font_measure(path=None, index=0):
    from PIL import ImageFont

    if not path:
        info = subprocess.check_output(
            ["fc-match", "-f", "%{file}\\n%{index}", "Noto Sans CJK SC"], text=True,
            timeout=5,
        )
        path, idx = info.splitlines()
        index = int(idx)
    font = ImageFont.truetype(str(path), 1000, index=index)
    scale = DEFAULT_FONT_SIZE / sum(font.getmetrics())

    @lru_cache(maxsize=8192)
    def measure(text):
        return round(font.getlength(text) * scale, 2)

    return measure


def _default_measure():
    try:
        return font_measure()
    except (ImportError, OSError, subprocess.SubprocessError, ValueError):
        # Hosts without fontconfig or Pillow can still lay out CJK subtitles.
        def estimate(text):
            return DEFAULT_FONT_SIZE * sum(
                0 if c == MARK else 0.25 if c == "\u2005"
                else 1 if unicodedata.east_asian_width(c) in "WF" else 0.65
                for c in text
            )
        return estimate


@dataclass(frozen=True)
class Block:
    start: int
    end: int
    first: int
    last: int
    note: bool
    text: str
    parts: tuple
    width: float
    original: tuple


def _wrap(text, measure):
    if measure(text) <= LIMIT:
        return (text,)
    # Prefer punctuation and balanced phrases. Do not split roman words or numbers.
    options = []
    for i in range(1, len(text)):
        a, b = text[:i].rstrip(), text[i:].lstrip()
        if not a or not b or a[-1] in "《「【[（" or b[0] in "，。？！、》」】]）":
            continue
        if re.match(r"[a-zA-Z0-9]", text[i - 1]) and re.match(r"[a-zA-Z0-9]", text[i]):
            continue
        wa, wb = measure(a), measure(b)
        if max(wa, wb) <= LIMIT:
            bonus = 350 if a[-1] in "，。！？、；" else 150 if text[i].isspace() else 0
            options.append((abs(wa - wb) - bonus, (a, b)))
    if not options:
        raise LayoutOverflow("无法安全断行，需要人工分句")
    return min(options)[1]


def _blocks(cues, measure):
    runs = lifetimes(cues)
    blocks = []
    # Only inline co-timed adjacent notes. Never make a later note appear early.
    for run in runs:
        text = run["text"]
        original = (text,)
        a, b = run["start"], run["end"]
        if is_caption(text) and re.fullmatch(r"\[[^\[\]]+\]", text) and blocks:
            prev = blocks[-1]
            if (prev.start, prev.end) == (a, b) and re.fullmatch(
                r"\[[^\[\]]+\]", prev.text
            ):
                merged = prev.text[:-1] + " / " + text[1:]
                together = prev.original + (text,)
                if measure(merged) <= 1350 and all(
                    "\n" + "\n".join(together) + "\n" in "\n" + cue.text + "\n"
                    for cue in cues[run["first"] : run["last"] + 1]
                ):
                    blocks.pop()
                    text = merged
                    original = together
        parts = _wrap(text, measure)
        blocks.append(
            Block(
                a,
                b,
                run["first"],
                run["last"],
                is_caption(text),
                text,
                parts,
                max(map(measure, parts)),
                original,
            )
        )
    return blocks


def _islands(blocks):
    # Include a serial number for distinct speakers with the same text.
    group, until = [], -1
    for i, block in enumerate(blocks):
        if group and block.start >= until:
            yield group
            group = []
        group.append(i)
        until = max(until, block.end)
    if group:
        yield group


def _choices(live, blocks):
    if len(live) > 6:
        return
    crowded = sum(len(blocks[i].parts) for i in live) > 3
    for ys in product(range(3), repeat=len(live)):
        inversions = [
            (blocks[i], blocks[j])
            for k, i in enumerate(live)
            for m, j in enumerate(live[k + 1 :], k + 1)
            if ys[k] < ys[m]
        ]
        if any(a.note or a.start == b.start for a, b in inversions):
            continue
        seats = dict(zip(live, ys))
        pairs = []
        cost = 1500 * len(inversions)
        height = max(ys) + 1
        used = 0
        for y, same in groupby(sorted(live, key=seats.get), key=seats.get):
            ids = list(same)
            a = blocks[ids[0]]
            if len(ids) > 2 or y < len(a.parts) - 1:
                break
            if any(y > seats[k] > y - len(a.parts) for k in live):
                break
            if len(ids) == 2:
                b = blocks[ids[1]]
                if (
                    a.note != b.note
                    or len(a.parts) + len(b.parts) != 2
                    or MARK in a.text + b.text
                    or a.width + b.width + GAP > LIMIT
                ):
                    break
                if a.note:
                    pairs.append(tuple(ids))
                    cost += 26 + 25 * ((a.width + b.width) / LIMIT) ** 3
                elif crowded:
                    # Last resort: one *centred* inline string, never assign
                    # left/right anchors to speech based on geometry alone.
                    cost += 2000
                else:
                    break
            used += len(a.parts)
        else:
            # A single or double row is inexpensive. Empty slots also consume height.
            yield (cost + 65 * (height == 3) + 24 * (height - used), seats, pairs)


def _centres(pairs, blocks):
    # A shared line retains its left/right anchor even during partial overlap.
    groups = {}
    for i, j in pairs:
        if (
            i in groups
            and i not in groups[i][0]
            or j in groups
            and j not in groups[j][1]
        ):
            return None
        l1, r1 = groups.get(i, ({i}, set()))
        l2, r2 = groups.get(j, (set(), {j}))
        group = left, right = l1 | l2, r1 | r2
        for k in left | right:
            groups[k] = group
    centres = {}
    for k, (left, right) in groups.items():
        if k in centres:
            continue
        a = max(blocks[i].width for i in left)
        b = max(blocks[i].width for i in right)
        if a + b + GAP > LIMIT:
            return None
        for i in left:
            centres[i] = round(960 - (b + GAP) / 2)
        for i in right:
            centres[i] = round(960 + (a + GAP) / 2)
    return centres


def _solve(group, blocks, cues):
    steps = []
    for n in range(blocks[group[0]].first, max(blocks[i].last for i in group) + 1):
        live = [i for i in group if blocks[i].first <= n <= blocks[i].last]
        # A new label may appear to the left of a continuing label.
        lines = cues[n].text.splitlines()
        positions = {}
        for i in live:
            for j, original in enumerate(blocks[i].original):
                col = lines.index(original)
                lines[col] = None
                if not j:
                    positions[i] = col
        live.sort(key=lambda i: (not blocks[i].note, positions[i]))
        options = sorted(_choices(live, blocks), key=lambda it: it[0])
        if not options:
            raise LayoutOverflow(f"第 {cues[n].index} 条超过三行容量")
        steps.append((cues[n].end - cues[n].start, options))

    # Search the connected interval jointly, never re-centre a continuing item.
    # Equivalent states have identical live slots and outstanding column constraints.
    states = {(): (0, {}, set())}
    for n, (duration, options) in enumerate(steps):
        future = set(steps[n + 1][1][0][1]) if n + 1 < len(steps) else set()
        nxt = {}
        for cost, assigned, pairs in states.values():
            for price, seats, new in options:
                if any(assigned.get(i, y) != y for i, y in seats.items()):
                    continue
                links = pairs.union(new)
                if new and _centres(links, blocks) is None:
                    continue
                # Prefer starting down low in a tie.
                total = cost + price * (duration + 0.1) + sum(seats.values()) * 0.01
                key = (
                    tuple((i, y) for i, y in seats.items() if i in future),
                    frozenset(links),
                )
                if key not in nxt or total < nxt[key][0]:
                    nxt[key] = total, assigned | seats, links
        if not nxt:
            raise LayoutOverflow(
                f"第 {blocks[group[0]].first + 1} 条起无法保持三行固定位置"
            )
        states = dict(sorted(nxt.items(), key=lambda it: it[1][0])[:256])
    _, assigned, pairs = min(states.values(), key=lambda it: it[0])
    centres = _centres(pairs, blocks)
    return {i: (centres.get(i, 960), y) for i, y in assigned.items()}


@dataclass(frozen=True)
class Tile:
    start: int
    end: int
    text: str
    x: int
    lane: int
    note: bool


def plan(cues, measure=None):
    measure = measure or _default_measure()
    cues = list(cues)
    end = 0
    for cue in cues:
        a, b = round(cue.start * 1000), round(cue.end * 1000)
        if not end <= a < b or not cue.text.strip() or FILLER in cue.text:
            raise ValueError("需要未填充、按时间排列的非空字幕")
        end = b
    cues = [
        replace(cue, text="\n".join(line for line, _ in order))
        for cue, order in zip(cues, display_order(cues))
    ]
    blocks = _blocks(cues, measure)
    if Counter((b.start, b.end, text) for b in blocks for text in b.original) != Counter(
        (r["start"], r["end"], r["text"]) for r in lifetimes(cues)
    ):
        raise LayoutOverflow("字幕内容或起止时间已变化")
    for b in blocks:
        expected = b.original[0] if len(b.original) == 1 else "[" + " / ".join(
            text[1:-1] for text in b.original
        ) + "]"
        if b.text != expected or "".join(b.text.split()) != "".join("".join(b.parts).split()):
            raise LayoutOverflow("排版未保留完整文字")
    rows = [[] for _ in cues]
    tiles = []
    for group in _islands(blocks):
        positions = _solve(group, blocks, cues)
        for i in group:
            block = blocks[i]
            x, top = positions[i]
            for j, text in enumerate(block.parts):
                tile = Tile(block.start, block.end, text, x, top - j, block.note)
                tiles.append(tile)
                for k in range(block.first, block.last + 1):
                    rows[k].append(tile)
    for cue, view in zip(cues, rows):
        priority = {line: i for i, line in enumerate(cue.text.splitlines())}
        view.sort(key=lambda t: (-t.lane, t.x, priority.get(t.text, -1)))
        # Confirmed speaker columns arrive as one precomposed MARK line
        # from scene_layout. Plain lines convey no speaker information.
        view[:] = _inline(view, measure)
        last, right, role = None, 0, None
        for tile in view:
            left = tile.x - measure(tile.text) / 2
            if last == tile.lane and (left < right + GAP - 1 or role != tile.note):
                raise LayoutOverflow("分栏冲突")
            if role is False and tile.note:
                raise LayoutOverflow("配字不能落在对白下方")
            right = tile.x + measure(tile.text) / 2
            if not 0 <= tile.lane <= 2 or left < 90 or right > 1830:
                raise LayoutOverflow("超出安全区")
            last, role = tile.lane, tile.note
    return rows, tiles


def _inline(view, measure):
    packed = []
    for _, same in groupby(view, key=lambda t: t.lane):
        pair = list(same)
        if len(pair) == 2 and not any(t.note for t in pair):
            a, b = pair
            text = a.text + "　" + b.text
            if measure(text) > LIMIT or MARK in text:
                raise LayoutOverflow("无法安全居中显示对白")
            packed.append(replace(a, start=max(a.start, b.start), end=min(a.end, b.end), text=text))
        else:
            packed.extend(pair)
    return packed


def _events(cues, rows):
    # Inline overflow can begin/end partway through a longer row. Derive
    # ASS from the same visible states as SRT, coalescing unchanged runs.
    events, active = [], {}
    for cue, view in zip(cues, rows):
        start, end = round(cue.start * 1000), round(cue.end * 1000)
        current = {}
        for t in view:
            key = (t.text, t.x, t.lane, t.note)
            idx = active.get(key)
            if idx is None or events[idx].end != start:
                idx = len(events)
                events.append(replace(t, start=start, end=end))
            else:
                events[idx] = replace(events[idx], end=end)
            current[key] = idx
        active = current
    return events


def _line(tiles, measure):
    if len(tiles) == 1 and tiles[0].x == 960:
        return tiles[0].text

    # Centre the same virtual columns in SRT, including a temporarily empty side.
    def pad(n):
        quarters = max(0, round(n / measure("　") * 4))
        return "　" * (quarters // 4) + " " * (quarters % 4)

    positions = [
        (t.x - measure(t.text) / 2, t.x + measure(t.text) / 2, t.text) for t in tiles
    ]
    half = max(960 - positions[0][0], positions[-1][1] - 960)
    prev = 960 - half
    pieces = [MARK]
    for left, right, text in positions:
        pieces.extend([pad(left - prev), text])
        prev = right
    return "".join(pieces) + pad(960 + half - prev) + MARK


def render(cues, measure=None):
    cues = list(cues)
    if not cues:
        raise ValueError("字幕为空")
    measure = measure or _default_measure()
    rows, _ = plan(cues, measure)
    ass = [
        header(1920, 1080, fs=DEFAULT_FONT_SIZE).replace(
            "Noto Sans CJK KR", "Noto Sans CJK SC"
        )
    ]
    for tile in _events(cues, rows):
        line = event(
            tile.start, tile.end, tile.x, BASE_Y - PITCH * tile.lane, tile.text
        )
        if not line:
            raise LayoutOverflow("字幕短于 ASS 时间精度")
        ass.append(line)
    srt = []
    for n, (cue, view) in enumerate(zip(cues, rows), 1):
        slots = [FILLER] * (view[0].lane + 1)
        for y, same in groupby(view, key=lambda t: t.lane):
            slots[-1 - y] = _line(list(same), measure)
        a, b = round(cue.start * 1000), round(cue.end * 1000)
        srt.append(f"{n}\n{srtstamp(a)} --> {srtstamp(b)}\n" + "\n".join(slots))
    return "\n\n".join(srt) + "\n", "".join(ass)
