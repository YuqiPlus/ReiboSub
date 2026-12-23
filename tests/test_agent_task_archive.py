from pathlib import Path

import pytest
import yaml

from video_translate import web_agent as web


@pytest.fixture
def archived_task_fixture(monkeypatch, tmp_path):
    tasks = tmp_path / 'tasks'
    folder = tasks / 'task-one'
    folder.mkdir(parents=True)
    source = folder / 'source.srt'
    source.write_text('1\n00:00:00,000 --> 00:00:01,000\n안녕\n')
    task = {'id': 'task-one', 'title': 'Keep this task', 'url': 'https://youtu.be/abcdefghijk',
            'workflow_status': 'active', 'current_stage': 'autonomous_failed', 'run_generation': 1,
            'payload': {'agent_mode': 'autonomous'},
            'stages': {'ocr': {'status': 'done', 'source_srt': str(source)},
                       'glossary': {'status': 'failed', 'error': 'original error'}}}
    (folder / 'task.yaml').write_text(yaml.safe_dump(task))
    failed = web.AgentSession(id='failed', payload={'agent_mode': 'autonomous'}, status='failed',
                              phase='autonomous_ask_user', error='original error',
                              result={'task_id': 'task-one', 'source_srt': str(source)})
    waiting = web.AgentSession(id='waiting', payload={}, status='waiting', phase='review_glossary',
                               result={'task_id': 'task-one'}, question={'kind': 'review_glossary', 'message': 'keep'})
    other = web.AgentSession(id='other', payload={}, status='running', result={'task_id': 'other-task'})
    monkeypatch.setattr(web, 'TASK_DIR', tasks)
    monkeypatch.setattr(web, '_AGENT_SESSIONS', {s.id: s for s in [failed, waiting, other]})
    monkeypatch.setattr(web, '_JOBS', {})
    return folder, source, failed, waiting, other


def test_archive_retains_artifacts_errors_and_human_gate_but_suppresses_reminders(archived_task_fixture):
    folder, source, failed, waiting, other = archived_task_fixture
    original_source = source.read_bytes()
    original_stages = web._read_task('task-one')['stages']
    original_other = other.to_dict()
    assert web.archive_agent_task('task-one')['archived']
    task = web.get_agent_task('task-one')
    assert task['workflow_status'] == 'archived' and task['is_archived'] and not task['is_completed']
    assert task['current_stage'] == 'autonomous_failed' and task['stages'] == original_stages
    assert source.read_bytes() == original_source and folder.exists()
    assert failed.status == waiting.status == 'archived'
    assert failed.error == 'original error' and waiting.question['message'] == 'keep'
    assert task['glossary_review_status']['state'] == 'archived'
    snapshot = web._with_glossary_status(failed.to_dict())
    assert snapshot['is_archived'] and not snapshot['retryable'] and not snapshot['cancellable']
    assert other.to_dict() == original_other
    assert web.archive_agent_task('task-one')['archived']  # idempotent
    assert failed.result['archive_previous_status'] == 'failed'


def test_restore_does_not_run_and_preserves_prior_status_and_question(archived_task_fixture, monkeypatch):
    _, _, failed, waiting, _ = archived_task_fixture
    monkeypatch.setattr(web, '_run_agent_async', lambda *_args: pytest.fail('Restoring must not start work'))
    web.archive_agent_task('task-one')
    web.reopen_agent_task('task-one')
    assert failed.status == 'failed' and waiting.status == 'waiting'
    assert waiting.question['message'] == 'keep'
    task = web.get_agent_task('task-one')
    assert task['workflow_status'] == 'active' and not task['is_archived']
    assert 'archived_at' not in task and not failed.result.get('task_archived')


def test_archived_tasks_cannot_accidentally_resume_or_be_marked_successful(archived_task_fixture):
    web.archive_agent_task('task-one')
    actions = [lambda: web.continue_agent_task('task-one'), lambda: web.restart_agent_task('task-one'),
               lambda: web.rerun_agent_task_stage('task-one', 'ocr'), lambda: web.complete_agent_task('task-one'),
               lambda: web.retry_agent_session('failed'),
               lambda: web.answer_agent_session('waiting', {'action': 'continue_after_glossary'}),
               lambda: web._start_agent_translation(web._read_task('task-one'))]
    for action in actions:
        with pytest.raises(ValueError, match='已归档'):
            action()


def test_running_task_or_its_child_cannot_be_archived(archived_task_fixture, monkeypatch):
    _, _, failed, _, _ = archived_task_fixture
    failed.status = 'running'
    with pytest.raises(ValueError, match='仍在运行'):
        web.archive_agent_task('task-one')
    assert web._read_task('task-one')['workflow_status'] == 'active'
    failed.status = 'failed'
    failed.result['current_job_id'] = 'child'
    monkeypatch.setattr(web, '_JOBS', {'child': web.Job(id='child', name='OCR', status='running')})
    with pytest.raises(ValueError, match='后台处理尚未结束'):
        web.archive_agent_task('task-one')
    assert failed.status == 'failed'


def test_archive_survives_reading_task_again_and_restart_reconciliation(archived_task_fixture):
    folder, _, _, _, _ = archived_task_fixture
    web.archive_agent_task('task-one')
    task = web._read_task('task-one')
    assert task['workflow_status'] == 'archived'
    # Even a legacy child still labelled running must not reactivate this task.
    task['stages']['ocr']['status'] = 'running'
    task['current_stage'] = 'ocr_running'
    web._write_task_file(folder / 'task.yaml', task)
    assert web._reconcile_interrupted_agent_tasks() == 0
    assert web._read_task('task-one')['workflow_status'] == 'archived'
