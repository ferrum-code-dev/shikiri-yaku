"""The Google Antigravity CLI (`agy`): Reasoner and Expert, nothing about any other agent.

The rung runs with no tool but the terminal answer. agy asks a workspace `PreToolUse` hook before
each tool step, and the hook allows only `finish`: a hook that denies `finish` too drops the
structured answer. The hook is written per call into the scratch directory, which is agy's working
directory, so no workspace of the project is read. Each Reasoner call's agy conversation is
removed after the call, success or failure, with `agy conversations clean --yes`; a failed clean
never changes the answer.
"""

from __future__ import annotations

import contextlib
import json
import shlex
import sys
from typing import TYPE_CHECKING, Final, override

from pydantic import BaseModel, ConfigDict, ValidationError

from shikiri_yaku.adapters.agents.common import (
    SCHEMA_FILE,
    WEB_COMMAND,
    WEB_SERVER,
    AgentAdapter,
    BlockerAnswer,
    CliExpert,
    CliRung,
)
from shikiri_yaku.domain.classification import CallRecord
from shikiri_yaku.ports import CommandError, ExpertError

if TYPE_CHECKING:
    from pathlib import Path

    from shikiri_yaku.domain.expert import ExpertAnswer, ExpertRequest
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
# keep: agy has no listing or search tool, so the Expert gets plain `ls`, `grep` and `find` calls
_EXPERT_HOOK_SOURCE: Final = r"""\
import json
import re
import sys

LISTING = re.compile(r"(ls|grep|find)( [A-Za-z0-9_./=,+@%~*-]+)*")
FIND_ACTION = re.compile(r" -(exec|execdir|ok|okdir|delete|fprint\w*|fls)( |$)")

try:
    payload = json.loads(sys.stdin.read())
    tool = payload.get("toolCall", {})
    name = tool.get("name")
    args = tool.get("args")
    if name == "finish":
        out = {"decision": "allow", "reason": "terminal answer step"}
    elif name in {"read_file", "view_file"}:
        out = {"decision": "allow", "reason": "read-only inspection"}
    elif (
        name == "run_command"
        and isinstance(args, dict)
        and isinstance(args.get("CommandLine"), str)
        and LISTING.fullmatch(args["CommandLine"])
        and not FIND_ACTION.search(args["CommandLine"])
    ):
        out = {"decision": "allow", "reason": "read-only listing"}
    elif (
        name == "call_mcp_tool"
        and isinstance(args, dict)
        and args.get("ServerName") == "expert-web_expert_web"
        and args.get("ToolName") == "web_fetch"
    ):
        out = {"decision": "allow", "reason": "approved web tool"}
    else:
        out = {"decision": "deny", "reason": "tool not allowed for Expert"}
except Exception:
    out = {"decision": "deny", "reason": "invalid tool call"}
print(json.dumps(out))
"""
# keep: the deny rules are a second layer; the hook is the one that stops a tool that has no rule
DENY_RULES: Final = json.dumps(
    {
        "permissions": {
            "deny": [
                "command(*)",
                "write_file(*)",
                "read_file(*)",
                "read_url(*)",
                "execute_url(*)",
            ]
        }
    }
)
EXPERT_SETTINGS: Final = json.dumps(
    {
        "permissions": {
            "allow": ["mcp(expert-web_expert_web/web_fetch)", "read_file(*)"],
            "deny": ["write_file(*)", "read_url(*)", "execute_url(*)"],
        }
    }
)
PLUGIN_DIR: Final = "plugins/expert-web"
PLUGIN_NAME: Final = "expert-web"


class _Envelope(BaseModel):
    """The one JSON object `agy --output-format json` prints; the fields the rung reads."""

    model_config = ConfigDict(extra="ignore")

    status: str
    error: str | None = None
    duration_seconds: float | None = None
    structured_output: dict[str, object] | None = None
    usage: dict[str, object] | None = None
    conversation_id: str | None = None


class _ConversationId(BaseModel):
    """Only the `conversation_id` of an agy call, read even when the call failed."""

    model_config = ConfigDict(extra="ignore")

    conversation_id: str | None = None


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

    @override
    def _conversation_id(self, stdout: str) -> str | None:
        try:
            parsed = _ConversationId.model_validate_json(stdout)
        except ValidationError:
            return None
        return parsed.conversation_id or None

    @override
    async def _cleanup_conversation(self, conversation_id: str | None) -> None:
        if not conversation_id:
            return
        argv = ["agy", "conversations", "clean", "--yes", conversation_id]
        with contextlib.suppress(CommandError):
            await self._runner.run(argv, timeout_s=self._cleanup_timeout_s)


class AgyExpert(CliExpert):
    """One agy model in the Expert ladder: a conversation, the web tool and the read-only scope."""

    provider = NAME

    @override
    def _prepare(
        self,
        request: ExpertRequest,
        session: str | None,
        prompt: str,
        schema_file: Path,
    ) -> tuple[str | None, str]:
        del prompt, schema_file
        base = request.directory / HOOK_DIR
        base.mkdir(parents=True, exist_ok=True)
        script = base / HOOK_SCRIPT
        script.write_text(_EXPERT_HOOK_SOURCE, encoding="utf-8")
        hook = {
            "type": "command",
            "command": _hook_command(script),
            "timeout": HOOK_TIMEOUT_S,
        }
        hooks = {HOOK_NAME: {"PreToolUse": [{"matcher": "*", "hooks": [hook]}]}}
        (base / HOOKS_FILE).write_text(json.dumps(hooks), encoding="utf-8")
        plugin_dir = base / PLUGIN_DIR
        plugin_dir.mkdir(parents=True, exist_ok=True)
        (plugin_dir / "plugin.json").write_text(json.dumps({"name": PLUGIN_NAME}), encoding="utf-8")
        mcp_config = {
            "mcpServers": {WEB_SERVER: {"command": WEB_COMMAND, "args": self._web_args(request)}}
        }
        (plugin_dir / "mcp_config.json").write_text(json.dumps(mcp_config), encoding="utf-8")
        return session, ""

    @override
    def _argv(
        self,
        request: ExpertRequest,
        session: str | None,
        prompt: str,
        schema: str,
        schema_file: Path,
        answer_file: Path,
    ) -> list[str]:
        del answer_file, schema
        effort = request.effort or self._effort
        argv = [
            "agy",
            "-p",
            prompt,
            "--output-format",
            "json",
            "--model",
            self._model,
        ]
        if effort:
            argv += ["--effort", effort]
        argv += [
            "--disable-slash-commands",
            "--json-schema",
            str(schema_file),
            "--settings",
            EXPERT_SETTINGS,
        ]
        if session:
            argv += ["--conversation", session]
        for path in request.scope.values():
            argv += ["--add-dir", str(path)]
        return argv

    @override
    async def end_session(self, session_id: str) -> None:
        if not session_id:
            return
        parsed = _ConversationId.model_validate({"conversation_id": session_id})
        cleaned_id = parsed.conversation_id
        if not cleaned_id:
            return
        argv = ["agy", "conversations", "clean", "--yes", cleaned_id]
        with contextlib.suppress(CommandError):
            await self._runner.run(argv, timeout_s=self._cleanup_timeout_s)

    @override
    def _answer(
        self, result: CommandResult, answer_file: Path, model: type[ExpertAnswer]
    ) -> tuple[ExpertAnswer, str, CallRecord | None]:
        del answer_file
        try:
            envelope = _Envelope.model_validate_json(result.stdout)
        except ValidationError as error:
            msg = f"{self.name}: no usable answer: {error}"
            raise ExpertError(msg) from error
        if (
            envelope.status != SUCCESS
            or envelope.structured_output is None
            or not envelope.conversation_id
        ):
            msg = f"{self.name}: no structured answer or session"
            raise ExpertError(msg)
        return (
            model.model_validate(envelope.structured_output),
            envelope.conversation_id,
            _call_of(envelope),
        )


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


AGENT: Final = AgentAdapter(name=NAME, reasoner=AgyRung, expert=AgyExpert)
