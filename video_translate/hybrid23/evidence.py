"""Read one video's evidence. Times are milliseconds; OCR boxes use a 960 x 540 canvas."""

import json
import re
from bisect import bisect_left
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from unicodedata import normalize


@dataclass
class Evidence:
    samples: list = field(default_factory=list)
    tracks: dict = field(default_factory=dict)
    audit: dict = field(default_factory=dict)
    overlays: list = field(default_factory=list)
    times: list = field(init=False)

    def __post_init__(self):
        self.times = [t for t, boxes in self.samples]
        if self.times != sorted(self.times):
            raise ValueError("OCR frames must be in chronological order")

    @classmethod
    def load(cls, raw=None, tracks=None, audit=None, overlays=None):
        samples = []
        if raw is not None:
            with raw.open(encoding="utf-8") as f:
                samples = [json.loads(line) for line in f if line.strip()]
        return cls(
            samples,
            json.loads(tracks.read_bytes()) if tracks else {},
            json.loads(audit.read_bytes()) if audit else {},
            json.loads(overlays.read_bytes()) if overlays else [],
        )


def nearby(evidence, l, h):
    ts = evidence.times
    return evidence.samples[bisect_left(ts, l) : bisect_left(ts, h)]


def norm(s):
    return re.sub("[^가-힣a-zA-Z0-9]", "", s).lower()


def sim(a, b):
    return SequenceMatcher(
        None, normalize("NFD", norm(a)), normalize("NFD", norm(b)), autojunk=False
    ).ratio()


def split(s):
    return [
        q
        for line in s.splitlines()
        for q in (
            re.findall(r"\[[^\]]+\]", line)
            if re.fullmatch(r"(?:\[[^\]]+\] *)+", line)
            else [line]
        )
    ]


def decompose(seq):
    spans = []
    last = {}
    for a, b, s in seq:
        active = {}
        for idx, w in enumerate(split(s)):
            key = (w, sum(1 for t, i in active if t == w))
            z = last.get(key)
            if z and z["b"] == a:
                z["b"] = b
            else:
                z = {
                    "a": a,
                    "b": b,
                    "t": w,
                    "role": "C" if w.startswith("[") else "D",
                    "id": len(spans),
                    "idx": idx,
                }
                spans.append(z)
            active[key] = z
        last = active
    return spans
