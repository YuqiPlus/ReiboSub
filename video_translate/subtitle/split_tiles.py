"""Reunite separated typographic syllables before distributing a Chinese reading."""
import re

from video_translate.hybrid23.evidence import nearby, norm


def _tile(box):
    x, y, r, b = box
    return 60 <= b-y <= 150 and .65 <= (r-x)/(b-y) <= 1.55


def _partners(left, right):
    l, t, r, d = left
    x, y, u, v = right
    return (_tile(right) and x > r+40 and abs(y+v-t-d) < 35
            and .75 < (v-y)/(d-t) < 1.35 and abs((u-x)-(r-l)) < 38)


def pairs(rows, evidence):
    # A simultaneous matching tile may have been discarded upstream after OCR
    # misread it. Offer its observed text only to the joint reviewer.
    tiles = [r for r in rows if r["role"] == "note" and r["box"] and _tile(r["box"])
             and re.fullmatch("[가-힣]", norm(r["ko"]))]
    used = set()
    for left in sorted(tiles, key=lambda z: (z["start"], z["box"][0])):
        if id(left) in used:
            continue
        a, b = left["start"], left["end"]
        matches = [s for s in tiles if abs(s["start"]-a) < 300 and abs(s["end"]-b) < 320
                   and _partners(left["box"], s["box"]) and id(s) not in used]
        if len(matches) == 1:
            right, missing = matches[0], False
        elif not matches:
            options = [(rect, raw) for _, boxes in nearby(evidence, a, b)
                       for rect, raw, conf in boxes if conf >= .7 and _partners(left["box"], rect)
                       and re.fullmatch("[가-힣]", raw)]
            if not options or len({raw for _, raw in options}) > 1:
                continue
            rect, raw = options[0]
            if any(s["box"] and s["start"] < b and s["end"] > a
                   and abs(sum(s["box"][::2])-sum(rect[::2])) < 100 for s in rows):
                continue
            right = dict(left, ko=raw, text="", span=None, box=rect, status="recovered",
                         anchor=[(rect[0]+rect[2])//2, (rect[1]+rect[3])//2])
            missing = True
        else:
            continue
        used.update([id(left), id(right)])
        yield left, right, missing


PROMPT = """韩综双字花字复核。左右两枚分开的字牌可能合成一个词。根据上下文和原文连读，判断是否是同一词，
先将两块韩文按左右顺序拼成一个词，按实际拼写理解，不要误当成其他近形词。若为完整词一律split，再把整词的自然简体中文拆回两枚字牌，每边1-2个汉字，尽量左右平衡。
问答中的省略否定回答必须译出否定，不能只留下程度副词。形容词请译出形容义，不要硬译孤立的语素。不同说话人、无关文字、不能确定的一律keep。
只返回 {"pairs":[{"id":整数,"joined":"原文两字原样拼接","action":"split或keep","left":"左译","right":"右译","confidence":0到100整数}]}。"""


def review(rows, evidence, ask):
    matches = list(pairs(rows, evidence))
    if not matches:
        return []
    data = [dict(id=i, ko=[norm(l["ko"]), norm(r["ko"])], old=[l["text"], r["text"]],
                 before=[s["ko"] for s in rows if l["start"]-8500 < s["end"] <= l["start"]][-6:],
                 after=[s["ko"] for s in rows if l["end"] <= s["start"] < l["end"]+4000][:3])
            for i, (l, r, _) in enumerate(matches)]
    reply = ask(PROMPT, [{k: v for k, v in d.items() if k != "old"} for d in data])
    votes = reply.get("pairs") if isinstance(reply, dict) else None
    if not isinstance(votes, list):
        return []
    results = []
    for i, (left, right, missing) in enumerate(matches):
        choices = [v for v in votes if isinstance(v, dict) and type(v.get("id")) is int and v["id"] == i]
        if len(choices) != 1:
            continue
        v = choices[0]
        if not (v.get("action") == "split" and v.get("joined") == "".join(data[i]["ko"])
                and type(v.get("confidence")) is int and 90 <= v["confidence"] <= 100
                and all(isinstance(v.get(k), str) and re.fullmatch("[一-鿿]{1,2}", v[k]) for k in ("left", "right"))):
            continue
        # Korean negative-polarity adverbs used as standalone answers elide
        # the negative predicate; a bare degree adverb reverses the answer.
        if (v["joined"] in {"전혀", "전연", "별로"} and any("?" in t or "？" in t for t in data[i]["before"])
                and v["left"] + v["right"] in {"完全", "一点", "丝毫", "根本", "全然"}):
            v = dict(v, left="一点", right="也不", reason="elliptical_negative_answer")
        if missing:
            rows.append(right)
        start, end = min(left["start"], right["start"]), max(left["end"], right["end"])
        for slot, row in (("left", left), ("right", right)):
            row.update(text=v[slot], start=start, end=end, tile=slot)
        results.append(dict(request=data[i], choice=v, recovered=missing))
    rows.sort(key=lambda r: r["start"])
    return results
