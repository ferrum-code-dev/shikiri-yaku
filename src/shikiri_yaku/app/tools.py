"""Poll a tool's complete list without letting its failures stop the Operator."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Protocol

from shikiri_yaku.ports import ToolDownError, ToolError

_LOG = logging.getLogger(__name__)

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

    async def items(self) -> Sequence[ToolItem]:
        """Read the current list under the same lock as synchronization."""
        try:
            async with self.lock, asyncio.timeout(self._timeout_s):
                return await self._tool.items()
        except ToolError:
            raise
        except TimeoutError as error:
            message = "tool read timed out"
            raise ToolDownError(message) from error
        except Exception as error:
            raise ToolError(str(error)) from error

    async def command(self, text: str, delivery_id: str) -> str:
        """Send a command under the sync lock, then refresh the tool's items."""
        try:
            async with self.lock, asyncio.timeout(self._timeout_s):
                return await self._tool.command(text, delivery_id)
        except ToolError:
            raise
        except Exception as error:
            raise ToolError(str(error)) from error
        finally:
            await self.sync()

    async def act_locked(
        self, item_id: str, choice: str, text: str | None, delivery_id: str
    ) -> str:
        """Apply an answer while the caller holds the lock through result recording."""
        try:
            async with asyncio.timeout(self._timeout_s):
                return await self._tool.act(item_id, choice, text, delivery_id)
        except ToolError:
            raise
        except Exception as error:
            raise ToolError(str(error)) from error

    async def maintain_link(self) -> None:
        """Supervise the adapter's link without letting it end the Operator."""
        while True:
            try:
                await self._tool.run()
            except Exception as error:  # noqa: BLE001 -- a faulty adapter cannot end the Operator
                _LOG.warning("Tool %s link stopped: %s", self._name, type(error).__name__)
            await self._clock.sleep(self._interval_s)

    async def run(self) -> None:
        """Keep polling until cancelled."""
        while True:
            await self.sync()
            await self._clock.sleep(self._interval_s)
