from pathlib import Path
import json

import pytest
import yaml

from video_translate.subtitle.delivery import export_bcc


def test_bcc_export_is_local_lossless_for_text_and_time_idempotent_and_non_destructive(tmp_path):
    source = tmp_path / 'zh.review.srt'
    source.write_text('1\n00:00:01,125 --> 00:00:03,750\n[脸红]你好\n第二行\n')
    original = source.read_bytes()
    target = export_bcc(source)
    assert target.name == 'zh.review.bcc'
    body = json.loads(target.read_text())['body']
    assert body == [{'from': 1.125, 'to': 3.75, 'location': 2, 'content': '[脸红]你好\n第二行'}]
    stamp = target.stat().st_mtime_ns
    assert export_bcc(source) == target and target.stat().st_mtime_ns == stamp
    target.write_text('DO NOT OVERWRITE')
    alternative = export_bcc(source)
    assert alternative != target and alternative.suffix == '.bcc'
    assert target.read_text() == 'DO NOT OVERWRITE'
    assert source.read_bytes() == original and export_bcc(source) == alternative
    assert not list(tmp_path.glob('.bcc-export-*'))


@pytest.fixture
def delivery(monkeypatch, tmp_path):
    from video_translate import web_agent as web
    project = tmp_path / 'downloads' / 'video'
    project.mkdir(parents=True)
    video = project / 'video.mp4'
    video.write_bytes(b'video')
    folder = tmp_path / 'tasks' / 'task-one'
    folder.mkdir(parents=True)
    source = folder / 'zh.review.srt'
    source.write_text('1\n00:00:00,000 --> 00:00:01,000\n你好\n')
    config = tmp_path / 'configs' / 'app_settings.yaml'
    config.parent.mkdir()
    config.write_text('version: 1\ndelivery:\n  youtube_bcc: true\n')
    task = {'id': 'task-one', 'run_generation': 1, 'current_stage': 'done',
            'payload': {'source_language': 'korean', 'target_language': 'zh'},
            'stages': {'translate': {'status': 'done', 'translated_srt': str(source)}}}
    (folder / 'task.yaml').write_text(yaml.safe_dump(task))
    session = web.AgentSession(id='session', payload={'url': 'https://youtu.be/abcdefghijk', 'target_language': 'zh'},
                               result={'task_id': 'task-one', 'run_generation': 1, 'input_video': str(video)})
    monkeypatch.setattr(web, 'ROOT', tmp_path)
    monkeypatch.setattr(web, 'TASK_DIR', folder.parent)
    monkeypatch.setattr(web, 'DOWNLOAD_DIR', project.parent)
    monkeypatch.setattr(web, '_AGENT_SESSIONS', {session.id: session})
    monkeypatch.setattr(web, '_ensure_delivery_thumbnail', lambda *args: {})
    return web, session, source, project, config


@pytest.mark.parametrize('delivery_mode', ['translated', 'existing_target_subtitle'])
def test_completion_publishes_srt_and_bcc_to_assets_without_download_or_inference(delivery, delivery_mode):
    web, session, source, project, _ = delivery
    before = source.read_bytes()
    web._agent_done(session.id, {'translated_srt': str(source), 'delivery_mode': delivery_mode})
    assert session.status == 'done' and session.result['subtitle_saved'] and session.result['subtitle_library_linked']
    assert session.result['bcc_export']['status'] == 'done'
    task = web._read_task('task-one')
    assert task['stages']['translate']['translated_bcc'] == session.result['translated_bcc']
    from video_translate.project_subtitles import task_subtitle_links
    binding, files = task_subtitle_links(task, task_dir=source.parent, media_root=project.parent, validate_path=web._ensure_under_root)
    assert binding == str(project)
    assert {Path(f['path']).suffix for f in files} == {'.srt', '.bcc'}
    assert not session.result['playback_ass'] and not session.result['playback_srt']
    assert all(Path(f['path']).parent == project for f in files)
    assert source.read_bytes() == before
    sidecar = Path(session.result['translated_sidecar'])
    assert sidecar.parent == project and sidecar.read_bytes() == before
    assert Path(session.result['bcc_sidecar']).parent == project


def test_failed_layout_keeps_clean_delivery_and_warns(delivery):
    web, session, source, _, _ = delivery
    source.write_text('1\n00:00:00,000 --> 00:00:02,000\nHello\n\n2\n00:00:01,000 --> 00:00:03,000\nWorld\n')
    session.payload['target_language'] = 'en'
    web._agent_done(session.id, {'translated_srt': str(source)})
    assert session.status == 'done' and not session.result['playback_ass']
    assert '稳定排版失败' in session.result['playback_warning']
    assert Path(session.result['translated_sidecar']).read_bytes() == source.read_bytes()


def test_layered_playback_is_automatic_repairable_and_does_not_pollute_edit_or_bcc(delivery):
    from video_translate.agent.stable_lanes import FILLER
    web, session, source, project, _ = delivery
    raw = '1\n00:00:00,000 --> 00:00:01,000\n[看表]\n\n2\n00:00:01,000 --> 00:00:02,000\n[看表]\n你好\n'
    source.write_text(raw)
    web._agent_done(session.id, {'translated_srt': str(source)})
    result = session.result
    stable = Path(result['translated_sidecar'])
    fixed = Path(result['playback_ass'])
    assert stable == project/'video.zh.srt'
    assert list(project.glob('*.srt')) == [stable]
    assert not result['playback_srt']
    assert FILLER in stable.read_text()
    assert fixed.read_text().count('[看表]') == 1
    assert web._read_task('task-one')['stages']['translate']['translated_sidecar'] == str(stable)
    assert web.repair_agent_delivery(session.id)['playback_ass'] == str(fixed)
    assert raw == source.read_text()
    assert FILLER not in json.loads(Path(result['bcc_sidecar']).read_text())['body'][0]['content']
    editable = web.read_subtitle_file({'path': str(stable)})['cues']
    assert editable[0]['text'] == '[看表]'
    web.write_subtitle_file({'path': str(stable), 'cues': editable, 'overwrite': True})
    assert FILLER in stable.read_text()
    stable.write_text('edited')
    assert web.repair_agent_delivery(session.id)['translated_sidecar'] != str(stable)
    assert stable.read_text() == 'edited'


def test_multiline_with_no_displaced_lines_only_exports_one_reordered_srt(delivery):
    web, session, source, project, config = delivery
    config.write_text('delivery:\n  youtube_bcc: false\n')
    raw = '1\n00:00:00,000 --> 00:00:01,000\n你好\n[出场]\n\n2\n00:00:01,000 --> 00:00:02,000\n[出场]\n谢谢\n'
    source.write_text(raw)
    web._agent_done(session.id, {'translated_srt': str(source)})
    assert [p.name for p in project.glob('*.srt')] == ['video.zh.srt']
    assert not list(project.glob('*.ass')) and not list(project.glob('*.bcc'))
    assert '[出场]\n你好' in (project/'video.zh.srt').read_text(encoding='utf-8-sig')
    assert source.read_text() == raw
    assert not session.result['playback_ass'] and not session.result['playback_srt']


def test_chinese_delivery_uses_viewing_layout_without_changing_master_or_bcc(delivery):
    web, session, source, _, _ = delivery
    raw = ('1\n00:00:00,000 --> 00:00:01,000\n[出场]\n[惊喜]\n甲\n乙\n丙\n\n'
           '2\n00:00:01,000 --> 00:00:02,000\n甲\n')
    source.write_text(raw)
    web._agent_done(session.id, {'translated_srt': str(source)})
    result = session.result
    assert not result['playback_warning']
    assert source.read_text() == raw
    assert json.loads(Path(result['bcc_sidecar']).read_text())['body'][0]['content'] == '[出场]\n[惊喜]\n甲\n乙\n丙'
    standard = Path(result['translated_sidecar']).read_text(encoding='utf-8-sig')
    assert '[出场 / 惊喜]' in standard
    assert max(len(c.splitlines()) - 2 for c in standard.strip().split('\n\n')) <= 3
    fixed = Path(result['playback_ass']).read_text(encoding='utf-8-sig')
    assert ',72,' in fixed and fixed.count('甲') == 1
    assert all(t in fixed for t in ['[出场 / 惊喜]', '乙', '丙'])


def test_viewing_overflow_preserves_all_text_and_warns(delivery):
    web, session, source, _, _ = delivery
    lines = [t * 22 for t in '甲乙丙丁']
    source.write_text('1\n00:00:00,000 --> 00:00:01,000\n' + '\n'.join(lines) + '\n')
    web._agent_done(session.id, {'translated_srt': str(source)})
    assert '三行' in session.result['playback_warning']
    assert Path(session.result['translated_sidecar']).read_text().splitlines()[2:] == lines


def test_removed_playback_files_are_not_offered_or_erased_from_history(delivery):
    web, session, _, project, _ = delivery
    stored = dict(playback_ass=str(project/'missing.ass'), playback_srt=str(project/'missing.srt'))
    public = web._with_glossary_status(dict(status='done',result=stored))['result']
    assert not public['playback_ass'] and not public['playback_srt']
    assert stored['playback_ass'] and stored['playback_srt']


def test_copy_keeps_old_files_and_original_task_versions(tmp_path):
    from video_translate.subtitle.delivery import copy_delivery_file
    source = tmp_path / 'source.srt'
    target = tmp_path / 'video.zh.srt'
    source.write_text('new content')
    target.write_text('user edited old content')
    copied = copy_delivery_file(source, target, version='session-one')
    assert copied.name == 'video.zh.run_session-one.srt'
    assert target.read_text() == 'user edited old content'
    assert source.read_text() == copied.read_text() == 'new content'
    stamp = copied.stat().st_mtime_ns
    assert copy_delivery_file(source, target, version='session-one') == copied
    assert copied.stat().st_mtime_ns == stamp


def test_unverified_conclusion_is_terminal_but_draft_named_and_never_replaces_final(delivery):
    web,session,source,project,_=delivery
    final=project/'video.zh.srt';final.write_text('previous verified version')
    session.status='waiting';session.question={'kind':'autonomous_review_result'}
    web._agent_done(session.id,{'translated_srt':str(source),'completion_status':'completed_with_issues',
        'review_passed':False,'unresolved_cue_ids':[83],'unresolved_issues':[{'id':83,'kind':'semantic_uncertain'}],
        'quality_warning':'第83条未核准，任务已结束，草稿保留。'})
    assert session.status=='done' and session.question=={} and session.result['review_passed'] is False
    assert not session.result['playback_ass']
    assert final.read_text()=='previous verified version'
    assert Path(session.result['translated_sidecar']).name=='video.zh.draft.srt'
    assert Path(session.result['bcc_sidecar']).name=='video.zh.draft.bcc'
    task=web._read_task('task-one')
    assert task['workflow_status']=='completed' and task['current_stage']=='done'
    assert task['completion_status']=='completed_with_issues' and task['review_passed'] is False
    assert task['stages']['translate']['review_passed'] is False
    from video_translate.project_subtitles import task_subtitle_links
    _,files=task_subtitle_links(task,task_dir=source.parent,media_root=project.parent,validate_path=web._ensure_under_root)
    assert all(f['review_passed'] is False and '未核准草稿' in f['version_label'] for f in files)
    assert files
    # Repairing sidecars later must not accidentally promote this draft.
    web.repair_agent_delivery(session.id)
    assert '.draft.' in session.result['translated_sidecar'] and final.read_text()=='previous verified version'


def test_repair_only_copies_existing_files_without_running_translation(delivery, monkeypatch):
    web, session, source, project, _ = delivery
    session.status = 'done'
    original = project.parent.parent / 'tasks' / 'task-one' / 'source.srt'
    original.write_text('1\n00:00:00,000 --> 00:00:01,000\n안녕\n')
    session.result.update(translated_srt=str(source), source_srt=str(original))
    monkeypatch.setattr(web, '_run_agent_async', lambda *_: pytest.fail('Must not resume Agent'))
    before = source.read_bytes(), original.read_bytes()
    result = web.repair_agent_delivery(session.id)
    assert Path(result['translated_sidecar']).parent == project
    assert Path(result['source_sidecar']).read_bytes() == original.read_bytes()
    assert Path(result['bcc_sidecar']).exists()
    assert session.status == 'done' and (source.read_bytes(), original.read_bytes()) == before


@pytest.mark.parametrize('origin,enabled', [('bilibili', True), ('youtube', False)])
def test_policy_is_youtube_only_and_opt_in(delivery, origin, enabled):
    web, session, source, _, config = delivery
    session.result['source_type'] = origin
    config.write_text(yaml.safe_dump({'delivery': {'youtube_bcc': enabled}}))
    web._agent_done(session.id, {'translated_srt': str(source)})
    assert session.status == 'done' and session.result['subtitle_saved']
    assert not session.result['translated_bcc'] and not list(source.parent.glob('*.bcc'))


def test_bcc_conversion_error_does_not_fail_the_translation(delivery, monkeypatch):
    web, session, source, _, _ = delivery
    from video_translate.subtitle import delivery as module
    monkeypatch.setattr(module, 'export_bcc', lambda *_: (_ for _ in ()).throw(OSError('unavailable')))
    web._agent_done(session.id, {'translated_srt': str(source), 'delivery_mode': 'existing_target_subtitle'})
    assert session.status == 'done' and source.exists()
    assert session.result['bcc_export']['status'] == 'failed'
    assert not session.result['translated_bcc']


def test_archived_task_is_never_reactivated_by_late_completion(delivery):
    web, session, source, _, _ = delivery
    session.status = 'archived'
    web._agent_done(session.id, {'translated_srt': str(source)})
    assert session.status == 'archived' and not list(source.parent.glob('*.bcc'))
