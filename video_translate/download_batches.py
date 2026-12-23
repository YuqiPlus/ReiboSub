"""Batch downloads share the web job lifecycle but never start an Agent task."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path

from video_translate.jobs import JobCancelled
from video_translate.project_manifest import (
    VIDEO_EXTENSIONS, load_project_manifest, update_youtube_project_manifest,
)
from video_translate.subtitle.delivery import copy_delivery_file
from video_translate.video_source import video_id, video_title
from video_translate.youtube.batch_sources import MAX_ITEMS, QUALITIES, preview, single_url
from video_translate.youtube.filenames import filesystem_safe_title

_slot = threading.Lock()
_kind = 'download_batch'


def library_index(root):
    """Key by exact video and P, never by title or a thumbnail-only folder."""
    existing = {}
    if not root.is_dir():
        return existing
    for manifest in root.glob('*/project.yaml'):
        folder = manifest.parent
        if folder.is_symlink() or folder.name == 'debug':
            continue
        data = load_project_manifest(folder)
        link = data.get('normalized_url') or data.get('source_url')
        if not link or data.get('source_type') == 'local':
            continue
        try:
            url = single_url(link)
        except ValueError:
            continue
        candidates = [Path(data.get('primary_video') or ''), *folder.iterdir()]
        for path in candidates:
            if (path.parent == folder and path.suffix.lower() in VIDEO_EXTENSIONS
                    and not path.is_symlink() and path.is_file() and path.stat().st_size
                    and not path.name.startswith('.') and not path.stem.endswith('.part')):
                existing[url] = path
                break
    return existing


def _destination(root, title, url):
    # Keep room for format, subtitle and revision suffixes on UTF-8 filesystems.
    base = filesystem_safe_title(title).encode()[:180].decode('utf-8', 'ignore').rstrip(' .')
    for suffix in ('', f' [{video_id(url)}]', *[f' [{video_id(url)}-{i}]' for i in range(2, 10)]):
        folder = root / (base + suffix)
        if folder.is_symlink():
            continue
        if not folder.exists():
            folder.mkdir()
            return folder
        if folder.is_dir() and load_project_manifest(folder).get('normalized_url') == url:
            return folder
    raise ValueError('同名素材过多，未覆盖现有文件')


def publish(root, url, work, info, existing):
    """Publish only completed files. Work and library are on the same filesystem."""
    title = video_title(info.get('title') or video_id(url), url)
    if existing:
        video = existing
        folder = video.parent
        title = load_project_manifest(folder).get('title') or title
    else:
        source = work / info['video']
        if (not source.resolve().is_relative_to(work.resolve()) or source.suffix.lower() not in VIDEO_EXTENSIONS
                or not source.stat().st_size):
            raise ValueError('下载文件不完整')
        folder = _destination(root, title, url)
        video = folder / (folder.name + source.name.removeprefix('media'))
        # No cross-project fallback to "most recent file", no destructive replacements.
        os.link(source, video)
        update_youtube_project_manifest(video, source_url=url, title=title)
    if info.get('cover'):
        cover = copy_delivery_file(work / info['cover'], folder / (folder.name + '.jpg'), version='cover')
        update_youtube_project_manifest(video, source_url=url, title=title, thumbnail_path=cover)
    for lang in info['languages']:
        copy_delivery_file(work / f'manual.{lang}.srt', folder / f'{folder.name}.manual.{lang}.srt', version='author')
    return {'title': title, 'languages': info['languages'], 'project_dir': str(folder),
            'status': 'warning' if info['warnings'] else 'done', 'message': '；'.join(info['warnings'])}


def _download(web, job_id, row, settings):
    url, root = row['url'], web.DOWNLOAD_DIR
    root.mkdir(parents=True, exist_ok=True)
    existing = library_index(root).get(url)
    cover = settings['cover'] and not (existing and web._matching_project_thumbnail(existing.parent, existing.parent.name))
    if existing and not (settings['supplement'] and (cover or settings['subtitles'])):
        return {'status': 'skipped', 'message': '素材库已有视频'}
    with tempfile.TemporaryDirectory(dir=root, prefix='.batch-') as folder:
        work = Path(folder)
        args = web._module_command('video_translate.youtube.batch_item', url, work, '--quality', settings['quality'])
        if existing:
            args.append('--attachments-only')
        if cover:
            args.append('--cover')
        if settings['subtitles']:
            args.append('--subtitles')
        web._run_command(job_id, args)
        info = json.loads((work / 'download.json').read_text(encoding='utf-8'))
        with web._YOUTUBE_PROJECT_BIND_LOCK:
            _require_running(web.get_job(job_id))
            # A single-video download could have completed while we were fetching.
            now = library_index(root).get(url)
            if existing and now != existing:
                raise ValueError('原素材已变更，未写入附件')
            result = publish(root, url, work, info, now)
        if settings['subtitles'] and not result['languages'] and not result['message']:
            result['message'] = '没有可用的人工字幕'
        return result


def _require_running(job):
    if not job or job.status != 'running':
        raise JobCancelled()


def _progress(web, job, index, **changes):
    with web._LOCK:
        _require_running(job)
        items = job.result['items'].copy()
        items[index] = {**items[index], **changes}
        job.result = {**job.result, 'items': items}
        job.updated_at = time.time()


def _failure_hint(lines):
    # Don't surface signed media URLs, cookie paths or proxy credentials in the queue.
    detail = ' '.join(lines[-100:]).lower()
    if any(key in detail for key in ('unexpected_eof', 'ssl:', 'timed out', 'connection reset')):
        return '下载连接中断，请检查网络或代理后重试'
    if any(key in detail for key in ('sign in', 'login required', 'private video')):
        return '视频需要登录或当前账号无权访问'
    if 'requested format is not available' in detail:
        return '没有可用的匹配画质，请换一个画质'
    if 'no space left' in detail:
        return '磁盘空间不足'
    return '下载失败，请检查链接、网络或访问权限'


def _run(web, job_id, initial):
    job = web.get_job(job_id)
    with web._LOCK:
        _require_running(job)
        job.result = initial
    for i, row in enumerate(initial['items']):
        while True:
            _require_running(job)
            if job.result.get('paused'):
                time.sleep(.25)
                continue
            if not _slot.acquire(timeout=.25):
                continue
            try:
                if job.result.get('paused'):
                    continue
                _progress(web, job, i, status='running')
                first_log = len(job.logs)
                try:
                    result = _download(web, job_id, row, initial['settings'])
                except JobCancelled:
                    raise
                except Exception as exc:
                    web._append_log(job_id, f'batch_item_failed: {i + 1} ({type(exc).__name__})')
                    result = {'status': 'failed', 'message': _failure_hint(job.logs[first_log:])}
                _progress(web, job, i, **result)
                break
            finally:
                _slot.release()
    return {**job.result, 'paused': False}


def _start(web, payload):
    rows = payload.get('items')
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ITEMS:
        raise ValueError(f'请选中 1–{MAX_ITEMS} 个视频')
    quality = payload.get('quality', '1080p')
    if quality not in QUALITIES:
        raise ValueError('不支持该批量画质')
    settings = {'quality': quality, 'cover': payload.get('cover', True) is True,
                'subtitles': payload.get('subtitles') is True, 'supplement': payload.get('supplement') is True}
    items = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('无效的视频条目')
        url = str(row.get('url') or '')
        if not url.startswith(('https://www.youtube.com/watch?v=', 'https://www.bilibili.com/video/')) or single_url(url) != url:
            raise ValueError('请重新解析视频列表')
        items[url] = {'url': url, 'title': str(row.get('title') or video_id(url))[:300], 'status': 'queued'}
    initial = {'kind': _kind, 'items': list(items.values()), 'settings': settings, 'paused': False}
    job = web.start_job(f'批量下载 · {len(items)} 个视频', lambda key: _run(web, key, initial))
    return {'id': job.id}


def snapshot(web):
    with web._LOCK:
        jobs = sorted((j for j in web._JOBS.values() if j.result.get('kind') == _kind),
                      key=lambda j: j.created_at, reverse=True)
        return {'batches': [{'id': j.id, 'created_at': j.created_at, 'status': j.status, **j.result}
                            for i, j in enumerate(jobs) if i < 10 or j.status in ('running', 'cancel_requested')]}


def handle(web, action, payload):
    if action == 'preview':
        return preview(str(payload.get('text') or ''), proxy=web.DEFAULT_PROXY, existing=library_index(web.DOWNLOAD_DIR))
    if action == 'start':
        return _start(web, payload)
    job = web.get_job(str(payload.get('id') or ''))
    if not job or job.result.get('kind') != _kind:
        raise ValueError('未找到该下载批次')
    if action == 'cancel':
        web.cancel_job(job.id)
    elif action in ('pause', 'resume'):
        with web._LOCK:
            if job.status != 'running':
                raise ValueError('该批次已经结束')
            job.result = {**job.result, 'paused': action == 'pause'}
    elif action == 'retry' and job.status in ('done', 'failed', 'cancelled'):
        pending = [row for row in job.result['items'] if row['status'] not in ('done', 'skipped')]
        if not pending:
            raise ValueError('没有需要重试的条目')
        return _start(web, {**job.result['settings'], 'items': pending, 'supplement': True})
    else:
        raise ValueError('当前不能执行该操作')
    return {'id': job.id}
