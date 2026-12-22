"""Startup reconciles topic state before topic-dependent signals can be delivered."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Any, Final

import pytest

from shikiri_yaku.adapters.telegram import (
    TOPIC_CLOSED,
    TOPIC_CLOSING,
    TOPIC_CREATING,
    TOPIC_OPEN,
    UNASSIGNED_THREAD,
    TelegramChannelCheck,
    TelegramForumTopics,
)
from shikiri_yaku.adapters.telegram_topics import TopicReconciler, TopicRepair
from shikiri_yaku.journal import Database
from shikiri_yaku.journal.topics import TopicStore
from shikiri_yaku.ports import (
    ChannelError,
    ChannelRefusedError,
    ChannelStartupError,
    ChannelUnavailableError,
)
from tests.support.telegram_bot import FIXTURES

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

GROUP_ID: Final = -1009
PRODUCT: Final = "shop"
GENERAL_THREAD: Final = 74
ADOPTED_THREAD: Final = 73
_SECRET: Final = "do-not-keep-this"  # noqa: S105 -- a stand-in for platform text, not a secret


class _FixtureBotApi:
    def __init__(self, topics: TopicStore) -> None:
        self.topics = topics
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.created = 0
        self.created_names: list[str] = []

    async def call(self, method: str, payload: Mapping[str, object]) -> object:
        self.calls.append((method, dict(payload)))
        if method == "createForumTopic":
            name = payload["name"]
            assert isinstance(name, str)
            topic = self.topics.get(name)
            assert topic is not None
            assert topic.state == TOPIC_CREATING
            reply = _fixture("forum_topic_created.json")
            self.created += 1
            self.created_names.append(name)
            reply["result"]["message_thread_id"] = 72 + self.created
            reply["result"]["name"] = name
            return reply
        if method == "closeForumTopic":
            thread_id = payload["message_thread_id"]
            topic = next(item for item in self.topics.all() if item.thread_id == thread_id)
            assert topic.state == TOPIC_CLOSING
            return _fixture("forum_topic_closed.json")
        raise AssertionError(method)


class _LostReplyBotApi(_FixtureBotApi):
    async def call(self, method: str, payload: Mapping[str, object]) -> object:
        reply = await super().call(method, payload)
        if method == "createForumTopic":
            raise ChannelError
        return reply


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_startup_creates_topics_once_and_closes_a_removed_component_topic() -> None:
    database = Database.open(":memory:")
    try:
        topics = TopicStore(database)
        api = _FixtureBotApi(topics)
        forum = TelegramForumTopics(api, GROUP_ID)

        asyncio.run(TopicReconciler(topics, forum, ["api"], product=PRODUCT).run())
        api_topic = topics.get("api")
        assert api_topic is not None
        assert (api_topic.component, api_topic.thread_id, api_topic.state) == (
            "api",
            73,
            TOPIC_OPEN,
        )
        assert topics.get(None) is None

        asyncio.run(TopicReconciler(topics, forum, ["api"], product=PRODUCT).run())
        assert api.created_names == ["api"]

        asyncio.run(TopicReconciler(topics, forum, [], product=PRODUCT).run())
        assert [method for method, _payload in api.calls].count("closeForumTopic") == 1
        closed_topic = topics.get("api")
        assert closed_topic is not None
        assert closed_topic.state == TOPIC_CLOSED
        assert closed_topic.thread_id == 73
        assert not any(method == "deleteForumTopic" for method, _payload in api.calls)
    finally:
        database.close()


def test_start_up_leaves_an_old_general_row_alone_and_creates_no_general_topic() -> None:
    database = Database.open(":memory:")
    try:
        topics = TopicStore(database)
        topics.save(None, GENERAL_THREAD, TOPIC_OPEN)
        api = _FixtureBotApi(topics)

        asyncio.run(
            TopicReconciler(
                topics, TelegramForumTopics(api, GROUP_ID), ["api"], product=PRODUCT
            ).run()
        )

        assert api.created_names == ["api"]
        general = topics.get(None)
        assert general is not None
        assert (general.thread_id, general.state) == (GENERAL_THREAD, TOPIC_OPEN)
        assert not any(method == "closeForumTopic" for method, _payload in api.calls)
    finally:
        database.close()


def test_start_up_creates_no_topic_for_a_hand_made_topic_that_was_adopted() -> None:
    database = Database.open(":memory:")
    try:
        topics = TopicStore(database)
        topics.save(None, GENERAL_THREAD, TOPIC_OPEN)
        api = _FixtureBotApi(topics)
        TopicRepair(topics, ["api"]).adopt("api", ADOPTED_THREAD)

        asyncio.run(
            TopicReconciler(
                topics, TelegramForumTopics(api, GROUP_ID), ["api"], product=PRODUCT
            ).run()
        )

        assert api.created_names == []
        assert not any(method == "createForumTopic" for method, _payload in api.calls)
        adopted = topics.get("api")
        assert adopted is not None
        assert (adopted.state, adopted.thread_id) == (TOPIC_OPEN, ADOPTED_THREAD)
    finally:
        database.close()


def test_restart_surfaces_uncertain_topic_creation_without_retrying() -> None:
    database = Database.open(":memory:")
    try:
        topics = TopicStore(database)
        api = _LostReplyBotApi(topics)
        reconciler = TopicReconciler(
            topics, TelegramForumTopics(api, GROUP_ID), ["api"], product=PRODUCT
        )

        with pytest.raises(ChannelError):
            asyncio.run(reconciler.run())

        topic = topics.get("api")
        assert topic is not None
        assert topic.state == TOPIC_CREATING

        with pytest.raises(ChannelStartupError):
            asyncio.run(reconciler.run())

        assert api.created_names == ["api"]
        assert [method for method, _payload in api.calls].count("createForumTopic") == 1
    finally:
        database.close()


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (400, ChannelRefusedError),
        (403, ChannelRefusedError),
        (429, ChannelError),
        (500, ChannelError),
    ],
)
def test_expert_topic_rename_distinguishes_permanent_refusal(
    code: int, error: type[Exception]
) -> None:
    class RefusingApi:
        async def call(self, method: str, payload: Mapping[str, object]) -> object:  # noqa: ARG002
            return {"ok": False, "error_code": code}

    forum = TelegramForumTopics(RefusingApi(), GROUP_ID)
    with pytest.raises(error):
        asyncio.run(forum.rename("73", "title"))


class _FailedTopicApi:
    """A Bot API that refuses every topic creation with a fixed error code."""

    def __init__(self, code: int) -> None:
        self.code = code

    async def call(self, method: str, payload: Mapping[str, object]) -> object:  # noqa: ARG002
        return {"ok": False, "error_code": self.code, "description": f"Bad Request: {_SECRET}"}


@pytest.mark.parametrize(
    ("code", "error"),
    [
        (400, ChannelRefusedError),
        (403, ChannelRefusedError),
        (429, ChannelError),
        (500, ChannelError),
    ],
)
def test_create_distinguishes_permanent_refusal(code: int, error: type[Exception]) -> None:
    forum = TelegramForumTopics(_FailedTopicApi(code), GROUP_ID)

    with pytest.raises(error) as failure:
        asyncio.run(forum.create("api"))

    assert _SECRET not in str(failure.value)


def test_create_from_an_unreadable_reply_is_unavailable() -> None:
    class UnreadableApi:
        async def call(self, method: str, payload: Mapping[str, object]) -> object:  # noqa: ARG002
            return {"ok": True, "result": {"message_thread_id": "nope"}}

    forum = TelegramForumTopics(UnreadableApi(), GROUP_ID)
    with pytest.raises(ChannelUnavailableError):
        asyncio.run(forum.create("api"))


@pytest.mark.parametrize("code", [400, 403])
def test_a_definite_refusal_removes_the_row_and_the_next_start_retries(code: int) -> None:
    database = Database.open(":memory:")
    try:
        topics = TopicStore(database)
        forum = TelegramForumTopics(_FailedTopicApi(code), GROUP_ID)

        with pytest.raises(ChannelStartupError) as failure:
            asyncio.run(TopicReconciler(topics, forum, ["api"], product=PRODUCT).run())

        assert _SECRET not in str(failure.value)
        assert topics.get("api") is None

        forum = TelegramForumTopics(_FixtureBotApi(topics), GROUP_ID)
        asyncio.run(TopicReconciler(topics, forum, ["api"], product=PRODUCT).run())

        topic = topics.get("api")
        assert topic is not None
        assert topic.state == TOPIC_OPEN
    finally:
        database.close()


@pytest.mark.parametrize("code", [429, 500])
def test_a_transient_failure_keeps_the_row_and_the_next_start_does_not_retry(code: int) -> None:
    database = Database.open(":memory:")
    try:
        topics = TopicStore(database)
        forum = TelegramForumTopics(_FailedTopicApi(code), GROUP_ID)

        with pytest.raises(ChannelError) as failure:
            asyncio.run(TopicReconciler(topics, forum, ["api"], product=PRODUCT).run())

        assert _SECRET not in str(failure.value)
        topic = topics.get("api")
        assert topic is not None
        assert topic.state == TOPIC_CREATING

        api = _FixtureBotApi(topics)
        forum = TelegramForumTopics(api, GROUP_ID)
        with pytest.raises(ChannelStartupError):
            asyncio.run(TopicReconciler(topics, forum, ["api"], product=PRODUCT).run())

        assert api.created_names == []
    finally:
        database.close()


def test_the_check_names_uncertain_topics_with_the_repair_commands(tmp_path: Path) -> None:
    token = tmp_path / "telegram.token"
    token.write_text("", encoding="utf-8")
    token.chmod(0o600)
    database = Database.open(":memory:")
    try:
        topics = TopicStore(database)
        topics.save("api", UNASSIGNED_THREAD, TOPIC_CREATING)
        check = TelegramChannelCheck(_FailedTopicApi(400), token, topics=topics, product=PRODUCT)

        lines = asyncio.run(check.report())

        failed = [line for line in lines if line.detail is not None]
        assert [line.name for line in failed] == ["topic api"]
        detail = failed[0].detail or ""
        assert f"--product {PRODUCT} telegram adopt api" in detail
        assert f"--product {PRODUCT} telegram forget api" in detail
    finally:
        database.close()
