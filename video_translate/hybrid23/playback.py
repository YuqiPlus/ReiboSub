"""Build the baseline once. No video, network or user project is opened here."""

import hashlib
import json
import re

from video_translate.utils.timecode import parse_srt_time

from . import VERSION
from .layout import ass, flatten, pack, paired_srt, srtstamp
from .speech_timing import calibrate
from .timing import align, clean, dialogue_handoffs


def load_srt(path):
    seq = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        lines = block.splitlines()
        if lines and lines[0].strip().isdigit():
            lines.pop(0)
        if len(lines) < 2:
            raise ValueError("Invalid or empty SRT cue")
        a, b = [round(1000 * parse_srt_time(t)) for t in lines[0].split("-->")]
        if not 0 <= a < b or (seq and seq[-1][1] > a):
            raise ValueError("Expected non-overlapping SRT playback cues")
        seq.append((a, b, "\n".join(lines[1:])))
    return seq


def baseline(seq, evidence, *, speech=None, activity=None):
    from .screen_tail import restore_dropouts, restore_tails

    spans, edits = clean(evidence, seq)
    align(evidence, spans)
    edits.extend(dialogue_handoffs(evidence, spans))
    if speech and activity:
        edits.extend(calibrate(spans, evidence.tracks, speech, activity))
    spans, restored = restore_tails(spans, evidence)
    edits.extend(restored)
    spans, bridged = restore_dropouts(spans, evidence)
    edits.extend(bridged)
    return {"rows": pack(spans), "spans": spans, "edits": edits}


def render(trace):
    from .caption_consistency import display_rows
    rows = display_rows(trace)
    paired = trace.get("dialogue_audit", {}).get("engine") == "asr310"
    seq = (paired_srt if paired else flatten)(rows)
    if any(b - a < 100 for a, b, _ in seq):
        raise ValueError(
            "Playback segment shorter than 100 ms; inspect the source timeline"
        )
    text = "".join(
        f"{i}\n{srtstamp(a)} --> {srtstamp(b)}\n{s}\n\n"
        for i, (a, b, s) in enumerate(seq, 1)
    )
    return {"play.ko.srt": text, "stable.ko.ass": ass(rows, paired=paired)}


def save(dest, trace):
    files = render(trace)
    files["trace.json"] = json.dumps(trace, ensure_ascii=False, indent=2)
    dest.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for name, text in files.items():
        data = text.encode()
        with (dest / name).open("xb") as f:
            f.write(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    with (dest / "sealed.json").open("x", encoding="utf-8") as f:
        json.dump({"version": VERSION, "sha256": hashes}, f, indent=2)
