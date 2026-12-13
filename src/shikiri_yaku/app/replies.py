from __future__ import annotations

from datetime import UTC
from typing import TYPE_CHECKING, Final, Literal, Protocol

from pydantic import PositiveInt, TypeAdapter, ValidationError

from shikiri_yaku.domain.callback import (
    DECLINE_VERB,
    EXPERT_SELECTION_PREFIX,
    INSTALL_VERB,
    STOP_REMINDERS_VERB,
    decode_callback,
)
from shikiri_yaku.domain.inbound import InboundKind
from shikiri_yaku.domain.outbound import TIME_FORMAT, Purpose, fit, refusal_notice, split_reply
from shikiri_yaku.domain.secrets import secret_form
from shikiri_yaku.domain.signal import Kind
from shikiri_yaku.ports import (
    AgentOption,
    Button,
    EscalationStatus,
    Message,
    ResolutionKind,
    ResolvePayload,
    ShikiruRejectedError,
    ToolError,
    escalation_choices,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from shikiri_yaku.app.commands import Commands
    from shikiri_yaku.app.expert_proposals import ExpertProposals
    from shikiri_yaku.app.expert_turns import ExpertTurns
    from shikiri_yaku.app.goal import GoalCommand
    from shikiri_yaku.app.tool_commands import ToolCommands
    from shikiri_yaku.domain.inbound import Inbound
    from shikiri_yaku.ports import (
        Clock,
        EscalationView,
        InstallReplyHandler,
        Outbox,
        ReplyLog,
        ReplyOrigin,
        ShikiruClient,
        ToolItem,
    )


_ANSWER: Final = "a"
_DETAILS: Final = "d"
_TOOL_CONFIRM: Final = "c"
_CONFIRM: Final = "confirm"
type ConfirmKey = (
    tuple[Literal["confirm"], PositiveInt] | tuple[Literal["confirm"], PositiveInt, PositiveInt]
)
_CONFIRM_KEY = TypeAdapter[ConfirmKey](ConfirmKey)


class ToolItems(Protocol):
    async def items(self) -> Sequence[ToolItem]: ...


def answer_data(number: int, option: int) -> str:
    """Return the callback data of the button that answers the signal with the option."""
    return f"{_ANSWER}:{number}:{option}"


def confirm_message(number: int, kind: str, data: str) -> Message:
    """Return the approval that asks the PO to Confirm a stored accept or cancel."""
    return Message(f"S{number} · Confirm {kind}?", (Button("Confirm", data),))


def confirm_key(op_id: int, event_id: int | None = None) -> str:
    """Return the notice key of an approval; a copy /pending shows again also names its update."""
    if event_id is None:
        return f"{_CONFIRM}:{op_id}"
    return f"{_CONFIRM}:{op_id}:{event_id}"


def _confirm_op(key: str) -> int | None:
    try:
        parts = _CONFIRM_KEY.validate_python(key.split(":"))
    except ValidationError:
        return None
    return parts[1]


class Replies:
    """Apply stored inbound items through their originating messages and journaled resolve ops.

    A tap whose message has no signal is a proposal's *Submit all*, *Reject all* or *View all*,
    or else a *Submit again* of a goal, so it goes to the proposals and then to the goal.
    """

    def __init__(
        self,
        log: ReplyLog,
        outbox: Outbox,
        clock: Clock,
        clients: Mapping[str, ShikiruClient],
        *,
        channel: str,
        max_text: int,
        commands: Commands,
        goal: GoalCommand,
        install_replies: InstallReplyHandler | None = None,
        proposals: ExpertProposals | None = None,
        expert_turns: ExpertTurns | None = None,
        tools: Mapping[str, ToolItems] | None = None,
        tool_actions: ToolCommands | None = None,
    ) -> None:
        self._log = log
        self._outbox = outbox
        self._max_text = max_text
        self._clock = clock
        self._clients = clients
        self._channel = channel
        self._commands = commands
        self._goal = goal
        self._install_replies = install_replies
        self._proposals = proposals
        self._expert_turns = expert_turns
        self._tools: Mapping[str, ToolItems] = {} if tools is None else tools
        self._tool_actions = tool_actions

    async def handle(self, item: Inbound) -> None:  # noqa: C901 -- routes each inbound kind
        # keep: a file outside an Expert room is ignored, even when its caption reads as a command
        if item.kind == InboundKind.FILE:
            return
        if item.kind == InboundKind.REPLY and self._tool_actions is not None and item.reply_to_ref:
            origin = self._log.origin(self._channel, item.reply_to_ref)
            if (
                origin is not None
                and origin.signal.kind is Kind.TOOL_QUESTION
                and origin.purpose == Purpose.QUESTION
                and item.text
                and item.command is None
            ):
                await self._answer(item, origin, text=item.text)
                return
        if item.kind == InboundKind.TEXT or item.command is not None:
            await self._commands.handle(item)
            return
        reference = item.reply_to_ref if item.kind == InboundKind.REPLY else item.message_ref
        origin = None if reference is None else self._log.origin(self._channel, reference)
        if origin is None:
            if item.kind == InboundKind.TAP:
                selecting = (item.data or "").startswith(EXPERT_SELECTION_PREFIX)
                if selecting and await self._commands.tap(item):
                    return
                web = self._expert_turns is not None and await self._expert_turns.web_tap(item)
                if not web and not await self._proposal_tap(item):
                    await self._goal.tap(item)
            return
        if item.kind == InboundKind.REPLY:
            if origin.purpose == Purpose.QUESTION and item.text:
                await self._answer(item, origin, text=item.text)
            return
        await self._tap(item, origin)

    async def _proposal_tap(self, item: Inbound) -> bool:
        return self._proposals is not None and await self._proposals.tap(item)

    async def _tap(self, item: Inbound, origin: ReplyOrigin) -> None:  # noqa: C901 -- callback kinds share origin validation
        if not item.data or item.data not in {button.data for button in origin.message.buttons}:
            return
        try:
            tap = decode_callback(item.data)
        except ValidationError:
            return
        verb, number, *options = tap
        if number != origin.number:
            return
        if verb == _ANSWER:
            if origin.purpose == Purpose.QUESTION:
                await self._answer(item, origin, option=options[0])
            elif origin.purpose == Purpose.APPROVAL:
                await self._confirm(item, origin)
        elif (
            verb == _TOOL_CONFIRM
            and origin.purpose == Purpose.APPROVAL
            and origin.signal.kind is Kind.TOOL_QUESTION
        ):
            await self._tool_answer(item, origin, option=options[0], confirmed=True)
        elif verb == _DETAILS and origin.purpose == Purpose.QUESTION:
            await self._details(item, origin)
        elif verb == STOP_REMINDERS_VERB and origin.purpose == Purpose.NOTICE:
            self._log.stop_notice(origin.number, self._clock.now())
        elif origin.purpose == Purpose.APPROVAL:
            await self._install_tap(item, origin, verb, options[0] if options else None)

    async def _install_tap(
        self, item: Inbound, origin: ReplyOrigin, verb: str, op_id: int | None
    ) -> None:
        if self._install_replies is None or op_id is None:
            return
        if verb == INSTALL_VERB:
            await self._install_replies.handle(item, origin, verb=INSTALL_VERB, op_id=op_id)
        elif verb == DECLINE_VERB:
            await self._install_replies.handle(item, origin, verb=DECLINE_VERB, op_id=op_id)

    async def _open_escalation(self, item: Inbound, origin: ReplyOrigin) -> EscalationView | None:
        signal = origin.signal
        if signal.escalation_id is None:
            return None
        view = await self._clients[signal.project].get_escalation(signal.escalation_id)
        if view is not None and view.escalation.status != EscalationStatus.OPEN:
            self._already_resolved(item, origin)
            return None
        return view

    async def _answer(
        self,
        item: Inbound,
        origin: ReplyOrigin,
        *,
        option: int | None = None,
        text: str | None = None,
    ) -> None:
        signal = origin.signal
        if signal.kind is Kind.TOOL_QUESTION:
            await self._tool_answer(item, origin, option=option, text=text)
            return
        view = await self._open_escalation(item, origin)
        if view is None:
            return
        kind = ResolutionKind.ANSWER
        label = text or kind
        if option is not None:
            choice = next(
                (choice for choice in escalation_choices(view) if choice.number == option), None
            )
            if choice is None:
                return
            value = choice.value
            if isinstance(value, AgentOption):
                if value.needs_input:
                    self._input(item, origin)
                    return
                label = value.label
                text = f"{label} ({value.consequences})" if value.consequences else label
            else:
                kind = value.kind
                if kind == ResolutionKind.ANSWER:
                    self._input(item, origin)
                    return
                label = kind
        if kind not in {resolution.kind for resolution in view.resolutions}:
            return
        payload = ResolvePayload(
            number=origin.number,
            project=signal.project,
            task_id=signal.task_id,
            reason=signal.reason,
            escalation_id=view.escalation.id,
            kind=kind,
            text=text,
            label=label,
        )
        await self._resolve(item, origin, payload)

    async def _tool_answer(  # noqa: C901, PLR0911 -- each refusal ends the answer
        self,
        item: Inbound,
        origin: ReplyOrigin,
        *,
        option: int | None = None,
        text: str | None = None,
        confirmed: bool = False,
    ) -> None:
        actions = self._tool_actions
        reader = self._tools.get(origin.signal.project)
        if actions is None or reader is None:
            return
        if actions.replay(item.id):
            return
        if self._goal.replay_tool(item.id):
            return
        if not actions.is_open(origin.number):
            self._queue(
                origin,
                Message(f"S{origin.number} · No longer open."),
                Purpose.NOTICE,
                key=f"tool-closed:{item.id}",
            )
            return
        try:
            items = await reader.items()
        except ToolError:
            self._tool_unreadable(item, origin, "Not sent: the tool did not answer. Try again.")
            return
        current = next((entry for entry in items if entry.id == origin.signal.source_id), None)
        if current is None:
            self._queue(
                origin,
                Message(f"S{origin.number} · No longer open."),
                Purpose.NOTICE,
                key=f"tool-closed:{item.id}",
            )
            return
        choice = (
            next((c for c in current.choices if c.needs_text), None)
            if option is None
            else (current.choices[option - 1] if 0 < option <= len(current.choices) else None)
        )
        if choice is None:
            if option is None:
                self._queue(
                    origin,
                    Message(f"S{origin.number} · Choose a button."),
                    Purpose.NOTICE,
                    key=f"tool-choose:{item.id}",
                )
            return
        if choice.needs_text and text is None:
            self._input(item, origin)
            return
        if (choice.confirm or choice.task is not None) and not confirmed:
            detail = (
                "" if choice.task is None else f"\n{choice.task.component}\n{choice.task.request}"
            )
            self._queue_confirm(
                item,
                origin,
                f"S{origin.number} · Confirm {choice.label}?{detail}",
                f"{_TOOL_CONFIRM}:{origin.number}:{option}",
            )
            return
        if choice.task is not None:
            await self._goal.submit_tool(
                item, origin.number, choice.label, choice.task.component, choice.task.request
            )
            return
        await actions.act(item, origin, choice, text)

    def _queue_confirm(self, item: Inbound, origin: ReplyOrigin, text: str, data: str) -> None:
        # keep: screening the whole text first stops a secret that straddles a cut from passing
        parts = [text] if secret_form([text]) is not None else split_reply(text, self._max_text)
        last = len(parts) - 1
        for index, part in enumerate(parts):
            buttons = (Button("Confirm", data),) if index == last else ()
            self._queue(
                origin,
                Message(part, buttons),
                Purpose.APPROVAL,
                key=f"tool-confirm:{item.id}:{index}",
            )

    def _tool_unreadable(self, item: Inbound, origin: ReplyOrigin, text: str) -> None:
        # keep: an unreadable tool journals nothing, so only this notice tells the PO
        self._queue(
            origin,
            Message(f"S{origin.number} · {text}"),
            Purpose.NOTICE,
            key=f"tool-unreadable:{item.id}",
        )

    async def _resolve(self, item: Inbound, origin: ReplyOrigin, payload: ResolvePayload) -> None:
        op_id = self._log.intend_resolve(item.id, payload, self._clock.now())
        if op_id is None:
            self._queue(
                origin,
                Message(refusal_notice(origin.number)),
                Purpose.NOTICE,
                key=f"resolve:{item.id}:refused",
            )
            return
        if payload.kind in {ResolutionKind.ACCEPT, ResolutionKind.CANCEL}:
            self._queue(
                origin,
                confirm_message(origin.number, payload.kind, item.data or ""),
                Purpose.APPROVAL,
                key=confirm_key(op_id),
                slot=confirm_key(op_id),
            )
        else:
            await self._issue(op_id, origin)

    async def _issue(self, op_id: int, origin: ReplyOrigin) -> None:
        payload = self._log.claim_resolve(op_id, self._clock.now())
        if payload is None:
            return
        try:
            ack = await self._clients[payload.project].resolve_escalation(
                payload.escalation_id,
                payload.kind,
                payload.text,
            )
        except ShikiruRejectedError as error:
            if self._log.reject_resolve(op_id, self._clock.now()):
                self._queue(
                    origin,
                    Message(f"S{origin.number} · Shikiru rejected this: {error}"),
                    Purpose.NOTICE,
                    key=f"resolve:{op_id}:rejected",
                )
            return
        self._log.acknowledge_resolve(op_id, ack, self._clock.now())

    def _input(self, item: Inbound, origin: ReplyOrigin) -> None:
        self._queue(
            origin,
            Message(f"S{origin.number} · Reply with your answer.", expects_reply=True),
            Purpose.QUESTION,
            key=f"input:{item.id}",
        )

    async def _confirm(self, item: Inbound, origin: ReplyOrigin) -> None:
        op_id = None if origin.key is None else _confirm_op(origin.key)
        if op_id is None:
            return
        if await self._open_escalation(item, origin) is None:
            return
        if self._log.approve_resolve(op_id, origin.number, self._clock.now()):
            await self._issue(op_id, origin)

    def _already_resolved(self, item: Inbound, origin: ReplyOrigin) -> None:
        recorded = self._log.recorded_resolution(origin.number)
        if recorded is None:
            return
        head = f"S{origin.number} · Already resolved: "
        tail = f" at {recorded.at.astimezone(UTC).strftime(TIME_FORMAT)}"
        label = fit(recorded.label, self._max_text - len(head) - len(tail))
        self._queue(
            origin,
            Message(f"{head}{label}{tail}"),
            Purpose.NOTICE,
            key=f"already:{item.id}",
        )

    async def _details(self, item: Inbound, origin: ReplyOrigin) -> None:
        if origin.signal.kind is Kind.TOOL_QUESTION:
            reader = self._tools.get(origin.signal.project)
            if reader is None:
                return
            try:
                items = await reader.items()
            except ToolError:
                self._tool_unreadable(
                    item,
                    origin,
                    "The tool did not answer, so the details are not shown. Try again.",
                )
                return
            current = next((entry for entry in items if entry.id == origin.signal.source_id), None)
            if current is not None:
                self._show_details(item, origin, current.body)
            return
        if origin.signal.escalation_id is None:
            return
        view = await self._clients[origin.signal.project].get_escalation(
            origin.signal.escalation_id
        )
        if view is None or view.packet is None:
            return
        self._show_details(item, origin, view.packet)

    def _show_details(self, item: Inbound, origin: ReplyOrigin, text: str) -> None:
        if secret_form([text]) is not None:
            self._queue(
                origin,
                Message(refusal_notice(origin.number)),
                Purpose.NOTICE,
                key=f"details:{item.id}:refused",
            )
            return
        for offset in range(0, len(text), self._max_text):
            self._queue(
                origin,
                Message(text[offset : offset + self._max_text]),
                Purpose.NOTICE,
                key=f"details:{item.id}:{offset}",
            )

    def _queue(
        self,
        origin: ReplyOrigin,
        message: Message,
        purpose: Purpose,
        *,
        key: str,
        slot: str | None = None,
    ) -> None:
        self._outbox.queue(
            origin.number,
            purpose,
            [origin.place],
            message,
            key=key,
            now=self._clock.now(),
            slot=slot,
        )
