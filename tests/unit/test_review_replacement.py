"""A task's newer pull request replaces its older review message: the old copy is deleted.

The event source closes the older review, the review handler sends the newer message in the task's
slot, and the replacer deletes the older copy. Another task's review is left alone. A deletion the
platform refuses leaves the old copy edited to the line that says it was replaced.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, cast

import pytest

from shikiri_yaku.adapters.telegram import MESSAGE_TEXT_LIMIT
from shikiri_yaku.app.copy_replacer import CopyReplacer
from shikiri_yaku.app.event_source import EventSource
from shikiri_yaku.domain.outbound import REPLACED_LINE, Purpose
from shikiri_yaku.domain.place import Place
from shikiri_yaku.extensions.review.handler import ReviewHandler
from shikiri_yaku.journal import (
    CursorStore,
    Database,
    Delivery,
    JournalEvents,
    JournalFinalEdits,
    JournalOutbox,
    JournalReplacements,
    MessageStore,
    OpStore,
    SignalState,
    SignalStore,
)
from shikiri_yaku.journal.replies import JournalReplies
from shikiri_yaku.ports import ChannelRefusedError, ShikiruEvent, ShikiruLinkDownError
from tests.support.places import FixedPlaces

if TYPE_CHECKING:
    from collections.abc import Generator

    from shikiri_yaku.ports import ShikiruClient

PROJECT: Final = "api"
NOW: Final = datetime(2026, 10, 29, 9, 0, tzinfo=UTC)
OWNER: Final = Place("telegram", "1001")
PRODUCT: Final = "Shop"


class _Clock:
    def now(self) -> datetime:
        return NOW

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


class _Reporter:
    def report(self, line: str) -> None:
        pytest.fail(line)


class _Deleter:
    def __init__(self, *, refuse: bool = False) -> None:
        self._refuse = refuse
        self.deleted: list[str] = []

    async def delete(self, message_ref: str) -> None:
        self.deleted.append(message_ref)
        if self._refuse:
            message = "older than 48 hours"
            raise ChannelRefusedError(message)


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


def _live_refs(database: Database) -> list[str]:
    rows = database.connection.execute(
        "SELECT platform_message_id FROM messages WHERE purpose = ? AND delivery = ? ORDER BY id",
        (Purpose.NOTICE, Delivery.SENT),
    ).fetchall()
    return [row["platform_message_id"] for row in rows]


class _Flow:
    """The review path of one project, as the composition wires it."""

    def __init__(self, database: Database, client: _Client) -> None:
        self.database = database
        self.client = client
        self.signals = SignalStore(database)
        self.messages = MessageStore(database, _Reporter())
        self.source = EventSource(
            PROJECT,
            cast("ShikiruClient", client),
            JournalEvents(database, CursorStore(database, self.signals), OpStore(database)),
            _Clock(),
            1,
        )
        self.handler = ReviewHandler(
            {PROJECT: cast("ShikiruClient", client)},
            self.signals,
            JournalOutbox(database, self.messages),
            _Clock(),
            product=PRODUCT,
            places=FixedPlaces([OWNER]),
            max_text=MESSAGE_TEXT_LIMIT,
        )

    def poll(self) -> None:
        asyncio.run(self.source.poll())

    def send_review(self, signal_id: str, ref: str) -> int:
        """Handle the review signal as the Router does, then confirm its accepted copy."""
        stored = self.signals.by_id(signal_id)
        assert stored is not None
        asyncio.run(self.handler.handle(stored.to_signal()))
        _deliver(self.database, self.messages, stored.number, ref)
        return stored.number

    def replacer(self, deleter: _Deleter) -> CopyReplacer:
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
    client.events = [_pull(1, "T1", "u1"), _pull(2, "T2", "u2")]
    harness = _Flow(database, client)
    harness.poll()
    harness.send_review("api:pr_review:1", "m1")
    harness.send_review("api:pr_review:2", "m2")
    return harness


def _reopen_task_one(harness: _Flow) -> int:
    harness.client.events.append(_pull(3, "T1", "u1b"))
    harness.poll()
    return harness.send_review("api:pr_review:3", "m3")


def test_the_older_review_of_a_task_is_deleted_and_one_live_copy_remains(
    flow: _Flow, database: Database
) -> None:
    older = _number(database, "api:pr_review:1")
    newer = _reopen_task_one(flow)
    deleter = _Deleter()

    asyncio.run(flow.replacer(deleter).tick())
    asyncio.run(flow.replacer(deleter).tick())

    assert deleter.deleted == ["m1"]
    assert _live_refs(database) == ["m2", "m3"]
    old_signal = SignalStore(database).get(older)
    assert old_signal is not None
    assert old_signal.state is SignalState.CLOSED
    new_signal = SignalStore(database).get(newer)
    assert new_signal is not None
    assert new_signal.state is SignalState.NEW


def test_a_refused_deletion_leaves_the_old_copy_edited_to_say_it_was_replaced(flow: _Flow) -> None:
    _reopen_task_one(flow)
    deleter = _Deleter(refuse=True)

    asyncio.run(flow.replacer(deleter).tick())

    assert deleter.deleted == ["m1"]
    [(ref, message)] = flow.edits()
    assert ref == "m1"
    assert message.buttons == ()
    assert message.text.endswith(REPLACED_LINE)
