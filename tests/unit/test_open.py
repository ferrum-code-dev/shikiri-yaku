from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Final, cast

import pytest

from shikiri_yaku.adapters.telegram import MESSAGE_TEXT_LIMIT, telegram_place
from shikiri_yaku.app.open_command import OpenCommand
from shikiri_yaku.app.replies import Replies
from shikiri_yaku.bootstrap import goal_command
from shikiri_yaku.domain.inbound import Inbound, InboundKind
from shikiri_yaku.domain.outbound import Purpose
from shikiri_yaku.extensions.tool.extension import ToolHandler
from shikiri_yaku.journal import JournalFinalEdits, JournalReplacements
from shikiri_yaku.journal.open import JournalOpen
from shikiri_yaku.journal.signals import NewSignal, SignalState
from shikiri_yaku.journal.tools import JournalTools
from shikiri_yaku.ports import (
    EscalationStatus,
    ShikiruClient,
    ShikiruLinkDownError,
    ToolChoice,
    ToolItem,
)
from shikiri_yaku.settings import InfrastructureSettings
from tests.support.places import FixedPlaces
from tests.unit.test_replies import NOW, Client, Clock, Harness

if TYPE_CHECKING:
    from collections.abc import Generator

    from shikiri_yaku.ports import EscalationView, Reshower

API_TOPIC: Final = 77
WEB_TOPIC: Final = 78
UNNAMED_TOPIC: Final = 79
TOPICS: Final = {API_TOPIC: "api", WEB_TOPIC: "web"}


class _Silent(Client):
    async def list_escalations(self) -> list[EscalationView]:
        message = "link is down"
        raise ShikiruLinkDownError(message)


class _Raced:
    def __init__(self, view: EscalationView, detail: EscalationView | None) -> None:
        self._view = view
        self._detail = detail

    async def list_escalations(self) -> list[EscalationView]:
        return [self._view]

    async def get_escalation(self, escalation_id: str) -> EscalationView | None:
        assert escalation_id == "E-1"
        return self._detail


class _Other(Client):
    """The client of a second project, whose one open escalation is E-2."""

    def __init__(self) -> None:
        super().__init__()
        escalation = self.view.escalation.model_copy(update={"id": "E-2"})
        self.view = self.view.model_copy(update={"escalation": escalation})

    async def get_escalation(self, escalation_id: str) -> EscalationView:
        assert escalation_id == "E-2"
        return self.view


def _resolved(view: EscalationView) -> EscalationView:
    record = view.escalation.model_copy(update={"status": "resolved"})
    return view.model_copy(update={"escalation": record})


@pytest.fixture
def h() -> Generator[Harness]:
    harness = Harness()
    harness.signals.transition(harness.number, SignalState.NEW, SignalState.FORWARDED, NOW)
    yield harness
    harness.database.close()


def _open(h: Harness, update: int = 700, thread: int | None = None, at: datetime = NOW) -> None:
    replies = Replies(
        h.log(),
        h.outbox,
        Clock(at),
        h.clients,
        channel="telegram",
        commands=h.commands(at, TOPICS),
        goal=goal_command(
            h.database,
            h.clients,
            h.outbox,
            Clock(at),
            FixedPlaces(),
            channel="telegram",
            max_text=MESSAGE_TEXT_LIMIT,
        ),
        max_text=MESSAGE_TEXT_LIMIT,
    )
    asyncio.run(
        replies.handle(
            Inbound(
                id=update,
                key=str(update),
                kind=InboundKind.TEXT,
                sender="1001",
                place=telegram_place(1001, thread),
                message_ref="1001/90",
                text="/pending",
            )
        )
    )


def _web_question(h: Harness) -> tuple[int, _Other]:
    """Forward a question of a second project, web, and return its signal number and client."""
    web = h.signals.insert_if_absent(
        NewSignal(
            "web:escalation:E-2", "web", "escalation", "decision_required", "question", "T-2", "E-2"
        ),
        NOW,
    ).row_id
    h.signals.transition(web, SignalState.NEW, SignalState.FORWARDED, NOW)
    other = _Other()
    h.clients["web"] = cast("ShikiruClient", other)
    return web, other


def _deliver(h: Harness) -> list[str]:
    refs: list[str] = []
    for pending in h.outbox.pending():
        ref = f"1001/{pending.message_id}"
        h.outbox.confirm(pending.message_id, ref)
        refs.append(ref)
    return refs


def _summaries(h: Harness) -> list[str]:
    """Return the texts of the /pending summaries, which open with their heading."""
    return [
        pending.message.text
        for pending in h.outbox.pending()
        if pending.message.text.startswith(("Questions:", "Approvals:"))
    ]


def _stored(h: Harness) -> list[tuple[int | None, Purpose | None]]:
    return [(stored.signal_number, stored.purpose) for stored in h.messages.unconfirmed()]


def _reopen_in_shikiru(h: Harness) -> None:
    record = h.client.view.escalation.model_copy(update={"status": EscalationStatus.OPEN})
    h.client.view = h.client.view.model_copy(update={"escalation": record})


def test_pending_reshows_listed_tool_questions_once(h: Harness) -> None:
    question = ToolItem("q", "Question", "Body", (ToolChoice("yes", "Yes"),))

    class Tool:
        async def items(self) -> list[ToolItem]:
            return [question]

    tools = {"desk": Tool()}
    JournalTools(h.database).record("desk", [question], NOW)
    log = JournalOpen(h.database, h.signals)
    places = FixedPlaces([telegram_place(1001)])
    renderer = ToolHandler(
        tools, h.signals, h.outbox, Clock(NOW), places, max_text=4096, label_max_chars=64
    )
    command = OpenCommand(
        log,
        {},
        cast("Reshower", None),
        h.outbox,
        Clock(NOW),
        places=places,
        max_text=4096,
        tools=tools,
        tool_questions=log,
        tool_reshower=renderer,
    )
    item = Inbound(
        id=700,
        key="700",
        kind=InboundKind.TEXT,
        sender="1001",
        place=telegram_place(1001),
        message_ref="1001/90",
        text="/pending",
    )
    asyncio.run(command.handle(item, "desk"))
    asyncio.run(command.handle(item, "desk"))
    questions = [message for message in h.outbox.pending() if message.message.buttons]
    assert len(questions) == 1
    assert questions[0].message.buttons[0].data.startswith("a:")


def test_replaying_the_same_open_update_re_shows_nothing_new(h: Harness) -> None:
    h.handle(data="a:1:4")
    _deliver(h)
    _open(h, update=700)
    _open(h, update=700)
    assert len(h.outbox.pending()) == 3


def test_a_replayed_open_update_answers_nothing_more_after_its_question_is_resolved(
    h: Harness,
) -> None:
    _open(h, update=700)
    h.resolve_in_shikiru()
    _open(h, update=700)
    assert _stored(h) == [(h.number, Purpose.QUESTION), (None, Purpose.NOTICE)]


def test_a_replayed_open_update_does_not_add_a_question_opened_after_its_nothing_answer(
    h: Harness,
) -> None:
    h.resolve_in_shikiru()
    _open(h, update=700)
    _reopen_in_shikiru(h)
    _open(h, update=700)
    assert _stored(h) == [(None, Purpose.NOTICE)]


def test_an_open_interrupted_before_it_is_answered_is_finished_by_its_replay(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    queue = h.outbox.queue

    def interrupt(*_args: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(h.outbox, "queue", interrupt)
    with pytest.raises(KeyboardInterrupt):
        _open(h, update=700)
    monkeypatch.setattr(h.outbox, "queue", queue)
    _open(h, update=700)
    assert _stored(h) == [(h.number, Purpose.QUESTION), (None, Purpose.NOTICE)]


def test_a_later_open_shows_the_open_items_again(h: Harness) -> None:
    _open(h, update=700)
    _deliver(h)
    _open(h, update=701)
    assert [stored.purpose for stored in h.messages.unconfirmed()] == [
        Purpose.QUESTION,
        Purpose.NOTICE,
    ]


def test_a_question_shown_again_by_open_replaces_the_copy_it_repeats(h: Harness) -> None:
    _open(h, update=700)
    first, _ = _deliver(h)
    _open(h, update=701)
    _deliver(h)
    assert [
        copy.message_ref
        for copy in JournalReplacements(
            h.database, h.messages, max_text=MESSAGE_TEXT_LIMIT
        ).superseded()
    ] == [first]


def test_two_confirm_copies_of_one_approval_issue_one_resolve(h: Harness) -> None:
    h.handle(data="a:1:4")
    [original] = _deliver(h)
    _open(h)
    *_, copy = _deliver(h)
    h.handle(update=701, ref=original, data="a:1:4")
    h.handle(update=702, ref=copy, data="a:1:4")
    assert h.client.calls == [("E-1", "cancel", None)]


def test_an_approval_already_issued_is_not_shown_again(h: Harness) -> None:
    h.handle(data="a:1:4")
    [original] = _deliver(h)
    h.handle(update=701, ref=original, data="a:1:4")
    _open(h)
    assert _stored(h) == [(None, Purpose.NOTICE)]


def test_an_escalation_resolved_elsewhere_is_not_shown_open(h: Harness) -> None:
    h.handle(data="a:1:4")
    _deliver(h)
    h.resolve_in_shikiru()
    _open(h)
    assert _stored(h) == [(None, Purpose.NOTICE)]


def test_a_tap_on_a_copy_of_an_escalation_resolved_elsewhere_does_not_resolve(h: Harness) -> None:
    h.handle(data="a:1:4")
    _deliver(h)
    _open(h)
    *_, copy = _deliver(h)
    h.resolve_in_shikiru()
    h.handle(update=701, ref=copy, data="a:1:4")
    assert h.client.calls == []


def test_a_project_that_does_not_answer_is_skipped_and_the_sender_is_told(h: Harness) -> None:
    web = h.signals.insert_if_absent(
        NewSignal(
            "web:escalation:E-2", "web", "escalation", "decision_required", "question", "T-2", "E-2"
        ),
        NOW,
    ).row_id
    h.signals.transition(web, SignalState.NEW, SignalState.FORWARDED, NOW)
    h.clients["web"] = cast("ShikiruClient", _Silent())
    _open(h)
    assert [(stored.signal_number, stored.purpose) for stored in h.messages.unconfirmed()] == [
        (h.number, Purpose.QUESTION),
        (None, Purpose.NOTICE),
        (None, Purpose.NOTICE),
    ]


def test_items_shown_are_grouped_and_the_unanswered_project_is_still_reported(h: Harness) -> None:
    h.clients["web"] = cast("ShikiruClient", _Silent())

    _open(h)

    assert _summaries(h) == [f"Questions:\nS{h.number}"]
    assert [pending.message.text for pending in h.outbox.pending()][-1] == (
        "Shikiru did not answer for web."
    )


def test_a_live_install_approval_is_listed_under_its_heading(h: Harness) -> None:
    h.install_replies()

    _open(h)

    assert _summaries(h) == [f"Questions:\nS{h.number}\n\nApprovals:\nS{h.number} · install"]


def test_an_expired_install_approval_is_not_listed(h: Harness) -> None:
    h.install_replies()
    expiry = InfrastructureSettings().approval_expiry_h

    _open(h, at=NOW + timedelta(hours=expiry))

    assert _summaries(h) == [f"Questions:\nS{h.number}"]


def test_a_re_shown_copy_takes_the_final_edit_like_the_original(h: Harness) -> None:
    _open(h)
    copy, _ = _deliver(h)
    edits = JournalFinalEdits(h.database, h.log(), max_text=MESSAGE_TEXT_LIMIT)
    edits.settle(h.number, "Resolved in Shikiri: Keep existing behavior")
    assert copy in {edit.message_ref for edit in edits.to_edit()}


@pytest.mark.parametrize("copy_first", [False, True])
def test_an_approval_left_approved_by_a_crash_is_shown_again_and_issues_once(
    h: Harness, *, copy_first: bool
) -> None:
    h.handle(data="a:1:4")
    [original] = _deliver(h)
    (op,) = h.ops.non_final()
    # keep: a crash after the approval and before the issue leaves the op APPROVED
    approved = h.log().approve_resolve(op.id, h.number, NOW)
    assert approved
    _open(h)
    assert [stored.purpose for stored in h.messages.unconfirmed()] == [
        Purpose.QUESTION,
        Purpose.APPROVAL,
        Purpose.NOTICE,
    ]
    assert h.client.calls == []
    _, _, copy = _deliver(h)
    first, second = (copy, original) if copy_first else (original, copy)
    h.handle(update=701, ref=first, data="a:1:4")
    h.handle(update=702, ref=second, data="a:1:4")
    assert h.client.calls == [("E-1", "cancel", None)]
    assert [stored.id for stored in h.ops.non_final()] == [op.id]


def test_a_question_listed_open_but_resolved_on_its_detail_is_not_shown(h: Harness) -> None:
    h.clients["api"] = cast("ShikiruClient", _Raced(h.client.view, _resolved(h.client.view)))
    _open(h)
    assert _stored(h) == [(None, Purpose.NOTICE)]


def test_a_question_missing_on_its_detail_fetch_is_not_shown_and_only_the_nothing_answer_is_sent(
    h: Harness,
) -> None:
    h.clients["api"] = cast("ShikiruClient", _Raced(h.client.view, None))
    _open(h)
    assert _stored(h) == [(None, Purpose.NOTICE)]


@pytest.mark.parametrize(
    ("thread", "projects"),
    [
        (None, {"api", "web"}),
        (UNNAMED_TOPIC, {"api", "web"}),
        (API_TOPIC, {"api"}),
        (WEB_TOPIC, {"web"}),
    ],
)
def test_open_in_a_component_topic_shows_only_that_components_items(
    h: Harness, thread: int | None, projects: set[str]
) -> None:
    web, _ = _web_question(h)

    _open(h, thread=thread)

    numbers = {"api": h.number, "web": web}
    assert {stored.signal_number for stored in h.messages.unconfirmed()} == {
        numbers[project] for project in projects
    } | {None}


def test_open_in_a_component_topic_with_nothing_open_for_it_says_so_by_its_name(
    h: Harness,
) -> None:
    _, other = _web_question(h)
    other.view = _resolved(other.view)

    _open(h, thread=WEB_TOPIC)

    [pending] = h.outbox.pending()
    assert pending.message.text == "Nothing is waiting for you in web."


def test_open_in_a_component_topic_names_that_component_when_it_does_not_answer(
    h: Harness,
) -> None:
    h.clients["web"] = cast("ShikiruClient", _Silent())

    _open(h, thread=WEB_TOPIC)

    [pending] = h.outbox.pending()
    assert pending.message.text == "Shikiru did not answer for web."


def test_open_in_another_component_topic_is_not_told_of_a_project_that_does_not_answer(
    h: Harness,
) -> None:
    h.clients["web"] = cast("ShikiruClient", _Silent())

    _open(h, thread=API_TOPIC)

    assert all("did not answer" not in pending.message.text for pending in h.outbox.pending())


def test_a_repeated_open_in_a_component_topic_queues_nothing_more(h: Harness) -> None:
    _open(h, update=700, thread=API_TOPIC)
    _open(h, update=700, thread=API_TOPIC)

    assert len(h.outbox.pending()) == 2
