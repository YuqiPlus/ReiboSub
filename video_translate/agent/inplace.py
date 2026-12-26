"""Agent route for automatic, video-only Korean → Simplified Chinese ASS."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

from video_translate.ocr4.runner import raw_stages
from video_translate.project_manifest import infer_project_manifest


def local_video(app, url):
    # Match the exact platform + video + part. Never fall back to a similar
    # title, read a task's subtitle list, or import a past translation.
    if app.DOWNLOAD_DIR.is_dir():
        for folder in app.DOWNLOAD_DIR.iterdir():
            if folder.is_dir() and not folder.is_symlink() and folder.name != "debug":
                info = infer_project_manifest(folder)
                if info.get("normalized_url") == url:
                    path = app._project_video_path(folder, info.get("primary_video"))
                    if path:
                        return Path(path)
    return None


def commands(video, root):
    raw = {cmd[3].rsplit(".", 1)[-1]: (label, cmd) for label, cmd in raw_stages(video, root)}
    py = [sys.executable, "-u", "-m"]
    engine = [*py, "video_translate.subtitle.inplace.independent"]
    yield "定位台标、独立 OCR 追踪", [*raw["scan"][1], "--mask-logos"], ["raw.jsonl", "raw.overlays.json"]
    for name in ("turns", "overlap"):
        label, args = raw[name]
        yield label, args, [Path(args[-1]).name]
    yield "ASR 3.10 整片对白", [*engine, "asr", str(video)], [
        "asr310/source.asr310.srt", "raw.q.json", "raw.wh.json"]
    yield "整合词级和画面证据", [
        *py, "video_translate.hybrid1", "--raw", str(root / "raw"), "--out", str(root / "draft"),
        "--screen-only", "--allow-empty-screen"], ["draft/result/tracks.json"]
    yield "视觉巡检、核对原声和画面角色", [*engine, "source", str(video)], [
        "korean/source.ko.srt", "korean/evidence.json"]
    yield "按审核术语翻译画面", [*engine, "screen", str(video)], ["inplace/reviewed-screen.json"]
    yield "联合纠错、补齐对白与原位组版", [*engine, "finish", str(video)], [
        "result/positioned.zh.ass", "result/coverage.json", "result/positions.json"]


def pending_reviews(root):
    folder = root / "review/human"
    pending = folder / "pending.json"
    if not pending.is_file():
        return []
    return [p for p in json.loads(pending.read_bytes())["items"]
            if not (folder / (p["token"] + ".json")).exists()]


def ask(app, session, items):
    item = items[0]
    a, b = item["ms"]
    app._agent_wait(session.id, "inplace_review", dict(
        kind="inplace_review", title=f"第 {item['cue']} 条对白 · 还剩 {len(items)} 处",
        message=item["reason"] + "。只处理这句话，不会重新翻译整片。",
        item=item, video_path=session.result["input_video"], options=[],
        video_start=max(0, a/1000-1.5), video_end=b/1000+1.5))


def answer(session, app, payload):
    from video_translate.asr_review_web import write_json_atomic
    from video_translate.subtitle.inplace.recovery import decision

    if not app._session_task_is_current(session):
        raise ValueError("请在当前任务轮次处理疑点")
    generation = app._session_run_generation(session)
    root = app._task_yaml_path(session.result["task_id"]).parent / ".work" / f"inplace-{generation}"
    app._ensure_under_root(root)
    with app._LOCK:
        if session.status != "waiting" or session.payload.get("extraction_preference") != "inplace":
            raise ValueError("任务不在等待处理状态")
        if session.phase == "inplace_review" and payload.get("action") == "inplace_decision":
            items = pending_reviews(root)
            if not items or items[0]["token"] != payload.get("token"):
                raise ValueError("该疑点已处理，请刷新当前任务")
            choice = decision(items[0], payload.get("choice"), payload.get("text"))
            path = root / "review/human" / (choice["token"] + ".json")
            write_json_atomic(path, choice)
            session.logs.append(f"原位疑点 #{items[0]['cue']} · 已保存：{choice['choice']}")
            remaining = items[1:]
        elif session.phase in {"inplace_recovery", "inplace_recognition_recovery"} and payload.get("action") == "inplace_resume":
            remaining = []
        else:
            raise ValueError("请使用当前问题提供的操作")
        session.status = "running"
        session.question = {}
    if remaining:
        ask(app, session, remaining)
    else:
        app._run_agent_async(session.id, lambda s: run(s, app))
    return session


def generate(app, session, root, original, job_id, *, approved=False):
    from video_translate.asr_review_web import write_json_atomic
    from video_translate.llm_config import load_llm_task_config

    for key in ("video_analysis", "asr_correction"):
        cfg = load_llm_task_config(key)
        if not (cfg.api_key and cfg.base_url and cfg.model):
            raise ValueError("请先配置视觉与语音纠错模型")
    root.mkdir(parents=True, exist_ok=True)
    video = root / ("video" + original.suffix.lower())
    stamp = original.stat()
    source = {"path": str(original), "bytes": stamp.st_size, "mtime_ns": stamp.st_mtime_ns}
    marker = root / "input.json"
    if marker.exists() and json.loads(marker.read_bytes()) != source:
        raise ValueError("本轮视频已变动，请新建独立任务")
    if not marker.exists():
        write_json_atomic(marker, source)
    if not video.is_file() or video.stat().st_size != stamp.st_size:
        tmp = root / "staging-video"
        shutil.copyfile(original, tmp)
        tmp.replace(video)
    steps = list(commands(video, root))
    for index, (label, args, outputs) in enumerate(steps, 1):
        if args[4] == "screen" and not approved:
            evidence = json.loads((root / "korean/evidence.json").read_bytes())
            return {"source_srt": str(root / "korean/source.ko.srt"),
                    "source_kind": "ocr", "inplace_roles": evidence["counts"]}
        if session.status == "cancelled" or not app._session_task_is_current(session):
            raise RuntimeError("任务已中断或被新一轮替代")
        mark = root / f"step-{index}.done"
        if mark.is_file():
            if not all((root / rel).is_file() for rel in outputs):
                raise ValueError("本轮检查点缺失，请重新运行任务")
            continue
        env = dict(HF_HUB_OFFLINE="1", OMP_NUM_THREADS="3",
                   OPENBLAS_NUM_THREADS="1", PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"])
        if args[3].endswith((".turns", ".overlap")) or args[4] in {"asr", "finish"}:
            env["REIBOSUB_LOCAL_ASR_JOB"] = "1"
        title = f"{index}/{len(steps)} · {label}"
        app._agent_update_result(session.id, {"inplace_step": title})
        app._append_log(job_id, "原位翻译 · " + title)
        # Non-resumable single-stage tools require a new output. The costly
        # multimodal stages instead keep their own content-addressed caches.
        if index in (1, 2, 3, 5):
            for rel in (["draft"] if index == 5 else outputs):
                path = root / rel
                if path.exists():
                    path.rename(path.with_name(path.name + ".partial-" + uuid4().hex))
        if index != len(steps) or not (root / "result").is_dir():
            app._run_command(job_id, args, env_overrides=env)
        if args[4] == "finish":
            pending = pending_reviews(root)
            if pending:
                return {"inplace_pending": pending}
        if not all((root / rel).is_file() for rel in outputs):
            raise ValueError(f"{label} 未生成完整结果")
        mark.touch()
    ass = root / "result/positioned.zh.ass"
    rows = json.loads((ass.parent / "positions.json").read_bytes())
    shown = [r for r in rows if r["status"] != "original_print"]
    if not shown or sum(line.startswith("Dialogue:") for line in ass.read_text(encoding="utf-8-sig").splitlines()) != len(shown):
        raise ValueError("原位字幕与位置记录数量不一致")
    video.unlink()
    return {"inplace_ass": str(ass), "inplace_screen_count": sum(bool(r["box"]) for r in shown),
            "inplace_voice_count": sum(not r["box"] for r in shown),
            "inplace_sha256": hashlib.sha256(ass.read_bytes()).hexdigest()}


def publish(video, ass, run_id):
    suffix = f".zh.原位翻译2.6.独立白字80.{run_id}.ass"
    stem = video.stem.encode()[:255-len(suffix.encode())].decode(errors="ignore")
    dest = video.with_name(stem + suffix)
    data = ass.read_bytes()
    try:
        with dest.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        if dest.read_bytes() != data:
            raise
    return dest


def run(session, app):
    url = app.normalize_video_url(session.payload["url"])
    app._agent_update_result(session.id, {"extraction_preference": "inplace", "normalized_url": url})
    video = local_video(app, url)
    if not video:
        app._agent_set_phase(session.id, "autonomous_download")
        downloaded = app._wait_for_job(app.download_video_job({"url": url}), session_id=session.id)
        video = Path(downloaded["input_video"]).resolve(strict=True)
    app._ensure_under_root(video)
    app._ensure_web_readable(video)
    video.relative_to(app.DOWNLOAD_DIR.resolve())
    title = video.stem
    if not session.result.get("task_id"):
        task = app._ensure_agent_task(normalized_url=url, title=title, payload=session.payload,
                                      isolated_inplace_id=session.id)
        app._bind_session_to_task_run(session.id, task)
    task_id = session.result["task_id"]
    generation = app._session_run_generation(session)
    root = app._task_yaml_path(task_id).parent / ".work" / f"inplace-{generation}"
    app._ensure_under_root(root)
    workspace = root / "autonomous"
    context = dict(input_video=str(video), project_dir=str(video.parent), title=title,
                   autonomous_workspace=str(workspace))
    app._agent_update_result(session.id, context)
    if not app._update_task_stage(task_id, "probe", "done", expected_generation=generation, **context):
        raise RuntimeError("任务已被替代")
    from .autonomous import Runtime, glossary_approved
    runtime = Runtime(app, session)
    approved = glossary_approved(runtime.state)
    if not approved and runtime.state.get("glossary_review", {}).get("human_approved"):
        raise ValueError("原文或已审核术语快照已变更，不能继续使用旧授权")
    if approved:
        from video_translate.asr_review_web import write_json_atomic
        from video_translate.ocr_corrections import Memory, review_examples
        from video_translate.subtitle.inplace.source import bind_review
        review = runtime.state["glossary_review"]
        bind_review(root, Path(review["snapshot_path"]), review["sha256"])
        # The isolated worker uses file storage. Freeze the human examples in
        # the web process so retries never pick up edits from another session.
        history = root / "korean/ocr-examples.json"
        if not history.exists():
            records = Memory(app.ROOT).read()["records"].values()
            write_json_atomic(history, review_examples(records, "korean"))
        pending = pending_reviews(root)
        if pending:
            return ask(app, session, pending)
    elif runtime.state.get("pending_glossary"):
        path = runtime.state["glossary_review"]["path"]
        app._agent_prepare_glossary_candidates(session, path)
        app._agent_wait(session.id, "review_glossary", {
            "kind": "review_glossary", "title": "请审核 Glossary", "glossary_path": path,
            "message": "确认人名和固定译法后继续原位翻译。",
            "options": [{"action": "continue_after_glossary", "label": "我已审核，继续翻译"}]})
        return
    app._agent_set_phase(session.id, "autonomous_inplace" if approved else "inplace_recognition")
    job = app.start_job("原位翻译 2.6 · " + title[:65],
                        lambda job_id: generate(app, session, root, video, job_id, approved=approved))
    try:
        result = app._wait_for_job(job, session_id=session.id)
    except RuntimeError:
        if job.status != "failed" or session.status == "cancelled" or not app._session_task_is_current(session):
            raise
        lines = job.logs[-40:]
        stage = next((s for s in reversed(lines) if s.startswith("原位翻译 · ")),
                     session.result.get("inplace_step", "原位处理"))
        reason = "请在运行记录查看错误详情，处理后可继续。"
        if any("Unavailable review" in s or "模型服务" in s for s in lines):
            reason = "模型未返回可用结果，请检查模型配置、网络或额度后继续。"
        elif any("CUDA out of memory" in s for s in lines):
            reason = "显存不足，等显存释放后可继续。"
        app._agent_update_result(session.id, {"current_job_logs": lines, "translation_pending": False})
        app._agent_wait(session.id, "inplace_recovery" if approved else "inplace_recognition_recovery", dict(
            kind="inplace_recovery", title=f"{stage} · 进度已保存",
            message=reason + " 已完成的阶段和审核记录不会丢失。",
            options=[{"action":"inplace_resume","label":"从保存处继续"}]))
        return
    if session.status == "cancelled" or not app._session_task_is_current(session):
        return
    if not approved:
        app._agent_update_result(session.id, result)
        app._agent_generate_glossary_review(session, result["source_srt"])
        return
    if result.get("inplace_pending"):
        return ask(app, session, result["inplace_pending"])
    sidecar = publish(video, Path(result["inplace_ass"]), f"{task_id[-12:]}-{generation}")
    result.update(playback_ass=str(sidecar), delivery_mode="inplace", subtitle_saved=True,
                  subtitle_library_linked=True, **context)
    if app._update_task_stage(task_id, "translate", "done", current_stage="done",
                              expected_generation=generation, **result):
        app._agent_done(session.id, result)
