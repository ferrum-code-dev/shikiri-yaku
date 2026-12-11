"""The review handler: tells the PO a pull request is ready for review."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from shikiri_yaku.domain.outbound import TASK_SLOT_PREFIX, Purpose
from shikiri_yaku.domain.outcome import Forward, Notified
from shikiri_yaku.extensions.review.message import review_message
from shikiri_yaku.ports import ShikiruError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from shikiri_yaku.domain.outcome import Outcome
    from shikiri_yaku.domain.signal import Signal
    from shikiri_yaku.ports import Clock, Outbox, Places, ShikiruClient, SignalNumbers

NOTHING_TRIED: Final = "nothing, the pull request of the signal is not on record"
SENT: Final = "sent the review message to the PO"
NOTICE_KEY: Final = "review"


def _slot(signal: Signal) -> str | None:
    """Return the slot of a task's review copies: a newer pull request of the task replaces them.

    The project is part of the slot because two projects may use the same task id in one chat.
    """
    if signal.task_id is None:
        return None
    return f"{TASK_SLOT_PREFIX}{signal.project}:{signal.task_id}:review"


class ReviewHandler:
    """Queues the review message of a signal with its number, so the reminders apply to it.

    The title comes from Shikiru's task; when Shikiru cannot give it, the task id stands in. The
    notice is keyed by the signal, so a handler that runs again for a restarted signal queues
    nothing new.
    """

    def __init__(
        self,
        clients: Mapping[str, ShikiruClient],
        numbers: SignalNumbers,
        outbox: Outbox,
        clock: Clock,
        *,
        product: str,
        places: Places,
        max_text: int,
    ) -> None:
        self._product = product
        self._max_text = max_text
        self._clients = clients
        self._numbers = numbers
        self._outbox = outbox
        self._places = places
        self._clock = clock

    async def handle(self, signal: Signal) -> Outcome:
        pull = signal.pull_request
        if pull is None:
            return Forward(NOTHING_TRIED)
        number = self._numbers.number_of(signal)
        if number is None:
            message = f"{signal.id} is not in the journal"
            raise LookupError(message)
        title = await self._title(signal)
        places = self._places.for_signal(signal.project, signal.kind)
        in_component_place = all(
            self._places.component_of(place) == signal.project for place in places
        )
        self._outbox.queue(
            number,
            Purpose.NOTICE,
            places,
            review_message(
                number,
                signal,
                pull,
                title,
                product=self._product,
                in_component_place=in_component_place,
                max_text=self._max_text,
            ),
            key=f"{NOTICE_KEY}:{number}",
            now=self._clock.now(),
            slot=_slot(signal),
            standing=True,
        )
        return Notified(SENT)

    async def _title(self, signal: Signal) -> str:
        if signal.task_id is None:
            return ""
        try:
            detail = await self._clients[signal.project].get_task(signal.task_id)
        except ShikiruError:
            return signal.task_id
        return signal.task_id if detail is None else detail.task.title
