"""Project event stream (SSE) with a bounded replay buffer.

The service already published events into ``_subscribers`` but exposed no route,
so clients polled instead (audit U-12). This module is the missing transport:

* one bounded queue per subscriber, dropped when a client stops reading;
* a small per-project ring buffer, so a reconnect with ``Last-Event-ID`` can
  catch up instead of silently missing a completion;
* monotonic ids, so clients can de-duplicate;
* a heartbeat generator, so a dead socket is noticed.

Delivery is best-effort by design: the HTTP state and the artifact on disk remain
authoritative, and clients keep a slow fallback refresh.
"""
from __future__ import annotations

import itertools
import json
import queue
import threading
from collections import deque
from typing import Iterator

from .manifest import iso_now

_LOCK = threading.Lock()
_SUBSCRIBERS: dict[str, list[queue.Queue]] = {}
_BUFFER: dict[str, deque] = {}
_SEQ = itertools.count(1)

BUFFER_SIZE = 256
QUEUE_SIZE = 512
HEARTBEAT_S = 15.0


def publish(event: dict, slug: str | None = None) -> dict:
    """Append an event to the project buffer and fan it out. Never raises."""
    item = dict(event)
    item.setdefault("at", iso_now())
    item["id"] = next(_SEQ)
    key = slug or item.get("slug") or "*"
    item.setdefault("slug", None if key == "*" else key)
    with _LOCK:
        _BUFFER.setdefault(key, deque(maxlen=BUFFER_SIZE)).append(item)
        for subscriber in list(_SUBSCRIBERS.get(key, ())):
            try:
                subscriber.put_nowait(item)
            except queue.Full:
                # A client that stopped reading must not grow memory without bound.
                try:
                    _SUBSCRIBERS[key].remove(subscriber)
                except ValueError:
                    pass
    return item


def subscribe(slug: str, last_event_id: str | None = None) -> tuple[queue.Queue, list[dict]]:
    channel = queue.Queue(maxsize=QUEUE_SIZE)
    with _LOCK:
        _SUBSCRIBERS.setdefault(slug, []).append(channel)
        replay: list[dict] = []
        if last_event_id:
            try:
                after = int(last_event_id)
            except (TypeError, ValueError):
                after = 0
            replay = [item for item in _BUFFER.get(slug, ()) if item.get("id", 0) > after]
    return channel, replay


def unsubscribe(slug: str, channel: queue.Queue) -> None:
    with _LOCK:
        try:
            _SUBSCRIBERS.get(slug, []).remove(channel)
        except ValueError:
            pass


def stats() -> dict:
    with _LOCK:
        return {
            "channels": {slug: len(items) for slug, items in _SUBSCRIBERS.items() if items},
            "buffered": {slug: len(items) for slug, items in _BUFFER.items()},
            "last_id": next(_SEQ) - 1,
        }


def format_event(item: dict) -> str:
    return f"id: {item['id']}\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"


def stream(slug: str, channel: queue.Queue, replay: list[dict]) -> Iterator[str]:
    """Yield SSE frames: replay first, then live, with periodic comments."""
    try:
        yield "retry: 2000\n\n"
        for item in replay:
            yield format_event(item)
        while True:
            try:
                item = channel.get(timeout=HEARTBEAT_S)
            except queue.Empty:
                yield ": heartbeat\n\n"
                continue
            yield format_event(item)
    finally:
        unsubscribe(slug, channel)
