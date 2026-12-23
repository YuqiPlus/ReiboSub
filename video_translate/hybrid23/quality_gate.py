"""Do not mistake an unavailable OCR review for a linguistic uncertainty."""
import json
from pathlib import Path
from uuid import uuid4


def resume(source, media):
    from .caption_review import audit
    from .content_review import review_content
    from .evidence import Evidence
    from .playback import save, render
    from .vision import VisualReview

    path = Path(source["trace"])
    root = path.parent.parent
    prior = json.loads(path.read_bytes())
    if render(prior)["play.ko.srt"].encode() != Path(source["path"]).read_bytes():
        raise ValueError("Source no longer matches the review checkpoint")
    ev = Evidence.load(root/"raw.jsonl", root/"draft/result/tracks.json")
    speech = json.loads(Path(source["speech_timing"]).read_bytes())
    reviewer = VisualReview(Path(media), None, checkpoint=root/"review-checkpoints")
    # Apply to the immutable input, not to a half-written result. The provider
    # cache is keyed by the entire request (including images, context and model).
    failed_scan = prior["source_quality"].get("failed_batches")
    result = audit(prior, ev, speech, reviewer, resume=not failed_scan)
    result = review_content(result, ev, reviewer)
    quality = result["source_quality"]
    usage = dict(prior.get("usage", {}), source_quality=quality,
                 resume_calls=reviewer.calls, resume_errors=reviewer.errors,
                 resume_reused=reviewer.reused)
    result.update(usage=usage, parent_trace=str(path))
    if not quality["complete"]:
        return None
    folder = root / ("result-review-" + uuid4().hex[:12])
    save(folder, result)
    return dict(source, path=str(folder/"play.ko.srt"), play_srt=str(folder/"play.ko.srt"),
                review_coverage=usage, trace=str(folder/"trace.json"))


def ensure_ready(runtime):
    state = runtime.state
    source = state.get("sources", {}).get(state.get("selected"), {})
    quality = source.get("review_coverage", {}).get("source_quality")
    if source.get("pipeline") != "hybrid23" or not quality:
        return
    if not quality.get("complete"):
        runtime.app._agent_log(runtime.session.id, "配字复核有漏项，复用识别结果和已完成的读图记录补查。")
        try:
            updated = resume(source, state["media"])
        except (ValueError, OSError, KeyError, RuntimeError, ImportError) as exc:
            runtime.app._agent_log(runtime.session.id, "配字复核恢复失败：" + type(exc).__name__)
            updated = None
        if not updated:
            runtime.fail_internal("caption_review_incomplete",
                "画面文字复核未完成，暂未生成术语表。OCR 和语音轴已保留，重试当前阶段可继续复核。")
            return
        from video_translate.agent.mixed_source import overlay_only_ids
        from video_translate.subtitle.srt import read_srt
        updated["mixed_provenance"] = dict(updated.get("mixed_provenance", {}),
            screen_cue_ids=overlay_only_ids(read_srt(updated["path"])))
        key = runtime.add_source(**updated)["source_id"]
        runtime.execute("select_source", {"source_id": key})
        runtime.execute("inspect", {})
        runtime.save()
        quality = updated["review_coverage"]["source_quality"]
    runtime.app._agent_update_result(runtime.session.id, {"caption_quality": quality})
