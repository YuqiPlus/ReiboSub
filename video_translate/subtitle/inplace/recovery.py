"""Resumable human decisions for isolated, otherwise unresolvable turns."""
import hashlib
import json
import re

from video_translate.asr_review_web import write_json_atomic


def ticket(stage, entry, row):
    p = entry["item"]
    item = dict(stage=stage, cue=p["id"], ms=p["ms"], reason=entry["unresolved"],
                ko=p["ko"], draft=row["text"] if row else "",
                screen=p["simultaneous"], before=p["before"][-2:], after=p["after"][:2])
    item["token"] = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
    return item


def decision(item, choice, text):
    if choice == "keep" and item["draft"]:
        text = item["draft"]
    elif choice == "covered" and any(s[1] == "dialogue" for s in item["screen"]):
        text = ""
    elif choice == "skip":
        text = ""
    elif choice == "edit":
        if (not isinstance(text, str) or not text.strip() or len(text) > 300
                or re.search(r"[\x00-\x1f\\{}\[\]【】]", text)):
            raise ValueError("请填写纯文本译文，不能包含排版标签或控制字符")
        text = text.strip()
    else:
        raise ValueError("当前疑点不能使用这个处理方式")
    return dict(choice=choice, text=text, token=item["token"])


def resolve(folder, stage, rows, log):
    """Always replay from the unchanged checkpoint, including after restart."""
    folder.mkdir(exist_ok=True)
    pending = []
    index = {r["cues"][0]:r for r in rows if not r["box"]}
    for e in log["utterances"]:
        if not e.get("unresolved"):
            continue
        p = e["item"]
        i = p["id"]
        row = index.get(i)
        item = ticket(stage, e, row)
        answer = folder / (item["token"] + ".json")
        if not answer.exists():
            pending.append(item)
            continue
        value = json.loads(answer.read_bytes())
        if decision(item, value["choice"], value["text"]) != value:
            raise ValueError("疑点审核记录不匹配")
        p["human"] = value
        e["manual_review"] = value
        e.pop("unresolved")
        if not value["text"]:
            e["action"] = "covered" if value["choice"] == "covered" else "manual_skip"
            if row:
                rows.remove(row)
        else:
            if not row:
                row = dict(start=p["ms"][0], end=p["ms"][1], ko=p["ko"], role="speech",
                           cues=[i], box=None, origin="audio", status="audio")
                rows.append(row)
            row["text"] = value["text"]
            e["action"] = "bottom"
    rows.sort(key=lambda r:r["start"])
    write_json_atomic(folder / "pending.json", {"items":pending})
    return not pending
