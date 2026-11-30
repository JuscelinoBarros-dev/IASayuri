from __future__ import annotations

import threading
import time
from collections import OrderedDict
from queue import Empty, Full, Queue
from typing import Any, Callable


class SecureCache:
    """Cache em memória com TTL, limite de itens, métricas e fila leve em background."""

    def __init__(
        self,
        max_size: int = 256,
        ttl: float = 30.0,
        queue_maxsize: int = 128,
    ) -> None:
        self.max_size = max(1, int(max_size))
        self.ttl = max(0.1, float(ttl))
        self._cache: OrderedDict[str, Any] = OrderedDict()
        self._timestamps: dict[str, float] = {}
        self._lock = threading.Lock()
        self._write_queue: Queue[tuple[Callable[[Any], None], Any]] = Queue(
            maxsize=max(1, int(queue_maxsize))
        )
        self._running = True
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._expired = 0
        self._queue_drops = 0
        self._worker = threading.Thread(
            target=self._background_worker,
            name="sayuri-secure-cache-worker",
            daemon=True,
        )
        self._worker.start()

    def _invalidate_unlocked(self, key: str) -> None:
        self._cache.pop(key, None)
        self._timestamps.pop(key, None)

    def _purge_expired_unlocked(self, now: float) -> None:
        expired_keys = [
            k for k, ts in self._timestamps.items() if (now - ts) > self.ttl
        ]
        for k in expired_keys:
            self._invalidate_unlocked(k)
            self._expired += 1

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            if key not in self._cache:
                self._misses += 1
                return None
            ts = self._timestamps.get(key, 0.0)
            if (now - ts) > self.ttl:
                self._invalidate_unlocked(key)
                self._expired += 1
                self._misses += 1
                return None
            self._cache.move_to_end(key)
            self._hits += 1
            return self._cache[key]

    def set(self, key: str, value: Any) -> None:
        now = time.monotonic()
        with self._lock:
            self._purge_expired_unlocked(now)
            if key in self._cache:
                self._cache[key] = value
                self._timestamps[key] = now
                self._cache.move_to_end(key)
                return

            while len(self._cache) >= self.max_size:
                oldest_key, _ = self._cache.popitem(last=False)
                self._timestamps.pop(oldest_key, None)
                self._evictions += 1

            self._cache[key] = value
            self._timestamps[key] = now

    def invalidate(self, key: str) -> None:
        with self._lock:
            self._invalidate_unlocked(key)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self._timestamps.clear()

    def enqueue_write(
        self,
        writer_fn: Callable[[Any], None],
        payload: Any,
        cache_key: str | None = None,
        cache_value: Any = None,
    ) -> bool:
        """Atualiza/invalida o cache e enfileira persistência sem bloquear o fluxo."""
        if cache_key is not None:
            if cache_value is not None:
                self.set(cache_key, cache_value)
            else:
                self.invalidate(cache_key)

        try:
            self._write_queue.put_nowait((writer_fn, payload))
            return True
        except Full:
            with self._lock:
                self._queue_drops += 1
            return False

    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "size": len(self._cache),
                "max_size": self.max_size,
                "hits": self._hits,
                "misses": self._misses,
                "expired": self._expired,
                "evictions": self._evictions,
                "queue_depth": self._write_queue.qsize(),
                "queue_drops": self._queue_drops,
            }

    def _background_worker(self) -> None:
        while self._running:
            try:
                writer_fn, payload = self._write_queue.get(timeout=0.5)
            except Empty:
                continue
            try:
                writer_fn(payload)
            except Exception:
                pass
            finally:
                self._write_queue.task_done()

    def stop(self) -> None:
        self._running = False
