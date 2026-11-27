"""Shared background execution and shutdown for project and review jobs."""
import asyncio
import logging

from .domain import AppError

logger = logging.getLogger('learning_assistant')


class JobRunner:
    def __init__(self):
        self._active = {}

    def __len__(self):
        return len(self._active)

    def start(self, key, operation):
        if key in self._active:
            return
        worker = asyncio.create_task(operation())
        self._active[key] = worker
        worker.add_done_callback(lambda _: self._active.pop(key, None))

    async def shutdown(self):
        pending = list(self._active.values())
        for worker in pending:
            worker.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)


async def run_job(update, operation, *, interrupted, unexpected, log_event):
    """Let each workflow commit its result while sharing the status transitions."""
    update('running')
    try:
        await operation()
    except asyncio.CancelledError:
        update('interrupted', error={'code': 'interrupted', 'message': interrupted})
        raise
    except AppError as exc:
        update('failed', error=exc.detail())
    except Exception as exc:
        logger.error('%s exception_type=%s', log_event, type(exc).__name__)
        update('failed', error=unexpected)
    else:
        return True
    return False
