from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, cast

import pytest

from shikiri_yaku.adapters.telegram import MESSAGE_TEXT_LIMIT, telegram_place
from shikiri_yaku.adapters.telegram_topics import TOPIC_OPEN, TelegramPlaces
from shikiri_yaku.app.goal import GoalCommand
from shikiri_yaku.app.submit import Submitter
from shikiri_yaku.domain.inbound import Inbound, InboundKind
from shikiri_yaku.domain.place import Place
from shikiri_yaku.journal import Database, JournalOutbox, MessageStore, OpStore, SignalStore
from shikiri_yaku.journal.replies import JournalReplies
from shikiri_yaku.journal.submits import JournalSubmits
from shikiri_yaku.journal.topics import TopicStore
from shikiri_yaku.ports import (
    Ack,
    AckStatus,
    ShikiruLinkDownError,
    ShikiruRejectedError,
    SubmitStatus,
)

if TYPE_CHECKING:
    from collections.abc import Generator

    from shikiri_yaku.ports import Clock, Message, ShikiruClient

NOW: Final = datetime(2026, 10, 28, 9, 0, tzinfo=UTC)
OWNER: Final = Place("telegram", "1001")
SUBMIT: Final = "/submit api Add the export"
DONE: Final = Ack(id=7, status=AckStatus.DONE, result={"task_id": "T-9"}, message=None)
GROUP: Final = -1005
TOPIC: Final = 77


class _Clock:
    def now(self) -> datetime:
        return NOW


class _Reporter:
    def report(self, line: str) -> None:
        pytest.fail(line)


class _Client:
    def __init__(self) -> None:
        self.answer: Ack | Exception = DONE
        self.requests: list[str] = []

    async def submit_task(self, request: str, mode: str | None = None) -> Ack:
        del mode
        self.requests.append(request)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class _Submit:
    """The /submit path over an in-memory journal and a fake Shikiru client."""

    def __init__(self, database: Database, *, shared_group: bool = False) -> None:
        self.client = _Client()
        self.submits = JournalSubmits(database, OpStore(database), channel_name="telegram")
        self.outbox = JournalOutbox(database, MessageStore(database, _Reporter()))
        clients = {"api": cast("ShikiruClient", self.client)}
        clock = cast("Clock", _Clock())
        replies = JournalReplies(
            database, SignalStore(database), OpStore(database), channel_name="telegram"
        )
        submitter = Submitter(self.submits, clients, clock)
        self.topics = TopicStore(database)
        self.command = GoalCommand(
            submitter,
            replies,
            clients,
            self.outbox,
            clock,
            places=TelegramPlaces(self.topics, owners=(1001,), group_id=GROUP, reconciler=None),
            shared_chat=shared_group,
            max_text=MESSAGE_TEXT_LIMIT,
            tool_names=("desk",),
        )

    def send(self, text: str, update: int = 1, chat: int = 1001, thread: int | None = None) -> None:
        item = Inbound(
            id=update,
            key=str(update),
            kind=InboundKind.TEXT,
            sender="1001",
            place=telegram_place(chat, thread),
            message_ref=f"{chat}/90",
            text=text,
        )
        asyncio.run(self.command.handle(item))

    def tap(self, data: str, ref: str, update: int = 2, chat: int = 1001) -> None:
        asyncio.run(
            self.command.tap(
                Inbound(
                    id=update,
                    key=str(update),
                    kind=InboundKind.TAP,
                    sender="1001",
                    place=telegram_place(chat),
                    message_ref=ref,
                    data=data,
                )
            )
        )

    def flush(self) -> dict[str, Message]:
        """Confirm every pending message as sent, so the journal can match a tap to it."""
        sent: dict[str, Message] = {}
        for pending in self.outbox.pending():
            ref = f"M-{pending.message_id}"
            self.outbox.confirm(pending.message_id, ref)
            sent[ref] = pending.message
        return sent


@pytest.fixture
def submit() -> Generator[_Submit]:
    database = Database.open(":memory:")
    yield _Submit(database)
    database.close()


@pytest.fixture
def shared_submit() -> Generator[_Submit]:
    database = Database.open(":memory:")
    yield _Submit(database, shared_group=True)
    database.close()


def _unknown_submit(submit: _Submit, chat: int = 1001) -> tuple[int, str]:
    """Send a request whose outcome is unknown and flush its question; return the op id and ref."""
    submit.client.answer = ShikiruLinkDownError("link down")
    submit.send(SUBMIT, chat=chat)
    [op] = submit.submits.unfinished()
    [ref] = submit.flush()
    submit.client.answer = DONE
    return op.id, ref


def test_a_submit_is_submitted_once_and_its_task_id_is_reported(submit: _Submit) -> None:
    submit.send(SUBMIT)
    [pending] = submit.outbox.pending()
    assert pending.place == OWNER
    assert "T-9" in pending.message.text
    assert submit.client.requests == ["Add the export"]


def test_a_duplicate_update_submits_once_and_replies_once(submit: _Submit) -> None:
    submit.send(SUBMIT)
    submit.send(SUBMIT)
    assert submit.client.requests == ["Add the export"]
    assert len(submit.outbox.pending()) == 1


@pytest.mark.parametrize(
    "text", ["/submit", "/submit api", "/submit nope Add it", "/submit api   "]
)
def test_a_submit_without_a_known_component_and_request_gets_usage_and_submits_nothing(
    submit: _Submit, text: str
) -> None:
    submit.send(text)
    [pending] = submit.outbox.pending()
    assert "/submit" in pending.message.text
    assert pending.message.buttons == ()
    assert submit.client.requests == []
    assert submit.submits.unfinished() == []


def test_a_rejected_submit_is_reported_as_not_submitted_and_never_asked_about(
    submit: _Submit,
) -> None:
    submit.client.answer = ShikiruRejectedError("no such component")
    submit.send(SUBMIT)
    [pending] = submit.outbox.pending()
    assert pending.message.buttons == ()
    assert submit.submits.unfinished() == []


def test_an_unknown_outcome_is_asked_about_with_a_submit_again_button(submit: _Submit) -> None:
    submit.client.answer = ShikiruLinkDownError("link down")
    submit.send(SUBMIT)
    [op] = submit.submits.unfinished()
    [message] = submit.flush().values()
    assert [button.data for button in message.buttons] == [f"s:{op.id}"]
    assert submit.client.requests == ["Add the export"]


def test_submit_again_retries_the_unknown_submit_and_reports_its_task(submit: _Submit) -> None:
    prompt, ref = _unknown_submit(submit)
    submit.tap(f"s:{prompt}", ref)
    [pending] = submit.outbox.pending()
    assert "T-9" in pending.message.text
    assert submit.client.requests == ["Add the export"] * 2
    original = submit.submits.get(prompt)
    assert original is not None
    assert original.status == SubmitStatus.UNKNOWN
    assert submit.submits.unfinished() == []


def test_a_duplicate_delivery_of_one_tap_retries_once_and_replies_once(submit: _Submit) -> None:
    prompt, ref = _unknown_submit(submit)
    submit.tap(f"s:{prompt}", ref)
    submit.tap(f"s:{prompt}", ref)
    assert submit.client.requests == ["Add the export"] * 2
    assert len(submit.outbox.pending()) == 1


def test_a_tap_that_was_never_offered_retries_nothing(submit: _Submit) -> None:
    prompt, ref = _unknown_submit(submit)
    submit.tap(f"s:{prompt}", "M-missing", update=2)
    submit.tap(f"s:{prompt}", "2002/90", update=3, chat=2002)
    submit.tap("s:999", ref, update=4)
    assert submit.client.requests == ["Add the export"]


def test_submit_again_tapped_in_the_group_retries_and_reports_in_the_group(submit: _Submit) -> None:
    prompt, ref = _unknown_submit(submit, chat=GROUP)
    submit.tap(f"s:{prompt}", ref, chat=GROUP)
    [pending] = submit.outbox.pending()
    assert "T-9" in pending.message.text
    assert pending.place == Place("telegram", str(GROUP))
    assert submit.client.requests == ["Add the export"] * 2


def test_a_submit_in_a_component_topic_is_submitted_to_that_component_in_that_topic(
    submit: _Submit,
) -> None:
    submit.topics.save("api", TOPIC, TOPIC_OPEN)
    submit.send("/submit Add the export", chat=GROUP, thread=TOPIC)
    [pending] = submit.outbox.pending()
    assert pending.place == telegram_place(GROUP, TOPIC)
    assert submit.client.requests == ["Add the export"]


def test_a_submit_in_a_tool_topic_names_the_component(submit: _Submit) -> None:
    submit.topics.save("desk", TOPIC, TOPIC_OPEN)
    submit.send("/submit api Add the export", chat=GROUP, thread=TOPIC)
    [pending] = submit.outbox.pending()
    assert pending.place == telegram_place(GROUP, TOPIC)
    assert submit.client.requests == ["Add the export"]


def test_a_submit_in_the_general_topic_without_a_component_gets_usage_and_submits_nothing(
    submit: _Submit,
) -> None:
    submit.send("/submit fix the export", chat=GROUP)
    [pending] = submit.outbox.pending()
    assert "/submit" in pending.message.text
    assert pending.place == Place("telegram", str(GROUP))
    assert submit.client.requests == []


@pytest.mark.parametrize("text", ["/submit web Add the export", "/submit web"])
def test_with_a_shared_group_a_submit_for_another_component_in_general_gets_no_reply(
    shared_submit: _Submit, text: str
) -> None:
    shared_submit.send(text, chat=GROUP)

    assert shared_submit.outbox.pending() == []
    assert shared_submit.client.requests == []


def test_with_a_shared_group_a_submit_for_this_component_in_general_is_submitted(
    shared_submit: _Submit,
) -> None:
    shared_submit.send(SUBMIT, chat=GROUP)

    [pending] = shared_submit.outbox.pending()
    assert "T-9" in pending.message.text
    assert shared_submit.client.requests == ["Add the export"]
