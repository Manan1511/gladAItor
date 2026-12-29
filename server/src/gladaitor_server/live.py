"""Live updates. A message only says "something you may see changed", never what."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Final

MAX_LISTENERS: Final = 500
_KEEPALIVE: Final = 15.0


class Hub:
    """Wakes the browsers that are allowed to know about a change."""

    def __init__(self) -> None:
        """Start with nobody listening."""
        self._listeners: dict[asyncio.Event, frozenset[str]] = {}

    @property
    def full(self) -> bool:
        """Whether another listener would be too many."""
        return len(self._listeners) >= MAX_LISTENERS

    def publish(self, audiences: set[str]) -> None:
        """Wake every listener in one of ``audiences``."""
        for event, heard in self._listeners.items():
            if heard & audiences:
                event.set()

    @contextmanager
    def listen(self, audiences: frozenset[str]) -> Iterator[asyncio.Event]:
        """Register a listener; several quick changes arrive as one wake-up."""
        event = asyncio.Event()
        self._listeners[event] = audiences
        try:
            yield event
        finally:
            del self._listeners[event]

    async def stream(self, audiences: frozenset[str]) -> AsyncIterator[str]:
        """Server-sent events until the browser goes away."""
        with self.listen(audiences) as event:
            yield "data: hello\n\n"
            while True:
                try:
                    await asyncio.wait_for(event.wait(), _KEEPALIVE)
                except TimeoutError:
                    yield ": still here\n\n"
                    continue
                event.clear()
                yield "data: changed\n\n"
