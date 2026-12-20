"""Evidence-based source choices for new autonomous link jobs, never old continuations."""

from __future__ import annotations

import json
import math
import os
import re
from difflib import SequenceMatcher
from pathlib import Path
from uuid import uuid4

from video_translate.agent import decisions, screen_source_policy, screen_supplement
from video_translate.agent.target_captions import assess
from video_translate.agent.target_captions import route as target_route
from video_translate.subtitle.srt import read_srt
from video_translate.video_source import caption_language

VERSION = 1
TOOLS = {"check_dialogue", "anchor_ocr", "ocr4", "hybrid23"}


def enabled(s):
    return (
        s.get("link_routing_version") == VERSION
        and screen_source_policy.enabled(s)
        and not s.get("segmented_experiment")
        and not s.get("execution_policy")
    )


def anchors(s):
    found = {}
    for row in s.get("captions", []):
        lang = row.get("lang", "")
        if (
            row.get("kind") != "manual"
            or not re.fullmatch(r"(?:ko|en)(?:-[a-z]{2})?", lang, re.I)
            or row.get("automatic")
            or row.get("is_translated")
        ):
            continue
        found.setdefault(caption_language(lang).split("-")[0], row)
    return [found[k] for k in ("ko", "en") if k in found]


def active(s):
    if not enabled(s) or s.get("translated") or s.get("glossary_review") or s.get("selected"):
        return False
    duration = s.get("probe", {}).get("duration")
    return (
        isinstance(duration, (float, int))
        and 0 < duration <= 3600
        and decisions.video_ready(s)
        and screen_source_policy.assessment(s)["surveyed"]
    )


def screen_tool(s):
    if (
        not active(s)
        or s.get("language") != "korean"
        or s.get("ocr_raw")
        or s.get("ocr_refined")
        or screen_source_policy.assessment(s)["status"] != "present"
        or s.get("screen_role_review", {}).get("screen_text_role") not in {"mixed", "dialogue"}
        or not s.get("trial", {}).get("accepted")
    ):
        return None
    counts = s.get("counts", {})
    if anchors(s) and not counts.get("anchor_ocr"):
        return "anchor_ocr"
    if not counts.get("check_dialogue"):
        return "check_dialogue"
    route = s.get("dialogue_check", {}).get("route")
    if route in {"ocr4", "hybrid23"} and not counts.get(route):
        return route
    return None


def filter_tools(s, allowed):
    choice = screen_tool(s)
    for name in TOOLS:
        allowed[name] = choice == name
    if enabled(s) and s.get("ocr_refined"):
        allowed["ocr"] = allowed["ocr_trial"] = False
    if not active(s):
        return
    status = screen_source_policy.assessment(s)["status"]
    if status == "not_seen_in_samples" and s.get("language") == "korean":
        allowed["ocr_trial"] = allowed["ocr"] = False
        allowed["select_source"] = any(r.get("kind") == "asr" for r in s["sources"].values())
    if choice or s.get("ocr_refined"):
        allowed["ocr"] = allowed["ocr_trial"] = False


def call(s, names):
    if not enabled(s) or s.get("translated") or s.get("glossary_review"):
        return None

    def action(tool, reason, **args):
        return {"tool": tool, "args": args, "reason": reason}

    target = target_route(s)
    if target and target["stage"] == "inspect" and "inspect_target" in names:
        return action(
            "inspect_target",
            "先验收已有目标语言人工字幕，避免重复翻译。",
            index=target["indexes"][0],
        )
    if target and "deliver_target" in names:
        return action("deliver_target", "现成目标字幕已通过检查，原样交付。")
    selected = s.get("sources", {}).get(s.get("selected"), {})
    if selected.get("pipeline") in {"ocr4", "hybrid23", "anchor_ko", "anchor_en"}:
        if "inspect" in names:
            return action("inspect", "检查本次提取的原文和时间轴。")
        if not target and "glossary" in names and not s["inspection"].get("issues"):
            return action("glossary", "准备术语表，请确认专名后再翻译。")
    if not active(s):
        return None
    status = screen_source_policy.assessment(s)["status"]
    if status == "unknown":
        return None
    if "detect_language" in names:
        return action("detect_language", "用原视频声音判断音源，不能把参考字幕语言当成音源。")
    if s.get("language") != "korean":
        return None
    if "review_screen_roles" in names:
        return action("review_screen_roles", "区分逐句对白、独立配字和场景文字。")
    if screen_supplement.enabled(s):
        return None
    source = s.get("ocr_refined")
    if status == "not_seen_in_samples":
        source = next((k for k, r in s["sources"].items() if r["kind"] == "asr"), None)
        if not source and "asr" in names:
            return action("asr", "跨段抽样未见内嵌对白，使用本地语音识别；平台自动字幕仅作参考。")
    if source and "select_source" in names and screen_source_policy.source_allowed(s, s["sources"][source]):
        return action(
            "select_source",
            "使用本次核验的原文，继续检查并准备人工术语审核。",
            source_id=source,
        )
    if status != "present" or s.get("ocr_raw") or source:
        return None
    if "ocr_trial" in names and not s.get("trial") and not s.get("counts", {}).get("ocr_trial"):
        return action("ocr_trial", "试读原帧，核对画面文字与可用参考轨。", use_exclusion=False)
    if "anchor_ocr" in names:
        return action(
            "anchor_ocr",
            "发现韩语或英语人工轨；检查轴和文字后按参考轴提取韩语画面字幕。",
        )
    if "check_dialogue" in names:
        return action("check_dialogue", "对照抽样原帧和同时段本地语音，判断对白是否基本对应。")
    if "ocr4" in names:
        return action(
            "ocr4",
            s["dialogue_check"]["reason"] + " 使用 OCR 4.0，画面原文优先、语音补漏。",
        )
    if "hybrid23" in names:
        return action(
            "hybrid23",
            s["dialogue_check"]["reason"] + " 使用 Hybrid 2.3 分别提取对白和画面配字，再去重、组轴和去噪。",
        )
    if "ocr" in names and not s.get("counts", {}).get("ocr"):
        return action(
            "ocr",
            s.get("route_fallback")
            or s.get("dialogue_check", {}).get("reason")
            or "使用 OCR 3.0 提取画面候选，按场景核查。",
        )
    return None


def ko(t):
    return "".join(re.findall("[가-힣]", t))


def similarity(screen, heard):
    text, audio = ko(screen), ko(heard)
    if len(text) < 2 or len(audio) < 2:
        return 0.0
    blocks = SequenceMatcher(None, text, audio, autojunk=False).get_matching_blocks()[:-1]
    if not blocks:
        return 0.0
    span = blocks[-1].b + blocks[-1].size - blocks[0].b
    return round(2 * sum(x.size for x in blocks) / (len(text) + span), 3)


def classify(state, audio):
    frames = state["trial"]["frames"]
    pairs = []
    for frame, heard in zip(frames, audio, strict=True):
        candidates = frame.get("protected_texts", frame.get("after", []))
        score = max((similarity(t, heard) for t in candidates if len(ko(t)) >= 3), default=0.0)
        pairs.append({"time": frame["time"], "speech": heard, "agreement": score})
    voiced = [p for p in pairs if len(ko(p["speech"])) >= 3]
    matched = sum(p["agreement"] >= 0.65 for p in voiced)
    role = state["screen_role_review"]["screen_text_role"]
    enough = matched >= 2 and matched * 3 >= len(voiced) * 2
    if enough:
        route = "ocr4"
    elif len(voiced) >= 2:
        route = "hybrid23"
    elif role == "mixed":
        route = "scene"
    else:
        route = "v3"
    reason = f"抽样有语音 {len(voiced)} 处，画面与口语相符 {matched} 处。"
    if route == "hybrid23":
        reason += "画面文字不能完整覆盖口语。"
    if route == "scene":
        reason += "按场景分别核实画面与声音。"
    if route == "v3":
        reason += "证据不足，使用 OCR 3.0 保留画面原文。"
    return dict(route=route, reason=reason, frames=pairs, matched=matched, voiced=len(voiced))


def compare_frames(runtime, frames):
    s, app = runtime.state, runtime.app
    target = runtime.root / f"dialogue-match-{uuid4().hex}.json"
    args = [
        app.PYTHON,
        "-u",
        "-m",
        "video_translate.ocr4.probe",
        s["media"],
        str(target),
        *[str(row["time"]) for row in frames],
    ]
    runtime.command(
        "自主 Agent：匹配画面与口语",
        args,
        env={
            "REIBOSUB_LOCAL_ASR_JOB": "1",
            "PATH": str(Path(app.PYTHON).parent) + os.pathsep + os.environ.get("PATH", ""),
        },
    )
    return json.loads(target.read_bytes())


def check_dialogue(runtime):
    from video_translate.agent.vision import trial_comparison

    s, app = runtime.state, runtime.app
    frames = list(s["trial"]["frames"])
    audio = compare_frames(runtime, frames)
    result = classify(s, audio)
    # Don't stop at a majority vote on a handful of frames. Mixed programmes
    # can have long stretches of literal dialogue between caption-only cuts.
    if (
        result["route"] == "ocr4"
        and result["matched"] == len(frames) >= 4
        and s["screen_role_review"]["screen_text_role"] == "dialogue"
    ):
        return result
    duration = s["probe"]["duration"]
    regions = screen_source_policy.protected_regions(s) or s.get("vision", {}).get("subtitle_regions", [])
    extra = []
    for i in range(8):
        t = duration * (i + 0.5) / 8
        if any(abs(t - f["time"]) < 3 for f in frames + extra):
            continue
        payload = {**runtime.ocr_params(), "time_seconds": t, "analyze_ocr": True}
        if hasattr(app, "_agent_ocr_preview_frame"):
            frame = app._agent_ocr_preview_frame(runtime.session.id, payload)
        else:
            frame = app.ocr_preview_frame(payload)
        extra.append(dict(time=frame["time_seconds"], **trial_comparison(frame, frame, regions)))
    if not extra:
        return result
    expanded = {**s, "trial": {"frames": frames + extra}}
    return classify(expanded, audio + compare_frames(runtime, extra))


def anchor_result(runtime):
    """Only the server selects a vetted track. Never accept a planner file path."""
    app, s = runtime.app, runtime.state
    for row in anchors(s):
        lang = caption_language(row["lang"]).split("-")[0]
        try:
            result = runtime.job(
                app.download_subtitle_job(
                    dict(
                        url=runtime.session.payload["url"],
                        title=s["probe"].get("title", ""),
                        lang=row["lang"],
                        kind="manual",
                        output_dir=str(runtime.root / ("anchor-" + uuid4().hex)),
                    )
                )
            )
            anchor = Path(result["subtitle_path"]).resolve()
            app._ensure_under_root(anchor)
            cues = read_srt(anchor)
            report = assess(anchor, s["probe"]["duration"], lang)
            if report["status"] != "passed" or any(x.end > y.start + 0.02 for x, y in zip(cues, cues[1:])):
                raise ValueError("参考轨时间或语言不合格")
        except (ValueError, RuntimeError, OSError, KeyError) as exc:
            from video_translate.jobs.models import JobCancelled

            if isinstance(exc, JobCancelled):
                raise
            current = app.get_agent_session(runtime.session.id)
            if not current or current.status == "cancelled":
                raise JobCancelled() from exc
            app._agent_log(runtime.session.id, f"人工轨 {lang} 未通过下载或验收，改查其他证据。")
            continue
        result = runtime.job(
            app.hybrid_anchor_ocr_job(
                {
                    **runtime.ocr_params(),
                    "anchor_srt": str(anchor),
                    "agent_anchor_language": lang,
                    "sample_fps": 2.0,
                    "ocr_window_seconds": 0.15,
                }
            )
        )
        path = Path(result["source_srt"])
        app._ensure_under_root(path.resolve())
        generated = read_srt(path)
        if len(generated) != len(cues) or any(
            abs(x.start - y.start) > 0.001 or abs(x.end - y.end) > 0.001 for x, y in zip(cues, generated)
        ):
            raise ValueError("参考轴与产物不一致")
        if any("英文参考：" in r.text or "OCR候选：" in r.text for r in generated):
            raise ValueError("原文仍含内部参考提示")
        return path, dict(
            pipeline="anchor_" + lang,
            anchor_srt=str(anchor),
            anchor_track="manual:" + row["lang"],
        )
    raise ValueError("无通过检查的人工参考轴")


def run_tool(runtime, name):
    from video_translate.jobs.models import JobCancelled

    s, app = runtime.state, runtime.app
    try:
        if name == "check_dialogue":
            s["dialogue_check"] = check_dialogue(runtime)
            app._agent_update_result(runtime.session.id, {"dialogue_check": s["dialogue_check"]})
            return s["dialogue_check"]
        if name == "anchor_ocr":
            path, details = anchor_result(runtime)
        elif name == "hybrid23":
            from video_translate.hybrid23.runner import launch

            payload = {
                "input_video": s["media"],
                "source_language": "korean",
                "screen_role_review": s["screen_role_review"],
            }
            result = runtime.job(launch(payload, app))
            path = Path(result["play_srt"])
            details = {
                "pipeline": name,
                "play_srt": str(path),
                "trace": result["trace"],
                "review_coverage": result["review_coverage"],
            }
        else:
            from video_translate.ocr4.runner import launch

            job = launch(
                {
                    "input_video": s["media"],
                    "source_language": "korean",
                    "llm_cleanup": True,
                },
                app,
            )
            result = runtime.job(job)
            path = Path(result["source_srt"])
            details = dict(
                pipeline="ocr4",
                dialogue_srt=result["dialogue_srt"],
                caption_srt=result["caption_srt"],
                play_srt=result["play_srt"],
                review_coverage=result["review_coverage"],
            )
            if not read_srt(Path(result["dialogue_srt"])):
                raise ValueError("未检出有效对白")
        app._ensure_under_root(path.resolve())
        rows = read_srt(path)
        if (
            not rows
            or any(
                not math.isfinite(c.end)
                or not 0 <= c.start < c.end
                or c.end > s["probe"]["duration"] + 1
                or not c.text.strip()
                for c in rows
            )
            or any(x.end > y.start + 0.02 for x, y in zip(rows, rows[1:]))
            or not any(ko(c.text) for c in rows)
        ):
            raise ValueError("原文文件未通过检查")
        if name == "hybrid23":
            from video_translate.agent.mixed_source import overlay_only_ids

            overlays = overlay_only_ids(rows)
            if len(overlays) == len(rows):
                raise ValueError("仅有配字，未检出有效对白")
            details["mixed_provenance"] = {"screen_cue_ids": overlays}
    except JobCancelled:
        raise
    except (RuntimeError, ValueError, OSError, KeyError) as exc:
        if name == "hybrid23":
            current = app.get_agent_session(runtime.session.id)
            if not current or current.status == "cancelled":
                raise JobCancelled() from exc
        s["route_fallback"] = {
            "anchor_ocr": "人工参考轨不可用，改为对照画面与原声。",
            "check_dialogue": "抽样听写不可用，改用 OCR 3.0。",
            "ocr4": "OCR 4.0 未生成有效原文，转用 OCR 3.0。",
            "hybrid23": "Hybrid 2.3 未生成有效原文，转用 OCR 3.0 分场景核查画面与声音。",
        }[name]
        if name == "hybrid23":
            s["dialogue_check"] = {
                **s["dialogue_check"],
                "route": "scene",
                "reason": s["route_fallback"],
            }
            app._agent_update_result(runtime.session.id, {"dialogue_check": s["dialogue_check"]})
        app._agent_log(runtime.session.id, f"{s['route_fallback']} ({type(exc).__name__})")
        raise ValueError(s["route_fallback"]) from None
    source = runtime.add_source(path, "ocr", **details)
    s["ocr_refined"] = source["source_id"]
    s.pop("route_fallback", None)
    return {**source, "pipeline": details["pipeline"]}


def korean_reference(anchor, folder):
    """Keep author timing. Preserve the Korean reference when OCR is partial or unrelated."""
    from dataclasses import replace

    from video_translate.subtitle.srt import write_srt

    rows = read_srt(anchor)
    evidence = json.loads((folder / "hybrid.debug.json").read_bytes())
    out = []
    for cue, record in zip(rows, evidence, strict=True):
        text = str(record.get("source_ocr") or "").strip()
        ref = ko(cue.text)
        same = bool(ref and ko(text) == ref)
        if (
            same
            and record.get("confidence", 0) >= 0.8
            and "[" not in cue.text
            and re.sub(r"\s", "", text) == re.sub(r"\s", "", cue.text)
        ):
            out.append(
                replace(
                    cue,
                    text=text if text.count(" ") >= cue.text.count(" ") else cue.text,
                )
            )
        else:
            out.append(cue)
    path = folder / "anchored.ko.srt"
    write_srt(out, path)
    return path
