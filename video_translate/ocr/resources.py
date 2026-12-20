"""FIFO admission for native OCR work, shared by previews and full-video jobs."""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
import threading

from video_translate.jobs.models import JobCancelled


OCR_SESSION = ContextVar('ocr_session', default='')


class ResourceQueue:
    def __init__(self):
        self._condition = threading.Condition()
        self._waiting = deque()
        self._active = False

    @contextmanager
    def slot(self, *, cancelled=lambda: False, on_wait=lambda position: None):
        ticket = object()
        acquired = False
        last_position = None
        with self._condition:
            self._waiting.append(ticket)
        try:
            while True:
                if cancelled():
                    raise JobCancelled()
                with self._condition:
                    if not self._active and self._waiting[0] is ticket:
                        self._waiting.popleft()
                        self._active = acquired = True
                        break
                    position = list(self._waiting).index(ticket) + 1
                # Never call storage/UI callbacks while holding the queue lock.
                if position != last_position:
                    on_wait(position)
                    last_position = position
                with self._condition:
                    self._condition.wait(timeout=.2)
            if cancelled():
                raise JobCancelled()
            yield
        finally:
            with self._condition:
                if acquired:
                    self._active = False
                elif ticket in self._waiting:
                    self._waiting.remove(ticket)
                self._condition.notify_all()
