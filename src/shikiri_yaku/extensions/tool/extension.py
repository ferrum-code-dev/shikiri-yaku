"""The category for questions and notices from tools."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from shikiri_yaku.domain.classification import Category
from shikiri_yaku.domain.extension import Extension, Rule
from shikiri_yaku.domain.outbound import QUESTION_SLOT, Purpose, fit, split_reply
from shikiri_yaku.domain.outcome import Informed, Notified
from shikiri_yaku.domain.signal import Kind
from shikiri_yaku.ports import Button, Message, join_blocks, text_room

QUESTION_KEY = "tool-question"

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from shikiri_yaku.domain.outcome import Outcome
    from shikiri_yaku.domain.signal import Signal
    from shikiri_yaku.ports import Clock, Outbox, Places, SignalNumbers, ToolItem


class ItemsReader(Protocol):
    async def items(self) -> Sequence[ToolItem]: ...


class ToolHandler:
    """Show a tool's current question or a recorded notice."""

    def __init__(
        self,
        tools: Mapping[str, ItemsReader],
        numbers: SignalNumbers,
        outbox: Outbox,
        clock: Clock,
        places: Places,
        *,
        max_text: int,
        label_max_chars: int,
    ) -> None:
        self._tools = tools
        self._numbers = numbers
        self._outbox = outbox
        self._clock = clock
        self._places = places
        self._max_text = max_text
        self._label_max_chars = label_max_chars

    async def handle(self, signal: Signal) -> Outcome:
        number = self._numbers.number_of(signal)
        if number is None:
            raise LookupError(signal.id)
        places = self._places.for_signal(signal.project, signal.kind)
        heading = f"S{number} · {signal.project}"
        if signal.kind is Kind.TOOL_NOTICE:
            for index, part in enumerate(
                split_reply(signal.text, text_room(heading, self._max_text))
            ):
                self._outbox.queue(
                    number,
                    Purpose.NOTICE,
                    places,
                    Message(part, heading=heading),
                    key=f"tool:{number}:{index}",
                    now=self._clock.now(),
                )
            return Informed("sent the tool notice")
        items = await self._tools[signal.project].items()
        item = next((item for item in items if item.id == signal.source_id and item.choices), None)
        if item is None:
            raise LookupError(signal.id)
        self.reshow(number, signal, item, key=f"{QUESTION_KEY}:{number}")
        return Notified("sent the tool question")

    def reshow(self, number: int, signal: Signal, item: ToolItem, *, key: str) -> None:
        """Show a listed question using its existing signal number and a delivery key."""
        places = self._places.for_signal(signal.project, signal.kind)
        heading = f"S{number} · {signal.project}"
        lines: list[str] = []
        buttons: list[Button] = []
        for position, choice in enumerate(item.choices, 1):
            mark = "★ " if choice.recommended else ""
            label = f"{mark}{position}. {choice.label}"
            lines.append(f"{label} ({choice.consequences})" if choice.consequences else label)
            buttons.append(Button(fit(label, self._label_max_chars), f"a:{number}:{position}"))
        choices = "\n".join(lines)
        body = join_blocks(item.title, item.body, choices)
        room = text_room(heading, self._max_text)
        if len(body) > room:
            fixed = join_blocks(item.title, choices)
            body_room = max(0, room - len(fixed) - len("\n\n"))
            shortened = fit(item.body, body_room) if body_room else ""
            body = fit(join_blocks(item.title, shortened, choices), room)
            buttons.append(Button("Details", f"d:{number}"))
        self._outbox.queue(
            number,
            Purpose.QUESTION,
            places,
            Message(body, tuple(buttons), heading),
            key=key,
            now=self._clock.now(),
            slot=QUESTION_SLOT,
        )


def tool_extension(
    tools: Mapping[str, ItemsReader],
    numbers: SignalNumbers,
    outbox: Outbox,
    clock: Clock,
    places: Places,
    *,
    max_text: int,
    label_max_chars: int,
) -> Extension:
    """Register the tool handler before the product catch-all."""
    return Extension(
        Category("tool"),
        (Rule(kinds=frozenset({Kind.TOOL_QUESTION, Kind.TOOL_NOTICE})),),
        ToolHandler(
            tools,
            numbers,
            outbox,
            clock,
            places,
            max_text=max_text,
            label_max_chars=label_max_chars,
        ),
        stands_on_failure=lambda signal: signal.kind is Kind.TOOL_QUESTION,
    )
