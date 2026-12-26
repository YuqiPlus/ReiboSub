"""Reflow an existing in-place edition without running recognition or translation."""

import argparse
from pathlib import Path

from .v2 import export, read, save, validate


def restore_print(rows, log, candidates):
    """Insert verified missing print into an existing edition, without retranslation."""
    from video_translate.hybrid23.evidence import norm
    from .proof import contained_print
    from .review import accepted

    entries = {e["item"]["id"]: e for e in log["utterances"]}
    restored = []
    sid = max((s.get("sid", 0) for s in rows), default=0)
    for p in candidates:
        if (
            not p.get("ocr_witnesses")
            or p["verdict"][0] == "drop"
            or p.get("visual_check", {}).get("action") != "keep"
            or contained_print(p, rows)
        ):
            continue
        (cue,) = accepted([dict(p, ko=p["verdict"][2] or p["ko"])])
        sid += 1
        cue.update(sid=sid, text=cue["text"].replace("|", "").strip())
        rows.append(cue)
        restored.append(cue)
    log["restored_print"] = [p["sid"] for p in restored]
    for cue in restored:
        if cue["role"] != "dialogue":
            continue
        a, b = cue["start"], cue["end"]
        # Only hand over a complete, ordered match. Do not absorb a second
        # speaker or reduce a remark merely because it shares a few words.
        spoken = sorted(
            [
                s
                for s in rows
                if not s["box"] and min(b, s["end"]) - max(a, s["start"]) >= 350
            ],
            key=lambda s: s["start"],
        )
        if not spoken or any(
            entries[s["cues"][0]].get("partition")
            or "\n" in entries[s["cues"][0]]["item"]["ko"]
            or s["end"] > b + 250
            for s in spoken
        ):
            continue
        text = norm(cue["ko"])
        if len(text) < 5:
            continue
        # A second ASR can corroborate an omitted particle, not a missing phrase.
        variants = {""}
        for s in spoken:
            raw = norm(s["ko"])
            item = entries[s["cues"][0]]["item"]
            forms = {raw, raw.removeprefix("이제") or raw}
            for key in ("q", "wh"):
                alt = norm(item.get(key, ""))
                if alt and any(
                    raw[:i] + raw[i + 1 :] == alt
                    for i, c in enumerate(raw)
                    if c in "을를"
                ):
                    forms.add(alt)
            variants = {
                prefix + v
                for prefix in variants
                for v in forms
                if text.startswith(prefix + v)
            }
        if text not in variants:
            continue
        for s in spoken:
            entry = entries[s["cues"][0]]
            entry["screen_handoff"] = {
                "sid": cue["sid"],
                "original_ms": [s["start"], s["end"]],
            }
            if a - s["start"] >= 700:
                s["end"] = a
            else:
                entry["action"] = "covered"
                rows.remove(s)
    rows.sort(key=lambda s: s["start"])


def reflow(video, previous, destination, *, recovered=None, typography="classic"):
    if destination.exists():
        raise FileExistsError(destination)
    source = previous / "context.json"
    if not source.is_file():
        source = previous.parent / "context.json"
    context = read(source)
    if str(video.resolve(strict=True)) != context["video"]:
        raise ValueError("Source video mismatch")
    rows = read(previous / "positions.json")
    log = read(previous / "coverage.json")
    validate(rows, log)
    if recovered is not None:
        restore_print(rows, log, read(recovered))
        validate(rows, log)
    for row in rows:
        for key in (
            "x",
            "y",
            "rect",
            "ink",
            "size",
            "display",
            "mask",
            "plate",
            "palette",
        ):
            row.pop(key, None)
    destination.mkdir(parents=True)
    export(video, destination, rows, typography=typography)
    validate(rows, log)
    save(destination / "coverage.json", log)
    save(destination / "context.json", context)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "previous", "destination"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--recovered", type=Path, help="Verified OCR-only candidates from proof"
    )
    parser.add_argument(
        "--typography", choices=("classic", "fit", "accent"), default="classic"
    )
    args = parser.parse_args()
    reflow(
        args.video,
        args.previous,
        args.destination,
        recovered=args.recovered,
        typography=args.typography,
    )
