"""The agy rung against a fake runner that plays `agy` with the recorded fixtures and its hook."""

from __future__ import annotations

import asyncio
import json
import re
import shlex
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, override

import pytest

from shikiri_yaku.adapters.agents.agy import HOOK_TIMEOUT_S, AgyRung
from shikiri_yaku.adapters.commands import ProcessCommandRunner
from shikiri_yaku.app.reasoner_ladder import LadderReasoner
from shikiri_yaku.bootstrap import reasoner_rungs
from shikiri_yaku.domain.classification import Assessment, CallRecord, Verdict
from shikiri_yaku.domain.signal import Kind, Signal
from shikiri_yaku.ports import CommandError, CommandResult, CommandRunner, ReasonerError
from shikiri_yaku.settings import ReasonerSettings
from tests.support.clock import NapClock

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from shikiri_yaku.ports import ReasonerRung

FIXTURES: Final = Path(__file__).resolve().parents[1] / "fixtures" / "agy"
_MODEL: Final = "gemini-4-neon"
_TIMEOUT_S: Final = 120
_CLEANUP_TIMEOUT_S: Final = 23
_INPUT_MAX_CHARS: Final = 4000
_FACTS: Final = ["OS: macOS 15", "package managers: brew"]
_DENY_SETTINGS: Final = {
    "permissions": {
        "deny": ["command(*)", "write_file(*)", "read_file(*)", "read_url(*)", "execute_url(*)"]
    }
}
# keep: flags the verified invocation never uses; any of them would widen what the call may do
_NEVER_PASSED: Final = (
    "--dangerously-skip-permissions",
    "--mode",
    "--add-dir",
    "--conversation",
    "--print-timeout",
    "--sandbox",
    "--input-format",
)
_ANSWER_FIXTURE: Final = "g1b-reasoner-blocker-deny-but-finish.json"
_SIGNAL: Final = Signal(
    project="api",
    kind=Kind.ESCALATION,
    source_id="esc-1",
    reason="blocked",
    text="the build needs PyYAML",
    escalation_id="esc-1",
)


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _answer_with(**verdict_fields: object) -> str:
    """The recorded success object, with fields of its structured answer replaced."""
    record = json.loads(_fixture(_ANSWER_FIXTURE))
    record["structured_output"].update(verdict_fields)
    return json.dumps(record)


def _read_scratch(cwd: Path) -> tuple[dict[str, Any], str, str]:
    hooks = json.loads((cwd / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    script = (cwd / ".agents" / "hook.py").read_text(encoding="utf-8")
    schema = (cwd / "schema.json").read_text(encoding="utf-8")
    return hooks, script, schema


def _hook_command(hooks: dict[str, Any]) -> str:
    return str(hooks["deny-but-finish"]["PreToolUse"][0]["hooks"][0]["command"])


async def _hook_decision(command: str, tool: str) -> str:
    """Pipe one tool call to the hook command the way agy does, and return its decision."""
    payload = json.dumps({"toolCall": {"id": "1", "name": tool, "args": {}}})
    shell = f"printf '%s' {shlex.quote(payload)} | {command}"
    result = await ProcessCommandRunner().run(["sh", "-c", shell], timeout_s=_TIMEOUT_S)
    return str(json.loads(result.stdout)["decision"])


class _Agy(CommandRunner):
    """Plays `agy`: records each call and the scratch files it reads, then answers as given.

    Before it answers, it plays the hook for each tool in `hook_tools`, through the hook command
    that the rung wrote, and records the decisions. `crash_hook` replaces the hook script with one
    that exits non-zero before it prints a decision. `clean_error` and `clean_returncode` play the
    conversation cleanup call, so a failing clean can be checked to never change the answer.
    """

    def __init__(
        self,
        *,
        stdout: str = "",
        returncode: int = 0,
        error: CommandError | None = None,
        hook_tools: Sequence[str] = (),
        crash_hook: bool = False,
        clean_error: CommandError | None = None,
        clean_returncode: int = 0,
    ) -> None:
        self.stdout = stdout
        self.returncode = returncode
        self.error = error
        self.hook_tools = tuple(hook_tools)
        self.crash_hook = crash_hook
        self.clean_error = clean_error
        self.clean_returncode = clean_returncode
        self.argv: list[str] = []
        self.cwd: Path | None = None
        self.hooks: dict[str, Any] = {}
        self.script = ""
        self.schema = ""
        self.decisions: dict[str, str] = {}
        self.calls: list[list[str]] = []
        self.timeouts: list[float] = []

    @override
    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        del env
        self.timeouts.append(timeout_s)
        self.calls.append(list(argv))
        if list(argv)[:3] == ["agy", "conversations", "clean"]:
            if self.clean_error is not None:
                raise self.clean_error
            return CommandResult(returncode=self.clean_returncode, stdout="", stderr="")
        self.argv = list(argv)
        self.cwd = cwd
        if cwd is not None:
            self.hooks, self.script, self.schema = await asyncio.to_thread(_read_scratch, cwd)
            if self.crash_hook:
                await asyncio.to_thread(_crash, cwd)
            command = _hook_command(self.hooks)
            for tool in self.hook_tools:
                self.decisions[tool] = await _hook_decision(command, tool)
        if self.error is not None:
            raise self.error
        return CommandResult(returncode=self.returncode, stdout=self.stdout, stderr="")

    @property
    def cleaned(self) -> list[str]:
        return [call[-1] for call in self.calls if call[:3] == ["agy", "conversations", "clean"]]


def _crash(cwd: Path) -> None:
    (cwd / ".agents" / "hook.py").write_text("import sys\nsys.exit(3)\n", encoding="utf-8")


class _Probe(CommandRunner):
    """Plays `agy --version`: records the argument list and answers with the given exit or error."""

    def __init__(self, *, returncode: int = 0, error: CommandError | None = None) -> None:
        self.returncode = returncode
        self.error = error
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
        if self.error is not None:
            raise self.error
        return CommandResult(returncode=self.returncode, stdout="1.5.28\n", stderr="")


def _rung(runner: CommandRunner, root: Path, *, effort: str | None = None) -> AgyRung:
    return AgyRung(
        _MODEL,
        runner,
        effort=effort,
        timeout_s=_TIMEOUT_S,
        input_max_chars=_INPUT_MAX_CHARS,
        scratch_root=root,
        cleanup_timeout_s=_CLEANUP_TIMEOUT_S,
    )


def _assess(rung: ReasonerRung, signal: Signal = _SIGNAL) -> Assessment:
    return asyncio.run(rung.assess_blocker(signal, _FACTS))


@pytest.mark.parametrize("effort", [None, "high"])
def test_the_argument_list_is_fixed_and_carries_the_safety_settings(
    tmp_path: Path, effort: str | None
) -> None:
    runner = _Agy(stdout=_fixture(_ANSWER_FIXTURE))

    _assess(_rung(runner, tmp_path, effort=effort))

    expected_effort = [] if effort is None else ["--effort", effort]
    argv = runner.argv
    assert runner.cwd is not None
    assert argv[:2] == ["agy", "-p"]
    assert argv[3:] == [
        "--output-format",
        "json",
        "--model",
        _MODEL,
        *expected_effort,
        "--disable-slash-commands",
        "--json-schema",
        str(runner.cwd / "schema.json"),
        "--settings",
        argv[-1],
    ]
    assert json.loads(argv[-1]) == _DENY_SETTINGS


@pytest.mark.parametrize("flag", _NEVER_PASSED)
def test_no_unverified_or_unsafe_flag_is_passed(tmp_path: Path, flag: str) -> None:
    runner = _Agy(stdout=_fixture(_ANSWER_FIXTURE))

    _assess(_rung(runner, tmp_path, effort="high"))

    assert flag not in runner.argv


def test_the_scratch_hook_file_has_the_verified_shape(tmp_path: Path) -> None:
    runner = _Agy(stdout=_fixture(_ANSWER_FIXTURE))

    _assess(_rung(runner, tmp_path))

    group = runner.hooks["deny-but-finish"]["PreToolUse"]
    assert group[0]["matcher"] == "*"
    handler = group[0]["hooks"][0]
    assert handler["type"] == "command"
    assert handler["timeout"] == HOOK_TIMEOUT_S
    assert "-I" in handler["command"]
    assert "|| printf" in handler["command"]
    assert "toolCall" in runner.script
    assert json.loads(runner.schema)["required"]


@pytest.mark.parametrize(
    ("tool", "decision"),
    [
        ("finish", "allow"),
        ("search_web", "deny"),
        ("read_file", "deny"),
        ("write_file", "deny"),
        ("edit_file", "deny"),
        ("run_command", "deny"),
        ("invoke_subagent", "deny"),
        ("run_workflow", "deny"),
        ("call_mcp_tool", "deny"),
    ],
)
def test_the_hook_allows_only_the_terminal_answer_step(
    tmp_path: Path, tool: str, decision: str
) -> None:
    runner = _Agy(stdout=_fixture(_ANSWER_FIXTURE), hook_tools=(tool,))

    _assess(_rung(runner, tmp_path))

    assert runner.decisions == {tool: decision}


@pytest.mark.parametrize("tool", ["finish", "run_command"])
def test_a_crashing_hook_still_prints_a_deny(tmp_path: Path, tool: str) -> None:
    runner = _Agy(stdout=_fixture(_ANSWER_FIXTURE), hook_tools=(tool,), crash_hook=True)

    _assess(_rung(runner, tmp_path))

    assert runner.decisions == {tool: "deny"}


def test_a_recorded_answer_is_read_with_its_usage(tmp_path: Path) -> None:
    runner = _Agy(stdout=_fixture(_ANSWER_FIXTURE))

    assessed = _assess(_rung(runner, tmp_path))

    assert assessed.verdict is Verdict.PROJECT_DEPENDENCY
    assert assessed.manager == "pip"
    assert assessed.package == "PyYAML"
    assert assessed.call == CallRecord(
        duration_ms=4234,
        cost_usd=None,
        usage={
            "input_tokens": 10299,
            "output_tokens": 415,
            "thinking_tokens": 307,
            "cache_read_tokens": 0,
            "total_tokens": 10714,
        },
    )


@pytest.mark.parametrize(
    ("stdout", "returncode", "reason"),
    [
        pytest.param(
            _fixture("failed-model-unknown.json"), 0, "its call reported ERROR", id="error-status"
        ),
        pytest.param(
            _fixture("failed-model-unknown.json"), 1, "exited with code 1", id="error-exit"
        ),
        pytest.param(
            _fixture("failed-auth-required.json"), 1, "exited with code 1", id="auth-required"
        ),
        pytest.param(
            _fixture("failed-print-timeout.json"), 3, "exited with code 3", id="print-timeout"
        ),
        pytest.param(
            _fixture("g1b-reasoner-blocker-deny-all-literal.json"),
            0,
            "gave no structured answer",
            id="missing-result",
        ),
        pytest.param(
            _answer_with(verdict="maybe"), 0, "does not match the schema", id="invalid-schema"
        ),
        pytest.param("not json at all", 0, "is not the call's JSON object", id="malformed-output"),
        pytest.param("", 0, "is not the call's JSON object", id="empty-output"),
    ],
)
def test_an_unusable_answer_is_a_reasoner_failure(
    tmp_path: Path, stdout: str, returncode: int, reason: str
) -> None:
    runner = _Agy(stdout=stdout, returncode=returncode)

    with pytest.raises(ReasonerError, match=re.escape(f"{_MODEL} gave no usable answer")) as raised:
        _assess(_rung(runner, tmp_path))

    assert reason in str(raised.value)


def test_a_timed_out_call_is_a_reasoner_failure(tmp_path: Path) -> None:
    runner = _Agy(error=CommandError("agy did not finish in 120 seconds and was killed"))

    with pytest.raises(ReasonerError, match="did not finish in 120 seconds"):
        _assess(_rung(runner, tmp_path))


@pytest.mark.parametrize(
    ("probe", "failure"),
    [
        pytest.param(_Probe(), None, id="runs"),
        pytest.param(_Probe(returncode=127), "exited with 127", id="exit"),
        pytest.param(_Probe(error=CommandError("no such file")), "no such file", id="missing"),
    ],
)
def test_the_version_probe_for_doctor(tmp_path: Path, probe: _Probe, failure: str | None) -> None:
    rung = _rung(probe, tmp_path, effort="high")

    if failure is None:
        asyncio.run(rung.probe())
    else:
        with pytest.raises(ReasonerError, match=re.escape(f"{rung.name}: ")) as raised:
            asyncio.run(rung.probe())
        assert failure in str(raised.value)

    assert probe.argv == ["agy", "--version"]


def test_a_failed_agy_rung_is_skipped_and_the_next_answers(tmp_path: Path) -> None:
    config = ReasonerSettings.model_validate({"ladder": [f"agy:{_MODEL}", f"agy:{_MODEL}:high"]})
    rungs = reasoner_rungs(config, _FailThenAnswer(), tmp_path)
    ladder = LadderReasoner(rungs, NapClock(), cooldown=timedelta(minutes=5), max_parallel=2)

    assessed = asyncio.run(ladder.assess_blocker(_SIGNAL, _FACTS))

    assert assessed.verdict is Verdict.PROJECT_DEPENDENCY
    states = {state.name: state for state in ladder.rung_states()}
    assert states[f"agy:{_MODEL}"].last_failure is not None
    assert states[f"agy:{_MODEL}"].cooling_until is not None
    assert states[f"agy:{_MODEL}:high"].last_failure is None


class _FailThenAnswer(CommandRunner):
    """The first agy call exits with an error; the next answers with the recorded object."""

    def __init__(self) -> None:
        self.calls = 0

    @override
    async def run(
        self,
        argv: Sequence[str],
        *,
        timeout_s: float,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        del timeout_s, env
        if list(argv)[:3] == ["agy", "conversations", "clean"]:
            return CommandResult(returncode=0, stdout="", stderr="")
        self.calls += 1
        if self.calls == 1:
            return CommandResult(returncode=1, stdout="", stderr="")
        assert cwd is not None
        return CommandResult(returncode=0, stdout=_fixture(_ANSWER_FIXTURE), stderr="")


def test_an_agy_rung_is_named_with_its_model_and_its_effort(tmp_path: Path) -> None:
    config = ReasonerSettings.model_validate({"ladder": [f"agy:{_MODEL}", f"agy:{_MODEL}:high"]})

    rungs = reasoner_rungs(config, _Agy(), tmp_path)

    assert [rung.name for rung in rungs] == [f"agy:{_MODEL}", f"agy:{_MODEL}:high"]


def test_the_reasoner_conversation_is_cleaned_after_success(tmp_path: Path) -> None:
    runner = _Agy(stdout=_fixture(_ANSWER_FIXTURE))

    _assess(_rung(runner, tmp_path))

    assert runner.cleaned == ["00000000-0000-4000-8000-000000000042"]
    assert runner.calls[1] == [
        "agy",
        "conversations",
        "clean",
        "--yes",
        "00000000-0000-4000-8000-000000000042",
    ]


@pytest.mark.parametrize(
    ("stdout", "returncode", "cleaned"),
    [
        pytest.param(
            _fixture("failed-print-timeout.json"),
            3,
            "00000000-0000-4000-8000-000000000003",
            id="print-timeout",
        ),
        pytest.param(
            _fixture("g1b-reasoner-blocker-deny-all-literal.json"),
            0,
            "00000000-0000-4000-8000-000000000039",
            id="missing-structured-output",
        ),
        pytest.param(
            _answer_with(verdict="maybe"),
            0,
            "00000000-0000-4000-8000-000000000042",
            id="invalid-schema",
        ),
    ],
)
def test_the_reasoner_conversation_is_cleaned_after_a_failed_call(
    tmp_path: Path, stdout: str, returncode: int, cleaned: str
) -> None:
    runner = _Agy(stdout=stdout, returncode=returncode)

    with pytest.raises(ReasonerError):
        _assess(_rung(runner, tmp_path))

    assert runner.cleaned == [cleaned]


@pytest.mark.parametrize(
    ("stdout", "returncode"),
    [
        pytest.param(_fixture("failed-model-unknown.json"), 0, id="empty-conversation-id"),
        pytest.param(_fixture("failed-auth-required.json"), 1, id="empty-conversation-id-exit"),
        pytest.param("not json at all", 0, id="malformed-output"),
        pytest.param("", 0, id="empty-output"),
    ],
)
def test_no_clean_runs_when_the_conversation_id_is_missing(
    tmp_path: Path, stdout: str, returncode: int
) -> None:
    runner = _Agy(stdout=stdout, returncode=returncode)

    with pytest.raises(ReasonerError):
        _assess(_rung(runner, tmp_path))

    assert runner.cleaned == []


def test_no_clean_runs_after_a_timed_out_call_with_no_output(tmp_path: Path) -> None:
    runner = _Agy(error=CommandError("agy did not finish in 120 seconds and was killed"))

    with pytest.raises(ReasonerError, match="did not finish in 120 seconds"):
        _assess(_rung(runner, tmp_path))

    assert runner.cleaned == []


def test_a_timed_out_call_with_an_id_in_its_output_is_still_cleaned(tmp_path: Path) -> None:
    runner = _Agy(
        error=CommandError("agy did not finish and was killed", output=_fixture(_ANSWER_FIXTURE))
    )

    with pytest.raises(ReasonerError, match="gave no usable answer"):
        _assess(_rung(runner, tmp_path))

    assert runner.cleaned == ["00000000-0000-4000-8000-000000000042"]


@pytest.mark.parametrize(
    ("clean_error", "clean_returncode"),
    [
        pytest.param(CommandError("clean did not finish"), 0, id="clean-error"),
        pytest.param(None, 1, id="clean-exit"),
    ],
)
def test_a_failing_clean_never_changes_the_answer(
    tmp_path: Path, clean_error: CommandError | None, clean_returncode: int
) -> None:
    runner = _Agy(
        stdout=_fixture(_ANSWER_FIXTURE),
        clean_error=clean_error,
        clean_returncode=clean_returncode,
    )

    assessed = _assess(_rung(runner, tmp_path))

    assert assessed.verdict is Verdict.PROJECT_DEPENDENCY
    assert assessed.manager == "pip"
    assert assessed.package == "PyYAML"
    assert assessed.call == CallRecord(
        duration_ms=4234,
        cost_usd=None,
        usage={
            "input_tokens": 10299,
            "output_tokens": 415,
            "thinking_tokens": 307,
            "cache_read_tokens": 0,
            "total_tokens": 10714,
        },
    )
    assert runner.cleaned == ["00000000-0000-4000-8000-000000000042"]


def test_a_failing_clean_never_hides_a_failed_call(tmp_path: Path) -> None:
    runner = _Agy(
        stdout=_fixture("g1b-reasoner-blocker-deny-all-literal.json"),
        clean_error=CommandError("clean did not finish"),
    )

    with pytest.raises(ReasonerError, match="gave no structured answer"):
        _assess(_rung(runner, tmp_path))

    assert runner.cleaned == ["00000000-0000-4000-8000-000000000039"]


def test_the_clean_call_uses_the_cleanup_timeout_not_the_call_timeout(tmp_path: Path) -> None:
    runner = _Agy(stdout=_fixture(_ANSWER_FIXTURE))

    _assess(_rung(runner, tmp_path))

    assert runner.timeouts == [_TIMEOUT_S, _CLEANUP_TIMEOUT_S]


def test_a_timed_out_clean_leaves_the_answer_unchanged(tmp_path: Path) -> None:
    runner = _Agy(
        stdout=_fixture(_ANSWER_FIXTURE),
        clean_error=CommandError("agy did not finish in 23 seconds and was killed"),
    )

    assessed = _assess(_rung(runner, tmp_path))

    assert assessed.verdict is Verdict.PROJECT_DEPENDENCY
    assert assessed.manager == "pip"
    assert assessed.package == "PyYAML"
    assert assessed.call == CallRecord(
        duration_ms=4234,
        cost_usd=None,
        usage={
            "input_tokens": 10299,
            "output_tokens": 415,
            "thinking_tokens": 307,
            "cache_read_tokens": 0,
            "total_tokens": 10714,
        },
    )
    assert runner.timeouts == [_TIMEOUT_S, _CLEANUP_TIMEOUT_S]
