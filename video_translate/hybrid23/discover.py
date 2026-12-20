"""Nominate regions using the complete OCR stream. Nominations alone never remove text."""

import itertools
import re
from bisect import bisect_left
from collections import defaultdict
from statistics import median

from .evidence import nearby, norm, sim


def box_center(b):
    return (b[0] + b[2]) * 0.5, (b[1] + b[3]) * 0.5


def plan(evidence, trace):
    raw = evidence.samples
    ledger = defaultdict(list)
    for v in evidence.audit.values():
        ledger[norm(v["text"])].append(v)
    proposals = []
    compact = []
    for z in trace["spans"]:
        if z["role"] != "C" or not z["xy"]:
            continue
        x, y = z["xy"]
        w = norm(z["t"])
        if not w:
            continue
        records = [
            v
            for v in ledger[w]
            if v["l"] < z["b"]
            and z["a"] < v["h"]
            and abs(v["x"] - x) < 30
            and abs(v["y"] - y) < 30
        ]
        rawhit = []
        for t, boxes in nearby(evidence, z["a"] - 70, z["b"] + 70):
            for box, text, p in boxes:
                u, v = box_center(box)
                if abs(u - x) < 20 and abs(v - y) < 18 and norm(text) == w:
                    rawhit.append((t, box))
        if rawhit:
            box = rawhit[len(rawhit) // 2][1]
        elif records:
            box = records[0]["box"]
        else:
            continue
        desc = [s[1] for v in records for s in v.get("surfaces", [])]
        ev = {
            "id": z["id"],
            "a": z["a"],
            "b": z["b"],
            "t": z["t"],
            "box": box,
            "xy": [x, y],
            "exact": len(rawhit),
            "desc": desc,
        }
        wid, hei = box[2] - box[0], box[3] - box[1]
        if (x < 300 or x > 660) and wid < 185 and hei <= 32 and y < 415:
            compact.append(ev)
        if any(
            re.search(
                "海报|墙面|背景板|路牌|指示牌|灯箱|招牌|水印|标识牌|宣传牌|广告牌|印刷|标志牌",
                d,
            )
            for d in desc
        ):
            proposals.append({"kind": "surface", "members": [ev]})
        elif (box[0] <= 3 or box[2] >= 957) and len(w) <= 5 and len(rawhit) >= 2:
            proposals.append({"kind": "edge", "members": [ev]})
    # A stationary text panel is a column, not a word or a fixed corner mask.
    panels = []
    for e in sorted(compact, key=lambda v: -v["exact"]):
        x, y = e["xy"]
        pack = next(
            (
                g
                for g in panels
                if abs(g[0]["xy"][0] - x) < 22 and abs(g[0]["xy"][1] - y) < 44
            ),
            None,
        )
        if pack is not None:
            pack.append(e)
        else:
            panels.append([e])
    picked = set()
    regions = []
    for g in panels:
        x, y = g[0]["xy"]
        steps = []
        density = []
        for t, boxes in raw:
            yy = sorted(
                {
                    round((b[1] + b[3]) / 2)
                    for b, s, p in boxes
                    if abs((b[0] + b[2]) / 2 - x) < 19
                    and abs((b[1] + b[3]) / 2 - y) < 105
                    and b[3] - b[1] < 34
                    and b[2] - b[0] < 190
                    and p > 0.45
                }
            )
            if len(yy) < 2 or not any(abs(v - y) < 35 for v in yy):
                continue
            if not any(10 <= j - i <= 38 for i, j in itertools.pairwise(yy)):
                continue
            steps.append(t)
            density.append(len(yy))
        if (
            len(steps) < 100
            or steps[-1] - steps[0] < 60000
            or len({t // 10000 for t in steps}) < 6
        ):
            continue
        keep = []
        for e in g:
            hits = bisect_left(steps, e["b"]) - bisect_left(steps, e["a"])
            if hits >= 1 and hits >= 0.45 * (e["b"] - e["a"]) / 250 and e["exact"] > 0:
                keep.append(e)
        if sum(e["b"] - e["a"] for e in keep) < 30000 or not keep:
            continue
        # Very short remnants after a dialogue/dedup overlap: require both
        # matching raw boxes and the exact signature of a persistent member.
        for e in g:
            if (
                e not in keep
                and e["exact"] >= 2
                and any(
                    e["t"] == r["t"]
                    and max(abs(v - u) for v, u in zip(e["xy"], r["xy"])) < 8
                    and r["b"] - r["a"] > 20000
                    for r in keep
                )
            ):
                keep.append(e)
        picked.update(e["id"] for e in keep)
        regions.append(
            {
                "kind": "panel",
                "members": sorted(keep, key=lambda e: e["a"]),
                "samples": len(steps),
                "lines": median(density),
            }
        )
    return regions + [p for p in proposals if p["members"][0]["id"] not in picked]


# Horizontal crawls: detect date + clock or station continuity language nearby,
# not in the target itself. A neighboring source credit is NOT part of a crawl.
signal = re.compile(
    r"\d{1,2}[/\.]\d{1,2}.{0,14}(?:아침|저녁|오전|오후|밤|\d{1,2}:)|\d+초후계속|채널고정"
)


def ribbons(evidence, trace):
    hints = []
    for t, bs in evidence.samples:
        bands = [
            (box_center(b)[1], s.replace(" ", ""))
            for b, s, c in bs
            if b[3] - b[1] < 35 and (b[1] > 450 or b[3] < 85)
        ]
        for y, s in bands:
            if signal.search(s):
                hints.append((t, y))
    ts = [t for t, y in hints]
    results = []
    for e in trace["spans"]:
        if e["role"] != "C" or not e["xy"]:
            continue
        x, y = e["xy"]
        if 88 < y < 450:
            continue
        lo, h = e["a"], e["b"]
        peaks = [
            t
            for t, v in hints[bisect_left(ts, lo - 1500) : bisect_left(ts, h + 1500)]
            if abs(y - v) < 21
        ]
        if len(peaks) < 3:
            continue
        points = []
        for t, bs in nearby(evidence, lo - 30, h + 30):
            for b, s, p in bs:
                xx, yy = box_center(b)
                if (
                    abs(xx - x) < 50
                    and abs(yy - y) < 12
                    and b[3] - b[1] < 35
                    and sim(s, e["t"]) > 0.64
                ):
                    points.append((t, b))
        if points:
            t, b = points[len(points) // 2]
            results.append(
                {
                    "id": e["id"],
                    "a": lo,
                    "b": h,
                    "t": e["t"],
                    "box": b,
                    "exact": len(points),
                    "xy": [x, y],
                    "when": t,
                    "context": min(peaks, key=lambda q: abs(abs(t - q) - 750)),
                }
            )
    return results


def targets(g):
    m = g["members"]
    if g["kind"] == "panel":
        # Sample different slots in a recurring graphic; no uploaded whole clips.
        return [m[round(f * (len(m) - 1))] for f in (0.18, 0.52, 0.86)]
    e = m[0]
    _x, _y = e["xy"]
    b = e["box"]
    if g["kind"] == "edge" and b[2] - b[0] < 110:
        return [e, e]
    if g["kind"] == "surface" and any(
        re.search("海报|墙面|灯箱|指示牌|招牌|背景板|路牌|水印", t) for t in e["desc"]
    ):
        return [e, e]
    return []
