"""The Channel over the Telegram Bot API: send and edit a message in the PO's chat.

Bot command menus are scoped by chat, not by forum topic (BotCommandScopeChat has only
chat_id, no message_thread_id), so the Operator does not configure the Telegram command
menu; a bot may already have commands configured externally. Context-specific presentation
is /help, which lists the global commands outside Expert topics and the topic commands
inside them.
"""

from __future__ import annotations

import html
import stat
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, StrictInt, TypeAdapter, ValidationError

from shikiri_yaku.domain.place import Place
from shikiri_yaku.ports import (
    PLACE_GONE_REASON,
    Button,
    ChannelError,
    ChannelRefusedError,
    ChannelUnavailableError,
    CheckLine,
    PlaceGoneError,
    join_blocks,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from shikiri_yaku.ports import Clock, Message

TELEGRAM_CHANNEL: Final = "telegram"
# keep: Telegram's limits; the core gets them through the Channel, never by importing this module
MESSAGE_TEXT_LIMIT: Final = 4096
CALLBACK_DATA_LIMIT: Final = 64
TOKEN_MODE: Final = 0o600
OTHER_MEMBERS_NOTE: Final = "Other members of the group can read the messages; only owners can act"
SEND_MESSAGE: Final = "sendMessage"
SEND_PHOTO: Final = "sendPhoto"
PHOTO_FIELD: Final = "photo"
EDIT_MESSAGE_TEXT: Final = "editMessageText"
# keep: the Bot API's parse mode for the markup a message carries
HTML_PARSE_MODE: Final = "HTML"
INPUT_PLACEHOLDER: Final = "Your answer"
DELETE_MESSAGE: Final = "deleteMessage"
GET_ME: Final = "getMe"
GET_CHAT: Final = "getChat"
GET_CHAT_MEMBER: Final = "getChatMember"
GET_CHAT_MEMBER_COUNT: Final = "getChatMemberCount"
GET_CHAT_ADMINISTRATORS: Final = "getChatAdministrators"
GET_WEBHOOK_INFO: Final = "getWebhookInfo"
CREATE_FORUM_TOPIC: Final = "createForumTopic"
EDIT_FORUM_TOPIC: Final = "editForumTopic"
EXPERT_TOPIC_COLOR: Final = 7322096
TOPIC_NAME_LIMIT: Final = 128
TELEGRAM_SUPERGROUP_PREFIX: Final = "-100"
CLOSE_FORUM_TOPIC: Final = "closeForumTopic"
DELETE_FORUM_TOPIC: Final = "deleteForumTopic"
# keep: Telegram's words for a topic that no longer exists; matched, never kept
THREAD_NOT_FOUND: Final = "thread not found"
TOPIC_ID_INVALID: Final = "topic_id_invalid"
REF_SEPARATOR: Final = "/"
# keep: a place id is `<chat>`, or `<chat>/<thread>` inside a topic
PLACE_SEPARATOR: Final = "/"
SUPERGROUP: Final = "supergroup"
CREATOR: Final = "creator"
ADMINISTRATOR: Final = "administrator"
MEMBER: Final = "member"
RESTRICTED: Final = "restricted"
MEMBER_STATUSES: Final = frozenset({CREATOR, ADMINISTRATOR, MEMBER})

# keep: Telegram's error codes (Bot API, "Making requests"); the rest are transient
BAD_REQUEST: Final = 400
FORBIDDEN: Final = 403
TOO_MANY_REQUESTS: Final = 429
# keep: Telegram answered that a check does not hold; any other code may pass on a retry
DEFINITE_REFUSAL_CODES: Final = frozenset({BAD_REQUEST, FORBIDDEN})
TOPIC_OPEN: Final = "open"
TOPIC_CLOSED: Final = "closed"
TOPIC_CREATING: Final = "creating"
TOPIC_CLOSING: Final = "closing"
UNASSIGNED_THREAD: Final = 0

# keep: the Channel's own reasons; platform text is never kept, since it could repeat a secret
TEXT_TOO_LONG: Final = "text_too_long"
BUTTON_DATA_TOO_LONG: Final = "button_data_too_long"
PLATFORM_REFUSED: Final = "platform_refused"
PHOTO_UNREADABLE: Final = "photo_unreadable"
NOT_ACCEPTED: Final = "the Bot API did not accept the request"
UNEXPECTED_REPLY: Final = "the Bot API replied in a shape the Channel does not read"
BOT_NOT_IDENTIFIED: Final = "getMe did not identify a Telegram bot"
GROUP_NOT_READABLE: Final = "the Bot API could not read the configured group"
GROUP_NOT_FORUM: Final = "the configured group is not a forum supergroup"
BOT_TOPIC_RIGHTS: Final = "the bot must be an administrator with the manage-topics right"
BOT_DELETE_RIGHT: Final = (
    "the bot must be an administrator with the can_delete_messages right, which deletes the "
    "Expert topics"
)
OWNER_NOT_MEMBER: Final = "a configured owner is not a member of the group"
GROUP_HAS_OTHER_MEMBERS: Final = (
    "the group contains members other than its configured owners and bot"
)
GROUP_MEMBER_COUNT_UNAVAILABLE: Final = "the Bot API could not verify group membership"
# keep: the host only; a webhook URL can carry a path that is a secret
WEBHOOK_SET: Final = "a webhook is set, so getUpdates cannot read the PO's replies; host: {host}"
UNKNOWN_HOST: Final = "unknown"


class BotApi(Protocol):
    """One Bot API method call. It returns the decoded reply, whatever its `ok` says.

    It raises ChannelUnavailableError when no reply comes back at all.
    """

    async def call(self, method: str, payload: Mapping[str, object]) -> object: ...


class FileApi(BotApi, Protocol):
    """A Bot API that also sends a file with a method, and fetches a file the Bot API names.

    `download` raises ChannelRefusedError when the Bot API will not give the file.
    """

    async def upload(
        self,
        method: str,
        payload: Mapping[str, object],
        field: str,
        name: str,
        content: bytes,
    ) -> object: ...

    async def download(self, file_path: str) -> bytes: ...


class _Chat(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int


class _Sent(BaseModel):
    """The message object of a reply: the two fields a message reference is made of."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    message_id: int
    chat: _Chat


class _Ok(BaseModel):
    """A successful reply: a sent message, or `true` for a method that returns nothing else."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: _Sent | Literal[True]


class _RetryAfter(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    retry_after: int


class _Failed(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[False]
    error_code: int
    description: str = ""
    parameters: _RetryAfter | None = None


_REPLY: Final[TypeAdapter[_Ok | _Failed]] = TypeAdapter(_Ok | _Failed)


class _User(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: StrictInt
    is_bot: bool
    username: str | None = None


class _Accepted(BaseModel):
    """The fields of the bot's User object used by group validation."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: _User


class _ChatInfo(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    type: str
    is_forum: bool | None = None


class _ChatReply(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: _ChatInfo


class _ChatMember(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    status: str
    user: _User
    can_manage_topics: bool | None = None
    can_delete_messages: bool | None = None
    is_member: bool | None = None


class _ChatMemberReply(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: _ChatMember


class _ChatMemberCountReply(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: StrictInt


class _ChatAdministratorsReply(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: list[_ChatMember]


class _WebhookInfo(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    url: str


class _WebhookReply(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: _WebhookInfo


_PROBE_REPLY: Final[TypeAdapter[_Accepted | _Failed]] = TypeAdapter(_Accepted | _Failed)
_WEBHOOK_REPLY: Final[TypeAdapter[_WebhookReply | _Failed]] = TypeAdapter(_WebhookReply | _Failed)
_CHAT_REPLY: Final[TypeAdapter[_ChatReply | _Failed]] = TypeAdapter(_ChatReply | _Failed)
_CHAT_MEMBER_REPLY: Final[TypeAdapter[_ChatMemberReply | _Failed]] = TypeAdapter(
    _ChatMemberReply | _Failed
)
_CHAT_MEMBER_COUNT_REPLY: Final[TypeAdapter[_ChatMemberCountReply | _Failed]] = TypeAdapter(
    _ChatMemberCountReply | _Failed
)
_CHAT_ADMINISTRATORS_REPLY: Final[TypeAdapter[_ChatAdministratorsReply | _Failed]] = TypeAdapter(
    _ChatAdministratorsReply | _Failed
)


class _ForumTopic(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    message_thread_id: StrictInt


class _CreatedTopic(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: _ForumTopic


class _ClosedTopic(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    ok: Literal[True]
    result: Literal[True]


_CREATE_TOPIC_REPLY: Final[TypeAdapter[_CreatedTopic | _Failed]] = TypeAdapter(
    _CreatedTopic | _Failed
)
_CLOSE_TOPIC_REPLY: Final[TypeAdapter[_ClosedTopic | _Failed]] = TypeAdapter(_ClosedTopic | _Failed)


def telegram_place(chat: int | str, thread: int | None = None) -> Place:
    """Return the place of a chat, or of a topic in it; the General topic is the chat alone."""
    topic = "" if thread is None else f"{PLACE_SEPARATOR}{thread}"
    return Place(TELEGRAM_CHANNEL, f"{chat}{topic}")


def chat_and_thread(place: Place) -> tuple[str, int | None]:
    """Return the chat a place id names, and its topic's thread, None outside a topic."""
    chat, _, thread = place.id.partition(PLACE_SEPARATOR)
    return chat, int(thread) if thread else None


class TopicEntry(Protocol):
    """A topic row as the journal stores it; the adapter decides what each state means."""

    @property
    def component(self) -> str | None: ...

    @property
    def thread_id(self) -> int: ...

    @property
    def state(self) -> str: ...


class TopicLog(Protocol):
    """The journal's mapping of each component to its topic.

    A row without a component is the General row of an older journal; no code makes one now.
    """

    def get(self, component: str | None) -> TopicEntry | None: ...

    def save(self, component: str | None, thread_id: int, state: str) -> None: ...

    def replace_if(
        self, component: str | None, expected_state: str, thread_id: int, state: str
    ) -> bool: ...

    def delete_if(self, component: str | None, expected_state: str) -> bool: ...

    def all(self) -> Sequence[TopicEntry]: ...

    def by_thread(self, thread_id: int) -> TopicEntry | None:
        """Return the topic that has `thread_id` in any state, or None."""
        ...


def uncertain_creation(product: str, component: str) -> str:
    """Return the start-up reason of an uncertain topic creation, with the repair commands."""
    return (
        f"Telegram topic creation for {component!r} has an uncertain result; inspect the forum. "
        f"If the topic exists, run `shikiri-yaku --product {product} telegram adopt {component} "
        f"<thread-id>`; if it does not, run "
        f"`shikiri-yaku --product {product} telegram forget {component}`."
    )


class TelegramChannel:
    """Sends, edits and deletes messages, each sent to one place.

    A message reference is `<chat id>/<message id>`, so `edit` can name the chat without being
    given the place again. A rate limit is waited out once; a second one is a ChannelError,
    which the sender tries again on its next tick. The core screens secrets and journals refusals.
    """

    def __init__(self, api: FileApi, clock: Clock) -> None:
        self._api = api
        self._clock = clock

    async def send(self, place: Place, message: Message) -> str:
        chat, thread = chat_and_thread(place)
        payload: dict[str, object] = {"chat_id": chat, **_content(message)}
        if thread is not None:
            payload["message_thread_id"] = thread
        if message.reply_to is not None:
            payload["reply_parameters"] = _reply_parameters(message.reply_to)
        if message.photo is None:
            reply = await self._request(SEND_MESSAGE, payload)
        else:
            # keep: a photo's text is its caption, the only text field sendPhoto has
            payload["caption"] = payload.pop("text")
            reply = await self._request(SEND_PHOTO, payload, photo=_read_photo(message.photo))
        if not isinstance(reply.result, _Sent):
            raise ChannelError(UNEXPECTED_REPLY)
        return f"{reply.result.chat.id}{REF_SEPARATOR}{reply.result.message_id}"

    async def edit(self, message_ref: str, message: Message) -> None:
        await self._request(EDIT_MESSAGE_TEXT, {**_target(message_ref), **_content(message)})

    async def delete(self, message_ref: str) -> None:
        await self._request(DELETE_MESSAGE, _target(message_ref))

    async def _request(
        self,
        method: str,
        payload: Mapping[str, object],
        *,
        photo: tuple[str, bytes] | None = None,
    ) -> _Ok:
        reply = await self._post(method, payload, photo)
        if (
            isinstance(reply, _Failed)
            and reply.error_code == TOO_MANY_REQUESTS
            and reply.parameters is not None
        ):
            await self._clock.sleep(reply.parameters.retry_after)
            reply = await self._post(method, payload, photo)
        if isinstance(reply, _Ok):
            return reply
        if reply.error_code == BAD_REQUEST:
            raise _refusal(reply)
        raise ChannelError(NOT_ACCEPTED)

    async def _post(
        self,
        method: str,
        payload: Mapping[str, object],
        photo: tuple[str, bytes] | None,
    ) -> _Ok | _Failed:
        if photo is None:
            body = await self._api.call(method, payload)
        else:
            body = await self._api.upload(method, payload, PHOTO_FIELD, *photo)
        try:
            return _REPLY.validate_python(body)
        except ValidationError as error:
            raise ChannelError(UNEXPECTED_REPLY) from error


def _read_photo(path: str) -> tuple[str, bytes]:
    """Return the file name and the bytes of a photo, or refuse it when it cannot be read."""
    photo = Path(path)
    try:
        return photo.name, photo.read_bytes()
    except OSError:
        raise ChannelRefusedError(PHOTO_UNREADABLE) from None


def _target(message_ref: str) -> dict[str, object]:
    """Return the chat and the message a reference names, as the Bot API takes them."""
    chat, _, message_id = message_ref.partition(REF_SEPARATOR)
    return {"chat_id": chat, "message_id": int(message_id)}


def _reply_parameters(message_ref: str) -> dict[str, object]:
    """Return the reply that answers the referenced message.

    The message is sent even when the PO has deleted the one it answers, so its button is not lost.
    """
    _, _, message_id = message_ref.partition(REF_SEPARATOR)
    return {"message_id": int(message_id), "allow_sending_without_reply": True}


def _refusal(reply: _Failed) -> ChannelRefusedError:
    """Return why a 400 refuses a request: a topic that is gone, or the platform's refusal.

    Telegram's own text is only matched here, never kept, since it could repeat a secret.
    """
    text = reply.description.casefold()
    if THREAD_NOT_FOUND in text or TOPIC_ID_INVALID in text:
        return PlaceGoneError(PLACE_GONE_REASON)
    return ChannelRefusedError(PLATFORM_REFUSED)


def _content(message: Message) -> dict[str, object]:
    """Refuse what Telegram would refuse before sending; then build the text and its markup.

    A link button has no callback data, so only the tap buttons are measured against its limit.
    The limit counts the characters the PO reads, not the markup that sets the heading in bold.
    """
    if len(message.shown()) > MESSAGE_TEXT_LIMIT:
        raise ChannelRefusedError(TEXT_TOO_LONG)
    for button in message.buttons:
        if not button.url and len(button.data.encode()) > CALLBACK_DATA_LIMIT:
            raise ChannelRefusedError(BUTTON_DATA_TOO_LONG)
    return {
        "text": _html_text(message),
        "parse_mode": HTML_PARSE_MODE,
        "reply_markup": _markup(message),
    }


def _markup(message: Message) -> dict[str, object]:
    """Return the reply box of a message that waits for text, else its keyboard.

    One button per row. An empty keyboard is what removes the buttons of a final state.
    Telegram takes one markup per message, so the reply box replaces the buttons.
    """
    if message.expects_reply:
        return {"force_reply": True, "input_field_placeholder": INPUT_PLACEHOLDER}
    keyboard = [[_keyboard_button(button)] for button in message.buttons]
    return {"inline_keyboard": keyboard}


def _html_text(message: Message) -> str:
    """Return the message in Telegram's HTML mode: the heading in bold, every text escaped.

    Telegram reads only `&`, `<` and `>` in text as markup, so those are escaped. The bold tags
    around the heading are the only markup the message adds.
    """
    heading = f"<b>{_escape(message.heading)}</b>" if message.heading else ""
    return join_blocks(heading, _escape(message.text))


def _escape(text: str) -> str:
    return html.escape(text, quote=False)


def _keyboard_button(button: Button) -> dict[str, str]:
    if button.url:
        return {"text": button.label, "url": button.url}
    return {"text": button.label, "callback_data": button.data}


async def probe_bot(
    api: BotApi,
    group_id: int | None = None,
    owners: tuple[int, ...] = (),
    *,
    allow_other_members: bool = False,
    shared_group: bool = False,
    delete_right: bool = False,
) -> None:
    """Check bot authentication and the configured group's topic and membership requirements.

    `delete_right` adds the right that deletes Expert topics; it is required only with `[expert]`.
    """
    body = await api.call(GET_ME, {})
    reply = _validated(body, _PROBE_REPLY)
    if isinstance(reply, _Failed):
        raise ChannelUnavailableError(NOT_ACCEPTED)
    if not reply.result.is_bot:
        raise ChannelError(BOT_NOT_IDENTIFIED)
    await _probe_webhook(api)
    if group_id is not None:
        await _probe_group(
            api,
            group_id,
            owners,
            reply.result.id,
            allow_other_members=allow_other_members,
            shared_group=shared_group,
            delete_right=delete_right,
        )


class TelegramChannelCheck:
    """The Telegram adapter's implementation of the channel readiness check."""

    def __init__(
        self,
        api: BotApi,
        token_file: Path,
        group_id: int | None = None,
        owners: tuple[int, ...] = (),
        *,
        allow_other_members: bool = False,
        shared_group: bool = False,
        delete_right: bool = False,
        topics: TopicLog | None = None,
        product: str = "",
    ) -> None:
        self._api = api
        self._token_file = token_file
        self._group_id = group_id
        self._owners = owners
        self._allow_other_members = allow_other_members
        self._shared_group = shared_group
        self._delete_right = delete_right
        self._topics = topics
        self._product = product

    async def verify(self) -> None:
        await probe_bot(
            self._api,
            self._group_id,
            self._owners,
            allow_other_members=self._allow_other_members,
            shared_group=self._shared_group,
            delete_right=self._delete_right,
        )

    async def report(self) -> list[CheckLine]:
        lines = [CheckLine("token file", detail=_token_problem(self._token_file))]
        if self._allow_other_members:
            lines.append(CheckLine("group", status=OTHER_MEMBERS_NOTE))
        if self._topics is not None and self._product:
            lines.extend(
                CheckLine(
                    f"topic {topic.component}",
                    detail=uncertain_creation(self._product, topic.component),
                )
                for topic in self._topics.all()
                if topic.component is not None and topic.state == TOPIC_CREATING
            )
        return lines


def _token_problem(token: Path) -> str | None:
    try:
        status = token.stat()
    except FileNotFoundError:
        return f"{token} does not exist"
    except OSError as error:
        return f"{token} cannot be read: {error}"
    if not stat.S_ISREG(status.st_mode):
        return f"{token} is not a regular file"
    mode = stat.S_IMODE(status.st_mode)
    return None if mode == TOKEN_MODE else f"{token} has mode {mode:04o}, must be {TOKEN_MODE:04o}"


async def _probe_webhook(api: BotApi) -> None:
    # keep: getUpdates is refused while a webhook is set, so the PO's replies would never be read
    reply = _validated(await api.call(GET_WEBHOOK_INFO, {}), _WEBHOOK_REPLY)
    if isinstance(reply, _Failed):
        raise ChannelUnavailableError(NOT_ACCEPTED)
    if reply.result.url:
        host = urlsplit(reply.result.url).hostname or UNKNOWN_HOST
        raise ChannelError(WEBHOOK_SET.format(host=host))


class TelegramForumTopics:
    """The topics of the configured group through the Bot API.

    Component topics are created and closed at start-up. The other operations are the channel's
    Rooms: a room is a topic, and its id is the thread number as text.
    """

    def __init__(self, api: BotApi, group_id: int) -> None:
        self._api = api
        self._group_id = group_id

    async def create(self, name: str) -> int:
        body = await self._api.call(CREATE_FORUM_TOPIC, {"chat_id": self._group_id, "name": name})
        reply = _validated(body, _CREATE_TOPIC_REPLY)
        if isinstance(reply, _Failed):
            # keep: a 400 or 403 refused the creation for good, so no topic exists
            if reply.error_code in DEFINITE_REFUSAL_CODES:
                raise ChannelRefusedError(PLATFORM_REFUSED)
            raise ChannelError(NOT_ACCEPTED)
        return reply.result.message_thread_id

    async def open(self, title: str) -> str:
        body = await self._api.call(
            CREATE_FORUM_TOPIC,
            {
                "chat_id": self._group_id,
                "name": title[:TOPIC_NAME_LIMIT],
                "icon_color": EXPERT_TOPIC_COLOR,
            },
        )
        reply = _validated(body, _CREATE_TOPIC_REPLY)
        if isinstance(reply, _Failed):
            raise ChannelError(NOT_ACCEPTED)
        return str(reply.result.message_thread_id)

    def place(self, room: str) -> Place:
        return telegram_place(self._group_id, int(room))

    def room_of(self, place: Place) -> str | None:
        chat, thread = chat_and_thread(place)
        if chat != str(self._group_id) or thread is None:
            return None
        return str(thread)

    async def rename(self, room: str, title: str) -> None:
        body = await self._api.call(
            EDIT_FORUM_TOPIC,
            {
                "chat_id": self._group_id,
                "message_thread_id": int(room),
                "name": title[:TOPIC_NAME_LIMIT],
            },
        )
        reply = _validated(body, _CLOSE_TOPIC_REPLY)
        if isinstance(reply, _Failed):
            if reply.error_code in DEFINITE_REFUSAL_CODES:
                raise ChannelRefusedError(PLATFORM_REFUSED)
            raise ChannelError(NOT_ACCEPTED)

    def link(self, room: str) -> str:
        group = str(self._group_id).removeprefix(TELEGRAM_SUPERGROUP_PREFIX)
        return f"https://t.me/c/{group}/{room}"

    async def close(self, thread_id: int) -> None:
        body = await self._api.call(
            CLOSE_FORUM_TOPIC,
            {"chat_id": self._group_id, "message_thread_id": thread_id},
        )
        reply = _validated(body, _CLOSE_TOPIC_REPLY)
        if isinstance(reply, _Failed):
            raise ChannelError(NOT_ACCEPTED)

    async def delete(self, room: str) -> None:
        """Delete the topic and its messages; a refusal is ChannelRefusedError, a gone topic too."""
        body = await self._api.call(
            DELETE_FORUM_TOPIC,
            {"chat_id": self._group_id, "message_thread_id": int(room)},
        )
        reply = _validated(body, _CLOSE_TOPIC_REPLY)
        if isinstance(reply, _Failed):
            if reply.error_code == BAD_REQUEST:
                raise _refusal(reply)
            if reply.error_code == FORBIDDEN:
                raise ChannelRefusedError(PLATFORM_REFUSED)
            raise ChannelError(NOT_ACCEPTED)


class TelegramSharedChat:
    """The shared forum group: every instance answers outside topics, and `@bot` addresses one."""

    def __init__(self, api: BotApi) -> None:
        self._api = api

    def is_main(self, place: Place) -> bool:
        # keep: General has no thread, and neither has a private chat
        return chat_and_thread(place)[1] is None

    async def addressed(self, word: str) -> bool:
        _, _, address = word.partition("@")
        if not address:
            return False
        return address.casefold() == (await self._bot_name()).casefold()

    async def command_label(self, command: str) -> str:
        return f"{command}@{await self._bot_name()}"

    async def _bot_name(self) -> str:
        reply = _validated(await self._api.call(GET_ME, {}), _PROBE_REPLY)
        if isinstance(reply, _Failed) or not reply.result.username:
            raise ChannelUnavailableError(BOT_NOT_IDENTIFIED)
        return reply.result.username


async def _probe_group(
    api: BotApi,
    group_id: int,
    owners: tuple[int, ...],
    bot_id: int,
    *,
    allow_other_members: bool,
    shared_group: bool,
    delete_right: bool,
) -> None:
    group = _validated(await api.call(GET_CHAT, {"chat_id": group_id}), _CHAT_REPLY)
    if isinstance(group, _Failed):
        raise _probe_refusal(group, GROUP_NOT_READABLE)
    if group.result.type != SUPERGROUP or group.result.is_forum is not True:
        raise ChannelError(GROUP_NOT_FORUM)

    bot = await _chat_member(api, group_id, bot_id, BOT_TOPIC_RIGHTS)
    if bot.user.id != bot_id or not bot.user.is_bot or not _has_topic_right(bot):
        raise ChannelError(BOT_TOPIC_RIGHTS)
    if delete_right and not _has_delete_right(bot):
        raise ChannelError(BOT_DELETE_RIGHT)
    for owner_id in set(owners) - {bot_id}:
        owner = await _chat_member(api, group_id, owner_id, OWNER_NOT_MEMBER)
        if not _is_member(owner, owner_id):
            raise ChannelError(OWNER_NOT_MEMBER)

    if not allow_other_members:
        allowed = set(owners) | {bot_id}
        if shared_group:
            allowed |= await _bot_administrators(api, group_id, owners)
        await _probe_member_count(api, group_id, len(allowed))


async def _bot_administrators(api: BotApi, group_id: int, owners: tuple[int, ...]) -> set[int]:
    # keep: only administrator bots are listed, so a bot that is not an administrator is refused
    reply = _validated(
        await api.call(GET_CHAT_ADMINISTRATORS, {"chat_id": group_id, "return_bots": True}),
        _CHAT_ADMINISTRATORS_REPLY,
    )
    if isinstance(reply, _Failed):
        raise _probe_refusal(reply, GROUP_MEMBER_COUNT_UNAVAILABLE)
    bots: set[int] = set()
    for admin in reply.result:
        if admin.user.is_bot:
            bots.add(admin.user.id)
        elif admin.user.id not in owners:
            raise ChannelError(GROUP_HAS_OTHER_MEMBERS)
    return bots


async def _probe_member_count(api: BotApi, group_id: int, expected: int) -> None:
    # keep: every member of the group reads its messages, so by default it holds only the owners
    count = _validated(
        await api.call(GET_CHAT_MEMBER_COUNT, {"chat_id": group_id}), _CHAT_MEMBER_COUNT_REPLY
    )
    if isinstance(count, _Failed):
        raise ChannelUnavailableError(GROUP_MEMBER_COUNT_UNAVAILABLE)
    if count.result != expected:
        raise ChannelError(GROUP_HAS_OTHER_MEMBERS)


async def _chat_member(api: BotApi, group_id: int, user_id: int, failure: str) -> _ChatMember:
    reply = _validated(
        await api.call(GET_CHAT_MEMBER, {"chat_id": group_id, "user_id": user_id}),
        _CHAT_MEMBER_REPLY,
    )
    if isinstance(reply, _Failed):
        raise _probe_refusal(reply, failure)
    return reply.result


def _probe_refusal(reply: _Failed, failure: str) -> ChannelError:
    """Return the error of a refused check: definite for 400 and 403, otherwise unavailable."""
    if reply.error_code in DEFINITE_REFUSAL_CODES:
        return ChannelError(failure)
    return ChannelUnavailableError(failure)


def _has_topic_right(member: _ChatMember) -> bool:
    return member.status == CREATOR or (
        member.status == ADMINISTRATOR and member.can_manage_topics is True
    )


def _has_delete_right(member: _ChatMember) -> bool:
    return member.status == CREATOR or (
        member.status == ADMINISTRATOR and member.can_delete_messages is True
    )


def _is_member(member: _ChatMember, user_id: int) -> bool:
    if member.user.id != user_id or member.user.is_bot:
        return False
    return member.status in MEMBER_STATUSES or (
        member.status == RESTRICTED and member.is_member is True
    )


def _validated[T](body: object, adapter: TypeAdapter[T]) -> T:
    try:
        return adapter.validate_python(body)
    except ValidationError as error:
        raise ChannelUnavailableError(UNEXPECTED_REPLY) from error
