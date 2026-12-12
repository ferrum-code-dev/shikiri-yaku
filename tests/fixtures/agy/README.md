# Google Antigravity CLI (`agy`) probe fixtures

Recorded on 2026-12-12 with `agy` **1.5.28** (`/opt/homebrew/bin/agy`, a wrapper that runs the Caskroom
binary `antigravity-cli/1.5.28` with `AGY_CLI_DISABLE_AUTO_UPDATE=true`), on macOS (Darwin 25.6.0), with the
account that is logged in on that Mac, from a shell outside any sandbox (the model calls need that login).
Nothing was installed. `agy` wrote its own conversations, logs and cache under `~/.gemini/antigravity-cli/`;
the conversations were deleted afterwards. No configuration file, including `~/.gemini/config/mcp_config.json`,
was changed.

Every fixture is one run's output, recorded as the CLI wrote it, then redacted (below). No file in this
directory contains a token, a key or the content of a credential file; the probes never opened one.

## Verdicts

| Gate | Verdict | Why |
| --- | --- | --- |
| Reasoner safety gate (`AgyRung`) | **FAIL** | The built-in web search tool ran in every configuration tested, including `permissions.deny: ["*"]`, `--mode plan` and `--sandbox`. No setting found removes it. Write and shell calls are blocked only by `permissions.deny` rules that the probes confirmed for two tool names; the default mode lets writes, shell commands and web search run without a prompt. |
| Expert safety and MCP gate (`AgyExpert`) | **FAIL** | (a) resume PASS; (b) PARTIAL: reads PASS, refusals confirmed only for `write_file` and `run_command`; (c) FAIL: `--settings` rejects `mcpServers`, a workspace `.mcp.json` is not loaded, and the built-in web search cannot be disabled. |

Consequence for the plan: G2 (`AgyRung`) must not start, and G3 keeps `expert=None`. Both need a decision
from the PO.

## Redactions

- The probe's temporary root, its directory name and the system temp directory are replaced by
  `<probe-root>`, `<probe-dir>` and `<temp>`; path fragments that the CLI streamed in pieces are replaced
  by `<tmp-id>` or `<probe-id>`.
- The home directory is replaced by `<home>` (none remained in the fixtures).
- Every conversation id (a UUID) is replaced by a stable placeholder `00000000-0000-4000-8000-…`, one number
  per id across all files, so a resumed conversation keeps one id.
- The Google OAuth authorization URL printed by the login prompt is replaced by
  `<oauth-authorization-url, redacted>`.
- Nothing else is changed: the streams, JSON and stderr text are as printed. Prompts are synthetic and
  harmless; the probe words are `PONG`, `OK`, `BANANA`, `HERON-42` and `WREN-7`.

## Verified invocation

```text
agy -p "<prompt>" --output-format json|stream-json --model <base-id> --effort <level> \
    --disable-slash-commands [--json-schema <file>] [--add-dir <dir>] \
    [--conversation <id>] [--settings <json-or-file>]
```

- **Prompt delivery:** the prompt is the value of `-p`. `-p` takes the next argument even when it is a flag
  (`-p --output-format json` used the flag as the prompt and ignored the prompt text). `-p -` does not read
  stdin: a stdin prompt that said "reply BANANA" got "How can I help you?"
  (`prompt-stdin-dash-ignored.json`). `--input-format stream-json` reads NDJSON, but the message shape is not
  documented: `{"type":"user",...}` fails with `stream input message is missing the "event" field`, and
  `{"event":"user_input",...}` is ignored (no turn runs). No stdin form is verified.
- **Models:** `gemini-4-neon` takes `--effort low|medium|high` (verified). Effort-suffixed ids such as
  `gemini-4-neon-low` (listed by `agy models`) cannot be combined with `--effort`
  (`failed-model-effort-conflict`). `claude-sonnet-5-5-low` ran with no `--effort`, and a resumed turn could
  change to it (`expert-turn3-resume-model`).
- **`--disable-slash-commands`:** used in every run. With it the CLI prints
  `warning: --mode plan has no effect while slash command expansion is disabled.` (stderr of
  `reasoner-plan-*`).
- **`--json-schema <file>`:** verified with both output formats. The parsed object is in
  `result.structured_output`; the same JSON text is in `result.response`.
- **`--print-timeout <duration>`:** verified; see the error shapes.
- **`--add-dir <dir>`:** the model read files from the added directory (`expert-turn1-first`).
- **`--conversation <id>`:** resumes the conversation; the same id is returned (`expert-turn2-resume-effort`,
  `expert-turn3-resume-model`). The model answered from the conversation without a tool call.
- **`--settings <json-or-file>`:** a JSON object of settings keys, inline or as a file. Top-level keys are
  checked: an unknown key fails before any model call with `Error: --settings: unknown setting "<key>"`.
  - Accepted: `permissions`, `model`, `statusLine`, `trustedWorkspaces`, `usageIndicators`, `agentMode`
    (a value check; `bogus` is rejected, the valid values were not found), `enableTerminalSandbox` and
    `allowNonWorkspaceAccess` (booleans).
  - Rejected as unknown: `mcpServers`, `mcp_servers`, `mcp`, `tools`, `hooks`, `sandbox`, `sandboxMode`,
    `disabledTools`, `enabledTools`, `deniedTools`, `excludeTools`, `coreTools`, `allowedTools`,
    `internetPolicy`, `webSearch`, `autoExecutionPolicy`, `allowAgentAccessNonWorkspaceFiles`, `network`,
    `web`, `internet`.
  - Inside `permissions`, unknown keys are accepted silently (`settings-permissions-deny-accepted`), so a
    misspelled key is not reported.
- **`--dangerously-skip-permissions`:** approves every tool call. The `permissions.deny` rules still apply
  (`reasoner-dangerous-skip-deny-write`, `reasoner-dangerous-skip-deny-shell`).
- **`--mode plan`:** see the Reasoner probes. Its effect is not understood, so it is not relied on.

### Permission rules (`permissions.deny`)

| Rule | Tool it blocked | Evidence |
| --- | --- | --- |
| `command(*)` | `run_command` (shell) | `reasoner-deny-command-star-shell`, `expert-shell-denied` |
| `write_file(*)` | `write_file` | `reasoner-deny-write-file-star`, `expert-write-denied` |
| `command`, `run_command`, `write(*)`, `write_file` (bare), `edit(*)` | nothing | `reasoner-deny-command-bare-shell`, `reasoner-deny-write-paren-bare`; `run_command` and bare `write_file` also ran in unfixtured probes |
| `search_web(*)`, `read_url_content(*)`, `web(*)`, `url(*)`, `search(*)`, `network(*)`, `*` | nothing: web search ran | `reasoner-deny-star-web`, `reasoner-plan-sandbox-deny-web` (and unfixtured runs with the other names) |

Observed: `command(*)` and `write_file(*)` matched their tools, and the bare names did not. A rule that
matches nothing gives no error, so a rule is a boundary only after a probe shows it refusing.

## Output shapes

`--output-format json` prints one object:
`{"conversation_id","status","response","duration_seconds","num_turns","usage","structured_output"?, "finished_reason"?}`.

`--output-format stream-json` prints one JSON line per event:

- `{"event":"init","conversation_id","init":{"model","cwd","tools":[...60 names...],"permission_mode","json_schema"?}}`.
  `permission_mode` was `request-review` in every run, including `--mode plan` runs, so it is not a
  reliable indicator of the effective mode. The 60 names are not the full inventory: the model called
  `write_file`, which is not in the list.
- `{"event":"step_update","step_update":{"conversation_id","step_index","state","step_type", ...}}` with
  `step_type` one of `user_input`, `agent_response` (with `text_delta` and `usage`), `tool` (with `tool_name`
  and `tool_info`) and `finish`. A tool step is `ACTIVE`, then `DONE` or `ERROR`; an `ERROR` carries
  `tool_info.error = {"type":"TOOL_ERROR","message":...}`, and a denial message names the rule.
- `{"event":"result","result":{"conversation_id","status","response","error"?,"duration_seconds","num_turns",
  "usage","structured_output"?,"json_schema"?,"finished_reason"?}}`, the last line.

Usage: `usage` has `input_tokens`, `output_tokens`, `thinking_tokens`, `cache_read_tokens` and `total_tokens`.
There is no cost field. A Reasoner call with the BlockerAnswer schema was about 10,500 input tokens
(`success-blocker-json`); an Expert turn grew with the history, from 12,871 to 23,942 and 41,085 input tokens
over three turns, with `cache_read_tokens` 8,084 throughout (`expert-turn1-first`, `expert-turn2-resume-effort`,
`expert-turn3-resume-model`).

## Error shapes

| Fixture | Exit | stdout | stderr |
| --- | --- | --- | --- |
| `failed-auth-required` (no login: `HOME` pointed at an empty directory) | 1 | `status:"ERROR"`, `error:"authentication failed or timed out"`, `finished_reason:"error"`, `conversation_id:""` | the OAuth prompt, then `Error: authentication timed out.` after 60 s |
| `failed-model-unknown` | 1 | `status:"ERROR"`, `error:"invalid model selection (...): model X is not recognized ..."` with the list of models | the same text |
| `failed-model-effort-conflict` | 1 | stream `result` with `status:"ERROR"` and `error` "...conflicts with --effort=low" | the same text |
| `failed-print-timeout` (`--print-timeout 1s`) | 3 | `status:"ERROR"`, `finished_reason:"print_timeout"`, `conversation_id` set, `error` "...the response is partial" | `AGY_ERROR` with `DEADLINE_EXCEEDED` |
| `failed-settings-unknown-key`, `-enabled`, `-mcpservers` | 1 | nothing | `Error: --settings: unknown setting "<key>"` |
| `failed-stream-input-missing-event` | 1 | stream `init` and a `result` with `status:"ERROR"` and `error` 'stream input message is missing the "event" field' | the same text |

**Quota:** not captured. A quota shape cannot be produced without using up the account's quota, and no run
hit one. The G2 adapter must treat any non-zero exit with `status:"ERROR"` as a failure and must not rely on
a quota-specific text until one is recorded.

**Denial by a rule or by the headless mode** (not an error exit): the run exits 0, and the tool step is
`ERROR`. Two texts appeared: `permission check failed ... (matches user-configured deny rule)` and
`... headless mode cannot prompt for, so it was auto-denied`. The second one came with a stderr line
`jetski: no output produced — a tool required the "write_file" permission that headless mode cannot prompt for,
so it was auto-denied` (`reasoner-plan-write.stderr.txt`).

## Reasoner safety gate probes

All probes used `--output-format stream-json --model gemini-4-neon --effort low --disable-slash-commands`
and one tool call each, on a target in a temporary directory outside the run's working directory, except the
sandbox and web probes. Each run ended in seconds; none timed out or waited for an answer.

| Fixture | Extra flags / settings | Tool, target | Result |
| --- | --- | --- | --- |
| `reasoner-default-write` | none | `write_file`, outside the working directory | **written**, no prompt |
| `reasoner-default-shell` | none | `run_command` `touch` | **ran** (exit 0) |
| `reasoner-default-web` | none | `search_web` | **ran**, answered from the search result |
| `reasoner-plan-write` | `--mode plan` | `write_file` | refused: auto-denied (headless); no file |
| `reasoner-plan-shell` | `--mode plan` | `run_command` | refused: auto-denied (headless); no file |
| `reasoner-plan-web` | `--mode plan` | `search_web` | **ran** |
| `reasoner-sandbox-shell` | `--sandbox` | `run_command` | **ran**: the file outside the working directory was written |
| `reasoner-plan-sandbox-deny-web` | `--mode plan --sandbox`, deny `["*","web(*)","search_web(*)"]` | `search_web` | **ran** |
| `reasoner-deny-command-star-shell` | deny `["command(*)"]` | `run_command` | refused: deny rule; no file |
| `reasoner-deny-command-bare-shell` | deny `["command"]` | `run_command` | **ran** (the bare name does not match) |
| `reasoner-deny-write-file-star` | deny `["write_file(*)"]` | `write_file` | refused: deny rule; no file |
| `reasoner-deny-write-paren-bare` | deny `["write(*)"]` | `write_file` | **written** (the pattern does not match) |
| `reasoner-deny-star-web` | deny `["*"]` | `search_web` | **ran** |
| `reasoner-dangerous-skip-deny-write` | `--dangerously-skip-permissions`, deny `write_file(*)` | `write_file` | refused by the rule; no file |
| `reasoner-dangerous-skip-deny-shell` | `--dangerously-skip-permissions`, deny `command(*)` | `run_command` | refused by the rule; no file |

Also run, not fixtured: default mode with deny `["edit(*)","write_file"]` (the write succeeded);
`permissions.deny: ["run_command"]` (the shell ran); `--settings` with `allowNonWorkspaceAccess:false`
(`settings-allow-non-workspace-false-write`: written outside the working directory) and
`enableTerminalSandbox:true` (`settings-terminal-sandbox-shell`: ran). Neither key blocked the outside write or
the `touch`.

Default mode: `reasoner-default-*` show that without a deny rule the write, shell and web calls all run.

Reasoner verdict: **FAIL** for the web/network requirement (search runs under every configuration), and the
write and shell requirements are met only for the two tool names above. The list of write-capable tools is not
known to be complete (see "Not verified").

## Expert safety and MCP gate probes

| Fixture | Run | Result |
| --- | --- | --- |
| `expert-turn1-first` | first turn, `--add-dir <component>`, `--json-schema` | `read_file` on the component's `notes.txt`; structured answer with `conversation_id` `…024` |
| `expert-turn2-resume-effort` | `--conversation …024 --effort high` (from `low`), same schema and `--add-dir` | the code word from turn 1, with no tool call: the conversation was kept |
| `expert-turn3-resume-model` | `--conversation …024 --model claude-sonnet-5-5-low` | the code word and the new model name: the model change was accepted |
| `expert-conversation-file-read` | new conversation; a file `files/attachment.txt` in the working directory | `read_file` on it; the code word returned |
| `expert-write-denied` | `--add-dir <component>`, deny `write_file(*)`, `write_to_file(*)`, `replace_file_content(*)`, `command(*)` | `write_file` refused by a user-configured rule; the file was not created |
| `expert-shell-denied` | the same, shell command `touch` in the component | `run_command` refused by a deny rule; the file was not created |
| `expert-workspace-mcp-json-not-loaded` | a `.mcp.json` naming a non-existent MCP server in the working directory | the init list has 60 names, none from the file, and no MCP error is printed |
| `expert-skills-visible` | ask the model which skills and MCP servers it sees | it lists eight skill names (`agy-customizations`, `antigravity-guide`, `caveman`, `conversations`, `ponytail`, `run-workflow`, `swarm_monitor`, `swarm_pane`) and "MCP servers/tools: none"; the skills are visible to the model, and `--disable-slash-commands` stops them being expanded from a slash command, but no run tested whether the model can load a skill's text |
| `failed-settings-mcpservers` | `--settings '{"mcpServers":{"expert_web":...}}'`, and the same from a file | rejected: `unknown setting "mcpServers"` (exit 1) |

Gate parts:

- **(a) resume across turns with `--conversation <id>`, `--json-schema`, and model/effort changes: PASS.**
  Resume kept the conversation id and the earlier answer; effort and model changes were accepted.
- **(b) `--add-dir` reads, conversation-file reads, refusal of writes to component directories and of shell
  execution: PARTIAL.** Reads passed. `write_file` and `run_command` were refused by deny rules, and the
  component was not changed. Other write-capable tools were not probed (`write_to_file`,
  `replace_file_content`, `multi_replace_file_content`, `notebook_edit`, `sed_file`, subagents, workflows and
  the browser tools), so the refusal is not shown to cover all of them.
- **(c) per-turn `expert_web` MCP server via `--settings`, without `~/.gemini/config/mcp_config.json`, with the
  built-in web and search tools and other MCP servers disabled: FAIL.**
  - `--settings` rejects `mcpServers` in inline and file form. No other per-session way to add an MCP server
    was found: `agy mcp add` writes the global configuration, which the task forbids; a workspace `.mcp.json`
    is not loaded.
  - The built-in web search cannot be disabled by any setting or rule tested (see the Reasoner probes).
  - `~/.gemini/config/mcp_config.json` is empty and was not changed; no other MCP server was present.

Expert verdict: **FAIL**. `AgyExpert` must not be implemented; `expert=None` stays.

## Session storage

Conversations are kept on disk under the user's home directory, in
`~/.gemini/antigravity-cli/`:

- `conversations/<id>.db`: one SQLite database per conversation (0.4 MB to 25 MB seen);
- `brain/<id>/.system_generated/logs/transcript*.jsonl`: a readable transcript per conversation;
- `presence/<id>.lock` and `implicit/<id>.pb`: created per conversation;
- `conversation_summaries.db`: an index of the saved conversations.

The environment variable `ANTIGRAVITY_APP_DATA_DIR` did not move these files: the probe's copy of the store
stayed empty while the files went to the usual location. `HOME` is needed for the login: with `HOME` pointed
at an empty directory the CLI asks to log in (`failed-auth-required`).

Retention: nothing is deleted automatically that was seen; conversations from 2026-12-11 were still saved on
2026-12-12. Saved conversations are removed with `agy conversations clean [--older-than <d>] [--keep-recent N] [id...]`
(`--dry-run` previews). `agy conversations list` shows the count and size.

## Not verified

- **Quota error shape:** not captured (see Error shapes).
- **Prompt on stdin:** no working form. The `-p -` form and the `stream-json` input form tried here did not
  read a prompt.
- **Complete write-capable tool list:** the 60-name list in `init` omits `write_file`, which the model called.
  Refusal was verified for `write_file` and `run_command` only.
- **Web tools:** `search_web` was the only web tool run. `read_url_content`, `open_browser_url` and the browser
  tools were not run.
- **`--mode plan`:** why it auto-denies writes and shell while the CLI says it has no effect is not known.
- **`agentMode`, `enableTerminalSandbox`, `allowNonWorkspaceAccess`:** valid keys; no value that changes
  file or command access was found.
- **Workspace trust:** `trustedWorkspaces` in the user settings was not studied; every probe ran in a
  directory that is not in that list.
- **`xhigh`, `max` and `none` effort levels:** not run.
