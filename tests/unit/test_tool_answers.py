from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, cast

import pytest

from shikiri_yaku.adapters.telegram import MESSAGE_TEXT_LIMIT, telegram_place
from shikiri_yaku.app.health_source import HealthSource
from shikiri_yaku.app.replies import Replies
from shikiri_yaku.app.tool_commands import ToolCommands
from shikiri_yaku.app.tools import ToolSync
from shikiri_yaku.bootstrap import goal_command
from shikiri_yaku.domain.inbound import Inbound, InboundKind
from shikiri_yaku.domain.outbound import Purpose
from shikiri_yaku.domain.tool_op import ToolCommandPayload
from shikiri_yaku.journal import CursorStore, JournalSources
from shikiri_yaku.journal.ops import OpStore
from shikiri_yaku.journal.signals import SignalState
from shikiri_yaku.journal.submits import JournalSubmits
from shikiri_yaku.journal.tool_ops import JournalToolOps
from shikiri_yaku.journal.tools import JournalTools
from shikiri_yaku.ports import (
    Button,
    Message,
    ShikiruClient,
    ShikiruLinkDownError,
    ShikiruRejectedError,
    SubmitPayload,
    TaskRequest,
    ToolChoice,
    ToolDownError,
    ToolError,
    ToolItem,
    ToolRefusedError,
)
from tests.support.places import FixedPlaces
from tests.unit.test_goal import _Client as SubmitClient  # pyright: ignore[reportPrivateUsage]
from tests.unit.test_replies import NOW, Clock, Harness
from tests.unit.test_tools_integration import FakeTool

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


class Tool(FakeTool):
    def __init__(self) -> None:
        super().__init__()
        self.acts: list[tuple[str, str, str | None]] = []
        self.error: Exception | None = None

    async def act(self, item_id: str, choice: str, text: str | None, delivery_id: str) -> str:
        del delivery_id
        self.acts.append((item_id, choice, text))
        if self.error is not None:
            raise self.error
        self.listed = []
        return "accepted"


class AnswerHarness:
    def __init__(self, choice: ToolChoice) -> None:
        self.h = Harness()
        self.tool = Tool()
        self.tool.listed = [ToolItem("q", "Question", "body", (choice,))]
        db = self.h.database
        clock = Clock(NOW)
        JournalTools(db).record("desk", self.tool.listed, NOW)
        stored = self.h.signals.by_id("desk:tool_question:q")
        assert stored is not None
        self.number = stored.number
        health = HealthSource(
            "desk", JournalSources(CursorStore(db, self.h.signals), self.h.signals), clock, 1
        )
        sync = ToolSync(
            "desk", self.tool, JournalTools(db), health, clock, interval_s=1, timeout_s=1
        )
        self.log = JournalToolOps(db, OpStore(db), channel_name="telegram")
        self.actions = ToolCommands(
            {"desk": sync}, self.log, self.h.outbox, clock, max_text=MESSAGE_TEXT_LIMIT
        )
        self.client = SubmitClient()
        clients = {"api": cast("ShikiruClient", self.client)}
        self.goal = goal_command(
            db,
            clients,
            self.h.outbox,
            clock,
            FixedPlaces(),
            channel="telegram",
            max_text=MESSAGE_TEXT_LIMIT,
        )
        self.replies = Replies(
            self.h.log(),
            self.h.outbox,
            clock,
            clients,
            channel="telegram",
            max_text=MESSAGE_TEXT_LIMIT,
            commands=self.h.commands(NOW),
            goal=self.goal,
            tools={"desk": sync},
            tool_actions=self.actions,
        )
        row = self.h.messages.record_outbound(
            signal_number=self.number,
            place=telegram_place(1001),
            purpose=Purpose.QUESTION,
            body=Message(
                "question",
                (Button("yes", f"a:{self.number}:1"), Button("Details", f"d:{self.number}")),
            ),
            notice_key="question",
            now=NOW,
        )
        self.h.messages.confirm_delivery(row.row_id, "1001/55")

    def tap(self, event: int, data: str | None = None, ref: str = "1001/55") -> None:
        item = Inbound(
            id=event,
            key=str(event),
            kind=InboundKind.TAP,
            sender="1001",
            place=telegram_place(1001),
            message_ref=ref,
            data=data or f"a:{self.number}:1",
        )
        asyncio.run(self.replies.handle(item))

    def deliver_prompt(self) -> tuple[str, str]:
        [pending] = [p for p in self.h.outbox.pending() if p.message.buttons]
        ref = f"1001/{pending.message_id}"
        self.h.outbox.confirm(pending.message_id, ref)
        return ref, pending.message.buttons[0].data


@pytest.fixture
def make_answer() -> Generator[Callable[[ToolChoice], AnswerHarness]]:
    harnesses: list[AnswerHarness] = []

    def make(choice: ToolChoice) -> AnswerHarness:
        harness = AnswerHarness(choice)
        harnesses.append(harness)
        return harness

    yield make
    for harness in harnesses:
        harness.h.database.close()


@pytest.mark.parametrize(
    ("error", "state", "signal"),
    [
        (None, "confirmed", SignalState.RESOLVED),
        (ToolRefusedError("no"), "failed", SignalState.NEW),
        (ToolDownError("down"), "failed", SignalState.NEW),
        (ToolError("lost"), "unknown", SignalState.NEW),
        (RuntimeError("broken"), "unknown", SignalState.NEW),
        (TimeoutError(), "unknown", SignalState.NEW),
    ],
)
def test_act_result_and_sync_order(
    make_answer: Callable[[ToolChoice], AnswerHarness],
    error: Exception | None,
    state: str,
    signal: SignalState,
) -> None:
    h = make_answer(ToolChoice("yes", "Yes"))
    h.tool.error = error
    h.tap(100)
    op = h.h.database.connection.execute("SELECT state FROM ops WHERE kind = 'tool'").fetchone()
    stored = h.h.signals.get(h.number)
    assert op["state"] == state
    assert stored is not None
    assert stored.state == signal
    if error is None:
        row = h.h.database.connection.execute(
            "SELECT final_line FROM signals WHERE number = ?", (h.number,)
        ).fetchone()
        assert row["final_line"].startswith("Resolved:")
    h.tap(100)
    assert len(h.tool.acts) == 1
    if error is None:
        h.tap(101)
        assert len(h.tool.acts) == 1


def test_confirm_and_reply_answer(make_answer: Callable[[ToolChoice], AnswerHarness]) -> None:
    h = make_answer(ToolChoice("go", "Go", confirm=True))
    h.tap(100)
    assert h.tool.acts == []
    ref, data = h.deliver_prompt()
    h.tap(101, data, ref)
    h.tap(102, data, ref)
    assert len(h.tool.acts) == 1
    other = make_answer(ToolChoice("input", "Input", needs_text=True))
    reply = Inbound(
        id=103,
        key="103",
        kind=InboundKind.REPLY,
        sender="1001",
        place=telegram_place(1001),
        message_ref="1001/77",
        reply_to_ref="1001/55",
        text="forty-two",
    )
    asyncio.run(other.replies.handle(reply))
    assert other.tool.acts == [("q", "input", "forty-two")]


def test_reply_that_is_a_command_never_reaches_the_tool(
    make_answer: Callable[[ToolChoice], AnswerHarness],
) -> None:
    h = make_answer(ToolChoice("input", "Input", needs_text=True))
    reply = Inbound(
        id=103,
        key="103",
        kind=InboundKind.REPLY,
        sender="1001",
        place=telegram_place(1001),
        message_ref="1001/77",
        reply_to_ref="1001/55",
        text="/help",
    )
    asyncio.run(h.replies.handle(reply))
    assert h.tool.acts == []
    assert h.actions.is_open(h.number)
    assert h.h.outbox.pending()


@pytest.mark.parametrize("action", ["tap", "reply", "confirm", "details"])
def test_unreadable_tool_tells_the_po_and_keeps_the_question_open(
    make_answer: Callable[[ToolChoice], AnswerHarness], action: str
) -> None:
    choice = ToolChoice("input", "Input", needs_text=True)
    if action == "confirm":
        choice = ToolChoice("go", "Go", confirm=True)
    elif action != "reply":
        choice = ToolChoice("go", "Go")
    h = make_answer(choice)
    ref, data = "1001/55", f"a:{h.number}:1"
    if action == "confirm":
        h.tap(100)
        ref, data = h.deliver_prompt()
    h.tool.failure = True
    before = len(h.h.outbox.pending())
    if action == "reply":
        reply = Inbound(
            id=101,
            key="101",
            kind=InboundKind.REPLY,
            sender="1001",
            place=telegram_place(1001),
            message_ref="1001/77",
            reply_to_ref="1001/55",
            text="42",
        )
        asyncio.run(h.replies.handle(reply))
    elif action == "details":
        h.tap(101, f"d:{h.number}")
    else:
        h.tap(101, data, ref)
    assert h.tool.acts == []
    assert h.actions.is_open(h.number)
    assert len(h.h.outbox.pending()) == before + 1


@pytest.mark.parametrize("secret", [False, True])
def test_long_task_request_is_split_and_confirmed_in_order(
    make_answer: Callable[[ToolChoice], AnswerHarness], *, secret: bool
) -> None:
    request = "step " * 1000
    if secret:
        # keep: the key straddles the first cut, so screening each part alone would miss it
        request = f"{'x' * 4060}123456789:{'A' * 35}{'x' * 940}"
    h = make_answer(ToolChoice("task", "Task", task=TaskRequest("api", request)))
    h.tap(100)
    parts = h.h.outbox.pending()
    texts = [part.message.text for part in parts]
    if secret:
        assert all("123456789:" not in text for text in texts)
        assert len(parts) == 1
        return
    assert len(texts) > 1
    assert all(len(text) <= MESSAGE_TEXT_LIMIT for text in texts)
    assert [len(part.message.buttons) for part in parts] == [0] * (len(parts) - 1) + [1]
    assert " ".join(texts).split()[-len(request.split()) :] == request.split()
    for part in parts:
        h.h.outbox.confirm(part.message_id, f"1001/{part.message_id}")
    last = parts[-1]
    h.tap(101, last.message.buttons[0].data, f"1001/{last.message_id}")
    assert h.client.requests == [request]


def test_issued_act_is_unknown_after_restart(
    make_answer: Callable[[ToolChoice], AnswerHarness],
) -> None:
    h = make_answer(ToolChoice("go", "Go"))
    payload = ToolCommandPayload(
        action="act",
        place=telegram_place(1001),
        text=None,
        delivery_id="id",
        signal_number=h.number,
        item_id="q",
        choice_key="go",
        choice_label="Go",
    )
    op = h.log.intend(100, "desk", payload, NOW)
    assert h.log.claim(op, NOW)
    h.actions.recover()
    assert (
        h.h.database.connection.execute("SELECT state FROM ops WHERE id = ?", (op.id,)).fetchone()[
            0
        ]
        == "unknown"
    )
    assert h.actions.is_open(h.number)
    assert h.tool.acts == []


@pytest.mark.parametrize("unknown", [False, True])
def test_task_choice_submitted_once_and_resolved(
    make_answer: Callable[[ToolChoice], AnswerHarness], *, unknown: bool
) -> None:
    h = make_answer(ToolChoice("task", "Task", task=TaskRequest("api", "Build it")))
    if unknown:
        h.client.answer = ShikiruLinkDownError("lost")
    h.tap(100)
    ref, data = h.deliver_prompt()
    h.tap(101, data, ref)
    h.tap(102, data, ref)
    h.goal.recover()
    assert h.client.requests == ["Build it"]
    assert h.tool.acts == []
    stored = h.h.signals.get(h.number)
    assert stored is not None
    assert stored.state == SignalState.RESOLVED


def test_restart_resolves_an_issued_tool_task_without_resending(
    make_answer: Callable[[ToolChoice], AnswerHarness],
) -> None:
    h = make_answer(ToolChoice("task", "Task", task=TaskRequest("api", "Build it")))
    log = JournalSubmits(h.h.database, OpStore(h.h.database), channel_name="telegram")
    payload = SubmitPayload(
        component="api",
        request="Build it",
        place=telegram_place(1001),
        tool_signal=h.number,
        tool_label="Task",
    )
    op = log.intend_tool(101, payload, NOW)
    assert op is not None
    assert log.claim(op.id, NOW)
    h.goal.recover()
    recovered = log.get(op.id)
    assert recovered is not None
    assert recovered.status == "unknown"
    assert not h.actions.is_open(h.number)
    h.tap(102)
    assert h.client.requests == []


def test_rejected_task_leaves_question_open(
    make_answer: Callable[[ToolChoice], AnswerHarness],
) -> None:
    h = make_answer(ToolChoice("task", "Task", task=TaskRequest("api", "Build it")))
    h.client.answer = ShikiruRejectedError("no")
    h.tap(100)
    ref, data = h.deliver_prompt()
    h.tap(101, data, ref)
    assert h.actions.is_open(h.number)
