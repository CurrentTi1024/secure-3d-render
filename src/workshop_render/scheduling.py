"""Bound expensive jobs before reading model bodies; pin native GL to one thread."""
import asyncio
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from time import monotonic


def capacity_env():
    value = int(os.getenv("WORKER_MAX_INFLIGHT", "1"))
    if not 1 <= value <= 16:
        raise RuntimeError("WORKER_MAX_INFLIGHT must be between 1 and 16")
    return value


class WorkSlot:
    def __init__(self, pool, preview=False):
        self.pool = pool
        self.preview = preview
        self.acquired = self.submitted = False

    def __enter__(self):
        if not self.pool.ready:
            return self
        if self.preview and not self.pool.previews.acquire(blocking=False):
            return self
        if not self.pool.capacity.acquire(blocking=False):
            if self.preview:
                self.pool.previews.release()
            return self
        self.acquired = True
        return self

    def __exit__(self, *_):
        if self.acquired and not self.submitted:
            self.release()

    def release(self):
        self.pool.capacity.release()
        if self.preview:
            self.pool.previews.release()

    async def run(self, operation, *args):
        future = self.pool.executor.submit(self.pool.execute, operation, *args)
        self.submitted = True
        # A disconnected HTTP caller must not release capacity while native compute runs.
        future.add_done_callback(lambda _: self.release())
        return await asyncio.wrap_future(future)


class PinnedWorker:
    def __init__(self, capacity=None):
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="workshop-render")
        self.capacity = threading.BoundedSemaphore(capacity or capacity_env())
        self.previews = threading.BoundedSemaphore(1)
        self.compute_timeout = float(os.getenv("WORKER_COMPUTE_TIMEOUT", "90"))
        self.stall_timeout = float(os.getenv("WORKER_STALL_TIMEOUT", "120"))
        self.close_timeout = float(os.getenv("WORKER_CLOSE_TIMEOUT", "10"))
        if not 0 < self.compute_timeout <= self.stall_timeout <= 600 or not 0 < self.close_timeout <= 60:
            raise RuntimeError("Invalid render worker timing configuration")
        self.lock = threading.Lock()
        self.started = None
        self.draining = False

    def _is_stalled(self):
        # Call only while holding the worker state lock. HTTP timeout alone
        # cannot interrupt a native C++ thread; a sustained stall must let the
        # container supervisor restart the process.
        return self.started is not None and monotonic() - self.started >= self.stall_timeout

    @property
    def stalled(self):
        with self.lock:
            # Startup lifecycle work and intentional shutdown are not stalls.
            return not self.draining and self._is_stalled()

    @property
    def ready(self):
        with self.lock:
            return not self.draining and not self._is_stalled()

    def execute(self, fn, *args):
        with self.lock:
            self.started = monotonic()
        try:
            return fn(*args)
        finally:
            with self.lock:
                self.started = None

    def slot(self, *, preview=False):
        return WorkSlot(self, preview)

    async def run_lifecycle(self, fn, *args):
        return await asyncio.wrap_future(self.executor.submit(fn, *args))

    def close(self, finalize):
        with self.lock:
            self.draining = True
        try:
            self.executor.submit(finalize).result(timeout=self.close_timeout)
        finally:
            self.executor.shutdown(wait=False, cancel_futures=True)
