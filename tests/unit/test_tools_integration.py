from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest
from pydantic import BaseModel, ConfigDict

from shikiri_yaku.app.health_source import HealthSource
from shikiri_yaku.app.tools import ToolSync
from shikiri_yaku.bootstrap import compose
from shikiri_yaku.journal import CursorStore, Database, JournalSources
from shikiri_yaku.journal.signals import SignalState, SignalStore
from shikiri_yaku.journal.tools import JournalTools
from shikiri_yaku.ports import ToolChoice, ToolItem
from shikiri_yaku.settings import SettingsError, load_settings
from tests.support.clock import NapClock
from tests.support.telegram_bot import FakeBotApi
from tests.unit.test_composition import (
    _deliver,  # pyright: ignore[reportPrivateUsage]
    _edited,  # pyright: ignore[reportPrivateUsage]
    _ForumBot,  # pyright: ignore[reportPrivateUsage]
    _instance,  # pyright: ignore[reportPrivateUsage]
    _shikiru_link,  # pyright: ignore[reportPrivateUsage]
    _ShikiruSession,  # pyright: ignore[reportPrivateUsage]
    _until,  # pyright: ignore[reportPrivateUsage]
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from shikiri_yaku.ports import ToolContext


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FakeTool:
    def __init__(self) -> None:
        self.listed: list[ToolItem] = []
        self.failure = False
        self.hangs = False
        self.fail_after_first = False
        self.calls = 0
        self.probed = False
        self.link_fails = False

    async def run(self) -> None:
        if self.link_fails:
            self.link_fails = False
            message = "link failed"
            raise RuntimeError(message)
        await asyncio.Event().wait()

    async def probe(self) -> None:
        self.probed = True

    async def items(self) -> list[ToolItem]:
        self.calls += 1
        if self.failure or (self.fail_after_first and self.calls > 1):
            message = "tool failed"
            raise RuntimeError(message)
        if self.hangs:
            await asyncio.Event().wait()
        return self.listed

    async def act(self, item_id: str, choice: str, text: str | None, delivery_id: str) -> str:
        del item_id, choice, text, delivery_id
        return "ok"

    async def command(self, text: str, delivery_id: str) -> str:
        del text, delivery_id
        return "ok"


class Factory:
    options: type[BaseModel] = Options

    def __init__(self, tool: FakeTool) -> None:
        self.tool = tool

    def create(self, options: BaseModel, context: ToolContext) -> FakeTool:
        del options, context
        return self.tool


class PersistentTool(FakeTool):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.runs = 0
        self.cancelled = 0

    async def run(self) -> None:
        self.runs += 1
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


class ForumBot(_ForumBot):
    async def call(self, method: str, payload: Mapping[str, object]) -> object:
        if method == "closeForumTopic":
            self.calls.append((method, dict(payload)))
            return {"ok": True, "result": True}
        return await super().call(method, payload)


def _configure(directory: Path, name: str = "desk", adapter: str = "fake") -> None:
    with (directory / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[tools."{name}"]\nadapter = "{adapter}"\n')


def test_composed_tool_shows_questions_once_and_closes_replaced_question(tmp_path: Path) -> None:
    directory = _instance(tmp_path)
    _configure(directory)
    tool = FakeTool()
    tool.listed = [
        ToolItem("q1", "First question", "Body", (ToolChoice("yes", "Yes"),)),
        ToolItem("old", "Old notice", "Body"),
    ]
    bot = FakeBotApi()
    session = _ShikiruSession(asyncio.Event())
    composition = compose(
        load_settings(directory),
        directory,
        link=lambda _executable, _project: _shikiru_link(session),
        bot=lambda _settings: bot,
        clock=NapClock(),
        tool_registry={"fake": Factory(tool)},
    )
    signals = SignalStore(composition.journal)

    async def scenario() -> None:
        await _until(
            lambda: any(
                "First question" in str(payload.get("text", ""))
                for method, payload in bot.calls
                if method == "sendMessage"
            )
        )
        assert not any("Old notice" in str(payload.get("text", "")) for _, payload in bot.calls)
        tool.listed = [ToolItem("q2", "Changed question", "Body", (ToolChoice("yes", "Yes"),))]
        await _until(lambda: _edited(bot, "Closed in desk"))
        await _until(
            lambda: any(
                "Changed question" in str(payload.get("text", ""))
                for method, payload in bot.calls
                if method == "sendMessage"
            )
        )
        first = signals.by_id("desk:tool_question:q1")
        assert first is not None
        assert first.state is SignalState.CLOSED
        sent = [
            payload
            for method, payload in bot.calls
            if method == "sendMessage" and "First question" in str(payload.get("text", ""))
        ]
        assert len(sent) == 1
        tool.listed.append(ToolItem("new", "New notice", "Body"))
        await _until(
            lambda: any(
                "New notice" in str(payload.get("text", ""))
                for method, payload in bot.calls
                if method == "sendMessage"
            )
        )

    try:
        composition.recover()
        asyncio.run(_deliver(composition.jobs, scenario()))
    finally:
        composition.close()


def test_tool_topics_are_created_and_closed_when_removed(tmp_path: Path) -> None:
    directory = _instance(tmp_path, group_id=-1009)
    _configure(directory)
    bot = ForumBot([])
    composition = compose(
        load_settings(directory),
        directory,
        bot=lambda _settings: bot,
        clock=NapClock(),
        tool_registry={"fake": Factory(FakeTool())},
    )
    try:
        composition.recover()
        assert any(
            method == "createForumTopic" and payload.get("name") == "desk"
            for method, payload in bot.calls
        )
        JournalTools(composition.journal).record(
            "desk",
            [ToolItem("q", "Question", "Body", (ToolChoice("yes", "Yes"),))],
            composition.clock.now(),
        )
    finally:
        composition.close()
    config = directory / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").split('[tools."desk"]')[0], encoding="utf-8"
    )
    composition = compose(
        load_settings(directory), directory, bot=lambda _settings: bot, clock=NapClock()
    )
    try:
        composition.recover()
        assert any(method == "closeForumTopic" for method, _ in bot.calls)
        stored = SignalStore(composition.journal).by_id("desk:tool_question:q")
        assert stored is not None
        assert stored.state is SignalState.CLOSED
    finally:
        composition.close()


def test_doctor_probe_calls_tool(tmp_path: Path) -> None:
    directory = _instance(tmp_path)
    _configure(directory)
    tool = FakeTool()
    composition = compose(
        load_settings(directory),
        directory,
        bot=lambda _settings: FakeBotApi(),
        clock=NapClock(),
        tool_registry={"fake": Factory(tool)},
    )
    try:
        asyncio.run(composition.tool_probes["desk"]())
        assert tool.probed
    finally:
        composition.close()


def test_invalid_tool_options_name_the_key(tmp_path: Path) -> None:
    directory = _instance(tmp_path)
    _configure(directory)
    with (directory / "config.toml").open("a", encoding="utf-8") as config:
        config.write('\n[tools.desk.options]\nunknown = "value"\n')
    with pytest.raises(SettingsError, match=r"tools\.desk\.options"):
        _compose_config(directory)


def test_failed_handler_forwards_information_and_keeps_question_open(tmp_path: Path) -> None:
    directory = _instance(tmp_path)
    _configure(directory)
    tool = FakeTool()
    tool.listed = [ToolItem("q1", "Question", "Body", (ToolChoice("yes", "Yes"),))]
    tool.fail_after_first = True
    bot = FakeBotApi()
    session = _ShikiruSession(asyncio.Event())
    composition = compose(
        load_settings(directory),
        directory,
        link=lambda _executable, _project: _shikiru_link(session),
        bot=lambda _settings: bot,
        clock=NapClock(),
        tool_registry={"fake": Factory(tool)},
    )

    async def scenario() -> None:
        await _until(
            lambda: any(
                "Stop reminders" in str(payload.get("reply_markup", ""))
                and "Question" in str(payload.get("text", ""))
                for method, payload in bot.calls
                if method == "sendMessage"
            )
        )
        stored = SignalStore(composition.journal).by_id("desk:tool_question:q1")
        assert stored is not None
        assert stored.state is SignalState.FORWARDED

    try:
        composition.recover()
        asyncio.run(_deliver(composition.jobs, scenario()))
    finally:
        composition.close()


def test_tool_link_exceptions_and_hanging_reads_do_not_stop_operator(tmp_path: Path) -> None:
    directory = _instance(tmp_path)
    config = directory / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "dispatch_interval_s = 1", "link_call_timeout_s = 1\ndispatch_interval_s = 1"
        ),
        encoding="utf-8",
    )
    _configure(directory)
    tool = FakeTool()
    tool.hangs = True
    tool.link_fails = True
    bot = FakeBotApi()
    session = _ShikiruSession(asyncio.Event())
    composition = compose(
        load_settings(directory),
        directory,
        link=lambda _executable, _project: _shikiru_link(session),
        bot=lambda _settings: bot,
        clock=NapClock(),
        tool_registry={"fake": Factory(tool)},
    )

    async def scenario() -> None:
        await _until(lambda: tool.calls > 0)
        tool.listed = [ToolItem("q", "After timeout", "Body", (ToolChoice("yes", "Yes"),))]
        tool.hangs = False
        await _until(
            lambda: any(
                "After timeout" in str(payload.get("text", ""))
                for method, payload in bot.calls
                if method == "sendMessage"
            )
        )

    try:
        composition.recover()
        asyncio.run(_deliver(composition.jobs, scenario()))
    finally:
        composition.close()


def test_healthy_tool_link_stays_running_past_call_timeout() -> None:
    database = Database.open(":memory:")
    clock = NapClock()
    signals = SignalStore(database)
    health = HealthSource("desk", JournalSources(CursorStore(database, signals), signals), clock, 1)
    tool = PersistentTool()
    source = ToolSync(
        "desk", tool, JournalTools(database), health, clock, interval_s=1, timeout_s=0.01
    )

    async def scenario() -> None:
        task = asyncio.create_task(source.maintain_link())
        try:
            await asyncio.wait_for(tool.started.wait(), timeout=1)
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(asyncio.Event().wait(), timeout=0.08)
            assert tool.runs == 1
            assert tool.cancelled == 0
            assert not task.done()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    try:
        asyncio.run(scenario())
        assert tool.cancelled == 1
    finally:
        database.close()


@pytest.mark.parametrize("hangs", [False, True])
def test_tool_failure_or_hang_does_not_stop_sync(*, hangs: bool) -> None:
    database = Database.open(":memory:")
    clock = NapClock()
    signals = SignalStore(database)
    health = HealthSource("desk", JournalSources(CursorStore(database, signals), signals), clock, 1)
    tool = FakeTool()
    tool.failure = not hangs
    tool.hangs = hangs
    source = ToolSync(
        "desk", tool, JournalTools(database), health, clock, interval_s=1, timeout_s=0.01
    )

    async def scenario() -> None:
        await source.sync()
        tool.failure = False
        tool.hangs = False
        tool.listed = [ToolItem("q", "Question", "Body", (ToolChoice("yes", "Yes"),))]
        await source.sync()

    try:
        asyncio.run(scenario())
        assert signals.by_id("desk:tool_question:q") is not None
        if not hangs:
            assert (
                database.connection.execute(
                    "SELECT count(*) FROM signals WHERE kind = 'health' AND reason = 'tool'"
                ).fetchone()[0]
                == 1
            )
    finally:
        database.close()


@pytest.mark.parametrize(
    ("name", "adapter", "key"),
    [
        ("api", "fake", "tools.api"),
        ("operator", "fake", "tools.operator"),
        ("bad.name", "fake", "tools.bad.name"),
        ("desk", "missing", "tools.desk.adapter"),
    ],
)
def test_invalid_tool_configuration_names_its_key(
    tmp_path: Path, name: str, adapter: str, key: str
) -> None:
    directory = _instance(tmp_path)
    _configure(directory, name, adapter)
    with pytest.raises(SettingsError, match=key):
        _compose_config(directory)


def _compose_config(directory: Path) -> None:
    settings = load_settings(directory)
    composition = compose(settings, directory, tool_registry={"fake": Factory(FakeTool())})
    composition.close()
