"""Reconstruct independent lines, resolve unstable readings, then align nearby edges."""

from bisect import bisect_left
from collections import Counter, defaultdict

from .evidence import decompose, nearby, norm, sim, split


def tail_pairs(spans):
    for i, s in enumerate(spans):
        if s["role"] != "C" or len(norm(s["t"])) < 3:
            continue
        for t in spans[i + 1 :]:
            if t["a"] > s["b"] + 75:
                break
            if t["a"] < s["b"] or t["role"] != "C":
                continue
            short, long = sorted([s, t], key=lambda z: z["b"] - z["a"])
            if short["b"] - short["a"] > 390 or long["b"] - long["a"] < 3 * (
                short["b"] - short["a"]
            ):
                continue
            if len(norm(t["t"])) != len(norm(s["t"])) or sim(s["t"], t["t"]) < 0.68:
                continue
            yield short, long


def locate(evidence):
    data = evidence.tracks
    coords = defaultdict(list)
    for z in data.get("track", []) + data.get("caps", []) + data.get("ignored", []):
        if z.get("x") != None:
            coords[norm(z["t"])].append((z["l"], z["h"], z["x"], z["y"]))
    for z in evidence.audit.values():
        if z.get("box"):
            a, b, c, d = z["box"]
            coords[norm(z["text"])].append((z["l"], z["h"], (a + c) // 2, (b + d) // 2))

    def get(w):
        choices = [
            (min(h, w["b"]) - max(l, w["a"]), x, y)
            for l, h, x, y in coords[norm(w["t"])]
            if l < w["b"] and h > w["a"]
        ]
        return list(max(choices)[1:]) if choices else None

    return get


def glyphs(evidence, q, w):
    # Same raw glyph run on both sides of the transition, including split OCR boxes.
    x, y = sorted((q, w), key=lambda z: z["a"])
    both = []
    for s, l, h in [
        (x, max(x["a"], x["b"] - 450), x["b"]),
        (y, y["a"], min(y["b"], y["a"] + 450)),
    ]:
        hits = []
        for t, items in nearby(evidence, l, h):
            for b, word, p in items:
                row = sorted(
                    (box[0], box[2], norm(text))
                    for box, text, c in items
                    if abs(box[1] - b[1]) < 24 and box[0] >= b[0] and c > 0.45
                )
                for n in range(1, min(5, len(row)) + 1):
                    text = "".join(r[2] for r in row[:n])
                    if text and text in (norm(q["t"]), norm(w["t"])):
                        hits.append((text, (row[0][0] + row[n - 1][1]) // 2, b[1], t))
        both.append(hits)
    return next(
        (
            [a, b]
            for a in both[0]
            for b in both[1]
            if a[0] == b[0] and abs(a[1] - b[1]) < 85 and abs(a[2] - b[2]) < 70
        ),
        None,
    )


def clean(evidence, seq):
    edits = []
    # A fully readable sentence becomes a short group of pieces, with no new words.
    view = []
    for a, b, s in seq:
        tokens = split(s)
        if view and view[-1][1] == a and b - a < 400 and len(tokens) >= 3:
            l, h, prev = view[-1]
            joined = norm(prev)
            if (
                h - l >= 1000
                and len(split(prev)) == 1
                and not prev.startswith("[")
                and len(joined) >= 9
                and all(norm(t) and norm(t) in joined for t in tokens)
            ):
                ordered = sorted({norm(t) for t in tokens}, key=joined.index)
                if (
                    "".join(
                        w
                        for w in ordered
                        if not any(w != v and w in v for v in ordered)
                    )
                    == joined
                ):
                    edits.append(
                        {"kind": "whole", "a": a, "b": b, "was": s, "now": prev}
                    )
                    s = prev
        view.append((a, b, s))
    spans = decompose(view)
    excluded = set()
    pos = locate(evidence)
    for q in spans:
        q["xy"] = pos(q)
    for short, long in tail_pairs(spans):
        if short["id"] in excluded or long["id"] in excluded:
            continue
        support = glyphs(evidence, short, long)
        if not support:
            continue
        edits.append(
            {
                "kind": "tail",
                "a": short["a"],
                "b": short["b"],
                "was": short["t"],
                "now": long["t"],
                "evidence": support,
            }
        )
        long["a"] = min(short["a"], long["a"])
        long["b"] = max(short["b"], long["b"])
        excluded.add(short["id"])
    for s in spans:
        if (
            s["role"] != "C"
            or s["b"] - s["a"] > 450
            or len(norm(s["t"])) < 2
            or s["id"] in excluded
        ):
            continue
        for z in spans:
            if z["a"] > s["a"] or z["b"] < s["b"] or z["id"] in excluded:
                continue
            if len(norm(s["t"])) >= len(norm(z["t"])) or norm(s["t"]) not in norm(
                z["t"]
            ):
                continue
            if not (s["xy"] and z["xy"] and abs(s["xy"][1] - z["xy"][1]) < 40):
                continue
            edits.append(
                {
                    "kind": "fragment",
                    "a": s["a"],
                    "b": s["b"],
                    "was": s["t"],
                    "now": z["t"],
                }
            )
            excluded.add(s["id"])
            break
    # Concurrent alternatives on one physical line. Never drop a growing suffix.
    for s in spans:
        if (
            s["role"] != "C"
            or not s["xy"]
            or s["id"] in excluded
            or s["b"] - s["a"] > 450
            or len(norm(s["t"])) < 3
        ):
            continue
        for z in spans:
            if (
                z["role"] != "C"
                or z["id"] in excluded
                or not z["xy"]
                or z["a"] > s["a"]
                or z["b"] < s["b"]
            ):
                continue
            if (
                z["b"] - z["a"] <= s["b"] - s["a"]
                or max(abs(u - v) for u, v in zip(z["xy"], s["xy"])) > 20
            ):
                continue
            if len(norm(s["t"])) != len(norm(z["t"])) or sim(s["t"], z["t"]) < 0.79:
                continue
            votes = Counter()
            for _, boxes in nearby(evidence, z["a"] - 650, z["b"] + 150):
                for (l, t, r, b), text, p in boxes:
                    if (
                        abs((l + r) / 2 - z["xy"][0]) < 36
                        and abs((t + b) / 2 - z["xy"][1]) < 25
                        and p > 0.8
                    ):
                        votes[norm(text)] += 1
            short, long = votes[norm(s["t"])], votes[norm(z["t"])]
            family = sum(
                n
                for text, n in votes.items()
                if len(text) == len(norm(z["t"]))
                and min(sim(text, w["t"]) for w in (s, z)) > 0.78
            )
            if max(short, long) < 2 and not (
                family >= 5 and z["b"] - z["a"] > 4 * (s["b"] - s["a"])
            ):
                continue
            winner = s["t"] if short > long and short >= 3 else z["t"]
            edits.append(
                {
                    "kind": "alias",
                    "a": z["a"],
                    "b": z["b"],
                    "was": [z["t"], s["t"]],
                    "now": winner,
                    "votes": [long, short],
                }
            )
            z["t"] = winner
            excluded.add(s["id"])
            break
    return [s for s in spans if s["id"] not in excluded], edits


def simultaneous(evidence, x, y, lo, hi):
    # Protect two distinct printed lines visible together within the overlap.
    if norm(x["t"]) == norm(y["t"]):
        return False
    if not x["xy"] or not y["xy"]:
        return False
    for t, bs in nearby(evidence, lo, hi):

        def seen(z, bs=bs):
            _a, b = z["xy"]
            return norm(z["t"]) in norm(
                "".join(
                    w for box, w, p in sorted(bs) if abs((box[1] + box[3]) / 2 - b) < 30
                )
            )

        if seen(x) and seen(y):
            return True
        if any(
            abs((box[1] + box[3]) / 2 - x["xy"][1]) < 32
            and abs((box[0] + box[2]) / 2 - x["xy"][0]) < max(95, (box[2] - box[0]) / 2)
            for box, w, p in bs
            if p > 0.4
        ):
            return True
    # No sample is not proof of absence.
    return not nearby(evidence, lo, hi)


def align(evidence, spans):
    # Work only within occupied intervals. One tick for a small cluster of edges;
    # never erase an independent line, extend into a blank, or displace >149 ms.
    edge = defaultdict(list)
    for z in spans:
        for f in ["a", "b"]:
            edge[z[f]].append((z, f))
            z[f + "0"] = z[f]
    times = sorted(edge)
    count = 0
    fixed = set()
    neighbors = []
    for j, t in enumerate(times):
        if not count:
            fixed.add(t)
        count += sum(1 if f == "a" else -1 for z, f in edge[t])
        if count:
            if j + 1 < len(times) and times[j + 1] - t < 300:
                neighbors.append((times[j + 1] - t, t, times[j + 1]))
        else:
            fixed.add(t)
    parts = {t: (t,) for t in times}
    for _, l, h in sorted(neighbors):
        pack = parts[l] + parts[h]
        if pack[-1] - pack[0] > 298:
            continue
        events = [(z, f) for x in pack for z, f in edge[x]]
        if len({z["id"] for z, f in events}) < len(events):
            continue
        lo = pack[-1] - 149
        hi = pack[0] + 149
        for t in pack:
            if t in fixed:
                lo = max(t, lo)
                hi = min(t, hi)
        weight = total = 0
        for z, f in events:
            length = min(500, z["b0"] - z["a0"])
            if f == "a":
                hi = min(hi, z["b"] - length)
            else:
                lo = max(lo, z["a"] + length)
            w = 2 if z["role"] == "D" else 1
            weight += w
            total += w * z[f + "0"]
        if lo > hi:
            continue
        if any(
            simultaneous(evidence, x, y, x["a0"], y["b0"])
            for x, f in events
            for y, g in events
            if f == "a" and g == "b" and y["b0"] - x["a0"] > 80
        ):
            continue
        when = max(lo, min(hi, round(total / weight)))
        if any((pack[0] > z[f + "0"] or pack[-1] < z[f + "0"]) for z, f in events):
            raise AssertionError
        left = bisect_left(times, pack[0])
        right = bisect_left(times, pack[-1])
        if left and when <= edge[times[left - 1]][0][0][edge[times[left - 1]][0][1]]:
            continue
        if (
            right + 1 < len(times)
            and when >= edge[times[right + 1]][0][0][edge[times[right + 1]][0][1]]
        ):
            continue
        for z, f in events:
            z[f] = when
        for t in pack:
            parts[t] = pack
    for z in spans:
        assert max(abs(z[f] - z[f + "0"]) for f in ("a", "b")) <= 149
        assert z["b"] - z["a"] >= min(500, z["b0"] - z["a0"])
    return spans


def dialogue_handoffs(evidence, spans):
    """Retire a stale audio tail at the next corroborated on-screen utterance.

    Unlike edge snapping this is asymmetric: never move a visible line, fill
    a gap, or shorten a caption. An overlap by itself isn't a turn change.
    """
    voices = evidence.tracks.get("voice", [])
    if not voices:
        return []
    by_text = defaultdict(list)
    for row in evidence.tracks.get("track", []):
        by_text[row["t"]].append(row)

    audio = []
    screen = defaultdict(list)
    for span in spans:
        if span["role"] != "D":
            continue
        # Upstream snaps by up to 125 ms. Match both original endpoints, not
        # just the string: the same words can be spoken several times.
        hits = [
            r for r in by_text[span["t"]]
            if abs(r["l"] - span["a0"]) <= 125 and abs(r["h"] - span["b0"]) <= 125
        ]
        if len(hits) != 1:
            continue
        row = hits[0]
        if row.get("source") == "screen" and row.get("n", 0) >= 2:
            screen[span["a"]].append(span)
        elif row.get("source") in {"audio", "voice", "recheck"} and row.get("speaker") and not span["xy"]:
            audio.append((span, row["speaker"]))

    starts = sorted(screen)
    edits = []
    for old, speaker in audio:
        end = old["b"]
        for cut in starts[bisect_left(starts, end - 700):bisect_left(starts, end)]:
            # Protect interjections and substantial simultaneous speech.
            if cut - old["a"] < max(600, 2 * (end - cut)):
                continue
            lines = [z for z in screen[cut] if z["b"] >= end + 250]
            if not lines:
                continue
            overlapping = [v for v in voices if v["l"] < end and v["h"] > cut and v.get("review") != "M"]
            if not overlapping or any(v.get("speaker") != speaker for v in overlapping):
                continue
            # A second recognition of the incoming dialogue must account for
            # the overlap. Accept a line within a multi-line screen utterance.
            if len(overlapping) != 1:
                continue
            voice = overlapping[0]
            if (not cut - 750 <= voice["l"] <= cut + 125 or voice["h"] < end
                    or voice["l"] <= old["a"] or voice.get("review") == "A"):
                continue
            spoken = norm(voice["t"])
            previous = norm(old["t"])
            if not spoken or not previous or previous in spoken or spoken in previous:
                continue
            match = next((z for z in lines if len(norm(z["t"])) >= 3 and
                          (norm(z["t"]) in spoken or sim(z["t"], spoken) >= .8)), None)
            if match is None:
                continue
            old["b"] = cut
            edits.append({"kind": "dialogue_handoff", "id": old["id"], "next_id": match["id"],
                          "was": end, "now": cut, "speaker": speaker, "voice_start": voice["l"]})
            break
    return edits


def states(spans):
    by = defaultdict(list)
    for s in spans:
        by[s["a"]].append(s)
        by[s["b"]]
    live = []
    for a, b in zip(sorted(by), sorted(by)[1:]):
        live = [z for z in live if z["b"] > a] + by[a]
        if live:
            yield a, b, live
