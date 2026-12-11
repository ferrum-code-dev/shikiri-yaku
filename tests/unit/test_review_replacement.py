"""A pull request announced again replaces its older review message: the old copy is deleted.

The event source closes the older review of the same URL, the review handler sends the newer
message, and the replacer deletes the older copy. A scheduled reminder stays, and only a newer
review signal can replace a review copy. Another pull request, another project and copies sent
before review copies had slots are handled the same way. A deletion the platform refuses leaves
the old copy edited to the line that says it was replaced, and a deletion cut short by a restart
is tried again.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, cast

import pytest

from shikiri_yaku.adapters.telegram import MESSAGE_TEXT_LIMIT
from shikiri_yaku.app.copy_replacer import CopyReplacer
from shikiri_yaku.app.event_source import EventSource
from shikiri_yaku.app.outbox_sender import OutboxSender
from shikiri_yaku.app.scheduler import Scheduler
from shikiri_yaku.domain.outbound import REPLACED_LINE, Purpose
from shikiri_yaku.domain.place import Place
from shikiri_yaku.domain.signal import PullRequest
from shikiri_yaku.extensions.review.handler import ReviewHandler
from shikiri_yaku.journal import (
    CursorStore,
    Database,
    Delivery,
    JournalEvents,
    JournalFinalEdits,
    JournalOutbox,
    JournalReplacements,
    JournalSchedule,
    MessageStore,
    NewSignal,
    OpStore,
    SignalState,
    SignalStore,
)
from shikiri_yaku.journal.replies import JournalReplies
from shikiri_yaku.ports import ChannelRefusedError, Message, ShikiruEvent, ShikiruLinkDownError
from shikiri_yaku.settings import REMINDER_FIRST_H, REMINDER_REPEAT_H
from tests.support.places import FixedPlaces

if TYPE_CHECKING:
    from collections.abc import Generator

    from shikiri_yaku.domain.schedule import Parked
    from shikiri_yaku.ports import ShikiruClient

PROJECT: Final = "api"
NOW: Final = datetime(2026, 10, 29, 9, 0, tzinfo=UTC)
OWNER: Final = Place("telegram", "1001")
PRODUCT: Final = "Shop"
URL: Final = "https://github.com/acme/api/pull/7"
T216_PROJECT: Final = "shikiru"
T216: Final = "T-216"
T216_URL: Final = "https://github.com/ferrum-code-dev/shikiru/pull/16"


class _Clock:
    def __init__(self, moment: datetime = NOW) -> None:
        self.moment = moment

    def now(self) -> datetime:
        return self.moment

    async def sleep(self, seconds: float) -> None:
        del seconds


class _Client:
    """Shikiru's event log, with no task title to give: the review falls back to the task id."""

    def __init__(self) -> None:
        self.events: list[ShikiruEvent] = []

    async def wait_for_events(self, after: int, wait_s: float) -> list[ShikiruEvent]:
        del wait_s
        return [event for event in self.events if event.id > after]

    async def list_escalations(self) -> list[Any]:
        return []

    async def get_task(self, task_id: str) -> None:
        raise ShikiruLinkDownError(task_id)

    async def get_escalation(self, escalation_id: str) -> None:
        del escalation_id


class _Reporter:
    def report(self, line: str) -> None:
        pytest.fail(line)


class _WakeTarget:
    async def wake(self, parked: Parked) -> None:
        del parked


class _Sender:
    def __init__(self) -> None:
        self.sent: list[tuple[Place, Message]] = []

    async def send(self, place: Place, message: Message) -> str:
        self.sent.append((place, message))
        return "m-reminder"


class _Deleter:
    def __init__(self, *, refuse: bool = False) -> None:
        self._refuse = refuse
        self.deleted: list[str] = []

    async def delete(self, message_ref: str) -> None:
        self.deleted.append(message_ref)
        if self._refuse:
            message = "older than 48 hours"
            raise ChannelRefusedError(message)


class _CrashError(Exception):
    """Stands for the process dying in the middle of a deletion."""


class _DiesBeforeTheCall:
    async def delete(self, message_ref: str) -> None:
        del message_ref
        raise _CrashError


@pytest.fixture
def database() -> Generator[Database]:
    memory = Database.open(":memory:")
    yield memory
    memory.close()


def _pull(event_id: int, task_id: str, url: str) -> ShikiruEvent:
    return ShikiruEvent(
        id=event_id,
        ts=NOW,
        task_id=task_id,
        kind="pr_opened",
        message="pr_opened message",
        data={"url": url, "branch": "b", "commits": ["c1"]},
    )


def _event(event_id: int, kind: str, task_id: str, **data: Any) -> ShikiruEvent:
    return ShikiruEvent(
        id=event_id, ts=NOW, task_id=task_id, kind=kind, message=f"{kind} message", data=data
    )


def _deliver(database: Database, messages: MessageStore, number: int, ref: str) -> None:
    """Confirm a signal's pending copies, as the sender does once the platform accepts them."""
    rows = database.connection.execute(
        "SELECT id FROM messages WHERE signal_number = ? AND delivery = ?",
        (number, Delivery.PENDING),
    ).fetchall()
    for row in rows:
        messages.confirm_delivery(row["id"], ref)


def _number(database: Database, signal_id: str) -> int:
    stored = SignalStore(database).by_id(signal_id)
    assert stored is not None
    return stored.number


def _live_refs(database: Database) -> set[str]:
    rows = database.connection.execute(
        "SELECT platform_message_id FROM messages WHERE purpose = ? AND delivery = ?",
        (Purpose.NOTICE, Delivery.SENT),
    ).fetchall()
    return {row["platform_message_id"] for row in rows}


class _Flow:
    """The review path of one project, as the composition wires it."""

    def __init__(self, database: Database, client: _Client, *, project: str = PROJECT) -> None:
        self.database = database
        self.client = client
        self.project = project
        self.signals = SignalStore(database)
        self.messages = MessageStore(database, _Reporter())
        self.journal = JournalEvents(
            database, CursorStore(database, self.signals), OpStore(database)
        )
        self.source = EventSource(
            self.project,
            cast("ShikiruClient", client),
            self.journal,
            _Clock(),
            1,
        )
        self.handler = ReviewHandler(
            {self.project: cast("ShikiruClient", client)},
            self.signals,
            JournalOutbox(database, self.messages),
            _Clock(),
            product=PRODUCT,
            places=FixedPlaces([OWNER]),
            max_text=MESSAGE_TEXT_LIMIT,
        )

    def poll(self) -> None:
        asyncio.run(self.source.poll())

    def advance_past_filtered_events(self, event_id: int) -> None:
        self.journal.record_batch(self.project, [], event_id, None, NOW)

    def send_review(self, signal_id: str, ref: str) -> int:
        """Handle the review signal as the Router does, then confirm its accepted copy."""
        stored = self.signals.by_id(signal_id)
        assert stored is not None
        asyncio.run(self.handler.handle(stored.to_signal()))
        _deliver(self.database, self.messages, stored.number, ref)
        return stored.number

    def announce(self, event_id: int, task_id: str, url: str, ref: str) -> int:
        """Shikiru announces a pull request; the review it raises is sent as `ref`."""
        self.client.events.append(_pull(event_id, task_id, url))
        self.poll()
        return self.send_review(f"{self.project}:pr_review:{event_id}", ref)

    def replacer(self, deleter: Any) -> CopyReplacer:
        return CopyReplacer(
            JournalReplacements(self.database, self.messages, max_text=MESSAGE_TEXT_LIMIT),
            deleter,
            _Clock(),
            interval_s=1,
        )

    def edits(self) -> list[tuple[str, Any]]:
        replies = JournalReplies(
            self.database, self.signals, OpStore(self.database), channel_name="telegram"
        )
        log = JournalFinalEdits(self.database, replies, max_text=MESSAGE_TEXT_LIMIT)
        return [(edit.message_ref, edit.message) for edit in log.to_edit()]


@pytest.fixture
def flow(database: Database) -> _Flow:
    client = _Client()
    client.events = [_pull(1, "T1", URL), _pull(2, "T2", "https://github.com/acme/api/pull/8")]
    harness = _Flow(database, client)
    harness.poll()
    harness.send_review("api:pr_review:1", "m1")
    harness.send_review("api:pr_review:2", "m2")
    return harness


def _tick_twice(replacer: CopyReplacer) -> None:
    asyncio.run(replacer.tick())
    asyncio.run(replacer.tick())


def test_an_announcement_of_the_same_pull_request_deletes_the_older_copy(
    flow: _Flow, database: Database
) -> None:
    older = _number(database, "api:pr_review:1")
    newer = flow.announce(3, "T1", URL, "m3")
    deleter = _Deleter()

    _tick_twice(flow.replacer(deleter))

    assert deleter.deleted == ["m1"]
    assert _live_refs(database) == {"m2", "m3"}
    old_signal = SignalStore(database).get(older)
    assert old_signal is not None
    assert old_signal.state is SignalState.CLOSED
    new_signal = SignalStore(database).get(newer)
    assert new_signal is not None
    assert new_signal.state is SignalState.NEW


def test_a_reminder_stays_and_only_a_reannounced_review_replaces_the_review_copy(
    flow: _Flow, database: Database
) -> None:
    number = _number(database, "api:pr_review:1")
    flow.signals.transition(number, SignalState.NEW, SignalState.HANDLING, NOW)
    flow.signals.transition(number, SignalState.HANDLING, SignalState.FORWARDED, NOW)
    clock = _Clock(NOW + timedelta(hours=REMINDER_FIRST_H))
    schedule = JournalSchedule(database, flow.signals, flow.messages, OpStore(database))
    scheduler = Scheduler(
        schedule,
        _WakeTarget(),
        clock,
        interval_s=1,
        reminder_first_h=REMINDER_FIRST_H,
        reminder_repeat_h=REMINDER_REPEAT_H,
    )
    asyncio.run(scheduler.tick())
    sender = _Sender()
    outbox = JournalOutbox(database, flow.messages)
    asyncio.run(OutboxSender(outbox, sender, clock, interval_s=1).tick())

    assert len(sender.sent) == 1
    assert sender.sent[0][1].text.startswith("Still waiting for your answer:")
    deleter = _Deleter()
    asyncio.run(flow.replacer(deleter).tick())
    assert deleter.deleted == []
    assert _live_refs(database) == {"m1", "m2", "m-reminder"}

    flow.announce(3, "T1", URL, "m3")
    _tick_twice(flow.replacer(deleter))

    assert deleter.deleted == ["m1"]
    assert _live_refs(database) == {"m2", "m-reminder", "m3"}


def test_t216_conflict_retry_reannounces_the_same_pr_and_replaces_its_review_copy(
    database: Database,
) -> None:
    """The observed conflict retry is followed by a second announcement of PR #16."""
    client = _Client()
    client.events = [_pull(5887, T216, T216_URL)]
    flow = _Flow(database, client, project=T216_PROJECT)
    flow.poll()
    older = flow.send_review(f"{T216_PROJECT}:pr_review:5887", "m-5887")

    flow.advance_past_filtered_events(5980)
    client.events.extend(
        [
            _event(
                5981,
                "escalation",
                T216,
                escalation_id="E-71",
                reason="integration_conflict",
            ),
            _event(
                5982,
                "escalation_resolved",
                T216,
                escalation_id="E-71",
                resolution="retry",
            ),
        ]
    )
    flow.poll()
    old_signal = flow.signals.get(older)
    assert old_signal is not None
    assert old_signal.state is SignalState.NEW

    flow.advance_past_filtered_events(6006)
    client.events.append(_pull(6007, T216, T216_URL))
    flow.poll()
    newer = flow.send_review(f"{T216_PROJECT}:pr_review:6007", "m-6007")
    deleter = _Deleter()

    _tick_twice(flow.replacer(deleter))

    assert deleter.deleted == ["m-5887"]
    assert _live_refs(database) == {"m-6007"}
    old_signal = flow.signals.get(older)
    assert old_signal is not None
    assert old_signal.state is SignalState.CLOSED
    new_signal = flow.signals.get(newer)
    assert new_signal is not None
    assert new_signal.state is SignalState.NEW


def test_another_pull_request_of_the_same_task_is_left_alone(
    flow: _Flow, database: Database
) -> None:
    flow.announce(3, "T1", "https://github.com/acme/api/pull/9", "m3")
    deleter = _Deleter()

    _tick_twice(flow.replacer(deleter))

    assert deleter.deleted == []
    assert _live_refs(database) == {"m1", "m2", "m3"}


def test_a_review_of_another_project_with_the_same_url_is_left_alone(
    flow: _Flow, database: Database
) -> None:
    messages = MessageStore(database, _Reporter())
    other = (
        SignalStore(database)
        .insert_if_absent(
            NewSignal(
                "other:pr_review:9",
                "other",
                "pr_review",
                "pr_opened",
                "text",
                "T1",
                pull_request=PullRequest(URL, 1),
            ),
            NOW,
        )
        .row_id
    )
    row = messages.record_outbound(
        signal_number=other,
        place=OWNER,
        purpose=Purpose.NOTICE,
        body=Message("Other project"),
        notice_key="review:other",
        now=NOW,
    )
    messages.confirm_delivery(row.row_id, "mo")

    flow.announce(3, "T1", URL, "m3")
    deleter = _Deleter()
    _tick_twice(flow.replacer(deleter))

    assert deleter.deleted == ["m1"]
    assert _live_refs(database) == {"m2", "mo", "m3"}


def test_a_refused_deletion_leaves_the_old_copy_edited_to_say_it_was_replaced(
    flow: _Flow,
) -> None:
    flow.announce(3, "T1", URL, "m3")
    deleter = _Deleter(refuse=True)

    asyncio.run(flow.replacer(deleter).tick())

    assert deleter.deleted == ["m1"]
    [(ref, message)] = flow.edits()
    assert ref == "m1"
    assert message.buttons == ()
    assert message.text.endswith(REPLACED_LINE)


def test_a_deletion_cut_short_by_a_restart_is_tried_again_and_one_live_copy_remains(
    flow: _Flow, database: Database
) -> None:
    flow.announce(3, "T1", URL, "m3")
    with pytest.raises(_CrashError):
        asyncio.run(flow.replacer(_DiesBeforeTheCall()).tick())

    deleter = _Deleter()
    _tick_twice(flow.replacer(deleter))

    assert deleter.deleted == ["m1"]
    assert _live_refs(database) == {"m2", "m3"}


def test_copies_sent_before_review_copies_had_a_scope_are_replaced_too(database: Database) -> None:
    """Two reviews of one URL that the old behavior left open are both replaced by a new one."""
    client = _Client()
    client.events = [_pull(1, "T1", "u0")]
    flow = _Flow(database, client)
    flow.poll()
    for index, (number, ref) in enumerate(((10, "legacy-a"), (11, "legacy-b"))):
        stored = SignalStore(database).insert_if_absent(
            NewSignal(
                f"{PROJECT}:pr_review:{number}",
                PROJECT,
                "pr_review",
                "pr_opened",
                "text",
                "T1",
                pull_request=PullRequest(URL, 1),
            ),
            NOW,
        )
        if index == 0:
            row = flow.messages.record_outbound(
                signal_number=stored.row_id,
                place=OWNER,
                purpose=Purpose.NOTICE,
                body=Message("Legacy review"),
                notice_key=f"forward:{stored.row_id}",
                now=NOW,
            )
            flow.messages.confirm_delivery(row.row_id, ref)
        else:
            flow.send_review(f"{PROJECT}:pr_review:{number}", ref)

    flow.announce(2, "T1", URL, "m-new")
    deleter = _Deleter()
    _tick_twice(flow.replacer(deleter))

    assert sorted(deleter.deleted) == ["legacy-a", "legacy-b"]
    assert _live_refs(database) == {"m-new"}
    for number in (10, 11):
        stored = SignalStore(database).by_id(f"{PROJECT}:pr_review:{number}")
        assert stored is not None
        assert stored.state is SignalState.CLOSED
