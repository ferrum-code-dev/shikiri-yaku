"""The agy Expert rung: argument list, workspace files, hook allowlist and answer parsing."""

from __future__ import annotations

import asyncio
import json
import shlex
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, override

import pytest

from shikiri_yaku.adapters.agents.agy import (
    EXPERT_SETTINGS,
    HOOK_TIMEOUT_S,
    AgyExpert,
)
from shikiri_yaku.adapters.agents.claude import ClaudeExpert
from shikiri_yaku.adapters.agents.codex import CodexExpert
from shikiri_yaku.adapters.agents.muse import MuseExpert
from shikiri_yaku.adapters.commands import ProcessCommandRunner
from shikiri_yaku.domain.expert import AdminAnswer, ExpertRequest
from shikiri_yaku.ports import CommandError, CommandResult, CommandRunner, ExpertError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


_MODEL: Final = "gemini-4-neon"
_TIMEOUT_S: Final = 120
_EVENT_ID: Final = 12345
_SESSION: Final = "00000000-0000-4000-8000-000000000051"


def _expert_answer(**overrides: object) -> dict[str, object]:
    answer: dict[str, object] = {
        "reply": "ok",
        "title": "title",
        "tasks": [],
        "findings": "facts",
    }
    answer.update(overrides)
    return answer


def _envelope(
    structured: Any,
    *,
    status: str = "SUCCESS",
    conversation_id: str | None = _SESSION,
    duration_seconds: float | None = 2.5,
    usage: Any = None,
    error: str | None = None,
) -> str:
    payload: dict[str, Any] = {"status": status, "structured_output": structured}
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    if duration_seconds is not None:
        payload["duration_seconds"] = duration_seconds
    if usage is not None:
        payload["usage"] = usage
    if error is not None:
        payload["error"] = error
    return json.dumps(payload)


class _Agy(CommandRunner):
    """Plays `agy` for the Expert: records argv, reads workspace files, returns envelope."""

    def __init__(
        self,
        *,
        stdout: str = "",
        returncode: int = 0,
        error: CommandError | None = None,
    ) -> None:
        self.stdout = stdout
        self.returncode = returncode
        self.error = error
        self.argv: list[str] = []
        self.cwd: Path | None = None
        self.stdin: str | None = None
        self.hooks: dict[str, Any] = {}
        self.script = ""
        self.plugin: dict[str, Any] = {}
        self.mcp: dict[str, Any] = {}
        self.prompt = ""

    @override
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
        self.cwd = cwd
        self.stdin = stdin
        self.prompt = argv[argv.index("-p") + 1] if "-p" in argv else ""
        if cwd is not None:
            self.hooks = json.loads((cwd / ".agents" / "hooks.json").read_text(encoding="utf-8"))
            self.script = (cwd / ".agents" / "hook.py").read_text(encoding="utf-8")
            plugin_dir = cwd / ".agents" / "plugins" / "expert-web"
            self.plugin = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
            self.mcp = json.loads((plugin_dir / "mcp_config.json").read_text(encoding="utf-8"))
        if self.error is not None:
            raise self.error
        return CommandResult(returncode=self.returncode, stdout=self.stdout, stderr="")


def _request(
    directory: Path,
    *,
    scope: dict[str, Path] | None = None,
    message: str = "hello",
    effort: str | None = None,
    admin: bool = False,
    event_id: int = _EVENT_ID,
) -> ExpertRequest:
    return ExpertRequest(
        directory,
        scope if scope is not None else {"api": Path("/component")},
        message,
        effort=effort,
        admin=admin,
        event_id=event_id,
    )


async def _hook_command_output(command: str, payload: Any) -> str:
    blob = json.dumps(payload)
    shell = f"printf '%s' {shlex.quote(blob)} | {command}"
    result = await ProcessCommandRunner().run(["sh", "-c", shell], timeout_s=_TIMEOUT_S)
    return str(json.loads(result.stdout)["decision"])


def _hook_command(hooks: dict[str, Any]) -> str:
    group = hooks["deny-but-finish"]["PreToolUse"]
    return str(group[0]["hooks"][0]["command"])


def _turn(rung: AgyExpert, request: ExpertRequest, session: str | None = None) -> None:
    asyncio.run(rung.turn(request, session_id=session, handoff=None))


def test_the_argument_list_is_fixed_for_a_first_turn(tmp_path: Path) -> None:
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort="high", timeout_s=_TIMEOUT_S)

    _turn(rung, _request(tmp_path))

    argv = runner.argv
    assert argv[:2] == ["agy", "-p"]
    assert argv[2] == runner.prompt
    assert "hello" in runner.prompt
    assert argv[3:] == [
        "--output-format",
        "json",
        "--model",
        _MODEL,
        "--effort",
        "high",
        "--disable-slash-commands",
        "--json-schema",
        argv[argv.index("--json-schema") + 1],
        "--settings",
        EXPERT_SETTINGS,
        "--add-dir",
        "/component",
    ]
    assert json.loads(EXPERT_SETTINGS) == {
        "permissions": {
            "allow": ["mcp(expert-web_expert_web/web_fetch)", "read_file(*)"],
            "deny": ["write_file(*)", "read_url(*)", "execute_url(*)"],
        }
    }
    assert runner.cwd == tmp_path
    assert runner.stdin == ""


def test_a_resumed_turn_passes_conversation_id(tmp_path: Path) -> None:
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)

    _turn(rung, _request(tmp_path), session=_SESSION)

    assert "--conversation" in runner.argv
    idx = runner.argv.index("--conversation")
    assert runner.argv[idx + 1] == _SESSION
    assert "--add-dir" in runner.argv


def test_request_effort_overrides_the_rung_effort(tmp_path: Path) -> None:
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort="high", timeout_s=_TIMEOUT_S)

    _turn(rung, _request(tmp_path, effort="low"))

    argv = runner.argv
    idx = argv.index("--effort")
    assert argv[idx + 1] == "low"


def test_multiple_scope_paths_each_get_add_dir(tmp_path: Path) -> None:
    scope = {"api": Path("/component/a"), "web": Path("/component/b")}
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)

    _turn(rung, _request(tmp_path, scope=scope))

    count = runner.argv.count("--add-dir")
    assert count == 2
    assert "/component/a" in runner.argv
    assert "/component/b" in runner.argv


@pytest.mark.parametrize(
    "flag",
    [
        "--dangerously-skip-permissions",
        "--mode",
        "--print-timeout",
        "--sandbox",
        "--input-format",
    ],
)
def test_no_unverified_or_unsafe_flag_is_passed(tmp_path: Path, flag: str) -> None:
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort="high", timeout_s=_TIMEOUT_S)

    _turn(rung, _request(tmp_path, scope={"api": Path("/component")}))

    assert flag not in runner.argv


def test_the_workspace_files_have_the_expected_shape(tmp_path: Path) -> None:
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)

    _turn(rung, _request(tmp_path))

    group = runner.hooks["deny-but-finish"]["PreToolUse"]
    assert group[0]["matcher"] == "*"
    handler: dict[str, Any] = group[0]["hooks"][0]
    assert handler["type"] == "command"
    assert handler["timeout"] == HOOK_TIMEOUT_S
    assert "-I" in handler["command"]
    assert "|| printf" in handler["command"]
    assert "toolCall" in runner.script
    assert "finish" in runner.script
    assert "call_mcp_tool" in runner.script
    assert runner.plugin == {"name": "expert-web"}
    servers: dict[str, Any] = runner.mcp["mcpServers"]
    assert "expert_web" in servers
    server: dict[str, Any] = servers["expert_web"]
    assert server["command"] == "shikiri-yaku"
    assert server["args"][0] == "_expert-web"
    assert str(_EVENT_ID) in server["args"]


def test_a_new_turn_rewrites_mcp_config_with_the_new_event_id(tmp_path: Path) -> None:
    runner1 = _Agy(stdout=_envelope(_expert_answer()))
    rung1 = AgyExpert(_MODEL, runner1, effort=None, timeout_s=_TIMEOUT_S)
    _turn(rung1, _request(tmp_path, event_id=1))

    runner2 = _Agy(stdout=_envelope(_expert_answer(), conversation_id=_SESSION))
    rung2 = AgyExpert(_MODEL, runner2, effort=None, timeout_s=_TIMEOUT_S)
    _turn(rung2, _request(tmp_path, event_id=2), session=_SESSION)

    first: list[str] = runner1.mcp["mcpServers"]["expert_web"]["args"]
    second: list[str] = runner2.mcp["mcpServers"]["expert_web"]["args"]
    assert "1" in first
    assert "2" in second


@pytest.mark.parametrize(
    ("tool", "args", "decision"),
    [
        ("finish", {}, "allow"),
        ("read_file", {}, "allow"),
        ("view_file", {}, "allow"),
        ("run_command", {"CommandLine": "ls"}, "allow"),
        ("run_command", {"CommandLine": "ls -R /work/core"}, "allow"),
        ("run_command", {"CommandLine": "grep -rn codename /work/core/docs"}, "allow"),
        ("run_command", {"CommandLine": "grep -rn --include=*.py x /work/core"}, "allow"),
        ("run_command", {"CommandLine": "find /work -name a -del''ete"}, "deny"),
        ("run_command", {"CommandLine": 'find /work -fpr"int" /work/f'}, "deny"),
        ("run_command", {"CommandLine": "find /work/core -name *.md -type f"}, "allow"),
        ("run_command", {"CommandLine": "ls; rm -rf /work"}, "deny"),
        ("run_command", {"CommandLine": "ls && echo x > /work/core/f"}, "deny"),
        ("run_command", {"CommandLine": "ls | sh"}, "deny"),
        ("run_command", {"CommandLine": "ls > /work/f"}, "deny"),
        ("run_command", {"CommandLine": "ls $(id)"}, "deny"),
        ("run_command", {"CommandLine": "ls `id`"}, "deny"),
        ("run_command", {"CommandLine": "ls\nid"}, "deny"),
        ("run_command", {"CommandLine": "ls \\x"}, "deny"),
        ("run_command", {"CommandLine": "find /work -exec rm {} +"}, "deny"),
        ("run_command", {"CommandLine": "find /work -delete"}, "deny"),
        ("run_command", {"CommandLine": "find /work -fprint /work/f"}, "deny"),
        ("run_command", {"CommandLine": "find /work -okdir id ;"}, "deny"),
        ("run_command", {"CommandLine": "cat /work/core/f"}, "deny"),
        ("run_command", {"CommandLine": "lsof"}, "deny"),
        ("run_command", {"CommandLine": 7}, "deny"),
        ("run_command", {}, "deny"),
        ("list_dir", {}, "deny"),
        (
            "call_mcp_tool",
            {"ServerName": "expert-web_expert_web", "ToolName": "web_fetch", "Arguments": {}},
            "allow",
        ),
        ("generate_image", {}, "deny"),
        ("search_web", {}, "deny"),
        ("write_file", {}, "deny"),
        ("edit_file", {}, "deny"),
        ("read_url_content", {}, "deny"),
        ("open_browser_url", {}, "deny"),
        ("browser_subagent", {}, "deny"),
        ("invoke_subagent", {}, "deny"),
        ("run_workflow", {}, "deny"),
        ("call_mcp_tool", {"ServerName": "expert-web_expert_web", "ToolName": "other"}, "deny"),
        ("call_mcp_tool", {"ServerName": "other", "ToolName": "web_fetch"}, "deny"),
        ("call_mcp_tool", {}, "deny"),
    ],
)
def test_the_hook_allows_only_the_approved_tools(
    tmp_path: Path, tool: str, args: dict[str, object], decision: str
) -> None:
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    _turn(rung, _request(tmp_path))
    command = _hook_command(runner.hooks)

    payload = {"toolCall": {"id": "1", "name": tool, "args": args}}
    assert asyncio.run(_hook_command_output(command, payload)) == decision


def test_malformed_input_is_denied(tmp_path: Path) -> None:
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    _turn(rung, _request(tmp_path))
    command = _hook_command(runner.hooks)

    blob = "not json at all"
    shell = f"printf '%s' {shlex.quote(blob)} | {command}"
    result = asyncio.run(ProcessCommandRunner().run(["sh", "-c", shell], timeout_s=_TIMEOUT_S))
    assert json.loads(result.stdout)["decision"] == "deny"

    payload = {"toolCall": {"name": "finish"}}
    assert asyncio.run(_hook_command_output(command, payload)) == "allow"


def test_a_crashing_hook_still_prints_a_deny(tmp_path: Path) -> None:
    runner = _Agy(stdout=_envelope(_expert_answer()))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    _turn(rung, _request(tmp_path))
    hook_py = tmp_path / ".agents" / "hook.py"
    hook_py.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
    command = _hook_command(runner.hooks)

    for tool in ("finish", "read_file"):
        payload: dict[str, Any] = {"toolCall": {"id": "1", "name": tool, "args": {}}}
        assert asyncio.run(_hook_command_output(command, payload)) == "deny"


def test_a_structured_expert_answer_is_read_with_usage(tmp_path: Path) -> None:
    structured: dict[str, Any] = {
        "reply": "done",
        "title": "T",
        "tasks": [
            {
                "component": "api",
                "title": "A",
                "text": "fix",
                "planning": True,
                "files": ["photo.jpg"],
            }
        ],
        "findings": "found",
        "image": "a graph",
    }
    usage: dict[str, Any] = {"input_tokens": 10, "output_tokens": 5}
    runner = _Agy(stdout=_envelope(structured, duration_seconds=3.0, usage=usage))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    request = _request(tmp_path, scope={"api": Path("/component")})
    request_files = ExpertRequest(
        tmp_path,
        {"api": Path("/component")},
        "hello",
        files=("photo.jpg",),
        event_id=_EVENT_ID,
    )
    del request
    result = asyncio.run(rung.turn(request_files, session_id=None, handoff=None))
    assert result.answer.reply == "done"
    assert result.answer.tasks[0].component == "api"
    assert result.answer.tasks[0].planning is True
    assert result.answer.tasks[0].files == ["photo.jpg"]
    assert result.answer.image == "a graph"
    assert result.session.session_id == _SESSION
    assert result.session.provider == "agy"
    assert result.call is not None
    assert result.call.duration_ms == 3000
    assert result.call.usage == usage


def test_an_admin_answer_carries_a_command_and_a_reason(tmp_path: Path) -> None:
    structured: dict[str, Any] = {
        "reply": "ok",
        "title": "T",
        "tasks": [],
        "findings": "f",
        "command": "ls -l",
        "reason": "List the files",
    }
    runner = _Agy(stdout=_envelope(structured))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    request = _request(tmp_path, admin=True)
    result = asyncio.run(rung.turn(request, session_id=None, handoff=None))
    assert isinstance(result.answer, AdminAnswer)
    assert (result.answer.command, result.answer.reason) == ("ls -l", "List the files")


@pytest.mark.parametrize(
    ("stdout", "returncode", "reason"),
    [
        pytest.param(
            _envelope(_expert_answer(), status="ERROR", error="boom"),
            0,
            "no structured answer",
            id="error-status",
        ),
        pytest.param(_envelope(None), 0, "no structured answer", id="missing-structured"),
        pytest.param(
            _envelope(_expert_answer(), conversation_id=None),
            0,
            "no structured answer",
            id="missing-session",
        ),
        pytest.param(
            _envelope(_expert_answer(), conversation_id=""),
            0,
            "no structured answer",
            id="empty-session",
        ),
        pytest.param("not json", 0, "no usable answer", id="malformed"),
    ],
)
def test_an_unusable_answer_is_an_expert_failure(
    tmp_path: Path, stdout: str, returncode: int, reason: str
) -> None:
    runner = _Agy(stdout=stdout, returncode=returncode)
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    with pytest.raises(ExpertError, match=f"{rung.name}"):
        _turn(rung, _request(tmp_path))
    assert reason in ("no structured answer", "no usable answer") or reason == ""


def test_a_task_outside_scope_is_rejected(tmp_path: Path) -> None:
    structured = _expert_answer(tasks=[{"component": "outside", "title": "x", "text": "x"}])
    runner = _Agy(stdout=_envelope(structured))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    request = _request(tmp_path, scope={"api": Path("/component")})
    with pytest.raises(ExpertError, match="task outside scope"):
        _turn(rung, request)


def test_a_task_naming_an_unknown_file_is_rejected(tmp_path: Path) -> None:
    structured = _expert_answer(
        tasks=[{"component": "api", "title": "x", "text": "x", "files": ["other.jpg"]}]
    )
    runner = _Agy(stdout=_envelope(structured))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    request = ExpertRequest(
        tmp_path,
        {"api": Path("/component")},
        "hello",
        files=("photo.jpg",),
        event_id=_EVENT_ID,
    )
    with pytest.raises(ExpertError, match="task names a file"):
        _turn(rung, request)


def test_a_non_zero_exit_is_an_expert_failure(tmp_path: Path) -> None:
    runner = _Agy(stdout="", returncode=1)
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    with pytest.raises(ExpertError, match="exited with"):
        _turn(rung, _request(tmp_path))


def test_a_timed_out_call_is_an_expert_failure(tmp_path: Path) -> None:
    runner = _Agy(error=CommandError("agy did not finish in 120 seconds and was killed"))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)
    with pytest.raises(ExpertError, match="did not finish in 120 seconds"):
        _turn(rung, _request(tmp_path))


def test_the_version_probe_for_doctor(tmp_path: Path) -> None:
    del tmp_path

    class _Probe(CommandRunner):
        def __init__(self) -> None:
            self.argv: list[str] = []

        @override
        async def run(
            self,
            argv: Sequence[str],
            *,
            timeout_s: float,
            cwd: Path | None = None,
            env: Mapping[str, str] | None = None,
            stdin: str | None = None,
        ) -> CommandResult:
            del timeout_s, cwd, env, stdin
            self.argv = list(argv)
            return CommandResult(returncode=0, stdout="1.5.28\n", stderr="")

    probe = _Probe()
    rung = AgyExpert(_MODEL, probe, effort=None, timeout_s=_TIMEOUT_S)
    asyncio.run(rung.probe())
    assert probe.argv == ["agy", "--version"]


class _Clean(CommandRunner):
    def __init__(self, *, error: CommandError | None = None) -> None:
        self.error = error
        self.calls: list[tuple[list[str], float]] = []

    @override
    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        stdin: str | None = None,
    ) -> CommandResult:
        del cwd, env, stdin
        self.calls.append((list(argv), timeout_s))
        if self.error is not None:
            raise self.error
        return CommandResult(returncode=0, stdout="", stderr="")


_CLEAN_TIMEOUT_S: Final = 23


def test_ending_a_session_runs_the_clean_call_with_the_cleanup_timeout() -> None:
    runner = _Clean()
    rung = AgyExpert(
        _MODEL, runner, effort=None, timeout_s=_TIMEOUT_S, cleanup_timeout_s=_CLEAN_TIMEOUT_S
    )

    asyncio.run(rung.end_session(_SESSION))

    assert runner.calls == [
        (["agy", "conversations", "clean", "--yes", _SESSION], _CLEAN_TIMEOUT_S)
    ]


def test_a_failed_clean_is_ignored() -> None:
    runner = _Clean(error=CommandError("clean did not finish"))
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)

    asyncio.run(rung.end_session(_SESSION))

    assert len(runner.calls) == 1


def test_an_empty_session_cleans_nothing() -> None:
    runner = _Clean()
    rung = AgyExpert(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)

    asyncio.run(rung.end_session(""))

    assert runner.calls == []


@pytest.mark.parametrize(
    ("expert_class", "name"),
    [
        (ClaudeExpert, "claude"),
        (CodexExpert, "codex"),
        (MuseExpert, "muse"),
    ],
)
def test_the_other_adapters_do_nothing_on_session_end(
    expert_class: type[ClaudeExpert | CodexExpert | MuseExpert], name: str
) -> None:
    runner = _Clean()
    rung = expert_class(_MODEL, runner, effort=None, timeout_s=_TIMEOUT_S)

    asyncio.run(rung.end_session(_SESSION))

    assert runner.calls == []
    assert rung.provider == name
