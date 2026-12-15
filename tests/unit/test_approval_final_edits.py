"""Buttons are removed after an approval tap even when the edit fails after the tap."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from pydantic import TypeAdapter

from shikiri_yaku.adapters.telegram import MESSAGE_TEXT_LIMIT, telegram_place
from shikiri_yaku.app.copy_editor import CopyEditor
from shikiri_yaku.app.goal import GoalCommand
from shikiri_yaku.app.submit import Submitter
from shikiri_yaku.domain.callback import decline_data, install_data, submit_data
from shikiri_yaku.domain.classification import InstallProposal, Verdict
from shikiri_yaku.domain.inbound import Inbound, InboundKind
from shikiri_yaku.domain.outbound import Purpose
from shikiri_yaku.domain.place import Place
from shikiri_yaku.domain.recipes import InstallOpPayload
from shikiri_yaku.extensions.infrastructure.install import InstallApprovalPresenter
from shikiri_yaku.extensions.infrastructure.install_replies import (
    InstallApprovalReplies,
)
from shikiri_yaku.extensions.infrastructure.rules import INFRASTRUCTURE
from shikiri_yaku.journal import (
    Database,
    JournalFinalEdits,
    JournalOutbox,
    MessageStore,
    OpStore,
    SignalStore,
)
from shikiri_yaku.journal.replies import JournalReplies
from shikiri_yaku.journal.signals import NewSignal
from shikiri_yaku.journal.submits import JournalSubmits
from shikiri_yaku.ports import (
    Ack,
    AckStatus,
    Button,
    ChannelError,
    ChannelRefusedError,
    EscalationView,
    Message,
    ShikiruLinkDownError,
    TaskDetail,
)
from tests.support.places import FixedPlaces

if TYPE_CHECKING:
    from collections.abc import Generator

    from shikiri_yaku.domain.signal import Signal
    from shikiri_yaku.ports import ShikiruClient

NOW = datetime(2026, 10, 28, 9, 0, tzinfo=UTC)
OWNER = Place("telegram", "1001")


class Clock:
    def __init__(self, at: datetime = NOW) -> None:
        self.at = at

    def now(self) -> datetime:
        return self.at

    async def sleep(self, seconds: float) -> None:
        del seconds
        raise NotImplementedError


class Client:
    def __init__(self) -> None:
        fixture_path = Path(__file__).parents[1] / "fixtures/shikiru/get_escalation.json"
        self.view = EscalationView.model_validate(json.loads(fixture_path.read_text())["result"])

    async def get_escalation(self, escalation_id: str) -> EscalationView:
        del escalation_id
        return self.view

    async def get_task(self, task_id: str) -> TaskDetail | None:
        del task_id
        return None


class Forwarder:
    def __init__(self) -> None:
        self.calls: list[int] = []

    async def forward(
        self,
        number: int,
        signal: Signal,
        note: str,
        suggestion: str,
        *,
        standing: bool,
    ) -> bool:
        del signal, note, suggestion, standing
        self.calls.append(number)
        return False


class Runner:
    def __init__(self) -> None:
        self.started: list[int] = []

    def start(self, op_id: int) -> None:
        self.started.append(op_id)

    def running(self, op_id: int) -> bool:
        return op_id in self.started


class EditChannel:
    def __init__(self, database: Database, failures: dict[str, Exception] | None = None) -> None:
        self._database = database
        self.failures = failures or {}
        self.edits: list[tuple[str, Message]] = []

    async def send(self, place: Place, message: Message) -> str:
        raise NotImplementedError

    async def edit(self, message_ref: str, message: Message) -> None:
        ref = message_ref
        self.edits.append((ref, message))
        if ref in self.failures:
            raise self.failures.pop(ref)

    async def delete(self, message_ref: str) -> None:
        raise NotImplementedError


class Reporter:
    def report(self, line: str) -> None:
        raise AssertionError(line)


class Harness:
    def __init__(self) -> None:
        self.database = Database.open(":memory:")
        self.signals = SignalStore(self.database)
        self.number = self.signals.insert_if_absent(
            NewSignal(
                "api:escalation:E-1",
                "api",
                "escalation",
                "decision_required",
                "question",
                "T-1",
                "E-1",
            ),
            NOW,
        ).row_id
        self.messages = MessageStore(self.database, Reporter())
        self.outbox = JournalOutbox(self.database, self.messages)
        self.ops = OpStore(self.database)
        self.client = Client()
        self.clients = {"api": cast("ShikiruClient", self.client)}
        self.clock = Clock()
        self.forwarder = Forwarder()
        self.runner = Runner()
        self.final = JournalFinalEdits(
            self.database,
            JournalReplies(self.database, self.signals, self.ops, channel_name="telegram"),
            max_text=MESSAGE_TEXT_LIMIT,
        )
        self.signals.classify(
            self.number,
            category=INFRASTRUCTURE,
            classified_by="reasoner",
            verdict=Verdict.HOST_TOOL,
            handler="infrastructure",
            now=NOW,
            install_proposal=InstallProposal(
                tool="ffmpeg", manager="brew", package="ffmpeg", why="needed"
            ),
        )
        stored = self.signals.get(self.number)
        assert stored is not None
        signal = stored.to_signal()
        self.signal = signal
        payload = InstallOpPayload(
            number=self.number,
            escalation_id="E-1",
            tool="ffmpeg",
            manager="brew",
            package="ffmpeg",
            why="needed",
            argv=("brew", "install", "ffmpeg"),
        )
        self.op = self.ops.intend_install(f"install:{signal.id}", signal, payload, NOW)
        presenter = InstallApprovalPresenter()
        msg = presenter.render(self.op.id, payload)
        self.approval_key = f"install:{self.op.id}"
        self.approval_ref = "1001/42"
        self.outbox.queue(
            self.number,
            Purpose.APPROVAL,
            [OWNER],
            msg,
            key=self.approval_key,
            now=NOW,
            slot="install",
        )
        row = self.database.connection.execute(
            "SELECT id FROM messages WHERE notice_key = ? AND delivery = 'pending'",
            (self.approval_key,),
        ).fetchone()
        assert row is not None
        self.messages.confirm_delivery(row["id"], self.approval_ref)

    def replies(self) -> InstallApprovalReplies:
        return InstallApprovalReplies(
            self.ops,
            self.clients,
            self.forwarder,
            self.outbox,
            self.clock,
            approval_expiry_h=24,
            runner=self.runner,
            final=self.final,
        )

    def tap(self, verb: str) -> None:
        data = (
            install_data(self.number, self.op.id)
            if verb == "i"
            else decline_data(self.number, self.op.id)
        )
        item = Inbound(
            id=2,
            key="2",
            kind=InboundKind.TAP,
            sender="1001",
            place=telegram_place(1001),
            message_ref=self.approval_ref,
            data=data,
        )
        origin = JournalReplies(
            self.database, self.signals, self.ops, channel_name="telegram"
        ).origin("telegram", self.approval_ref)
        assert origin is not None
        asyncio.run(self.replies().handle(item, origin, verb=verb, op_id=self.op.id))  # type: ignore[arg-type]

    def editor(self, channel: EditChannel) -> CopyEditor:
        return CopyEditor(
            self.final,
            self.messages,
            channel,
            channel,
            self.clock,
            interval_s=1,
        )

    def final_body(self) -> Message | None:
        row = self.database.connection.execute(
            "SELECT final_body FROM messages WHERE notice_key = ? AND delivery = 'sent'",
            (self.approval_key,),
        ).fetchone()
        if row is None or row["final_body"] is None:
            return None
        return TypeAdapter(Message).validate_json(row["final_body"])

    def original_body(self) -> Message | None:
        row = self.database.connection.execute(
            "SELECT body FROM messages WHERE notice_key = ? AND delivery = 'sent'",
            (self.approval_key,),
        ).fetchone()
        if row is None or row["body"] is None:
            return None
        return TypeAdapter(Message).validate_json(row["body"])


@pytest.fixture
def harness() -> Generator[Harness]:
    h = Harness()
    yield h
    h.database.close()


def test_install_tap_settles_approval_without_buttons(harness: Harness) -> None:
    channel = EditChannel(harness.database)
    original = harness.original_body()
    assert original is not None
    harness.tap("i")
    assert harness.runner.started == [harness.op.id]
    final = harness.final_body()
    assert final is not None
    assert final.buttons == ()
    assert final.text != ""
    assert final.text != original.text
    asyncio.run(harness.editor(channel).tick())
    assert len(channel.edits) == 1
    ref, msg = channel.edits[0]
    assert ref == harness.approval_ref
    assert msg.buttons == ()


def test_decline_tap_settles_approval_without_buttons(harness: Harness) -> None:
    channel = EditChannel(harness.database)
    original = harness.original_body()
    assert original is not None
    harness.tap("x")
    assert harness.forwarder.calls == [harness.number]
    final = harness.final_body()
    assert final is not None
    assert final.buttons == ()
    assert final.text != ""
    assert final.text != original.text
    asyncio.run(harness.editor(channel).tick())
    assert len(channel.edits) == 1
    assert channel.edits[0][1].buttons == ()


def test_failed_edit_does_not_block_install_op(harness: Harness) -> None:
    channel = EditChannel(harness.database, failures={harness.approval_ref: ChannelError("down")})
    harness.tap("i")
    assert harness.runner.started == [harness.op.id]
    op = harness.ops.install_op(harness.op.id)
    assert op is not None
    assert op.state == "approved"
    asyncio.run(harness.editor(channel).tick())
    row = harness.database.connection.execute(
        "SELECT final_edited FROM messages WHERE notice_key = ?", (harness.approval_key,)
    ).fetchone()
    assert row["final_edited"] == 0
    channel2 = EditChannel(harness.database)
    asyncio.run(harness.editor(channel2).tick())
    row = harness.database.connection.execute(
        "SELECT final_edited FROM messages WHERE notice_key = ?", (harness.approval_key,)
    ).fetchone()
    assert row["final_edited"] == 1
    assert len(channel2.edits) == 1
    assert channel2.edits[0][1].buttons == ()


def test_failed_edit_does_not_block_decline_op(harness: Harness) -> None:
    channel = EditChannel(
        harness.database, failures={harness.approval_ref: ChannelRefusedError("gone")}
    )
    harness.tap("x")
    assert harness.forwarder.calls == [harness.number]
    op = harness.ops.install_op(harness.op.id)
    assert op is not None
    assert op.state == "declined"
    asyncio.run(harness.editor(channel).tick())
    asyncio.run(harness.editor(channel).tick())
    row = harness.database.connection.execute(
        "SELECT final_edited, refusal FROM messages WHERE notice_key = ?", (harness.approval_key,)
    ).fetchone()
    assert row["final_edited"] == 1
    assert row["refusal"] == "gone"
    assert len(channel.edits) == 1


def test_stale_decline_does_not_strip_forwarded_question(harness: Harness) -> None:
    harness.tap("x")
    question_key = "forward:1"
    question_ref = "1001/99"
    harness.outbox.queue(
        harness.number,
        Purpose.QUESTION,
        [OWNER],
        Message("Question?", (Button("Option", "a:1:1"),)),
        key=question_key,
        now=NOW,
    )
    row = harness.database.connection.execute(
        "SELECT id FROM messages WHERE notice_key = ? AND delivery = 'pending'",
        (question_key,),
    ).fetchone()
    assert row is not None
    harness.messages.confirm_delivery(row["id"], question_ref)
    harness.tap("x")
    qrow = harness.database.connection.execute(
        "SELECT final_body FROM messages WHERE notice_key = ? AND delivery = 'sent'",
        (question_key,),
    ).fetchone()
    assert qrow is not None
    assert qrow["final_body"] is None
    channel = EditChannel(harness.database)
    asyncio.run(harness.editor(channel).tick())
    assert all(ref != question_ref for ref, _ in channel.edits)


class GoalHarness:
    def __init__(self) -> None:
        self.database = Database.open(":memory:")
        self.messages = MessageStore(self.database, Reporter())
        self.outbox = JournalOutbox(self.database, self.messages)
        self.ops = OpStore(self.database)
        self.signals = SignalStore(self.database)
        self.clock = Clock()
        self.answer: object = Ack(
            id=7, status=AckStatus.DONE, result={"task_id": "T-9"}, message=None
        )
        self.requests: list[str] = []
        harness = self

        class FakeClient:
            async def submit_task(self, request: str, mode: str | None = None):
                del mode
                harness.requests.append(request)
                ans = harness.answer
                if isinstance(ans, Exception):
                    raise ans
                return ans  # type: ignore[return-value]

        clients = {"api": cast("ShikiruClient", FakeClient())}
        self.clients = clients
        submits = JournalSubmits(self.database, self.ops, channel_name="telegram")
        self.submits = submits
        submitter = Submitter(submits, clients, self.clock)
        goal = GoalCommand(
            submitter,
            JournalReplies(self.database, self.signals, self.ops, channel_name="telegram"),
            clients,
            self.outbox,
            self.clock,
            places=FixedPlaces([]),
            max_text=MESSAGE_TEXT_LIMIT,
            tool_names=("desk",),
            final=JournalFinalEdits(
                self.database,
                JournalReplies(self.database, self.signals, self.ops, channel_name="telegram"),
                max_text=MESSAGE_TEXT_LIMIT,
            ),
        )
        self.goal = goal

    def send_unknown(self) -> tuple[int, str]:
        self.answer = ShikiruLinkDownError("link down")
        item = Inbound(
            id=1,
            key="1",
            kind=InboundKind.TEXT,
            sender="1001",
            place=telegram_place(1001),
            message_ref="1001/90",
            text="/submit api Add the export",
        )
        asyncio.run(self.goal.handle(item))
        [op] = self.submits.unfinished()
        [pending] = self.outbox.pending()
        ref = f"M-{pending.message_id}"
        self.outbox.confirm(pending.message_id, ref)
        self.answer = Ack(id=7, status=AckStatus.DONE, result={"task_id": "T-9"}, message=None)
        return op.id, ref

    def tap(self, prompt_id: int, ref: str) -> None:
        item = Inbound(
            id=2,
            key="2",
            kind=InboundKind.TAP,
            sender="1001",
            place=telegram_place(1001),
            message_ref=ref,
            data=submit_data(prompt_id),
        )
        asyncio.run(self.goal.tap(item))

    def editor(self, channel: EditChannel) -> CopyEditor:
        final = JournalFinalEdits(
            self.database,
            JournalReplies(self.database, self.signals, self.ops, channel_name="telegram"),
            max_text=MESSAGE_TEXT_LIMIT,
        )
        return CopyEditor(final, self.messages, channel, channel, self.clock, interval_s=1)

    def prompt_final(self, prompt_id: int) -> Message | None:
        row = self.database.connection.execute(
            "SELECT final_body FROM messages WHERE notice_key = ? AND delivery = 'sent'",
            (f"submit:{prompt_id}",),
        ).fetchone()
        if row is None or row["final_body"] is None:
            return None
        return TypeAdapter(Message).validate_json(row["final_body"])


@pytest.fixture
def goal_harness() -> Generator[GoalHarness]:
    h = GoalHarness()
    yield h
    h.database.close()


def test_submit_again_removes_buttons_on_prompt(goal_harness: GoalHarness) -> None:
    prompt, ref = goal_harness.send_unknown()
    channel = EditChannel(goal_harness.database)
    goal_harness.tap(prompt, ref)
    final = goal_harness.prompt_final(prompt)
    assert final is not None
    assert final.buttons == ()
    asyncio.run(goal_harness.editor(channel).tick())
    assert any(r == ref and m.buttons == () for r, m in channel.edits)


def test_failed_edit_does_not_block_submit_again(goal_harness: GoalHarness) -> None:
    prompt, ref = goal_harness.send_unknown()
    channel = EditChannel(goal_harness.database, failures={ref: ChannelError("down")})
    goal_harness.tap(prompt, ref)
    asyncio.run(goal_harness.editor(channel).tick())
    row = goal_harness.database.connection.execute(
        "SELECT final_edited FROM messages WHERE notice_key = ?", (f"submit:{prompt}",)
    ).fetchone()
    assert row["final_edited"] == 0
    channel2 = EditChannel(goal_harness.database)
    asyncio.run(goal_harness.editor(channel2).tick())
    row = goal_harness.database.connection.execute(
        "SELECT final_edited FROM messages WHERE notice_key = ?", (f"submit:{prompt}",)
    ).fetchone()
    assert row["final_edited"] == 1
