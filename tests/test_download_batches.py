import json
import threading
import time
from pathlib import Path

import pytest

from video_translate import download_batches as batch, web_agent as web
from video_translate.project_manifest import update_youtube_project_manifest
from video_translate.youtube import batch_sources as sources
from video_translate.youtube.batch_item import manual_tracks, save_captions

YT = 'https://www.youtube.com/watch?v=exampleID01'
BV = 'https://www.bilibili.com/video/BV1Example01'


@pytest.mark.parametrize('value,expected', [
    ('@Demo_Channel', 'https://www.youtube.com/@Demo_Channel/videos'),
    (YT + '&list=PL123&index=2', 'https://www.youtube.com/playlist?list=PL123'),
    ('https://space.bilibili.com/123/lists/567?type=season&from=share',
     'https://space.bilibili.com/123/lists/567?type=season'),
    ('https://www.bilibili.com/list/123?sid=321&bvid=BV1Example01',
     'https://www.bilibili.com/list/123?sid=321'),
])
def test_collection_url(value, expected):
    url, _, expand = sources.collection_url(value)
    assert expand and url == expected


def test_disabled_urls_never_run_downloader(monkeypatch):
    monkeypatch.setattr(sources.yt_dlp, 'YoutubeDL', lambda _: pytest.fail('unexpected extraction'))
    parsed = sources.preview('http://example.org/?list=PL123\nhttps://www.youtube.com@localhost/playlist?list=x',
                             proxy=None, existing={})
    assert not parsed['items'] and len(parsed['warnings']) == 2
    with pytest.raises(ValueError):
        batch.handle(web, 'start', {'items': [{'url': YT + '&list=PL123'}]})


def test_preview_deduplicates_without_downloading_or_following_foreign_urls(monkeypatch):
    class YDL:
        def __init__(self, opts):
            assert opts['skip_download'] and opts['extract_flat'] and not opts['noplaylist']
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def extract_info(self, url, download):
            assert download is False and url.endswith('/videos')
            item = {'id': 'exampleID01', 'title': 'Same', 'url': 'https://example.org'}
            return {'entries': [item, None, item, dict(item, availability='private')]}
    monkeypatch.setattr(sources.yt_dlp, 'YoutubeDL', YDL)
    result = sources.preview('@Demo_Channel', proxy=None, existing={YT})
    assert len(result['items']) == 1 and result['items'][0]['url'] == YT
    assert result['items'][0]['existing'] and len(result['warnings']) == 2


def test_bili_expands_only_unspecified_part():
    import io
    class YDL:
        def urlopen(self, url):
            assert url.endswith('view?bvid=BV1Example01')
            return io.StringIO(json.dumps({'code': 0, 'data': {'title': 'sample', 'pages': [
                {'page': 1, 'part': 'a'}, {'page': 2, 'part': 'b'}]}}))
    for suffix, expected in [('', [BV, BV+'?p=2']), ('?p=1', [BV]), ('?p=2', [BV+'?p=2'])]:
        url, _, expand = sources.collection_url(BV + suffix)
        assert [r['url'] for r in sources._bili_rows(YDL(), url, expand, 500)] == expected


def test_only_manual_subtitles_are_saved(tmp_path):
    track = {'ext': 'srt', 'data': '1\n00:00:01,000 --> 00:00:02,000\n안녕하세요\n'}
    info = {'subtitles': {'ko': [track], 'ai-zh': [track], 'danmaku': [track], 'live_chat': [track],
                          'fr': [dict(track, url='https://example.org/?tlang=fr')],
                          'zh': [dict(track, name='自动生成')], 'en-orig': [track]},
            'automatic_captions': {'ja': [track]}}
    assert list(manual_tracks(info)) == [('ko', track)]
    assert save_captions(None, info, tmp_path) == (['ko'], [])
    assert '안녕하세요' in (tmp_path/'manual.ko.srt').read_text()


@pytest.fixture
def queue(monkeypatch, tmp_path):
    monkeypatch.setattr(web, 'DOWNLOAD_DIR', tmp_path)
    monkeypatch.setattr(web, '_JOBS', {})
    return tmp_path


def wait_for(job_id, status):
    for _ in range(300):
        job = web.get_job(job_id)
        if job.status == status:
            return job
        time.sleep(.01)
    pytest.fail(str(job.to_dict()))


def test_queue_isolates_titles_skips_existing_and_retries_only_failures(queue, monkeypatch):
    first = queue/'same'/'same.mp4'
    first.parent.mkdir()
    first.write_bytes(b'original')
    update_youtube_project_manifest(first, source_url=YT, title='same')
    calls = []
    def run(job_id, args):
        url, folder = args[3], Path(args[4])
        calls.append(url)
        if len(calls) == 1:
            web._append_log(job_id, 'SSL: UNEXPECTED_EOF_WHILE_READING')
            raise RuntimeError('network')
        (folder/'media.mp4').write_bytes(b'video')
        (folder/'download.json').write_text(json.dumps({'title': 'same', 'video': 'media.mp4',
                                                         'languages': [], 'warnings': []}))
    monkeypatch.setattr(web, '_run_command', run)
    links = [YT, BV, BV, BV+'?p=2', YT[:-1]+'F']
    key = batch.handle(web, 'start', {'items': [{'url': u} for u in links]})['id']
    job = wait_for(key, 'done')
    assert [r['status'] for r in job.result['items']] == ['skipped', 'failed', 'done', 'done']
    assert '连接中断' in job.result['items'][1]['message']
    retry = batch.handle(web, 'retry', {'id': key})
    assert wait_for(retry['id'], 'done').result['items'][0]['status'] == 'done'
    assert calls == [BV, BV+'?p=2', YT[:-1]+'F', BV]
    assert first.read_bytes() == b'original'
    assert set(batch.library_index(queue)) == set(links)
    assert not list(queue.glob('.batch-*'))


def test_attachment_retry_does_not_download_video_twice(queue, monkeypatch):
    calls = []
    def run(job_id, args):
        folder = Path(args[4])
        calls.append('--attachments-only' in args)
        info = {'title': 'example', 'languages': [], 'warnings': []}
        if not calls[-1]:
            (folder/'media.mp4').write_bytes(b'video')
            info.update(video='media.mp4', warnings=['附件失败'])
        else:
            (folder/'manual.ko.srt').write_text('hello')
            info.update(languages=['ko'])
        (folder/'download.json').write_text(json.dumps(info))
    monkeypatch.setattr(web, '_run_command', run)
    key = batch.handle(web, 'start', {'items': [{'url': YT}], 'subtitles': True, 'cover': False})['id']
    assert wait_for(key, 'done').result['items'][0]['status'] == 'warning'
    retry = batch.handle(web, 'retry', {'id': key})
    assert wait_for(retry['id'], 'done').result['items'][0]['status'] == 'done'
    assert calls == [False, True]
    assert (queue/'example'/'example.manual.ko.srt').read_text() == 'hello'


@pytest.mark.parametrize('action', ['resume', 'cancel'])
def test_pause_stops_at_item_boundary(queue, monkeypatch, action):
    started, release, second = threading.Event(), threading.Event(), threading.Event()
    def download(web, job_id, item, settings):
        if started.is_set():
            second.set()
        started.set()
        assert release.wait(3)
        return {'status': 'done'}
    monkeypatch.setattr(batch, '_download', download)
    job = batch.handle(web, 'start', {'items': [{'url': YT}, {'url': BV}]})
    assert started.wait(2)
    batch.handle(web, 'pause', job)
    release.set()
    assert not second.wait(.15)
    assert batch.snapshot(web)['batches'][0]['paused']
    batch.handle(web, action, job)
    wait_for(job['id'], 'done' if action == 'resume' else 'cancelled')
    assert second.is_set() == (action == 'resume')
