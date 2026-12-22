"""Integration tests of run and doctor through bootstrap.main."""

from __future__ import annotations

import json
import multiprocessing
import os
import re
import signal
import sys
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any, Final, override

import httpx
import pytest
from mcp.types import CallToolResult, ListToolsResult, Tool
from typer.main import get_command

from shikiri_yaku import cli
from shikiri_yaku.adapters.shikiru_mcp import DECLARED_TOOLS, stdio_connector
from shikiri_yaku.adapters.telegram import OTHER_MEMBERS_NOTE, TOPIC_CREATING, UNASSIGNED_THREAD
from shikiri_yaku.adapters.telegram_http import HttpBotApi
from shikiri_yaku.bootstrap import adopt_topic, compose, forget_topic, main, stats_measures
from shikiri_yaku.instance import instance_lock
from shikiri_yaku.journal import JOURNAL_FILE_NAME, Database
from shikiri_yaku.journal.database import LATEST_VERSION
from shikiri_yaku.journal.topics import TopicStore
from shikiri_yaku.ports import ChannelStartupError, CommandError, CommandResult, CommandRunner
from shikiri_yaku.service import service_file, unit_path
from shikiri_yaku.settings import SHIKIRU_EXECUTABLE, CliSettings
from tests.support.clock import NapClock
from tests.support.telegram_bot import FIXTURES, GET_WEBHOOK_INFO, FakeBotApi

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
    from multiprocessing.synchronize import Event
    from pathlib import Path

    from shikiri_yaku.adapters.shikiru_mcp import ToolSession
    from shikiri_yaku.bootstrap import BotFactory, Composition
    from shikiri_yaku.settings import Settings

_PRODUCT: Final = "shop"
_ATTEMPTS: Final = 100
_ATTEMPT_WAIT_S: Final = 0.1
_SERVING_TIMEOUT_S: Final = 30
_EXIT_TIMEOUT_S: Final = 30
_HTTP_OK: Final = 200
_UNAUTHORIZED: Final = 401
_GROUP_ID: Final = -1009
_BOT_ID: Final = 4242
_USAGE_ERROR: Final = 2
_DEFAULT_TAIL: Final = re.compile(r"Default: \S.*$")
_MARKUP: Final = re.compile(r"\[/?[^\]]*\]")
_GLOBAL_OPTIONS: Final = frozenset({"--product", "--home", "--json", "--version"})
_PASSED_MARK: Final = "✔ "
_FAILED_MARK: Final = "✘ "
_SEPARATOR: Final = " · "
_CLI_SETTINGS: Final = CliSettings()

type _Breakage = Callable[[Path], None]


@dataclass(frozen=True, slots=True)
class _UserEnvironment:
    home: Path
    executable: Path


def _directory(home: Path) -> Path:
    return home / _PRODUCT


def _instance(home: Path) -> Path:
    directory = _directory(home)
    component = home / "api"
    component.mkdir(parents=True)
    (directory / "secrets").mkdir(parents=True)
    (directory / "config.toml").write_text(
        f'product = "{_PRODUCT}"\n\n[[components]]\nname = "api"\npath = "{component}"\n\n'
        "[channels.telegram]\nowners = [123456789]\n",
        encoding="utf-8",
    )
    token = directory / "secrets" / "telegram.token"
    token.write_text("", encoding="utf-8")
    token.chmod(0o600)
    return directory


def _group_instance(
    home: Path, *, allow_other_members: bool = False, shared_group: bool = False
) -> Path:
    directory = _instance(home)
    config = directory / "config.toml"
    allowed = "true" if allow_other_members else "false"
    shared = "true" if shared_group else "false"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "owners = [123456789]",
            f"owners = [123456789]\ngroup_id = {_GROUP_ID}\nallow_other_members = {allowed}"
            f"\nshared_group = {shared}",
        ),
        encoding="utf-8",
    )
    return directory


def _doctor_lines(output: str) -> tuple[list[str], str]:
    """Split doctor's output into its check lines and its summary, which a blank line separates."""
    *checks, blank, summary = output.splitlines()
    assert blank == ""
    return checks, summary


def _failed(output: str) -> set[str]:
    checks, _summary = _doctor_lines(output)
    failed = [line.removeprefix(_FAILED_MARK) for line in checks if line.startswith(_FAILED_MARK)]
    return {line.partition(_SEPARATOR)[0].lower() for line in failed}


def _remove_config(home: Path) -> None:
    (_directory(home) / "config.toml").unlink()


def _remove_component(home: Path) -> None:
    (home / "api").rmdir()


def _loosen_token(home: Path) -> None:
    (_directory(home) / "secrets" / "telegram.token").chmod(0o644)


def _journal_too_new(home: Path) -> None:
    database = Database.open(_directory(home) / JOURNAL_FILE_NAME)
    database.connection.execute(f"PRAGMA user_version = {LATEST_VERSION + 1}")
    database.close()


def _journal_not_a_database(home: Path) -> None:
    (_directory(home) / JOURNAL_FILE_NAME).write_bytes(b"not a journal" * 100)


def _journal_becomes_directory(home: Path) -> None:
    (_directory(home) / JOURNAL_FILE_NAME).mkdir()


def _config_becomes_directory(home: Path) -> None:
    config = _directory(home) / "config.toml"
    config.unlink()
    config.mkdir()


def _config_not_utf8(home: Path) -> None:
    (_directory(home) / "config.toml").write_bytes(b"\xff" * 10)


def _bare_product(home: Path) -> None:
    """A config with neither components nor channels: settings reports both on separate lines."""
    directory = _directory(home)
    directory.mkdir(parents=True)
    (directory / "config.toml").write_text(f'product = "{_PRODUCT}"\n', encoding="utf-8")


def _token_becomes_directory(home: Path) -> None:
    token = _directory(home) / "secrets" / "telegram.token"
    token.unlink()
    token.mkdir()
    token.chmod(0o600)


def _secrets_become_file(home: Path) -> None:
    secrets = _directory(home) / "secrets"
    (secrets / "telegram.token").unlink()
    secrets.rmdir()
    secrets.write_text("", encoding="utf-8")


def _lock_becomes_directory(home: Path) -> None:
    (_directory(home) / "instance.lock").mkdir()


def _token_path_and_lock_broken(home: Path) -> None:
    _secrets_become_file(home)
    _lock_becomes_directory(home)


class _StatusSession:
    async def list_tools(self) -> ListToolsResult:
        return ListToolsResult(tools=[Tool(name=name, inputSchema={}) for name in DECLARED_TOOLS])

    async def call_tool(self, name: str, arguments: dict[str, Any], *_ignored: object) -> object:
        if name in {"wait_for_events", "list_escalations", "list_tasks"}:
            await NapClock().sleep(arguments.get("timeout_s", 0))
            return CallToolResult(content=[], structuredContent={"result": []}, isError=False)
        assert name == "status"
        return CallToolResult(
            content=[],
            structuredContent={"engine_up": True, "quotas": {}},
            isError=False,
        )


@asynccontextmanager
async def _answering_link() -> AsyncGenerator[ToolSession]:
    yield _StatusSession()  # pyright: ignore[reportReturnType]


class _unreachable_link:  # noqa: N801 -- used like the link factories next to it
    async def __aenter__(self) -> ToolSession:
        message = "no such executable"
        raise FileNotFoundError(message)

    async def __aexit__(self, *_ignored: object) -> None: ...


class _RefusingBotApi:
    """Answers every call as the Bot API does for a token it does not accept."""

    async def call(self, method: str, payload: Mapping[str, object]) -> object:  # noqa: ARG002 -- BotApi's signature
        return {"ok": False, "error_code": _UNAUTHORIZED, "description": "Unauthorized"}


def _accepting_bot(_settings: Settings) -> FakeBotApi:
    return FakeBotApi()


def _other_bot_administrator(user_id: int) -> Any:
    entry = _telegram_fixture("forum_bot_member.json")["result"]
    entry["user"] = {"id": user_id, "is_bot": True, "first_name": "Other instance bot"}
    return entry


class _GroupBot(FakeBotApi):
    def __init__(
        self,
        *,
        forum: bool = True,
        bot_admin: bool = True,
        manage_topics: bool = True,
        extra_member: bool = False,
        admin_bots: int = 0,
        administrator_error_code: int | None = None,
    ) -> None:
        super().__init__()
        self.forum = forum
        self.bot_admin = bot_admin
        self.manage_topics = manage_topics
        self.extra_member = extra_member
        self.admin_bots = admin_bots
        self.administrator_error_code = administrator_error_code
        self.methods: list[str] = []

    async def call(self, method: str, payload: Mapping[str, object]) -> object:
        self.methods.append(method)
        if method == "getChat":
            reply = _telegram_fixture("forum_group.json")
            reply["result"]["is_forum"] = self.forum
            return reply
        if method == "getChatMember":
            return self._member(payload["user_id"])
        if method == "getChatMemberCount":
            reply = _telegram_fixture("forum_member_count.json")
            if self.extra_member:
                reply["result"] += 1
            reply["result"] += self.admin_bots
            return reply
        if method == "getChatAdministrators":
            return (
                {
                    "ok": False,
                    "error_code": self.administrator_error_code,
                    "description": "Refused",
                }
                if self.administrator_error_code is not None
                else {"ok": True, "result": self._administrators()}
            )
        if method == "createForumTopic":
            return _telegram_fixture("forum_topic_created.json")
        return await super().call(method, payload)

    def _administrators(self) -> list[Any]:
        own = [_telegram_fixture("forum_bot_member.json")["result"]] if self.bot_admin else []
        others = [
            _other_bot_administrator(_BOT_ID + number) for number in range(1, self.admin_bots + 1)
        ]
        return own + others

    def _member(self, user_id: object) -> object:
        if user_id != _BOT_ID:
            return _telegram_fixture("forum_owner_member.json")
        if not self.bot_admin:
            reply = _telegram_fixture("forum_owner_member.json")
            reply["result"]["user"]["id"] = _BOT_ID
            reply["result"]["user"]["is_bot"] = True
            return reply
        reply = _telegram_fixture("forum_bot_member.json")
        reply["result"]["can_manage_topics"] = self.manage_topics
        return reply


def _telegram_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _http_bot_on(transport: httpx.AsyncBaseTransport) -> BotFactory:
    """The real Bot API transport, with its network replaced by `transport`."""
    return lambda settings: HttpBotApi(
        settings.telegram.token_file, settings.operator.telegram_call_timeout_s, transport=transport
    )


_SHIKIRU_SUPPORTED: Final = CommandResult(returncode=0, stdout="0.1.1\n", stderr="")
_SUDO_PASSWORD_NEEDED: Final = CommandResult(
    returncode=1, stdout="", stderr="sudo: a password is required\n"
)
_SUDO_PASSWORDLESS: Final = CommandResult(returncode=0, stdout="", stderr="")
_SUDO_ABSENT: Final = CommandError("sudo: command not found")


def _shikiru_says(stdout: str, returncode: int = 0) -> CommandResult:
    return CommandResult(returncode=returncode, stdout=stdout, stderr="")


class _Clis(CommandRunner):
    """Runs the CLIs' version flags, and fails to start each CLI named in `missing`.

    `shikiru` is what `shikiru --version` answers, or the error it raises. `sudo` is what
    `sudo -n true` answers, or the error it raises.
    """

    def __init__(
        self,
        missing: frozenset[str] = frozenset(),
        shikiru: CommandResult | CommandError = _SHIKIRU_SUPPORTED,
        sudo: CommandResult | CommandError = _SUDO_PASSWORD_NEEDED,
    ) -> None:
        self._missing = missing
        self._shikiru = shikiru
        self._sudo = sudo

    @override
    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        del timeout_s, cwd, env
        if argv[0] in self._missing:
            message = f"{argv[0]}: command not found"
            raise CommandError(message)
        if argv[0] == SHIKIRU_EXECUTABLE:
            if isinstance(self._shikiru, CommandError):
                raise self._shikiru
            return self._shikiru
        if argv[0] == "sudo":
            if isinstance(self._sudo, CommandError):
                raise self._sudo
            return self._sudo
        return CommandResult(returncode=0, stdout="", stderr="")


def _with_reasoner(directory: Path) -> None:
    config = directory / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + '\n[reasoner]\nladder = ["claude:haiku"]\n',
        encoding="utf-8",
    )


def _with_admin(directory: Path) -> None:
    config = directory / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + '\n[expert]\nladder = ["claude:haiku"]\n\n[admin]\nadmins = [123456789]\n',
        encoding="utf-8",
    )


def _run_doctor(
    home: Path,
    link: Callable[[], Any] = _answering_link,
    bot: BotFactory = _accepting_bot,
    commands: CommandRunner | None = None,
    product: str | None = _PRODUCT,
    *,
    json_output: bool = False,
    shikiru: CommandResult | CommandError = _SHIKIRU_SUPPORTED,
    sudo: CommandResult | CommandError = _SUDO_PASSWORD_NEEDED,
) -> int:
    composed = partial(compose, link=lambda _executable, _project: link, bot=bot, commands=commands)
    product_option = [] if product is None else ["--product", product]
    json_option = ["--json"] if json_output else []
    return cli.main(
        [*product_option, *json_option, "--home", str(home), "doctor"],
        composed,
        stats_measures,
        adopt_topic,
        forget_topic,
        commands=_Clis(shikiru=shikiru, sudo=sudo),
        clock=NapClock(),
        cli_settings=_CLI_SETTINGS,
    )


def test_doctor_passes_a_valid_instance(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path) == 0
    output = capsys.readouterr().out
    checks, summary = _doctor_lines(output)
    assert _failed(output) == set()
    assert all(line.startswith(_PASSED_MARK) and _SEPARATOR in line for line in checks)
    assert summary == f"✔ Doctor passed · {len(checks)} checks"
    assert "\x1b[" not in output


def test_doctor_json_is_one_object_with_the_documented_keys(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, json_output=True) == 0
    output = capsys.readouterr().out
    document = json.loads(output)
    assert set(document) == {"passed", "failed", "total", "checks"}
    assert (document["passed"], document["failed"]) == (True, 0)
    assert document["total"] == len(document["checks"])
    assert all(set(check) == {"name", "passed", "detail"} for check in document["checks"])
    assert "\x1b[" not in output


def test_doctor_json_names_the_failed_check_and_exits_non_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)
    _remove_component(tmp_path)

    assert _run_doctor(tmp_path, json_output=True) == 1
    document = json.loads(capsys.readouterr().out)
    assert (document["passed"], document["failed"]) == (False, 1)
    assert [check["name"] for check in document["checks"] if not check["passed"]] == ["components"]


@pytest.mark.parametrize(
    ("shikiru", "expected"),
    [
        pytest.param(_shikiru_says("0.0.9\n"), 1, id="below-lowest"),
        pytest.param(_shikiru_says("0.1.0\n"), 1, id="before-first-release"),
        pytest.param(_shikiru_says("0.1.1\n"), 0, id="the-minimum"),
        pytest.param(_shikiru_says("0.1.5\n"), 0, id="later-patch"),
        pytest.param(_shikiru_says("0.1.4.dev3+gabc\n"), 0, id="development-build-of-a-patch"),
        pytest.param(_shikiru_says("0.2.0\n"), 0, id="later-minor"),
        pytest.param(_shikiru_says("0.3.0\n"), 0, id="later-minor-0.3"),
        pytest.param(_shikiru_says("1.0.0\n"), 0, id="later-major"),
        pytest.param(_shikiru_says("1.0.0rc1\n"), 0, id="pre-release-of-a-later-major"),
        pytest.param(_shikiru_says("0.10.0\n"), 0, id="later-minor-compared-as-numbers"),
        pytest.param(_shikiru_says("shikiru is fine\n"), 1, id="unparseable-output"),
        pytest.param(_shikiru_says(""), 1, id="empty-output"),
        pytest.param(_shikiru_says("0.1.1\n", returncode=1), 1, id="failing-command"),
        pytest.param(CommandError("shikiru: command not found"), 1, id="cannot-start"),
    ],
)
def test_doctor_checks_the_shikiru_version_against_the_minimum(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    shikiru: CommandResult | CommandError,
    expected: int,
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, shikiru=shikiru) == expected
    assert _failed(capsys.readouterr().out) == (set() if expected == 0 else {"shikiru version"})


def test_doctor_json_names_the_shikiru_version_it_found_and_the_minimum(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, json_output=True, shikiru=_shikiru_says("0.0.9\n")) == 1
    document = json.loads(capsys.readouterr().out)
    (check,) = [check for check in document["checks"] if check["name"] == "Shikiru version"]
    assert check["passed"] is False
    assert "0.0.9" in check["detail"]
    assert "0.1.1" in check["detail"]


@pytest.mark.parametrize(
    ("sudo", "expected"),
    [
        pytest.param(_SUDO_ABSENT, 0, id="sudo-absent"),
        pytest.param(_SUDO_PASSWORD_NEEDED, 0, id="sudo-asks-for-a-password"),
        pytest.param(_SUDO_PASSWORDLESS, 1, id="passwordless-sudo"),
    ],
)
def test_doctor_reports_passwordless_sudo_in_an_admin_instance(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    sudo: CommandResult | CommandError,
    expected: int,
) -> None:
    _instance(tmp_path)
    _with_admin(_directory(tmp_path))

    assert _run_doctor(tmp_path, commands=_Clis(), sudo=sudo) == expected
    output = capsys.readouterr().out
    assert "admin sudo" in output.lower()
    assert _failed(output) == (set() if expected == 0 else {"admin sudo"})


@pytest.mark.parametrize(
    ("sudo", "passed"),
    [
        pytest.param(_SUDO_ABSENT, True, id="sudo-absent"),
        pytest.param(_SUDO_PASSWORDLESS, False, id="passwordless-sudo"),
    ],
)
def test_doctor_json_names_the_admin_sudo_check(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    sudo: CommandResult | CommandError,
    passed: bool,
) -> None:
    _instance(tmp_path)
    _with_admin(_directory(tmp_path))

    assert _run_doctor(tmp_path, commands=_Clis(), json_output=True, sudo=sudo) == (
        0 if passed else 1
    )
    document = json.loads(capsys.readouterr().out)
    (check,) = [check for check in document["checks"] if check["name"] == "admin sudo"]
    assert check["passed"] is passed


def test_doctor_adds_no_admin_sudo_check_without_admin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, sudo=_SUDO_PASSWORDLESS) == 0
    assert "admin sudo" not in capsys.readouterr().out


@pytest.mark.parametrize(
    (
        "forum",
        "bot_admin",
        "manage_topics",
        "extra_member",
        "allow_other_members",
        "expected",
    ),
    [
        pytest.param(True, True, True, False, False, 0, id="equal-refused"),
        pytest.param(True, True, True, False, True, 0, id="equal-allowed"),
        pytest.param(True, True, True, True, False, 1, id="larger-refused"),
        pytest.param(True, True, True, True, True, 0, id="larger-allowed"),
        pytest.param(True, True, False, False, False, 1, id="no-topic-right-refused"),
        pytest.param(True, True, False, False, True, 1, id="no-topic-right-allowed"),
        pytest.param(True, False, True, False, False, 1, id="bot-not-admin-refused"),
        pytest.param(True, False, True, True, True, 1, id="bot-not-admin-allowed"),
        pytest.param(False, True, True, False, False, 1, id="not-forum-refused"),
        pytest.param(False, True, True, False, True, 1, id="not-forum-allowed"),
    ],
)
def test_doctor_checks_topic_group_configuration(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    forum: bool,
    bot_admin: bool,
    manage_topics: bool,
    extra_member: bool,
    allow_other_members: bool,
    expected: int,
) -> None:
    _group_instance(tmp_path, allow_other_members=allow_other_members)

    assert (
        _run_doctor(
            tmp_path,
            bot=lambda _settings: _GroupBot(
                forum=forum,
                bot_admin=bot_admin,
                manage_topics=manage_topics,
                extra_member=extra_member,
            ),
        )
        == expected
    )
    assert _failed(capsys.readouterr().out) == (set() if expected == 0 else {"channel"})


@pytest.mark.parametrize("allow_other_members", [True, False])
def test_doctor_names_the_effect_of_allowing_other_members_only_when_allowed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], *, allow_other_members: bool
) -> None:
    _group_instance(tmp_path, allow_other_members=allow_other_members)

    assert _run_doctor(tmp_path, bot=lambda _settings: _GroupBot()) == 0
    checks, _summary = _doctor_lines(capsys.readouterr().out)
    assert any(OTHER_MEMBERS_NOTE in line for line in checks) is allow_other_members


@pytest.mark.parametrize(
    ("breakage", "failed"),
    [
        (_remove_config, {"config"}),
        (_config_becomes_directory, {"config"}),
        (_config_not_utf8, {"config"}),
        (_remove_component, {"components"}),
        (_loosen_token, {"token file"}),
        (_token_becomes_directory, {"token file"}),
        (_secrets_become_file, {"token file"}),
        (_lock_becomes_directory, {"instance lock"}),
        (_token_path_and_lock_broken, {"token file", "instance lock"}),
        (_journal_too_new, {"journal"}),
        (_journal_not_a_database, {"journal"}),
        (_journal_becomes_directory, {"journal"}),
    ],
)
def test_doctor_names_each_failed_check_and_exits_non_zero(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    breakage: _Breakage,
    failed: set[str],
) -> None:
    _instance(tmp_path)
    breakage(tmp_path)

    assert _run_doctor(tmp_path) == 1
    output = capsys.readouterr().out
    checks, summary = _doctor_lines(output)
    assert _failed(output) == failed
    assert summary == f"✘ Doctor failed · {len(failed)} of {len(checks)} checks"


def test_doctor_names_a_component_whose_mcp_link_does_not_come_up(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, _unreachable_link) == 1
    assert _failed(capsys.readouterr().out) == {"link api"}


def test_doctor_names_a_reasoner_rung_whose_cli_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _with_reasoner(_instance(tmp_path))

    assert _run_doctor(tmp_path, commands=_Clis(frozenset({"claude"}))) == 1
    assert _failed(capsys.readouterr().out) == {"reasoner claude:haiku"}


def test_doctor_names_a_muse_rung_whose_cli_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _instance(tmp_path) / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + '\n[reasoner]\nladder = ["muse:muse-ember-1.0"]\n',
        encoding="utf-8",
    )

    assert _run_doctor(tmp_path, commands=_Clis(frozenset({"muse"}))) == 1
    assert _failed(capsys.readouterr().out) == {"reasoner muse:muse-ember-1.0"}


def test_doctor_passes_a_reasoner_rung_whose_cli_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _with_reasoner(_instance(tmp_path))

    assert _run_doctor(tmp_path, commands=_Clis()) == 0
    assert _failed(capsys.readouterr().out) == set()


def test_doctor_probes_a_configured_expert_rung(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _instance(tmp_path) / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + '\n[expert]\nladder = ["claude:haiku"]\n',
        encoding="utf-8",
    )

    assert _run_doctor(tmp_path, commands=_Clis(frozenset({"claude"}))) == 1
    assert _failed(capsys.readouterr().out) == {"expert claude:haiku"}


def _with_unknown_adapter(directory: Path) -> None:
    config = directory / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + '\n[reasoner]\nladder = ["gemini:haiku"]\n',
        encoding="utf-8",
    )


def test_doctor_names_an_unknown_adapter_as_a_config_problem(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _with_unknown_adapter(_instance(tmp_path))

    assert _run_doctor(tmp_path) == 1
    output = capsys.readouterr().out
    assert _failed(output) == {"config"}
    assert "gemini" in output
    assert "claude, codex" in output


def test_doctor_has_no_expert_probe_without_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, commands=_Clis(frozenset({"claude", "codex"}))) == 0
    checks, _summary = _doctor_lines(capsys.readouterr().out)
    assert not any("expert" in check for check in checks)


def test_doctor_names_a_telegram_bot_that_refuses_the_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, bot=lambda _settings: _RefusingBotApi()) == 1
    assert _failed(capsys.readouterr().out) == {"channel"}


_WEBHOOK_URL: Final = "https://hooks.example.net/shikiri/secret-path-7f3a"


class _WebhookBot(FakeBotApi):
    def __init__(self, url: str) -> None:
        super().__init__()
        self.url = url

    async def call(self, method: str, payload: Mapping[str, object]) -> object:
        if method == GET_WEBHOOK_INFO:
            reply = _telegram_fixture("get_webhook_info.json")
            reply["result"]["url"] = self.url
            return reply
        return await super().call(method, payload)


@pytest.mark.parametrize(("url", "failed"), [("", set[str]()), (_WEBHOOK_URL, {"channel"})])
def test_doctor_fails_a_bot_with_a_webhook_and_passes_one_without(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], url: str, failed: set[str]
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, bot=lambda _settings: _WebhookBot(url)) == (1 if failed else 0)
    assert _failed(capsys.readouterr().out) == failed


def test_doctor_names_the_webhook_host_and_never_its_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, bot=lambda _settings: _WebhookBot(_WEBHOOK_URL)) == 1
    output = capsys.readouterr().out
    assert "hooks.example.net" in output
    assert "secret-path-7f3a" not in output


def test_doctor_names_a_missing_token_file_and_the_telegram_check_that_needs_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = _instance(tmp_path)
    (directory / "secrets" / "telegram.token").unlink()
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(_HTTP_OK)

    assert _run_doctor(tmp_path, bot=_http_bot_on(httpx.MockTransport(handle))) == 1
    assert _failed(capsys.readouterr().out) == {"token file", "channel"}
    assert seen == []


def test_doctor_names_an_uncertain_topic_creation_and_exits_non_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = _instance(tmp_path)
    database = Database.open(directory / JOURNAL_FILE_NAME)
    try:
        TopicStore(database).save("api", UNASSIGNED_THREAD, TOPIC_CREATING)
    finally:
        database.close()

    assert _run_doctor(tmp_path) == 1
    output = capsys.readouterr().out
    assert _failed(output) == {"topic api"}
    assert f"--product {_PRODUCT} telegram adopt api" in output
    assert f"--product {_PRODUCT} telegram forget api" in output


def test_doctor_reports_every_component_whose_real_mcp_transport_dies_on_start(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = _instance(tmp_path)
    second = tmp_path / "web"
    second.mkdir()
    with (directory / "config.toml").open("a", encoding="utf-8") as config:
        config.write(f'\n[[components]]\nname = "web"\npath = "{second}"\n')
    composed = partial(
        compose,
        link=lambda _executable, project: stdio_connector(sys.executable, project),
        bot=_accepting_bot,
    )

    assert (
        cli.main(
            ["--product", _PRODUCT, "--home", str(tmp_path), "doctor"],
            composed,
            stats_measures,
            adopt_topic,
            forget_topic,
            commands=_Clis(),
            clock=NapClock(),
            cli_settings=_CLI_SETTINGS,
        )
        == 1
    )
    assert _failed(capsys.readouterr().out) == {"link api", "link web"}


_DOCTOR_FAKE_SERVER = """#!__PYTHON__
import asyncio
import logging
import sys
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool

logging.basicConfig(level=logging.INFO, format="%(levelname)-8s %(message)s")
logging.getLogger("fake").warning("shikiru diagnostic kept")

DECLARED = [
    "status",
    "wait_for_events",
    "list_escalations",
    "get_escalation",
    "list_tasks",
    "get_task",
    "resolve_escalation",
    "submit_task",
]
server = Server("fake")

def _trace(request_type, prefix="[11/13/26 16:35:31] INFO     Processing request of type"):
    sys.stderr.write(prefix)
    sys.stderr.write("            server.py:733\\n")
    sys.stderr.write(" " * 29 + request_type + " " * 35 + "\\n")
    sys.stderr.flush()

BLANK_PREFIX = "                    INFO     Processing request of type"

@server.list_tools()
async def list_tools():
    _trace("ListToolsRequest")
    __LIST_BODY__

@server.call_tool()
async def call_tool(name, arguments):
    _trace("CallToolRequest", BLANK_PREFIX)
    if name == "status":
        return {"engine_up": True, "quotas": {}}
    return {"result": []}

async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())

asyncio.run(main())
"""


def _write_doctor_fake_server(path: Path, *, offering: bool) -> str:
    body = (
        'return [Tool(name=n, inputSchema={"type": "object"}) for n in DECLARED]'
        if offering
        else "return []"
    )
    text = _DOCTOR_FAKE_SERVER.replace("__PYTHON__", sys.executable).replace("__LIST_BODY__", body)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o700)
    return str(path)


def _run_doctor_with_fake(home: Path, fake: str, *, json_output: bool = False) -> int:
    composed = partial(
        compose,
        link=lambda _executable, project: stdio_connector(fake, project),
        bot=_accepting_bot,
    )
    options = ["--product", _PRODUCT, "--home", str(home)]
    if json_output:
        options.append("--json")
    options.append("doctor")
    return cli.main(
        options,
        composed,
        stats_measures,
        adopt_topic,
        forget_topic,
        commands=_Clis(),
        clock=NapClock(),
        cli_settings=_CLI_SETTINGS,
    )


def test_doctor_hides_request_traces_and_passes_with_real_transport(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)
    (tmp_path / "api" / ".shikiru").mkdir()
    fake = _write_doctor_fake_server(tmp_path / "fake-mcp", offering=True)

    assert _run_doctor_with_fake(tmp_path, fake) == 0
    captured = capsys.readouterr()
    assert _failed(captured.out) == set()
    checks, summary = _doctor_lines(captured.out)
    assert all(line.startswith(_PASSED_MARK) for line in checks)
    assert summary.startswith("✔ Doctor passed")
    assert captured.err == ""
    assert "Processing request of type" not in captured.out + captured.err
    assert "server.py:733" not in captured.out + captured.err
    assert "shikiru diagnostic kept" not in captured.out + captured.err
    assert not any(
        line.strip() in {"ListToolsRequest", "CallToolRequest"}
        for line in (captured.out + captured.err).splitlines()
    )

    assert _run_doctor_with_fake(tmp_path, fake, json_output=True) == 0
    captured = capsys.readouterr()
    document = json.loads(captured.out)
    assert document["passed"] is True
    assert captured.err == ""
    assert "Processing request of type" not in captured.out + captured.err
    assert "server.py:733" not in captured.out + captured.err
    assert "shikiru diagnostic kept" not in captured.out + captured.err


def test_doctor_real_transport_failure_has_readable_cause_and_no_traces(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)
    (tmp_path / "api" / ".shikiru").mkdir()
    fake = _write_doctor_fake_server(tmp_path / "fake-mcp", offering=False)

    assert _run_doctor_with_fake(tmp_path, fake) == 1
    captured = capsys.readouterr()
    assert _failed(captured.out) == {"link api"}
    assert "Shikiru does not offer" in captured.out
    assert captured.err == ""
    assert "Processing request of type" not in captured.out + captured.err
    assert "server.py:733" not in captured.out + captured.err
    assert "shikiru diagnostic kept" not in captured.out + captured.err

    assert _run_doctor_with_fake(tmp_path, fake, json_output=True) == 1
    captured = capsys.readouterr()
    document = json.loads(captured.out)
    (failed,) = [check for check in document["checks"] if not check["passed"]]
    assert failed["name"] == "link api"
    assert "Shikiru does not offer" in failed["detail"]
    assert captured.err == ""
    assert "Processing request of type" not in captured.out + captured.err
    assert "shikiru diagnostic kept" not in captured.out + captured.err


# keep: the shape Shikiru writes at startup exit: unrelated logs, then a ✕ title and details
_STARTUP_CAUSE: Final = "Project configuration is missing"
_STARTUP_NOISE: Final = (
    "WARNING  retrying the cache\n"
    "Traceback (most recent call last):\n"
    '  File "cache.py", line 3, in load\n'
    "ValueError: stale entry\n"
)
_STARTUP_DETAILS: Final = "Details\n  Missing: /elsewhere/.shikiru/config.toml"


def test_doctor_names_only_the_title_of_a_server_that_exits_at_startup(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)
    (tmp_path / "api" / ".shikiru").mkdir()
    fake = tmp_path / "fake-mcp"
    error = f"{_STARTUP_NOISE}✕ {_STARTUP_CAUSE}\n\n{_STARTUP_DETAILS}\n"
    script = f"import sys\nsys.stderr.write({error!r})\nsys.exit(3)\n"
    fake.write_text(f"#!{sys.executable}\n{script}", encoding="utf-8")
    fake.chmod(0o700)

    assert _run_doctor_with_fake(tmp_path, str(fake)) == 1
    captured = capsys.readouterr()
    assert _failed(captured.out) == {"link api"}
    assert f"Connection closed; {_STARTUP_CAUSE}" in captured.out
    assert "retrying the cache" not in captured.out
    assert "ValueError" not in captured.out
    assert "Missing:" not in captured.out
    assert captured.err == ""

    assert _run_doctor_with_fake(tmp_path, str(fake), json_output=True) == 1
    captured = capsys.readouterr()
    document = json.loads(captured.out)
    (failed,) = [check for check in document["checks"] if not check["passed"]]
    assert failed["name"] == "link api"
    assert failed["detail"].endswith(f"; {_STARTUP_CAUSE}")
    assert "retrying the cache" not in failed["detail"]
    assert "ValueError" not in failed["detail"]
    assert "Missing:" not in failed["detail"]
    assert captured.err == ""


def test_doctor_shows_a_held_instance_lock_as_running_and_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with instance_lock(_instance(tmp_path)):
        assert _run_doctor(tmp_path) == 0

    output = capsys.readouterr().out
    assert _failed(output) == set()
    assert f"{_PASSED_MARK}Instance lock{_SEPARATOR}running" in output


def test_doctor_puts_a_config_with_several_problems_on_one_check_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _bare_product(tmp_path)

    assert _run_doctor(tmp_path) == 1

    output = capsys.readouterr().out
    checks, summary = _doctor_lines(output)
    assert _failed(output) == {"config"}
    assert len(checks) == 1
    assert "components" in checks[0]
    assert "channels" in checks[0]
    assert summary == "✘ Doctor failed · 1 of 1 checks"


def test_doctor_json_keeps_every_problem_of_a_config_in_its_detail(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _bare_product(tmp_path)

    assert _run_doctor(tmp_path, json_output=True) == 1

    (check,) = json.loads(capsys.readouterr().out)["checks"]
    assert check["name"] == "config"
    assert "components" in check["detail"]
    assert "channels" in check["detail"]


def test_run_is_refused_while_another_holder_has_the_instance_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with instance_lock(_instance(tmp_path)):
        assert main(["--product", _PRODUCT, "--home", str(tmp_path), "run"]) == 1

    error_lines = capsys.readouterr().err.splitlines()
    assert len(error_lines) == 1
    assert error_lines[0].startswith(_FAILED_MARK)


def test_run_refuses_a_config_with_several_problems_on_one_error_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _bare_product(tmp_path)

    assert main(["--product", _PRODUCT, "--home", str(tmp_path), "run"]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    error_lines = captured.err.splitlines()
    assert len(error_lines) == 1
    assert error_lines[0].startswith(_FAILED_MARK)
    assert "components" in error_lines[0]
    assert "channels" in error_lines[0]


def test_run_refuses_an_unknown_adapter_on_one_settings_error_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _with_unknown_adapter(_instance(tmp_path))

    assert main(["--product", _PRODUCT, "--home", str(tmp_path), "run"]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    error_lines = captured.err.splitlines()
    assert len(error_lines) == 1
    assert error_lines[0].startswith(_FAILED_MARK)
    assert "gemini" in error_lines[0]


def test_run_is_refused_when_the_lock_file_cannot_be_opened(tmp_path: Path) -> None:
    _instance(tmp_path)
    _lock_becomes_directory(tmp_path)

    assert main(["--product", _PRODUCT, "--home", str(tmp_path), "run"]) == 1


_FAILURE: Final = "the answer is 42"


def _failing(_settings: Settings, _directory: Path) -> Composition:
    raise ChannelStartupError(_FAILURE)


def _run_with_failing_start(home: Path) -> int:
    return cli.main(
        ["--product", _PRODUCT, "--home", str(home), "run"],
        _failing,
        stats_measures,
        adopt_topic,
        forget_topic,
        commands=_Clis(),
        clock=NapClock(),
        cli_settings=_CLI_SETTINGS,
    )


def test_run_starts_with_an_empty_service_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = _instance(tmp_path)
    (directory / "run.log").write_text("previous run\n", encoding="utf-8")

    assert _run_with_failing_start(tmp_path) == 1

    assert (directory / "run.log").read_text(encoding="utf-8") == ""
    assert "the answer is 42" in capsys.readouterr().err


def test_run_keeps_a_secret_out_of_the_service_log_and_the_failure_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = _instance(tmp_path)
    token = directory / "secrets" / "telegram.token"
    token.write_text("123456789:AAEfake-token-value-0000000000000", encoding="utf-8")
    token.chmod(0o600)

    assert _run_with_failing_start(tmp_path) == 1

    captured = capsys.readouterr()
    assert "AAEfake-token-value-0000000000000" not in captured.err
    assert "AAEfake-token-value-0000000000000" not in (directory / "run.log").read_text(
        encoding="utf-8"
    )


def _started(home: Path, bot: BotFactory) -> int:
    """Run `run` with a job that ends at once, so the exit code shows the start-up checks only."""

    def composed(settings: Settings, directory: Path) -> Composition:
        composition = compose(
            settings,
            directory,
            link=lambda _executable, _project: _answering_link,
            bot=bot,
        )
        return replace(composition, jobs=[_finished])

    return cli.main(
        ["--product", _PRODUCT, "--home", str(home), "run"],
        composed,
        stats_measures,
        adopt_topic,
        forget_topic,
        commands=_Clis(),
        clock=NapClock(),
        cli_settings=_CLI_SETTINGS,
    )


async def _finished() -> None: ...


def _unreachable(_request: httpx.Request) -> httpx.Response:
    message = "no route to api.telegram.org"
    raise httpx.ConnectError(message)


def _fixed_bot(make: Callable[[], FakeBotApi]) -> BotFactory:
    return lambda _settings: make()


# keep: the unreachable row has no group, since a start with one creates topics through Telegram
@pytest.mark.parametrize(
    ("group", "allow_other_members", "bot", "started"),
    [
        pytest.param(
            True,
            False,
            _fixed_bot(lambda: _GroupBot(extra_member=True)),
            False,
            id="other-members",
        ),
        pytest.param(
            True,
            True,
            _fixed_bot(lambda: _GroupBot(extra_member=True)),
            True,
            id="other-members-allowed",
        ),
        pytest.param(
            False,
            False,
            _fixed_bot(lambda: _WebhookBot(_WEBHOOK_URL)),
            False,
            id="webhook-set",
        ),
        pytest.param(
            True,
            False,
            _fixed_bot(lambda: _GroupBot(manage_topics=False)),
            False,
            id="no-topic-right",
        ),
        pytest.param(
            False,
            False,
            _http_bot_on(httpx.MockTransport(_unreachable)),
            True,
            id="telegram-unreachable",
        ),
    ],
)
def test_run_refuses_a_definite_telegram_refusal_and_starts_otherwise(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    group: bool,
    allow_other_members: bool,
    bot: BotFactory,
    started: bool,
) -> None:
    if group:
        _group_instance(tmp_path, allow_other_members=allow_other_members)
    else:
        _instance(tmp_path)

    assert _started(tmp_path, bot) == (0 if started else 1)
    captured = capsys.readouterr()
    if started:
        assert captured.err == ""
    else:
        assert captured.err.startswith(_FAILED_MARK)


def _exit_when_serving(argv: list[str], serving: Event) -> None:
    """Run the CLI; `serving` is set once its jobs start, after the stop handler is installed."""

    def composed(settings: Settings, directory: Path) -> Composition:
        composition = compose(
            settings,
            directory,
            link=lambda _executable, _project: _answering_link,
            bot=_accepting_bot,
        )
        return replace(composition, jobs=[_announced(job, serving) for job in composition.jobs])

    sys.exit(
        cli.main(
            argv,
            composed,
            stats_measures,
            adopt_topic,
            forget_topic,
            commands=_Clis(),
            clock=NapClock(),
            cli_settings=_CLI_SETTINGS,
        )
    )


def _announced(job: cli.Job, serving: Event) -> cli.Job:
    async def run() -> None:
        serving.set()
        await job()

    return run


def test_run_stops_with_exit_code_zero_on_sigterm_and_releases_the_lock(tmp_path: Path) -> None:
    """The stop is sent once, after the child serves, so it reaches the stop handler.

    The event loop restores the default action for SIGTERM when it closes. A second signal sent
    while the child is still shutting down would end it by signal, not with exit code zero.
    """
    directory = _instance(tmp_path)
    context = multiprocessing.get_context("spawn")
    serving = context.Event()
    process = context.Process(
        target=_exit_when_serving,
        args=(["--product", _PRODUCT, "--home", str(tmp_path), "run"], serving),
    )
    process.start()
    try:
        assert serving.wait(_SERVING_TIMEOUT_S)
        process.terminate()
        process.join(_EXIT_TIMEOUT_S)
    finally:
        if process.is_alive():
            process.kill()
        process.join()

    assert process.exitcode == 0
    with instance_lock(directory):
        pass


class _DownSession(_StatusSession):
    async def call_tool(self, name: str, arguments: dict[str, Any], *_ignored: object) -> object:
        if name == "wait_for_events" and arguments["since_id"] == 0:
            return CallToolResult(
                content=[],
                structuredContent={
                    "result": [
                        {
                            "id": 1,
                            "kind": "engine_started",
                            "ts": datetime(2026, 1, 1, tzinfo=UTC).isoformat(),
                            "task_id": None,
                            "message": "started",
                            "data": {},
                        }
                    ]
                },
                isError=False,
            )
        if name != "status":
            return await super().call_tool(name, arguments)
        return CallToolResult(
            content=[], structuredContent={"engine_up": False, "quotas": {}}, isError=False
        )


@asynccontextmanager
async def _engine_down_link() -> AsyncGenerator[ToolSession]:
    yield _DownSession()  # pyright: ignore[reportReturnType]


def _stop_when_signaled(journal_file: Path) -> None:
    pause = threading.Event()
    for _ in range(_ATTEMPTS):
        pause.wait(_ATTEMPT_WAIT_S)
        database = Database.open(journal_file)
        try:
            found = database.connection.execute("SELECT 1 FROM signals").fetchone()
        finally:
            database.close()
        if found:
            break
    os.kill(os.getpid(), signal.SIGTERM)


def test_run_checks_liveness_and_signals_an_engine_that_is_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # keep: no command can run here, so the restart that the engine's signal starts fails instead
    monkeypatch.setenv("PATH", str(tmp_path))
    directory = _instance(tmp_path)
    journal_file = directory / JOURNAL_FILE_NAME
    stopper = threading.Thread(target=_stop_when_signaled, args=(journal_file,))
    stopper.start()
    composed = partial(
        compose,
        link=lambda _executable, _project: _engine_down_link,
        bot=_accepting_bot,
        clock=NapClock(),
    )

    assert (
        cli.main(
            ["--product", _PRODUCT, "--home", str(tmp_path), "run"],
            composed,
            stats_measures,
            adopt_topic,
            forget_topic,
            commands=_Clis(),
            clock=NapClock(),
            cli_settings=_CLI_SETTINGS,
        )
        == 0
    )

    stopper.join()
    database = Database.open(journal_file)
    ids = [row["id"] for row in database.connection.execute("SELECT id FROM signals")]
    database.close()
    assert ids == ["api:engine_down:1"]


@pytest.fixture
def user_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _UserEnvironment:
    home = tmp_path / "user"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    executable = bin_dir / "shikiri-yaku"
    executable.write_text("", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", str(bin_dir))
    return _UserEnvironment(home, executable)


def test_service_install_writes_the_unit_of_the_run_command_under_home(
    tmp_path: Path, user_environment: _UserEnvironment
) -> None:
    instances = tmp_path / "instances"
    _instance(instances)

    assert (
        cli.main(
            ["--product", _PRODUCT, "--home", str(instances), "service", "install"],
            compose,
            stats_measures,
            adopt_topic,
            forget_topic,
            commands=_Clis(),
            clock=NapClock(),
            cli_settings=_CLI_SETTINGS,
        )
        == 0
    )

    program = [
        str(user_environment.executable),
        "--product",
        _PRODUCT,
        "--home",
        str(instances),
        "run",
    ]
    expected = service_file(
        sys.platform,
        user_environment.home,
        _PRODUCT,
        program,
        str(user_environment.executable.parent),
    )
    assert expected.path.is_relative_to(user_environment.home)
    assert expected.path.read_bytes() == expected.content


def test_service_install_writes_an_absolute_executable_for_a_relative_path_entry(
    tmp_path: Path, user_environment: _UserEnvironment, monkeypatch: pytest.MonkeyPatch
) -> None:
    instances = tmp_path / "instances"
    _instance(instances)
    relative_bin = tmp_path / "local-bin"
    relative_bin.mkdir()
    executable = relative_bin / "shikiri-yaku"
    executable.write_text("", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "local-bin")

    assert (
        cli.main(
            ["--product", _PRODUCT, "--home", str(instances), "service", "install"],
            compose,
            stats_measures,
            adopt_topic,
            forget_topic,
            commands=_Clis(),
            clock=NapClock(),
            cli_settings=_CLI_SETTINGS,
        )
        == 0
    )

    program = [str(executable), "--product", _PRODUCT, "--home", str(instances), "run"]
    expected = service_file(sys.platform, user_environment.home, _PRODUCT, program, "local-bin")
    assert expected.path.read_bytes() == expected.content


def test_service_install_refuses_an_instance_that_cannot_run(
    tmp_path: Path, user_environment: _UserEnvironment
) -> None:
    assert main(["--product", _PRODUCT, "--home", str(tmp_path), "service", "install"]) == 1
    assert list(user_environment.home.iterdir()) == []


def test_service_install_refuses_when_the_login_path_has_no_shikiri_yaku(
    tmp_path: Path,
    user_environment: _UserEnvironment,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instances = tmp_path / "instances"
    _instance(instances)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))

    assert main(["--product", _PRODUCT, "--home", str(instances), "service", "install"]) == 1
    assert list(user_environment.home.iterdir()) == []


@pytest.mark.parametrize("name", ["../escape", "a/b", "-shop", "sh op", ""])
def test_a_product_name_that_is_not_a_plain_name_is_refused_before_anything_is_written(
    tmp_path: Path, user_environment: _UserEnvironment, name: str
) -> None:
    assert main(["--product", name, "--home", str(tmp_path), "service", "install"]) == _USAGE_ERROR

    assert list(user_environment.home.iterdir()) == []


@pytest.mark.parametrize(
    ("given", "found", "chosen"),
    [
        ("web", [], "web"),
        ("web", ["shop", "api"], "web"),
        (None, ["shop"], "shop"),
    ],
)
def test_the_product_is_the_one_given_or_the_only_one_under_home(
    tmp_path: Path, given: str | None, found: list[str], chosen: str
) -> None:
    assert cli.choose_product(given, found, tmp_path) == chosen


def test_no_product_under_home_is_a_usage_error(tmp_path: Path) -> None:
    assert _run_doctor(tmp_path, product=None) == _USAGE_ERROR


def test_several_products_under_home_are_a_usage_error_that_lists_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _instance(tmp_path)
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "config.toml").write_text("", encoding="utf-8")

    assert _run_doctor(tmp_path, product=None) == _USAGE_ERROR
    error = capsys.readouterr().err
    assert _PRODUCT in error
    assert "web" in error


def test_the_only_product_under_home_is_used_without_the_product_option(tmp_path: Path) -> None:
    _instance(tmp_path)

    assert _run_doctor(tmp_path, product=None) == 0


@pytest.mark.parametrize(
    "argv",
    [
        ["run", _PRODUCT],
        ["doctor", _PRODUCT],
        ["service", "install", _PRODUCT],
        ["service", "start", _PRODUCT],
        ["service", "stop", _PRODUCT],
        ["service", "restart", _PRODUCT],
        ["service", "uninstall", _PRODUCT],
        ["stats", _PRODUCT],
        ["topics", "adopt", _PRODUCT, "api", "7"],
        ["topics", "forget", _PRODUCT, "api"],
    ],
)
def test_the_positional_product_and_the_topics_group_are_usage_errors(
    tmp_path: Path, argv: list[str]
) -> None:
    assert main(["--home", str(tmp_path), *argv]) == _USAGE_ERROR


def test_help_lists_the_verbs_and_the_groups(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--help"]) == 0

    listed = capsys.readouterr().out
    for word in ("run", "doctor", "service", "stats", "telegram"):
        assert word in listed

    assert main(["service", "--help"]) == 0

    service_listed = capsys.readouterr().out
    for word in ("install", "start", "stop", "restart", "uninstall"):
        assert word in service_listed


def test_help_shows_usage_then_options_then_commands_as_plain_text_when_piped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--help"]) == 0

    listed = capsys.readouterr().out
    usage, options, commands = (listed.index(text) for text in ("Usage:", "Options", "Commands"))
    assert usage < options < commands
    assert "\x1b[" not in listed


@pytest.mark.parametrize("flag", sorted(_GLOBAL_OPTIONS))
def test_each_global_option_says_its_default(flag: str) -> None:
    command = get_command(
        cli.build_app(
            compose,
            stats_measures,
            adopt_topic,
            forget_topic,
            commands=_Clis(),
            clock=NapClock(),
            cli_settings=_CLI_SETTINGS,
        )
    )
    option = next(param for param in command.params if flag in param.opts)

    help_text = _MARKUP.sub("", str(getattr(option, "help", "")))
    assert _DEFAULT_TAIL.search(help_text) is not None


@pytest.mark.parametrize(
    ("admin_bots", "extra_member", "started"),
    [
        pytest.param(0, False, True, id="own-bot-only"),
        pytest.param(1, False, True, id="one-other-bot-administrator"),
        pytest.param(2, False, True, id="two-other-bot-administrators"),
        pytest.param(0, True, False, id="unidentified-extra-member-refused"),
    ],
)
def test_run_in_a_shared_group_admits_administrator_bots_and_no_other_member(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    *,
    admin_bots: int,
    extra_member: bool,
    started: bool,
) -> None:
    _group_instance(tmp_path, shared_group=True)

    bot = _fixed_bot(lambda: _GroupBot(admin_bots=admin_bots, extra_member=extra_member))
    assert _started(tmp_path, bot) == (0 if started else 1)
    captured = capsys.readouterr()
    if started:
        assert captured.err == ""
    else:
        assert captured.err.startswith(_FAILED_MARK)


@pytest.mark.parametrize("error_code", [400, 403], ids=["bad-request", "forbidden"])
def test_run_stops_when_the_administrator_check_is_definitely_refused(
    tmp_path: Path, *, error_code: int
) -> None:
    _group_instance(tmp_path, shared_group=True)
    bot = _GroupBot(extra_member=True, administrator_error_code=error_code)

    assert _started(tmp_path, _fixed_bot(lambda: bot)) == 1
    assert "getChatMemberCount" not in bot.methods


@pytest.mark.parametrize("platform", ["darwin", "linux"])
@pytest.mark.parametrize("loaded", [False, True])
@pytest.mark.parametrize("refused", [False, True])
def test_service_install_activates_the_written_unit(
    *,
    tmp_path: Path,
    user_environment: _UserEnvironment,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    platform: str,
    loaded: bool,
    refused: bool,
) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(os, "getuid", lambda: 501)
    instances = tmp_path / "instances"
    _instance(instances)
    unit = unit_path(platform, user_environment.home, _PRODUCT)
    calls: list[list[str]] = []

    class ManagerCommands(CommandRunner):
        @override
        async def run(
            self,
            argv: Sequence[str],
            *,
            timeout_s: float,
            cwd: Path | None = None,
            env: Mapping[str, str] | None = None,
        ) -> CommandResult:
            del timeout_s, cwd, env
            assert unit.is_file()
            calls.append(list(argv))
            if argv[1] == "print":
                return CommandResult(0 if loaded else 1, "", "")
            if refused:
                return CommandResult(1, "", "manager refused")
            return CommandResult(0, "", "")

    result = cli.main(
        ["--product", _PRODUCT, "--home", str(instances), "service", "install"],
        compose,
        stats_measures,
        adopt_topic,
        forget_topic,
        commands=ManagerCommands(),
        clock=NapClock(),
        cli_settings=_CLI_SETTINGS,
    )
    name = f"shikiri-yaku-{_PRODUCT}"
    if platform == "darwin":
        target = f"gui/501/{name}"
        expected = [["launchctl", "print", target]]
        if loaded:
            expected.append(["launchctl", "bootout", target])
        expected.append(["launchctl", "bootstrap", "gui/501", str(unit)])
        if refused:
            expected = expected[:2]
    else:
        expected = [
            ["systemctl", "--user", "daemon-reload"],
            ["systemctl", "--user", "enable", f"{name}.service"],
            ["systemctl", "--user", "restart", f"{name}.service"],
        ]
        if refused:
            expected = expected[:1]
    assert calls == expected
    assert result == int(refused)
    output = capsys.readouterr()
    assert (
        "manager refused" in output.out + output.err if refused else "service started" in output.out
    )
    assert unit.is_file()
