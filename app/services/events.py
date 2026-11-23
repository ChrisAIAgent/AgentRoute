"""In-memory per-project SSE event bus.

Single uvicorn worker (see Dockerfile CMD), so a process-local bus is sufficient —
no external broker. Sync write routes publish from the threadpool; the async SSE
endpoint consumes queues on the event loop. call_soon_threadsafe bridges the two.
"""
import asyncio
import json


class EventBus:
    def __init__(self):
        self._loop = None
        self._subscribers = {}

    def bind_loop(self, loop):
        self._loop = loop

    def subscribe(self, pid):
        queue = asyncio.Queue(maxsize=32)
        self._subscribers.setdefault(pid, set()).add(queue)
        return queue

    def unsubscribe(self, pid, queue):
        subs = self._subscribers.get(pid)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(pid, None)

    def publish(self, pid, payload=None):
        loop = self._loop
        if loop is None or not self._subscribers.get(pid):
            return
        data = json.dumps(payload or {}, ensure_ascii=False)

        def fanout():
            for queue in list(self._subscribers.get(pid, ())):
                # Viewers re-fetch full state on any event, so dropping the oldest
                # queued event for a slow consumer is safe and keeps publishers unblocked.
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(data)
                except asyncio.QueueFull:
                    pass

        try:
            loop.call_soon_threadsafe(fanout)
        except RuntimeError:
            pass