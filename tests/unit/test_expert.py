"""Expert CLI boundaries and ladder handoffs, without real agents."""

from __future__ import annotations

import asyncio
import json
import tomllib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from shikiri_yaku.adapters.agents.claude import ClaudeExpert
from shikiri_yaku.adapters.agents.codex import CodexExpert
from shikiri_yaku.app.expert_ladder import LadderExpert
from shikiri_yaku.domain.expert import (
    AdminAnswer,
    ExpertAnswer,
    ExpertRequest,
    ExpertResult,
    ExpertSession,
    ExpertTurn,
    stored_answer,
)
from shikiri_yaku.ports import CommandResult, ExpertError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

ANSWER: dict[str, object] = {
    "reply": "Ready",
    "title": "Idea",
    "tasks": [],
    "findings": "Useful facts",
}


class Runner:
    def __init__(self, provider: str, answer: dict[str, object] | None = None) -> None:
        self.provider = provider
        self.answer = ANSWER if answer is None else answer
        self.argv: list[str] = []
        self.stdin = ""
        self.schema: dict[str, object] = {}

    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
    ) -> CommandResult:
        del timeout_s, cwd, env
        self.argv = list(argv)
        self.stdin = stdin or ""
        self.schema = self._schema_of(list(argv))
        if self.provider == "claude":
            return CommandResult(
                0,
                json.dumps(
                    {"is_error": False, "session_id": "session", "structured_output": self.answer}
                ),
                "",
            )
        self._write_answer(argv)
        return CommandResult(0, json.dumps({"type": "thread.started", "thread_id": "session"}), "")

    def _write_answer(self, argv: Sequence[str]) -> None:
        Path(argv[argv.index("--output-last-message") + 1]).write_text(json.dumps(self.answer))

    @staticmethod
    def _schema_of(argv: list[str]) -> dict[str, object]:
        if "--json-schema" in argv:
            return json.loads(argv[argv.index("--json-schema") + 1])
        if "--output-schema" in argv:
            return json.loads(
                Path(argv[argv.index("--output-schema") + 1]).read_text(encoding="utf-8")
            )
        return {}


EXPERTS = {"claude": ClaudeExpert, "codex": CodexExpert}


@pytest.mark.parametrize(
    ("provider", "resume"), [("claude", False), ("claude", True), ("codex", False), ("codex", True)]
)
def test_fixed_cli_arguments(provider: str, resume: bool, tmp_path: Path) -> None:  # noqa: FBT001
    runner = Runner(provider)
    rung = EXPERTS[provider]("model", runner, effort="high", timeout_s=20)
    request = ExpertRequest(tmp_path, {"api": tmp_path / "api"}, "hello")
    result = asyncio.run(rung.turn(request, session_id="old" if resume else None, handoff=None))
    argv = runner.argv
    if provider == "claude":
        schema = argv[argv.index("--json-schema") + 1]
        expected = [
            "claude",
            "-p",
            "--model",
            "model",
            "--output-format",
            "json",
            "--json-schema",
            schema,
            "--restricted",
            "--tools",
            "Read,Grep,Glob",
            "--permission-mode",
            "dontAsk",
            "--setting-sources",
            "",
            "--strict-mcp-config",
            "--mcp-config",
            argv[argv.index("--mcp-config") + 1],
            "--allowedTools",
            "mcp__expert_web__web_fetch",
            "--effort",
            "high",
        ]
        if resume:
            expected += ["--resume", "old"]
        expected += ["--add-dir", str(tmp_path / "api")]
    else:
        schema = argv[argv.index("--output-schema") + 1]
        answer_file = argv[argv.index("--output-last-message") + 1]
        expected = [
            "codex",
            "exec",
            "--json",
            "--ignore-user-config",
            "--disable",
            "apps",
            "-c",
            'web_search="disabled"',
            "-c",
            'sandbox_mode="read-only"',
            "-c",
            next(a for a in argv if a.startswith("mcp_servers.expert_web=")),
            "--skip-git-repo-check",
            "-m",
            "model",
            "--output-schema",
            schema,
            "--output-last-message",
            answer_file,
            "-c",
            'model_reasoning_effort="high"',
        ]
        if resume:
            expected += ["resume", "old"]
    assert argv == expected
    if provider == "claude":
        config = json.loads(argv[argv.index("--mcp-config") + 1])
        assert list(config["mcpServers"]) == ["expert_web"]
        server = config["mcpServers"]["expert_web"]
    else:
        config = tomllib.loads(next(a for a in argv if a.startswith("mcp_servers.expert_web=")))
        assert list(config["mcp_servers"]) == ["expert_web"]
        server = config["mcp_servers"]["expert_web"]
        assert server["default_tools_approval_mode"] == "approve"
    assert server["command"] == "shikiri-yaku"
    assert server["args"][0] == "_expert-web"
    assert "hello" in runner.stdin
    assert result.session.session_id == "session"


ADMIN_ANSWER: dict[str, object] = {**ANSWER, "command": "ls -l", "reason": "List the files"}


def _arguments_without_schema(argv: list[str]) -> list[str]:
    """The argument list with the schema and the paths of this call removed."""
    return [
        "<schema>" if "schema" in argv[max(index - 1, 0)] or arg.startswith("{") else arg
        for index, arg in enumerate(argv)
        if not arg.endswith(("schema.json", "answer.json"))
    ]


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_admin_turn_keeps_the_read_only_arguments_and_returns_a_command(
    provider: str, tmp_path: Path
) -> None:
    ordinary = Runner(provider)
    admin = Runner(provider, ADMIN_ANSWER)
    scope = {"api": tmp_path / "api"}
    asyncio.run(
        EXPERTS[provider]("m", ordinary, effort=None, timeout_s=20).turn(
            ExpertRequest(tmp_path, scope, "hi"), session_id=None, handoff=None
        )
    )
    result = asyncio.run(
        EXPERTS[provider]("m", admin, effort=None, timeout_s=20).turn(
            ExpertRequest(tmp_path, scope, "hi", admin=True), session_id=None, handoff=None
        )
    )
    assert _arguments_without_schema(admin.argv) == _arguments_without_schema(ordinary.argv)
    assert isinstance(result.answer, AdminAnswer)
    assert (result.answer.command, result.answer.reason) == ("ls -l", "List the files")


@pytest.mark.parametrize("provider", ["claude", "codex"])
@pytest.mark.parametrize(
    ("admin", "answer"),
    [
        (True, ANSWER),
        (True, {**ADMIN_ANSWER, "command": 3}),
        (False, ADMIN_ANSWER),
    ],
)
def test_command_is_valid_only_in_admin_mode_and_by_schema(
    provider: str,
    admin: bool,  # noqa: FBT001 -- table column
    answer: dict[str, object],
    tmp_path: Path,
) -> None:
    rung = EXPERTS[provider]("m", Runner(provider, answer), effort=None, timeout_s=20)
    with pytest.raises(ExpertError):
        asyncio.run(
            rung.turn(
                ExpertRequest(tmp_path, {"api": tmp_path}, "hi", admin=admin),
                session_id=None,
                handoff=None,
            )
        )


@pytest.mark.parametrize("session", [None, "old"])
@pytest.mark.parametrize(
    ("rung_effort", "conversation_effort", "expected"),
    [
        (None, None, None),
        ("low", None, "low"),
        ("low", "high", "high"),
        (None, 'high"\nweb_search="enabled', 'high"\nweb_search="enabled'),
    ],
)
def test_codex_effort_override(
    session: str | None,
    rung_effort: str | None,
    conversation_effort: str | None,
    expected: str | None,
    tmp_path: Path,
) -> None:
    runner = Runner("codex")
    rung = CodexExpert("model", runner, effort=rung_effort, timeout_s=20)
    request = ExpertRequest(tmp_path, {"api": tmp_path}, "hello", effort=conversation_effort)
    asyncio.run(rung.turn(request, session_id=session, handoff=None))
    overrides = [arg for arg in runner.argv if arg.startswith("model_reasoning_effort=")]
    if expected is None:
        assert overrides == []
    else:
        assert len(overrides) == 1
        assert tomllib.loads(overrides[0]) == {"model_reasoning_effort": expected}


@pytest.mark.parametrize("provider", ["claude", "codex"])
@pytest.mark.parametrize(
    "answer",
    [
        {"reply": "bad"},
        {**ANSWER, "tasks": [{"component": "outside", "title": "x", "text": "x"}]},
        {
            **ANSWER,
            "tasks": [{"component": "outside", "title": "x", "text": "x", "planning": True}],
        },
        {
            **ANSWER,
            "tasks": [{"component": "api", "title": "x", "text": "x", "planning": "yes"}],
        },
        {**ANSWER, "tasks": [{"component": "api", "title": "x", "text": "x", "files": ["a.png"]}]},
        {
            **ANSWER,
            "tasks": [{"component": "api", "title": "x", "text": "x", "files": ["/etc/passwd"]}],
        },
    ],
)
def test_invalid_answer_never_escapes(
    provider: str, answer: dict[str, object], tmp_path: Path
) -> None:
    rung = EXPERTS[provider]("model", Runner(provider, answer), effort=None, timeout_s=20)
    with pytest.raises(ExpertError):
        asyncio.run(
            rung.turn(
                ExpertRequest(tmp_path, {"api": tmp_path}, "hello"), session_id=None, handoff=None
            )
        )


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_the_prompt_tells_the_expert_when_to_plan(provider: str, tmp_path: Path) -> None:
    runner = Runner(provider)
    rung = EXPERTS[provider]("model", runner, effort=None, timeout_s=20)
    asyncio.run(
        rung.turn(
            ExpertRequest(tmp_path, {"api": tmp_path / "api"}, "hello"),
            session_id=None,
            handoff=None,
        )
    )
    assert "`planning` to true" in runner.stdin
    assert "complex" in runner.stdin
    assert "many steps" in runner.stdin


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_the_agent_gets_the_conversation_files_and_must_name_them(
    provider: str, tmp_path: Path
) -> None:
    answer = {
        **ANSWER,
        "tasks": [{"component": "api", "title": "x", "text": "x", "files": ["7-photo.jpg"]}],
    }
    runner = Runner(provider, answer)
    rung = EXPERTS[provider]("model", runner, effort=None, timeout_s=20)
    request = ExpertRequest(tmp_path, {"api": tmp_path}, "hello", files=("7-photo.jpg",))

    result = asyncio.run(rung.turn(request, session_id=None, handoff=None))

    assert "7-photo.jpg" in runner.stdin
    assert "`files`" in runner.stdin
    definitions = cast("dict[str, dict[str, list[str]]]", runner.schema["$defs"])
    assert "files" in definitions["ExpertTask"]["required"]
    assert result.answer.tasks[0].files == ["7-photo.jpg"]
    assert "clear, small change" in runner.stdin


def _assert_required_covers_properties(node: object) -> None:
    if isinstance(node, dict):
        fields = cast("dict[str, object]", node)
        properties = fields.get("properties")
        if isinstance(properties, dict):
            required = cast("list[str]", fields.get("required", []))
            assert sorted(required) == sorted(cast("dict[str, object]", properties))
        for child in fields.values():
            _assert_required_covers_properties(child)
    elif isinstance(node, list):
        for child in cast("list[object]", node):
            _assert_required_covers_properties(child)


@pytest.mark.parametrize("provider", ["claude", "codex"])
@pytest.mark.parametrize("admin", [False, True])
def test_schema_requires_every_declared_property(
    provider: str,
    admin: bool,  # noqa: FBT001 -- table column
    tmp_path: Path,
) -> None:
    # keep: strict providers reject a schema whose required omits a field with a default.
    answer = ADMIN_ANSWER if admin else ANSWER
    runner = Runner(provider, answer)
    rung = EXPERTS[provider]("model", runner, effort=None, timeout_s=20)
    asyncio.run(
        rung.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "hello", admin=admin),
            session_id=None,
            handoff=None,
        )
    )
    _assert_required_covers_properties(runner.schema)


class Clock:
    def now(self) -> datetime:
        return datetime(2026, 1, 1, tzinfo=UTC)

    async def sleep(self, seconds: float) -> None:
        del seconds


class Rung:
    def __init__(self, provider: str, *, down: bool = False) -> None:
        self.provider = provider
        self.name = provider
        self.down = down
        self.calls: list[tuple[str | None, str | None]] = []
        self.ended: list[str] = []

    async def turn(
        self, request: ExpertRequest, *, session_id: str | None, handoff: str | None
    ) -> ExpertResult:
        del request
        self.calls.append((session_id, handoff))
        if self.down:
            msg = "down"
            raise ExpertError(msg)
        answer = ExpertAnswer.model_validate(ANSWER)
        return ExpertResult(
            answer, ExpertSession(0, self.provider, "session", answer.findings), None
        )

    async def probe(self) -> None:
        pass

    async def end_session(self, session_id: str) -> None:
        self.ended.append(session_id)


def test_ladder_resumes_hands_off_and_skips_cooldown(tmp_path: Path) -> None:
    first, second, third = Rung("claude"), Rung("claude"), Rung("codex")
    ladder = LadderExpert(
        [first, second, third],
        Clock(),
        cooldown=timedelta(minutes=5),
        max_parallel=2,
        handoff_turns=2,
        timeout_s=20,
    )
    turns = (
        ExpertTurn("old", "old answer"),
        ExpertTurn("one", "answer one"),
        ExpertTurn("two", "answer two"),
    )

    async def run() -> ExpertResult:
        initial = await ladder.turn(ExpertRequest(tmp_path, {"api": tmp_path}, "first"))
        again = await ladder.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "next", session=initial.session)
        )
        first.down = True
        same = await ladder.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "next", session=again.session)
        )
        second.down = True
        switched = await ladder.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "next", session=same.session, turns=turns)
        )
        await ladder.turn(ExpertRequest(tmp_path, {"api": tmp_path}, "new"))
        return switched

    switched = asyncio.run(run())
    assert first.calls[1] == ("session", None)
    assert second.calls[0] == ("session", None)
    assert third.calls[0][0] is None
    handoff = third.calls[0][1]
    assert handoff is not None
    assert "Useful facts" in handoff
    assert "one" in handoff
    assert "two" in handoff
    assert "old" not in handoff
    assert len(first.calls) == 3
    assert len(second.calls) == 2
    assert switched.session.rung == 2


def test_the_ladder_ends_the_replaced_session_on_provider_fallback(tmp_path: Path) -> None:
    first, second = Rung("claude"), Rung("codex")
    ladder = LadderExpert(
        [first, second],
        Clock(),
        cooldown=timedelta(minutes=5),
        max_parallel=1,
        handoff_turns=2,
        timeout_s=20,
    )

    async def run() -> ExpertResult:
        initial = await ladder.turn(ExpertRequest(tmp_path, {"api": tmp_path}, "first"))
        again = await ladder.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "next", session=initial.session)
        )
        assert first.ended == []
        first.down = True
        return await ladder.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "next", session=again.session)
        )

    switched = asyncio.run(run())
    assert first.ended == ["session"]
    assert second.ended == []
    assert switched.session.provider == "codex"


def test_the_ladder_never_ends_the_resumed_session_on_same_provider(tmp_path: Path) -> None:
    first, second = Rung("claude"), Rung("claude")
    ladder = LadderExpert(
        [first, second],
        Clock(),
        cooldown=timedelta(minutes=5),
        max_parallel=1,
        handoff_turns=2,
        timeout_s=20,
    )

    async def run() -> None:
        initial = await ladder.turn(ExpertRequest(tmp_path, {"api": tmp_path}, "first"))
        first.down = True
        await ladder.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "next", session=initial.session)
        )

    asyncio.run(run())
    assert first.ended == []
    assert second.ended == []


def test_a_failing_session_end_never_blocks_the_fallback_turn(tmp_path: Path) -> None:
    class Failing(Rung):
        async def end_session(self, session_id: str) -> None:
            self.ended.append(session_id)
            msg = "clean failed"
            raise RuntimeError(msg)

    first, second = Failing("claude"), Rung("codex")
    ladder = LadderExpert(
        [first, second],
        Clock(),
        cooldown=timedelta(minutes=5),
        max_parallel=1,
        handoff_turns=2,
        timeout_s=20,
    )

    async def run() -> ExpertResult:
        initial = await ladder.turn(ExpertRequest(tmp_path, {"api": tmp_path}, "first"))
        first.down = True
        return await ladder.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "next", session=initial.session)
        )

    switched = asyncio.run(run())
    assert first.ended == ["session"]
    assert switched.session.provider == "codex"


def test_ladder_reports_exhaustion(tmp_path: Path) -> None:
    ladder = LadderExpert(
        [Rung("claude", down=True), Rung("codex", down=True)],
        Clock(),
        cooldown=timedelta(minutes=5),
        max_parallel=1,
        handoff_turns=2,
        timeout_s=20,
    )
    with pytest.raises(ExpertError, match=r"claude.*codex"):
        asyncio.run(ladder.turn(ExpertRequest(tmp_path, {"api": tmp_path}, "hello")))


class RecordingReporter:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def report(self, line: str) -> None:
        self.lines.append(line)


@pytest.mark.parametrize(("fail", "reported"), [(False, False), (True, True)], ids=["ok", "fails"])
def test_ladder_session_end_reporting(
    tmp_path: Path,
    fail: bool,  # noqa: FBT001 -- table columns
    reported: bool,  # noqa: FBT001 -- table columns
) -> None:
    class Failing(Rung):
        async def end_session(self, session_id: str) -> None:
            self.ended.append(session_id)
            if fail:
                msg = "clean failed"
                raise RuntimeError(msg)

    reporter = RecordingReporter()
    first, second = Failing("claude"), Rung("codex")
    ladder = LadderExpert(
        [first, second],
        Clock(),
        reporter,
        cooldown=timedelta(minutes=5),
        max_parallel=1,
        handoff_turns=2,
        timeout_s=20,
    )

    async def run() -> ExpertResult:
        initial = await ladder.turn(ExpertRequest(tmp_path, {"api": tmp_path}, "first"))
        first.down = True
        return await ladder.turn(
            ExpertRequest(tmp_path, {"api": tmp_path}, "next", session=initial.session)
        )

    switched = asyncio.run(run())
    assert first.ended == ["session"]
    assert switched.session.provider == "codex"
    assert (reporter.lines != []) is reported
    if reported:
        line = reporter.lines[0]
        assert "expert session end failed" in line
        assert "claude" in line
        assert "RuntimeError" in line
        assert "Useful facts" not in line


@pytest.mark.parametrize(
    ("stored", "image"),
    [
        pytest.param(
            {"reply": "r", "title": "t", "tasks": [], "findings": ""}, None, id="before-sketches"
        ),
        pytest.param(
            {"reply": "r", "title": "t", "tasks": [], "findings": "", "image": "a graph"},
            "a graph",
            id="with-a-sketch",
        ),
    ],
)
def test_a_stored_answer_loads_with_or_without_a_sketch(
    stored: dict[str, object], image: str | None
) -> None:
    answer = stored_answer(json.dumps(stored))

    assert answer.image == image
