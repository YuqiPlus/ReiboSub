"""Hybrid 2.3 post-processing of a Korean SRT playback draft."""

import argparse
from pathlib import Path

from .denoise import denoise
from .evidence import Evidence
from .playback import baseline, load_srt, save


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--srt",
        type=Path,
        required=True,
        help="Non-overlapping playback draft, [caption] on separate lines",
    )
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument(
        "--raw", type=Path, help="OCR frame JSONL in 960x540 coordinates"
    )
    parser.add_argument("--tracks", type=Path, help="OCR track locations")
    parser.add_argument(
        "--audit",
        type=Path,
        help="Visual region ledger, including surface descriptions",
    )
    parser.add_argument("--video", type=Path)
    parser.add_argument(
        "--review",
        action="store_true",
        help="Send selected frames to video_analysis for review",
    )
    parser.add_argument("--max-calls", type=int, default=30)
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error("Choose a new output directory")
    if args.review and not (
        args.raw and args.video and (args.tracks or args.audit) and args.max_calls > 0
    ):
        parser.error(
            "--review requires --video, --raw, --tracks or --audit, and a positive request budget"
        )
    evidence = Evidence.load(args.raw, args.tracks, args.audit)
    result = baseline(load_srt(args.srt), evidence)
    if args.review:
        from .vision import VisualReview

        review = VisualReview(args.video, args.max_calls)
        result = denoise(result, evidence, review)
        result["usage"] = {
            "calls": review.calls,
            "errors": review.errors,
            "skipped": review.skipped,
        }
        print("Review:", result["usage"])
    print("Filtered:", len(result.get("filtered", [])))
    save(args.out, result)
    print("Saved:", args.out)


if __name__ == "__main__":
    main()
