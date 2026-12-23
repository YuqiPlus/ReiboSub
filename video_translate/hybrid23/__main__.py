"""Hybrid 2.3 post-processing of a Korean SRT playback draft."""

import argparse
import json
from functools import partial
from pathlib import Path

from .denoise import denoise
from .content_review import review_content
from .evidence import Evidence
from .playback import baseline, load_srt, save
from .speech_timing import local_activity


def dialogue_reviewer(out):
    def review(prompt, batch):
        from scripts.asr_review_agent import llm_json

        return llm_json(out, f"dialogue-{batch[0]['id']}", "ocr_source_refinement",
                        prompt, {"candidates": batch})
    return review


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--srt",
        type=Path,
        help="Non-overlapping playback draft, [caption] on separate lines",
    )
    source.add_argument("--recheck-trace", type=Path,
                        help="Recheck finished Hybrid tracks without rerunning OCR, ASR or dialogue assembly")
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument(
        "--raw", type=Path, help="OCR frame JSONL in 960x540 coordinates"
    )
    parser.add_argument("--tracks", type=Path, help="OCR track locations")
    parser.add_argument("--overlays", type=Path, help="Fixed text anchors from the unmasked probes")
    parser.add_argument("--speech", type=Path, help="Hybrid speech.json with aligned word and speaker times")
    parser.add_argument(
        "--audit",
        type=Path,
        help="Visual region ledger, including surface descriptions",
    )
    parser.add_argument("--video", type=Path)
    parser.add_argument("--screen-only", action="store_true")
    parser.add_argument("--scene-coverage", action="store_true")
    parser.add_argument(
        "--review",
        action="store_true",
        help="Review selected frames and, with --speech, missing dialogue text",
    )
    parser.add_argument("--max-calls", type=int,
                        help="Optional hard cap across review stages (default: adapt to duration and evidence)")
    parser.add_argument("--resume-budget", action="store_true",
                        help="Only complete previously budget-limited role candidates in --recheck-trace")
    parser.add_argument("--review-roles", action="store_true",
                        help="With --review, audit the assembled Korean text and verify suspect labels")
    parser.add_argument("--recheck-content", action="store_true",
                        help="Only re-read retained captions in an existing trace, without redoing role checks")
    parser.add_argument("--all-captions", action="store_true",
                        help="Include even stable OCR captions in visual text verification")
    args = parser.parse_args(argv)
    if args.out.exists():
        parser.error("Choose a new output directory")
    if args.recheck_trace and not (args.review and args.review_roles):
        parser.error("--recheck-trace requires --review --review-roles")
    if args.resume_budget and not args.recheck_trace:
        parser.error("--resume-budget requires --recheck-trace")
    if args.recheck_content and (not args.recheck_trace or args.resume_budget):
        parser.error("--recheck-content requires a trace and cannot resume a role budget")
    if args.all_captions and (not args.review_roles or not args.review or args.resume_budget):
        parser.error("--all-captions requires --review --review-roles without --resume-budget")
    if args.max_calls is not None and args.max_calls <= 0:
        parser.error("--max-calls must be positive")
    if args.review and not (
        args.raw and args.video and (args.tracks or args.audit or args.recheck_trace)
    ):
        parser.error(
            "--review requires --video, --raw and --tracks, --audit or --recheck-trace"
        )
    evidence = Evidence.load(args.raw, args.tracks, args.audit, args.overlays)
    if args.speech and not ((args.tracks or args.recheck_trace) and args.video and args.video.is_file()):
        parser.error("--speech requires --tracks and --video from the same source")
    speech = json.loads(args.speech.read_bytes()) if args.speech else None
    if args.recheck_trace:
        from .caption_review import audit
        from .vision import VisualReview

        prior = json.loads(args.recheck_trace.read_bytes())
        review = VisualReview(args.video, args.max_calls, checkpoint=args.out.parent / "review-checkpoints")
        result = prior if args.recheck_content else audit(prior, evidence, speech, review, resume=args.resume_budget)
        if not args.resume_budget:
            result = review_content(result, evidence, review, full=args.all_captions)
            print("Visual text review:", result["content_audit"]["counts"])
        result["prior_usage"] = prior.get("usage", {})
        result["usage"] = dict(calls=review.calls, errors=review.errors, skipped=review.skipped,
                               allocations=getattr(review, "allocations", {}))
        save(args.out, result)
        if not args.recheck_content:
            print("Caption role review:", result["role_audit"]["counts"])
        return
    role_reserve = 0
    result = baseline(load_srt(args.srt), evidence, speech=None if args.screen_only else speech,
                      activity=partial(local_activity, args.video.resolve()) if speech else None)
    if speech:
        print("Speech boundaries adjusted:", sum(e["kind"] == "speech_timing" for e in result["edits"]))
    if args.review:
        from .vision import VisualReview

        limit = args.max_calls
        if limit is not None:
            reserved = min(2, limit // 10) if speech else 0
            if args.review_roles and any(s["role"] == "C" for s in result["spans"]):
                role_reserve = limit * 2 // 5
            limit -= reserved + role_reserve
        review = VisualReview(args.video, limit, checkpoint=args.out.parent / "review-checkpoints")
        result = denoise(result, evidence, review, speech=speech)
        result["usage"] = {
            "calls": review.calls,
            "errors": review.errors,
            "skipped": review.skipped,
            "allocations": review.allocations,
        }
        print("Review:", result["usage"])
        from .continuity import stabilize
        result = stabilize(result, evidence, args.video)
    if speech and not args.screen_only:
        from .dialogue import complete

        remaining = None if args.max_calls is None else max(
            0, args.max_calls - result.get("usage", {}).get("calls", 0) - role_reserve)
        result = complete(result, speech, evidence.tracks,
                          max_calls=remaining,
                          review=dialogue_reviewer(args.out.with_name(args.out.name + ".dialogue"))
                          if args.review else None,
                          activity=partial(local_activity, args.video.resolve()))
        if args.review:
            usage = result["usage"]
            usage["visual_calls"] = usage["calls"]
            usage["dialogue_calls"] = result["dialogue_audit"]["calls"]
            usage["calls"] += usage["dialogue_calls"]
        print("Dialogue coverage:", result["dialogue_audit"]["counts"])
    if args.review and args.review_roles:
        from .caption_review import audit

        usage = result["usage"]
        if args.max_calls is not None and not review.unavailable:
            review.limit = args.max_calls - usage.get("dialogue_calls", 0)
        result = audit(result, evidence, speech, review)
        if args.screen_only or args.scene_coverage:
            from .denoise import local_overlays
            result = local_overlays(result, evidence, review)
        result = review_content(result, evidence, review, full=args.all_captions)
        print("Visual text review:", result["content_audit"]["counts"])
        print("Caption quality:", result["source_quality"])
        usage.update(source_quality=result["source_quality"], failures=review.failures,
                     reused=review.reused)
        usage.update(calls=review.calls + usage.get("dialogue_calls", 0),
                     content_calls=result["content_audit"]["calls"],
                     role_calls=result["role_audit"]["calls"],
                     errors=review.errors, skipped=review.skipped)
        print("Caption role review:", result["role_audit"]["counts"])
    if args.scene_coverage and speech and not args.screen_only:
        from .dialogue import audit_playback

        check = dialogue_reviewer(args.out.with_name(args.out.name + ".coverage"))
        available = (None if args.max_calls is None else
                     max(0, args.max_calls - result.get("usage", {}).get("calls", 0)))
        result = audit_playback(result, evidence.tracks, speech, check if args.review else None,
                                max_calls=available)
        if args.review:
            result["usage"]["coverage_calls"] = result["scene_coverage"]["calls"]
            result["usage"]["calls"] += result["scene_coverage"]["calls"]
    print("Filtered:", len(result.get("filtered", [])))
    save(args.out, result)
    print("Saved:", args.out)


if __name__ == "__main__":
    main()
