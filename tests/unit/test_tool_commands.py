from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, cast

import pytest

from shikiri_yaku.adapters.telegram import telegram_place
from shikiri_yaku.app.commands import Commands
from shikiri_yaku.app.health_source import HealthSource
from shikiri_yaku.app.tool_commands import ToolCommands
from shikiri_yaku.app.tools import ToolSync
from shikiri_yaku.domain.inbound import Inbound, InboundKind
from shikiri_yaku.domain.tool_op import ToolCommandPayload
from shikiri_yaku.journal import CursorStore, Database, JournalSources
from shikiri_yaku.journal.messages import MessageStore
from shikiri_yaku.journal.ops import OpStore
from shikiri_yaku.journal.outbox import JournalOutbox
from shikiri_yaku.journal.signals import SignalStore
from shikiri_yaku.journal.tool_ops import JournalToolOps
from shikiri_yaku.journal.tools import JournalTools
from shikiri_yaku.ports import ToolDownError, ToolError, ToolRefusedError
from tests.support.clock import NapClock
from tests.support.places import FixedPlaces
from tests.unit.test_replies import Reporter
from tests.unit.test_tools_integration import FakeTool

if TYPE_CHECKING:
    from collections.abc import Generator

    from shikiri_yaku.app.goal import GoalCommand
    from shikiri_yaku.app.open_command import OpenCommand
    from shikiri_yaku.app.status import Status


class Tool(FakeTool):
    def __init__(self) -> None:
        super().__init__()
        self.deliveries: list[tuple[str, str]] = []
        self.error: Exception | None = None

    async def command(self, text: str, delivery_id: str) -> str:
        self.deliveries.append((text, delivery_id))
        if self.error is not None:
            raise self.error
        return "accepted"


@pytest.fixture
def database() -> Generator[Database]:
    db = Database.open(":memory:")
    yield db
    db.close()


def _item() -> Inbound:
    return Inbound(
        id=1,
        key="1",
        kind=InboundKind.TEXT,
        sender="1",
        place=telegram_place(1),
        message_ref="1/1",
        text="/tool desk go",
    )


def _service(database: Database, tool: Tool) -> tuple[ToolCommands, JournalToolOps]:
    clock = NapClock()
    signals = SignalStore(database)
    health = HealthSource("desk", JournalSources(CursorStore(database, signals), signals), clock, 1)
    sync = ToolSync("desk", tool, JournalTools(database), health, clock, interval_s=1, timeout_s=1)
    log = JournalToolOps(database, OpStore(database), channel_name="telegram")
    outbox = JournalOutbox(database, MessageStore(database, Reporter()))
    return ToolCommands({"desk": sync}, log, outbox, clock, max_text=4096), log


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (None, "confirmed"),
        (ToolRefusedError("no"), "failed"),
        (ToolDownError("down"), "failed"),
        (ToolError("lost"), "unknown"),
        (RuntimeError("broken"), "unknown"),
    ],
)
def test_command_outcomes_are_recorded_and_replays_never_send_twice(
    database: Database, error: Exception | None, state: str
) -> None:
    tool = Tool()
    tool.error = error
    service, _ = _service(database, tool)
    asyncio.run(service.send(_item(), "desk", "go"))
    asyncio.run(service.send(_item(), "desk", "go"))
    row = database.connection.execute("SELECT state FROM ops WHERE kind = 'tool'").fetchone()
    assert row["state"] == state
    assert len(tool.deliveries) == 1
    assert tool.calls == 1


def test_restart_marks_issued_command_unknown_without_sending(database: Database) -> None:
    tool = Tool()
    service, log = _service(database, tool)
    clock = NapClock()
    payload = ToolCommandPayload(place=telegram_place(1), text="go", delivery_id="delivery")
    op = log.intend(1, "desk", payload, clock.now())
    assert log.claim(op, clock.now())
    service.recover()
    asyncio.run(service.send(_item(), "desk", "go"))
    row = database.connection.execute("SELECT state FROM ops WHERE kind = 'tool'").fetchone()
    assert row["state"] == "unknown"
    assert tool.deliveries == []


def test_commands_route_named_and_topic_text_to_the_same_tool(database: Database) -> None:
    tool = Tool()
    service, _ = _service(database, tool)
    outbox = JournalOutbox(database, MessageStore(database, Reporter()))
    places = FixedPlaces(topics={77: "desk"})
    commands = Commands(
        outbox,
        NapClock(),
        cast("Status", None),
        cast("OpenCommand", None),
        cast("GoalCommand", None),
        places=places,
        max_text=4096,
        name_max_chars=100,
        tool_names=("desk",),
        tool_commands=service,
    )
    asyncio.run(commands.handle(_item()))
    topic = Inbound(
        id=2,
        key="2",
        kind=InboundKind.TEXT,
        sender="1",
        place=telegram_place(1, 77),
        message_ref="1/2",
        text="continue",
    )
    asyncio.run(commands.handle(topic))
    assert [text for text, _ in tool.deliveries] == ["go", "continue"]
