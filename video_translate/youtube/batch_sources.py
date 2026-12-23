"""Read-only expansion for the batch UI. Never pass a playlist to the downloader."""
from __future__ import annotations

import json
import re
import shutil
from urllib.parse import parse_qs, urlparse

import yt_dlp

from video_translate.video_source import (
    _safe_http_url, normalize_video_url, platform_options, video_id, video_part, video_platform,
)

MAX_ITEMS = 500
QUALITIES = ('best', '2160p', '1440p', '1080p', '720p', '480p')


def single_url(value):
    url = normalize_video_url(value)
    if video_platform(url) == 'youtube' and not re.fullmatch(r'[\w-]{11}', video_id(url), re.ASCII):
        raise ValueError('YouTube 视频 ID 应为 11 位')
    return url


def collection_url(value):
    """Return a canonical URL, platform and whether to expand it."""
    if not value.startswith(('http://', 'https://')):
        if re.match(r'(?:(?:www|m|space)\.)?(?:youtube\.com|youtu\.be|bilibili\.com|b23\.tv)/', value):
            value = 'https://' + value
        elif value.startswith('@'):
            value = 'https://www.youtube.com/' + value
        else:
            value = single_url(value)
    parsed = _safe_http_url(value)
    query = parse_qs(parsed.query)
    path = parsed.path.rstrip('/')
    host = parsed.hostname or ''
    if host in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com', 'youtu.be'):
        playlist = query.get('list', [''])[0]
        if playlist:
            if not re.fullmatch('[a-zA-Z0-9_-]+', playlist):
                raise ValueError('播放列表 ID 无效')
            return 'https://www.youtube.com/playlist?list=' + playlist, 'youtube', True
        channel = re.fullmatch(r'/(@[\w.%\-]+|(?:channel|c|user)/[\w.%\-]+)(?:/(videos|shorts|streams))?', path)
        if channel and host != 'youtu.be':
            tab = channel[2] or 'videos'
            return f'https://www.youtube.com/{channel[1]}/{tab}', 'youtube', True
    if host == 'space.bilibili.com':
        match = re.fullmatch(r'/(\d+)/lists/(\d+)', path)
        if match:
            kind = 'series' if query.get('type') == ['series'] else 'season'
            return f'https://space.bilibili.com{path}?type={kind}', 'bilibili', True
        if re.fullmatch(r'/\d+/channel/(series|collection)detail', path) and query.get('sid', [''])[0].isdigit():
            return f'https://space.bilibili.com{path}?sid={query["sid"][0]}', 'bilibili', True
    if host in ('www.bilibili.com', 'bilibili.com') and re.fullmatch(r'/(?:list|medialist/play)/\d+', path):
        for key in ('sid', 'season_id'):
            if query.get(key, [''])[0].isdigit():
                return f'https://www.bilibili.com{path}?{key}={query[key][0]}', 'bilibili', True
        raise ValueError('请粘贴完整的 B 站合集链接')
    url = single_url(value)
    platform = video_platform(url)
    return url, platform, platform == 'bilibili' and 'p' not in query and video_part(url) == 1


def options(platform, proxy):
    opts = dict(skip_download=True, quiet=True, no_warnings=True, socket_timeout=20,
                retries=2, extractor_retries=1, ignore_no_formats_error=True)
    if shutil.which('node'):
        opts['js_runtimes'] = {'node': {}}
    origin = 'https://www.bilibili.com/' if platform == 'bilibili' else 'https://www.youtube.com/'
    opts.update(platform_options(origin, youtube_proxy=proxy))
    return opts


def _bili_rows(ydl, url, expand, limit):
    """Flat BiliBili entries often have no titles. Read the same public page data in bulk."""
    def fetch(endpoint):
        with ydl.urlopen('https://api.bilibili.com/x/' + endpoint) as response:
            doc = json.load(response)
        if doc.get('code') != 0 or not doc.get('data'):
            raise ValueError('无法读取 B 站视频信息')
        return doc['data']

    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    if parsed.path.startswith('/video/'):
        key = video_id(url)
        data = fetch('web-interface/view?' + (f'aid={key[2:]}' if key.startswith('av') else f'bvid={key}'))
        pages = data.get('pages') or []
        if not pages:
            raise ValueError('没有分 P 信息')
        for page in pages:
            n = int(page['page'])
            if not expand and n != video_part(url):
                continue
            link = url.split('?')[0] + (f'?p={n}' if n > 1 else '')
            title = str(data.get('title') or key)
            if len(pages) > 1:
                title += f" · P{n} {page.get('part') or ''}"
            yield {'url': link, 'title': title[:300], 'duration': int(page.get('duration') or 0), 'platform': 'bilibili'}
        return
    numbers = re.findall(r'\d+', parsed.path)
    mid = numbers[0]
    sid = (query.get('sid') or query.get('season_id') or numbers)[-1]
    series = 'seriesdetail' in parsed.path or query.get('type') == ['series'] or (
        'sid' in query and parsed.hostname == 'www.bilibili.com')
    for page in range(1, (limit // 30) + 2):
        data = fetch(f'series/archives?mid={mid}&series_id={sid}&pn={page}&ps=30' if series else
                     f'polymer/web-space/seasons_archives_list?mid={mid}&season_id={sid}&page_num={page}&page_size=30')
        for entry in data['archives']:
            yield {'url': single_url(entry['bvid']), 'title': str(entry.get('title') or entry['bvid'])[:300],
                   'duration': int(entry.get('duration') or 0), 'platform': 'bilibili'}
        if page * 30 >= data['page']['total'] or not data['archives']:
            break


def _entries(value, proxy, limit):
    url, platform, expand = collection_url(value)
    opts = options(platform, proxy)
    opts.update(noplaylist=not expand, extract_flat='in_playlist', playlistend=limit + 1,
                lazy_playlist=True, ignoreerrors='only_download')
    with yt_dlp.YoutubeDL(opts) as ydl:
        if platform == 'bilibili':
            # Keep yt-dlp as a fallback for older share links and restricted metadata.
            emitted = False
            try:
                for item in _bili_rows(ydl, url, expand, limit):
                    emitted = True
                    yield item
                if emitted:
                    return
            except Exception:
                if emitted:
                    raise
        info = ydl.extract_info(url, download=False)
        if not info:
            raise ValueError('未返回视频')
        grouped = 'entries' in info
        if grouped and not expand:
            raise ValueError('未取得所选分 P')
        for entry in info['entries'] if grouped else [info]:
            if not entry or entry.get('availability') in ('private', 'premium_only', 'subscriber_only') or entry.get('live_status') in ('is_live', 'is_upcoming'):
                yield None
                continue
            try:
                if not grouped:
                    link = url
                elif platform == 'youtube':
                    link = single_url(str(entry.get('id') or ''))
                else:
                    link = single_url(entry.get('url') or entry.get('webpage_url') or entry.get('id') or '')
                if video_platform(link) != platform:
                    raise ValueError
            except ValueError:
                yield None
                continue
            title = entry.get('title')
            if not title and platform == 'bilibili' and '/video/' in url:
                title = f"{info.get('title') or video_id(link)} · P{video_part(link)}"
            yield {'url': link, 'title': str(title or video_id(link))[:300],
                   'duration': int(entry.get('duration') or 0), 'platform': platform}


def preview(text, *, proxy, existing):
    lines = list(dict.fromkeys(s.strip() for s in text.splitlines() if s.strip()))
    if not 1 <= len(lines) <= 100:
        raise ValueError('每次请输入 1–100 个链接，每行一个')
    items, warnings, seen = [], [], set()
    omitted = duplicates = 0
    for number, line in enumerate(lines, 1):
        if len(items) >= MAX_ITEMS:
            warnings.append(f'仅展示前 {MAX_ITEMS} 条，后续链接未解析。')
            break
        try:
            for row in _entries(line, proxy, MAX_ITEMS - len(items)):
                if len(items) >= MAX_ITEMS:
                    warnings.append(f'列表过长，仅展示前 {MAX_ITEMS} 条。')
                    break
                if row is None:
                    omitted += 1
                elif row['url'] in seen:
                    duplicates += 1
                else:
                    seen.add(row['url'])
                    items.append({**row, 'existing': row['url'] in existing})
        except ValueError as exc:
            warnings.append(f'第 {number} 行：{str(exc)[:140]}')
        except Exception as exc:
            message = str(exc).lower()
            hint = '平台要求登录或验证' if 'sign in' in message or 'login' in message else '请检查公开权限、链接或网络'
            warnings.append(f'第 {number} 行解析失败，{hint}。')
    if omitted:
        warnings.append(f'跳过 {omitted} 个不可用、直播或非普通视频条目。')
    if duplicates:
        warnings.append(f'已合并 {duplicates} 条重复链接。')
    if not items and not warnings:
        warnings.append('列表中没有可用的公开视频。')
    return {'items': items, 'warnings': warnings}
