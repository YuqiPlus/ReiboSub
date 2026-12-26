"""Generate an independent in-place ASS from the raw Korean recognition artifacts."""

import argparse
import json
from pathlib import Path

from video_translate.hybrid23.evidence import Evidence
from video_translate.subtitle.positioned import render

from .audit import audit
from .finish import assemble
from .inventory import inventory
from .polish import polish
from .proof import proof
from .review import audio, glossary, resolve, tile_pairs
from .scan import scan
from .tiles import refine_tiles


def export(video, root, rows, *, outline_only=True, typography="classic", layout_chooser=None):
    if not rows:
        raise ValueError("No confirmed subtitles")
    text = render(
        rows,
        video,
        independent_masks=True,
        outline_only=outline_only,
        typography=typography,
        layout_chooser=layout_chooser,
    )
    if not all(
        0 <= r["start"] < r["end"] and 0 <= r["x"] <= 1920 and 0 <= r["y"] <= 1080
        for r in rows
    ):
        raise ValueError("Invalid ASS position or timing")
    with (root / "positions.json").open("x") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    with (root / "positioned.zh.ass").open("x", encoding="utf-8-sig") as f:
        f.write(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("video", "raw", "tracks", "qwen", "glossary", "destination"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=3)
    parser.add_argument(
        "--term-overrides", type=Path, help="JSON object of approved term corrections"
    )
    parser.add_argument(
        "--review",
        action="store_true",
        required=True,
        help="Send sampled frames and recognition text to the configured video model",
    )
    args = parser.parse_args()
    video, root = args.video, args.destination
    root.mkdir(parents=True, exist_ok=False)
    terms = glossary(
        args.glossary,
        json.loads(args.term_overrides.read_bytes()) if args.term_overrides else None,
    )
    spoken = list(
        audio(
            json.loads(args.tracks.read_bytes()),
            json.loads(args.qwen.read_bytes())["words"],
        )
    )
    scan(video, args.raw, root, args.workers)
    detected = inventory(
        json.loads((root / "inventory.json").read_bytes()), Evidence.load(args.raw)
    )
    rows = tile_pairs(detected) + spoken
    resolve(video, root, rows, terms, args.workers)
    audit(video, root, rows, terms, args.workers)
    refine_tiles(rows, root, video)
    ev = Evidence.load(args.raw)
    proof(video, root, rows, ev, terms, args.workers)
    (root / "proof.json").write_text(json.dumps(rows, ensure_ascii=False))
    combined = assemble(rows, root, video, ev, json.loads(args.tracks.read_bytes()))
    export(video, root, polish(video, root, combined, terms, args.workers))


if __name__ == "__main__":
    main()
