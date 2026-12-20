from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from video_translate.jobs.models import JobCancelled
from video_translate.ocr.resources import ResourceQueue


def test_fifo_queue_waits_without_errors_or_overlapping_work():
    queue=ResourceQueue();order=[];first_wait=threading.Event();second_wait=threading.Event()
    def work(name,waiting):
        with queue.slot(on_wait=lambda n:waiting.set()):order.append(name)
    with ThreadPoolExecutor(max_workers=2) as pool:
        with queue.slot():
            one=pool.submit(work,'first',first_wait);assert first_wait.wait(2)
            two=pool.submit(work,'second',second_wait);assert second_wait.wait(2)
            assert order==[]
        one.result(2);two.result(2)
    assert order==['first','second']


def test_waiting_cancellation_removes_ticket_and_next_task_can_run():
    queue=ResourceQueue();cancel=threading.Event();waiting=threading.Event()
    def work():
        with queue.slot(cancelled=cancel.is_set,on_wait=lambda _:waiting.set()):pytest.fail('取消的任务不能执行')
    with ThreadPoolExecutor(max_workers=1) as pool:
        with queue.slot():
            future=pool.submit(work);assert waiting.wait(2);cancel.set()
            with pytest.raises(JobCancelled):future.result(2)
        with queue.slot():pass


def test_failure_or_callback_error_never_leaks_resource_slot():
    queue=ResourceQueue()
    with pytest.raises(ValueError):
        with queue.slot():raise ValueError('native failure')
    with queue.slot():pass
    def broken(_):raise ValueError('callback failure')
    def work():
        with queue.slot(on_wait=broken):pytest.fail('callback should fail first')
    with ThreadPoolExecutor(max_workers=1) as pool:
        with queue.slot():
            with pytest.raises(ValueError,match='callback failure'):pool.submit(work).result(2)
        with queue.slot():pass
