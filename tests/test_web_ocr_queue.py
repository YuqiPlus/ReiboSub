from concurrent.futures import ThreadPoolExecutor
import threading
import time

import pytest

from video_translate import web_agent as web
from video_translate.agent.models import AgentSession
from video_translate.jobs.models import Job,JobCancelled
from video_translate.ocr.resources import ResourceQueue,OCR_SESSION


def wait_for(predicate):
    deadline=time.monotonic()+2
    while time.monotonic()<deadline:
        if predicate():return
        time.sleep(.01)
    pytest.fail('queue did not publish its status')


def test_full_video_jobs_share_fifo_queue_and_wait_without_failing(monkeypatch):
    jobs={name:Job(name,name) for name in ('one','two')}
    monkeypatch.setattr(web,'_JOBS',jobs)
    monkeypatch.setattr(web,'get_job',jobs.get)
    monkeypatch.setattr(web,'_OCR_RESOURCE_QUEUE',ResourceQueue())
    monkeypatch.setattr(web,'_OCR_ACTIVE_COMMANDS',0)
    monkeypatch.setattr(web,'_release_ocr_preview_model_locked',lambda:None)
    monkeypatch.setattr(web,'_append_log',lambda *a:None)
    started=threading.Event();release=threading.Event();order=[]
    def command(job_id,*a,**kw):
        assert web._OCR_ACTIVE_COMMANDS==1
        order.append(job_id)
        if job_id=='one':started.set();assert release.wait(3)
    monkeypatch.setattr(web,'_run_command_process',command)
    with ThreadPoolExecutor(max_workers=2) as pool:
        one=pool.submit(web._run_command,'one',['python','run_from_config.py']);assert started.wait(2)
        two=pool.submit(web._run_command,'two',['python','run_from_config.py'])
        wait_for(lambda:bool(jobs['two'].result.get('resource_queue')))
        assert jobs['two'].result['resource_queue']['state']=='waiting' and jobs['two'].status=='running'
        assert order==['one'] and not jobs['two'].error
        release.set();one.result(2);two.result(2)
    assert order==['one','two'] and web._OCR_ACTIVE_COMMANDS==0
    assert jobs['two'].result['resource_queue'] is None


def test_cancel_waiting_full_video_job_does_not_spawn_its_process(monkeypatch):
    queue=ResourceQueue();job=Job('test','test')
    monkeypatch.setattr(web,'_OCR_RESOURCE_QUEUE',queue)
    monkeypatch.setattr(web,'_JOBS',{'test':job});monkeypatch.setattr(web,'get_job',lambda _:job)
    monkeypatch.setattr(web,'_append_log',lambda *a:None)
    monkeypatch.setattr(web,'_run_command_process',lambda *a,**kw:pytest.fail('cancelled job cannot start'))
    with ThreadPoolExecutor(max_workers=1) as pool:
        with queue.slot():
            future=pool.submit(web._run_command,'test',['python','run_from_config.py'])
            wait_for(lambda:bool(job.result.get('resource_queue')))
            job.status='cancelled'
            with pytest.raises(JobCancelled):future.result(2)
    assert job.result['resource_queue'] is None


def test_agent_preview_queue_reports_waiting_and_clears_it_without_changing_phase(monkeypatch):
    queue=ResourceQueue();session=AgentSession(id='s',phase='autonomous_ocr_trial')
    monkeypatch.setattr(web,'_OCR_RESOURCE_QUEUE',queue)
    monkeypatch.setattr(web,'_AGENT_SESSIONS',{'s':session})
    monkeypatch.setattr(web,'_persist_session',lambda *a,**kw:None,raising=False)
    def work():
        token=OCR_SESSION.set('s')
        try:
            with web._ocr_resource_slot():return 'acquired'
        finally:OCR_SESSION.reset(token)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with queue.slot():
            future=pool.submit(work)
            wait_for(lambda:future.done() or bool(session.result.get('resource_queue')))
            if future.done():future.result()
            assert session.status=='running' and session.phase=='autonomous_ocr_trial' and not session.error
        assert future.result(2)=='acquired'
    assert session.result['resource_queue'] is None
