"""Deletes the copies a newer copy of the same slot has replaced, after the attempt is journaled."""

from __future__ import annotations

from typing import TYPE_CHECKING

from shikiri_yaku.domain.outbound import REPLACED_LINE
from shikiri_yaku.ports import ChannelError, ChannelRefusedError

if TYPE_CHECKING:
    from shikiri_yaku.ports import Clock, Deleter, Replacements


class CopyReplacer:
    """Asks the platform to delete each replaced copy; the attempt is journaled first.

    A deletion the platform refuses for good (ChannelRefusedError, e.g. a copy older than the
    platform allows) is not repeated: the copy keeps its text and is edited to say it was replaced.
    A transient failure (ChannelError) puts the copy back, and the next tick tries again. An attempt
    cut short by a crash is tried again too: when the platform had already deleted the copy, the
    retry is refused and the copy is kept as replaced, so the copy is never left behind.
    """

    def __init__(
        self, log: Replacements, deleter: Deleter, clock: Clock, *, interval_s: float
    ) -> None:
        self._log = log
        self._deleter = deleter
        self._clock = clock
        self._interval_s = interval_s

    async def run(self) -> None:
        while True:
            await self.tick()
            await self._clock.sleep(self._interval_s)

    async def tick(self) -> None:
        for copy in self._log.superseded():
            self._log.begin_deletion(copy.message_id)
            try:
                await self._deleter.delete(copy.message_ref)
            except ChannelRefusedError as error:
                self._log.keep_replaced(copy.message_id, REPLACED_LINE, str(error))
            except ChannelError:
                self._log.undo_deletion(copy.message_id)
            else:
                self._log.confirm_deletion(copy.message_id)
