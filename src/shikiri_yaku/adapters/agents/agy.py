"""The Google Antigravity CLI (`agy`): its Reasoner rung, and nothing about any other agent.

The rung runs with no tool but the terminal answer. agy asks a workspace `PreToolUse` hook before
each tool step, and the hook allows only `finish`: a hook that denies `finish` too drops the
structured answer. The hook is written per call into the scratch directory, which is agy's working
directory, so no workspace of the project is read.
"""

from __future__ import annotations

import json
import shlex
import sys
from typing import TYPE_CHECKING, Final, override

from pydantic import BaseModel, ConfigDict, ValidationError

from shikiri_yaku.adapters.agents.common import SCHEMA_FILE, AgentAdapter, BlockerAnswer, CliRung
from shikiri_yaku.domain.classification import CallRecord

if TYPE_CHECKING:
    from pathlib import Path

    from shikiri_yaku.ports import CommandResult

NAME: Final = "agy"
SUCCESS: Final = "SUCCESS"
HOOK_DIR: Final = ".agents"
HOOKS_FILE: Final = "hooks.json"
HOOK_SCRIPT: Final = "hook.py"
HOOK_NAME: Final = "deny-but-finish"
# keep: agy's own limit on a hook; agy fails open once it is reached, so the limit stays short
HOOK_TIMEOUT_S: Final = 10
_DENY: Final = {"decision": "deny", "reason": "the hook failed"}
_MS_PER_S: Final = 1000
_LOOKUPS: Final = "Answer from the facts above alone. Run no command and look nothing up."
_HOOK_SOURCE: Final = """\
import json
import sys

name = json.loads(sys.stdin.read())["toolCall"]["name"]
if name == "finish":
    out = {"decision": "allow", "reason": "terminal answer step"}
else:
    out = {"decision": "deny", "reason": "a Reasoner call answers without tools"}
print(json.dumps(out))
"""
# keep: the deny rules are a second layer; the hook is the one that stops a tool that has no rule
DENY_RULES: Final = json.dumps(
    {"permissions": {"deny": ["command(*)", "write_file(*)", "read_file(*)"]}}
)


class _Envelope(BaseModel):
    """The one JSON object `agy --output-format json` prints; the fields the rung reads."""

    model_config = ConfigDict(extra="ignore")

    status: str
    error: str | None = None
    duration_seconds: float | None = None
    structured_output: dict[str, object] | None = None
    usage: dict[str, object] | None = None


class AgyRung(CliRung):
    """One agy model, with no tool but the terminal answer, and no lookups.

    The hook denies every tool step and allows `finish`; `permissions.deny` refuses a shell, a
    write and a file read by name as a second layer. Hook failures are the weak point: agy fails
    open on a timeout, so a web search, a subagent or a workflow can still run then. The rung turns
    a crash or a missing interpreter into a deny, because its hook command falls back to printing
    one. The effort, when the rung names one, is passed as `--effort`.
    """

    _adapter = NAME
    _lookups = _LOOKUPS

    @override
    def _prepare_scratch(self, scratch: Path) -> None:
        hooks_dir = scratch / HOOK_DIR
        hooks_dir.mkdir()
        script = hooks_dir / HOOK_SCRIPT
        script.write_text(_HOOK_SOURCE, encoding="utf-8")
        hook = {
            "type": "command",
            "command": _hook_command(script),
            "timeout": HOOK_TIMEOUT_S,
        }
        hooks = {HOOK_NAME: {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]}}
        (hooks_dir / HOOKS_FILE).write_text(json.dumps(hooks), encoding="utf-8")

    @override
    def _argv(self, prompt: str, scratch: Path) -> list[str]:
        effort = [] if self._effort is None else ["--effort", self._effort]
        return [
            "agy",
            "-p",
            prompt,
            "--output-format",
            "json",
            "--model",
            self._model,
            *effort,
            "--disable-slash-commands",
            "--json-schema",
            str(scratch / SCHEMA_FILE),
            "--settings",
            DENY_RULES,
        ]

    @override
    def _answer(
        self, result: CommandResult, scratch: Path
    ) -> tuple[BlockerAnswer, CallRecord | None]:
        try:
            envelope = _Envelope.model_validate_json(result.stdout)
        except ValidationError:
            self._fail("its output is not the call's JSON object")
        if envelope.status != SUCCESS:
            self._fail(f"its call reported {envelope.status}: {envelope.error or 'no error given'}")
        if envelope.structured_output is None:
            self._fail("its call gave no structured answer")
        return BlockerAnswer.model_validate(envelope.structured_output), _call_of(envelope)


def _hook_command(script: Path) -> str:
    """Return the shell command agy runs for the hook; a crash of the script still prints a deny.

    agy fails open when a hook exits non-zero, so the fallback prints the deny itself.
    """
    deny = json.dumps(_DENY)
    return (
        f"{shlex.quote(sys.executable)} -I {shlex.quote(str(script))} "
        f"|| printf '%s\\n' {shlex.quote(deny)}"
    )


def _call_of(envelope: _Envelope) -> CallRecord:
    seconds = envelope.duration_seconds
    duration = None if seconds is None else round(seconds * _MS_PER_S)
    return CallRecord(duration_ms=duration, cost_usd=None, usage=envelope.usage)


AGENT: Final = AgentAdapter(name=NAME, reasoner=AgyRung, expert=None)
