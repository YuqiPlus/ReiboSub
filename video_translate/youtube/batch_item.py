"""Cancellable child process: stage one video and requested attachments only."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import yt_dlp

from video_translate.subtitle.convert import read_subtitle_file
from video_translate.subtitle.srt import write_srt
from video_translate.video_source import generated_caption, validate_video_info, video_id, video_platform
from video_translate.youtube.batch_sources import QUALITIES, options, single_url
from video_translate.youtube.download_video import (
    DEFAULT_PROXY, download_thumbnail, download_video, thumbnail_candidates, thumbnail_url_from_info,
)


def manual_tracks(info):
    for lang, formats in (info.get('subtitles') or {}).items():
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', lang) or lang in ('live_chat', 'danmaku'):
            continue
        if not formats or generated_caption(lang, formats):
            continue
        for ext in ('srt', 'vtt', 'ass', 'bcc'):
            fmt = next((f for f in formats if f.get('ext') == ext and (f.get('data') or f.get('url'))), None)
            if fmt:
                yield lang, fmt
                break


def save_captions(ydl, info, folder):
    saved, missing = [], []
    for lang, fmt in manual_tracks(info):
        try:
            raw = folder / f"track.{lang}.{fmt['ext']}"
            if fmt.get('data'):
                raw.write_text(fmt['data'], encoding='utf-8')
            else:
                with ydl.urlopen(fmt['url']) as response:
                    data = response.read(10_000_001)
                if len(data) > 10_000_000:
                    raise ValueError('字幕文件过大')
                raw.write_bytes(data)
            cues = read_subtitle_file(raw)
            if not cues:
                raise ValueError('字幕为空')
            write_srt(cues, folder / f'manual.{lang}.srt')
            saved.append(lang)
        except Exception:
            missing.append(lang)
    return saved, missing


def fetch(url, folder, *, quality, cover, subtitles, attachments_only):
    result = {'title': '', 'languages': [], 'warnings': []}
    if not attachments_only:
        videos = download_video(url, quality, folder, project_title='media', thumbnail_format='jpg',
                                save_thumbnail=cover, metadata=result)
        if not videos:
            raise RuntimeError('未找到视频文件')
        result['video'] = str(videos[0].relative_to(folder))
    image = next((folder / 'media').glob('*.jpg'), None)
    if subtitles or (cover and not image):
        platform = video_platform(url)
        opts = options(platform, DEFAULT_PROXY)
        opts.update(noplaylist=True, writesubtitles=subtitles)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
                validate_video_info(info, url)
                if not result['title']:
                    result['title'] = info.get('title') or video_id(url)
                if subtitles:
                    saved, missing = save_captions(ydl, info, folder)
                    result['languages'] = saved
                    if missing:
                        result['warnings'].append('人工字幕未下载：' + ', '.join(missing))
                if cover and not image:
                    image = download_thumbnail(thumbnail_url_from_info(info), folder / 'cover.mp4',
                                               proxy=opts.get('proxy'), image_format='jpg',
                                               fallback_urls=thumbnail_candidates(info, url),
                                               disable_env_proxy=platform == 'bilibili')
        except Exception:
            result['warnings'].append('附件获取未完成，请检查访问权限或稍后重试')
    if cover and not image and not result['warnings']:
        result['warnings'].append('未取得封面')
    if image:
        result['cover'] = str(image.relative_to(folder))
    return result


def main():
    # Staging SRTs are transient; only published files belong in the library index.
    os.environ['REIBOSUB_STORAGE_MODE'] = 'files'
    parser = argparse.ArgumentParser()
    parser.add_argument('url')
    parser.add_argument('folder', type=Path)
    parser.add_argument('--quality', choices=QUALITIES, required=True)
    for flag in ('cover', 'subtitles', 'attachments-only'):
        parser.add_argument('--' + flag, action='store_true')
    args = parser.parse_args()
    result = fetch(single_url(args.url), args.folder, quality=args.quality, cover=args.cover,
                   subtitles=args.subtitles, attachments_only=args.attachments_only)
    (args.folder / 'download.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
