"""Poll a tool's complete list without letting its failures stop the Operator."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Protocol

from shikiri_yaku.ports import ToolDownError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from shikiri_yaku.app.health_source import HealthSource
    from shikiri_yaku.ports import Clock, Tool, ToolItem


class ToolJournal(Protocol):
    def record(self, name: str, items: Sequence[ToolItem], now: datetime) -> None: ...


class ToolSync:
    """One serialized reader and health monitor for one tool."""

    def __init__(
        self,
        name: str,
        tool: Tool,
        journal: ToolJournal,
        health: HealthSource,
        clock: Clock,
        *,
        interval_s: float,
        timeout_s: float,
    ) -> None:
        self._name = name
        self._tool = tool
        self._journal = journal
        self._health = health
        self._clock = clock
        self._interval_s = interval_s
        self._timeout_s = timeout_s
        self.lock = asyncio.Lock()

    async def sync(self) -> None:
        """Read and atomically record the list, or report its failure."""
        try:
            async with self.lock, asyncio.timeout(self._timeout_s):
                items = await self._tool.items()
                self._journal.record(self._name, items, self._clock.now())
        except ToolDownError, TimeoutError:
            self._health.link_failed()
        except Exception as error:  # noqa: BLE001 -- adapters must not stop the Operator
            self._health.source_failed("tool", error)
        else:
            self._health.link_recovered()
            self._health.source_recovered("tool")

    async def run(self) -> None:
        """Keep polling until cancelled."""
        while True:
            await self.sync()
            await self._clock.sleep(self._interval_s)
