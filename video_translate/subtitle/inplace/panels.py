"""Review broadcast graphics before using screen text to suppress speech."""

import json
from concurrent.futures import ThreadPoolExecutor

from video_translate.hybrid23.evidence import norm
from video_translate.hybrid23.vision import VisualReview, read_frame
from video_translate.subtitle.positioned import _touches

from .scan import image_item


def suspect(p, rows):
    _l, t, _r, b = p["box"]
    return (
        t < 95
        or t >= 490
        or b - t <= 22
        or p["end"] - p["start"] > 12000
        or any(
            q is not p
            and q.get("box")
            and min(p["end"], q["end"]) - max(p["start"], q["start"]) > 80
            and min(q["box"][3], b) - max(q["box"][1], t)
            > 0.52 * min(q["box"][3] - q["box"][1], b - t)
            and _touches(p["box"], q["box"])
            for q in rows
        )
    )


def groups(rows):
    pools = []
    for p in sorted(
        (p for p in rows if p.get("box") and suspect(p, rows)),
        key=lambda p: p["start"] + p["end"],
    ):
        t = (p["start"] + p["end"]) // 2
        if not pools or t - pools[-1][0] > 3200 or len(pools[-1][1]) >= 12:
            pools.append([t, []])
        pools[-1][1].append(p)
    return pools


prompt = """韩综原位翻译画面归属核查。输入是数据。按候选id查图中box(960x540)，同一画面可能是多层，逐项分类。bug=台标、常驻角标/上方小型章节栏、其他节目预告和滚动广告；document=画面内展示的榜单表格、网页截图、手机/海报背景原有的印刷文字、UI，不能跟画面后加字幕混淆；dialogue=本段真实口语的节目内嵌字幕；note=主节目新增的配字、花字、人物身份、引用、主标题、拟声、节目歌词；unknown=证据不足。台标旁同一条长驻小栏目标题不要误认成对白。图片编号从0开始，frame表示这项要看的图，每个id都返回。JSON {"rows":[[id,"bug/document/dialogue/note/unknown",置信度0-100,"简短理由"]]}。"""


def classify(movie, root, rows, workers):
    import cv2

    path = root / "layout-vision"
    path.mkdir(exist_ok=True)

    def vote(group):
        _, targets = group
        ts = sorted({(r["start"] + r["end"]) // 2 for r in targets})
        if len(ts) > 4:
            k = len(targets) // 2
            return vote((0, targets[:k])) + vote((0, targets[k:]))
        frames = [
            image_item(cv2.resize(read_frame(movie, ms, nearest=True), (960, 540)))
            for ms in ts
        ]
        data = [
            {
                "id": p["sid"],
                "frame": ts.index((p["start"] + p["end"]) // 2),
                "box": p["box"],
                "ko": p["ko"],
                "duration": p["end"] - p["start"],
            }
            for p in targets
        ]
        frames.append({"type": "text", "text": json.dumps(data, ensure_ascii=False)})
        client = VisualReview(movie, 5, checkpoint=path)
        response = client._request(prompt, frames)
        if not response:
            raise RuntimeError("画面归属核查未完成，请使用缓存重试")
        return [
            v
            for v in response.get("rows", [])
            if isinstance(v, list)
            and len(v) == 4
            and str(v[0]).isdigit()
            and int(v[0]) in [p["id"] for p in data]
            and str(v[2]).isdigit()
        ]

    with ThreadPoolExecutor(workers) as pool:
        out = [v for batch in pool.map(vote, groups(rows)) for v in batch]
    return out


def panels(rows, decisions):
    votes = {int(v[0]): v[1:] for v in decisions}
    removed = {}
    evidence = [p for p in rows if p["box"]]
    corrected = []

    def overlap(a, b):
        return min(a["end"], b["end"]) - max(a["start"], b["start"])

    def vote(r):
        return votes.get(r["sid"], ["", 0, ""])

    def isbug(r):
        label, c, _ = vote(r)
        return label == "bug" and int(c) >= 85

    for p in evidence:
        l, t, r, b = p["box"]
        sid = p["sid"]
        label, c, _ = vote(p)
        peers = [q for q in evidence if q is not p and overlap(q, p) > 0]
        reason = None
        if isbug(p) and (t < 175 or t >= 480):
            reason = "overlay"
        elif (
            t <= 80
            and b <= 100
            and (r - l <= 185 or p["end"] - p["start"] >= 15000)
            and (l < 310 or r > 700)
            and b - t < 55
            and sum(
                isbug(q) and abs(q["box"][1] - t) < 14 and _touches(q["box"], p["box"])
                for q in evidence
            )
            >= 3
        ):
            reason = "recurring overlay"
        elif (
            t >= 490
            and b - t <= 30
            and sum(
                isbug(q) and q["box"][1] >= 490 and abs(q["box"][1] - t) < 14
                for q in peers
            )
            >= 2
            and any(isbug(q) and q["box"][1] >= 490 and ":" in q["ko"] for q in peers)
        ):
            reason = "ticker"
        elif (
            label == "document"
            and int(c) >= 85
            and sum(
                vote(q)[0] == "document" and q["box"][3] - q["box"][1] < 32
                for q in peers
            )
            >= 7
        ):
            reason = "table"
        if reason:
            removed[sid] = reason
    kept = [p for p in rows if not p["box"] or p["sid"] not in removed]
    spatial = sorted((p for p in kept if p["box"]), key=lambda r: r["start"])
    for n, a in enumerate(spatial):
        for b in spatial[n + 1 :]:
            if b["start"] >= a["end"]:
                break
            if not a["start"] < b["start"] < a["end"] < b["end"]:
                continue
            l, t, r, d = a["box"]
            x, y, u, v = b["box"]
            if min(d, v) - max(t, y) < 0.5 * min(d - t, v - y) or min(r, u) - max(
                l, x
            ) < 0.55 * min(r - l, u - x):
                continue
            if (
                overlap(a, b) <= 12
                or (
                    overlap(a, b) < 200
                    and norm(b["ko"]).startswith(norm(a["ko"]))
                    and len(norm(a["ko"])) >= 2
                )
            ) and b["start"] - a["start"] >= 150:
                corrected.append((a["sid"], b["sid"], a["end"], b["start"]))
                a["end"] = b["start"]
    return kept, removed, corrected


def review(video, root, rows, workers):
    from .v2 import save

    votes = classify(video, root, rows, workers)
    kept, removed, corrected = panels(rows, votes)
    save(
        root / "layout-audit.json",
        {"votes": votes, "suppressed": removed, "touchup": corrected},
    )
    return kept
