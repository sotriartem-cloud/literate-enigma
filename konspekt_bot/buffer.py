from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field


@dataclass
class BufferedChunk:
    message_id: int
    text: str


@dataclass
class _UserBucket:
    chunks: list[BufferedChunk] = field(default_factory=list)
    timer_task: asyncio.Task[None] | None = None


class MessageMergeBuffer:
    """Склеивает длинные тексты, которые Telegram автоматически режет на части (>4096 симв.),
    а также пачки пересланных подряд сообщений в единый Word-файл.
    """

    def __init__(
        self,
        on_flush: Callable[[int, str], Awaitable[None]],
        *,
        short_delay: float = 0.35,
        long_delay: float = 1.1,
        long_threshold: int = 3800,
    ) -> None:
        self._on_flush = on_flush
        self._short_delay = short_delay
        self._long_delay = long_delay
        self._long_threshold = long_threshold
        self._buckets: dict[int, _UserBucket] = {}

    def push(self, chat_id: int, message_id: int, text: str, *, raw_length: int | None = None) -> None:
        bucket = self._buckets.setdefault(chat_id, _UserBucket())
        bucket.chunks.append(BufferedChunk(message_id=message_id, text=text))

        if bucket.timer_task and not bucket.timer_task.done():
            bucket.timer_task.cancel()

        effective_len = raw_length if raw_length is not None else len(text)
        delay = self._long_delay if effective_len >= self._long_threshold else self._short_delay
        bucket.timer_task = asyncio.create_task(self._delayed_flush(chat_id, delay))

    async def _delayed_flush(self, chat_id: int, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return

        bucket = self._buckets.pop(chat_id, None)
        if not bucket or not bucket.chunks:
            return

        ordered = sorted(bucket.chunks, key=lambda c: c.message_id)
        combined = "\n\n".join(c.text for c in ordered if c.text.strip())
        if combined.strip():
            await self._on_flush(chat_id, combined)
