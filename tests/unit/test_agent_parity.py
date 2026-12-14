"""Every registered agent adapter passes the same Reasoner and Expert contract."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TYPE_CHECKING, Final, override

import pytest

from shikiri_yaku.adapters.agents.registry import AGENTS
from shikiri_yaku.domain.classification import Verdict
from shikiri_yaku.domain.expert import AdminAnswer, ExpertRequest
from shikiri_yaku.domain.signal import Kind, Signal
from shikiri_yaku.ports import CommandResult, CommandRunner

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from shikiri_yaku.ports import ExpertResult

_MODEL: Final = "model"
_TIMEOUT_S: Final = 120
_INPUT_MAX_CHARS: Final = 4000
_EFFORT: Final = "parity-effort"
_OVERRIDE: Final = "override-effort"
_FILE: Final = "photo.jpg"
_EVENT_ID: Final = 12345
_RESUMED: Final = "resumed-session"
_SCOPE: Final = "/component"
_FACTS: Final = ["OS: macOS 15", "package managers: brew"]
_BLOCKER_ANSWER: Final[dict[str, object]] = {
    "verdict": "host_tool",
    "tool": "ffmpeg",
    "manager": "brew",
    "package": "ffmpeg",
    "why": "ffmpeg is not on the PATH",
    "suggestion": "install ffmpeg with brew",
}
_EXPERT_ANSWER: Final[dict[str, object]] = {
    "reply": "ok",
    "title": "title",
    "tasks": [{"component": "api", "title": "t", "text": "x", "planning": True, "files": [_FILE]}],
    "findings": "facts",
    "image": "a graph",
}
_ADMIN_ANSWER: Final[dict[str, object]] = {
    **_EXPERT_ANSWER,
    "command": "ls -l",
    "reason": "List the files",
}
_SIGNAL: Final = Signal(
    project="api",
    kind=Kind.ESCALATION,
    source_id="esc-1",
    reason="blocked",
    text="the build needs ffmpeg",
    escalation_id="esc-1",
)
_REASONER_NAMES: Final = sorted(AGENTS)
_EXPERT_NAMES: Final = sorted(AGENTS)


def _terminal(answer: dict[str, object]) -> str:
    return json.dumps(
        {"payload_type": "run.terminal.completed", "payload": {"text": json.dumps(answer)}}
    )


def _write_answer(argv: Sequence[str], answer: dict[str, object]) -> None:
    Path(argv[argv.index("--output-last-message") + 1]).write_text(
        json.dumps(answer), encoding="utf-8"
    )


def _read_prompt(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


class _ReasonerRunner(CommandRunner):
    """Plays each agent's Reasoner output shape: answer file, stream or envelope."""

    def __init__(self, answer: dict[str, object]) -> None:
        self.answer = answer
        self.argv: list[str] = []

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
        self.argv = list(argv)
        agent = argv[0]
        if agent == "codex":
            _write_answer(argv, self.answer)
            return CommandResult(0, "", "")
        if agent == "muse":
            return CommandResult(0, _terminal(self.answer), "")
        if agent == "agy":
            return CommandResult(
                0, json.dumps({"status": "SUCCESS", "structured_output": self.answer}), ""
            )
        if agent == "claude":
            return CommandResult(
                0, json.dumps({"is_error": False, "structured_output": self.answer}), ""
            )
        msg = f"unknown agent {argv[0]}"
        raise AssertionError(msg)


class _ExpertRunner:
    """Plays each agent's Expert output shape and records the prompt and argv."""

    def __init__(self, answer: dict[str, object]) -> None:
        self.answer = answer
        self.argv: list[str] = []
        self.prompt = ""

    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
    ) -> CommandResult:
        del timeout_s, env
        self.argv = list(argv)
        self.prompt = stdin or ""
        if "--prompt-file" in argv:
            self.prompt += await asyncio.to_thread(
                _read_prompt, argv[argv.index("--prompt-file") + 1]
            )
        if "-p" in argv:
            self.prompt += argv[argv.index("-p") + 1]
        agent = argv[0]
        if agent == "codex":
            _write_answer(argv, self.answer)
            return CommandResult(
                0, json.dumps({"type": "thread.started", "thread_id": "session"}), ""
            )
        if agent == "muse":
            session = argv[argv.index("--session-id") + 1]
            lines = [
                json.dumps(
                    {
                        "stream": {"kind": "session", "id": session},
                        "payload_type": "session",
                        "payload": {},
                    }
                ),
                _terminal(self.answer),
            ]
            return CommandResult(0, "\n".join(lines), "")
        if agent == "agy":
            assert cwd is not None
            mcp_path = cwd / ".agents" / "plugins" / "expert-web" / "mcp_config.json"
            mcp_text = await asyncio.to_thread(_read_prompt, str(mcp_path))
            self.prompt += mcp_text
            session = (
                argv[argv.index("--conversation") + 1] if "--conversation" in argv else "session"
            )
            return CommandResult(
                0,
                json.dumps(
                    {
                        "status": "SUCCESS",
                        "conversation_id": session,
                        "structured_output": self.answer,
                    }
                ),
                "",
            )
        if agent == "claude":
            return CommandResult(
                0,
                json.dumps(
                    {"is_error": False, "session_id": "session", "structured_output": self.answer}
                ),
                "",
            )
        msg = f"unknown agent {argv[0]}"
        raise AssertionError(msg)


def _request(tmp_path: Path, *, admin: bool = False, effort: str | None = None) -> ExpertRequest:
    return ExpertRequest(
        tmp_path,
        {"api": Path(_SCOPE)},
        "hello",
        files=(_FILE,),
        event_id=_EVENT_ID,
        effort=effort,
        admin=admin,
    )


@pytest.mark.parametrize("name", _REASONER_NAMES)
def test_every_reasoner_assesses_and_receives_its_effort(name: str, tmp_path: Path) -> None:
    adapter = AGENTS[name]
    runner = _ReasonerRunner(_BLOCKER_ANSWER)
    rung = adapter.reasoner(
        _MODEL,
        runner,
        effort=_EFFORT,
        timeout_s=_TIMEOUT_S,
        input_max_chars=_INPUT_MAX_CHARS,
        scratch_root=tmp_path,
    )
    assessed = asyncio.run(rung.assess_blocker(_SIGNAL, _FACTS))
    assert assessed.verdict is Verdict.HOST_TOOL
    assert _EFFORT in " ".join(runner.argv)
    plain = _ReasonerRunner(_BLOCKER_ANSWER)
    rung_plain = adapter.reasoner(
        _MODEL,
        plain,
        effort=None,
        timeout_s=_TIMEOUT_S,
        input_max_chars=_INPUT_MAX_CHARS,
        scratch_root=tmp_path,
    )
    asyncio.run(rung_plain.assess_blocker(_SIGNAL, _FACTS))
    assert _EFFORT not in " ".join(plain.argv)


@pytest.mark.parametrize("name", _EXPERT_NAMES)
def test_every_expert_turn_supports_the_full_conversation(name: str, tmp_path: Path) -> None:
    adapter = AGENTS[name]
    factory = adapter.expert
    runner = _ExpertRunner(_EXPERT_ANSWER)
    rung = factory(_MODEL, runner, effort=_EFFORT, timeout_s=_TIMEOUT_S)
    request = _request(tmp_path)
    result: ExpertResult = asyncio.run(rung.turn(request, session_id=None, handoff=None))
    argv = " ".join(runner.argv)
    combined = argv + " " + runner.prompt
    assert _EFFORT in argv
    assert "expert_web" in combined
    assert "_expert-web" in combined
    assert str(_EVENT_ID) in combined
    assert _FILE in runner.prompt
    assert "`planning`" in runner.prompt
    assert "`files`" in runner.prompt
    assert "`image`" in runner.prompt
    assert result.answer.tasks[0].component == "api"
    assert result.answer.tasks[0].planning is True
    assert result.answer.tasks[0].files == [_FILE]
    assert result.answer.image == "a graph"
    resumed = _ExpertRunner(_EXPERT_ANSWER)
    rung_resumed = factory(_MODEL, resumed, effort=_EFFORT, timeout_s=_TIMEOUT_S)
    asyncio.run(rung_resumed.turn(request, session_id=_RESUMED, handoff=None))
    assert _RESUMED in " ".join(resumed.argv)
    plain = _ExpertRunner(_EXPERT_ANSWER)
    rung_plain = factory(_MODEL, plain, effort=None, timeout_s=_TIMEOUT_S)
    asyncio.run(rung_plain.turn(request, session_id=None, handoff=None))
    assert _EFFORT not in " ".join(plain.argv)
    override = _ExpertRunner(_EXPERT_ANSWER)
    rung_override = factory(_MODEL, override, effort=_EFFORT, timeout_s=_TIMEOUT_S)
    override_request = _request(tmp_path, effort=_OVERRIDE)
    asyncio.run(rung_override.turn(override_request, session_id=None, handoff=None))
    override_argv = " ".join(override.argv)
    assert _OVERRIDE in override_argv
    assert _EFFORT not in override_argv
    admin_runner = _ExpertRunner(_ADMIN_ANSWER)
    rung_admin = factory(_MODEL, admin_runner, effort=None, timeout_s=_TIMEOUT_S)
    admin_request = _request(tmp_path, admin=True)
    admin_result: ExpertResult = asyncio.run(
        rung_admin.turn(admin_request, session_id=None, handoff=None)
    )
    assert isinstance(admin_result.answer, AdminAnswer)
    assert (admin_result.answer.command, admin_result.answer.reason) == (
        "ls -l",
        "List the files",
    )
    assert "admin conversation" in admin_runner.prompt
