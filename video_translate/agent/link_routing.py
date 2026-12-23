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
TOOLS = {"check_dialogue", "manual_ko", "anchor_ocr", "ocr4", "hybrid23"}


def enabled(s):
    return (
        s.get("link_routing_version") == VERSION
        and (screen_source_policy.enabled(s) or s.get("extraction_preference") == "speech")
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


def use_asr310(s):
    return (
        enabled(s)
        and s.get("korean_voice_pipeline") == "asr310"
        and s.get("language") == "korean"
        and (s.get("extraction_preference") == "speech" or
             screen_source_policy.assessment(s)["status"] == "not_seen_in_samples")
    )


def manual_candidate(s):
    """An author track is a source, not an instruction to OCR the same dialogue."""
    return (enabled(s) and s.get("extraction_preference", "auto") == "auto"
            and decisions.video_ready(s) and not target_route(s)
            and not any(s.get(k) for k in ("sources", "selected", "manual_ko_source", "glossary_review",
                                          "translated", "ocr_raw", "ocr_refined"))
            and not s.get("counts", {}).get("manual_ko")
            and any(caption_language(t["lang"]).split("-")[0] == "ko" for t in anchors(s)))


def active(s):
    if not enabled(s) or s.get("translated") or s.get("glossary_review") or s.get("selected"):
        return False
    duration = s.get("probe", {}).get("duration")
    return (
        isinstance(duration, (float, int))
        and 0 < duration <= 3600
        and decisions.video_ready(s)
        and (s.get("extraction_preference") == "speech" or screen_source_policy.assessment(s)["surveyed"])
    )


def screen_tool(s):
    if s.get("language") == "korean" and manual_candidate(s):
        return "manual_ko"
    if s.get("manual_ko_source"):
        return None
    # Four frames with only labels do not rule out verbatim dialogue later on.
    # Keep the voice-first route available if the full Hybrid pass is unavailable.
    if s.get("extraction_preference") == "screen" or (
        s.get("extraction_preference") == "auto" and screen_supplement.enabled(s)
        and not any(v["kind"] == "asr" for v in s.get("sources", {}).values())
    ):
        if (active(s) and s.get("language") == "korean" and not s.get("ocr_refined")
                and not s.get("ocr_raw") and not s.get("counts", {}).get("hybrid23")
                and screen_source_policy.assessment(s)["status"] != "unknown"
                and not screen_source_policy.role_review_pending(s)):
            return "hybrid23"
        return None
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
    if any(t["lang"].lower().startswith("en") for t in anchors(s)) and not counts.get("anchor_ocr"):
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
    if s.get("extraction_preference") == "speech":
        allowed["asr"] = bool(allowed.get("asr") and s.get("language") not in {None,"auto"}
                              and not any(r["kind"] == "asr" for r in s["sources"].values()))
        return
    if not active(s):
        return
    status = screen_source_policy.assessment(s)["status"]
    if status == "not_seen_in_samples" and s.get("language") == "korean" and s.get("extraction_preference") != "screen":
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
    if "manual_ko" in names:
        return action("manual_ko", "先检查韩语人工字幕，合格就直接使用；有英文人工字幕时按时间对齐供术语审核。")
    if "detect_language" in names and manual_candidate(s):
        return action("detect_language", "先核对音源语言，避免把人工翻译轨当作原声字幕。")
    manual = s.get("manual_ko_source")
    if manual and not s.get("selected") and "select_source" in names:
        return action("select_source", "韩语人工字幕通过检查，保留作者原文和时间轴。", source_id=manual)
    selected = s.get("sources", {}).get(s.get("selected"), {})
    if selected.get("pipeline") in {"ocr4", "hybrid23", "anchor_ko", "anchor_en", "asr310", "manual_ko"}:
        if "inspect" in names:
            return action("inspect", "检查本次提取的原文和时间轴。")
        if not target and "glossary" in names and not s["inspection"].get("issues"):
            return action("glossary", "准备术语表，请确认专名后再翻译。")
    if not active(s):
        return None
    if s.get("extraction_preference") == "speech":
        if "detect_language" in names:
            return action("detect_language", "仅语音：从原声判断语言。")
        for key, row in s["sources"].items():
            if row["kind"] == "asr" and "select_source" in names:
                return action("select_source", "仅使用原声识别的对白。", source_id=key)
        if "asr" in names:
            return action("asr", "仅语音：识别原声对白，不使用画面文字或外挂字幕。")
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
        if "hybrid23" in names:
            return action("hybrid23", "抽样仅见配字。分场景对照韩语原声，保留配字和未被画面覆盖的对白。")
        return None
    source = s.get("ocr_refined")
    if s.get("extraction_preference") == "screen" and "hybrid23" in names:
        return action("hybrid23", "仅内嵌：整片追踪画面对白与配字，原声仅辅助复核，不补口语。")
    if s.get("extraction_preference") == "screen" and not source:
        for tool in ("finalize_screen_ocr", "refine_screen_ocr", "ocr", "ocr_trial"):
            if tool in names and not s["counts"].get(tool):
                return action(tool, "仅内嵌：继续核对原画面，不用原声补句。",
                              **({"use_exclusion":False} if tool == "ocr_trial" else {}))
    if status == "not_seen_in_samples" and s.get("extraction_preference") != "screen":
        source = next((k for k, r in s["sources"].items() if r["kind"] == "asr"), None)
        if not source and "asr" in names:
            if use_asr310(s):
                return action("asr", "抽样未见内嵌对白，用韩语 ASR 3.10 交叉识别、复听抢话并校准时间轴。")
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
            "没有通过检查的韩语人工字幕，按英文人工参考轴提取韩语画面字幕。",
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


def download_reference(runtime, row):
    from video_translate.jobs.models import JobCancelled

    app, s = runtime.app, runtime.state
    lang = caption_language(row["lang"]).split("-")[0]
    try:
        result = runtime.job(app.download_subtitle_job(dict(
            url=runtime.session.payload["url"], title=s["probe"].get("title", ""),
            lang=row["lang"], kind="manual", output_dir=str(runtime.root / ("anchor-" + uuid4().hex)),
        )))
        path = Path(result["subtitle_path"]).resolve()
        app._ensure_under_root(path)
        cues = read_srt(path)
        duration = s["probe"]["duration"]
        report = assess(path, duration, lang)
        if (report["status"] != "passed" or report["last_end"] > duration+1
                or any(x.end > y.start + .02 for x, y in zip(cues, cues[1:]))):
            raise ValueError("参考轨时间或语言不合格")
        return path
    except JobCancelled:
        raise
    except (ValueError, RuntimeError, OSError, KeyError) as exc:
        current = app.get_agent_session(runtime.session.id)
        if not current or current.status == "cancelled":
            raise JobCancelled() from exc
        app._agent_log(runtime.session.id, f"人工轨 {lang} 未通过下载或验收。")
        return None


def manual_result(runtime):
    from video_translate.agent.mixed_source import overlay_only_ids
    from video_translate.jobs.models import JobCancelled
    from video_translate.subtitle.dual_reference import attach_english
    from video_translate.subtitle.srt import write_srt

    s = runtime.state
    tracks = {caption_language(t["lang"]).split("-")[0]: t for t in anchors(s)}
    original = download_reference(runtime, tracks["ko"])
    if not original:
        s["route_fallback"] = "韩语人工字幕未通过检查，继续核查画面和语音。"
        return {"accepted": False, "reason": s["route_fallback"]}
    path = runtime.root / ("manual-" + uuid4().hex) / "manual.ko.srt"
    rows = read_srt(original)
    write_srt(rows, path)
    count = 0
    english = download_reference(runtime, tracks["en"]) if "en" in tracks else None
    if english:
        try:
            count = attach_english(path, english)
        except JobCancelled:
            raise
        except (OSError, ValueError, RuntimeError):
            runtime.app._agent_log(runtime.session.id, "未能对齐英文参考，保留已核验的韩语人工字幕。")
    info = runtime.add_source(path, "captions", pipeline="manual_ko", language="ko", manual=True,
                              mixed_provenance={"screen_cue_ids": overlay_only_ids(rows)},
                              track_id="manual:" + tracks["ko"]["lang"], original_srt=str(original),
                              english_srt=str(english) if english else "", english_matches=count)
    s["manual_ko_source"] = info["source_id"]
    return {**info, "accepted": True, "pipeline": "manual_ko", "english_matches": count}


def anchor_result(runtime):
    """Only the server selects a vetted track. Never accept a planner file path."""
    app, s = runtime.app, runtime.state
    for row in anchors(s):
        lang = caption_language(row["lang"]).split("-")[0]
        if lang != "en":
            continue
        anchor = download_reference(runtime, row)
        if not anchor:
            continue
        cues = read_srt(anchor)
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


def check_anchor_gaps(runtime, path, details):
    """A reliable manual clock is a starting point, not proof that every turn is visible."""
    from functools import partial
    from video_translate.hybrid23.__main__ import dialogue_reviewer
    from video_translate.hybrid23.dialogue import complete
    from video_translate.hybrid23.evidence import decompose
    from video_translate.hybrid23.playback import load_srt, save
    from video_translate.hybrid23.speech_timing import local_activity
    from video_translate.ocr4.runner import raw_stages

    work = runtime.root / ("anchor-coverage-" + uuid4().hex)
    work.mkdir()
    video = Path(runtime.state["media"])
    for label, command in raw_stages(video, work):
        if command[3].split(".")[-1] in {"speech", "turns"}:
            runtime.command("人工参考轴 · " + label, command,
                            {"REIBOSUB_LOCAL_ASR_JOB": "1", "HF_HUB_OFFLINE": "1"})
    def read(suffix):
        return json.loads((work / ("raw." + suffix + ".json")).read_bytes())
    wh, q = read("wh"), read("q")
    spans = decompose(load_srt(path))
    rows = [dict(a=s["a"], b=s["b"], role=s["role"], t=s["t"], ids=[s["id"]], order=s["id"])
            for s in spans]
    trace = complete(dict(spans=spans, rows=rows),
                     dict(wh=wh["words"], q=q["words"], turns=read("turns"), duration=wh["duration"]),
                     {}, review=dialogue_reviewer(work), activity=partial(local_activity, video))
    audit = trace["dialogue_audit"]
    (work / "coverage.json").write_text(json.dumps(audit, ensure_ascii=False), encoding="utf8")
    details = dict(details, dialogue_coverage=audit["counts"], original_srt=str(path),
                   coverage_path=str(work / "coverage.json"))
    if audit["counts"].get("added"):
        save(work / "checked", trace)
        path = work / "checked/play.ko.srt"
    return path, details


def run_tool(runtime, name):
    from video_translate.jobs.models import JobCancelled

    s, app = runtime.state, runtime.app
    if name == "manual_ko":
        return manual_result(runtime)
    try:
        if name == "check_dialogue":
            s["dialogue_check"] = check_dialogue(runtime)
            app._agent_update_result(runtime.session.id, {"dialogue_check": s["dialogue_check"]})
            return s["dialogue_check"]
        if name == "anchor_ocr":
            path, details = anchor_result(runtime)
            if runtime.session.payload.get("extraction_preference") == "auto":
                try:
                    path, details = check_anchor_gaps(runtime, path, details)
                except JobCancelled:
                    raise
                except (OSError, RuntimeError, ValueError, KeyError, ImportError) as exc:
                    details["coverage_unavailable"] = type(exc).__name__
                    app._agent_log(runtime.session.id, "原声补漏未完成，保留通过验收的人工参考轴和 OCR 原稿。")
        elif name == "hybrid23":
            from video_translate.hybrid23.runner import launch

            payload = {
                "input_video": s["media"],
                "source_language": "korean",
                "screen_role_review": s.get("screen_role_review", {}),
                "screen_only": s.get("extraction_preference") == "screen",
                "use_asr310": (s.get("korean_voice_pipeline") == "asr310"
                               and s.get("extraction_preference") != "screen"),
                "video_title": s.get("probe", {}).get("title") or "",
            }
            result = runtime.job(launch(payload, app))
            path = Path(result["play_srt"])
            details = {
                "pipeline": name,
                "play_srt": str(path),
                "trace": result["trace"],
                "speech_timing": result.get("speech_timing"),
                "review_coverage": result["review_coverage"],
            }
            if result.get("asr310_srt"):
                details.update(asr310_srt=result["asr310_srt"], screen_trace=result["screen_trace"],
                               dialogue_coverage=result["dialogue_coverage"])
        else:
            from video_translate.ocr4.runner import launch

            job = launch(
                {
                    "input_video": s["media"],
                    "source_language": "korean",
                    "llm_cleanup": True,
                    "scene_coverage": True,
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
            or (s.get("extraction_preference") != "screen" and not any(ko(c.text) for c in rows))
        ):
            raise ValueError("原文文件未通过检查")
        if name == "hybrid23":
            from video_translate.agent.mixed_source import overlay_only_ids

            overlays = overlay_only_ids(rows)
            if len(overlays) == len(rows) and not payload["screen_only"]:
                raise ValueError("仅有配字，未检出有效对白")
            details["mixed_provenance"] = {"screen_cue_ids": overlays}
        elif name in {"ocr4", "anchor_ocr"}:
            from video_translate.agent.mixed_source import overlay_only_ids

            details["mixed_provenance"] = {"screen_cue_ids": overlay_only_ids(rows)}
    except JobCancelled:
        raise
    except (RuntimeError, ValueError, OSError, KeyError) as exc:
        if name == "hybrid23":
            current = app.get_agent_session(runtime.session.id)
            if not current or current.status == "cancelled":
                raise JobCancelled() from exc
            if s.get("extraction_preference") == "screen":
                s["route_fallback"] = "仅内嵌字幕未生成可用底本，改用 OCR 3.0 检查画面，不会转为语音。"
                raise ValueError(s["route_fallback"]) from None
        s["route_fallback"] = {
            "anchor_ocr": "人工参考轨不可用，改为对照画面与原声。",
            "check_dialogue": "抽样听写不可用，改用 OCR 3.0。",
            "ocr4": "OCR 4.0 未生成有效原文，转用 OCR 3.0。",
            "hybrid23": "Hybrid 2.3 未生成有效原文，转用 OCR 3.0 分场景核查画面与声音。",
        }[name]
        if name == "hybrid23":
            s["dialogue_check"] = {
                **s.get("dialogue_check", {}),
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
