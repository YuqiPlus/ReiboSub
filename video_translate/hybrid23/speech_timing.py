"""Reconcile disputed speech boundaries without editing text or printed lines."""

import subprocess
from collections import defaultdict

from .evidence import norm, sim


def local_activity(video, start, end):
    """Decode just the disputed neighborhood. No model downloads or API calls."""
    import numpy as np
    from faster_whisper.vad import get_speech_timestamps

    pcm = subprocess.check_output(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", str(start / 1000),
         "-i", str(video), "-t", str((end - start) / 1000), "-vn", "-ac", "1",
         "-ar", "16000", "-f", "f32le", "-"],
        timeout=30,
    )
    segments = get_speech_timestamps(
        np.frombuffer(pcm, dtype="<f4"), min_silence_duration_ms=130,
        min_speech_duration_ms=90, speech_pad_ms=0,
    )
    return [(start + round(v["start"] / 16), start + round(v["end"] / 16)) for v in segments]


def _phrase(words, text, start, end):
    """Require a unique contiguous phrase, not a match assembled across replies."""
    wanted = norm(text)
    if len(wanted) < 3:
        return None
    nearby = [(a, b, norm(t), p) for a, b, t, p in words
              if start - 1200 <= a <= b <= end + 1200 and norm(t)]
    matches = set()
    for i, (a, _, _, _) in enumerate(nearby):
        if a >= end or abs(a - start) > 1200:
            continue
        phrase = ""
        last = a
        for l, h, word, confidence in nearby[i:]:
            if l - last > 400 or l < last or confidence < .14:
                break
            phrase += word
            last = h
            if len(phrase) >= len(wanted):
                # A short opening interjection may differ. Require the same
                # complete ending, never just an interior word or a zero-time tail.
                if (h > l and h > start and abs(h - end) <= 1200 and
                        (phrase == wanted or (len(wanted) >= 4 and phrase[1:] == wanted[1:]
                                              and sim(phrase, wanted) >= .8))):
                    matches.add((a, h))
                break
    return next(iter(matches)) if len(matches) == 1 else None


def calibrate(spans, tracks, speech, activity):
    """A second word clock and the speaker boundary must agree; VAD can veto."""
    if not all(speech.get(k) for k in ("wh", "q", "turns", "duration")):
        return []
    by_text = defaultdict(list)
    for row in tracks.get("track", []):
        by_text[row["t"]].append(row)
    edits = []
    for span in spans:
        if span["role"] != "D" or span["xy"]:
            continue
        hits = [r for r in by_text[span["t"]] if abs(r["l"] - span["a0"]) <= 125
                and abs(r["h"] - span["b0"]) <= 125]
        if len(hits) != 1 or hits[0].get("source") not in {"voice", "audio", "recheck"}:
            continue
        row = hits[0]
        speaker = row.get("speaker")
        a, b = span["a"], span["b"]
        if not speaker or b - a > 8000:
            continue
        wh, q = [_phrase(speech[k], row["t"], row["l"], row["h"]) for k in ("wh", "q")]
        if not wh or not q or max(abs(x - y) for x, y in zip(wh, q)) < 200:
            continue
        if min(wh[1], q[1]) <= max(wh[0], q[0]):
            continue
        # Require a distinct, unambiguous speaker turn. Do not move a line
        # into another sentence, into overlapping speech, or past a handoff.
        lo, hi = min(a, wh[0], q[0]), max(b, wh[1], q[1])
        turns = [v for v in speech["turns"] if v[0] < hi and v[1] > lo]
        if len(turns) != 1 or turns[0][2] != speaker or hi > speech["duration"]:
            continue
        turn = turns[0][:2]
        proposed = [a, b]
        for k in (0, 1):
            if abs(wh[k] - q[k]) < 200:
                continue
            near, far = sorted((wh[k], q[k]), key=lambda t: abs(t - turn[k]))
            if abs(near - turn[k]) <= 150 and abs(far - turn[k]) >= 200:
                # A small discrepancy from an already synchronized caption
                # doesn't justify introducing a separate playback state.
                if abs(near - proposed[k]) < 200 and any(
                    z["role"] == "C" and proposed[k] in (z["a"], z["b"]) for z in spans
                ):
                    continue
                proposed[k] = near
        if proposed == [a, b] or proposed[1] - proposed[0] < 350:
            continue
        if any(z is not span and z["role"] == "D" and z["a"] < hi and z["b"] > lo for z in spans):
            continue
        try:
            active = activity(max(0, lo - 1000), min(speech["duration"], hi + 1000))
        except (ImportError, OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            continue  # Missing local evidence must not authorize a timing change.
        start, end = proposed
        if not any(l <= start + 150 and h >= end - 180
                   and (start >= a or abs(l - start) <= 220)
                   and (end == b or abs(h - end) <= 220) for l, h in active):
            continue
        # Do not create a tiny intermediate SRT block at an existing overlay edge.
        for k, t in enumerate(proposed):
            if t != (a, b)[k]:
                nearby = [z[field] for z in spans if z["role"] == "C" for field in ("a", "b")
                          if lo <= z[field] <= hi and abs(z[field] - t) < 100]
                if nearby:
                    proposed[k] = min(nearby, key=lambda edge: abs(edge - t))
        start, end = proposed
        if (start, end) == (a, b) or end - start < 350:
            continue
        if any(z is not span and t != old and 0 < abs(z[field] - t) < 200
               for z in spans for field in ("a", "b") for t, old in zip(proposed, (a, b))):
            continue
        span["a"], span["b"] = proposed
        edits.append(dict(kind="speech_timing", id=span["id"], was=[a, b], now=proposed,
                          whisper=wh, qwen=q, speaker=speaker, turn=turn, activity=active))
    return edits
