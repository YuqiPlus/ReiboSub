"""Assemble simultaneous visual tracks before admitting independent speech."""

import itertools
import re
from collections import defaultdict
from difflib import SequenceMatcher
from statistics import median

from video_translate.hybrid23.evidence import nearby
from video_translate.hybrid23.vision import VisualReview
from video_translate.ocr4.lines import fixed_regions, key

from .inventory import center, close
from .proof import logo
from .review import accepted


def overlap(a, b):
    return min(a["end"], b["end"]) - max(a["start"], b["start"])


def same_lane(a, b):
    _x, y = center(a)
    _u, v = center(b)
    return abs(y - v) < 18 and min(a[2], b[2]) > max(a[0], b[0])


def blocks(rows):
    """Find dense horizontal scrolls, with text leaving or entering the frame."""
    for r in rows:
        box = r.get("box")
        if not box or box[2] - box[0] < 420:
            continue
        items = [
            p
            for p in rows
            if p.get("box")
            and abs(center(p["box"])[1] - center(box)[1]) < 16
            and p["start"] < r["end"] + 1600
            and p["end"] > r["start"] - 800
        ]
        if (
            len(items) >= 6
            and sum(p["box"][0] < 15 or p["box"][2] > 945 for p in items) >= 3
        ):
            yield items


def scrolls(rows, root, video):
    result = []
    ids = set()
    for group in blocks(rows):
        if any(p["id"] in ids for p in group):
            continue
        a, b = min(p["start"] for p in group), max(p["end"] for p in group)
        spoken = [
            p
            for p in rows
            if p["origin"] == "audio" and p["start"] < b and p["end"] > a
        ]
        payload = {
            "fragments": [[p["start"], p["box"], p["ko"]] for p in group],
            "speech": [p["ko"] for p in spoken],
        }
        vote = VisualReview(video, 3, checkpoint=root / "visual").semantic(
            '韩综横向滚动字幕。检查多帧残片是否组成同一条滚动长句。按原字还原整句，语音仅辅助，避免重复，禁止推测无关内容。只输出JSON {"scroll":true或false,"ko":"合并原文","zh":"自然精简中文一句，不带中括号","covered":true或false表示语音是否已完全被滚动字幕包含}。',
            payload,
        )
        if not vote or vote.get("scroll") is not True or not vote.get("zh"):
            continue
        ids.update(p["id"] for p in group)
        if vote.get("covered") is True:
            ids.update(p["id"] for p in spoken)
        y = int(median(center(p["box"])[1] for p in group))
        result.append(
            {
                "start": a,
                "end": b,
                "box": [0, y - 21, 960, y + 21],
                "role": "dialogue",
                "ko": vote["ko"],
                "origin": "scroll",
                "text": vote["zh"],
                "cues": [p["id"] for p in group],
                "status": "located",
            }
        )
    return ids, result


def matching_ordinal(row, ev, video, root):
    if not re.match(r"^\s*\d+", row["ko"]):
        return [row]
    runs = []
    for t, boxes in nearby(ev, row["start"], row["end"]):
        for box, word, p in boxes:
            if (
                p < 0.7
                or not close(box, row["box"])
                or not re.match("^[0-9]", key(word))
            ):
                continue
            if re.sub(r"^\d+", "", key(word)) != re.sub(r"^\d+", "", key(row["ko"])):
                continue
            if not runs or key(word) != runs[-1][-1][1]:
                runs.append([])
            runs[-1].append((t, key(word), box))
    runs = [run for run in runs if len(run) >= 2]
    if len(runs) < 2:
        return [row]
    vote = VisualReview(video, 3, checkpoint=root / "visual").semantic(
        '同一行的编号在变化。逐个译为简体中文，正确保留编号顺序，输出JSON {"zh":["译文",...]}。',
        [run[0][1] for run in runs],
    )
    if not vote or len(vote.get("zh", [])) != len(runs):
        raise ValueError("Ordinal timeline incomplete")
    edges = (
        [row["start"]]
        + [(x[-1][0] + y[0][0]) // 2 for x, y in itertools.pairwise(runs)]
        + [row["end"]]
    )
    return [
        dict(row, start=a, end=b, text=zh, ko=r[0][1], box=r[len(r) // 2][2])
        for a, b, r, zh in zip(edges, edges[1:], runs, vote["zh"])
    ]


def organize(rows):
    kept = []
    for r in sorted(rows, key=lambda p: p["start"]):
        if not r.get("box"):
            kept.append(r)
            continue
        for p in kept[::-1]:
            if not p.get("box") or overlap(p, r) <= 0:
                continue
            if same_lane(r["box"], p["box"]) and key(p["ko"]) == key(r["ko"]):
                p["end"] = max(p["end"], r["end"])
                p["cues"] += r["cues"]
                break
            if (
                same_lane(r["box"], p["box"])
                and p["end"] - p["start"] < 900
                and p["origin"] == "vision"
                and r["origin"] == "both"
                and len(key(p["ko"])) >= 2
                and SequenceMatcher(None, key(p["ko"]), key(r["ko"]))
                .find_longest_match()
                .size
                >= len(key(p["ko"])) * 0.6
            ):
                kept.remove(p)
                r["start"] = min(r["start"], p["start"])
                continue
        else:
            kept.append(r)
    return kept


def motion(rows, source):
    # Distinguish simultaneous copies by their observations at each timestamp.
    groups = defaultdict(list)
    for r in rows:
        if r.get("box") and not r.get("tile") and r["origin"] in ("both", "vision"):
            groups[key(r["ko"])].append(r)
    for group in groups.values():
        if len(group) < 2:
            continue
        for r in group:
            seen = source[r["cues"][0]].get("seen")
            if not seen:
                continue
            for p in group:
                if p is r:
                    continue
                if abs(center(p["box"])[0] - center(r["box"])[0]) > 220:
                    continue
                other = source[p["cues"][0]].get("seen")
                if not other or set(seen) & set(other) or overlap(r, p) <= 0:
                    continue
                if min(abs(t - u) for t in seen for u in other) > 2100:
                    continue
                r["text"] = p["text"] = min([r["text"], p["text"]], key=len)
                if other[-1] < seen[0]:
                    cut = (other[-1] + seen[0]) // 2
                    r["start"] = max(r["start"], cut)
                    p["end"] = min(p["end"], cut)
                elif seen[0] < other[0] < other[-1] + 1 <= seen[-1]:
                    a = max(t for t in seen if t < other[0])
                    b = min(t for t in seen if t > other[-1])
                    finish = r["end"]
                    r["end"] = p["start"] = (a + other[0]) // 2
                    p["end"] = (b + other[-1]) // 2
                    if finish > p["end"]:
                        rows.append(dict(r, start=p["end"], end=finish))
                    break


def assemble(rows, root, video, ev, tracks):
    ids, extra = scrolls(rows, root, video)
    masks = fixed_regions(ev.samples)
    status = {x["l"]: x["status"] for x in tracks.get("arbitration", [])}
    screen = []
    speech = []
    for r in accepted([p for p in rows if p["id"] not in ids]):
        q = rows[r["cues"][0]]
        r["text"] = r["text"].replace("|", "")
        if r["box"]:
            if logo(r["box"], masks):
                continue
            screen.extend(matching_ordinal(r, ev, video, root))
        else:
            if (
                not q["confirmed"]
                and status.get(r["start"]) != "added"
                and (
                    status.get(r["start"]) in ("matched", "non_dialogue")
                    or (q.get("support") or 0) < 0.7
                )
            ):
                continue
            speech.append(r)
    screen = organize(screen + extra)
    motion(screen, rows)
    output = list(screen)
    for r in sorted(speech, key=lambda p: len(key(p["ko"])), reverse=True):
        word = key(r["ko"])

        def covered(p, r=r, word=word):
            if overlap(r, p) <= 0:
                return False
            if r["text"].rstrip("?!？！") == p["text"].split("：")[-1].rstrip("?!？！"):
                return True
            other = key(p["ko"])
            return len(word) >= 2 and (
                word in other
                or SequenceMatcher(None, word, other).find_longest_match().size
                >= max(4, len(word) * 0.60)
                or SequenceMatcher(None, word, other).ratio() > 0.78
            )

        active = sorted(
            (p for p in screen if overlap(r, p) > 0),
            key=lambda p: (p["box"][1], p["box"][0]),
        )
        if len(word) >= 4 and len(active) > 1:
            visual = "".join(
                key(p["ko"])
                for p in active
                if overlap(r, p) > 0.3 * (r["end"] - r["start"])
            )
            if SequenceMatcher(None, word, visual).ratio() > 0.78:
                continue
        if any(
            p["origin"] == "scroll"
            and overlap(r, p) > 0
            and len(word) >= 5
            and sum(
                m.size
                for m in SequenceMatcher(None, word, key(p["ko"])).get_matching_blocks()
            )
            >= 0.67 * len(word)
            for p in active
        ):
            continue
        if not any(covered(p) for p in output):
            output.append(r)
    return sorted(output, key=lambda r: r["start"])
