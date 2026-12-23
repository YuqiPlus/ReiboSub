"""Keep independent events, then flatten their union into legal SRT."""

import hashlib
import json
import sys
from collections import defaultdict
from itertools import pairwise
from pathlib import Path

from video_translate.utils.timecode import format_srt_time

from .evidence import save
from .fusion import fuse
from .lines import key


def snap(rows):
    """Coalesce transitions within half a sample, never bridge a true blank."""
    groups = defaultdict(list)
    for i, row in enumerate(rows):
        for side in ("l", "h"):
            groups[row[side]].append((i, side))
    out = [dict(d) for d in rows]
    anchor = None
    for t in sorted(groups):
        changes = groups[t]
        if (
            anchor is None
            or t - anchor > 125
            or not any(d["l"] <= anchor and d["h"] >= t for d in rows)
            or any(side == "h" and out[i]["l"] >= anchor for i, side in changes)
        ):
            anchor = t
        for i, side in changes:
            out[i][side] = anchor
    return out


def layout(dialogue, captions, *, limit=None):
    lanes = dialogue + captions

    def priority(n):
        r = lanes[n]
        return (
            n < len(dialogue),
            r.get("source") != "screen",
            r.get("n", 0) >= 3,
            r.get("size", 0),
            r.get("p", 0),
            -n,
        )

    events = defaultdict(list)
    for n, d in enumerate(lanes):
        events[d["l"]].append((n, d["t"]))
        events[d["h"]].append((n, None))
    result, active = [], {}
    for l, h in pairwise(sorted(events)):
        for n, t in events[l]:
            if t is None:
                active.pop(n, None)
            else:
                active[n] = t
        voice, notes = {}, {}
        shown = active
        if limit and len(active) > limit:
            chosen = {}
            for n in sorted(active, key=priority, reverse=True):
                chosen.setdefault(key(active[n]), n)
                if len(chosen) == limit:
                    break
            shown = {n: active[n] for n in sorted(chosen.values())}
        for n, t in shown.items():
            group = voice if n < len(dialogue) else notes
            group.setdefault(key(t), t)
        text = "\n".join(
            ["[" + t.replace("[", "(").replace("]", ")") + "]" for w, t in notes.items() if w not in voice]
            + list(voice.values())
        )
        if not text.strip():
            continue
        if result and result[-1]["h"] == l and result[-1]["t"] == text:
            result[-1]["h"] = h
        else:
            result.append(dict(l=l, h=h, t=text))
    return result


def export(folder, dest=None, proposals=None, *, scene_coverage=False):
    def load(name):
        return json.loads((folder / (name + ".json")).read_bytes())

    screen = load("screen")
    speech = load("speech")
    data = fuse(screen["lines"], speech, load("decisions"))
    if proposals is not None:
        from .recheck import apply

        apply(data, speech, proposals)
    track, caps = data["track"], data["caps"]
    if dest is not None:
        dest.mkdir()
        folder = dest
    if scene_coverage:
        from video_translate.hybrid23.__main__ import dialogue_reviewer
        from video_translate.hybrid23.dialogue import scene_coverage as review_coverage

        rows = [dict(id=i, a=r["l"], b=r["h"], t=r["t"], role="D" if i < len(track) else "C",
                     audio=r["source"] in {"audio","recheck","voice"})
                for i, r in enumerate(track + caps)]
        report = review_coverage(rows, speech, dialogue_reviewer(folder / "coverage"))
        remove = {c["id"] for c in report["checks"] if c["status"] == "covered"}
        track = [r for i,r in enumerate(track) if i not in remove]
        data["scene_coverage"] = dict(report, removed=sorted(remove))
    synced = snap(track + caps)
    track, caps = synced[: len(track)], synced[len(track) :]
    data.update(track=track, caps=caps)
    if not track and not caps:
        raise ValueError("未提取到有效韩语字幕；原始证据已保留")
    save(folder / "tracks.json", data)
    counts = {}
    for name, rows in [
        ("dialogue", layout(track, [])),
        ("caption", layout([], caps)),
        ("combined", layout(track, caps)),
        ("play", layout(track, caps, limit=3)),
    ]:
        counts[name] = len(rows)
        with (folder / (name + ".ko.srt")).open("x", encoding="utf8") as f:
            last = 0
            for i, d in enumerate(rows, 1):
                if not (last <= d["l"] < d["h"] <= speech["duration"]):
                    raise ValueError("字幕时间异常")
                last = d["h"]
                start, end = [format_srt_time(d[k] / 1000) for k in ("l", "h")]
                f.write(f"{i}\n{start} --> {end}\n{d['t']}\n\n")
    outputs = [name + ".ko.srt" for name in counts] + ["tracks.json"]
    hashes = {k: hashlib.sha256((folder / k).read_bytes()).hexdigest() for k in outputs}
    save(
        folder / "sealed.json",
        dict(
            counts=counts,
            sha256=hashes,
            reviewed=data["reviewed"],
            lines=len(screen["lines"]),
            fixed=len(screen["removed"]),
        ),
    )
    print(counts)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    export(root)
    if "--review" in sys.argv:
        export(root, root / "checked", json.loads((root / "proposals.json").read_bytes()),
               scene_coverage="--scene-coverage" in sys.argv)
