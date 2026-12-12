"""Send journaled commands to configured tools at most once per inbound event."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol
from uuid import uuid4

from shikiri_yaku.app.command_reply import queue_command_reply
from shikiri_yaku.domain.secrets import secret_form
from shikiri_yaku.domain.tool_op import ToolCommandPayload
from shikiri_yaku.ports import ToolDownError, ToolError, ToolRefusedError

if TYPE_CHECKING:
    from asyncio import Lock
    from collections.abc import Mapping
    from datetime import datetime

    from shikiri_yaku.domain.inbound import Inbound
    from shikiri_yaku.domain.place import Place
    from shikiri_yaku.domain.tool_op import ToolCommandOp
    from shikiri_yaku.ports import Clock, Outbox, ReplyOrigin, ToolChoice

_INTENDED = "intended"
_ISSUED = "issued"
_CONFIRMED = "confirmed"
_FAILED = "failed"
_UNKNOWN = "unknown"
_UNKNOWN_TEXT = "Outcome unknown; check the tool."


class ToolCommandLog(Protocol):
    def intend(
        self, event_id: int, project: str, payload: ToolCommandPayload, now: datetime
    ) -> ToolCommandOp: ...
    def claim(self, op: ToolCommandOp, now: datetime) -> bool: ...
    def finish(self, op: ToolCommandOp, state: str, response: str, now: datetime) -> bool: ...
    def issued(self) -> list[ToolCommandOp]: ...
    def is_open(self, number: int) -> bool: ...
    def by_event(self, event_id: int) -> ToolCommandOp | None: ...


class ToolCommandPort(Protocol):
    lock: Lock

    async def command(self, text: str, delivery_id: str) -> str: ...
    async def act_locked(
        self, item_id: str, choice: str, text: str | None, delivery_id: str
    ) -> str: ...
    async def sync(self) -> None: ...


class ToolCommands:
    """Record commands before sending and report an uncertain delivery without retrying it."""

    def __init__(
        self,
        tools: Mapping[str, ToolCommandPort],
        log: ToolCommandLog,
        outbox: Outbox,
        clock: Clock,
        *,
        max_text: int,
    ) -> None:
        self._tools = tools
        self._log = log
        self._outbox = outbox
        self._clock = clock
        self._max_text = max_text

    async def send(self, item: Inbound, name: str, text: str) -> None:
        if secret_form([text]) is not None:
            self._reply(item.place, "A secret was refused.", f"tool-refused:{item.id}")
            return
        payload = ToolCommandPayload(place=item.place, text=text, delivery_id=uuid4().hex)
        op = self._log.intend(item.id, name, payload, self._clock.now())
        if op.state == _ISSUED:
            self._finish(op, _UNKNOWN, _UNKNOWN_TEXT)
        elif op.state == _INTENDED and self._log.claim(op, self._clock.now()):
            try:
                response = await self._tools[op.project].command(
                    op.payload.text or "", op.payload.delivery_id
                )
            except ToolRefusedError as error:
                self._finish(op, _FAILED, str(error))
            except ToolDownError:
                self._finish(op, _FAILED, "Not sent; try again.")
            except ToolError:
                self._finish(op, _UNKNOWN, _UNKNOWN_TEXT)
            else:
                self._finish(op, _CONFIRMED, response)
        elif op.payload.response is not None:
            self._reply(op.payload.place, op.payload.response, f"tool-op:{op.id}")

    def is_open(self, number: int) -> bool:
        return self._log.is_open(number)

    def replay(self, event_id: int) -> bool:
        """Finish reporting an already-issued answer without issuing it again."""
        op = self._log.by_event(event_id)
        if op is None or op.state == _INTENDED:
            return False
        if op.state == _ISSUED:
            self._finish(op, _UNKNOWN, _UNKNOWN_TEXT)
        elif op.payload.response is not None:
            self._reply(op.payload.place, op.payload.response, f"tool-op:{op.id}")
        return True

    async def act(
        self, item: Inbound, origin: ReplyOrigin, choice: ToolChoice, text: str | None
    ) -> None:
        """Apply an answer once, recording its outcome before the follow-up sync."""
        if text is not None and secret_form([text]) is not None:
            self._reply(item.place, "A secret was refused.", f"tool-refused:{item.id}")
            return
        tool = self._tools[origin.signal.project]
        async with tool.lock:
            if not self._log.is_open(origin.number):
                self._reply(
                    item.place, f"S{origin.number} · No longer open.", f"tool-closed:{item.id}"
                )
                return
            payload = ToolCommandPayload(
                action="act",
                place=item.place,
                text=text,
                delivery_id=uuid4().hex,
                signal_number=origin.number,
                item_id=origin.signal.source_id,
                choice_key=choice.key,
                choice_label=choice.label,
            )
            op = self._log.intend(item.id, origin.signal.project, payload, self._clock.now())
            if op.state == _ISSUED:
                self._finish(op, _UNKNOWN, _UNKNOWN_TEXT)
            elif op.state == _INTENDED and self._log.claim(op, self._clock.now()):
                try:
                    response = await tool.act_locked(
                        op.payload.item_id or "",
                        op.payload.choice_key or "",
                        op.payload.text,
                        op.payload.delivery_id,
                    )
                except ToolRefusedError as error:
                    self._finish(op, _FAILED, str(error))
                except ToolDownError:
                    self._finish(op, _FAILED, "Not sent; tap again.")
                except ToolError:
                    self._finish(op, _UNKNOWN, _UNKNOWN_TEXT)
                else:
                    self._finish(op, _CONFIRMED, response)
            elif op.payload.response is not None:
                self._reply(op.payload.place, op.payload.response, f"tool-op:{op.id}")
        await tool.sync()

    def recover(self) -> None:
        """Mark each issued command uncertain and report it without sending again."""
        for op in self._log.issued():
            self._finish(op, _UNKNOWN, _UNKNOWN_TEXT)

    def _finish(self, op: ToolCommandOp, state: str, response: str) -> None:
        if secret_form([response]) is not None:
            response = "A secret was refused."
        if self._log.finish(op, state, response, self._clock.now()):
            self._reply(op.payload.place, response, f"tool-op:{op.id}")

    def _reply(self, place: Place, text: str, key: str) -> None:
        queue_command_reply(
            self._outbox, [place], text, key=key, now=self._clock.now(), max_text=self._max_text
        )
