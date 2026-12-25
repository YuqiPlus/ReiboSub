"""Optional playback exports. Never feed padded text back to the translator."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from video_translate.hybrid23.layout import event, header, srtstamp, wrap
from video_translate.subtitle.srt import LANE_FILLER as FILLER
from video_translate.subtitle.srt import read_srt

from .chinese_layout import is_caption

DEFAULT_FONT_SIZE = 72
BASE_Y = 985
HALF_HEIGHT = 540
SHORT_MS = 500


def lifetimes(cues):
    """A continuing line can span many cue boundaries; preserve duplicate occurrences."""
    live = {}
    runs = []
    for i, c in enumerate(cues):
        a, b = round(c.start * 1000), round(c.end * 1000)
        counts = Counter()
        current = {}
        for line in c.text.splitlines():
            key = (line, counts[line])
            counts[line] += 1
            run = live.get(key)
            if not run or run["end"] != a:
                run = {"text": line, "start": a, "first": i, "occurrence": key[1]}
                runs.append(run)
            run.update(end=b, last=i)
            current[key] = run
        live = current
    return runs


def _capacity(font_size):
    return 1 + int((BASE_Y - HALF_HEIGHT - font_size / 2) // (font_size + 6))


@dataclass(eq=False)
class Line:
    start: int
    end: int
    text: str
    lane: int = 0


def _positions(sizes, capacity):
    # Wrapped parts of a logical line must remain contiguous. Pick bottom
    # slots on a compressed grid, then expand each block to its real height.
    extra = sum(sizes) - len(sizes)
    for slots in combinations(range(capacity - extra), len(sizes)):
        offset = extra
        lanes = []
        for slot, size in zip(reversed(slots), sizes):
            lanes.append(slot + offset)
            offset -= size - 1
        yield tuple(lanes)


def display_order(cues):
    """Keep continuing lines in place, even when adjacent source cues swap them."""
    previous = {}
    last_end = 0
    for cue in cues:
        if round(cue.start * 1000) - last_end > 1:
            previous = {}
        last_end = round(cue.end * 1000)
        counts = Counter()
        current = []
        for line in sorted(cue.text.splitlines(), key=lambda s: not is_caption(s)):
            if line.strip():
                current.append((line, counts[line]))
                counts[line] += 1
        present = set(current)
        carried = iter(key for key in previous if key in present)
        order = [next(carried) if key in previous else key for key in current]
        previous = dict.fromkeys(order)
        yield order


def plan(cues, *, wrap_at=None, capacity=None):
    """Find a compact sequence of layouts, not an unbounded stack of historical lines."""
    if capacity is None:
        capacity = _capacity(DEFAULT_FONT_SIZE)
    # A late lane change can look like a new subtitle even if the text never
    # disappeared. Budget movement against the whole line, not the cue slice.
    cues = list(cues)
    boundaries = {}
    for run in lifetimes(cues):
        for i in range(run["first"], run["last"] + 1):
            boundaries[i, run["text"], run["occurrence"]] = run["start"], run["end"]
    steps = []
    costs = {(): (0, 0)}
    previous, last_end = {}, 0
    for cue, order in zip(cues, display_order(cues)):
        start, end = round(cue.start * 1000), round(cue.end * 1000)
        if not last_end <= start < end:
            raise ValueError("需要顺序排列、不重叠的字幕")
        if start - last_end > 1:
            previous = {}
        if not order or FILLER in cue.text:
            raise ValueError("请使用非空且未添加占位符的原始 SRT")
        current = {}
        for key in order:
            line = key[0]
            # Column widths were already budgeted across the whole scene.
            columns = line.startswith("\u2060") and line.endswith("\u2060")
            current[key] = wrap(line, wrap_at) if wrap_at and not columns else [line]
        sizes = [len(current[key]) for key in order]
        height = sum(sizes)
        if height > capacity:
            raise ValueError(f"同屏需要 {height} 行，超过下半屏可用的 {capacity} 行")
        def near_edge(key, start=start):
            a, b = boundaries[len(steps), key[0], key[1]]
            return min(start - a, b - start) <= SHORT_MS
        carried_slots = [(previous[k], j, is_caption(k[0]), near_edge(k))
                         for j,k in enumerate(order) if k in previous]
        new_costs, parents = {}, {}
        for placement in _positions(sizes, capacity):
            # Prioritise a motionless overlay. For dialogue, trade a rare
            # reposition against keeping a long staircase of empty rows.
            blanks = placement[0] + 1 - height
            whitespace = (min(end-start, 2000) + 200) * blanks**2
            best = None
            for prev, (jumps, cost) in costs.items():
                penalty = cost + whitespace
                for left, right, caption, transient in carried_slots:
                    distance = abs(prev[left] - placement[right])
                    if distance:
                        jumps += int(caption)
                        penalty += 10000 + distance * 2000 + 100000 * transient
                rank = (jumps, penalty)
                if best is None or rank < best:
                    best, parents[placement] = rank, prev
            new_costs[placement] = best
        steps.append((start, end, [(key, current[key]) for key in order], parents))
        costs = new_costs
        previous = {key: i for i,key in enumerate(order)}
        last_end = end
    if not steps:
        raise ValueError("字幕为空")
    selected = min(costs, key=costs.get)
    path = []
    for _, _, _, parents in reversed(steps):
        path.append(selected)
        selected = parents[selected]

    frames, tracks, active = [], [], {}
    for (start, end, groups, _), placement in zip(steps, reversed(path)):
        live, continuing = [], {}
        for (key, parts), top in zip(groups, placement):
            for i, part in enumerate(parts):
                lane = top - i
                row = active.get((key, i))
                if row is None or row.lane != lane or start != row.end:
                    row = Line(start, end, part, lane)
                    tracks.append(row)
                row.end = end
                continuing[key, i] = row
                live.append(row)
        active = continuing
        frames.append((start, end, live))
    return frames, tracks


def stable_srt(cues):
    frames, _ = plan(cues)
    blocks = []
    for n, (start, end, live) in enumerate(frames, 1):
        slots = [FILLER] * (live[0].lane + 1)
        for row in live:
            slots[-1-row.lane] = row.text
        blocks.append(f"{n}\n{srtstamp(start)} --> {srtstamp(end)}\n" + "\n".join(slots))
    return "\n\n".join(blocks) + "\n"


def stable_ass(cues, font_size=DEFAULT_FONT_SIZE):
    if not 32 <= font_size <= 96:
        raise ValueError("字号应在 32–96 之间（1080p 画布）")
    _, tracks = plan(cues, wrap_at=round(1740 / font_size), capacity=_capacity(font_size))
    parts = [header(1920, 1080, fs=font_size).replace("Noto Sans CJK KR", "Noto Sans CJK SC")]
    for row in tracks:
        y = BASE_Y - (font_size + 6) * row.lane
        if y - font_size / 2 < HALF_HEIGHT:
            raise ValueError("字幕超出下半屏，请调小字号")
        line = event(row.start, row.end, 960, y, row.text)
        if not line:
            raise ValueError("字幕时长低于 ASS 精度")
        parts.append(line)
    return "".join(parts)


def verify_rendered(cues, path):
    """Check actual exported time ranges, text and occupied lanes before publishing."""
    data = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".ass":
        fs = DEFAULT_FONT_SIZE
        _, tracks = plan(cues, wrap_at=round(1740 / fs), capacity=_capacity(fs))
        expected = Counter(event(r.start, r.end, 960, BASE_Y - (fs + 6) * r.lane, r.text).rstrip("\n")
                           for r in tracks)
        actual = Counter(s for s in data.splitlines() if s.startswith("Dialogue:"))
        if actual != expected:
            raise ValueError("固定轨道 ASS 与复核后的时间、位置或文字不符")
        return
    frames, _ = plan(cues)
    blocks = data.rstrip("\n").split("\n\n")
    if len(blocks) != len(frames):
        raise ValueError("SRT 排版状态数不符")
    for block, (start, end, live) in zip(blocks, frames):
        _, stamp, *lines = block.splitlines()
        actual = {i: line for i, line in enumerate(reversed(lines)) if line != FILLER}
        if (stamp != f"{srtstamp(start)} --> {srtstamp(end)}"
                or actual != {r.lane: r.text for r in live}):
            raise ValueError("SRT 与复核后的时间、位置或文字不符")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("srt", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="New directory only")
    parser.add_argument("--font-size", type=int, default=DEFAULT_FONT_SIZE)
    args = parser.parse_args()
    cues = read_srt(args.srt)
    exports = {"srt": stable_srt(cues), "ass": stable_ass(cues, args.font_size)}
    args.out.mkdir(parents=True, exist_ok=False)
    for ext, content in exports.items():
        path = args.out / f"{args.srt.stem}.stable.{ext}"
        with path.open("x", encoding="utf-8-sig") as stream:
            stream.write(content)
        print(path)


if __name__ == "__main__":
    main()
