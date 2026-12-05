import time
from contextvars import ContextVar
from common.errors import Problem

deadline = ContextVar('deadline', default=None)
request_id = ContextVar('request_id', default='')


def remaining():
    end = deadline.get()
    value = end - time.monotonic() if end is not None else 5.0
    if value <= 0:
        raise Problem(503, 'DEADLINE_EXCEEDED', 'Время обработки истекло')
    return value
