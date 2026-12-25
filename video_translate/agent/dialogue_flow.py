"""Reconcile solo speech with lingering OCR, without altering the translation master."""
from dataclasses import replace

from video_translate.hybrid23.role_ledger import bindings
from video_translate.utils.text import comparable_text as key

from .chinese_layout import is_caption
from .playback_review import _number
from .stable_lanes import lifetimes


def _ms(t):
    return round(t * 1000)


def reconcile(cues, trace, scenes, locked=(), *, roles=None):
    """Use clocks rather than cue IDs: a playback copy may have stitched cues."""
    roles = bindings(trace) if roles is None else roles
    checks = {c["id"]: c for c in trace.get("dialogue_audit", {}).get("checks", [])}
    runs = lifetimes(cues)
    lines = [c.text.splitlines() for c in cues]
    edits = []

    def find(text, a, b):
        matches = [r for r in runs if r["text"] == text
                   and r["start"] < b and r["end"] > a]
        return matches[0] if len(matches) == 1 else None

    def change(reason, start, end, old, new=""):
        trial = {}
        for i in range(start, end+1):
            if cues[i].index in locked or "\u2060" in cues[i].text:
                return
            active = [t for t in lines[i] if t in old]
            if not active or len(set(active)) != len(active):
                return
            other = [t for t in lines[i] if t not in old]
            if new:
                other.insert(lines[i].index(active[0]), new)
                other.sort(key=lambda t: not is_caption(t))
            if not other:
                return
            trial[i] = other
        for i, value in trial.items():
            lines[i] = value
        edits.append(dict(action=reason, start=_ms(cues[start].start), end=_ms(cues[end].end),
                          before=old, after=new))

    for g in scenes:
        v = g.get("vote") or {}
        if v.get("shared_view") is not False or not isinstance(v.get("lines"), list):
            continue
        votes = {z.get("id"): z for z in v["lines"] if isinstance(z, dict)
                 and 90 <= (_number(z.get("confidence")) or 0) <= 100}
        rows = {k: (src, ko, zh) for k, src, ko, zh in g["rows"]}
        if len(votes) != len(v["lines"]) or set(votes) != set(rows):
            continue
        states = g["states"]
        a, b = states[0][0], states[-1][1]
        voices = {who for _, _, _, turns in states for who in turns if who}
        notes = [k for k in rows if rows[k][0] == "screen" and votes[k].get("role") == "note"]
        for k, (src, ko, text) in rows.items():
            if src not in ("screen", "spoken"):
                continue
            active = [(l, h) for l, h, ids, _ in states if k in ids]
            if not active:
                continue
            lo, hi = active[0][0], active[-1][1]
            run = find(text, lo, hi)
            if not run:
                continue
            tracks = [r for r in trace["rows"] if not r.get("source") and r["t"] == ko
                      and r["a"] < hi and r["b"] > lo]
            if len(tracks) != 1:
                continue
            track, = tracks
            # An earlier pass may already have suppressed the opening
            # portion while the microphone line was displayed.
            if not -150 <= run["start"] - track["a"] <= 1000 or abs(track["b"]-run["end"]) > 150:
                continue
            bound = roles.get(track["order"])
            if k in notes and len(notes) >= 2 and bound is None and not votes[k].get("duplicate"):
                change("screen_notes", run["first"], run["last"], [text], f"[{text}]")
                continue
            if len(voices) != 1 or votes[k].get("role") != "say":
                continue
            check = checks.get(bound)
            if check and check.get("status") == "covered":
                # The spoken line has already been shown. Do not let the
                # original graphic's hold time masquerade as a second speaker.
                cut = next((i for i in range(run["first"]+1, run["last"]+1)
                            if _ms(cues[i].start) >= check["b"] - 60), None)
                if cut is None or check["b"]-run["start"] < 600:
                    continue
                t = _ms(cues[cut].start)
                if not (a <= t < b and t-check["b"] <= 750 and run["end"]-t >= 500):
                    continue
                if not any(source == "mic" and zh in lines[cut] and zh != text
                           for source, _, zh in rows.values()):
                    continue
                if not any(c.get("status") == "kept" and abs(c["a"]-t) <= 120
                           for c in checks.values()):
                    continue
                if any(l < run["end"] and h > t and (
                    (s.get("vote") or {}).get("shared_view") is True
                    or any(w not in voices for w in who))
                    for s in scenes for l, h, _, who in s["states"]):
                    continue
                change("spoken_tail", cut, run["last"], [text])
                # The first few words may have been transcribed separately
                # before the entire caption arrived. Fold only exact lead-ins.
                i = run["first"] - 1
                if i >= 0 and len(lines[i]) == 1 and _ms(cues[i].end) == run["start"]:
                    lead = lines[i][0]
                    if (2 <= len(lead) <= 5 and 0 <= text.find(lead) <= 2
                            and not lead.endswith(("?", "？", "！", "!"))
                            and not is_caption(lead) and _ms(cues[i].start) >= run["start"]-1200
                            and any(r.get("source") == "asr310" and r["b"] == run["start"]
                                    and key(r["t"]).startswith(key(ko)[:3]) and len(key(ko)) >= 6
                                    for r in trace["rows"])):
                        change("lead_in", i, i, [lead], text)
                continue
            if bound is not None or src == "spoken":
                continue
            # Require a visual duplicate link AND literal ordered coverage
            # of each translated fragment, not merely similar timestamps.
            refs = [j for j, (source, _, _) in rows.items() if source == "mic"
                    and votes[j].get("role") == "say"
                    and (votes[k].get("duplicate") == j or votes[j].get("duplicate") == k)]
            linked = [find(rows[j][2], a, b) for j in refs]
            if not linked or not all(linked):
                continue
            linked.sort(key=lambda r: r["start"])
            if len(linked) == 1:
                mic = linked[0]
                if (len(key(text)) >= 4 and key(text) in key(mic["text"])
                        and mic["start"] <= track["a"] < mic["end"] == run["start"]
                        and mic["end"]-mic["start"] >= 800 and run["end"] <= b):
                    change("repeated_screen", run["first"], run["last"], [text])
            elif len(linked) == 2:
                first, last = linked
                left, right = key(first["text"]), key(last["text"])
                if (left.startswith(("所以", "于是", "那么", "然后"))
                        and key(text).startswith(("因为", "多亏", "幸亏", "由于", "正因", "因此"))):
                    left = left[2:]
                if (first["end"] != last["start"] or not run["start"] < last["start"] < run["end"]
                        or min(len(left), len(right)) < 3 or left == right
                        or left + right not in key(text)
                        or run["start"]-first["start"] > 2000
                        or run["end"]-last["end"] > 800):
                    continue
                start, end = min(first["first"], run["first"]), max(last["last"], run["last"])
                change("complete_sentence", start, end, [first["text"], text, last["text"]], text)
    return [replace(c, text="\n".join(parts)) for c, parts in zip(cues, lines)], edits
