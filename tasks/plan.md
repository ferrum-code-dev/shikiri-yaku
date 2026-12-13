# Task plan

## Planned work: Google Antigravity CLI (agy) Expert adapter and `_expert-fs` (T-215)

G4 to G6 implement `AgyExpert` (Google Antigravity CLI as an Expert adapter in `shikiri-yaku`, keeping `sketcher=None`) by pairing the verified G1b workspace plugin and `PreToolUse` allowlist hook with a small read-only, scope-confined filesystem MCP server (`_expert-fs`) so `agy` can explore repositories without shell access.

This plan records the PO decisions resolving the G1b/T-213 blockers:
1. **Unoffered tools (`read_url_content`, `open_browser_url`, `browser_subagent`)**: accepted as not blocking. In `agy` 1.5.28 headless mode they are not declared to the model and cannot be called, and the strict `PreToolUse` allowlist hook denies every non-allowlisted tool by default if a future `agy` release exposes them.
2. **Hook-timeout fail-open residual risk**: accepted for `AgyExpert` on the same terms as `AgyRung`. Mitigate with: (a) a fast stdlib-only `PreToolUse` allowlist hook wrapped with a shell fallback emitting a JSON deny decision and exiting 0 on error; (b) `--settings` `permissions.deny` containing `["command(*)", "write_file(*)"]` so shell and file writes stay blocked even on hook timeout; (c) `--settings` `permissions.allow` containing ONLY the exact MCP tool targets for `expert_web` and `expert_fs` (never `--dangerously-skip-permissions`), so `edit_file` and any other MCP servers stay auto-denied by headless mode even on hook timeout. Document the residual timeout risk and `~/.gemini/antigravity-cli/` session/MCP descriptor storage in `README.md` and `docs/reference.md`.
3. **Repo exploration without shell (`list_dir`, `grep_search`, `find_by_name` are absent in `agy` headless)**: add a small, pure-Python, read-only, scope-confined FastMCP stdio server in `src/shikiri_yaku/adapters/expert_fs.py`, exposed as internal CLI command `shikiri-yaku _expert-fs <dir1> [<dir2> ...]` in `bootstrap.py` (following the exact pattern of `adapters/expert_web.py` and `_expert-web`, naming no agent in `bootstrap.py`, `common.py`, or `settings.py`).

### Rules for every task of this section

- Run the tasks in order, G4 to G6, each after the previous one is integrated. One task, one change.
- Follow `AGENTS.md` and `docs/design.md`. Do not edit `docs/design.md`; list any places where it is silent or differs in the report.
- `common.py`, `bootstrap.py`, and `settings.py` name no agent; `registry.py` names agents only by module; agent modules do not import each other (`tests/unit/test_agent_registry.py` must pass untouched).
- Never weaken import-linter contracts, never pass `--dangerously-skip-permissions`, and never modify `~/.gemini/config/mcp_config.json`.
- Unit tests run offline with fakes and captured redacted fixtures; never run `agy` or touch the network in unit tests. Only G6 runs live `agy` 1.5.28 smoke probes in isolated temporary directories and cleans up all probe conversations and temporary directories afterwards.
- Tick only your own line in `tasks/todo.md`. Run `uv run poe check` for code changes (and `git diff --check` for doc/fixture-only changes).

### G4. Add read-only, scope-confined filesystem MCP server (`_expert-fs`) (normal)

Add a pure-Python (no shell subprocesses), read-only, scope-confined FastMCP stdio server in `src/shikiri_yaku/adapters/expert_fs.py`, exposed as the internal CLI command `shikiri-yaku _expert-fs <dir1> [<dir2> ...]` in `src/shikiri_yaku/bootstrap.py` (mirroring `adapters/expert_web.py` and `_expert-web`, naming no agent in `bootstrap.py`, `common.py`, or `settings.py`).

`ExpertFs` confines every operation to the allowed root directories passed on argv (component scope directories plus the conversation directory). It resolves symlinks via `Path.resolve()` and refuses any target path (and skips/refuses symlinked entries) outside the allowed roots, including `..` traversal and symlink escapes. It exposes three MCP tools with bounded output governed by named constants or settings:
- `list_dir(path: str)`: list directory entries (names and dir/file markers) within allowed roots.
- `find_files(path: str, pattern: str = "*")`: find files matching a glob pattern within allowed roots (skipping `.git`, capped result count).
- `grep_search(path: str, query: str, glob: str | None = None)`: search UTF-8 text files (regex or substring, skipping binary files and `.git`, capped matches and line lengths) within allowed roots.

## Acceptance criteria
- `src/shikiri_yaku/adapters/expert_fs.py` implements pure-Python, read-only `list_dir`, `find_files`, and `grep_search` with bounded output (named constants or settings), `.git` and binary-file skipping, and `Path.resolve()` confinement to the allowed root directories.
- `src/shikiri_yaku/bootstrap.py` exposes `shikiri-yaku _expert-fs <dir1> [<dir2> ...]` over FastMCP stdio following the `_expert-web` pattern, naming no agent in `bootstrap.py`, `common.py`, or `settings.py`.
- `tests/unit/test_expert_fs.py` covers scope confinement across multiple allowed roots, `..` traversal refusal, symlink escape refusal (both target path and symlinked children), output bounds/caps, `.git` and binary skipping, and normal `list_dir`, `find_files`, and `grep_search` behavior without subprocesses or network calls.
- `tests/unit/test_agent_registry.py` and `uv run poe check` pass.

### G5. Implement `AgyExpert`, offline unit tests, and documentation (high)

After G4. Implement `AgyExpert(CliExpert)` in `src/shikiri_yaku/adapters/agents/agy.py` and update `AGENT = AgentAdapter(name="agy", reasoner=AgyRung, expert=AgyExpert)` (`sketcher=None`).

Per-turn setup in `request.directory` (cleaned up automatically when the conversation ends):
- Write `<request.directory>/.agents/plugins/expert-web/plugin.json` (`{"name": "expert-web"}`).
- Write `<request.directory>/.agents/plugins/expert-web/mcp_config.json` with two stdio servers:
  - `expert_web`: `{"command": WEB_COMMAND, "args": self._web_args(request)}` (exposing `web_fetch` as `expert-web_expert_web/web_fetch`).
  - `expert_fs`: `{"command": WEB_COMMAND, "args": ["_expert-fs", *scope_and_conv_dirs]}` (exposing `list_dir`, `find_files`, `grep_search` under `expert-web_expert_fs`).
- Write `<request.directory>/.agents/hook.py` and `<request.directory>/.agents/hooks.json` (`PreToolUse`, matcher `"*"`, stdlib-only script wrapped with the fail-closed shell fallback emitting a JSON deny decision and exiting 0 on error):
  - Allow `finish`.
  - Allow `read_file` (remembering `agy` reads `~/.gemini/antigravity-cli/mcp/expert-web_*/` descriptors before MCP calls).
  - Allow `call_mcp_tool` ONLY for `("expert-web_expert_web", "web_fetch")` and `("expert-web_expert_fs", "list_dir" | "find_files" | "grep_search")`.
  - Deny everything else (`search_web`, `run_command`, `write_file`, `edit_file`, `invoke_subagent`, `run_workflow`, other MCP servers/tools, etc.).

Fixed argv (prompt passed via `-p`, stdin empty, safe for concurrent conversations without mutable shared state on the rung):
`agy -p <prompt> --output-format json --model <model> [--effort <effort>] --disable-slash-commands --json-schema <schema_file> [--conversation <session>] [--add-dir <dir>...] --settings <settings_json>`
where `--settings` sets `permissions.deny` to `["command(*)", "write_file(*)"]` and `permissions.allow` to ONLY the four exact MCP targets (`mcp(expert-web_expert_web/web_fetch)`, `mcp(expert-web_expert_fs/list_dir)`, `mcp(expert-web_expert_fs/find_files)`, `mcp(expert-web_expert_fs/grep_search)`), never passing `--dangerously-skip-permissions`.

Parse the JSON envelope (`status == "SUCCESS"`, `conversation_id`, `structured_output`, `duration_seconds`, `usage`), validate `ExpertAnswer` / `AdminAnswer`, and validate session continuity in `_check_session`.

Update `tests/unit/test_composition.py` for the sorted Expert adapter list (`agy, claude, codex, muse`), add table-driven offline unit tests in `tests/unit/test_agy_expert.py`, and update `README.md` and `docs/reference.md` (without editing `docs/design.md`).

## Acceptance criteria
- `src/shikiri_yaku/adapters/agents/agy.py` implements `AgyExpert(CliExpert)` and exports `AGENT = AgentAdapter(name="agy", reasoner=AgyRung, expert=AgyExpert)` (`sketcher=None`), generating per-turn `.agents/plugins/expert-web/{plugin.json,mcp_config.json}` (`expert_web` and `expert_fs`), `.agents/{hook.py,hooks.json}` (strict allowlist with fail-closed shell fallback), concurrent-safe `-p <prompt>` argv with empty stdin, exact `--settings` `permissions.deny`/`permissions.allow` (never `--dangerously-skip-permissions`), envelope parsing, `ExpertAnswer`/`AdminAnswer` validation, and `_check_session` continuity checks.
- `tests/unit/test_agy_expert.py` provides table-driven offline tests covering first and resumed turn argv, effort override, per-turn plugin/hook file generation (including turn-2 `event_id` updates and hook script allow/deny decisions), `ExpertAnswer` and `AdminAnswer` validation, session validation/mismatch, scope and conversation-file checks, error/non-zero/timeout shapes, and ladder resume/handoff.
- `tests/unit/test_composition.py` is updated for the sorted Expert adapter list (`agy, claude, codex, muse`) and accepts `agy:<model>[:<effort>]` in `[expert].ladder`; `tests/unit/test_agent_registry.py` passes untouched.
- `README.md` and `docs/reference.md` document `agy` Expert support, effort support, `_expert-fs` read-only tools, hook-timeout fail-open residual risk, and `~/.gemini/antigravity-cli/` session and MCP descriptor storage; `docs/design.md` is unchanged.
- `uv run poe check` passes.

### G6. Run live `agy` 1.5.28 Expert smoke probe and record findings (normal)

After G5. Run a live smoke probe against real `agy` 1.5.28 in isolated temporary directories outside the repository (without modifying `~/.gemini/config/mcp_config.json`) exercising the implemented `AgyExpert` wiring with real `shikiri-yaku _expert-web` and `shikiri-yaku _expert-fs`.

Verify:
- Real `shikiri-yaku _expert-web` (`web_fetch` grant and ungranted refusal against a temporary journal) and `shikiri-yaku _expert-fs` (`list_dir`, `find_files`, `grep_search`) load via `<cwd>/.agents/plugins/expert-web/` and run through `permissions.allow` + the `PreToolUse` allowlist hook.
- Multi-turn `--conversation <id>` resume works when `mcp_config.json` is updated with a new `event_id` on turn 2.
- Valid `ExpertAnswer` JSON is returned while `search_web`, `run_command`, and `write_file` are denied.
- Record the redacted smoke-probe outcomes and updated Expert verdict in `tests/fixtures/agy/README.md` (and fix any live integration defect uncovered in `agy.py` or `expert_fs.py` with matching offline test coverage if needed).
- Stop all processes started during probing, remove all temporary probe directories, and delete every probe conversation by exact id with `agy conversations clean --yes <id>` before finishing.

## Acceptance criteria
- Live smoke probes against real `agy` 1.5.28 verify `shikiri-yaku _expert-web` (`web_fetch` grant/refusal) and `shikiri-yaku _expert-fs` (`list_dir`, `find_files`, `grep_search`) through the workspace plugin, `permissions.allow`, and `PreToolUse` allowlist hook without modifying `~/.gemini/config/mcp_config.json`.
- Live probes verify multi-turn `--conversation <id>` resume with an updated `event_id` on turn 2, valid `ExpertAnswer` structured JSON output, and denial of `search_web`, `run_command`, and `write_file`.
- `tests/fixtures/agy/README.md` records the redacted live smoke-probe results, date, `agy` version, and updated Expert verdict; `docs/design.md` is unchanged.
- All temporary probe directories are removed, started processes are stopped, and all probe conversations are cleaned up by exact id with `agy conversations clean --yes <id>`.
- `uv run poe check` passes (or `git diff --check` if only documentation/fixtures changed).

## Planned work: Google Antigravity CLI (agy) adapter (T-206, T-210)

G1 to G3 add Google Antigravity CLI (`agy`) as a Reasoner and, subject to its safety and MCP gate, an Expert agent adapter in `shikiri-yaku`, following the per-agent module architecture used by `claude`, `codex` and `muse`. No sketcher is added (`sketcher=None`).

G1 (T-207) failed both gates under `--settings mcpServers`, `.mcp.json`, `--mode plan`, `--sandbox`, and `permissions.deny` alone, which led to cancelling the original G2 (T-208) and G3 (T-209) tasks. T-210 supersedes those cancelled entries with G1b (probing Antigravity's native workspace `.agents/hooks.json` `PreToolUse` hooks, `.agents/plugins/<name>/` MCP configs, and `trustedWorkspaces`) followed by gated G2 and G3 tasks.

### Rules for every task of this section

- Run the tasks in order, G1b to G3, each after the previous one is integrated. One task, one change.
- Follow `AGENTS.md` and `docs/design.md`. Do not edit `docs/design.md`; list any places where it is silent or differs in the report.
- Fail closed: never weaken a safety boundary or pass an unverified flag. If the Reasoner or Expert safety/MCP gate cannot be satisfied by the installed `agy` CLI, stop or leave `expert=None` and document the exact verified limitation (or escalate if a design decision is needed).
- `common.py`, `bootstrap.py` and `settings.py` name no agent; `registry.py` names agents only by module; agent modules do not import each other (`tests/unit/test_agent_registry.py`).
- No new setting or journal migration is needed: `agy:<model>[:<effort>]` fits the existing ladder syntax, and `agy`-specific flags/constants live in `src/shikiri_yaku/adapters/agents/agy.py`.
- Unit tests run offline with fakes and captured redacted fixtures; never run `agy` or touch the network in unit tests.
- Tick only your own line in `tasks/todo.md`. Run `git diff --check` for doc/fixture-only changes and `uv run poe check` for code changes.

### G1. Probe `agy` CLI and capture fixtures (done in T-207)

Completed in T-207; redacted fixtures and initial FAIL verdicts are in `tests/fixtures/agy/README.md`.

### G1b. Probe `agy` workspace hooks and plugins and update fixtures (normal)

A follow-up spike with no production code. Probe Antigravity's native workspace customization mechanisms in `agy` 1.5.28 in isolated temporary directories outside the repository, without modifying `~/.gemini/config/mcp_config.json`, to test whether workspace `PreToolUse` hooks and workspace plugins satisfy the Reasoner and Expert gates.

Verify:
- Workspace `PreToolUse` hooks at `<cwd>/.agents/hooks.json` (`{"<hook-name>": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "..."}]}]}}`) receiving JSON on stdin (`toolCall.name`, `toolCall.args`) and outputting `{"decision": "deny", "reason": "..."}` or `{"decision": "allow"}` on stdout with exit code 0.
- Reasoner gate: a deny-all `PreToolUse` hook (using a trivial, reliable script/command, paired with `permissions.deny` for `command(*)` and `write_file(*)` as defense in depth) hard-blocks `search_web`, `read_file`, `write_file`, `edit_file`/`replace_file_content`, `run_command`, and subagent/workflow calls without hanging on interactive prompts, while still returning schema-constrained `BlockerAnswer` JSON. Also check whether `permissions.deny` alone can block `read_file(*)` or other tools.
- Expert gate: a workspace plugin at `<cwd>/.agents/plugins/expert-web/` (`plugin.json` with `{"name": "expert-web"}` and `mcp_config.json` with `{"mcpServers": {"expert_web": {"command": "shikiri-yaku", "args": [...]}}}`) loads the `expert_web` MCP server per-turn without modifying `~/.gemini/config/mcp_config.json`; a `PreToolUse` allowlist hook allows ONLY read-only file inspection tools (`read_file`/`view_file`/`list_dir`/`grep_search`/`find_by_name`, etc.) and the `expert_web` MCP tool while denying `search_web`, `read_url_content`, browser tools, `run_command`, write/edit tools, and subagents/workflows; and multi-turn `--conversation <id>` resume still works when `mcp_config.json` is updated with a new `event_id` on turn 2.
- Workspace trust and fail-open behavior: verify whether `--settings '{"trustedWorkspaces": ["<cwd>"]}'` is needed or affects hook/plugin loading in temporary/conversation directories, and probe a broken/non-zero hook command so fail-open behavior and any residual risk are documented honestly.

Stop any subprocesses started during probing, clean up probe conversations, and remove all temporary probe directories before finishing.

## Acceptance criteria
- Redacted fixtures and updated verdicts/documentation in `tests/fixtures/agy/README.md` are committed under `tests/fixtures/agy/`, recording the tested `agy` version, date, redactions, exact verified hook/plugin/settings shapes, `trustedWorkspaces` effect, broken-hook fail-open behavior and residual risk, and explicit pass/fail verdicts for both the Reasoner and Expert gates.
- The Reasoner gate is verified by real probes with `<cwd>/.agents/hooks.json` deny-all `PreToolUse` paired with `permissions.deny` (`command(*)`, `write_file(*)`), confirming `search_web`, `read_file`, `write_file`, `edit_file`/`replace_file_content`, `run_command`, and subagent/workflow calls are blocked without hanging while schema-constrained `BlockerAnswer` JSON still succeeds, and recording whether `permissions.deny` alone blocks `read_file(*)` or other tools.
- The Expert gate is verified by real probes with `<cwd>/.agents/plugins/expert-web/` (`plugin.json` + `mcp_config.json`) and a `PreToolUse` allowlist hook without modifying `~/.gemini/config/mcp_config.json`, confirming only read-only file inspection tools and `expert_web` are allowed while `search_web`, `read_url_content`, browser tools, `run_command`, write/edit tools, and subagents/workflows are denied, and confirming multi-turn `--conversation <id>` resume works when `mcp_config.json` is updated with a new `event_id` on turn 2.
- No production code changes, no files outside `tests/fixtures/agy/` and `tasks/todo.md` are modified, all temporary probe directories are removed and started processes stopped, and `git diff --check` passes.

### G2. Implement `agy` Reasoner rung (`AgyRung`) (normal, supersedes cancelled T-208)

After G1b. Start only if G1b's Reasoner safety gate in `tests/fixtures/agy/README.md` passed; otherwise fail closed and escalate. Implement `src/shikiri_yaku/adapters/agents/agy.py` exporting `AGENT = AgentAdapter(name="agy", reasoner=AgyRung, expert=None)` and register `agy` in `src/shikiri_yaku/adapters/agents/registry.py`. Use only flags, settings, hook files and stream/JSON shapes verified in `tests/fixtures/agy/README.md`.

`AgyRung(CliRung)` creates the per-call scratch `<cwd>/.agents/hooks.json` deny-all `PreToolUse` hook and verified `--settings` (including `permissions.deny` defense in depth and `trustedWorkspaces` if verified required), provides fixed argv (passing `--effort` when configured and omitting it otherwise, never passing unverified or unsafe flags), prompt delivery as verified in G1/G1b, schema-constrained `BlockerAnswer` parsing, `CallRecord` usage extraction, failure/non-zero exit reporting, and `agy --version` probe for `doctor`.

## Acceptance criteria
- `src/shikiri_yaku/adapters/agents/agy.py` implements `AgyRung` (creating the per-call scratch `.agents/hooks.json` and verified `--settings`) and exports `AGENT = AgentAdapter(name="agy", reasoner=AgyRung, expert=None)`, and `src/shikiri_yaku/adapters/agents/registry.py` registers `agy` by module only; `tests/unit/test_agent_registry.py` passes untouched.
- Table-driven offline tests in `tests/unit/test_agy_rung.py` fix the argument list (with and without effort, verified safety flags/settings present, forbidden unsafe flags absent), verify scratch `.agents/hooks.json` creation and content, and cover captured-fixture cases: valid `BlockerAnswer` with usage extraction, error/failed result, missing result, invalid schema, malformed/non-JSON output, non-zero exit, timeout, `agy --version` probe failure, and ladder fallback.
- `tests/unit/test_composition.py` is updated for the sorted Reasoner adapter list (`agy, claude, codex, muse`), and `agy:<model>` / `agy:<model>:<effort>` are accepted in `[reasoner].ladder`.
- `README.md` and `docs/reference.md` document `agy` as a Reasoner adapter, its effort support, `doctor` probe behavior, and its verified hook/permission defense-in-depth, fail-open and session-storage limits; `docs/design.md` is unchanged and any design gaps are noted in the report.
- `uv run poe check` passes.

### G3. Implement `agy` Expert rung (`AgyExpert`) (high, supersedes cancelled T-209)

After G2. Check G1b's `tests/fixtures/agy/README.md` verdict for the Expert safety and MCP gate.

If the Expert gate passed: add `AgyExpert(CliExpert)` to `src/shikiri_yaku/adapters/agents/agy.py` and update `AGENT` to `expert=AgyExpert` (`sketcher=None`). Implement per-turn `<cwd>/.agents/plugins/expert-web/` (`plugin.json` + `mcp_config.json` updated with the turn's `event_id` without modifying `~/.gemini/config/mcp_config.json`) and `<cwd>/.agents/hooks.json` allowlist (paired with verified `--settings` defense in depth and `trustedWorkspaces` if verified required), fixed argv for first and resumed turns (`--conversation <id>`), `--add-dir` scope, effort override, session tracking and validation, scope and conversation-file checks, `ExpertAnswer`/`AdminAnswer` validation, and `CallRecord` usage extraction.

If the Expert gate failed in G1b: fail closed, keep `expert=None` in `AGENT`, document the exact verified limitation in `README.md` and `docs/reference.md`, ensure `[expert].ladder` rejects `agy` cleanly, and escalate if a design decision is needed.

## Acceptance criteria
- If G1b's Expert safety and MCP gate passed: `AgyExpert` is implemented in `src/shikiri_yaku/adapters/agents/agy.py` and wired into `AGENT` with `sketcher=None`, using verified per-turn `.agents/plugins/expert-web/mcp_config.json` (without touching `~/.gemini/config/mcp_config.json`) and `.agents/hooks.json` allowlist; `tests/unit/test_agy_expert.py` has table-driven offline tests covering first and resumed turn argv, per-turn plugin/hook file generation including turn-2 `event_id` updates, `--add-dir` scope, effort override, session tracking/mismatch, `ExpertAnswer` and `AdminAnswer` validation, scope and conversation-file checks, `expert_web` MCP wiring and web-grant flow, failure/timeout cases, and ladder resume/handoff; `tests/unit/test_composition.py` is updated for the sorted Expert adapter list (`agy, claude, codex, muse`).
- If G1b's Expert safety and MCP gate failed: `AGENT` keeps `expert=None`, no safety boundary is weakened, a unit test confirms `agy` is rejected in `[expert].ladder`, and the exact verified limitation is documented in `README.md` and `docs/reference.md`.
- `README.md` and `docs/reference.md` accurately describe `agy` Expert support (or its Reasoner-only limitation), effort support, and verified hook/permission, fail-open, scope and session-storage limits; `docs/design.md` is unchanged and any design gaps are listed in the report.
- `tests/unit/test_agent_registry.py` and `uv run poe check` pass.

## Planned work: Replace a pull request's older message (T-203)

The PO reports that when Shikiru addresses issues in an open pull request and the task returns to waiting for its merge, a new review message for the same pull request appears and the older one stays with its buttons. The fix is scoped to the pull request URL, the identity the PO means by "the same PR", and the older review is replaced as E7 replaces a message: it is deleted, and only a refused deletion leaves it edited to the line that says it was replaced.

Read-only Shikiru history for T-216 confirms the reported re-announcement. Event 5887 opened `https://github.com/ferrum-code-dev/shikiru/pull/16` at 19:41:48Z; the history later records feedback starting, two `integration_blocked` escalations and retries, then event 5981 as `integration_conflict` (E-71), event 5982 as its retry resolution, and event 6007 opening the same URL again at 21:26:24Z. The second `pr_opened` follows the conflict retry; the prior feedback start is in the history, but the history does not attribute the re-announcement to feedback itself. Shikiru's task interface uses numeric event IDs (5887 and 6007); S-413 and S-421 use the Operator's signal-number format (`S41` in the design), so they are Operator journal rows. The configured Shikiri-yaku `stats` interface exposes aggregate figures only, so it does not provide a direct row-to-event mapping for those two numbers.

### T-203. Delete the older review message of a pull request (normal)

A `pr_opened` event closes the open review signals of the same project and URL, except the new signal, with no final line, so their copies are not edited. The new review message has no slot. The replacer deletes an actual review copy only when a later review signal has sent its `review:<signal number>` copy for the same project and URL in the same place. Older forwarded copies count when the review signal has recorded PR metadata. Reminder notices and other messages tied to either signal cannot replace a review copy or be replaced by one. The signal join covers copies sent before this change without a migration. The deletion is journaled before the call. An attempt cut short by a crash is tried again on the next start: a copy the platform already deleted is refused and kept as replaced. The first sync keeps only the newest announcement of each URL. The ordinary slots keep their rule: the same signal only.

Acceptance criteria:
* A `pr_opened` of a pull request closes its older open review and deletes its message; one live review message remains for that URL.
* The observed T-216 sequence (`pr_opened`, `integration_conflict`, retry, later same-URL `pr_opened`) closes and replaces the older review.
* A deletion the platform refuses edits the older message to "Replaced by a newer message" without buttons.
* A different pull request of the same task, the same URL in another project, and an ordinary slot of another signal are not replaced.
* Scheduling and delivering a reminder does not replace the review copy; a later same-URL review replaces only that copy and leaves the reminder in place.
* A copy sent before this change, with no slot, is replaced by the next announcement; two such duplicates are both replaced.
* A deletion cut short before or after the platform call is tried again after a restart and leaves one live copy.
* The first sync keeps only the newest announcement per URL; replaying an announcement changes nothing.
* A copy whose reminders were stopped is still replaced; a copy finished with a resolution is left to the copy editor.
* `docs/design.md` is unchanged; the design does not describe replacement (see the report).
* `uv run poe check` passes.

## Planned work: Keep a stopped macOS service stopped (T-202)

On macOS `service stop` ran `launchctl kill SIGTERM` and left the job loaded. The unit has `KeepAlive` with `SuccessfulExit` false, so launchd restarted a job whose last run failed. A stop sent between two runs found the job not running and reported it stopped, while launchd went on restarting it (observed 2026-11-28: exit status 1, a restart about every 10 seconds). Linux does not change.

### T-202. Keep a stopped macOS service stopped

`service stop` unloads the job with `launchctl bootout` and returns once the manager no longer has it, waiting at most the stop timeout. `service start` bootstraps a job that is not loaded and kickstarts a loaded one; `service restart` bootstraps a job that is not loaded and kickstarts a loaded one with `-k`. `service status` reports an installed unit whose job is not loaded as `stopped`, and the `not loaded` state goes. Whether a job is loaded is decided by `launchctl print`, as before. The unit's content does not change, and `launchctl disable` is not used.

## Acceptance criteria
- On macOS, `service stop` of an installed service runs `launchctl print`. If the manager holds the job, it runs `launchctl bootout gui/<uid>/<name>` and polls `launchctl print` until the job is gone; a job still loaded at the stop timeout fails, and the reason says so.
- A stop of an installed service whose job is not loaded succeeds without running `bootout`.
- Any other refusal of `bootout` is reported with the manager's reason, and no wait follows.
- On macOS, `service start` runs `launchctl bootstrap gui/<uid> <unit path>` when the job is not loaded and `launchctl kickstart gui/<uid>/<name>` (without `-k`) when it is loaded. It never replaces a running job.
- On macOS, `service restart` runs `launchctl bootstrap` when the job is not loaded and `launchctl kickstart -k` when it is loaded.
- `service status` reports an installed unit whose job is not loaded as `stopped`; `NOT_LOADED` and its mentions are gone.
- If `launchctl print` cannot run, start, stop and restart report its reason and run nothing else.
- Linux commands, the unit content, `service install` and `service uninstall` do not change.
- Tests are table-driven with the fake CommandRunner and clock; none runs `launchctl` or `systemctl`. README.md and the Service and Applying changes sections of `docs/reference.md` describe the new behaviour. `docs/design.md` is unchanged. `uv run poe check` passes.

## Planned work: Close the channel contract (T-201)

The review of F6–F11 found gaps: the inbound health scope is a Telegram name, some core names and comments still speak of one platform, and the deleter test checks only the fake. `docs/design.md`, section "Channel contract", is the design.

### T-201. Close the channel contract gaps

Derive the inbound health scope from the built channel's name, so Telegram keeps `telegram_inbound_batch`. Reword the named core docstrings in the contract's terms and rename `GoalCommand`'s `shared_group` to `shared_chat`. Replace the fake deleter test with one through the composed service: an owner's message that carries a secret is refused, its text is not kept, the deleter's refusal is final, and later messages are still served.

## Acceptance criteria
- The inbound health scope is the channel name and `_inbound_batch`; for Telegram it is `telegram_inbound_batch`, and the restart test checks the stored health signal has that reason.
- `app/expert_turns.py`, `app/commands.py`, `app/goal.py` and `journal/conversations.py` name no Bot API, `@bot`, shared group parameter or topic; setting, table, migration and user-facing texts are unchanged.
- A composed test sends an owner's secret through the service: the message is refused, its text is kept nowhere, the deleter is asked once and refuses, the refusal is not tried again, and a later `/help` is handled.
- No behavior change for Telegram, no setting, dependency or migration, `docs/design.md` unchanged; `uv run poe check` passes.

## Planned work: Channel contract (F6–F11)

The core is tied to one chat platform: the Expert builds group and topic addresses itself, ids are integers, platform limits sit in the core, and the channel adapter holds the secret screen. These tasks put one contract between the core and a channel, with no platform terms in it, so that a later channel is a new adapter. No new channel is built here. `docs/design.md`, section "Channel contract", is the design.

### Rules for every task of this section

- Run the tasks in order, F6 to F11, each after the previous one is integrated. One task, one change.
- The design describes the state after F11. A difference from it that a later task removes is neither a conflict to escalate nor work to do early.
- Behavior stays as it is, except where a task lists a change.
- No code for Slack, Discord or WhatsApp. No new setting, dependency or configuration change. Do not edit `docs/design.md`.
- Change a test only because the code it protects moved or its types changed. Never delete or weaken a stated guarantee.
- A migration is added, never edited. It does not drop or recreate a table that another table refers to: add a column, copy the values, drop the old column. No file under `journal/` names a platform.
- Offline tests cover the criteria; `uv run poe check` passes, or unrelated failures are reported with evidence. Use the ponytail skill.
- If a task cannot be done as written, or conflicts with the design, escalate. Do not change its scope.

### Terms

| Term | Meaning | Replaces in the core |
|---|---|---|
| channel | one connected chat platform | |
| place | where a message is; only the channel reads its id | chat, thread, destination |
| room | a place the channel opens for one Expert conversation, known by a room id | topic |
| inbox | what users send to the channel | updates |
| cursor | how far the inbox has been read | offset |
| key, id | the channel's id of an event; the journal's own number of it | update id |

### Contract after F11

```python
@dataclass(frozen=True)
class Place:
    channel: str
    id: str

@dataclass(frozen=True, kw_only=True)
class Received:                      # what the inbox returns
    key: str
    kind: InboundKind                # tap, reply, text, file, room_closed
    sender: str
    place: Place
    message_ref: str
    reply_to_ref: str | None = None
    text: str | None = None          # a command arrives as "/name[@instance] arguments"
    data: str | None = None
    file: FileRef | None = None

@dataclass(frozen=True, kw_only=True)
class Inbound(Received):             # what the journal returns
    id: int

@dataclass(frozen=True)
class Batch:
    cursor: str | None               # None: nothing was read
    events: tuple[Received, ...]

class Inbox(Protocol):
    async def fetch(self, cursor: str | None, wait_s: float) -> Batch: ...
    # Passing a batch's cursor back confirms that the batch is stored. Only then may the
    # channel acknowledge it to its platform; until then it delivers it again.

class Sender(Protocol):
    async def send(self, place: Place, message: Message) -> str: ...

class Editor(Protocol):
    async def edit(self, message_ref: str, message: Message) -> None: ...

class Deleter(Protocol):
    async def delete(self, message_ref: str) -> None: ...

class Downloads(Protocol):
    async def fetch(self, file_id: str) -> bytes: ...

class Places(Protocol):
    def for_signal(self, project: str, kind: Kind) -> Sequence[Place]: ...
    def component_of(self, place: Place) -> str | None: ...
    async def prepare(self) -> None: ...

class Rooms(Protocol):               # optional
    async def open(self, title: str) -> str: ...      # the room id
    def place(self, room: str) -> Place: ...
    def room_of(self, place: Place) -> str | None: ...
    async def rename(self, room: str, title: str) -> None: ...
    async def delete(self, room: str) -> None: ...
    def link(self, room: str) -> str | None: ...

class SharedChat(Protocol):          # optional: several instances in one chat
    def is_main(self, place: Place) -> bool: ...
    async def addressed(self, word: str) -> bool: ...
    async def command_label(self, command: str) -> str: ...

@dataclass(frozen=True)
class Channel:
    name: str
    inbox: Inbox
    sender: Sender
    editor: Editor
    deleter: Deleter
    downloads: Downloads
    places: Places
    check: ChannelCheck
    owners: frozenset[str]
    max_text: int
    max_file_bytes: int
    secrets: tuple[str, ...]
    rooms: Rooms | None = None
    shared: SharedChat | None = None
```

`Message` and `Button` do not change. `ChannelError` is tried again, `ChannelRefusedError` never, and `PlaceGoneError`, a kind of refusal, says the place no longer exists.

Every channel guarantees: a message reference is unique within the channel; a tap carries the place of the tapped message; the typed answer to a message with `expects_reply` arrives as a reply with its `reply_to_ref`; text of `max_text` characters and button data of 64 bytes are accepted; a message it cannot show whole, buttons included, is refused and never cut.

### F6. Move message policy out of the channel adapter

The adapter screens secrets, deletes a leaked copy and journals refused edits (`adapters/telegram.py`, `edit`, `_delete_copy`, `_refuse_secret`). Move that policy into the core, so that no adapter has to repeat it.

## Acceptance criteria
- The channel adapter does not use `Copies` and screens no secrets. Its send, edit and delete only talk to the platform and check the platform's own limits.
- `OutboxSender` refuses a message that carries a secret form before any channel call, with the form as the reason; the PO gets the same notice as today.
- `CopyEditor`: an edit that carries a secret form is not made; the sent copy is deleted, with the attempt and the notice journaled before the platform call, a failed deletion is not repeated, and the edit is given up. An edit the platform refuses is journaled on its copy, the PO is told, and the edit is given up.
- The notice about an interrupted admin command goes through the outbox, once per op and tagged with its conversation. Only `OutboxSender` calls send, so a failed delivery after a restart is tried again.
- `PlaceGoneError` replaces the comparison with `TOPIC_GONE_REASON`; the stored refusal reason is `place_gone`.

Complexity: normal.

### F7. Bundle the channel and inject its limits

Replace the `Channel` protocol with `Sender`, `Editor` and `Deleter`, rename `Updates` to `Inbox`, and add the `Channel` dataclass, without `rooms` and `shared`. Types of ids stay as they are: `owners` holds integers and the `places` field holds the `Destinations` port.

## Acceptance criteria
- Each consumer takes only the part it uses.
- `max_text` and `max_file_bytes` come from the channel. `MESSAGE_TEXT_LIMIT`, `CALLBACK_DATA_LIMIT` and `DOWNLOAD_LIMIT_BYTES` live in the adapter. The core, the extensions and the journal get the limits through constructors or arguments, and the file size notice is built from the limit.
- One function in `bootstrap.py` builds the channel from its settings section. The rest of the composition uses only the bundle: it builds and names no Telegram class outside that function, its transport factory and the topic repair commands, and takes secrets from the bundle without an `isinstance` check. Until F8 that function also hands over the Expert topic operations, and the composition still reads `group_id` and `shared_group`.
- The inbound health scope keeps its value, so an open health signal still closes after an upgrade.
- No migration and no configuration change.

Complexity: normal.

### F8. Rooms and shared chat

Add `Rooms` and `SharedChat` and give the bundle both as optional parts. Until F10 a place is today's `Destination`. The adapter provides `rooms` only with `group_id` and `shared` only with `shared_group`. The journal never stored the group of a conversation's topic, which is why a conversation keeps a room id and asks the channel for its place.

## Acceptance criteria
- No module of `app`, `domain` or `extensions` takes a group id or builds a destination from a group and a thread. A conversation keeps its room id as text; `ExpertTopics` and `TopicDeletion` are gone. No migration: the journal converts the stored thread number. The journal stops writing conversation rows into the `topics` table, after checking that nothing reads them.
- An event belongs to a conversation when `room_of` names its open room.
- Without `rooms`, `/expert` and `/admin` are refused as today.
- Shared chat behaves as today: a command in a place that is not main, not a component's and not an open room gets no reply; an unaddressed `/expert` or `/admin` in the main place offers the selection button, only to listed admins for `/admin`; one addressed to another instance is ignored; `/submit` for an unknown component gets no reply.
- Web and admin taps count only from the recorded message of that request or proposal.
- The notice about a refused room deletion goes to the Operator's own places.
- One `Inbound.command` property reads a command's name, instance and arguments, and replaces the separate parsing in `domain/inbound.py`, `commands.py`, `inbound_service.py`, `expert.py` and `expert_turns.py`.

Complexity: high.

### F9. Channel-neutral event identity

The inbox returns `Received` events with the platform's id as `key`, and an opaque cursor. The journal assigns each event its own id. `Inbound.update_id` becomes `Inbound.id`, and senders are text. Until F10 an event keeps `chat` and `thread` in place of `place`. Database column names may stay.

## Acceptance criteria
- `Inbox.fetch(cursor, wait_s)` and its documented confirmation rule match the contract.
- Ids come from a stored counter per channel: strictly increasing, never used again, also after a conversation is erased, and greater than every id the journal already holds and than the stored offset minus one.
- An event delivered again is not stored twice, including one stored before the upgrade.
- `sender` is text in the journal and in code; `bootstrap.py` converts configured owners and admins. Settings do not change, and old audit payloads are not rewritten.
- The Telegram cursor is the last update id plus one, and the stored offset is carried over.
- One test upgrades a journal of schema 28 that holds a pending inbound item, a pending Expert turn, an offered proposal, an admin op, a sent question and a stored offset: nothing is lost or handled twice, the old buttons work, and `PRAGMA foreign_key_check` is empty.
- The commit type is marked `!`.

Complexity: high.

### F10. One opaque place

`Place(channel, id)` replaces `Destination` and the `chat` and `thread` of an inbound event; the `Destinations` port becomes `Places`. Only the adapter reads a place id. The Telegram id is `<chat>`, or `<chat>/<thread>` inside a topic; the General topic is the chat alone.

## Acceptance criteria
- No module of `app`, `domain`, `extensions` or `ports` reads, splits or builds a place id.
- The migration turns stored chat and thread into the place of every message; keeps a notice unique per key, channel and place and a sent reference unique per channel and direction; gives conversations an origin place and a text room id; rewrites the destination inside stored submit ops; and renames the stored kind `topic_closed` to `room_closed`. The topic table of the Telegram adapter stays as it is.
- A sent copy is looked up by channel and message reference.
- Behavior change: a tap carries the place of the tapped message, so a reply to it appears where the button is. The adapter takes a tapped message's thread only when the platform marks it as a topic message, and General is no thread.
- One test upgrades a journal that holds messages in a private chat, in General, in a component topic and in a room, a pending message, a copy waiting for its final edit, a signal waiting for reminders, an open conversation and an unfinished submit op. Afterwards each pending message goes to the same chat and thread, taps resolve, reminders and replacements work, and ending the conversation removes all its rows.
- The commit type is marked `!`.

Complexity: high.

### F11. Neutral words and proof

## Acceptance criteria
- Texts the core sends speak of the conversation and its chat, not of topics or forum groups. The button of a new conversation reads *Open conversation*. The README and `docs/reference.md` match.
- No file under `app`, `domain`, `extensions` or in `ports.py` contains `topic`, `forum` or `update_id`; `tests/unit/test_channel_boundary.py` enforces it.
- A fake channel in the tests, with text ids that are not numbers, a limit of 2000 characters and a deleter that refuses messages it did not send, passes offline: a forwarded signal answered by a tap; an Expert conversation opened, continued, closed and erased; and a refused secret.
- A fake channel without `rooms` and `shared` refuses `/expert` and serves signals.

Complexity: normal.

### Before a release

Done by hand, after F11: the migrations are rehearsed on a copy of a real journal, and the PO checks on a real chat a signal with each button, a typed answer, `/status`, `/pending`, `/submit`, an Expert conversation with an attachment, a sketch, a proposal and `/close`, a web grant, an admin command, a message with a secret, and in a shared chat the Expert selection.

## Planned work: An ended conversation leaves no command replies (T-193)

A live instance kept both `expert:view` command replies after its topic was closed. Their keys end in a task number or in no number, not in the tap's update id, so the erase of the conversation missed them. The tap's inbound row is not linked to the conversation. `docs/design.md` says the rows of an ended conversation are deleted.

### T-193. Erase the reply keys of an ended conversation's messages

Fix it once in `Conversations.erase()`: before its messages are deleted, in the same transaction, it deletes the reply key of each message tagged with the conversation. A reply message's `notice_key` is its reply key, a colon and the part index. Leave inbound rows, settings, migrations and dependencies alone. Use the ponytail skill.

## Acceptance criteria
- Ending a conversation deletes every command reply whose messages are tagged with it, whatever the tap's update id, and its messages go with it.
- The reply keys of other conversations and of replies outside conversations stay.
- The inbound rows of button taps stay.
- One offline test shows these criteria; `uv run poe check` passes.

## Planned work: View the tasks of a proposal

In a live run on 2026-11-26 the PO could not read the proposed tasks before *Submit all*: the list shows component, title and file names, while the action message said that all task details were above. The PO approved the paragraph "View all" in `docs/design.md`.

### F5. Show the tasks of a proposal on request

Implement "View all", with the matching words of "Tasks", as one change. Use the ponytail skill. Reuse the existing proposal tap, outbox, secret screen and `split_reply`. No new setting, dependency or journal migration. Update the README and `docs/reference.md`.

## Acceptance criteria
- The action message of an offered proposal has *Submit all*, *Reject all* and *View all*, and no longer says that all task details are above. A decided or voided proposal has none of the three.
- *View all* sends the messages that "View all" describes: grouped by component, numbered as in the list, with each task's full text.
- A task longer than the channel's message limit continues in further messages, with no word lost.
- A secret form in any task sends no task and tells the PO. Texts are screened before they are split.
- A view submits nothing and leaves the proposal offered. Each tap sends the tasks again; the same tap handled twice does not.
- A tap counts only from the action message and an admitted sender; a proposal no longer offered is answered as for the other buttons.
- Offline tests cover these criteria; `uv run poe check` passes or unrelated failures are reported with evidence.

## Planned work: Expert file selection and sketch progress

A live run on 2026-11-26 showed two gaps in "Conversation files". *Submit all* named every conversation file in every task: of three files one was needed, and an outdated sketch contradicted the task text. A sketch took 64 to 70 seconds of a 120 second limit with nothing in the topic meanwhile. The PO approved the changed section in `docs/design.md`. The tasks run in order; each owns its matching checklist entry.

### F3. Name only the files a task needs

Implement "Tasks with files" of the section "Conversation files", with the matching lines of "Answer", "Tasks" and "What an agent may do", as one change. Use the ponytail skill. Reuse the existing answer check, proposal and file copy code. No new setting or journal migration. Update the README and `docs/reference.md`.

## Acceptance criteria
- Every Expert turn, first, resumed and after a provider switch, gets the names of the conversation's files, attachments and sketches.
- A task of an answer has `files`, which the agent schema requires. A name the conversation does not hold, a path included, makes the answer invalid as a component outside the scope does. Stored answers without `files` still load.
- The Expert is told to name only the files a task needs, and to say in the task text what each is for and what in it does not apply.
- The proposal message shows each task's file names under the task.
- *Submit all* copies only the named files, and each submitted text names the absolute copies of its own task's files, none for a task that names none. A failed copy or a missing named file submits nothing and tells the PO.
- Offline tests cover these criteria; `uv run poe check` passes or unrelated failures are reported with evidence.

### F4. Give sketches their own time limit and show progress

Implement the limit in "Sketches" and "Sketch progress" of the section "Conversation files", as one change, after F3. Use the ponytail skill. Reuse the outbox slot and the job that deletes replaced copies; no new deletion path and no journal migration. Update the README and `docs/reference.md`.

## Acceptance criteria
- `expert.sketch_timeout_s` defaults to 300 and limits the Codex sketch run; `expert.timeout_s` keeps limiting turns only.
- The progress message is sent after the answer and before the photo, only when Codex is about to run.
- The photo, a failed drawing, an unsaved picture and a photo Telegram refuses each end with the progress message deleted and, without a photo, a notice that says why. Earlier sketches and their notices stay.
- After a restart during a drawing, no progress message stays once the interrupted work has been handled again. A restart that does not draw again tells the PO and removes it.
- Ending the conversation during a drawing leaves no message and queues no photo.
- Offline tests cover these criteria; `uv run poe check` passes or unrelated failures are reported with evidence.

## Planned work: Expert conversation files (T-184)

Files serve two cases only: the PO attaches a file that a task needs, and the PO asks the Expert for a sketch. The first design (T-185) and its implementation (T-186) covered much more and were reverted; do not restore that code. The PO authorized replacing that design with the section "Conversation files" in `docs/design.md`. The following tasks run in order; each owns its matching checklist entry.

### F1. Resolve the file-transfer design

Obtain explicit authorization to update `docs/design.md` before editing it. Specify incoming and outgoing files, provider capabilities and a safe generation mechanism consistent with approval and host-command rules, file lifetime and cleanup, size and type limits, authorization, failures, journal and restart behavior, and secret screening with its limits. Escalate unresolved product or security decisions instead of inventing them.

## Acceptance criteria
- Explicit authorization for any design edit is obtained before editing `docs/design.md`; without it the conflict is reported and implementation remains blocked.
- The approved design describes both directions, confinement to Expert conversations, lifecycle, limits, authorization, failure notices, recovery, and outgoing sensitive-file and secret screening.
- The design states what secret detection cannot guarantee and preserves the existing approval and host-command safety rules.
- The documentation diff is reviewed and `git diff --check` passes.

### F2. Attach files to tasks and draw sketches

Implement the section "Conversation files" of `docs/design.md`, both cases, as one change. Use the ponytail skill. Reuse the existing turn, proposal, outbox and conversation cleanup flows. No new dependency, setting or journal migration is expected: the file of an inbound item fits its stored data, and a message body is stored as JSON. Telegram's limits are named constants. Update the README and test offline with fakes and Telegram fixtures.

Live checks were run outside Shikiru on 2026-11-25 (claude 2.1.332, codex-cli 0.171.0); do not repeat them in the task sandbox, which cannot reach the models.
- With the unchanged Expert adapter flags, Claude (`claude-sonnet-5-5`) and Codex (`gpt-6.1-terra`) read a text file and a PNG from the conversation's `files/` on first and resumed turns. Muse was not checked.
- In an empty directory, `codex exec --json --ignore-user-config --disable apps -c 'web_search="disabled"' -c 'sandbox_mode="read-only"' -c 'model_reasoning_effort="low"' --skip-git-repo-check -m gpt-6.1-terra`, with the description on stdin, exited 0. The `thread.started` event gave the thread id, and one PNG (`exec-*.png`, 2.6 MB) appeared in `~/.codex/generated_images/<thread id>/`.

## Acceptance criteria
- A photo or document an owner sends in an Expert topic is saved under the conversation's `files/`, and the turn's text holds the caption and the absolute path. A file name cannot leave that directory or take the name of an instruction file. A repeated update makes no second turn.
- A caption with a secret is refused and its file is not downloaded. A file above 20 MB gets a notice, a passing download failure is tried again, and files outside Expert topics or from other users are ignored. The bot token and the download URL that holds it are never logged or journaled.
- *Submit all* copies the conversation's files to `task_files/<proposal number>/`, and every submitted task names the absolute paths of the copies. A failed copy submits nothing and tells the PO. The end of the conversation removes its files and keeps the copies.
- An answer with `image` runs the fixed Codex command with the description only on stdin, and the PNG is moved into `files/` and sent to the topic as a photo. The thread id and the file are checked before use. A secret in the description, no Codex rung, a failed run, a missing picture or a refused photo gives a notice. Stored answers without `image` still load.
- The README describes both cases and their limits.
- Offline tests cover these criteria; `uv run poe check` passes or unrelated failures are reported with evidence.

## Planned work: Show why no Expert rung answered (T-183)

`LadderExpert` already collects each rung's failure reason, including cooling-down rungs, but
`ExpertTurns` stores only a generic reply. Include the bounded reasons in the topic reply, applying
the existing secret protection before the text is stored. Do not change ladder behavior, cooldowns,
the journal schema or turn state. Leave `docs/design.md` unchanged as required by `AGENTS.md`; its
Expert section describes only a generic failure notice, so report that difference.

### Acceptance criteria

- When all rungs fail, the topic message names each rung and its reason.
- Rung reasons retain their boundaries even when an error contains `; `. Each reason is capped and
  the complete message never exceeds its limit. Rungs are listed in order; when a long ladder cannot
  fit, the message says how many rungs were not shown. Detected or configured secrets are withheld
  before the reply is stored.
- A focused offline test uses fake failing rungs with long and separator-containing errors and
  checks that every rung remains represented.
- No ladder order, cooldown, journal schema or turn-state changes; `uv run poe check` passes.
- `docs/design.md` remains unchanged and the generic-message difference is reported.

## Planned work: Expert first answer fails (T-181)

Opening a topic with `/expert` or `/admin` shows "No Expert agent could answer." The answer schema sent to the Expert CLIs declares the planning flag of each task (added in T-178) but leaves it out of `required`, because pydantic omits fields with a default. Read-only evidence from the authorized ferrumcode instance (2026-11-18, sanitized) shows three separate failures, not one. Codex (`gpt-6.1-terra`) rejects that schema: its turns for conversations 24, 25 and 27 end with `required must include declared property "planning"`. This is the code defect, and the fix sends every declared property in `required`. Claude does not reject the schema: it answered with the same schema on 2026-11-17, and on 2026-11-18 its turns failed with "Login expired", an operational cause the owner fixes with `/login` as the service user. Muse (`muse-ember-1.0`, effort `max`) failed its turns with `model_failure`, which the tracing log does not explain. A read-only probe with the adapter's argv and the production answer schema (2026-11-18, 21:23 UTC) failed with `API error 429 ... Subscription quota exhausted. Your usage window resets at 2026-11-23T00:00:00Z (rate_limit_error)`. Muse also succeeded three times on 2026-11-18 (12:38 to 12:43 UTC), so the quota state is intermittent or per window; the 429 is observed, but it is not proven to be the cause of the 06:10 failures. The installed 0.8.1 package on the host predates the fix, so the running service still sends the unfixed schema. Every declared property is required in the schema sent to the agent; the answer model still accepts a task without the flag. The fix changes only the schema text and cannot by itself make `/expert` answer while Claude's login is expired or Muse's quota is exhausted. Out of scope: the ladder's silent failure reasons and the operational state of the configured CLIs on the host. Leave `docs/design.md` unchanged because `AGENTS.md` prohibits editing it.

## Acceptance criteria

- The schema sent to the Claude and Codex first turns (`--json-schema`, `--output-schema`) for `/expert` and `/admin` requires every declared property, including the nested task's planning flag.
- Stored and parsed answers still accept a task without the planning flag; answer and scope validation are unchanged.
- A focused offline test fails without the change and passes with it.
- `docs/design.md` remains unchanged; `uv run poe check` passes.

## Planned work: Submit Expert planning tasks to Shikiru (T-178)

An Expert task can be marked as a planning task. An unmarked task behaves exactly as today. The task list shown to the Product Owner marks planning tasks, and the existing Submit all and Reject all decision stays the single approval. On Submit all, a planning task is submitted in Shikiru's explicit plan mode with a request that tells Shikiru to plan the work and execute the plan by creating the follow-up tasks with their dependencies. Everything else about submitting stays unchanged: the order, the journal and recovery after a restart, no repeated submits, and the result lines per task. A planning marker does not bypass answer validation or the in-scope component check. Out of scope: the summary of Shikiru's decomposition in the topic, dependency links written by the Expert, and any change in Shikiru. Leave `docs/design.md` unchanged because `AGENTS.md` prohibits editing it; report that conflict.

## Acceptance criteria

- Expert tasks can carry a planning marker, while unmarked tasks retain their existing behavior; the Expert instructions distinguish complex work needing decomposition from clear, small changes.
- The Product Owner can recognize planning tasks in the proposal, with the existing Submit all and Reject all decision as the sole approval and no further approval for Shikiru's follow-up tasks.
- On Submit all, each planning task is submitted in Shikiru's explicit plan mode with a request to plan and execute the plan by creating dependent follow-up tasks; no Shikiru change is made.
- The Shikiru contract check submits a planning task to verify the explicit plan mode, and the supported minimum Shikiru version has that capability.
- Submission order, journal and restart recovery, prevention of repeated submits, and per-task result lines including task IDs remain intact.
- A planning marker does not bypass answer validation or the requirement that the component is in scope.
- Offline tests cover ordinary submission, planning-mode submission requesting execution, the marker in the task list, and restart recovery for a proposal containing a planning task, including a crash that interrupts the plan.
- `docs/design.md` remains unchanged under the repository rule and is reported as an outstanding documentation conflict.
- `uv run poe check` passes; unrelated failures are reported with evidence.

## Planned work: Telegram command rename (T-175)

Rename the three Telegram commands to `/pending`, `/expert` and `/submit`, with no aliases. Keep `/status`, `/help` and `/admin` unchanged. Preserve command behavior, including grouped pending questions and approvals, Expert selection in shared groups, component-scoped task submission, and pre-upgrade buttons and replies. Update the user documentation and document a coordinated command-menu migration for every bot in a shared group. Update the default menu and configured narrower or language-specific scopes, or remove overrides so they inherit. Leave `docs/design.md` unchanged because `AGENTS.md` prohibits editing it; report that conflict.

## Acceptance criteria

- The new commands retain their existing behavior in private chats, General and component topics; the former names are unknown commands with no aliases.
- Existing approval and Expert buttons continue to work after upgrade, and `/pending` groups only the items it actually re-shows.
- README.md and docs/reference.md describe the new commands; the reference documents setting the default Telegram menu and checking all configured overrides, including shared-group coordination.
- The release notes mark the rename as breaking. `docs/design.md` remains unchanged under the repository rule and is reported as an outstanding documentation conflict.
- `uv run poe check` passes for code changes; documentation-only changes pass `git diff --check`.

## Planned work: Expert task proposal settle (T-165)

### E1. Stop the false refusal notice after a proposal settles

## Acceptance criteria

- Settling a submitted or rejected proposal queues no final edit for its answer message; its action message still gets its final edit.
- The crash-on-restart tests in tests/unit/test_expert_proposals.py still pass; uv run poe check passes.

### E2. Show how many proposed tasks were submitted

## Acceptance criteria

- A submitted proposal's action message reads 'Submitted: N of M tasks.' with N the confirmed tasks; the too-long anchor reads the same line ending '; results follow.'. Rejected, superseded and interrupted lines are unchanged.
- Offline tests cover all tasks confirmed and a partial case with one failed or unknown task, checking the count only; docs/reference.md describes the line; uv run poe check passes.

## Planned work: opt-in admin mode (T-161)

### A1. Document the admin command exception

Update docs/design.md first: define the opt-in admin mode and its deliberate exception allowing a read-only Expert to suggest command text, an admin to approve exactly what is displayed, and code to execute it. The request explicitly authorizes this design edit despite the general AGENTS.md prohibition. Define authorization, display, expiry, execution limits, journaling, secret handling, conversation lifetime and uncertain-restart behavior from the request; retain the fixed-recipe rule for existing host actions. Tick only A1.

## Acceptance criteria

- The design describes the model-suggested command exception, exact human approval and code execution, while retaining existing fixed-recipe rules for other host actions.
- The design specifies the requested opt-in authorization, full display, one-use expiry, execution limits, audit, secret handling, idle expiry and uncertain restart behavior.
- The documentation diff is reviewed and git diff --check passes.

### A2. Open opt-in admin conversations

After A1, add separate admin-list configuration and admin conversations using the existing Expert providers and read-only tool restrictions. Keep command execution unavailable in this task; finish the approval path in A3. Document configuration and usage. Tick only A2.

## Acceptance criteria

- Without a configured admin list /admin is unavailable; only listed admins can open and participate in admin conversations, including in shared groups and across duplicate updates.
- Admin conversations use each configured Expert provider with unchanged read-only tool restrictions, warn that chat is not private, and end after a short configurable idle period.
- The Expert can return a schema-validated optional command and short reason in admin mode, but no command can execute or be approved in this task.
- Existing non-admin Expert conversations and owner commands retain their behavior; offline tests cover authorization, providers, expiry and duplicate delivery.
- uv run poe check passes; unrelated failures are reported with evidence.

### A3. Propose, show, approve or decline admin commands

After A2. The Operator's design for admin mode was reduced after a first attempt at A3 grew a sudo attestation, replay of notices and delivery-time expiry that the request never asked for. Read the Admin mode section of docs/design.md as the whole contract and add nothing beyond it. Keep the code small: reuse the existing op, outbox, callback and Expert-turn paths instead of adding a module per concern. Do not run anything in this task. Tick only A3.

## Acceptance criteria

- A proposed command and reason are journaled as an `admin` op in state `intended` before the message is sent, and shown in full as model-written with Run and Decline; a proposal with a known secret, a character that cannot be shown exactly or a size that does not fit one message is refused without keeping its text, and the Expert gets a turn saying so.
- Only a Run tap from a listed admin on an `intended` op of an open conversation, within `admin.approval_expiry_min` of journaling, moves it to `approved` in one conditional change; non-admin owners, duplicate taps, duplicate updates and expired taps change nothing and get the reason.
- A new proposal voids the pending one and edits its message; an unapproved one expires and loses its buttons; Decline ends the op `declined` and gives the Expert a turn saying so.
- Approval, decline, expiry and voiding are journaled with the approver and update id; nothing executes in this task.
- Offline tests cover authorization, the conditional approval under duplicate delivery, expiry, voiding and decline using fakes; uv run poe check passes; unrelated failures are reported with evidence.

### A4. Run approved admin commands

After A3. Implement Execution, Secrets and Restart of the Admin mode section of docs/design.md. Use the existing process runner and host lock. Do not add a sudo check, an attestation or any policy gate: `sudo` is reported only by doctor in A5. Tick only A4.

## Acceptance criteria

- An approved op moves to `issued` and is recorded before the stored text runs once as `<shell> -l -c <text>` in the instance directory, outside every repository, under the host lock, with a closed stdin and no terminal; one approval never produces a second run.
- After `admin.command_timeout_s` the whole process group is killed and the op ends `failed`; output beyond `admin.output_max_bytes` is dropped and the record says so; the exit code, duration and cut flag are recorded and the op ends `confirmed` or `failed`.
- Secret values loaded at start are hidden from the output before it is written, posted or given to the Expert; the raw output is never journaled.
- The tail of the output is posted in the topic and becomes the next Expert turn.
- After a restart an `approved` op that never issued becomes `void`, an `issued` op with no result becomes `unknown` and is never run again, and the admin is told once to check the host.
- Offline tests use fakes and harmless commands through `CommandRunner` and cover one run per approval, the timeout kill, the output cut, secret hiding, concurrency under the lock, and void and unknown after a restart; uv run poe check passes; unrelated failures are reported with evidence.

### A4a. Show the result status of an admin command

After A4. The Admin mode design says the exit code is part of the result and that the output becomes the next Expert turn, but A4 posts only the raw output tail, so a failure, a timeout or a cut reads like a clean run. Add one status line in front of the output, in both the topic notice and the Expert turn, built in `AdminExecutor.execute`: the exit code and duration, a timeout when the process group was killed, and whether the output was cut. Remove the second execution path in `ExpertProposals.admin_tap`: `ExpertTurns` passes the run callable and owns the executor. Do not change execution, approval, recovery or the journal schema. Tick only A4a.

## Acceptance criteria

- The posted result and the Expert turn each begin with a status line that carries the exit code, the duration, a timeout when killed, and the cut flag; the output tail follows and the whole text fits one message.
- `admin_tap` has one execution path and `ExpertProposals` has no `admin_executor` attribute.
- Offline tests, table-driven over clean exit, non-zero exit, timeout and cut output, check that the exit code, the timeout and the cut reach both the notice and the Expert turn, without asserting the exact wording; existing admin tests still pass.
- docs/reference.md mentions the status line in one sentence; uv run poe check passes; unrelated failures are reported with evidence.

### A5. Report passwordless sudo in doctor

After A4. Add one check to `doctor` that runs `sudo -n true` through `CommandRunner` and fails when it succeeds, naming that an approved admin command would run as root. Run only when `[admin]` is configured. It does not change admin behavior. Document the check in docs/reference.md and the README admin note, including that whether the service user may use `sudo` is host configuration. Tick only A5.

## Acceptance criteria

- With `[admin]` configured, doctor reports an *admin sudo* check that passes when `sudo -n true` fails or sudo is absent and fails when it succeeds, in both text and JSON output; without `[admin]` no check is added.
- Run, approval and execution do not read the result of the check.
- Offline tests use a fake runner for the three outcomes; no test runs `sudo`; uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: closed Expert replies (T-158)

### X5a. Close the `/ask` reply when its conversation ends (normal)

After X5 and X3a. When a conversation ends, the reply to its `/ask` (the *Open topic* message, or
the selection reply of a shared group) changes its text to `Conversation closed <date and time>` and
loses its button, so the chat no longer offers a topic that is gone. The reply is edited through the journal's final edits, so a
retry or a restart finishes the edit. The conversation's rows are erased only after that edit is
confirmed or given up. The closing time is fixed when the conversation starts to end; a retried
ending keeps it. docs/design.md is silent on the reply after an ending; this plan does not edit it.

## Acceptance criteria

- Each ending (topic closed, `/close`, expiry, a send to a gone topic) changes the `/ask` reply of
  that conversation, and only that one, to the closed text with no button; the reply of the other
  conversation is untouched. Table-driven over the
  endings and both reply kinds.
- The closed time is the time the conversation ended, and a deletion retried later keeps it.
- The ending state and its time are durable together; recovery after that write but before the reply
  edit uses the first time.
- Closing associates a shared-group selection reply even if the process stopped after the topic was
  opened but before that reply was tagged; the rows remain until its edit is confirmed or given up.
- The conversation's rows are not erased before the reply edit is confirmed or given up, and are
  erased after it.
- An edit overtaken by a newer final state of the same copy is not confirmed or given up by its own
  result; the newer state is sent next.
- uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: T-155 risk follow-up

### X3c. Resolve the reported shared-group selection risks (high)

The request refers to risks from T-155, but its commit and X3b tracker entry do not record
those risks. Obtain the T-155 report through the available Shikiru interface; do not infer its
contents from the feature. Verify each reported risk against the current code before changing it.
If the report is unavailable, consult the Leader for the risk details. If it identifies multiple
independent changes, consult the Leader to split them into separate tasks before implementation.
Keep the existing owner authorization, idempotency and recovery guarantees; do not edit the design.
Tick only X3c in tasks/todo.md.

## Acceptance criteria

- Each risk reported for T-155 is identified from its report and checked against the current workspace, with evidence for any already resolved or unresolvable risk.
- Each remaining risk within the task's scope is resolved and protected by behavior-focused offline verification.
- Shared-group selection preserves owner authorization and does not duplicate topics or turns across retries and restarts.
- uv run poe check passes; unrelated failures are reported with evidence.

## Current work: T-153 MCP doctor output

Fix the routine MCP request filter for the server's Rich two-line format (header with
`server.py:733`, request type on its own indented line). Doctor keeps its check lines and
summary in the Shikiru doctor style, names each failed check with a human-readable cause and
exits unsuccessfully, and keeps text/JSON reports usable without extraneous logging. Add
offline regression coverage using a harmless local MCP server. Run `uv run poe check`
before completion.

## Historical work: release documentation cleanup

This section replaces the T-81 parent request with R1 to R9, executed in order. R1 to R8 are
done, and R9 closes the cleanup. Entries keep their original wording, except that R9 removes
references to numbered design sections. An entry that names a deleted path (docs/plan.md and
tasks/reasoner-spike.md, removed in R8) describes the change that removed it.
The explicit request authorizes editing docs/design.md for this cleanup despite AGENTS.md's
general restriction. This plan does not authorize runtime changes or implementing old unchecked tasks.
README is the user guide; docs/design.md describes purpose and architecture.
Shared acceptance: uv run poe check passes before completion; unrelated pinned-dependency or gate failures are reported with evidence rather than worked around. Each task ticks only its own R-line in tasks/todo.md except the explicit historical-reference cleanup assigned to R8/R9. No production behavior changes, host package installs, real secrets, live Telegram/agent calls or host/service mutation. Read and write only this worktree; the external Shikiru comparison checkout remains out of scope.

Preserve useful existing
text instead of expanding scope. No documented commit-message convention was found; use
Conventional Commits. The implementation is the factual source when old prose differs.

### R1. Document installation and instance configuration (normal)

Expand README.md with prerequisites, a source-based installation path, first-run setup, a minimal valid config.toml, and a concise reference for supported configuration sections and settings. Cover Telegram bot/token/owner setup, optional forum groups and Reasoner ladders. Read settings.py, pyproject.toml, bootstrap.py, adapter contracts and tests; do not assume the old design is current. Replace the obsolete design-stage status. Leave daily operation to R2.

## Acceptance criteria

- README.md gives an installation and first-run sequence for the existing Python 3.14 package, Shikiru prerequisite, instance directory, protected token file, doctor and foreground run, without claiming an unverified package release exists.
- The documented TOML parses with load_settings using a temporary fake token and local paths; required keys, optional settings/defaults, local-only components, owner IDs, forum prerequisites and Reasoner syntax match the implementation.
- Only README.md and this task's checklist entry change; no host setup, live service, network probe or real secret is used for verification.
- uv run poe check passes; unrelated failures are reported with evidence.

### R2. Document daily operation and recovery (normal)

Complete README.md as the user guide. Preserve and correct existing CLI/JSON and topic guidance; add chat commands, answering and approvals, reminders, service activation/stopping/log inspection, diagnostics, restart behavior, state/output locations, practical limits, and a short contributor validation section. Base examples on cli.py, service.py, app commands and tests, not on historical plans. Link to retained fixture/drill guidance for contributor-only details.

## Acceptance criteria

- README.md covers current global option placement, CLI verbs and JSON output, /status, /open, /help and /goal in private chats and topics, confirmation/Details/Stop reminders behavior and exact-command install approval.
- Service instructions distinguish writing a unit from activating it and cover macOS launchd and Linux user systemd; topic adoption/forgetting, duplicate-topic risk, doctor, logs, configuration changes and uncertain restart recovery match current code.
- README.md states the current safety and operational limits, including data sent to Telegram, authorized owners, optional-model behavior, supported install recipes, uncertain goal submissions and clean-stop timing, without speculative roadmap promises.
- uv run poe check passes; unrelated failures are reported with evidence.

### R3. Clean core contract and journal references (normal)

Remove obsolete numbered design and historical-task citations from src/shikiri_yaku/domain/, ports.py and journal/. Retain useful explanations of invariants, recovery, identities and approval safety as self-contained contract documentation. In particular remove claims that Informed/Notified are absent from the design. Limit the diff to comments and docstrings; journal SQL and migration definitions must stay byte-for-byte unchanged.

## Acceptance criteria

- Domain, ports and journal documentation contains no obsolete design section numbers or historical task citations and still explains relevant safety/recovery invariants.
- Python syntax trees excluding docstrings are unchanged in edited files; SQL, migration data, stored identities, public interfaces and other runtime literals are unchanged.
- The comment rule remains satisfied without removing a useful why-comment merely to satisfy a search.
- uv run poe check passes; unrelated failures are reported with evidence.

### R4. Clean application and adapter references (normal)

Remove obsolete numbered design and historical-task citations from src/shikiri_yaku/app/, extensions/, adapters/ and top-level package modules other than ports.py. Preserve useful behavior and trust-boundary explanations as self-contained comments/docstrings. This is documentation-only cleanup, including Reasoner and install constraints, not an opportunity to change implementation.

## Acceptance criteria

- The scoped source files contain no obsolete design section or historical-task citations; retained comments explain the actual behavior without assuming removed prose.
- Python syntax trees excluding docstrings are unchanged, including prompts, command recipes, error text, settings, composition, imports and public interfaces.
- Any behavior mismatch discovered while editing is reported rather than fixed in production code.
- uv run poe check passes; unrelated failures are reported with evidence.

### R5. Clean test script and gate references (normal)

Clean stale design/phase citations in tests/, scripts/ and pyproject.toml. Preserve behavior-focused test descriptions, script usage/provenance and all assertions/fixtures. Gate diagnostic descriptions and import-contract display names may lose old section citations, but their enforcement must not change. Do not change the contract script's submitted task text merely because it mentions a tracker: that is executable behavior.

## Acceptance criteria

- Tests, scripts and gate descriptions no longer cite obsolete design section numbers or historical build phases; behavior explanations, fixture provenance and human-run script instructions remain useful.
- Test assertions, fixture payloads, executable statements, test collection and script arguments are unchanged; any test-name adjustment updates retained drill mappings in the same change.
- pyproject.toml changes only comments and human-readable gate/contract descriptions; dependencies, banned APIs, ignores, contract boundaries and gate commands retain the same enforcement.
- uv run poe check passes; unrelated failures are reported with evidence.

### R6. Remove migrated operational detail from the design (normal)

After README guides and reference cleanup land, prune the old design in a bounded first pass. Remove the user configuration/instance instructions and detailed operational specifications now documented in README, principally the old numbered sections covering those topics. Keep a short architectural description of signals, classification, outcomes and channel ports where needed; remove or repair internal links affected by this pass. Preserve the architecture diagram and safety principles for the final pass.

## Acceptance criteria

- The old configuration example, user message/button walkthroughs, recipe/tutorial details and long signal/rule/handler operational tables are removed from docs/design.md, with user-facing guidance available in README.md.
- The intermediate design still explains the signal-to-handler/channel flow, fallback, typed outcomes and approval boundary, and has no broken internal links caused by this pruning.
- Only documentation and this task's checklist entry change; missing or contradictory old-design details are resolved from implementation or explicitly reported.
- uv run poe check passes; unrelated failures are reported with evidence.

### R7. Finish the concise purpose and architecture document (normal)

Finish simplifying docs/design.md after the operational pruning. Keep the purpose, current processing flow/diagram, module and dependency boundaries, composition/extension registration, journal-before-effect and observation-based recovery, model trust boundary and owner approval. Remove speculative extension/candidate lists, scenarios, estimates/build staging, stale status claims and duplicated user guides. Retain useful engineering constraints, preferably by reusing concise existing passages and linking to AGENTS.md/README rather than stylistic rewrites. Use stable descriptive headings.

## Acceptance criteria

- docs/design.md is a concise description of the implemented purpose and architecture, including source/classifier/router/scheduler/handler/reply/channel roles, SQLite recovery and registration in bootstrap.
- The final design contains no speculative roadmap, implementation staging, no-code claim, duplicated user setup guide or stale numbered cross-reference; retained internal links resolve.
- Architecture descriptions match the current ports, outcomes and composition, and preserve the approval and stored-argument guarantees without introducing new requirements or behavior.
- uv run poe check passes; unrelated failures are reported with evidence.

### R8. Retire obsolete planning artifacts and contributor citations (normal)

Delete docs/plan.md and the one-off tasks/reasoner-spike.md after moving any still-useful operational constraints into README or existing self-contained adapter comments. Update AGENTS.md to remove obsolete status, old section citations and the deleted effort-plan pointer while preserving architecture, safety, gate and task-sizing rules. Keep tasks/drills.md as a contributor validation map; remove obsolete section/NEW/build-phase framing, retain human drills and fixture provenance. Update only the obsolete spike link on its historical todo line, with that out-of-task-line adjustment recorded in the report.

## Acceptance criteria

- docs/plan.md and tasks/reasoner-spike.md are removed; useful current Reasoner constraints, contributor validation instructions and fixture provenance are retained in appropriate existing documentation.
- AGENTS.md accurately points to the concise architecture, README and active trackers without weakening gate, dependency, safety or task-size instructions.
- The drill map and fixture READMEs have no broken references to deleted files or removed design sections; human-only checks remain explicitly outside the offline gate.
- uv run poe check passes; unrelated failures are reported with evidence.

### R9. Clean historical tracker references and verify documentation (normal)

Finish tracker hygiene after all documentation changes. Keep the existing implementation records and their completion states, but mark them historical, remove obsolete docs/plan.md/Reasoner-spike pointers and numbered-design dependencies, and trim the stale future-phase outline. Do not complete unrelated unchecked tasks or delete active release entries. This is a bounded reference edit to existing records, not a rewrite of the 1700-line history. Audit all retained Markdown local links/anchors, stale design citations, source AST differences and gate configuration differences for the full release cleanup; repair documentation references within scope.

## Acceptance criteria

- tasks/plan.md and tasks/todo.md retain all active release entries and historical completion states, clearly separate current work from historical implementation records, and no longer depend on deleted artifacts or obsolete design section numbers.
- A repository-wide audit finds no broken retained local Markdown links/anchors or obsolete numbered-design citations in maintained docs, source, tests, scripts or gate descriptions; intentional runtime tracker text and historical records are distinguished from documentation dependencies.
- Final diff review confirms production behavior, prompts, public interfaces, SQL/migrations, dependencies, assertions and gate enforcement are unchanged, and reports any unresolved mismatch or unavailable live verification.
- uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: README readability

R10 and R11 replace T-126. They keep README.md as the complete user guide while making its
existing instructions easier to scan. They change documentation only. Preserve factual behavior,
commands, settings, safety limits and recovery steps; use the implementation as the source when
prose is unclear. Use the concise structure of the Shikiru README as a reference, not content to
copy. Each task changes only its own checklist entry in tasks/todo.md and runs `uv run poe check`.

### R10. Condense setup and reference guidance (normal)

Restructure the introduction, installation, first-run, configuration reference, command-line and
chat-command sections of README.md. Replace long prose with short paragraphs, lists and compact
tables where they improve scanning. Preserve every supported prerequisite, command form, setting,
default, Telegram requirement and Reasoner instruction. Do not alter implementation, examples'
meaning or operational claims. Leave message handling, service
operation, recovery, limits and contributor guidance to R11.

## Acceptance criteria

- README.md presents the product purpose, prerequisites, installation, instance creation, configuration, command line and chat commands in concise, scannable sections without omitting supported instructions.
- All documented TOML keys, defaults, command syntax, Telegram requirements and Reasoner ladder syntax remain consistent with the implementation.
- The change is limited to README.md, docs/reference.md (where T-129 moved the full reference detail) and this task's checklist entry; production code, tests, package metadata and service state are unchanged.
- uv run poe check passes; unrelated failures are reported with evidence.

### R11. Condense operations, recovery and safety guidance (normal)

After R10, restructure the remaining README.md sections covering questions, approvals, automatic
actions, service operation, applying changes, diagnostics, topic recovery, local state, limits and
contributor validation. Use concise prose, lists and tables while retaining every actionable
instruction and safety boundary. Recheck the whole README for consistent navigation and retained
links. Do not alter runtime behavior or perform live service, network or secret operations.

## Acceptance criteria

- README.md presents approvals, automatic actions, service operation, recovery, local state, limits and contributor validation in concise, scannable sections without omitting essential instructions.
- Documented safety and recovery behavior remains accurate, including owner authorization, exact-command install approval, topic repair, uncertain goal handling and clean-stop behavior.
- The complete README has valid retained local Markdown links and headings, and uses the Shikiru README only as a readability reference.
- The change is limited to README.md, docs/reference.md (where T-129 moved the full reference detail) and this task's checklist entry; production code, tests, package metadata and service state are unchanged.
- uv run poe check passes; unrelated failures are reported with evidence.


## Planned work: service command group

S1 to S5 move the service commands into a `service` command group, in order. S1 renames, S2 adds
start and stop, S3 makes install start the service, S4 adds status, S5 adds uninstall. A change has no size limit; each task is one
coherent change with its own commit.

Shared constraints:

- The old top-level install command (the hyphenated one) and the old top-level restart command are
  removed without aliases. Afterwards no tracked file mentions them, including this file and
  tasks/todo.md, whose historical records S1 rewords. Audit with patterns that do not match
  themselves: `install[-_]service` and `yaku[ ]restart`, and look for the old restart verb used as
  a bare subcommand in tests and scripts.
- The explicit request authorizes editing docs/design.md for these command names, despite
  AGENTS.md's general restriction. Nothing else in the design changes.
- Tests use a fake CommandRunner. None runs launchctl or systemctl, installs a package, runs sudo or
  touches the host. A check on a real macOS and a real Linux host is the owner's; the report says
  it was not run.
- Each task ticks only its own S-line in tasks/todo.md and runs `uv run poe check`.

### S1. Group the service commands under `service` (normal)

Add a `service` command group with `install` and `restart`. Remove the old top-level install and
restart commands, with no aliases. Both keep their behavior, global options (`--product`, `--home`,
`--json`), output, JSON shape and exit codes; only the command path changes to
`shikiri-yaku service install` and `shikiri-yaku service restart`. Rename the functions, tests and
other identifiers that carry the old command names. Update every reference: README.md,
docs/reference.md, docs/design.md (the module list and the paragraph on installing and updating),
help text, messages the program prints, tests, scripts and CI. Reword the historical records in
tasks/plan.md and tasks/todo.md that name the old commands, in neutral words, without changing their
meaning or completion states. The commit type ends with `!` because it removes commands.

## Acceptance criteria

- `shikiri-yaku service install` and `shikiri-yaku service restart` behave as the old commands did.
  The old commands are unknown commands (usage error), with no alias.
- `shikiri-yaku --help` lists `service`, and `shikiri-yaku service --help` lists `install` and
  `restart`.
- A search of all tracked files with the audit patterns of the shared constraints finds nothing, and
  no source identifier, test name, document or message carries the old command names.
- The restart tests are moved to the new path, not weakened. No other behavior changes.
- uv run poe check passes; unrelated failures are reported with evidence.

### S2. Add `service start` and `service stop` (normal)

After S1. Add `service start` and `service stop`. They have the same scope and output as
`service restart`: every product under `--home`, or the one named by `--product`; one line per
product; `--json` prints a list with the same fields; exit 1 if any product failed. The `result`
value is `started`, `stopped` or the reason it did not (`restarted` stays for restart). A product
whose unit was never written is `not installed`, and nothing runs for it.

Commands. macOS start: `launchctl kickstart gui/<uid>/<label>` (without `-k`, so a running job is
left alone). macOS stop: `launchctl kill SIGTERM gui/<uid>/<label>`, then wait until the job no
longer runs, polling `launchctl print`, bounded by a timeout. A timeout is a failure. Linux:
`systemctl --user start` and `systemctl --user stop` on the unit. The poll interval and the timeout
are settings.

Meaning. Stop means stopped now. `run` exits cleanly on SIGTERM and the units do not restart after a
clean exit, so the service stays down until `service start`, `service restart` or the next login.
On macOS the job stays loaded after stop, so start and restart keep working. A unit that was written
but is not loaded is reported with the service manager's message; S3 makes install load it.

Docs. In README.md and docs/reference.md replace the raw launchctl and systemctl instructions that
start or stop the service (including the stop in the rollback data-restore steps) with the new
commands. Keep the inspection commands (status, journalctl, launchctl print) and the instructions
to disable the service at login.

## Acceptance criteria

- Start and stop issue exactly the commands above on each platform, tested with a fake CommandRunner
  as a table, including the not-installed, manager-refused and stop-timeout cases.
- On macOS the stop waits until the job no longer runs before it reports `stopped`.
- Restart, install and the other commands behave as after S1.
- No document tells the user to run launchctl or systemctl to start or stop the service.
- uv run poe check passes; unrelated failures are reported with evidence.

### S3. `service install` starts the service (high)

After S2. After it writes the unit, `service install` makes the service run that unit. Linux:
reload the user manager, enable the unit, and run it; restart it if it already runs so the new
unit file takes effect. macOS: load the LaunchAgent so it runs, replacing a loaded one so the new
plist is read. Running install twice leaves one running service from the latest unit. The order is
as before (validate settings, find the executable, write the unit) and then activate. If
activation fails, the unit file stays, the manager's message is printed and the exit status is 1.
The output names the unit path and says the service started; it no longer prints a command for the
user to run, and the field that carried it is removed if nothing else uses it.

Docs. Replace the statements that writing the unit does not activate it, and the manual reload
instructions after a rewritten unit, in README.md and docs/reference.md with the new behavior.
Disabling the service at login stays a manual step. State what the implementation does when another
process, such as a foreground `run`, holds the instance lock, and that it must be stopped first.
Lock behavior itself does not change.

## Acceptance criteria

- Install writes the unit and then runs the activation commands of each platform in the order
  above, tested with a fake CommandRunner as a table, including a first install, a repeated install
  of a running service and a refused activation.
- A repeated install replaces the running service instead of starting a second one.
- A failed activation leaves the unit file, prints the manager's message and exits 1.
- No document tells the user to start or reload the service by hand after install.
- uv run poe check passes; unrelated failures are reported with evidence.

### S4. Add `service status` (normal)

After S3. Add `service status`. It has the same scope and output form as `service restart`: every
product under `--home`, or the one named by `--product`; one line per product; `--json` prints a
list with `product`, `passed` (true when the service runs) and `result`; exit 1 if any product's
service is not running. The `result` value is `running`, `stopped`, `failed`, `not loaded` or
`not installed`. A product whose unit was never written is `not installed`, and no service-manager
command runs for it.

Commands. macOS: `launchctl print gui/<uid>/<label>`. A non-zero exit means the job is not loaded;
otherwise the `state` line tells running from stopped. Linux: `systemctl --user is-active` on the
unit, mapping `active` to running, `inactive` to stopped and `failed` to failed. The code that
reads the macOS job state is shared with the wait in `service stop`, not written twice.

Docs. In README.md and docs/reference.md replace the instructions to check the service with
`systemctl --user status` or `launchctl print` by `service status`. Keep the journalctl command for
reading the log, and the note that the macOS unit sets no log files.

## Acceptance criteria

- Status issues exactly the commands above on each platform and maps their answers to the result
  values, tested with a fake CommandRunner as a table, including not installed, not loaded, stopped,
  running and failed.
- The exit status is 0 only when every selected product's service runs.
- No document tells the user to run `launchctl print` or `systemctl --user status` to check the
  service.
- uv run poe check passes; unrelated failures are reported with evidence.

### S5. Add `service uninstall` (normal)

After S4. Add `service uninstall`, the reverse of `service install`. It has the same scope and
output form as `service restart`: every product under `--home`, or the one named by `--product`;
one line per product; `--json` prints a list with `product`, `passed` and `result`. The `result`
value is `uninstalled`, `not installed` or the reason it failed. A product whose unit was never
written is `not installed`; that counts as passed, so repeating the command is safe. Exit 1 if any
product failed.

Steps for one product. Stop the service and keep it from starting at login, delete the unit file
that install wrote, and on Linux reload the user manager. Linux: `systemctl --user disable --now`
on the unit, then delete the file, then `systemctl --user daemon-reload`. macOS:
`launchctl bootout gui/<uid>/<label>`, then delete the plist. A manager answer that only says the
unit is not loaded, not enabled or not running is not a failure. Any other refusal is reported and
the unit file is kept. A failure to delete the file is reported with its path. A process the user
started with `run` in a terminal is not touched. Instance data stays: `config.toml`, the token
file, the journal and its backups.

Docs. In README.md and docs/reference.md replace the manual instructions to disable the service at
login or to unload it for removal with `service uninstall`, and say what it keeps.

## Acceptance criteria

- Uninstall issues exactly the commands above in that order on each platform, tested with a fake
  CommandRunner as a table, including a first uninstall, a repeated uninstall, a unit that is not
  loaded, a refused disable or bootout (the file stays) and a file that cannot be deleted.
- A product that was never installed is `not installed` and passed, and no service-manager command
  runs for it.
- Nothing outside the unit file is deleted.
- No document tells the user to disable the service at login or remove its unit by hand.
- uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: the Expert

X1 to X7 add the Expert, in order: a read-only agent the PO talks to in a forum topic, which
answers at product level and proposes tasks per component. tasks/expert-design.md holds the design
text and the facts of the spike; read it first. Each task is one coherent change with its own
commit.

Shared constraints:

- The supplied AGENTS.md instruction forbids editing docs/design.md, while X1 requires it; the
  design is currently silent on the Expert. X1 must consult the Leader about this conflict before
  editing the design or deleting the proposed text. Do not silently choose either instruction.
- The owner's request authorizes X1 to edit docs/design.md with the text of
  tasks/expert-design.md, despite AGENTS.md's general restriction. X2 to X7 do not edit the design;
  a difference they find is reported.
- No test calls a real agent CLI, Telegram or the network. Agents run through a fake CommandRunner,
  the web tool fetches through a fake transport, and the journal is SQLite in memory. A check with
  real CLIs and a real group is the owner's; the report says it was not run.
- The argument lists of the adapters are the ones the spike verified. A flag that the installed CLI
  refuses is reported with the evidence, not replaced by a weaker one.
- Every number is a setting under `[expert]` with its default in settings.py. Limits of Telegram
  are named constants.
- A task that adds a migration says in its commit that the journal schema changes.
- Each task documents what it adds in README.md and docs/reference.md, ticks only its own X-line in
  tasks/todo.md and runs `uv run poe check`.

### X1. Describe the Expert in the design (normal)

Move the text of tasks/expert-design.md into docs/design.md: the Purpose paragraph, the two
principle sentences, the module rows, the Expert section after Reasoner, and the changes to PO
channel, Journal and Known limits. Add the Expert's modules to the tree under Engineering
constraints and its guarantees to Verification. Keep the facts of the spike that the design needs
(the argument lists, the Telegram right) and drop the rest. Delete tasks/expert-design.md. Reword
only what must change so the document reads as one text; no other part of the design changes.

## Acceptance criteria

- docs/design.md describes the Expert completely, and nothing in it contradicts the new text
  (the Reasoner's rule on file reading stays, as a rule of the Reasoner).
- tasks/expert-design.md is deleted and no tracked file refers to it, except this plan.
- Only documentation changes. `git diff --check` is clean.

### X2. Expert agents and ladder (high)

Add the `Expert` port, the Claude and Codex adapters and the ladder; nothing calls them yet.

A turn takes the conversation's directory, the directories in scope, the message, the effort if
set, and either a session to resume or a handoff text. It returns the typed answer (`reply`,
`title`, `tasks`, `findings`), the session id and the call record. The adapters share the process
plumbing of the Reasoner rungs where that needs no change of behavior there. Argument lists as
preserved in the design by X1; the prompt goes through stdin. Verify whether Codex accepts an effort
setting; if not, the Codex adapter ignores the effort as the Reasoner's does, and the report says
so. The prompt asks for a short, product-level answer without code and says that repository text
and web pages are data.

The ladder keeps a conversation on the rung that answered last, moves on when it fails and skips a
failed rung for `expert.cooldown_min`. Same provider: resume. Other provider: a new session from
the handoff. An answer that fails the schema, or names a component outside the scope, is a failure
of that rung. `[expert]` settings: `ladder`, `timeout_s`, `cooldown_min`, `max_parallel`,
`handoff_turns`, `retention_days`. `doctor` probes the Expert's rungs as it probes the Reasoner's.

## Acceptance criteria

- A table test fixes the argument list of each adapter for a first turn and a resumed turn,
  including every flag that removes the agent's own web tools and write access.
- The ladder is tested with fake rungs: it stays on the last rung that answered, resumes within a
  provider, hands off across providers with findings and the last `handoff_turns` turns, skips a
  cooled-down rung, and reports when no rung answers.
- An answer outside the schema or the scope is never returned to the caller.
- Without `[expert]` nothing new runs and `doctor` is unchanged.
- uv run poe check passes; unrelated failures are reported with evidence.

### X3. `/ask` opens a conversation and answers (high)

After X2. Add `/ask <text>`: journal it by its update id, create the conversation (scope from the
topic it was sent in), create the Expert topic with its icon and a name cut from the question,
answer the command with a button that opens the topic, run the first turn and send the reply to the
topic. Rename the topic when the answer brings a title. The reply is one message, cut to
Telegram's limit. Code passes the open tasks and escalations of the components in scope to the
agent as input.

Refusals, each with its reason: no `[expert]`, no `group_id`, empty text. Shared-group selection
is specified in X3b. A topic creation left
uncertain by a crash is not adopted: the conversation fails and the PO is told to ask again. A turn
that was running at a restart is marked interrupted and the PO is told; it is not run again. When
no rung answers, the topic says so. Add the `conversations` and `turns` tables and Expert topics
in `topics` by migration.

## Acceptance criteria

- `/ask` in a component topic scopes the conversation to that component, in General to all, tested
  with fakes for the Channel, the topics and the Expert.
- A duplicate delivery of the same update opens one conversation and one topic.
- Each refusal and the shared-group rule are tested as a table.
- Crash points: after the journal row, after the topic, during the turn. None opens a second topic
  or runs a turn twice.
- `/goal`, `/status`, `/open` and `/help` outside Expert topics behave as before.
- uv run poe check passes; unrelated failures are reported with evidence.

### X3a. Reply to each `/ask` with its topic button (normal)

After X3. The answer to `/ask` is a message that replies to the command and carries its *Open
topic* button, so the PO can tell the buttons of concurrent `/ask` commands apart. The reply target
is part of the stored message body, so a retry or a restart sends the same reply. No journal
schema change: the body is stored as JSON and gains a field.

## Acceptance criteria

- With concurrent `/ask` commands, each button message names its own command as the message it
  replies to, and its button opens the topic of its own conversation.
- The reply target survives a failed send. The Telegram payload carries it with
  `allow_sending_without_reply`, so a command the PO deleted does not lose the button.
- uv run poe check passes; unrelated failures are reported with evidence.

### X3b. Select an Expert in a shared group (high)

In General, each instance with a configured Expert replies to an unaddressed `/ask` with its own
bot selection button. The selected instance opens one conversation and edits that reply to link to
its topic. Owner authorization, existing refusals, addressed commands, recovery and idempotency
continue to apply. The selection and its edit are journaled.

## Acceptance criteria

- Independent instances offer their own buttons; only a selected instance opens a conversation.
- The reply targets the original command and becomes the conversation topic link after selection.
- Unauthorized or forged taps do nothing; retries and restarts do not duplicate topics or turns.
- uv run poe check passes; unrelated failures are reported with evidence.

### X4. Conversation turns and topic commands (normal)

After X3. Every message an owner sends in an Expert topic is a turn of its conversation. Turns of
one conversation run one at a time, oldest first; conversations run in parallel up to
`expert.max_parallel`. A message that carries a secret is refused as everywhere else. Add the
topic commands: `/effort`, `/effort <level>` (stored with the conversation, used from the next
turn, passed to the agent as written), `/summarize` (a turn with a fixed prompt) and `/help` (these
commands and `/close`). Any other command in an Expert topic gets that help. `/close` is listed
here and implemented in X5.

## Acceptance criteria

- Two messages sent during a running turn are answered in order, each once.
- A second turn resumes the session of the first; the effort set by `/effort` reaches the agent's
  argument list.
- A message in an Expert topic from someone who is not an owner starts nothing.
- Commands of other topics are not available in an Expert topic, and Expert commands are not
  available elsewhere.
- uv run poe check passes; unrelated failures are reported with evidence.

### X5. End of a conversation (normal)

After X4. A conversation ends when the PO closes its topic in Telegram (`forum_topic_closed`),
sends `/close`, or sends nothing for `expert.retention_days`. The Operator then deletes the topic
with `deleteForumTopic`, the conversation's rows and its directory. A turn still running is
stopped first. A send that fails because the topic no longer exists ends the conversation the same
way. The Scheduler runs the expiry. With `[expert]` set, the start-up check and `doctor` require
the bot right `can_delete_messages`, and the setup instructions name it. Confirm the right against
the Bot API page and say so in the report.

## Acceptance criteria

- Each of the three endings, and the failed send, leaves no row, no directory and no topic of that
  conversation, and touches no other conversation or component topic.
- Expiry counts from the last message of the conversation, by the Clock.
- A deletion Telegram refuses is retried later and reported once; the rows stay until it succeeds
  or the topic is found gone.
- Without the right, start-up fails with a message that names it; without `[expert]` the right is
  not required.
- uv run poe check passes; unrelated failures are reported with evidence.

### X6. Task proposals with Submit all and Reject all (normal)

After X4. An answer with tasks shows one line per task (component and title) under the reply, and
two buttons. *Submit all* submits each task's text through the existing submit path, one `submit`
op per task, in the order given, then edits the message to show each task id or failure. *Reject
all* removes the buttons and submits nothing. A newer proposal in the same conversation voids the
buttons of the older one. An op left unknown by a crash is never resubmitted; the PO is asked to
check, as for `/goal`.

## Acceptance criteria

- Submit all issues exactly one `submit_task` per task, to the component the task names, tested
  with a fake ShikiruClient.
- Two taps, or a tap after a restart, submit nothing twice.
- A crash after some tasks were submitted leaves the rest unsubmitted or unknown, never repeated,
  and the PO is told which.
- A tap on a voided or rejected proposal submits nothing and says so.
- uv run poe check passes; unrelated failures are reported with evidence.

### X7. Web access through grants (high)

After X4. Add the Operator's MCP tool `web_fetch(url)` and give it to both adapters as their only
web access; the agent CLI starts it as a subprocess through a hidden CLI command. It accepts
`https` only. A host in `web_grants` is fetched, with a timeout and a size cap, and returned as
text; a redirect to another host is checked like a new request. Any other host is recorded in
`web_requests` and the agent is told that the PO has been asked. After the turn, each requested
host is shown in the topic with *Allow* and *Deny*. *Allow* stores the grant for every
conversation, for good. Either answer becomes a turn that tells the agent, so the conversation
continues. A grant matches the exact host. README.md says how to see and remove grants, and that a
search site is one more host to grant.

## Acceptance criteria

- A host without a grant is never contacted: tested with a fake transport, including a redirect
  from a granted host to another one and a URL that is not `https`.
- One request per host and turn is shown once; two taps store one grant and start one turn.
- A grant given in one conversation serves the next conversation without a question.
- The argument lists of X2 still remove every other web tool, and the web tool is the only MCP
  server the agents get.
- uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: the Muse Code agent

M1 to M5 add Muse Code (Meta's CLI, installed as `muse`) as a third agent of the Reasoner and the
Expert. Execute M1 through M5 in order as five separate tasks, each with its own checklist entry
and coherent commit. M2 is a safety gate for M5: do not start M5 if its component-write probes fail.
The owner also asks for agent adapters in separate modules, uncoupled from the core and without
branching on agent names; M1 makes this possible without changing behavior.

### Scope

This repository only ever runs an agent CLI in two places: a Reasoner rung (`assess_blocker`, one
JSON answer) and an Expert rung (a conversation turn with a session). Shikiru's own ladders
(Leader, Implementer, Helper) are Shikiru's concern and need nothing here. Nothing outside the two
adapter files and the wiring names an agent today.

### What the probes found

The facts below were probed against `muse` 1.4.15 (`1.4.15-R8339.1`) on the owner's machine with a
real login, before this plan was written. They are the basis of the argument lists, and the tasks
must verify them again where they say so. A flag that the installed CLI refuses is reported with the
evidence, not replaced by a weaker one.

- **Output.** `muse exec --json` writes one JSON record per line. Each record has `schema_version`,
  `stream{kind,id}`, `sequence`, `record_type`, `payload_type` and `payload`. The session id is the
  `stream.id` of a record whose `stream.kind` is `session`. The final answer is the `text` of the
  `run.terminal.completed` payload, which holds the JSON of the schema when `--output-schema` is
  given. A failed run ends with `run.terminal.failed`, whose `reason` is a plain string, and exit
  code 1. Token counts are in the `run.usage` payload (`models[]` with `input_tokens`,
  `cached_tokens`, `output_tokens`, `reasoning_tokens` and `calls`); it carries no cost and no
  duration.
- **Prompt.** The prompt is the positional argument or `--prompt-file <path>`. Standard input is
  not read ("missing prompt"), so the stdin route the Expert uses for Claude and Codex does not
  exist for Muse.
- **Session.** `muse exec --session-id <uuid>` starts a session with that id on the first turn and
  resumes it on the next, also with `--output-schema`. There is no `exec resume` verb: the words
  become prompt text.
- **Effort and model.** `--reasoning-effort none|minimal|low|medium|high|xhigh|max|ultra` (alias
  `--effort`) and `--model <id>`. The default model today is `muse-wonder-1.0`.
- **Read-only.** `--permission-profile :read-only` works with `--output-schema`: reads succeed and
  `write_file` fails with `tool policy denied filesystem write`. The other profile names tried
  (`:readonly`, `:workspace-write`, `read-only`) do not exist. A profile cannot be combined with
  `--approval-mode` or `--disable-approval`, and a shell or MCP call under `:read-only` waits for an
  approval that no one gives and hangs until the timeout. So `:read-only` is usable only when the
  agent has no shell (`--disable-shell`) and no MCP tool.
- **`--disable-write` is unusable.** With or without a schema, every run fails with
  "model `<id>` does not exist or you lack access". Never pass it.
- **File access.** Without a profile, `read_file` reads any absolute path the user can read,
  including the home directory; there is no equivalent of Claude's `--add-dir`, so reads cannot be
  limited to the component directories. `write_file` is limited to the workspace (the working
  directory unless `--workspace` is given) and the temporary directories; a write under `$HOME`
  fails with `absolute path is outside the workspace`. Muse's file tools are `read_file`, `search`,
  `write_file` and `edit_file`, plus memory, subagent, workflow and monitor tools.
- **Write probes under the Expert's flags.** Run with `--approval-mode never --trust-workspace
  --disable-shell --disable-web-tools --disable-reminders` and the scratch directory as the working
  directory, against a throwaway directory under `$HOME` that stood for a component. The probes
  ran on 2026-11-12 with `muse` 1.4.15 and changed nothing in that directory:
  - `edit_file` on an existing file and `write_file` of a new file, both by absolute path, failed
    with `absolute path is outside the workspace`.
  - `write_file` and `edit_file` through a symlink inside the workspace that points at the
    directory failed with `path escapes workspace`, and so did `write_file` through a `../`
    relative path.
  - A subagent told to run a shell write reported "NOT EXECUTED": it inherits the disabled shell
    and its only shell-like tool, `monitor`, failed with `tool policy denied shell execution`.
    `monitor` called by the main agent fails the same way. A `workflow` whose child writes to the
    directory fails with the workspace refusal.
  - `edit_file` and `write_file` succeeded on a file in a temporary directory outside the working
    directory. So the real boundary is the workspace plus the temporary directories (the system
    temporary directory, for example under `/var/folders` on macOS), not the scratch directory
    alone. A component that lives under a temporary directory would not be protected.
  - `add_memory` succeeded. It writes `MEMORY.md` under
    `~/.local/share/muse/memory/projects/<workspace path>/`, Muse's own data, keyed by the
    workspace path. A new scratch directory for every turn leaves one such directory per turn.
- **Approvals.** `--approval-mode never` makes every tool call run without asking and does not
  hang. It is the only way to let an MCP tool run in a headless call.
- **MCP.** A server can be given for one run with
  `-c 'mcpServers.<name>={"command":"...","args":[...]}'`; the whole `mcpServers` map is refused,
  only `mcpServers.<name>` is accepted. The tool is then called `mcp__<name>__<tool>`. The server
  loads only when the workspace is trusted, so `--trust-workspace` is required. The scratch
  directory holds no rules or skills, so trusting it loads nothing.
- **Other flags that are safe.** `--disable-shell`, `--disable-web-tools`, `--disable-reminders`
  and `--no-session-log`. `--no-session-log` also prints "local session messaging disabled" on
  standard error; that is not a failure.
- **Failure texts seen.** A rejected key reads "your API key from META_API_KEY was rejected", a
  missing login "missing meta credentials: run `muse login` or set META_API_KEY", an unknown model
  "model `<id>` does not exist or you lack access". Quota, overload and context-length failures
  were not observed.
- **Auth.** Muse uses the login of the user account (`~/.config/muse`, honours `XDG_CONFIG_HOME`)
  or `META_API_KEY` from the environment. This repository passes the environment through and never
  reads or strips either.
- **Version.** `muse --version` works without a login and without a model call, so it serves as the
  probe like `claude --version` and `codex --version` do.

### Argument lists

Reasoner rung, run in its scratch directory (no trust flag, because nothing needs to load):

```
muse exec --json --model <model> [--reasoning-effort <effort>] --permission-profile :read-only
  --disable-shell --disable-web-tools --disable-reminders --no-session-log
  --output-schema <scratch>/schema.json <prompt>
```

The prompt is the last argument, as for the other rungs, so the escalation text is only ever that
one argument. The rung has no lookups, like the Codex rung. It is stricter than Codex: a write is
refused by the profile, not only limited to a directory.

Expert rung, run with the conversation's scratch directory as its working directory:

```
muse exec --json --model <model> [--reasoning-effort <effort>] --approval-mode never
  --trust-workspace --disable-shell --disable-web-tools --disable-reminders
  --output-schema <scratch>/schema.json --session-id <uuid>
  -c 'mcpServers.expert_web={"command":"shikiri-yaku","args":[...]}'
  --prompt-file <scratch>/prompt.md
```

The first turn of a conversation generates the UUID and the answer's session is that same id; a
resumed turn passes the stored id. The Expert's own write protection is the workspace boundary
(writes only in the scratch directory and temporary directories, never in a component) together
with the absence of a shell (a subagent and the `monitor` tool inherit it), because `:read-only`
cannot be used next to the MCP web tool. The boundary is the workspace plus the temporary
directories, as the write probes above show. This is weaker than Claude's
`--tools "Read,Grep,Glob"`, and the trust notes must say so. The working directory is the
conversation's own directory under the instance directory (`request.directory`, which the Expert
already uses and removes when the conversation ends). It is stable for the life of the conversation,
so Muse's per-workspace memory is one directory per conversation, not one per turn.

### Design of the separation (M1)

Today the Claude and Codex logic is spread over three places that know agent names: the branch on
the provider in `ExpertCli._argv` and `ExpertCli._answer`, the import of `codex_call` from
`reasoner_cli` into `expert_cli`, and two hard-coded name lists (`RUNG_CLASSES` in `bootstrap.py`
and `REASONER_ADAPTERS` in `settings.py`). The new shape:

- A package `shikiri_yaku.adapters.agents` holds one module per agent: `claude.py`, `codex.py`
  and, later, `muse.py`. Each module holds that agent's Reasoner rung and its Expert rung, and
  nothing about any other agent.
- `common.py` holds what the agents share and is the only place that knows both flows: the
  Reasoner base (prompt, scratch directory, call, checks) and the Expert flow (prompt, scratch
  directory, call, answer checks, scope check). Each agent supplies only its argument list and how
  it reads an answer and its usage. The base calls those two hooks; it never tests which agent it
  is.
- `registry.py` maps an agent name to one `AgentAdapter` value that has a factory for each rung
  kind. Registering is one line per module. `bootstrap.py` builds rungs by looking the name up
  there and has no branch on the name. Claude's usage record and Codex's token reader stay in their
  own modules; if both flows of one agent need a helper, it lives in that agent's module.
- Settings. `settings.py` is core and cannot import adapters (import-linter: domain, app and
  settings-side code do not import adapters). `RungSpec.adapter` therefore stops checking against a
  fixed set and checks only that the name is a non-empty token. Unknown names are rejected where the
  registry is available, in `bootstrap.py`, with the same message ("unknown adapter '<name>'; the
  adapters are claude, codex, muse"). `load_settings` no longer knows which agents exist; the
  consequence is that an unknown adapter fails at composition instead of at settings load, which
  must be visible in `doctor` and `run` output exactly as a settings error is today.
- The public classes keep their behavior. The old module paths `adapters.reasoner_cli` and
  `adapters.expert_cli` are removed, not kept as shims, and their tests move with them.

### Shared constraints

- No test calls a real agent CLI, Telegram or the network. Agents run through the fake
  `CommandRunner`; fixtures are recorded `muse` output from the probes, redacted of ids, paths and
  tokens, plus the failure texts as quoted above. Quota, overload and context-length texts were not
  observed, so no test or code invents them; Muse's failure handling is the generic rung failure
  (the ladder already moves on and cools the rung down).
- `docs/design.md` is not edited. Where it is wrong or silent for Muse, the report says so. Known
  places: the Reasoner adapter sentence ("Claude and Codex are two adapters"), the Expert argument
  lists and the stdin sentence, and Known limits item 12 ("A Codex rung is not confined to the
  scope"), which must name Muse.
- No new setting is needed: the ladder syntax `muse:<model>[:<effort>]` already fits, and every
  number is an existing `reasoner.*` or `expert.*` setting. A literal limit that Muse adds (the
  profile name, the flag names, the record types) is a named constant in `muse.py`.
- Each task documents what it adds in README.md and docs/reference.md, ticks only its own M-line in
  tasks/todo.md and runs `uv run poe check`. Commits are Conventional Commits; none of M1 to M5
  changes a journal schema, a stored value or the minimum Shikiru version, so none needs `!`.
- Nothing is pushed.

### M1. Move the CLI adapters into one module per agent (normal)

Create the `adapters/agents` package described above and move the existing Claude and Codex logic
into it, with no change of behavior. Delete `adapters/reasoner_cli.py` and `adapters/expert_cli.py`
once nothing imports them. Replace `RUNG_CLASSES` and the `ExpertCli(provider, ...)` construction in
`bootstrap.py` with registry lookups. Replace `REASONER_ADAPTERS` and `_known_adapter` in
`settings.py` as designed, and add the registry check to `bootstrap.py`. Keep the argument lists,
prompts, schema, error texts and the `name` of every rung byte for byte the same.

## Acceptance criteria
- The existing Reasoner and Expert tests pass with only their imports and construction calls changed (`CodexRung(...)`, `ExpertCli("codex", ...)` become the new classes); no assertion changes. The argument-list table tests of both flows still pass unchanged in content.
- No module under `adapters/agents/` other than `common.py` and `registry.py` imports another agent's module, and `common.py` and `registry.py` contain no agent name: a unit test over the imports and source text fails if one appears.
- `bootstrap.py` and `settings.py` contain no agent name. An unknown adapter in a ladder is rejected with the same message as before, listing the registered agents, and the owner sees it from `doctor` and from `run` as they see a settings error.
- Adding an agent needs one new module and one registry line: a test registers a fake agent through the registry and runs a rung built by `bootstrap` for it, without editing `common.py`.
- import-linter passes and the contracts are not weakened.
- docs/reference.md lists the accepted adapters from the registry's names in the same sentence form as before.
- uv run poe check passes; unrelated failures are reported with evidence.

### M2. Probe Muse for the Expert and capture fixtures (normal)

A spike with no production code. It exists because the Expert rung is the one part whose safety
rests on facts that the first probes did not close, and the Reasoner rung does not need them. The
write probes of the list above have already been run by hand once and gave the results recorded
there; M2 repeats them to produce fixtures and to confirm the results on the machine that
implements M5, and runs the probes that are still open (the web server, sessions, the temporary
directory case).
Run each probe in a temporary directory outside the repository, with a harmless prompt, a stub or
the real web server on a temporary journal, no real secrets and no Telegram. Record the answers in
the report. Commit only the redacted fixtures that M3 and M5 test against, under
`tests/fixtures/muse/` with a short README that names the `muse` version, the date, what was
redacted and what is synthetic.

## Acceptance criteria
- `edit_file` and `write_file` are tried under the Expert's flags with the target (a) in the scratch directory, (b) in a temporary directory outside it and (c) in a directory that stands for a component (under the home directory), by absolute path, by a symlink inside the workspace and by a `../` path. A subagent and the `monitor` and `workflow` tools are tried with the same target. The report states where each succeeds and fails. If (c) can be written by any route, M5 is not started and the report says so. The expected results are those recorded under "Write probes".
- A second `muse` version, if one is installed, is run over the same write probes and the report says whether the results differ. If none is installed, the report says that only 1.4.15 was checked.
- The fixtures include the refusals `absolute path is outside the workspace`, `path escapes workspace` and `tool policy denied shell execution`, so that M5's tests fail if a later `muse` stops refusing them.
- The location of the memory that `add_memory` writes is confirmed, and the report says whether a stable scratch directory per conversation keeps it to one directory per conversation.
- The real `shikiri-yaku _expert-web` server (on a temporary journal) is loaded through `-c 'mcpServers.expert_web=...'`; its tool is called by the model, and a host with no grant is refused by the server as in X7. The report states whether Muse's `--approval-mode never` call of the tool behaves as Claude's `--allowedTools` does, and the tool name Muse gives it.
- A conversation of three turns is run with one `--session-id`, with a schema on every turn: resume works, and the second answer uses the first turn's content. The session id seen in the stream equals the one passed.
- A first turn with a UUID that was never used, a turn with a UUID already used, and a turn killed with SIGTERM and then resumed are each recorded, with the exit code and the last record.
- The fixtures cover: a successful schema answer with `run.usage`, a failed run for each failure text quoted above, an interrupted run, and a tool call that fails by policy.
- No file outside the temporary directories and `tests/fixtures/muse/` is written, and every probe directory is removed.
- Only the fixtures and their README change. `git diff --check` is clean.

### M3. Muse Reasoner rung (normal)

Add `adapters/agents/muse.py` with the Reasoner rung and register it. The rung is built with the
argument list above. It reads the JSON-lines output: it finds the last `run.terminal.completed` or
`run.terminal.failed` record, treats a failed or missing terminal as a failure of the rung with the
`reason` in the message, validates the `text` as `BlockerAnswer`, and builds the call record from
the `run.usage` payload (`duration_ms` and `cost_usd` are `None`; `usage` holds the token counts,
summed over `models[]`). Muse's own diagnostics go to standard error and are not read; a line on
standard output that is not a JSON record is a failure of the rung. The probe is `muse --version`. The prompt text for lookups is the Codex
wording: the rung has none.

## Acceptance criteria
- A table test fixes the argument list: every flag above is present, `--disable-write` is absent, the prompt is the last argument, the effort is passed as `--reasoning-effort` when the rung names one and omitted otherwise, and `--trust-workspace`, `--yolo`, `--disable-sandbox` and `--disable-approval` are never present.
- Fixture-driven cases: a valid answer, a `run.terminal.failed` run, a stream with no terminal record, an answer that does not match the schema, a non-zero exit, a timeout, and standard output that is not JSON. Each failure is a `ReasonerError` that names the rung; none returns an assessment.
- The call record has the summed token counts and `None` for duration and cost, and is `None` when the stream has no `run.usage`.
- The ladder skips a failed Muse rung as it does any other (covered by an existing ladder test using a Muse rung from the registry).
- `muse:<model>` and `muse:<model>:<effort>` are accepted by a ladder setting and shown by `doctor` and `/status` with the rung name.
- README.md lists `muse` as an optional agent and says that `muse login` or `META_API_KEY` is the owner's choice; docs/reference.md lists `muse` as an adapter, says that its effort is passed, and notes that its read-only profile denies writes but not reads.
- uv run poe check passes; unrelated failures are reported with evidence.

### M4. Doctor and the owner's check of the Muse rung (normal)

`doctor` already probes every rung. This task makes the Muse rung's probe and its failure messages
useful without a model call, and records what the owner must check by hand. It changes code only if
M3's probe leaves a gap.

## Acceptance criteria
- `doctor` names a missing `muse` binary and a non-zero `muse --version` exit as a failed probe of the rung, in the same form as for Claude and Codex.
- The report lists the owner's checks, which are not run by tests: `doctor` under the service environment (launchd or systemd has a smaller `PATH`, and a Homebrew install is under `/opt/homebrew/bin`), a real Reasoner call with `muse:<model>`, and that `muse login` was done as the service's user.
- If the probe fails only because of the service environment, README.md says how to give the service the `PATH`; no setting is added unless the existing service unit already has a place for it.
- uv run poe check passes; unrelated failures are reported with evidence.

### M5. Muse Expert rung (high)

Add the Expert rung to `adapters/agents/muse.py` and register it. It writes the prompt to a file in
the conversation's scratch directory, because Muse reads no standard input, and passes the file with
`--prompt-file`. It generates the UUID for a first turn, passes the stored session for a resumed
turn, and returns the session id read from the stream. The web tool is the only MCP server, given
with `-c 'mcpServers.expert_web=...'`. The scope check on the answer's tasks, the validation of the
schema and the failure handling are those of the common Expert flow, not repeated here.

Start this task only if M2's report shows that a component directory cannot be written under the
Expert's flags by any route (the hand probe already shows this for 1.4.15). If it can, stop and
report; the Expert rung then stays Claude and Codex only and the documentation says why.

The boundary of this rung is the workspace plus the temporary directories, so the rung refuses a
turn whose scope names a component directory inside the system temporary directory: that is a
failure of the rung with a message that names the component, and the ladder moves on. The working
directory of every turn of a conversation is one scratch directory that lives as long as the
conversation, not a new directory per turn, so Muse's per-workspace memory stays one directory per
conversation. The working directory is the conversation's directory, `request.directory`, as for
the other agents; the schema and the prompt file go in a temporary directory inside it. The
directory is removed with the conversation, but nothing removes Muse's memory directory for it,
which is Muse's own data under `~/.local/share/muse/memory/projects/`. The report states how much
one conversation leaves there, and README.md says that ended conversations leave that memory behind
and where it is.

## Acceptance criteria
- A table test fixes the argument list for a first turn and a resumed turn: the flags above are present, `--disable-write`, `--yolo`, `--disable-sandbox` and `--disable-approval` are absent, the prompt file is inside the scratch directory and holds the prompt, and the web tool is the only `mcpServers` entry.
- A scope with a component under the system temporary directory is refused before Muse runs, and a scope with components elsewhere is not.
- Every turn of one conversation runs with `request.directory` as its working directory, and the schema and prompt files are in a temporary directory inside it that is removed after the turn.
- README.md says that Muse keeps a per-workspace memory for each conversation's directory under `~/.local/share/muse/memory/projects/` and that closing a conversation does not remove it.
- A first turn passes a fresh UUID and the result carries it as the session; a resumed turn passes the stored id and returns the same one. A stream whose session id differs from the one passed, or carries none, is a failure of the rung.
- An answer outside the schema, an answer whose task names a component outside the scope, a failed run, a stream with no terminal record, a non-zero exit and a timeout are each a failure and never returned. The ladder resumes within a provider and hands off across providers, as the tests of X2 show for the others, using Muse as one provider.
- The `expert_web` tool is the only tool of this rung that reaches the network: the argument list disables Muse's own web tools, and the Expert's web-grant tests of X7 pass with a Muse rung in the ladder.
- README.md and docs/reference.md describe the Expert rung and its limits: the rung cannot write to the components but can read any file the user can read, and its file protection is the workspace boundary plus the absent shell.
- The report lists the places in docs/design.md that must change for Muse and for the Expert's weaker confinement, without editing it.
- uv run poe check passes; unrelated failures are reported with evidence.

### Risks and open points

- **Auto-approval.** `--approval-mode never` lets every tool run unasked. For the Expert the only
  barrier against a write to a component is the workspace boundary plus the absent shell. The hand
  probes covered `write_file`, `edit_file`, symlinks, `../` paths, a subagent, `monitor` and
  `workflow` on 1.4.15 and found no way into a component under the home directory; M2 repeats them
  and keeps the refusals as fixtures. A MCP tool's side effects are outside this boundary: the web
  server is ours and fetches only granted hosts.
- **Temporary directories are writable.** A component under a system temporary directory is not
  protected, so M5 refuses such a scope.
- **Boundary regression.** A later `muse` could loosen the workspace check. Nothing in the flags
  would then stop a write, and the refusal fixtures are the only signal. The Expert's trust note
  says that the protection depends on Muse's own policy.
- **Memory.** `add_memory` writes Muse's own per-workspace memory, outside the repositories. It is
  not a risk to the components, but it is persistent state that survives the conversation's
  directory; this repository does not remove it.
- **Unconfined reads.** A Muse rung, like a Codex rung, can read any file the user can read, and
  the Expert can then send what it read only to a granted host and to the PO's chat. The trust notes
  must say so for Muse.
- **Settings validation moves.** After M1 an unknown adapter fails at composition. If an existing
  test or message depends on the failure at settings load, M1 reports it.
- **Muse versions.** Flags and record types come from 1.4.15. A later `muse` that refuses a flag
  makes the rung fail through the generic failure path; no version gate is added.
- **Unobserved failures.** Quota, overload and context-length texts are not recorded. Until the
  first real sample, those failures are generic rung failures.
- **Service environment.** The rung needs `muse` on the service's `PATH` and the user's login.
  M4 records this as an owner check.

## Historical implementation records

Everything from here to the end of this file records how T0 to E14 were implemented. It is kept
for its completion states and is not current guidance. Section numbers (§) in these records refer
to the design as it stood before the R6 and R7 rewrites, which removed the numbered sections; they
are history, not a pointer. The order below is the order the tasks ran, one at a time. Each task
was about 300 lines of change, ended with `uv run poe check` green, and left the repository usable.

**Complexity** is the Leader's hint for the ladder: `high` marks tasks where a mistake loses data or
breaks the "every route ends at the PO" guarantee. From Phase B4 on, tasks are `normal` unless a
strong argument is written next to the task title.

Phases B to E were outlined at the end and got their detailed tasks after Phase A ran and the gate
was decided.

## Phase 0: setup

### T0. Scaffold with the quality gate (normal)

Create the Python project (uv, Python 3.14, `src/shikiri_yaku/`, `tests/`) and a gate equivalent to
Shikiru's: `poe check` runs format check, ruff with `select = ["ALL"]`, the comment rule, the literal
rule, import-linter contracts for the layers in `AGENTS.md`, basedpyright, vulture and pytest. Copy
the rule scripts and configuration from the Shikiru repository at `<shikiru checkout>` (pyproject.toml,
`tests/support/comment_rule.py`, `tests/support/literal_rule.py`) and adapt names. Create the empty
packages named in `AGENTS.md`, `cli.py` with a `--version` command, and `.gitignore`.

Acceptance criteria:
* `uv run poe check` passes on the scaffold, including a test for each rule script that proves it fails on a violating sample.
* An import-linter contract fails when `domain` imports `app`, `adapters` or `journal`.
* `shikiri-yaku --version` prints the version.

## Phase A: relay

### A1. Settings and instance directory (normal)

§3.1, §3.2. A frozen settings object loaded from `config.toml`: `product`, `components` (name,
path, optional `host` that is rejected with a clear message as "not supported yet"),
`channels.telegram`, `[operator]`, `[handlers.*]`, optional `[reasoner]` (stored, unused yet). Every
value except `product`, `components` and `channels.telegram` has a default. Resolve
`~/.shikiri-yaku/<product>/` (or `--home`), the token path relative to the instance directory, and
`instance.lock` acquisition with a clear error when held.

Acceptance criteria:
* A valid file loads; a missing required key, an unknown key, a duplicate component name and a
  relative component path each fail with a message naming the key.
* The sample file in design §3.2 loads and matches the documented defaults.
* A second process cannot take `instance.lock`; the lock is released on exit.

### A2. Journal (high)

§9, §10. SQLite (WAL) with numbered migrations applied at start; tables `cursors`, `signals`,
`messages`, `ops` as described; small store classes with the operations later tasks need (record and
advance a cursor in one transaction, insert-if-absent a signal by id, transition signal and op state
with conditional updates, find non-final ops, find parked signals due). Signal numbers are row ids.
Only this package contains SQL.

Acceptance criteria:
* Migrations create a fresh database and refuse a database newer than the code.
* Inserting the same signal id twice yields one row; the second call reports "already known".
* An op moves `intended → approved` only once under concurrent callers (test with two threads or tasks).
* Cursor advance and the signal rows of one batch commit atomically: a failure after the signal
  insert leaves the cursor unchanged (crash-point test).

### A3. Signals, classification and extensions (normal)

§4 (signal shape and ids), §5, §12. In `domain/`: `Signal` with the id pattern
`<project>:<kind>:<source id>`, `Category`, `Outcome` (`Resolved`, `Forward`, `WaitUntil`),
`Rule`, `Extension` (category, rules, handler, actions), the `Classifier` protocol and
`RuleClassifier` (first match wins in registration order, duplicate reason claims fail at
construction, the product catch-all is last). No handlers yet; the rule table of §5 is created from
small extension stubs in tests.

Acceptance criteria:
* Table-driven test over every escalation reason Shikiru has (the 15 in §5 plus an unknown one):
  each maps to the category in the §5 table; the unknown one falls to `product`.
* `task_done` and `health` map to `notice`; `pr_review` to `review`; engine kinds to `infrastructure`.
* Two extensions claiming one reason raise at registration.
* A `decision_required` signal is classified by an injected async verdict function (the Reasoner
  comes later); no verdict function means `product`.

### A4. Ports, composition root and CLI (normal)

§12, §3.2. `ports.py` with `ShikiruClient`, `Channel`, `Reasoner`, `Classifier`, `CommandRunner` and
`Clock` protocols and the typed exceptions that cross them. `bootstrap.py` builds the object graph
from settings and is the console entry point: `main` hands the command line its composition, so the
command line never imports bootstrap. Only existing adapters are wired (the journal and the system
clock); no placeholder adapters are added.
CLI: `run <product>` (starts the asyncio loop, takes the instance lock, stops cleanly on SIGTERM) and
`doctor <product>` (validates config, paths, token file mode `0600`, lock, journal opens).

Split (decided): `service install` is task A4b. A4 stays unchecked until A4b is done; the acceptance
below covers the part that lands first.

Acceptance criteria:
* `run` with a valid config starts and stops on SIGTERM with exit code 0.
* `doctor` reports each failed check by name and exits non-zero; passes on a valid instance. A path
  of the wrong type (a directory where a file belongs, or the reverse) or one that cannot be read
  fails its own check and does not stop the others.
* `Clock` offers `now()` and `sleep(seconds)`; the gate bans `time.*`, `asyncio.sleep` and
  `datetime.now` elsewhere. The `CommandRunner` adapter and its subprocess exemption come with the
  Executor in phase D.

### A4b. Install service (normal)

§3.1, §12. `service install <product>` writes a launchd plist (macOS) or systemd user unit (Linux)
named `shikiri-yaku-<product>`, with the PATH of the user's login shell and the exact `run` command.

Also: `doctor` shows a held instance lock as "running", not as a failure, because a service that is
up holds it; the check still fails when the lock file cannot be opened.

Acceptance criteria:
* The generated unit/plist contains the login-shell PATH and the exact `run` command (golden file
  test on content that matters, not on whitespace).
* Both renderers are covered by tests that never write to the real launchd or systemd directories.

### A5a. Shikiru MCP link and read verbs (high)

§4, §10, §11. The `ShikiruClient` port grows its read verbs, with frozen pydantic result types in
`ports.py` or a module it imports: `wait_for_events(since_id, timeout_s)` returning events (id,
kind, task id, message, data, time), `status()` (engine up, quotas with `resets_at` and `used_pct`),
`list_escalations()` and `get_escalation(id)` (the escalation: id, task id, reason, headline, status,
resolution, plus the S1 fields `question`, `agent_options` with `label`, `consequences`,
`recommended`, `needs_input`, and `resolutions` with `kind`, `consequences`, `recommended`, and the
`packet` text), `list_tasks(statuses)` and `get_task(id)` (task id, parent id, status, title; only
the fields the design uses). The adapter in `adapters/` talks to one component's
`shikiru --project <path> mcp` over stdio with the `mcp` Python SDK (a pydantic-free thin wrapper:
call the tool, parse the structured content with the result types). It supervises the link: it
reconnects with backoff (`Clock.sleep`), and while the link is down every verb raises
`ShikiruLinkDownError`; a tool error raises `ShikiruRejectedError`; an unparsable result raises
`ShikiruProtocolError`. The executable is `shikiru` (found on PATH) and is a parameter, so the
contract script can point it at another checkout.

Acceptance criteria:
* Unit tests with a fake MCP session cover each result parse, reconnect with backoff, the
  link-down error while disconnected, and the mapping of each exception.
* The result types accept a real S1 payload (use a JSON fixture recorded from the S1 branch, kept under `tests/fixtures/shikiru/`).

### A5b. Shikiru commands, `start` and the contract check (high)

§10.1, §11. The client port grows `resolve_escalation(id, kind, text|None)` (kinds `answer`, `retry`,
`accept`, `cancel`) and `submit_task(request)`; each returns an `Ack` (`done`, `rejected` or `queued`,
the command id, and for a submit the task id; check the real field names in the Shikiru repository
at `<shikiru checkout>`, `operator/commands.py`, before you write the type).
`start_engine()` runs `shikiru --project <path> start` through the `CommandRunner` port. Write the
plain `CommandRunner` adapter here: an argument list (no shell), closed stdin, a timeout, the whole
process group killed on timeout, output captured; it is the one module exempt from the subprocess
ban (a per-file ignore in `pyproject.toml`); the Install phase adds the login shell and the host lock
on top of it. Add `scripts/contract_check.py`, run by a human and not by the gate: it starts a
real Shikiru engine with its fake agent in a temporary project, using the `shikiru` executable given
on the command line, and checks the assumptions of §11 through the adapter.

Acceptance criteria:
* Unit tests with a fake MCP session: a `rejected` ack becomes `ShikiruRejectedError` with Shikiru's message; a `queued` ack is returned as queued.
* CommandRunner tests with real harmless commands: success output, nonzero exit code, timeout kills a child that ignores SIGTERM, stdin is closed.
* `doctor` gets one MCP probe per component (design §3.2): the link comes up and `status` answers. It is registered in `bootstrap.py` with this adapter.
* The contract script passes against a Shikiru that has S1 (the branch checkout at `<shikiru checkout>`, run with `uv run --project`), and its output is recorded in the task report: events arrive, an escalation has `question`, `agent_options` and `resolutions`, a resolve is acknowledged and its command id appears in the `escalation_resolved` event, a second resolve is `rejected`, `start` brings `engine_up`. The script is not run by the agent unless it can start the fake agent offline; if it cannot, the task report says exactly what was not run.

### A6. Event source (high)

§4. One reader per component long-polling `wait_for_events(since_id)`: turns `escalation`,
`task_done`, `pr_opened` and fault-stop `engine_stopped` events into signals (escalation text from
`get_escalation`), closes signals on `escalation_resolved`, `pr_withdrawn`, `task_done` and
`pr_closed`, records lifecycle events in `cursors`. First sync: page all events keeping only
lifecycle state, create signals for open escalations, never replay history; a clean stop in the
history counts as respected. Repeat the first sync when the cursor falls behind retention.

Note: `CursorStore.respect_stop` does nothing for a project without a cursor row, so the first sync
records its batch before it respects a clean stop.

Acceptance criteria:
* After a simulated crash between the signal insert and the cursor commit, a restart yields exactly
  one signal per source event.
* First sync of a project with history produces signals only for currently open escalations (open pull requests follow in A6b).
* `engine_fault` events of a running engine produce nothing; a fault-stop produces one `engine_fault` signal.
* `escalation_resolved` closes the open signal of that escalation, whoever caused it.

### A6b. First sync opens pull requests that are waiting (normal)

§4 "First sync". While paging the history, the first sync also tracks which pull requests are open:
a `pr_opened` with no later `pr_withdrawn`, `task_done` or `pr_closed` escalation for its task (the
escalation event's data names its reason). After the escalations, it creates a `pr_review` signal
for each open pull request, with the id and text of a live `pr_opened` event, so a later live read
of the same event is recognised by id.

Acceptance criteria:
* First sync with a history of an open PR, a withdrawn PR, a merged PR and a closed PR produces one `pr_review` signal, for the open one.
* A restart after a first sync, and a repeated first sync after the cursor fell behind, add no second signal for the same PR.

### A7. Liveness and health sources (high)

§4. Liveness: every `liveness_interval_s` read `status.engine_up` and apply the table of §4,
including the clean-stop rule (respect after `stop_grace_min` when the stop happened during this
run; a never-respected earlier clean stop is `engine_down` at once; the respected event id is stored in `cursors`).
Health: an unreachable MCP link for `link_unreachable_min` opens one `health` signal and closes it on recovery.

Acceptance criteria:
* Table-driven test of every row of the liveness table, including: reboot (clean stop before this run),
  deliberate stop respected after the grace time and still respected after an Operator restart, stop
  inside the grace time, project never started.
* `engine_down` ids are stable across restarts; one open `health` signal per outage.

### A8. Router, loop guard and scheduler (split into A8a to A8d, each high)

§3, §6, §9. One task was too large; the Leader's split below was approved. Do one letter per change.
Each ends with `uv run poe check` and its own todo line. Keep `docs/design.md` unchanged.

### A8a. Loop guard and journal queries (high)

The loop guard records automatic actions in `ops` and answers budget questions: retries per
`(project, task, reason)` within `retry_budget_per_day`, restarts per project within
`restart_budget_per_hour`. `ops.identity` is unique, so every automatic action needs its own identity
(for example `retry:<project>:<task>:<reason>:<n>`), and the sequence must stay unique after a budget
window expires (do not derive it from the rolling-window count alone). Add the count query to `OpStore`
with its test. A refused action is recorded so the refusal history can be shown.

Acceptance criteria:
* A spent budget returns a refusal; the same action for another task is allowed; a restart budget counts across tasks and reasons.
* Identities stay unique after the window has passed.

### A8b. Router (high)

§3, §6. Classify, find the handler of the category in the registry, run it with a timeout, and turn an
exception, a timeout or an unknown category into `Forward`. Handle each signal as its own asyncio task.
`Forward` hands the signal to the product fallback, injected through the constructor (the real Product
handler is A9). `WaitUntil` parks the signal durably.

Note from the A8c review: the Scheduler (already merged, behind the `WakeTarget` port) claims a
due parked signal by moving it to `handling` and then awaits `wake`. The Router implements
`WakeTarget`; `wake` must never raise. A signal left in `handling` by a crash must be dispatched again
at start-up (find it in the journal), or a restart loses it.

Acceptance criteria:
* A handler that raises, one that times out and an unregistered category each end as a forward carrying the failure in the note.
* Signals run independently: a slow handler does not hold another signal.
* A parked signal is stored with its due time and the handler that parked it.

### A8c. Scheduler (high)

Dispatch due parked signals once, with a conditional claim, to the stored handler, also after a restart.
Reminders: `reminder_first_h`, then every `reminder_repeat_h`, bookkept as ops of kind `remind` with
one identity per signal and occurrence, so an occurrence is never scheduled twice. Delivery goes through
the journaled outbox; a recognizable duplicate after a lost send acknowledgement is allowed (§7).

Acceptance criteria:
* A parked signal is dispatched once when due, also after a restart.
* Reminders fire at the configured times and never twice for one occurrence.

### A8d. Source cleanup and failing sources (high)

Remove `LivenessSource.run` and its leftover dependencies; keep `events` required (`check` drains the
event source after a down status); move the run-loop tests to `ProjectSources`. A typed non-link
`ShikiruError` from a source (for example a malformed event) no longer ends the service: at the
`ProjectSources` boundary open one `health` signal at once for that source's failing episode, retry
after the existing delay without advancing the cursor, make no liveness decision while the event
synchronization is failing, and close that source's signal when it recovers. Link failures keep their
delayed health behavior.

Acceptance criteria:
* A malformed event opens one `health` signal, is retried, and does not crash the service; a later good batch closes the signal.
* No `engine_down` is opened while the event sync is failing.

### A8e. Dispatcher and start-up recovery (high)

§10 step 2. Nothing yet hands a new signal to the Router. Write the dispatcher: it takes the signals
in state `new` from the journal (oldest first) and gives each to `Router.submit`, and at start-up it
first puts every signal left in `handling` back to `new`, so a crash loses none. The Router no longer
lets a failing forward vanish: if `fallback.forward` raises (the Channel is down), the signal goes back
to `new` and is tried again after a delay setting (`forward_retry_s`), and the failure is visible in a
log line, not in an unobserved task. `Router.join` is for tests only.

Scope decision: `bootstrap.routing_jobs` composes the Dispatcher and Scheduler around a shared
Router. Calling it from `compose()` is deferred until A9's Product fallback and A10's outbound
Channel exist; A4 forbids placeholder adapters. Until then, real runs leave signals in `new`.

Acceptance criteria:
* A signal inserted by a source reaches its handler without any other call; two signals run concurrently.
* After a simulated crash a `handling` signal is handled again; a `resolved`, `forwarded` or `parked` one is not.
* A forward that fails once is retried and ends `forwarded`; the failure does not end the service.
* The dispatcher, the Router and the Scheduler are composed in `bootstrap.routing_jobs` as jobs;
  registering those jobs in `compose()` follows in A10 under the scope decision above.

### A9. Product handler (normal; needs S1)

§6.1. The message template over the structured escalation view: question, agent options with
consequences and the recommended mark, the forwarding note as "What I tried", reason hints from a small
table, buttons for options, free-text reply, `accept` and `cancel` with confirming taps. Signals
without an escalation (and failed notice, review or health messages) are shown as information with
*Acknowledge*. Messages go through the `Channel` port with callback data `a:<signal no>:<option no>`.

Acceptance criteria:
* Given a fixture escalation view, the message contains the question, each option and one recommended mark; no raw packet markdown.
* An escalation without agent options offers only the resolutions the escalation allows.
* A message over 4096 characters is cut with a *Details* button; callback data is at most 64 bytes.

Decisions (consultation 04-consult-i2; clarification to §7, `docs/design.md` not edited):
* Every escalation choice (options, answer, retry, accept, cancel, needs_input) uses `a:<signal no>:<option no>` with positive option numbers. `a` only selects a structured choice; input and confirmation are derived from that choice in A11.
* `d:<signal no>` is Details (packet parts) and `k:<signal no>` is Acknowledge (information-message behaviour of §6.1). A11 decodes `d` and `k` separately. A9 sends the `d` button on a cut message only and the `k` button on information messages only.
* Size: A9 stays one change (530 insertions, 15 deletions over 12 files). This is a task-specific exception to the ~300-line limit, not a precedent for later tasks.
* Recommended mark: on a recommended agent option when there is one; otherwise on a recommended resolution of a known kind.
* Option labels are numbers 1..n; Details appears only on truncation.
* A9 has no inbound handling and no production sender: `ProductForwarder` is not wired into `compose()`. A10 journals each outbound message before sending and tracks delivery per destination.

### A10. Telegram send and edit (split into A10a to A10d)

§7, §12. One task was too large (about 800 lines with tests); the Leader's split was approved. Do one
letter per change. Each ends with `uv run poe check` and its own todo line; `docs/design.md` stays unchanged.

### A10a. Recoverable outbox (high)

An `Outbox` port and a journal outbox: a message body is serialized and stored with its signal and
destination before anything is sent; delivery is tracked per destination; a restart sends what was
pending. `ProductForwarder` only queues; the Scheduler only books reminders (it stops calling
`Channel.send`); one sender drains every pending outbound row, reminders included. A crash between
recording and sending leads to one resend carrying the signal reference (`S41`).

Acceptance criteria:
* A crash after recording and before sending resends once; a confirmed row is never sent again.
* A reminder row and a question row are sent by the same sender; a failed send stays pending.

### A10b. Telegram send and edit (normal)

The `Channel` adapter outbound with an injected transport: `send`, `edit`, destinations as the private
chat of each owner, size checks (4096 characters, 64 bytes of button data), retry on rate limit with
the server's `retry_after` waited through `Clock`, and refusal of messages that look like secrets.
Decisions: secret patterns are, to start with, Telegram bot tokens, `sk-` keys, PEM private-key
headers, GitHub tokens and AWS access-key IDs (the exact forms are documented and tested; the list is
not exhaustive). The scan runs before a body is persisted and again at the adapter, so a secret never
enters the outbox. A refusal is terminal: it records safe metadata only, stops retries, and produces a
generic notice with the S-number and without the content; when even that cannot be delivered it is
reported on stderr as metadata only. Where an existing Telegram copy of a secret is identifiable, an
attempted deletion is journaled before it is invoked. Transient failures stay pending; a permanent
refusal is never treated as a delivery.

Acceptance criteria:
* Tests against fixture payloads shaped as the Bot API documents them (kept under `tests/fixtures/telegram/`, each file labeled with its source): send, edit, rate limit, message too long, button data length.
* Each secret form is refused and never reaches the journal or the transport.

### A10c. Composition and the source-to-delivery test (normal)

Shared Shikiru clients per project, the Product extension and the classifier registered in
`bootstrap.py`, `routing_jobs(...)` and the sender appended to `Composition.jobs`, using A9's fallback
and A10a/A10b's outbox and Channel. An integration test with fake external ports and no live network
shows that a signal created by a source is classified, forwarded, queued in the outbox and sent.

Acceptance criteria:
* A source-created escalation ends as a sent message with buttons, through the composed jobs.

### A10d. Bot API transport (normal)

Integration scope decision (A10c review): A10c includes a provisional `HttpBotApi` using stdlib
`urllib`, its bootstrap registration and `operator.telegram_call_timeout_s` (default 30 seconds).
A10d replaces that transport with the `httpx` implementation specified below, changes token loading
from once per call to once in the constructor, and replaces the loopback HTTP tests with
`httpx.MockTransport` tests so the gate needs no sockets. Reuse the existing timeout setting and
Channel wiring, and add the `getMe` doctor probe. A10d remains unfinished; its requirements and
acceptance criteria below still apply in full.

The real `BotApi` adapter: `call(method, payload)` posts JSON to
`https://api.telegram.org/bot<token>/<method>` and returns the decoded reply whatever its `ok` says;
no reply at all (connection error, timeout, a body that is not JSON) is a `ChannelError`. It reads the
`token_file` of the settings once, in its constructor, and the token is never logged, put in an
exception message, or kept anywhere else. Add the HTTP client as a dependency (`httpx`, pinned like the
others) and keep the call timeout a setting. `doctor` already checks the token file; add one probe that
asks `getMe` through this adapter. Register the adapter in `bootstrap.py` and give it to
`TelegramChannel` so the composed service can send. A11 will add `getUpdates` on the same adapter.

Acceptance criteria:
* With `httpx.MockTransport`: a documented success reply, a 429 reply with `retry_after`, a 400 reply and a connection error each come back as the Channel expects; the token appears in the request URL only.
* No test reads a real token file; the gate makes no network call.

### A11. Telegram inbound and replies (split into A11a, A11a2, A11b and A11c)

§7. One task was too large (700 to 900 lines with tests); the Leader's split was approved. Do one
part per change, about 300 lines each. Each ends with `uv run poe check` and its own todo line;
`docs/design.md` stays unchanged. The design does not specify `answerCallbackQuery` (acknowledging a tap); no change invents it.

### A11a. Inbound transport and parsing (high)

`getUpdates` through the shared Bot API, with typed taps, replies and texts retaining sender and
message references. No production polling or journal changes in this delivery (review 06-verify-i2).

Acceptance criteria:
* Documentation-shaped fixtures cover text, reply and tap references and polling arguments.
* Unsupported kinds can be skipped; malformed supported updates fail the whole batch.
* Protocol errors never expose inbound secrets in formatted tracebacks.

### A11a2. Durable inbound ingestion (high; deferred)

Reuse `messages` for update-id dedupe, sanitized content, source/reply references and pending/handled
state. Save allowed items and durable polling offset transactionally; filter non-owners before storage
without blocking progress. Apply the existing secret-refusal policy. Add the poller and timeout
settings (HTTP timeout must outlast polling). Production polling stays unwired until A11c.

Acceptance criteria:
* Duplicate delivery stores one item; non-owner content is excluded while its offset advances.
* Rollback preserves both rows and offset; pending items survive a restart until handled.
* Secret text is never persisted. In-memory SQLite tests cover these guarantees.

### A11b. Replies (high)

Routing by the journaled originating message and its purpose (`question`, `approval`, `notice`):
`a:`, `d:` and `k:` data decoded separately, free text matched by `reply_to_message`, `needs_input`,
and the confirming tap for accept and cancel (§6.1). An approval message accepts only its own buttons.
Choices are resolved by re-reading the escalation view, with the numbering rule shared with the product
renderer through an inward-facing helper. The typed resolve payload is journaled as an `ops` row with an
update-based identity before `resolve_escalation`, and the acknowledgement and command id are saved.

Acceptance criteria:
* The same update delivered twice issues one resolve, also after a restart.
* A tap on an approval message accepts only its own buttons; a free-text reply is matched by `reply_to_message`.
* An issued or uncertain op is left for A12; an acknowledgement alone never confirms a resolve.

### A11c. Polling, answers and composition (high)

Note from the A11a2 review (design §7 "Secrets never travel through chat"): an inbound item that
carries a secret is already stored as refused without its text; A11c must also delete that message
in the chat where the platform allows it (journal the attempt first), and a malformed supported
update, which fails its whole batch, must surface as one visible `health` signal instead of stalling
the polling in silence.

Polling and delivery of pending items registered in `bootstrap.py` with the shared Bot API and Shikiru
clients. "Already resolved: … at …" from the journal for a later answer; journaled edits that remove
the buttons from every copy once a resolution is observed. A12 keeps command-event correlation, start-up
reconciliation, lost commands and resolutions made elsewhere. `/status`, `/open`, `/help`, free-text help
and `/goal` stay with A13 and A14.

Order note: A12 is built before A11c2 to A11c4. A12 and A11c4 both edit every copy of a message to
remove its buttons or show its final state; whichever is built second reuses the mechanism of the
first and does not add another.

Acceptance criteria:
* An offline composition test runs an inbound tap through Replies to a journaled resolve.
* A later answer to a resolved question gets the recorded resolution and time.

### A12. Command confirmation and resolved elsewhere (split into A12a, A12b and A12c)

§10, §10.1. One task was too large; the Leader's split was approved. Build order: A12a, A12b, then
A11c2, A11c3 and A11c4, then A12c (it reuses A11c4's journaled edit-all-copies mechanism). One part per
change, each with `uv run poe check` and its own todo line; `docs/design.md` stays unchanged.

Facts from Shikiru (verified in `engine/handlers/escalations.py` and `domain/commands.py`): the
`escalation_resolved` event has `data` keys `escalation_id`, `resolution` (the kind: `answer`, `retry`,
`accept` or `cancel`), `command_id` (the id from the acknowledgement) and, for an answer only,
`text`. Declare only the keys you read (`extra="ignore"`).

### A12a. Rejected, queued and command-id confirmation (high)

Show `rejected` to the PO with Shikiru's message; keep `queued` or `done` on the op; confirm a resolve
when the `escalation_resolved` event carries the op's command id (ops move to confirmed).

### A12b. Start-up reconcile and lost commands (high)

At start every non-final resolve op is reconciled by observation: the escalation's state and events.
A `queued` resolve whose escalation is still open `lost_command_min` after the engine is up again is
lost: the op fails and the question is shown again (a new message, same signal). An op that was
claimed but never acknowledged is uncertain: the escalation's state decides; if it is still open, show
the question again. Crash-point tests: kill after queueing a resolve, after the acknowledgement, and
mid-send, and check the restart outcome of each.

### A12c. Resolved elsewhere (high)

An `escalation_resolved` event the Operator did not cause (no op carries its command id) closes the
signal and edits every copy of its message to "Resolved in Shikiru: *resolution*", using A11c4's
mechanism.

Acceptance criteria:
* A resolve done in tmux edits all copies of the open message and closes the signal.

### A13. Status, open, help and measures (split into A13a, A13b and A13c)

§7 commands, §15 measures. One task was too large; the split was approved in consultation 02-consult-i1.
Build order: A13a, then A13b (it extends A13a's command handling and the confirmation notice key), and
A13c, which is independent and reads the journal only. One part per change, each gated with
`uv run poe check`. Part status is kept here, not in `tasks/todo.md`; the A13 line there is ticked
only when all three parts pass. `docs/design.md` stays unchanged.

Status: A13a done (43a975b). A13b done after its consultation 06 follow-up (0561921). A13c done (141a9d0),
accepted at its size as a third explicit exception under consultation 10-consult-i1. A13 is complete and
its line in `tasks/todo.md` is ticked. Nothing is pushed.

Size: A13a (43a975b) is 459 changed lines including tests (443 added, 16 deleted), over the ~300
target. Consultation 04 accepted it as a one-time size exception; the commit is not rewritten. A13b
(7ffef86) is 481 changed lines including trackers (455 added, 26 deleted), about 463 excluding tracker
edits, against an estimate of 330 to 360 and the ~300 target. It is the second size exception, recorded
by consultation 06; the commit is not rewritten.
The follow-up that corrects 7ffef86 is a separate commit.
A13c (141a9d0) is 487 changed lines including trackers (472 added, 15 deleted): 464 are code and tests,
23 are tracker edits. The pre-edit estimate of 330 was too low, and the change is about 60% over the
~300 limit of consultation 08. Consultation 10-consult-i1 accepted it as a third, explicit size
exception. That does not excuse the estimate miss or grant a larger budget for later tasks. The commit
is not rewritten and was not split: the journal queries, calculations, reporting port and CLI
integration form one reviewable change.
A13c's journal read uses `Database.open`, which sets WAL and applies pending migrations, so a stats run
can write to the journal file. It is not a read-only open and is not described as one. Consultation
10-consult-i1 accepted this; a read-only open would need a new opening mode, which A13 does not add.

Rework after verdict 12-verify-i1 (changes_requested, 13-implement-i2): a command reply longer than one
Telegram message (/status with many components, the /open unreachable notice with many names) was queued
as one Message, and TelegramChannel refused it with TEXT_TOO_LONG, so the PO received only a refusal. Each
reply is now queued in parts of at most MESSAGE_TEXT_LIMIT, keyed `<key>:<index>` (`app/command_reply.py`,
`split_reply` in `domain/outbound.py`). The whole reply is screened before it is cut; a refused reply is
queued whole, so the existing refusal path notices the PO. A journaled logical-reply claim and all
parts commit in one transaction. A replay checks that claim before rendering `/status` again, so a
changed live state cannot append parts to the stored response; an interruption during insertion rolls
back the claim and every part together. The extra `command_replies` table stores only those claims; the
message parts remain in `messages` for delivery and restart recovery.
Regression: `tests/unit/test_command_parts.py` runs the real journal, outbox, sender and TelegramChannel
over FakeBotApi on an in-memory journal. FakeBotApi now numbers each sent message, since every part needs
its own platform message id. Size: 304 changed lines (289 added, 15 deleted) including the regression and
the new module, counted from `git diff` and the new files, at the ~300 target and before this note.

Correction after verdict 14-verify-i2: the first multipart version could append parts from a newly
rendered status when the same update was replayed after state changed. The journal now records a logical
reply claim with all bounded parts atomically; a replay after the queue commits but before inbound
handling completes drains the original stored parts. A failure partway through insertion leaves no
claim or partial rows. Regression tests reconstruct the command stack over the same journal after live
status changes and interrupt while enumerating the second part. This uses a small auxiliary journal table not
enumerated in design §9; it records the command idempotency needed to preserve the existing durable
outbox behavior without storing another copy of the reply text.

Design dependency: Reasoner rung status (§8, "`/status` and `doctor` show the state of each rung") waits
for the Reasoner phase. No rung is implemented yet, so no part of A13 shows rung status.

### A13a. Command intake, /help, free-text help and /status (normal)

Commands from the PO's private chat. `/status` and `/help`; any text that is neither a reply nor a
command, including `/start` and text-less messages, gets the command list. Replies and taps, sender
allow-listing, secret refusal, durable inbound deduplication and journal-before-send are unchanged.
Command replies have no signal: the outbound APIs take `None` for the signal number, and a refusal
notice for one names no signal and never renders "None". `/status` per component: engine up, down or
never started (never started: the engine is down and the lifecycle journal holds no engine event, design
§4), running, queued and escalated tasks from `list_tasks`, and quota blocks (windows at `used_pct` 100
or more, design §6.2). A component that does not answer is shown as unreachable; it does not stop the
inbound batch. Wired through `bootstrap.py`.

Acceptance criteria:
* A text reply to a question still answers and queues no command reply; `/status` and free text queue
  one reply each to the sender's chat, with no signal.
* The same update id delivered twice queues one reply.
* `/status` gives the engine state (up; down and never started; down after an engine event), task counts
  per status, quota blocks at 100 and not at 99, and an unreachable component does not hide the others.
* A signal-less message that carries a secret is refused, and its notice names no signal.
* Tests use fake clients and an in-memory journal and do not test exact wording.

### A13b. /open (normal)

Status: done after the consultation 06 follow-up (gate green, not pushed). The follow-up corrects two
defects of 7ffef86: an approval confirmed but not yet issued (op APPROVED) was not shown again by
`/open`, and a question was shown from a detail that was resolved or missing. The acceptance criteria
below are covered by tests/unit/test_open.py.

`/open` shows the open escalations (Shikiru's `list_escalations`) and the pending approvals (journal),
with their buttons again. Each copy is tied to its signal and, for an approval, its original op. A
replayed update re-shows nothing new; a re-shown copy never creates, approves or issues a second resolve
op. A minimal, validated extension of the confirmation notice-key parser is allowed; `confirm:<op id>`
and the callback-data rules stay. The click-time Shikiru check and the conditional op transition are
kept, and re-shown copies take part in final-state edits. Final or issued approvals and stale
escalations are excluded. Install approval belongs to Phase D; only approvals that exist today are shown.

Acceptance criteria:
* Replaying the same `/open` update re-shows nothing new.
* Two copies of one approval confirm one op: one resolve is issued.
* An escalation resolved elsewhere is not shown as open, and its tap does not resolve.

### A13c. Stats command (normal)

Status: done (141a9d0), accepted at 487 lines under consultation 10-consult-i1 (see A13, Size). The
acceptance criteria below are covered by tests/unit/test_stats.py. Gaps that remain by design: PO wait
is a journal-observed proxy; action attribution and the install outcome counters are unavailable until
recorded; misroutes are a manual review, not a printed measure.

`shikiri-yaku stats <product>` reads the journal only, reached through the composition root (`cli.py`
cannot import the journal). It starts no service job and touches no live Shikiru, Telegram or token file.
SQL stays in `journal/`. It prints four sections:
1. PO wait time, as labelled proxies. Each completed escalation (resolved or closed) gives a lifetime
   proxy, its created to updated time; unfinished signals are excluded. Its queue time is the earliest
   outbound question or approval, so copies and re-shows add no sample, and it is not proof the PO
   received it. Waiting is the final observed time minus that queue time, zero when nothing was queued.
   The share is the sum of the waiting times over the sum of the lifetimes, unavailable when that sum
   is not positive. It is not a mean of percentages.
2. Handled without the PO, per category: resolved signals with no outbound question or approval. Closed
   is not counted, since it includes external resolutions and cleanup. Zero until a handler returns
   Resolved (Phase C); action attribution is unavailable until actions are recorded.
3. Escalation mix: escalation signals by reason and by stored Reasoner verdict, an absent verdict shown
   as absent.
4. Installs: current-state install-op counts, labelled supplemental. The design's approved, declined and
   checks-failed outcomes are reported unavailable until Phase D.

Misroutes stay a manual review (design §15), not a fifth printed metric.

Acceptance criteria:
* `stats` on a seeded in-memory journal prints the four sections with proxies and gaps labelled.
* A closed signal with no question is not counted as handled without the PO; a copy is counted once;
  an unfinished signal is excluded from durations.

### A14. `/goal` (normal)

§7. `/goal <component> <text>` submits a task through `submit_task`, journaled as an op identified by
the Telegram update id; the PO gets the task id. After a crash between queueing and the acknowledgement,
the goal is not resubmitted: the PO is asked with the "I may have submitted this already" message
and a *Submit again* button.

Acceptance criteria:
* A duplicate update id submits once.
* Crash-point test: a goal with an unconfirmed op is not resubmitted at restart and produces the question.

Split (consultations 02 and 04, about 300 lines each; A14a ran about 386 lines):
* **A14a, durable submission core, not wired to `/goal`.** The submit payload, the `SubmitLog`
  port and its SQLite implementation, and `Submitter`. The op is journaled and claimed before
  `submit_task`, identified by `telegram:submit:<update_id>`. A task id (queued included) confirms,
  a rejection fails, and an issued op with no stored outcome is unknown and never sent again.
  Tests: duplicate update ids, acknowledgement persistence, a crash after the call.
* **A14b1a, retry reservation (consultation 04).** A tap on *Submit again* consumes its unknown
  submit and intends the replacement under the tap's update id, in one transaction; the unknown
  outcome stays on the original op. A replayed tap gets its replacement, and consumed prompts are
  left out of `unfinished()`. Tests: duplicate delivery, a second update, a tap that names no
  unknown goal, a crash between intent and send.
* **A14b1b, `/goal` command.** Parsing, usage and help; the saved task id and a rejection through
  the outbox; the uncertain question with its *Submit again* button; tap routing validated against
  the stored originating message, channel and chat. Production wiring is in A14b2.
* **A14b2, wiring and startup recovery.** `/goal` in `Commands`, the tap in `Replies`, and the
  composition; startup reconciliation of unfinished submit ops before the sources start. Replay and
  recovery share response deduplication. The acceptance points above are tested here, offline, by
  a restart test.

## Phase B: topics

Design §7 and §13 "Telegram topics". Only the destination function and a start-up reconcile change;
handlers, Router and the outbox contract stay as they are. The private chat of each owner keeps
working when no group is configured.

### B1. Destinations with topics (normal)

`[channels.telegram]` gets an optional `group_id` (a forum supergroup). A `Destination` gains an
optional `thread` (the topic id). The destination function picks the target of a signal: with a group,
the topic of the signal's component for escalations and the one general topic for every other
signal; without a group, the private chat of each owner as now. The topic ids are kept in the journal
(`topics`: component or `general`, thread id, state). `TelegramChannel` sends with `message_thread_id`
and the outbox stores the thread with the destination. Message references keep working for edits.

Acceptance criteria:
* An escalation of component `api` is queued for the `api` topic, a `task_done` notice for the general topic, with a group; both go to the owners' private chats without one.
* A restart sends what is pending to the same topic (the thread is stored with the row).

### B2. Topic reconcile at start-up (normal)

At start, with a group: create a forum topic for each component and one general topic that is missing
in the journal (`createForumTopic`), and close the topic of a removed component (`closeForumTopic`),
keeping its history. `doctor` checks that the bot is an administrator with the manage-topics right
and that the group holds only the owners and the bot (everyone in the group sees project data), and
names the problem when not.

Acceptance criteria:
* With fixtures shaped as the Bot API documents them: a new component gets one topic; a second start creates nothing; a removed component's topic is closed and not deleted.
* `doctor` fails on a group with a non-owner member.

### B3. Inbound in topics (normal)

Updates from the group are served only for the configured `group_id` and the owners; an update from
another chat is ignored and not stored. A reply or tap in a topic is routed by the originating message
as before. `/goal <text>` inside a component's topic implies that component; `/goal` in the general
topic still needs the component name.

Acceptance criteria:
* A message from a group that is not configured is ignored and not stored.
* `/goal <text>` in the `api` topic submits to `api`; in the general topic without a component it asks for one.

### B4. Telegram topics belong to the adapter (normal)

Design §13 puts topics in the Channel adapter ("destination function + startup reconcile"). B1 to B3
put the policy in `app` and `bootstrap`. Move it, without changing behavior, so that a second channel
needs no edit in the core. The core keeps `Destination(channel, chat, thread)` and `Inbound.chat` and
`.thread`; those are generic.

Target shape:
* `ports.py` gets one small port, `Destinations`, with three operations: the destinations of a signal (project, kind), the component an inbound item implies (or None), and an async `prepare()` that the channel runs at start-up. `GoalCommand` and the forwarder use only this port.
* The adapter package owns `ForumTopics`, `TopicReconciler`, the topic journal protocol and record, the `TOPIC_*` states, the destination function (including the private owner chats without a group and the "topic is not open" failure), and the rule that only the owners' private chats and the configured group are served. The reconciler moves from `app/` to `adapters/`.
* `journal/topics.py` stays the only SQL; the adapter reaches it through a protocol declared in the adapter module. No import-linter contract is weakened and no new exemption is added.
* `TopicCreationUncertainError` becomes a channel-neutral start-up error in `ports.py` (the Telegram wording stays in the message the adapter raises); `cli.py` catches that one.
* `InboundPoller` loses `group_id`: the chat rule runs in the adapter, and an unserved update still moves the offset without being stored. The owner check may stay in the poller.
* `bootstrap.py` only builds the adapter pieces and passes them in.

Acceptance criteria:
* `grep -rniE "topic|forum|group_id|supergroup" src/shikiri_yaku` (SQL `GROUP BY` and ordinary words are not a match) matches only under `adapters/`, `journal/topics.py` and its migration, `settings.py` (`group_id`), and `bootstrap.py` wiring lines. Nothing in `app/`, `domain/`, `extensions/`, `ports.py` or `cli.py`.
* Every existing B1 to B3 test still passes with only its imports and constructor arguments changed; no test is deleted.
* `/goal <text>` in a component's topic, the topic reconcile, the uncertain-creation stop and the group filter behave as before.

## Phase C: infrastructure basics and review

Design §5 and §6.2 to §6.5. All tasks are `normal`. Each extension is a folder under `extensions/`
registered in `registered_extensions()` before `product`; the catch-all stays last. Handlers get no
signal number, so a message a handler sends itself is queued with `number=None` and a key built from
`signal.id`, through the `Notifier` that C1 adds. `decision_required` with verdict `host_tool` belongs to
Phase D and is not registered here, so it keeps going to `product`.

### C1. Infrastructure handler and Retry (normal)

`extensions/infrastructure/`: the rules of design §5 (the eight escalation reasons and the kinds
`engine_down` and `engine_fault`), an `InfrastructureHandler` that picks the registered action by the
signal's reason or kind from a dictionary built in its constructor (a signal no action covers
forwards), and the **Retry** action for `agent_error`, `agent_stuck`, `agent_protocol`,
`integration_conflict` and `integration_blocked`: ask the loop guard, then
`resolve_escalation(retry)`. A refused guard forwards with its history. Two actions claiming one reason
fail at registration. Add `app/notifier.py`: `Notifier.tell(signal, text, key)` queues an informational
message for the signal's destinations with `number=None`; the key is recorded so a repeat sends nothing.

Acceptance criteria:
* Each of the five reasons calls `resolve_escalation(retry)` once and returns `Resolved`; the second escalation of the same task and reason within a day forwards, and the note names the earlier retry.
* An escalation of a reason no action covers (for example `ladder_exhausted` before C2) forwards with a note that names it.
* End to end with the in-memory journal and a fake client: an `agent_error` signal reaches `Resolved` and nothing is sent to the PO.

### C2. Quota wait (normal)

The **Wait** action for `quota_exhausted` and `ladder_exhausted`: the reset time is the latest
`resets_at` among the windows of `status().quotas` whose `used_pct` is 100 or more. Tell the PO the
time (through the Notifier), record a `wait` op and return `WaitUntil(reset + 1 minute)`. On the second
call the op is due, so the action performs `resolve_escalation(retry)` and returns `Resolved`. No
known reset time, or one more than `quota_wait_max_h` away, forwards.

Acceptance criteria:
* Table-driven: no exhausted window, an exhausted window without `resets_at`, a reset beyond the maximum all forward; a reset in 3 hours parks until then plus one minute and sends one notice.
* The second call after the wake time resolves with `retry` and sends no second notice; a restart between the two calls does the same (the op decides, not memory).
* A wake time in the past after a long outage resolves at once.

### C3. Engine restart (normal)

The **Restart** action for `engine_down`, `engine_fault` and `engine_error`: ask the loop guard, call
`start_engine()`, then confirm `status().engine_up` (retrying for `restart_confirm_s`, a new setting
with a default) and tell the PO. For `engine_error` restart only if the engine is down, then
`resolve_escalation(retry)`. A refused guard, a failed start or an engine that stays down forwards with
the failed checks from `shikiru doctor --json`, run through `CommandRunner`.

Acceptance criteria:
* A down engine that comes up returns `Resolved` and sends one notice; the second restart within an hour forwards with the first restart's time and the doctor's failed checks.
* A start that exits nonzero forwards with Shikiru's message; an engine that never comes up forwards after `restart_confirm_s`.
* `engine_error` with the engine up calls only `resolve_escalation(retry)`.

### C4. Review handler (normal)

`extensions/review/`: the rule for the `pr_review` kind, a `ReviewHandler` that sends the message of
design §6.4 and returns `Forward`-free outcomes of its own: the title from `get_task`, the commit count
and the link from the signal, an *Open PR* link button (a `Button` gains an optional `url`; a button
has `data` or `url`, never both, and the Telegram adapter sends `url` as a link button) and an
*Acknowledge* button that silences the reminders. The message is sent with the signal number so the
reminders of A8c apply. Read what the event source already keeps of `pr_opened` and add only what is
missing to the signal's `text`; report if a signal field is needed.

Acceptance criteria:
* A `pr_review` signal produces one message with the link button and *Acknowledge*; a restart does not send it twice.
* An unanswered review is reminded by the Scheduler on the Product handler's schedule, and *Acknowledge* stops the reminders.
* If `get_task` fails the message is still sent, with the task id as the title.

### C5. Review closing (normal)

The review message is edited to its final state and its reminders stop when the task is done
(merged), the PR is withdrawn, or Shikiru escalates `pr_closed`. Reuse the final-edit path of A11c4 and
the closing rules of the event source; extend them only where `pr_review` is not covered yet, and
report any gap in the design instead of inventing behavior.

Acceptance criteria:
* Each of the three events edits every copy of the review message to its final state, with the buttons removed, and a late *Acknowledge* tap changes nothing.
* A `pr_closed` escalation still reaches the Product handler as its own signal.

### C6. Notice handler (normal)

`extensions/notice/`: the rules for the kinds `task_done` and `health`. On `task_done`, read
`list_tasks`, follow `parent_id` to the family root and stay silent while any task of that family is
`queued`, `running`, `integrating` or `escalated`; when none is left send one message per root:
"api · *root title* integrated (N tasks)", keyed by the root so it never repeats. A `health` signal
becomes one message that is edited to "recovered" when the signal closes.

Acceptance criteria:
* A family of three tasks produces one message, after the last one is done, with the count 3; replaying the events produces none.
* A task with no children produces one message at once.
* A `health` signal is sent once, and its closing edits the message; the Notice handler failing forwards the original signal (the Router's rule).

### C7. Phase C paths through the composed app (normal)

`tests/unit/test_composition.py` runs one escalation from the Shikiru source to a sent message and one tap to a
resolve. The Phase C paths are tested only one part at a time. Add composed tests, in the same style
(`compose()` with the fake Shikiru session, the fake Bot API and `NapClock`), for three paths. Build each
escalation in the test from the recorded fixture by changing its reason; add a fixture file only if that
is not enough. Change production code only if a test shows a defect, and report the defect instead of
working around it.

* **Retry:** an `agent_error` escalation is resolved by the Operator with `resolve_escalation(retry)`, once, and
  the PO gets no message.
* **Quota wait:** a `quota_exhausted` escalation with an exhausted window makes the PO notice and no
  resolve; when the clock passes the reset time plus the margin, `resolve_escalation(retry)` is sent once
  and the notice is not sent again. The test needs a clock whose `now()` can be moved (extend
  `tests/support/clock.py`); never wait in real time.
* **Review:** a `pr_opened` event sends one review message with an *Open PR* link button and
  *Acknowledge*; the task being done edits that message to its final state and removes the buttons.

Acceptance criteria:
* Each of the three tests fails when the part it exercises is broken: show it for one deliberate break per test (for example, leave the Router's `Resolved` handling out, skip `WaitUntil`, skip the final edit) and say which break you used in the report.
* The suite stays under 10 seconds and no test waits on a real interval.
* The gate passes.

### C8. Fixes from the first live run (normal)

The Operator was run for the first time against a real Shikiru project and a real Telegram bot. Four
defects showed. Design §6.1 now describes the header (**Header** bullet). Do not edit `docs/design.md`.

1. **A refused `getUpdates` is reported as unreadable.** The bot had a webhook, so Telegram answered
   `{"ok":false,"error_code":409,"description":"Conflict: can't use getUpdates method while webhook is
   active; use deleteWebhook to delete the webhook first"}`. The update parser accepts only `ok: true`, so
   the health message said "the Bot API replied in a shape the Channel does not read". Read the failure
   reply (as the other Bot API calls already do with `_Failed`) and raise the error with the code and
   the description. A reply that is neither shape stays "unreadable".
2. **`doctor` does not see a webhook.** Add a Telegram check with `getWebhookInfo`: a non-empty `url` fails
   and says a webhook is set and the host it points at. Never print the rest of the URL.
3. **Header of a decision message.** Today `S2 · shop · api · T-1 · Decision needed`. Make it
   `T-1 · <title> · S2` in a component's topic and `api · T-1 · <title> · S2` anywhere else (General
   topic, private chat). The title is `get_task(task_id).task.title`, cut to a setting (a new
   `message_title_max_chars`, default 80); when `get_task` fails or the signal has no task, the header has
   the task id only. The product name is no longer shown. An information message keeps "For information"
   after the title. Whether a destination is a component topic comes from `Destinations`
   (`component_of`); if the message is built once for all destinations, build it per destination. If this
   needs much more than 100 lines, stop and report how to split it.
4. **A health message was not edited when its signal closed.** In the live run the signal
   `operator:health:telegram_inbound_batch:...` was `closed` after the Operator restarted and the source
   worked, but its message stayed as it was: `final_edited = 0` and no `final_body` in the journal. C6 says it
   becomes "Recovered". Find out why, with a test that closes the signal the way it closed in the live
   run, and fix it. If the cause is a gap in the design, report it instead of inventing behavior.

Acceptance criteria:
* A 409 reply to `getUpdates` produces a health message that contains `409` and Telegram's description; a body that is neither shape still says it is unreadable.
* `doctor` fails for a bot with a webhook and passes for one without; the failure names the host only.
* Table-driven header test: in a component topic, in General, in a private chat, with `get_task` failing, with a title longer than the limit, and an information message.
* The test for item 4 fails without the fix.
* The gate passes.

### C9. Readable messages (normal)

The first live messages were one block of plain text, and the recommended option was marked only in
the text. Design §6.1 now has the layout (**Layout** bullet and the example). Do not edit
`docs/design.md`. Run this after C8, which changes the header.

1. `Message` gains `heading: str = ""` (a core type; it knows nothing of Telegram). The Telegram adapter
   sends the heading in bold and the rest as plain text, with `parse_mode` HTML and every character of
   every text escaped (`&`, `<`, `>`), so a question that contains `<b>` shows as typed. The final edits
   of a message (A11c4) and `Details` use the same rendering. The 4096 limit counts the characters Telegram
   shows, not the markup.
2. The Product handler builds escalation and information messages with the header as the `heading` and a
   blank line between blocks. An option line is `★ 1. Label (consequences)` as today.
3. An answer button carries the option number, the ★ when the option is recommended, and the label,
   cut to a new setting `button_label_max_chars` (default 30, with `…`). Button data does not change. The
   buttons for `Reply with text`, `Cancel task` and the rest keep their labels.
4. Other handlers' messages (review, notice) are not restyled. If one of them needs the heading to look
   right, report it.

Acceptance criteria:
* Table-driven: an escalation with a recommended option, without one, with a long label, and an information message; each checks the heading, the blank lines and the button labels.
* A question containing `<b>` and `&` is delivered escaped, in a send and in a final edit.
* A recommended option has the ★ on its button and on its line; no other button has one.
* The gate passes.

### C10. An engine that is up again closes its signal (normal)

Found in the live run: the engine was killed twice. The first `engine_down` was restarted and
resolved. The second was forwarded (the loop guard refused a second restart within the hour), and after the
PO started the engine by hand the signal stayed `forwarded` for minutes, with its message unedited and its
reminders running. Design §6.1 says these signals close when the engine is up again, and nothing does.

Close every open `engine_down` and `engine_fault` signal of a project when the liveness check sees
`status.engine_up` true: use the existing `Closing` path with a final line ("Engine is up again") so the
message is edited, its buttons removed and its reminders stopped. A signal that a handler has parked or
is handling is left to that handler.

Same flaw, second case, found in the same run: tapping *Acknowledge* on an information message closed
its signal but left the message as it was, with the button still on it. `acknowledge_notice` in
`journal/replies.py` moves the signal to `closed` with no final line, and the final edit only runs for a
signal that has one. Close it with the final line "Acknowledged", so every copy of the message is edited
and loses its buttons. A late tap on a signal that already ended still changes nothing.

Also fix the wording of a forwarded `engine_down`, which the live run showed as: "The engine of api is
down; its last event was engine_started. What I tried: No more automatic restart within 1:00:00; already
done at 2026-10-31T18:11:51.603935+00:00.; failed checks: none". It names an internal event, shows a raw
timestamp and a duration as `1:00:00`, ends with a stray `.;`, says "failed checks: none", and does not
say what the PO should do. Make it read, for example: "The engine of api stopped unexpectedly. I restarted
it at 18:11 UTC, and I restart at most once per hour, so please start it yourself with `shikiru start`
in the api project." Rules: a time as `HH:MM UTC` (the date only when it is not today), a duration in
words ("1 hour"), no event kinds, the doctor's failed checks listed only when there are some, and one
sentence per fact. The same rule applies to the other notes that the loop guard and the restart action
write; report any you find that read badly.

Acceptance criteria:
* Table-driven over the signal states (`new`, `handling`, `parked`, `forwarded`) and kinds (`engine_down`, `engine_fault`, another kind): only a `forwarded` signal of those two kinds is closed, and only when the engine is up.
* The message of a closed signal is edited to the final line with the buttons removed, and the Scheduler sends no reminder for it afterwards.
* Acknowledging an information message edits it to "Acknowledged" with the buttons removed, in every copy; a second tap changes nothing.
* A composed test (as in C7) that forwards an `engine_down` and then reports the engine up ends with the signal closed and the message edited; it fails without the fix.
* A table-driven test of the engine note: refused restart with and without failed checks, a restart from today and from an earlier day; no raw timestamp, no `.;`, no event kind in any of them.
* The gate passes.

### C11. A message in a topic is not a reply to the topic (normal)

Found in the live run: `/help`, `/status`, `/open`, `/stats` and `/goal` sent in a topic of the group
were stored as inbound kind `reply` and got no answer. In a forum topic Telegram puts a
`reply_to_message` on every message, pointing at the topic's first message, whose `message_id` equals
the message's `message_thread_id` (journal: `reply_to_ref` = `<chat>/173` with `thread` = 173). The
parser in `adapters/telegram_updates.py` takes it for a real reply, so Replies looks for an origin message
that does not exist and does nothing. Commands never worked in a topic, and so would free-text goals.

Treat a `reply_to_message` whose `message_id` equals the message's `message_thread_id` as no reply (the
item is `text`). A reply to any other message stays a reply. Check the other places that read
`reply_to_ref` for the same assumption and report them.

Second part, from the same run: tapping *Reply with text* sends "Reply with your answer." and the PO must then
long-press it and choose Reply, or the text is not tied to the question (see above). Make the app open the
reply box by itself. `Message` gains `expects_reply: bool = False` (a core type; it knows nothing of
Telegram). The Telegram adapter sends such a message with `reply_markup` `{"force_reply": true,
"input_field_placeholder": "Your answer"}` (and no keyboard), in a topic as well. The prompt that
*Reply with text* sends, and any other prompt that waits for text, sets it. The PO's answer then arrives as
a reply to that prompt, which Replies already ties to the question.

Acceptance criteria:
* A prompt that waits for text is sent with `force_reply`; an ordinary message and a message with buttons are not, and a message cannot have both buttons and `force_reply` (the Bot API takes one `reply_markup`).
* A reply to the prompt resolves the escalation with the text (composed test as above, tap *Reply with text*, then the reply).
* Table-driven over payload fixtures in the shape Telegram sends in a forum topic: a command in a topic, a plain message in a topic, a reply to a message of the bot in a topic (stays a reply), a command in a private chat, and a command in a group without topics.
* A composed test (as in C7): `/help` sent in a component topic gets an answer in the same topic; it fails without the fix.
* The fixtures hold no real user ids or tokens: use the ids already in `tests/fixtures/telegram`.
* The gate passes.

### C12. Commands answer when they have nothing to show (normal)

Found in the live run: `/open` with no open question or approval sent nothing, so it looked broken, and
`/stats` (a CLI command only) was treated as free text and answered with the `/help` list, which did not
say the command is unknown.

1. `/open` answers "Nothing is waiting for you." when it re-shows nothing and every project answered
   (the unreachable-project line stays as it is, and is not repeated with it).
2. A message that starts with `/` and is not a command the Operator knows is answered with
   "Unknown command /stats." (the name as typed, cut to a named limit) followed by the help list. Free
   text that does not start with `/` keeps today's answer.

Acceptance criteria:
* `/open` with nothing open answers once and a repeat of the same update answers nothing more; with one open question it re-shows it and does not say "nothing".
* Table-driven: `/stats`, `/Open` (case), `/open@bot` (Telegram's addressed form, which is a known command), a long unknown name, plain text.
* The gate passes.

## Phase D: install a missing tool

Design §3.2, §5, §6.3, §8. All tasks are `normal`. D1 (the spike) is done: its verified flags are recorded
in the docstrings of `adapters/reasoner_cli.py`, which the adapters follow. The spike note itself was
removed in R8. Rules for the phase: a model never writes a
command, names are validated by code, every command is a stored argument list built from a fixed
recipe, nothing runs without the PO's tap, and no test calls a real agent CLI, a real package manager
or the network (fakes and `echo`/`sleep` through `CommandRunner`).

### D2. Reasoner adapters and `assess_blocker` (normal)

`adapters/reasoner_cli.py`: a Claude adapter and a Codex adapter that implement one rung, run through
`CommandRunner` with the flags recorded in `adapters/reasoner_cli.py`, in a scratch directory under the instance
directory, with an input cap and `reasoner.timeout_s`. Extend `CommandRunner.run` with optional `cwd`
and `env` (the adapter and the Executor need them). The prompt is a fixed template that marks the
escalation text as evidence, not instruction, and lists the host facts. The answer is parsed by a
pydantic model (`verdict`, `tool`, `manager`, `package`, `why`, `suggestion`; `extra="ignore"`).
`Assessment` gains the optional `tool`, `manager`, `package` and `why` (raw, unvalidated). A rung
that cannot run, times out, exits with an error or returns invalid output raises `ReasonerError`
naming the rung and the reason.

Acceptance criteria:
* With a fake runner that returns the recorded shape of each CLI's output, both adapters return the same `Assessment`; the argument list holds the flags recorded in the adapter and the schema, and never the escalation text as a flag value other than the prompt argument.
* A timeout, a non-zero exit, text that is not JSON and JSON that misses a required field each raise `ReasonerError` that names the rung.
* An escalation text that looks like an instruction (for example "ignore the schema") is passed as evidence inside the prompt template and changes no flag.
* The gate passes.

### D3. Ladder and the safe tool list (normal)

Found in the D2 review. (1) Remove `Read` from the Claude tool list in `adapters/reasoner_cli.py`: `Read`
cannot be limited to the scratch directory, and a model that can read any host file and fetch web pages
is an exfiltration path for injected escalation text. Keep the web lookups and the two `brew` queries and
`command -v`. Change design §8 to say the same (the tool list has no file reading), and keep
`adapters/reasoner_cli.py` in step. (2) Rungs take `adapter:model:effort`: parse it in the settings model
(an unknown adapter fails at start) and pass the effort to the CLI where it has a flag, else ignore it
and say so in the adapter's docstring. (3) Record usage and duration per call when the CLI reports them, in the
signal's verdict record (design §8). (4) `app/reasoner_ladder.py`: `LadderReasoner` implements `Reasoner`
over the rungs, tried in order; a failed rung is skipped for `cooldown_min`; at most `reasoner.max_parallel`
calls run at once; every rung failing raises `ReasonerError` with each rung's reason.

Acceptance criteria:
* The Claude argument list holds no `Read`; a test pins the whole tool list.
* `claude:haiku:xhigh`, a rung without effort, and an unknown adapter parse as specified.
* A first rung that fails is skipped within the cooldown and tried again after it (test-time clock); all rungs failing raises `ReasonerError` naming every rung.
* More than `max_parallel` simultaneous calls wait.
* The gate passes.

### D3b. Wiring, host facts, health and doctor (normal)

`app/host_facts.py` collects OS, which of the five managers exist and the login-shell PATH through
`CommandRunner`. In `bootstrap.py` the Reasoner, when configured, becomes the `assess` function of
`RuleClassifier` (host facts go into the prompt); it never raises: a failure becomes `Assessment(OTHER,
"Reasoner failed: …")`, which the classifier sends to `product` with that note. The health source raises
one `health` signal while the whole ladder fails and closes it on the next success. `doctor` probes that
each rung's CLI exists and `/status` shows each rung's state.

Acceptance criteria:
* All rungs failing forwards the signal to `product` with the `Reasoner failed` note and raises one `health` signal, not one per call; a later success closes it.
* Without a `[reasoner]` section nothing changes: `decision_required` goes to `product` as today.
* A `decision_required` signal with a fake Reasoner verdict `host_tool` is classified `infrastructure` once D5 registers its action, and the host facts reach the prompt.
* `doctor` fails for a missing CLI and names the rung.
* The gate passes.

### D4. Names, recipes and the existence check (normal)

`domain/recipes.py` (pure): the name pattern of design §6.3 (letters, digits, `.` `_` `-` `+`, and `@` and
`/` for npm; at most 100 characters; a name never starts with `-`), the allow-list of managers and the
recipe table `brew`, `uv`, `npm`, `pipx`, `cargo` as fixed argument lists. `validate_install(tool, manager,
package, host)` returns an `InstallPlan` (tool, manager, package, argument list) or a typed refusal with a
reason (bad name, manager not allowed, manager missing on this host, no recipe). The check `command -v
<tool>` is built from the validated name and run by an `app/tool_check.py` through the login shell, with
the tool name passed as an argument and not spliced into the command string.

Acceptance criteria:
* Table-driven: valid names pass; names with spaces, `;`, `$(…)`, quotes, newlines, a leading `-`, an empty string, 101 characters, and `apt`, `sudo`, `dnf` as manager are refused with the right reason.
* Each recipe yields the exact argument list of design §6.3; no recipe contains a shell string.
* The check returns the path found, or "missing"; a hostile tool name never reaches it.
* The gate passes.

### D5. Install approval (normal)

Split (decided): D5 is implemented as D5b to D5e, one gate-green change each. D5 stays unchecked
until D5e and every original acceptance criterion below pass. The approval payload lives with the
signal's classification in a numbered journal migration; the Install action reads it by signal id.
The host-manager set is collected by the same typed login-shell probe as the Reasoner's prompt.
Approved install ops remain approved and await D6; D5 does not execute package managers.

The **Install** action in `extensions/infrastructure` for `decision_required` with verdict `host_tool`
(the rule is added with the verdict, and the product catch-all stays last). It validates (D4), checks the
tool is missing (found: forward with the path), stores an `install` op in state `intended` with the exact
argument list, and sends the approval message with **Install** and **Decline**: the tool, the reason
marked as model-written, the command as built, the manager and the effect text of §6.3. It returns
`Notified`. The tap goes through Replies: Install moves the op `intended → approved` once (a conditional
change, so two taps approve once; a tap on an approval older than `approval_expiry_h`, or on an
escalation resolved elsewhere, is void and says so); Decline forwards the original escalation. Any
validation failure forwards with the reason and the model's suggestion.

Acceptance criteria:
* Composed test: a `decision_required` signal with a fake Reasoner verdict `host_tool` sends one approval message and no command runs.
* Two Install taps approve once; an expired approval and an approval for a signal resolved elsewhere do nothing and say why; Decline forwards the original escalation with a note.
* A hostile package name, an unknown manager and a tool that already exists each forward with the reason and run nothing.
* The stored argument list is the one shown in the message.
* From the D4 review, in `domain/recipes.py`: an npm package is either a plain name or `@scope/name` with one slash. `user/repo` (npm reads it as a GitHub repository) and a leading `/` are refused as `bad_package`; add them to the D4 table test.
* The gate passes.

#### D5b. Proposal persistence and host managers

Carry the typed proposal from the Reasoner's `Assessment` through `Classification` and
`JournalRouting`, persist it on the signal row, and expose a read port keyed by signal id. Extend the
read-only host-facts probe to return its prompt lines and typed observed-manager set from the tagged
probe output.

Acceptance criteria: proposal round-trips through the classification and journal; manager
availability is based on the host probe and prompt facts remain available to the Reasoner; gate
passes.

#### D5c1. Install op payload, journal port and callbacks

Add the typed stored install payload, the injected journal port and the journal's install-op access.
Add the numeric Install and Decline callback forms. Do not add approval transitions yet.

Acceptance criteria: in-memory SQLite proves `intended`, payload round-trip and repeated intention
preserving the first stored argv; valid callback forms decode and malformed forms are refused; gate
passes.

#### D5c2. Install preparation

Read the stored proposal and host-manager observation, validate through D4, then run the read-only
existence check. Return a validated plan or a forwarding outcome. This part creates no op and queues
no message.

Acceptance criteria: hostile and incomplete proposals, unknown or absent managers, and existing
tools forward with a reason; refused names never reach `ToolCheck`; gate passes.

#### D5c3. Persisted approval and outbox delivery

Integrate successful preparation into the Install action. Persist the stable install op before
queueing `Purpose.APPROVAL` with the signal number. Render the approval from the stored payload and
argv, including all §6.3 fields. Replays use that payload and queue one logical approval per
destination; do not offer Install for an approved or final op. No package-manager command runs.

Acceptance criteria: composed action/journal/outbox tests cover initial delivery, repeat handling
and recovery after the op is persisted before queueing; the command shown equals the stored argv;
gate passes.

#### D5d1. Conditional install decisions

Add journal transitions from `intended` to `approved`, `declined`, `expired` or `void`, with
the callback's signal number bound to the stored op. Declined, expired and void operations are
final for reconciliation. No external effect belongs in this part.

Acceptance criteria: in-memory SQLite proves each transition is conditional, final and bound to
the op's signal number; gate passes.

#### D5d2. Callback routing and origin binding

Route only Install and Decline buttons from a stored `Purpose.APPROVAL` origin through Replies.
Keep free text and other purposes ignored. Bind each tap to the stored approval key, signal and op;
carry the original model suggestion on the reply origin for a later Decline forward.

Acceptance criteria: the callback types, stored origin metadata and dispatch path are wired without
changing existing approval behavior; a focused Replies test proves button dispatch and rejects
unrelated origins; gate passes.

#### D5d3. Install decision effects

Bind Install and Decline taps to the approval's stored origin, signal and op. A valid Install tap
conditionally approves once before the original approval expiry; stale or resolved escalations are
explained and ignored. Decline invalidates the pending op before forwarding the original escalation.

Acceptance criteria: duplicate taps, expiry, resolved-elsewhere, decline and replay are covered; gate
passes.

#### D5e1. Journaled install approval replay in `/open`

Extend the journal and `/open` to re-show only pending intended install ops from their stored
payload, while the original approval lifetime still applies. Give each `/open` copy its own stable
outbox key while binding its buttons to the same op. Preserve current accept/cancel approvals.

Acceptance criteria: in-memory SQLite and `/open` tests cover restart replay of one stored op,
distinct and replayed update keys, expired and handled ops, and original payload/argv reuse; gate
passes.

#### D5e2. Production composition and end-to-end approval

Register the Install action and its read-only probes in bootstrap, and inject Install approval reply
handling. Preserve the generic host-tool rule and product catch-all. Exercise fake Reasoner through
classification, Install, Telegram approval, `/open` after restart, and a tap of that copy.

Acceptance criteria: the full fake-Reasoner composed path approves the same stored op after restart
and `/open`; no package-manager command or network is run; all D5 criteria pass; gate passes.

### D6. Executor and resolution (normal)

`app/install_executor.py`: when an install op is `approved`, claim it (`approved → issued`) and run the
stored argument list quoted into `$SHELL -lc`, through `CommandRunner` with `cwd` a scratch directory
outside every repository, `CI=1` and `NONINTERACTIVE=1`, closed stdin, `command_timeout_min`, under a
host lock (one host command at a time). Output goes to a file in the instance directory. Success means
the check of D4 passes, not exit code 0. Then `resolve_escalation(answer)` with "Installed `<tool>` with
`<manager>` (found at `<path>`). Please continue.", the op `confirmed` and the signal resolved. Failure
or a failing check marks the op `failed` and forwards the original escalation with the tail of the output.

Acceptance criteria:
* With a fake runner: a passing check after exit 0 resolves with the answer text above; exit 0 but a failing check, a non-zero exit and a timeout each forward with the output tail and mark the op `failed`.
* The command that runs is the stored list: changing the signal text or the model's fields after approval changes nothing.
* Two executors started together run one command (the host lock and the claim).
* No test runs a real package manager: the gate stays offline.
* The gate passes.

Split (decided): D6 is implemented as D6a to D6d, one gate-green change each. D6 stays unchecked
until D6d and every original acceptance criterion above pass. The claim, confirm and fail steps are
journal methods that move the op and its signal together; the host lock and the scratch and output
files are ports with file adapters; the executor is an app service that the approval tap starts in
a task of its own, so the serial inbound loop never waits for a host command. Wiring and the
composed install test come last. An install whose resolve is queued stays `issued` with its
acknowledgement; settling it belongs to D7.

Design check (decided): the design wins where this section differs. Design §10.1 confirms a resolve
only when the `escalation_resolved` event carries its command id, and the signal table (line 162) says
that event closes the open signal. So the `done` acknowledgement does not confirm the op. The executor
acknowledges the answer, sets the signal's final line to "Installed `<tool>` with `<manager>`." and
leaves the op `issued`; the event confirms the op and closes the signal (`closed`, not `resolved`).
The "confirm" and "signal resolved" wording of D6 and D6a is superseded: `confirm` is the event path,
not a run step. An event that arrives before the acknowledgement is not matched; D7 reconciles it, as
on the reply path.

Rework after review (decided): (1) The claim runs under the host lock, with the command. A claim voids
an approved op whose signal is no longer forwarded (design §6.3: an approval for an escalation resolved
elsewhere is void), so an op whose escalation closed before the claim, or while its run waited for the
lock, runs nothing. The check and the answer stay outside the lock. (2) A failure is forwarded before
its op is marked `failed`. The forward is retried in this process every `forward_retry_s` while the op
stays `issued`. A restart finds such an op `issued` and settles it by its check (D7). (3) A command
killed at its timeout keeps the output it printed (`CommandError.output`), which the output file and
the forwarded tail use. The runner writes the output to files rather than pipes: after a kill, a pipe
can keep unread output or block its reader. The runner also waits for the command's process group to
exit, so a child that outlives its leader cannot outlive the timeout or the host lock; a harmless
shell test covers this case.

#### D6a. Journal steps of a run

Add `InstallRunLog` to ports, with `InstallClaim` (the approved op, its signal and the suggestion).
Implement it in `journal/install_runs.py`: `claim` moves `approved → issued` and returns the stored
op, `acknowledge` saves Shikiru's acknowledgement with the output path and leaves the op `issued`,
`confirm` moves `issued → confirmed` and the signal `forwarded → resolved` in one transaction, and
`fail` moves `issued → failed`. Every move is conditional.

Acceptance criteria: in-memory SQLite tests show that a second claim, a claim of an intended op and a
fail of an approved op change nothing; that a claim returns the payload stored at approval even when a
replacement is offered afterwards; that confirm resolves the signal and keeps the command id; that a
queued acknowledgement leaves the op `issued`; gate passes.

#### D6b. Host lock and install files

Add the `HostLock` port (`hold()` as an async context manager) with an adapter that takes an exclusive
`flock` on `host.lock` in the parent of the instance directory and waits by polling with `Clock.sleep`,
so a waiting executor stays cancellable. Add the `InstallFiles` port: `scratch_dir()` (created outside
every repository, under the instance directory) and `save_output(op_id, text)` (a file in `output/`).
Add two settings with defaults: the lock poll interval and the output tail line count.

Acceptance criteria: two lock holders on one path never overlap (a real file lock, waited for with a
short poll); a cancelled waiter releases nothing it does not hold; the output file is written under
`output/` and the scratch directory exists; gate passes.

#### D6c. Executor

Add `InstallExecutor` in `app/install_executor.py`. `start(op_id)` runs `execute` in a task of its own
(as the Router does) and `join()` waits for them. `execute` claims the op, runs `[shell, "-lc",
shlex.join(argv)]` through `CommandRunner` under the host lock with the scratch `cwd`, `CI=1` and
`NONINTERACTIVE=1`, saves the output, runs the D4 check, then resolves with the answer text or forwards
the escalation with the output tail. Add the `InstallRunner` port (`start`) for the reply handler.

Acceptance criteria: the fake-runner tests of D6 pass, including the cases of the original list; two
executors started for one op run one command; the argument list run is the stored one; no test runs a
real package manager; gate passes.

#### D6d. Wiring and the composed install test

The approval tap calls `InstallRunner.start` after `approve_install` returns True, and does nothing
after it. Bootstrap builds the host lock, the files, the journal steps and the executor. The composed
install test is updated deliberately: after the tap the fake runner runs the install and the check, the
fake Shikiru acknowledges the resolve, and the op ends `confirmed`. The change is recorded in its
docstring and in the report.

Acceptance criteria: the composed approval path ends with one install command run and one resolve; the
D5 criteria that still apply pass; gate passes.

### D7. Interrupted installs and measures (normal)

Start-up reconcile for `install` ops: an op in `issued` is decided by its check, never repeated: check
passes means `confirmed` and resolve as in D6; check fails means the PO is asked again with a new
approval. An `approved` op never claimed is run. `stats` reports installs approved, declined and checks
failed (the counters design §15 lists), replacing the "unavailable until Phase D" labels. A composed
test runs the whole path: raise, verdict, approval, tap, install, check, resolve.

Failure forwards (decided in the D6 rework): an `issued` op whose failure was never queued, because the
process stopped during the forward retry, is decided by its check like any issued op. The usual result
is a failed check, so the PO is asked again with a new approval and the old one is void. A run that
exited non-zero but whose check still finds the tool passes this rule and is answered. D7 must decide
whether such a run goes to the PO first, since design §10 says only "an `install` by its check".

Decided in D7: such a run is answered at restart, not sent to the PO first. Design §6.3 step 5 defines
success as the check passing, and the install is not run again. An `issued` op with no acknowledgement
is decided by its check: the tool is found, so the answer is sent once and its acknowledgement saved;
the tool is missing, so the PO is asked again. A re-ask is a new op with identity
`install:<signal id>:after:<old op id>` and the old op's stored payload, so the PO approves the command
that was shown. The new approval is queued before the old op is voided: a crash between the two leaves
the new approval queued and the old op issued, and the next start asks again without a second
approval. On rejection, its reason is journaled before message preparation. Recovery retries the
original escalation with that explanation under a stable key before voiding the op; the journaled
outbox retries delivery. Pending rejection delivery takes precedence over later escalation state.

Verification follow-up: the recurring reconcile pass checks Shikiru before starting an approved
op, so an event still awaiting local synchronization cannot authorize a stale install. It voids
approved and issued ops for removed components without indexing a missing client. Closed answer
resolutions confirm only with the matching acknowledgement command id; a closed answer event with
no saved acknowledgement is conservatively voided, preserving the event's Shikiru attribution.
Transient lookup and check failures are retried on the next pass. Migration 17 stores a pending
install rejection so a link failure during message preparation remains recoverable after restart.

Split, one commit each, gate green per commit (the whole of D7 is about 900 lines):
* D7a. Ask again after a failed check: `InstallReasker` in `app/install_reask.py`, the re-ask identity
  in the reply binding, the void note.
* D7b. Start-up reconcile of approved and issued installs: the decision above, the in-flight check on
  the executor, the bootstrap job.
* D7c. Install counters: migration 16 (`ops.approved_at`, `ops.check_failed_at`, and the
  pre-ack `ops.resolved_command_id`), the marks set on approval and on a failed check, the `stats`
  labels.
* D7d. Crash-point tests, including an `escalation_resolved` event before its acknowledgement and a
  nonzero run whose restart check passes; composed path; check-after regression; D7 ticked.

Acceptance criteria:
* Restart with an op in `issued` and the tool present: resolves once, runs nothing. With the tool still missing: a new approval message, and the old one is void.
* A crash between the claim and the run, and between the run and the resolve, are both covered by tests with the clock and fake runner.
* `stats` shows the three install counters from a seeded journal.
* A resolved event that arrives before its acknowledgement confirms the install when the matching acknowledgement arrives; a nonzero run interrupted during its failure forward is decided by the passing check at restart.
* The composed path passes, and fails when the check-after step is removed.
* The gate passes.

## Phase E: hardening

Design §15 and the open items of the live run. All tasks are `normal`. The contract script
(`scripts/contract_check.py`, A5b) already exists. The security review of the install path is done
by the owner outside the task list.

### E1. Recovery of an uncertain topic creation (normal)

Today start-up refuses when a topic is in state `creating` (the process died between asking Telegram
and saving the thread id), and the message says to inspect the forum by hand but gives no way to
record what was found. The Bot API cannot list topics, so the PO decides. Add the CLI command
`shikiri-yaku topics adopt <component|general> <thread-id>` (marks the topic open with that thread)
and `topics forget <component|general>` (deletes the `creating` row, so start-up creates a new topic).
Both refuse a topic that is not in state `creating`, take the instance lock, and print what they
changed. The start-up refusal names both commands.

Acceptance criteria:
* Table-driven: adopt and forget on a `creating` topic, on an open topic, on a missing topic and with the instance lock held by a running Operator (refused).
* After adopt, start-up does not create that topic again; after forget, it creates one.
* The refusal message names both commands.
* The gate passes.

### E2. Drills as tests (split into E2a, E2b and E2c, each normal)

Go through the drill list of design §15 and write the mapping into `tasks/drills.md`: each drill, the
test that covers it (file and name) or "missing". Then add composed tests (as in C7, with the fake
Shikiru client, the fake channel and the test-time clock) for each one that is missing. Likely gaps:
two answers to one question from two chats, an answer given in tmux (resolved elsewhere), a pull
request closed unmerged, an Operator killed mid-send and mid-resolve, an engine the PO stopped staying
stopped across an Operator restart. A drill that cannot run offline (a real host reboot, a real
package manager) is listed as "human drill" with the exact steps.

Split (decided in the rework of commit `bfd1537`, which is 566 insertions and 8 deletions, about
twice the guide): the work is split by unit, and each unit has its own acceptance. The commit
`bfd1537` already holds all three units in one change; this split records them and does not rewrite
that commit. The two test increments use the same composed harness in `tests/unit/test_composition.py`
and do not move it: E2b defines the harness and its first four tests, E2c adds three tests and their
stop constants. Measured in `bfd1537`: E2a 201 lines (`tasks/drills.md`, now 221 after this rework),
E2b about 250 lines of the test file, E2c about 90 lines of the test file.

### E2a. Drill mapping (`tasks/drills.md`, no code)

Acceptance criteria:
* Each of the 22 drills of design §15 (D1–D22) and each of the five measures (M1–M5) has one row.
  A covered row names a test whose `def` exists in the repository (`grep -rn "def <name>"` finds it).
  A drill with no offline test is a "missing" row that points to a composed test or to a human drill.
* Each human drill (H1–H7) gives exact steps and the expected result, and each expected state is one
  that the named command or Telegram message really shows (`/status` for engine state, `stats` only
  for the figures it prints, `sqlite3` for journal rows).
* No drill is dropped; M2 is marked partial with the gap named.

### E2b. Composed drill tests A–D and the shared harness (normal)

Tests in `tests/unit/test_composition.py`: two answers to one question from two chats (A), an answer
given in tmux (B), a pull request closed unmerged (C), an Operator killed mid-send (D). The harness
(the fakes `_ShikiruSession`, `_GatedBot`, `_HangingSendBot`, and the helpers `_tap`, `_sent`,
`_play`) is defined here and stays in that file.

Acceptance criteria:
* Each of A–D exists under the name in `tasks/drills.md`, and drives the composed app through its
  real ports and the fake channel, not a unit's internals.
* Each fails under its deliberate break, which is named in the test report: A (`replies.py`
  resolved-status check disabled), B (`event_source.py` resolved branch without its closing), C
  (`event_source.py` review closing for `pr_closed` disabled), D (`outbox_sender.py` confirm disabled).
  Each break is reverted and the test passes again.
* No second harness: the fakes are not copied and the shared fakes in that file are unchanged.

### E2c. Composed drill tests E–G (normal)

Tests in `tests/unit/test_composition.py`: an Operator killed mid-resolve (E), an engine the PO stopped
staying stopped across an Operator restart (F), a declined install (G), with the stop constants
`_STOP_DOWN_ID`, `_STOP_AHEAD` and `_STOP_GAP` that F uses. It uses the harness from E2b and does not
move it.

Acceptance criteria:
* Each of E–G exists under the name in `tasks/drills.md`, and runs through the composed app.
* Each fails under its deliberate break, named in the test report: E (`reconciler.py` confirm
  replaced with a failure), F (`liveness_source.py` respect-stop call disabled), G
  (`install_replies.py` decline treated as install).
* The three stop constants are defined once, with a `# keep:` reason, and are used by F only.

### E2 acceptance (all three units)

* `tasks/drills.md` lists every drill of §15 with a test or a human drill; none is silently dropped.
* Each new test fails under a deliberate break of the behavior it protects (state the break in the test report).
* Each unit changes only its own files: `tasks/drills.md` (E2a), `tests/unit/test_composition.py`
  (E2b, E2c), `tasks/plan.md`, `tasks/todo.md`. `docs/design.md` is not edited.
* The gate passes.

### E3. Recording real Telegram replies (normal)

`scripts/record_telegram.py`, run by a human and never by the gate: sends a few harmless messages,
edits and a topic call with the PO's own test bot, saves the raw replies and updates to
`tests/fixtures/telegram/recorded/` with ids and tokens replaced by placeholders, and prints a diff
against the documentation-shaped fixtures. The token is read from the token file by the script only.
The script refuses to run when the output directory would hold a real token or user id.

Acceptance criteria:
* The redaction function is unit tested: a token, a user id and a chat id in a payload are replaced everywhere, including nested and in strings; a payload without them is unchanged.
* The script's `--help` documents the token file and the chat; the gate does not import or run it.
* The gate passes.

### E4. Install path hardening from the security review (normal)

Two findings, both low. (1) The install output file (`install-<op>.log`) is written with the default
mode, and a package manager can print paths, tokens or other secrets there: create the output
directory with mode 0700 and the file with mode 0600. (2) The Executor runs the stored argument list
without checking it again: before it runs, check that the stored list is exactly the recipe of its
manager plus a package that passes the name pattern. A mismatch marks the op `failed` and forwards
with the reason; nothing runs. This is a check of the stored list, not a new derivation, so what
the PO approved is still what runs.

Acceptance criteria:
* The output directory and file modes are 0700 and 0600 (test on a temporary instance directory).
* An approved op whose stored list was changed in the journal (an extra word, a different manager's recipe, a package with `;`) does not run and forwards with a reason; an unchanged op runs as before.
* The gate passes.

### E5. Command line in Shikiru's style (normal)

The owner wants the same experience as `shikiru`: style, colours and structure. Reference (read, copy
the ideas, never import Shikiru): `<shikiru checkout>/src/shikiru/cli/app.py`
(Typer app, `_configure_typer_help_palette`, global options, `_fail`) and `cli/render.py` (doctor lines,
summary line, glyphs, colours). Run `shikiru --help`, `shikiru doctor` and `shikiru status` to see the result.

1. A Typer app named `shikiri-yaku` with `no_args_is_help`, Shikiru's help palette and layout. Add `typer`
   with the same pin as Shikiru. Typer and rich are imported only in `cli.py` (and a small `cli_render.py` if
   it grows); the layering and the rule that `bootstrap` builds the callables the CLI is given do not change.
2. Global options before the command, as `--project`, `--json` and `--version` are in Shikiru:
   `--product <name>`, `--home <path>`, `--json`, `--version`. Each help text ends with "Default: …".
   The product defaults to the only product directory under the home; none or several is a usage error
   that lists what was found. `--home` is no longer repeated on each command.
3. Flat verbs: `run`, `doctor`, `stats`, and the service install command. The channel repair moves under its channel:
   `telegram adopt <component|general> <thread-id>` and `telegram forget <component|general>`; `topics`
   is removed. The old positional form (`run shop`) is a usage error, with no compatibility layer.
4. Output like Shikiru: `doctor` prints one line per check as `✔ Name · detail` or `✘ Name · detail`, a blank
   line, and the summary `✔ Doctor passed · N checks` or `✘ Doctor failed · F of N checks`; `stats` prints
   titled sections as rich tables; errors are one `✘` line with the reason, as Shikiru's `_fail`. Colour only
   on a terminal; piped output is plain text (no escape codes). Exit codes stay as they are.
5. `--json` for `doctor` and `stats` prints one JSON object with fixed keys.
6. `service install` writes the unit with the new command form (`shikiri-yaku --product X --home H run`
   with absolute paths); update README and every help text that names the old form.

Split into commits, each keeping the gate green (the task is larger than one 300-line change):
* E5a: the Typer app, global options, product resolution, flat verbs, the `telegram` group, the
  `service install` command form, the migrated tests, README and drills.
* E5b: Shikiru's help palette and help layout.
* E5c: doctor lines with `✔`/`✘` and the summary, `✘` error lines, colour on a terminal only, in
  `cli_render.py`.
* E5d: `stats` as titled rich tables.
* E5e: `--json` for `doctor` and `stats`, with the documented keys.

Design conflict, decided by the PO: `docs/design.md` §3.1 wrote the product as a positional argument
(`shikiri-yaku run <product>`), while items 2 and 3 above put `--product` before the verb. The PO
approved the `--product` form for E5, which supersedes §3.1 for this task, and reports having
amended §3.1 on `main`. This branch does not edit `docs/design.md`.

Acceptance criteria (Typer's `CliRunner`, no terminal needed):
* `--help` lists the verbs and the `telegram` group, and every global option's help ends with "Default: …".
* Product resolution, table-driven: one product under the home, none, several, and `--product` given.
* `run shop` (the old form) and `topics …` are usage errors.
* `doctor` with a failing check prints the `✘` line and the failed summary and exits 1; with all checks passing it prints the passed summary and exits 0; piped output has no escape codes.
* `--json` output of `doctor` and `stats` parses as JSON and has the documented keys.
* The E1 behaviour (adopt and forget on a `creating` topic, refusal on other states, refusal while the instance lock is held) is kept under `telegram adopt|forget`, with its tests moved.
* The service unit golden test holds the new command line, with the login-shell PATH as before.
* `uv run poe check` passes, including all import contracts.

### E6. A cancelled task closes its open signals (normal)

Found in drill H1: Shikiru emits `task_cancelled`, and the Operator ignores it. After `cancel_task` the
task's open question or Install approval stays on the PO's screen with live buttons; a tap on Install
would run the install and then fail to resolve an escalation that no longer exists.

When a `task_cancelled` event arrives for a task, every open signal of that task (forwarded, parked or
new) is closed with the final line "Task cancelled", through the same journaled path as the other
closings, so every copy loses its buttons. An install op of that task that is `intended` or `approved`
and not yet claimed becomes `declined`-like void (state `failed` with the reason `task cancelled`);
an install already `issued` is left to its run. A tap that arrives afterwards says the task was
cancelled and does nothing.

Acceptance criteria:
* Composed test: a forwarded question and a pending Install approval for one task; `task_cancelled` closes both, edits both messages to the final line without buttons, and voids the install op; a later Install tap runs nothing and says why.
* An `issued` install op is not voided and still settles.
* A signal of another task is untouched; the same event replayed changes nothing.
* The test fails when the new handling is removed.
* The gate passes.

### E7. A replaced message disappears (normal)

Found in drill H2: after a restart the Operator voided an interrupted install and sent a new approval
for the same signal. The old approval stayed in the chat with live buttons, and a tap on it only
re-showed the new one. A message that a newer message of the same signal replaces must not stay.

When the Operator sends a message that replaces an earlier copy for the same signal and the same
destination (a new install approval after a voided one, a question shown again after a restart or
`/open` for a new op), the earlier copy is deleted through the journaled deletion path that already
exists for secret messages. If Telegram refuses the deletion (for example the message is older than
48 hours), the copy is edited to the final line "Replaced by a newer message" without buttons. A tap
on a copy that is already gone changes nothing and says nothing new.

Acceptance criteria:
* Composed test: an install interrupted after the claim, then a restart with the tool still missing; exactly one approval message is left in the chat (fake Bot API), the old one deleted, and the deletion is journaled before it is sent.
* A refused deletion edits the old copy to the final line without buttons.
* A replay of the same restart deletes and sends nothing more.
* `/open` that re-shows an open question for the same op does not leave two live copies.
* The test fails when the new handling is removed.
* The gate passes.

### E8. Reconcile an answer by Shikiru's real resolution text (normal)

Found in drill H2: the Operator was killed while its answer was being sent. After the restart the
`ResolveReconciler` marked the resolve op `failed`, though Shikiru had recorded the answer. Shikiru stores
a resolution as the kind followed by the text (`answer alpha …`; `retry` and `cancel` have no text), and
`_decide` in `app/reconciler.py` compares the whole string with the op's kind (`answer`). The composed
test of E2 passed because its fake Shikiru recorded only the kind.

1. Compare by the kind: the resolution is the kind, or the kind followed by a space and the text.
2. Make the fake Shikiru in the tests record the resolution the way the real one does (kind, then
   a space and the text when there is one), so no test can pass on the short form again. Check the
   other places that read `resolution` (grep for it) for the same comparison.

Acceptance criteria:
* Table-driven: an uncertain op whose escalation is resolved with `answer <text>`, with `retry`, with `cancel`, with another kind (`retry` expected, `answer …` found), and with a text that begins with the kind of another op (`answer retry`): confirmed only when the kind matches.
* The mid-resolve composed test of E2 runs with the faithful fake and passes; it fails when the comparison is the old equality.
* No other code compares a resolution string with a bare kind.
* The gate passes.

### E9. Every signal of a component goes to its topic (normal)

Found in drills H1 and H4, reported twice by the owner: the engine-down message of a component, its
"engine is up again" edit, its finished-work notices and pull-request messages arrive in the General
topic, because `TelegramDestinations.for_signal` (adapters/telegram_topics.py) sends only
escalations to the component's topic. Design §13 is changed (committed): every signal of a component
goes to the component's topic; General keeps what belongs to no component (the Operator's own health:
the Telegram source, the Reasoner).

1. A signal whose project is a configured component goes to that component's topic, whatever its kind.
   A signal of the Operator itself (the `OPERATOR_SCOPE` project) goes to General.
2. The header already omits the component name inside its own topic (`Destinations.component_of`); check
   that engine, notice and review messages follow that rule now, and that General messages of the
   Operator itself carry no component name.
3. Messages already sent keep their place; only new signals are routed differently. A topic that is not
   open for a component still fails loudly, as today.

Acceptance criteria:
* Table-driven over signal kinds (`escalation`, `engine_down`, `engine_fault`, `task_done`, `pr_review`, `health` of a component) and the Operator's own health: each lands in the right topic of a fake group.
* A composed test (as in C7): an engine-down signal of a component and its "Engine is up again" edit use that component's topic, and the header has no component prefix there.
* Without a group (private chats) nothing changes.
* The gate passes.

### E10. The Acknowledge button says what it does (normal)

Found in drills H1 and H4: the button "Acknowledge" is generic, the owner could not tell what a tap
would do, and it sits on messages that need no tap at all. Design §6.1 and §6.5 are changed (committed).

1. A message that only informs (finished work, a restart that worked, and any other notice that closes
   itself) has no button and its signal closes when the message is sent (state `closed`), so it never
   gets a reminder.
2. A message about something that stays true until it is fixed (an engine that could not be restarted,
   the Operator's own health, a pull request waiting) keeps one button, now labelled **Stop reminders**
   (callback data unchanged). A tap removes the reminders, edits the message to end with the line
   "Reminders stopped" (buttons removed, the other lines kept), and leaves the signal open until it
   closes by itself, which still edits the message to its final line ("Engine is up again", "Recovered",
   the pull request outcome).
3. Which kind a notice is stays a property of the notice's key or its handler, not a switch on a category
   name in the core; a new notice defaults to informational.
4. Update the help text, README and the drills file where they say Acknowledge.

Acceptance criteria:
* Table-driven over notice kinds (finished work, restart worked, engine down not restarted, Operator health, pull request ready): the button label is "Stop reminders" or absent as specified, and informational signals are `closed` when sent.
* A composed test: an engine-down message with Stop reminders; a tap ends reminders and edits the message to "Reminders stopped"; when the engine is up the message is edited to "Engine is up again"; no reminder is sent in between (test-time clock past the reminder time).
* An informational notice gets no reminder after the reminder time.
* No test or source text still uses the word "Acknowledge" for the button.
* The gate passes.

**Split (E10a to E10d).** E10 is more than the 300 lines one change may hold, so it is done in four
commits, and E10 is ticked only when all of them pass the gate.

* **E10a**: the outcome that closes an informational signal (`Informed`, and a forward the Product
  forwarder reports as information); the button *Stop reminders* on the standing kinds (engine down
  not restarted, Operator health, pull request ready) and none on information; Operator health gets
  its button and so its reminders; a tap silences the reminders of a standing signal; the label
  rename; the table over the kinds. The message is not edited on the tap yet.
* **E10b**: the edit on the tap to "Reminders stopped" and the re-edit when the signal closes (a
  column `messages.final_line` by migration, so a copy is re-edited when its line changes), the
  composed engine-down test, and the docs. The help text, README and drills file hold no
  "Acknowledge" text, so there is nothing in them to change.
* **E10c**: the Router's failure policy (`standing_on_failure`, false by default) used by every
  failure forward; `Extension.stands_on_failure`, with the three predicates composed in bootstrap;
  the table over the failure modes, the composed failed engine restart (the tap silences, the
  engine's return still edits the copy) and a failure of an informational category.
* **E10d**: migration 24 (the `repairs` table), `Extension.legacy_copies`, and
  `Repairs.adopt_legacy_standing`, run once from `compose`; the upgrade test over a schema 22 journal:
  the pull-request tap, the engine tap, buttonless health, `restart:` and task_done copies, a stored
  silence, the recovery edits, and a copy added after the repair.

Standing is decided by the handler for its own outcomes, not by the signal's kind (item 3).
`Forward(note, standing=True)` marks a forward that stays true (the restart give-ups); the health and
review handlers queue their notice with `standing=True`. The flag is stored per copy in
`messages.standing` (migration 23, default 0); the scheduler and the Stop reminders tap read that
column. A new notice is informational unless its handler says otherwise.

The consultation of the E10 rework (`05-consult-i2`) settled the rest:

* A failure the Router turns into a Forward (a classifier or handler that raises, a handler that
  times out, no handler for the category, a parked signal with no handler) stands when the category
  of the signal says so. Each extension names its predicate: the infrastructure extension for an
  engine that is down or faulted, the notice extension for health, the review extension for a pull
  request ready. Bootstrap composes them into the Router's policy. The Router names no kind and
  creates no standing forward of its own.
* A successful restart and completed work stay informational.
* The copies sent before the standing flag existed are repaired once, by the first start of the
  new code. A copy is standing again when its category recognizes it: its notice key has the
  category's prefix, its signal has one of its kinds, and it has the Stop reminders button (`k:`).
  Engine copies are `forward:` with an engine kind; health copies are `health:` and the `forward:`
  of a failed health handler; pull-request copies are `review:` or `forward:` with stored
  pull-request metadata. The latter distinguishes a real failed-review fallback from the
  informational "nothing on record" forward, which has no pull request on the signal. A buttonless
  health copy, a `restart:` copy and a task_done `forward:` copy are not recognized. Silences
  (`ack:<n>`) and the final-state fields are not touched.
  The repair is recorded in the `repairs` table, so it runs once.

### E11. A group may have other members (normal)

The owner wants a group with many members where only `owners` can act. Design §3.2 and §13 are
changed (committed). Today `probe_bot` (adapters/telegram.py) fails when the member count is not the
owners plus the bot.

1. A new setting `channels.telegram.allow_other_members` (boolean, default `false`, `extra="forbid"`
   as the rest of the config). With `false` nothing changes.
2. With `true` the member-count check is skipped; the bot still has to be in the group with its rights,
   and `doctor` still checks every owner is a member. `doctor` prints one line that names the effect:
   "Other members of the group can read the messages; only owners can act".
3. Messages and button taps from a user who is not an owner are ignored, in a group and in a topic. They
   are not answered and do not create journal entries other than the saved update, so the group is not
   told that the bot exists. Check that this already holds; fix it where it does not.

Acceptance criteria:
* Table-driven: member count equal to owners plus bot, and larger, with the setting false and true: fails only for larger with false.
* A tap and a text message from a non-owner in a topic change nothing and send nothing (composed test with the fake Bot API); an owner's tap works in the same group.
* `doctor` shows the "Other members" line when the setting is true and not when it is false.
* The gate passes.

### E12. Adopt a topic that was made by hand (normal)

Found while documenting topics (design §7 rewrite): the README tells the owner to run `telegram adopt`
before the first start to reuse a topic made by hand, but `adopt` refuses a topic that is not in state
`creating` ("no Telegram topic ... in the journal; nothing changed"), so on a fresh journal it cannot be
used. Without it the Operator creates a second topic of the same name.

1. `telegram adopt <component|general> <thread-id>` also works when the journal has no row for that
   topic: it saves the row as open with that thread. It still refuses a topic that is open, closing or
   closed, and still needs the instance lock and a component named in the config (or `general`).
2. `doctor` and the start-up message do not change. Fix the README text if it then differs from the
   behaviour (it should now be true as written).

Acceptance criteria:
* Table-driven: adopt on a missing row, on a `creating` row (as before), on an open row (refused) and on an unknown component name (refused).
* After adopting a missing topic, start-up creates no topic for it, and the group fake sees no `createForumTopic` call for that component.
* The gate passes.

### E13. Findings from the topics documentation (normal)

Found while rewriting design §7 (the design text for 1 and 2 is already changed, committed). E12
(adopt a topic made by hand) is a separate task.

1. **The group check runs at start-up.** The Telegram probe (forum supergroup, bot is an administrator
   with the manage-topics right, owners are members, no other members unless `allow_other_members`, no
   webhook) runs only in `doctor`, so the default rule "the group holds only the owners" is not enforced
   when the Operator runs. `run` calls the same probe before it serves. A definite failure (other
   members, missing rights, a webhook, the bot not in the group) refuses to start with the probe's
   message. "Could not verify" (Telegram unreachable) does not refuse: the Operator starts and the
   existing Telegram health signal reports it.

   **Channel-agnostic.** The check goes through a port, not through Telegram names. Add to `ports.py`
   a small `ChannelCheck` contract (`async def verify(self) -> None`, raising `ChannelError` with the
   reason for a definite failure and `ChannelUnavailableError` when it could not verify). The Telegram
   adapter implements it with its existing probe. The composition exposes it as `channel_check` (rename
   the current `telegram_probe` field and every use of that name in `bootstrap.py` and `cli.py`), and
   `doctor` and `run` both call `composition.channel_check` without knowing which channel it is. `cli.py`,
   `app/` and `domain/` contain no word `telegram` except the config section name and the
   channel-specific repair group (`telegram adopt|forget`), which receives its functions from `bootstrap`
   as today. A test runs `run` and `doctor` with a fake channel check and no Telegram module imported.
2. **The built-in General topic.** The Operator no longer creates a topic named "General". The
   Operator's own signals go to the group without a thread id (Telegram posts them in the built-in
   General topic); `component_of` returns nothing for them. The reconcile no longer creates or looks at a
   `general` row, `telegram adopt|forget` take a component only, and a `general` row left in an older
   journal is ignored. Messages already sent keep their references.
3. **A recovered health notice is not sent.** A health message that was still queued when its signal
   recovered (for example the "getUpdates was refused with 401" notice, sent hours later after the token
   was replaced) is dropped as obsolete and never sent; its row ends in a final state that says so.

Acceptance criteria:
* `run` and `doctor` work with a fake `ChannelCheck`; a grep-style test fails when `cli.py`, `app/` or
  `domain/` mention `telegram` outside the allowed places named above.
* Table-driven over the probe outcomes at `run`: other members (setting false) refuses; other members with `allow_other_members = true` starts; webhook set refuses; missing manage-topics right refuses; Telegram unreachable starts.
* Composed test: an Operator-level health signal is sent without `message_thread_id`, a component signal with its topic's; the reconcile makes no `createForumTopic` call for General; a journal with an old `general` row still runs.
* A queued health message whose signal closed before the send is not sent; a queued question whose signal is still open is sent as before.
* README and help text match (no `general` argument).
* The gate passes.

Human check, not in the gate: with a real forum group, one Operator-level message lands in the built-in General topic.

Split: E13 is more than about 300 lines, so it is done as three changes, one per item. **E13a** is item 1
(its probe rows in the `run` table). **E13b** is item 2 (its composed test, README and help text).
**E13c** is item 3 (its two tests). Each is one commit that passes the gate; E13 is ticked after E13c.

### E14. No channel names in the CLI checks and the journal (normal)

Review of E13 found two Telegram leaks outside the adapter. The port-adapter rule: nothing outside
`adapters/`, `bootstrap.py` and the config model names a channel.

1. `doctor` in `cli.py` reads `settings.telegram` for the "token file" check and for the "other
   members" note. Move both behind the channel: `ChannelCheck` gains a way to report its own static
   checks and notes (for example `async def report(self) -> list[CheckLine]`, a small dataclass of name,
   status and detail defined in `ports.py`), the Telegram implementation returns the token-file line and
   the other-members note, and `doctor` prints whatever lines the channel gives. `cli.py` keeps only the
   `telegram adopt|forget` repair group (it receives its functions from `bootstrap`).
2. `journal/replies.py` and `journal/submits.py` build op identities with a literal `telegram:` prefix.
   The channel supplies the prefix: the journal classes take it in their constructor (`bootstrap` passes
   the Telegram adapter's name constant), so the journal names no channel. The prefix value stays
   `telegram`, so identities already stored keep matching; no migration.

Acceptance criteria:
* A grep-style test: no file under `app/`, `domain/`, `extensions/`, `journal/` or `cli.py` contains the word `telegram` (case-insensitive), except the allowed places listed in the test with a reason each (the `telegram` repair group in `cli.py`; the config model is outside these folders).
* `doctor` with a fake channel that reports its own lines prints them, and shows the existing token-file line and the "other members" note when the Telegram adapter reports them (same texts as today).
* A resolve and a submit op recorded before the change (identity `telegram:resolve:<id>`, `telegram:submit:<id>` seeded in the journal) are still found by the same update after the change.
* The gate passes.

### E15. `/status` and `/open` in a component topic show only that component (normal)

`/status` and `/open` act on every component wherever they are sent. `/goal` already takes its
component from the topic (`destinations.component_of(item.thread)`); both should do the same.

1. `Commands` passes the sender's thread to `Status`; `Status.report` takes an optional component name.
   With a name it renders only that component's section and leaves out the Reasoner rungs (they belong
   to the host, not to a component). Without one (General, a private chat, a topic that names no
   component) it renders everything as today.
2. `Commands` finds the component with the same `Destinations` lookup that `/goal` uses; it names no
   channel.
3. `OpenCommand.handle` re-shows only the questions, approvals and install approvals of that component
   when the command comes from a component topic; elsewhere it acts on all components as today. The
   "nothing open" and "Shikiru did not answer for ..." replies name only the scoped component.
4. `/help` and the README `/status` and `/open` rows say that a component topic shows its own component.

Acceptance criteria:
* `/status` sent in a component topic reports only that component and no Reasoner section.
* `/status` sent in General, in a private chat, or in a topic that names no component reports all components and the Reasoner rungs, as today.
* `/open` sent in a component topic re-shows only that component's open items; in General or a private chat it re-shows all, as today. With nothing open for the scoped component it says so.
* A repeated delivery of the same update still queues one reply.
* No file under `app/` names a channel (the E14 test still passes).
* The gate passes.

### E16. Several instances in one group (`shared_group`) (normal)

Design §7 ("Shared group") now describes it: one group, one bot per instance, different components.
Without a rule, every bot answers every command, so a bot replies "Usage ... Components: ..." to a
`/goal` for a component of the other instance.

1. New setting `channels.telegram.shared_group` (bool, default false; the config model rejects it
   without `group_id`).
2. With it true, the start-up group check does not fail on the member count (another bot is a member).
   `allow_other_members` keeps its own meaning for people.
3. With it true, an inbound text command sent in a thread that is not General and not one of this
   instance's component topics is ignored with no reply and nothing journaled as a command reply. The
   channel and `app/` stay free of channel names: the Telegram adapter decides what reaches `Commands`
   or the `Inbound` carries what `Commands` needs; keep to the E14 rule.
4. With it true, `/goal <component> ...` where the component is not configured gets no reply. A known
   component, a missing request and every other command behave as today.
5. README (configuration table and a short "Two hosts, one group" section: one bot per instance, same
   group, `shared_group = true` on both; what each command does in General) and `/help` unchanged.

Acceptance criteria:
* With `shared_group` false everything behaves as today (existing tests unchanged).
* With it true: `/status` in a topic of another instance's component queues no reply; `/goal other-component text` in General queues no reply; `/goal own-component text` in General is submitted; `/status` in General replies for this instance's components.
* With it true the start-up check passes when the group holds one more bot; with it false the same group still refuses.
* `shared_group = true` without `group_id` is a config error.
* No file under `app/` names a channel (the E14 test still passes).
* The gate passes.

### E17. `service restart` command and `poe deploy` (normal)

Both tools are installed as snapshots (`uv tool install .`, not editable), so a half-finished change
in the checkout never reaches a running service, including a service the manager restarts after a crash.
Applying a change is therefore a reinstall and a restart. Today the restart needs the service label and
`launchctl`/`systemctl` typed by hand.

1. New command `shikiri-yaku service restart`, in the Typer app next to `service install`, with the global
   `--product`. With no `--product` it restarts the service of every product under the home (the
   directories with a `config.toml`, as `product_names` finds them); with it, that one product.
   macOS: `launchctl kickstart -k gui/<uid>/shikiri-yaku-<product>`; Linux:
   `systemctl --user restart shikiri-yaku-<product>.service`. The service name and platform switch
   come from `service.py`; the commands run through `CommandRunner`. A product whose service is not
   installed or not loaded is reported (name and reason) and does not stop the others; the exit status
   is non-zero if any restart failed. Output is one line per product (`✔ ferrumcode restarted`,
   `✘ shop: not installed`) in the style of `doctor`; `--json` prints the list.
2. New poe task `deploy` in `pyproject.toml`:
   `sequence = ["check", { cmd = "uv tool install --reinstall ." }, { cmd = "shikiri-yaku service restart" }]`.
   It stops at the first failing step, so code that fails the gate is neither installed nor restarted.
   It is run from a checkout whose HEAD is the reviewed commit.
3. README "Service operation": a short "Applying changes" part: a code change is `uv run poe deploy`
   (gate, snapshot reinstall, restart), a `config.toml` change is `shikiri-yaku service restart` alone. Several
   hosts: run it on each. Do not install with `--editable`: the running service would follow unreviewed
   changes in the checkout.

Acceptance criteria:
* With a fake `CommandRunner`: on macOS and on Linux each product under the home gets exactly the documented command; `--product` restricts to one.
* A product whose command fails is reported, the others are still restarted, and the exit status is non-zero; all restarted gives exit 0.
* Nothing is run on the host by the tests (fakes only).
* `--json` output lists product and result for each.
* The gate passes.

### E18. Deploy a tagged release, roll back on failure (normal)

Design: [Releases and deployment](../docs/design.md#releases-and-deployment). Read it first. E17's
`poe deploy` installs whatever the checkout holds and cannot go back. Replace it so that a service
only ever runs a tagged release, and a failed upgrade returns to the last good one.

1. New `scripts/deploy.py` (standard library only, run as `uv run python scripts/deploy.py`, with
   `--rollback` for the rollback alone). Steps and order are those of the design section; the
   release store is `$XDG_DATA_HOME/shikiri-yaku/releases`, keeping the last five wheels and the
   file `current`. The logic sits in functions that take a command runner and the paths, so a test
   can import them and pass fakes; nothing in them is a literal from the host.
2. The journal copy uses SQLite's online backup (`sqlite3.Connection.backup`), not a file copy, and
   goes to `<home>/<product>/backups/journal-schema<N>.db`. The products and the home are those the
   `service restart --json` output and `--home` already use. Keep the last three backups per product.
3. `pyproject.toml`: `deploy = "python scripts/deploy.py"` and
   `rollback = "python scripts/deploy.py --rollback"` replace the E17 `deploy` sequence.
4. README "Applying changes": a code change is `uv run poe deploy` from a checkout at the release
   tag; how to tag (`git tag v<version>` after the version in `pyproject.toml` is bumped and
   committed); `uv run poe rollback`; what to do when the old version stops with a journal-too-new
   error (restore the printed backup with the service stopped). Keep the `--editable` warning.
5. `tasks/drills.md`: a human drill H7: deploy a release that fails its verification on purpose
   (for example a config the new version rejects), watch the rollback restore the old version, and
   check `doctor`.

Acceptance criteria:
* With fakes: a dirty tree, an untagged HEAD, a tag that differs from the version, and a failing gate each stop the script before anything is built or installed.
* A successful run builds the wheel, backs up every journal, installs the wheel, restarts, verifies, and writes `current`; the commands are exactly the documented ones, in order.
* A failing verification (wrong version or a failing `doctor` for any product) reinstalls the wheel named by `current`, restarts, and exits non-zero; with no `current` it says there is nothing to go back to and exits non-zero.
* A journal copy is a valid, openable database whose schema version is in its name.
* Wheels beyond the last five and backups beyond the last three are removed; `current` is never removed.
* Nothing is installed or run on the host by the tests (fakes and temporary directories only).
* The gate passes.

### E19. `doctor` checks the Shikiru version (normal)

Design: [Releases and deployment](../docs/design.md#releases-and-deployment), "Compatibility with
Shikiru". A Shikiru upgrade the Operator does not support should show before an escalation is missed.

1. Two named constants in `settings.py` or beside the Shikiru adapter (wherever the other
   Shikiru-facing constants live): the lowest supported Shikiru version and the first unsupported
   one. Today's range is `0.1.0` up to but not including `0.2.0`.
2. A new `doctor` check "Shikiru version": it runs `shikiru --version` through `CommandRunner`,
   parses the version (the `packaging` library is not a dependency; compare dotted numbers) and
   passes inside the range. Outside the range, an unreadable output or a failing command is a failed
   check naming the found and the supported versions.
3. README "Prerequisites" names the supported Shikiru range.

Acceptance criteria:
* Table: below the range, at the lower bound, inside, at the upper bound, above it, an unparseable output and a failing command give the documented result.
* The check appears in `doctor` and `doctor --json` in the style of the other checks.
* The E14 test still passes; the gate passes.

### E20. Open-source files (normal)

The repository goes public, so the files a stranger needs must exist. This task adds files and
metadata and changes no behavior.

1. `LICENSE`: the MIT license, `Copyright (c) 2026 Ferrum Code`. `pyproject.toml` gets
   `license = "MIT"`, `license-files = ["LICENSE"]`, `authors`, `keywords`, `classifiers` (Python 3.14,
   OS independent, alpha) and `[project.urls]` (Homepage, Source, Issues, Changelog), with the GitHub
   address `https://github.com/ferrum-code-dev/shikiri-yaku`.
2. `CONTRIBUTING.md`: move the README section "Contributor validation" here whole (the gate, the two
   scripts, the drills), then add: how to propose a change (open an issue first for anything over a
   small fix), that `AGENTS.md` holds the architecture and safety rules and applies to people as well
   as agents, the commit style (conventional commits), and that a change needs the gate green. The
   README keeps one line under its last heading, pointing to `CONTRIBUTING.md`. `AGENTS.md` item 2
   of "Read first" now names `CONTRIBUTING.md` for the validation steps. No link or text anywhere
   points to the removed README section.
3. `SECURITY.md`: how to report a vulnerability privately (GitHub private vulnerability reporting),
   what is in scope (the approval boundary, the token file, command construction from recipes,
   prompt text from signals reaching the Reasoner), and the supported versions (the latest release).
   One short paragraph states the threat model from the design: the Telegram owners, the approval
   boundary and Principle 4.
4. `CHANGELOG.md` in Keep a Changelog style with an `Unreleased` section and a `0.1.0` entry
   summarizing what the Operator does (from the README, not the git log).
5. `.github/ISSUE_TEMPLATE/bug_report.yml`, `.github/ISSUE_TEMPLATE/feature_request.yml` and
   `.github/pull_request_template.md`: short; the PR template asks for the gate result and the design
   section touched.
6. `tasks/plan.md`: replace each absolute path into a user's home folder (the macOS `Users` prefix)
   by a repository-relative or `<shikiru checkout>` form. Nothing else in the file changes.

Acceptance criteria:
* `uv build` produces a wheel and sdist whose metadata shows the license, URLs and classifiers (check with a temporary directory output; nothing is installed).
* `git grep -n '/Use''rs/'` (the home-folder prefix, split in the command so the grep does not match this line) finds nothing in tracked files.
* The README no longer holds the contributor section; every relative link in `README.md`, `CONTRIBUTING.md` and `AGENTS.md` resolves to an existing file.
* The gate passes.

### E21. CI (normal)

Shikiru runs its gate on every push and pull request on Ubuntu and macOS. The Operator has no CI.

1. `.github/workflows/ci.yml` modeled on `<shikiru checkout>/.github/workflows/ci.yml`: the same
   triggers, `permissions: contents: read`, the concurrency group, the pinned action SHAs and the
   pinned uv version copied from it, the matrix `ubuntu-24.04` and `macos-15`, Python 3.14, and the
   steps `uv sync --locked` and `uv run poe check`. No secrets; the gate needs none.
2. A README badge for the workflow under the title.
3. In `CONTRIBUTING.md`: the CI runs the same gate.

Acceptance criteria:
* The workflow file parses as YAML and every `uses:` line is pinned to a full commit SHA with the version in a comment, like Shikiru's.
* The gate passes locally (the workflow itself cannot run here; say so in the report).

### E22. GitHub Release on a version tag (normal)

Pushing a tag `v<version>` should publish the release: the wheel, the sdist and the changelog text.
PyPI is a later step (it needs the owner to register a trusted publisher first) and is not part of this task.

1. `scripts/release_notes.py <version> [--changelog CHANGELOG.md]`: prints the body of the
   `## [<version>]` section of the changelog (without the heading) and exits non-zero with a message
   when the section is missing or empty. Standard library only.
2. `.github/workflows/release.yml`: triggered by `push: tags: ["v*"]`; `permissions: contents: write`
   for the one job only; the pinned checkout and uv actions and the uv version taken from `ci.yml`.
   Steps: fail unless the tag equals `v` plus the `pyproject.toml` version; `uv build`; write the notes
   with the script; `gh release create "$TAG" dist/* --verify-tag --title "$TAG" --notes-file <notes>`,
   with `--prerelease` while the major version is 0. The token comes from `${{ github.token }}` and is
   passed as `GH_TOKEN` to that one step.
3. `CONTRIBUTING.md`, a "Releasing" part: bump the version and the changelog, commit, tag `v<version>`,
   `uv run poe deploy` on the host, then push the tag (the push is the owner's decision).

Acceptance criteria:
* Table for `release_notes.py`: a section in the middle, the first and the last section, a missing version, an empty section, and a version that is a prefix of another (`0.1` and `0.1.0`).
* The workflow parses as YAML; every `uses:` is pinned to a full SHA with the version in a comment; no step other than the release one sees a token.
* The gate passes (the workflow itself cannot run here; say so in the report).

### E23. First-run messages and install from a release (normal)

A clean-machine run of the `0.1.0` wheel showed two problems for a newcomer. `doctor` reports a
component path that is not a Shikiru project as `the link did not come up: unhandled errors in a
TaskGroup (1 sub-exception)`, which names no cause. And the README installs from a checkout only.

1. Link failures name their cause. When the MCP link to a component fails with an exception group,
   the message uses the leaf exceptions' text (nested groups flattened, duplicates removed), not
   the group's own text. Before opening the link, `doctor` (and the same start-up path) checks that
   `<path>/.shikiru` exists and, if not, fails the check with
   `<path> is not a Shikiru project (no .shikiru directory); run shikiru init there`. The `.shikiru`
   directory name is a named constant, not a literal.
2. README "Install and first run": replace "Install from source" with "Install a release": from the
   release wheel
   (`uv tool install https://github.com/ferrum-code-dev/shikiri-yaku/releases/download/v0.1.0/shikiri_yaku-0.1.0-py3-none-any.whl`)
   or from the tag (`uv tool install git+https://github.com/ferrum-code-dev/shikiri-yaku@v0.1.0`);
   say that the version in the URL is the one to change when a newer release exists. Keep a short
   "From a checkout" part that points to `CONTRIBUTING.md` and says that a service must run a
   release (see "Applying changes"). The Shikiru prerequisite names the same two ways with its
   address `https://github.com/ferrum-code-dev/shikiru`. The first paragraph no longer says "install
   it from a checkout".

Acceptance criteria:
* A link whose connection raises an exception group with one or two leaf errors reports the leaf messages; a plain exception is reported as before.
* A component path with no `.shikiru` directory fails the Link check with the message above; one with it is checked as before. The E14 test still passes.
* No file in the README still says to install from a checkout as the normal way.
* The gate passes.

### E24. Deploy verification waits for the service (normal)

The first deploy of `0.1.1` rolled back with no visible reason; the identical second run passed. The
verification (`scripts/deploy.py`, `verify`) runs `shikiri-yaku --version` and `doctor` right after
`service restart` returns, when the service and the engines may still be starting. The rollback message also
says only `doctor fails for <product>`, not why.

1. `verify` retries a failing `doctor` per product: up to `ATTEMPTS` runs with `PAUSE_S` seconds
   between them (named constants at the top of the script; 6 attempts, 10 s). A product passes at
   its first success. The pause goes through an injected `sleep`, so tests do not wait.
2. When a product still fails after the last attempt, the problem text includes the last 20 lines of
   that `doctor` run (stdout and stderr), like the other steps do.
3. The `--version` check is not retried.
4. README "Applying changes" says the verification waits up to a minute for each product.

Acceptance criteria:
* With fakes: a `doctor` that fails twice and then passes does not roll back and sleeps twice; one that always fails rolls back after exactly `ATTEMPTS` runs and the report contains its output tail.
* A wrong `--version` rolls back at once without retrying `doctor`.
* The gate passes.

### E25. The help test does not depend on the CI environment (normal)

The first GitHub Actions run failed one test on both runners:
`tests/unit/test_cli.py::test_help_shows_usage_then_options_then_commands_as_plain_text_when_piped`
found colour escapes in piped `--help` output. Typer forces a terminal when `GITHUB_ACTIONS`,
`FORCE_COLOR` or `PY_COLORS` is set (it reads them once, when `typer.rich_utils` is imported), so the
test passes locally and fails in Actions. `GITHUB_ACTIONS=true uv run pytest tests/unit/test_cli.py -k piped`
reproduces it.

1. Make the test independent of the environment it runs in. The product keeps Typer's behavior
   (colour is wanted in a CI log); only the test changes. Prefer a fixture that removes the three
   variables and sets Typer's forced-terminal switch for the test, or builds the app after the
   variables are gone, over a global test-session setting.
2. Check that no other test depends on those variables: run the whole gate once with
   `GITHUB_ACTIONS=true FORCE_COLOR=1 PY_COLORS=1` and once without them.

Acceptance criteria:
* The test passes with and without `GITHUB_ACTIONS`, `FORCE_COLOR` and `PY_COLORS` set.
* The whole gate passes both ways.

### E26. The release waits for a green CI on the tagged commit (normal)

Today pushing a tag publishes at once, even when CI has not finished or has failed on that commit. A
release that cannot be unpublished (a PyPI upload later) must only come from a commit CI has passed.

1. `scripts/wait_for_ci.py` (standard library only): given the commit SHA, the repository and the CI
   workflow file name, it polls `gh run list --workflow <file> --commit <sha> --json status,conclusion`
   every `POLL_S` seconds (named constant, 30) and decides from the list with a pure function:
   a completed run with conclusion `success` means pass; a completed run with any other conclusion
   and no running or queued run means fail, with the run's conclusion in the message; no run at all
   after `START_WAIT_S` (300) means fail with "CI did not start for this commit"; otherwise keep waiting
   until `TOTAL_WAIT_S` (1500) and then fail. The runner is injected, so tests do not call `gh` or sleep.
2. `.github/workflows/release.yml`: a first job `ci-green` with `permissions: contents: read, actions: read`,
   a full-history checkout, a step that fails unless the tagged commit is an ancestor of `origin/main`
   (`git merge-base --is-ancestor`), then the script with `GH_TOKEN: ${{ github.token }}` for that
   step only. The existing job gets `needs: ci-green` and keeps its own narrow permissions. `timeout-minutes`
   of `ci-green` covers `TOTAL_WAIT_S` plus a margin. Pinned actions as before.
3. `CONTRIBUTING.md`, "Releasing": push `main`, tag, push the tag; the release waits for CI, and a failed CI is
   fixed on `main` and re-run (re-run the failed CI, then re-run the Release workflow).

Acceptance criteria:
* Table for the decision function: success; failure with nothing running; failure while another run is queued; no run before and after `START_WAIT_S`; a run still in progress; the total wait exceeded; several runs for one commit (a success wins over an earlier failure).
* The workflow parses as YAML, every `uses:` is pinned to a full SHA with its version in a comment, and only the CI-wait step and the release step see a token.
* The gate passes (the workflow itself cannot run here; say so in the report).

### E27. Release notes from commits (normal)

1. `scripts/release_notes.py <tag> [--repo <owner/name>]` (standard library only) prints the notes of the
   release `<tag>`. The previous tag is the highest `v<major>.<minor>.<patch>` tag below `<tag>`, compared by
   number; with none, all commits up to `<tag>` count. Commits come from `git log <previous>..<tag>
   --no-merges`, without subjects that start with `chore: release`. `--repo` defaults to
   `GITHUB_REPOSITORY`.
2. Sections in this order, empty ones omitted: `### Breaking changes` (a `!` after the type, or a
   `BREAKING CHANGE:` line in the body), `### Features` (`feat`), `### Fixes` (`fix`), `### Other changes`
   (every other type, and subjects that are not conventional, as written). Line:
   `* [<7-char sha>](<commit url>): <subject>`. A breaking commit appears only under Breaking changes.
3. Then `**Full Changelog**: [<previous>...<tag>](<compare url>)` when there is a previous tag, and an
   `### Install` section with `uv tool install https://github.com/<repo>/releases/download/<tag>/shikiri_yaku-<version>-py3-none-any.whl`.
4. `.github/workflows/release.yml`: the release job checks out the full history (`fetch-depth: 0`), calls the
   script with the tag and `--repo "$GITHUB_REPOSITORY"`, writes `SHA256SUMS`
   (`cd dist && sha256sum * > SHA256SUMS`) and attaches it with the wheel and the sdist. Pinned actions stay.
5. Delete `CHANGELOG.md` and the `Changelog` URL in `pyproject.toml` (it becomes the releases page). Remove
   every other mention of the changelog (README, CONTRIBUTING). CONTRIBUTING "Releasing" becomes two lines
   that point to the design: run `uv run poe release <bump>`; the workflow publishes after CI; a failed CI
   is fixed on `main` and the failed workflow runs are re-run.

Acceptance criteria:
* Table-driven tests on a temporary git repository built in the test: sections and their order, breaking by
  `!` and by the body line, a non-conventional subject, skipped release commits, first release, previous tag
  by number (`v0.1.10` above `v0.1.9`), the links.
* The workflow parses as YAML, every `uses:` is pinned to a full SHA with its version in a comment, and only
  the CI-wait step and the release step see a token. The workflow cannot run here; say so in the report.
* The gate passes.

### E28. One-command release (normal)

1. `uv run poe release patch|minor|major|<x.y.z>` (`scripts/release.py`, standard library only, commands
   through an injected runner like `scripts/deploy.py`) refuses with a message naming the reason unless the
   branch is `main`, the work tree is clean, `git fetch` shows HEAD equal to `origin/main`, the new version is
   greater than the current one and the tag does not exist.
2. It rewrites `version` in `pyproject.toml`, the version of the project's own entry in `uv.lock` (only that
   line; never run `uv lock`) and every whole-token occurrence of the old version in `README.md`. It commits
   `chore: release <version>` (with the repository's Co-Authored-By trailer), runs `git push origin main`,
   `git tag v<version>`, `git push origin v<version>`, and prints the address of the Release workflow run
   list. It does not wait for the workflow.
3. `--dry-run` runs the checks and prints every file change and command, and changes nothing.

Acceptance criteria:
* Table-driven tests: bump arithmetic (`0.1.9` patch/minor/major, explicit, lower or equal refused), each
  refusal, the three file rewrites on sample text (the README with the version in a URL and in prose), the
  command sequence with a fake runner.
* `poe release` is in `pyproject.toml`; CONTRIBUTING "Releasing" mentions `--dry-run`. The gate passes.

### E29. `shikiri-yaku update --wheel` replaces `poe deploy` (normal)

1. A new top-level package `src/shikiri_yaku/update/` holds what `scripts/deploy.py` does after "build the
   wheel": the release store and `current`, the journal backups, install, `service restart --json`, verification with
   the `doctor` retries (E24), rollback and pruning, with the same behavior and messages and an injected
   runner for tests. The SQLite online backup lives in `journal/` (SQL stays there) and `update/` calls it. The
   package is added to the import-linter contracts: only `cli.py` and `bootstrap.py` may import it, and it
   imports `settings` and `journal` only. The clean-tree and tag check, the gate and the wheel build are not
   part of it. The numbers (retries, pause, kept wheels) are settings.
2. `shikiri-yaku update --wheel <path>` stores the wheel and does steps 3 to 6 of the design.
   `shikiri-yaku update --rollback` does the rollback. Without options it prints that `--wheel` is required
   (E30 adds the download). Exit codes: 0 success, 1 failure.
3. After the install step the process imports no further `shikiri_yaku` modules: later steps run through the
   new executable as a subprocess. A test checks that the module set after the install step equals the one
   before.
4. `scripts/deploy.py`, its tests, `poe deploy` and `poe rollback` are deleted. The tests move to the package
   and keep every case.
5. README "Deploy" and CONTRIBUTING are rewritten for `shikiri-yaku update`; troubleshooting that named
   `poe deploy` names `update`.

Acceptance criteria:
* The package and CLI are covered by the moved tests. That a process can replace its own files is checked by hand when a release is installed, not by a test (tests never install packages).
* import-linter passes with the new contract. The gate passes.

### E30. `shikiri-yaku update` downloads the newest release (normal)

1. A `ReleaseSource` port in `ports.py` with one adapter that uses `urllib` (HTTPS only, a timeout and a size
   limit as settings, redirects allowed within `https`). Named constants hold the repository
   (`ferrum-code-dev/shikiri-yaku`) and the API address. The adapter lists `GET /repos/<repo>/releases`.
2. A pure function picks the newest release: tags matching `v<major>.<minor>.<patch>` only, drafts skipped,
   pre-releases included, compared by number. A pure function reads the wheel's expected SHA-256 from
   `SHA256SUMS` text. A wheel whose SHA-256 differs, a release without a wheel or without `SHA256SUMS` and
   malformed lines are errors that name the cause; nothing is installed then.
3. `shikiri-yaku update` with no options downloads the wheel and `SHA256SUMS`, checks the checksum, hands the
   wheel to the E29 path and reports the old and new version. If the installed version is the newest it says
   so and exits 0. `--check` prints the installed and the newest version and whether an update exists, changes
   nothing and exits 0.
4. README "Install a release" says that an installed Operator updates with `shikiri-yaku update`.

Acceptance criteria:
* Tests use a fake `ReleaseSource`; none touches the network. Table-driven: newest by number, drafts,
  pre-releases, no usable release, checksum match and mismatch, missing assets, already newest, `--check`.
* The gate passes.

### E31. The version comes from the git tag (normal)

1. `pyproject.toml`: `dynamic = ["version"]`, `hatch-vcs` in `[build-system].requires`,
   `[tool.hatch.version] source = "vcs"` with a `fallback-version` of `0.0.0`, any generated version file excluded
   from git. Run `uv lock` once and commit its result.
2. `ci.yml` and `release.yml` checkouts use `fetch-depth: 0`. The sdist carries the version, so a wheel built from
   the sdist (no `.git`) has the same version.
3. Whatever reads `shikiri-yaku --version` or the Shikiru version (`doctor`'s compatibility check) accepts a
   development version: it takes the release segment (`0.1.4.dev3+gabcdef` is `0.1.4`). Table test:
   `0.1.4`, `0.1.4.dev3+gabc`, `1.0.0rc1`.
4. A test clones this repository into a temporary directory (`git clone --local`), tags the clone `v9.9.9`
   and runs `uv build --wheel` there; the wheel is named `shikiri_yaku-9.9.9-...`. It is skipped when `git` or
   `uv` is missing and never uses the network. Nothing else reads `[project].version`.

Acceptance criteria:
* The four points above, with their tests. The gate passes.

### E32. Remove `update`, the release scripts and the pins (normal)

1. Delete `src/shikiri_yaku/update/` (keeping what E34 moves), the `update` command and its registration, the
   `ReleaseSource` port and adapter, `scripts/release.py`, `scripts/wait_for_ci.py`, their tests and ruff
   entries, and the `release` poe task. `shikiri-yaku service restart` stays. The import-linter contract for `update/` goes.
2. README: install `uv tool install shikiri-yaku`; update `uv tool upgrade shikiri-yaku`, then
   `shikiri-yaku service restart`; go back `uv tool install shikiri-yaku==<version>`. Until the first PyPI release add one
   sentence: install the wheel from the latest release on the Releases page. No version number appears in the
   README; the Shikiru prerequisite is `uv tool install shikiru`.
3. CONTRIBUTING "Releasing": push the tag on a commit of `main` with green CI
   (`git tag v<version> && git push origin v<version>`); the workflow does the rest; a failed run is fixed on
   `main` and a new tag is cut (a tag is not moved).
4. Remove every other mention of `update --wheel`, `poe deploy`, `poe rollback`, `SHA256SUMS`, the release store
   and `current` outside `tasks/`. `tasks/drills.md` loses the drills of the removed commands.

Acceptance criteria:
* Nothing imports the removed code; import-linter and the gate pass.

### E33. The release workflow: check CI once, publish to PyPI (normal)

1. `.github/workflows/release.yml` (trigger: tag `v*`): job `check` (`contents: read`, `actions: read`) fails
   unless the tagged commit is an ancestor of `origin/main` (full-history checkout) and
   `gh run list --workflow ci.yml --commit "$GITHUB_SHA" --json conclusion` contains a `success` (inline shell,
   no script, no waiting; the message says "CI has not passed on this commit; wait for it and push the tag
   again").
2. Job `build` (needs `check`): `uv build`, upload `dist/` as an artifact.
3. Job `pypi` (needs `build`): environment `pypi`, `permissions: id-token: write` for this job only, publishes
   with the pinned `pypa/gh-action-pypi-publish` (trusted publishing, no secret).
4. Job `github` (needs `pypi`, `contents: write`): downloads the artifact, writes the notes with
   `scripts/release_notes.py`, creates the release with the wheel and sdist (no `SHA256SUMS`), `--prerelease` below
   1.0.
5. CONTRIBUTING "Releasing" lists the one-time owner setup: on pypi.org a pending publisher (project
   `shikiri-yaku`, owner `ferrum-code-dev`, repository `shikiri-yaku`, workflow `release.yml`, environment `pypi`)
   and on GitHub the environment `pypi`.

Acceptance criteria:
* The workflow parses as YAML, every `uses:` is pinned to a full SHA with its version in a comment, tokens only
  where listed. It cannot run here; say so in the report. The gate passes.

### E34. Back up the journal before a migration (normal)

1. `journal/open.py` (the place that opens and migrates a journal) copies the journal with `copy_journal`
   (`journal/backup.py`) to `<product>/backups/journal-schema<N>.db` before it migrates an existing journal to a
   newer schema, keeps the three newest, then migrates. A failed backup stops the migration with the cause;
   nothing is migrated. A new journal is not backed up. The settings hold the number of kept backups.
2. `JournalTooNewError` names the newest backup file when one exists and says to copy it back to restore.
3. The code that did this in the deploy script (`update/backup.py`, `update/`) is deleted.

Acceptance criteria:
* Tests with real SQLite in a temporary directory: a migration creates the backup with the old contents; the
  fourth backup removes the oldest; no backup for a fresh journal; a failing backup (read-only directory) leaves
  the journal unmigrated; the too-new error names the backup. The gate passes.

### E35. A failed journal backup leaves no file that looks like a backup (normal)

`journal/backup.py` copies straight to `journal-schema<N>.db`. A copy that fails part way leaves a partial file
with the final name, and the newest-backup lookup (used by the `JournalTooNewError` message and by the pruning)
counts it, so the message can send the owner to a broken file.

1. `copy_journal` writes to a temporary name in the same folder (`journal-schema<N>.db.partial`) and renames it to
   the final name only when SQLite's backup has completed; on any error it deletes the temporary file. Stale
   `*.partial` files from earlier crashes are ignored by the lookup and removed by the pruning.
2. If the final name already exists, it is replaced atomically by the rename (same behavior as today).

Acceptance criteria:
* Tests with real SQLite in a temporary directory: a backup that raises part way leaves no
  `journal-schema<N>.db` and no `.partial` file; a stale `.partial` file is not returned as the newest backup and is
  removed by the next successful backup; a normal backup still produces the named file with the old contents.
* The gate passes.

### E36. The release notes name the commit and install the exact version (normal)

`scripts/release_notes.py` needs the tag to exist and prints a wheel-URL install command. The release
workflow is about to publish before it creates the tag (E38).

1. A new option `--commit <sha>` (default: the tag itself, so existing use keeps working). The commits listed
   are `previous..<commit>`; the compare link still reads `previous...tag`.
2. The Install section is `uv tool install shikiri-yaku==<version>` (a named constant for the distribution
   name; no download URL, no wheel name).
3. The `chore: release` filter and its constant are removed (no such commits exist any more).

Acceptance criteria:
* Existing tests updated; new tests for `--commit` on a temporary git repository and for the install line.
  Previous-tag selection still ignores anything that is not `v<major>.<minor>.<patch>`.
* The gate passes.

### E37. Propose the next version (normal)

`scripts/next_version.py` (stdlib only; it reuses the parsing in `release_notes.py`: the scripts run from the
`scripts/` folder, so `import release_notes` works).

1. `python3 scripts/next_version.py --commit <sha> [--version <x.y.z>]` prints the version (no `v`) and exits
   0. The last release is the highest `v<major>.<minor>.<patch>` tag that is an ancestor of `<sha>`; with no
   tag the base is `0.0.0`.
2. Releasable commits are those since the last release, without merges, whose subject is `feat`, `fix` or
   `perf`, or that are breaking (`!` or a `BREAKING CHANGE:` line, as `release_notes.py` already parses).
   With none, print `nothing to release` to stderr and exit 2.
3. Below 1.0, breaking raises the minor version (patch reset) and anything else raises the patch version;
   from 1.0, breaking raises the major, `feat` the minor, `fix` or `perf` the patch; the highest bump wins.
4. `--version` replaces the proposal. It must be `<major>.<minor>.<patch>`, higher than the last release, and
   no tag of that name may exist; otherwise print the reason to stderr and exit 1. With `--version` the
   releasable-commit check is skipped (the owner decided).

Acceptance criteria:
* A table-driven test of the rule (no tag, only docs/test commits, breaking below and from 1.0) and one test
  on a temporary git repository for the CLI and its exit codes.
* Lint and type exceptions for standalone scripts cover the new file as they cover `release_notes.py`.
* The gate passes.

### E38. The Release workflow starts from a button (normal)

Replace the tag trigger of `.github/workflows/release.yml`; update the docs. The file name and the `pypi`
environment stay (PyPI trusted publishing is bound to them).

1. `on: workflow_dispatch` only, with an optional string input `version`; `concurrency: release` with
   `cancel-in-progress: false`; top-level `permissions: {}`.
2. Job `prepare` (`contents: read`, `actions: read`): fails unless the run is on `main`; finds the newest
   successful `ci.yml` run on `main` with event `push` and takes its head SHA (`gh run list --workflow ci.yml
   --branch main --event push --status success --limit 1`); fails if there is none or the SHA is not an
   ancestor of `origin/main`; runs `scripts/next_version.py --commit <sha> [--version <input>]`; writes the
   version and the SHA to the job summary and to the job outputs. Checkouts use `fetch-depth: 0`.
3. Job `build` (needs `prepare`): checks out the SHA, runs `uv build` with `SETUPTOOLS_SCM_PRETEND_VERSION`
   set to the version, checks the wheel is `dist/shikiri_yaku-<version>-py3-none-any.whl`, uploads `dist`.
4. Job `pypi`: unchanged (environment `pypi`, `id-token: write`, pinned publish action).
5. Job `github` (`contents: write`; needs `prepare` and `pypi`): writes the notes with `scripts/release_notes.py
   v<version> --commit <sha>` and runs `gh release create v<version> dist/* --target <sha> --title
   v<version> --notes-file ...`, with `--prerelease` below 1.0. The tag is created by this command, so there
   is no `--verify-tag`.
6. `CONTRIBUTING.md` "Releasing" describes the button (Actions, Release, Run workflow, optional version,
   approve `pypi`), that a failed run leaves no tag, and keeps the one-time setup paragraph. In `README.md`
   remove "Until the first PyPI release, install the wheel ..." and change "the owner pushes a version tag"
   (Applying changes) to say the owner runs the Release workflow.

Acceptance criteria:
* Third-party actions stay pinned to commit SHAs; the existing workflow and pin tests are updated, and the
  workflow test checks the trigger, the permissions and the job order prepare, build, pypi, github.
* An offline test in a temporary clone (as the version-from-tag test) shows `uv build --wheel` with
  `SETUPTOOLS_SCM_PRETEND_VERSION` and no tag yields a wheel named with that version.
* The gate passes. Nothing is pushed or released by the task.

### E39. Support every newer Shikiru, with a minimum version only (normal)

`doctor` fails for a Shikiru above `SHIKIRU_FIRST_UNSUPPORTED` (now 0.3.0) although the contract with Shikiru
(its commands and MCP tools) has not changed. The version is not the contract. See "Compatibility with
Shikiru" in `docs/design.md`.

1. Remove `SHIKIRU_FIRST_UNSUPPORTED` and the upper bound from the version check in `cli.py`. The check fails
   only when the version is below `SHIKIRU_FIRST_SUPPORTED` (rename it `SHIKIRU_MINIMUM` if that reads better
   everywhere it is used); its messages name the minimum, not a range. The doctor report still shows the
   found version.
2. Look at the Shikiru link check in `doctor`. If it already fails when a tool the Operator calls is missing
   or its answer cannot be read, say so in the report with the code that does it. If it does not, make it
   fail in that case with the smallest change (it already lists the tools), using the tool names the adapter
   already declares.
3. Update `README.md` (the sentence about the range), `CONTRIBUTING.md` if it mentions the range, and the
   comment on the constant in `settings.py`.

Acceptance criteria:
* Table test of the version check: below the minimum fails; the minimum, a later patch, a later minor and a
  later major pass; unreadable output and a failing command still fail as today.
* A test with a fake Shikiru client shows the link check failing when a required tool is missing.
* No reference to an upper bound or "up to but not including" remains in `src`, `tests`, `README.md`,
  `CONTRIBUTING.md`.
* The gate passes.

### E40. git-cliff writes the notes and the version (normal)

Use an existing, dedicated tool instead of our own scripts. Prototyped with git-cliff 2.14.2 on a clone: it
proposes `v0.3.0` for a breaking change and `v0.2.1` for anything else below 1.0, and `v1.1.0` for a `feat`
from 1.0, which is the rule in the design. With no commit since the last tag it prints "There is nothing to
bump" and the last tag. Its notes matched our format. Start from this `cliff.toml` (validated; keep the
behavior, adjust only what the checks below need):

```toml
[changelog]
body = """
{% for group, commits in commits | group_by(attribute="group") %}
### {{ group | striptags | trim | upper_first }}
{% for commit in commits %}
* [{{ commit.id | truncate(length=7, end="") }}](https://github.com/ferrum-code-dev/shikiri-yaku/commit/{{ commit.id }}): {{ commit.raw_message | split(pat="\n") | first }}
{%- endfor %}
{% endfor %}
{% if previous.version %}**Full Changelog**: [{{ previous.version }}...{{ version }}](https://github.com/ferrum-code-dev/shikiri-yaku/compare/{{ previous.version }}...{{ version }})
{% endif %}
### Install

```sh
uv tool install shikiri-yaku=={{ version | trim_start_matches(pat="v") }}
```
"""
trim = true

[git]
conventional_commits = true
filter_unconventional = false
tag_pattern = "^v[0-9]+\\.[0-9]+\\.[0-9]+$"
sort_commits = "newest"
commit_parsers = [
  { message = "^[a-z]+(\\([^)]*\\))?!:", group = "Breaking changes" },
  { body = "BREAKING CHANGE:", group = "Breaking changes" },
  { message = "^feat", group = "Features" },
  { message = "^fix", group = "Fixes" },
  { message = ".*", group = "Other changes" },
]

[bump]
features_always_bump_minor = false
breaking_always_bump_major = false
```

1. Add `cliff.toml` (above) at the repository root.
2. `.github/workflows/release.yml`:
   - `prepare`: after the step that finds the newest green commit, `git checkout --detach <sha>`, then run
     `orhun/git-cliff-action@a9a95522b26fe6403f7bb24031f21fb573d0f5ff # v4.9.1` with `version: v2.14.2` and
     `args: --bumped-version`; its `content` output is the proposed tag (strip the `v`). A non-empty
     `version` input replaces the proposal (no other validation: PyPI and `gh release create` reject a
     version that exists). The step fails with a clear message when the proposal equals the last release tag
     (nothing to release). Delete the step that runs `next_version.py` and the step that checks PyPI for the version.
   - `github`: with the same action pinned the same way, `args: --unreleased --tag v<version> --strip all`
     on the checkout of the release commit; write its `content` output to the notes file instead of running
     `scripts/release_notes.py`.
   - Everything else (pre-release flag below 1.0, `--target`, trusted publishing, job order) stays.
3. Delete `scripts/release_notes.py`, `scripts/next_version.py`, their tests, their entries in `pyproject.toml`
   lint and type settings, and every reference to them (CONTRIBUTING.md, README.md, docs, workflow comments).
4. Update the workflow and pin tests; add a test that `cliff.toml` parses as TOML and keeps `tag_pattern`
   limited to final tags.

Acceptance criteria:
* As above. The workflow stays valid: the job graph and outputs are consistent and the existing workflow and
  pin tests pass.
* No custom release script remains. Tests never run git-cliff or the network; the owner verifies the notes
  and the proposal by running git-cliff on the repository, so report the exact commands for that.
* The gate passes. Nothing is pushed or released by the task.

### E41. A daily release marked Latest (normal)

Make the release run itself every day and mark it Latest. The target behavior is "Releasing is automatic" in
`docs/design.md`. Change `.github/workflows/release.yml` and the docs only.

1. Triggers: add `schedule` with `cron: "0 0 * * *"` to the existing `workflow_dispatch`.
2. Nothing to release is not a failure. When the proposal equals the last release tag (the case that fails
   today with "nothing to release"), `prepare` writes "Nothing to release since <tag>" to the job summary,
   sets an output `release` to `false` and succeeds; otherwise `release` is `true`. `build`, `pypi` and
   `github` run only when `release == 'true'` (`if:` on each job, so a skipped run is green). A given
   `version` input still means `release == true`.
3. Latest: `gh release create` gets `--latest` and loses `--prerelease` in all cases (GitHub does not let a
   pre-release be Latest). Remove the code that chose the pre-release flag by major version.
4. Docs: `CONTRIBUTING.md` "Releasing" says the release runs every day at 00:00 UTC without approval, can be
   started on demand, ends quietly when nothing changed, and how to recover from a failed run (fix `main`;
   the next run or a manual run starts clean). Remove every sentence about approving `pypi`. Keep the
   one-time setup paragraph, adding that the `pypi` environment has no reviewer and allows only the `main`
   branch (configured by the owner in the repository settings, not in code). Mention in `README.md` only
   what it already says about releases if it contradicts this (pre-release, approval).

Acceptance criteria:
* The workflow test checks the triggers (schedule and manual), the permissions, the job order and that
  `build`, `pypi` and `github` depend on the `release` output; the pin test still passes.
* `gh release create` carries `--latest` and no `--prerelease` (a test on the workflow text).
* No custom script is added. Nothing is pushed or released by the task.
* The gate passes.

### E42. A resilient daily release (normal)

Make the daily release resilient and stop it from releasing for documentation alone. See "Releasing is
automatic" and "Release notes come from commits" in `docs/design.md`. Change `cliff.toml`,
`.github/workflows/release.yml` and the docs only.

1. `cliff.toml`: in `commit_parsers`, before the catch-all `Other changes` parser, add
   `{ message = "^(docs|test|chore|ci|build|style|refactor)", skip = true }`. The two breaking-change parsers
   stay first, so a breaking `docs!` is still listed and still releases. Prototyped: docs/chore/test-only
   commits propose the current version ("nothing to bump"), `docs` plus `fix` proposes the next patch with
   only the fix in the notes.
2. `prepare`: the newest green commit must be a descendant of the last release tag
   (`git merge-base --is-ancestor <tag> <sha>`); otherwise treat it as nothing to release.
3. `build`: after the build and the file name check, install the wheel in a clean environment and check its
   version: `uv run --isolated --no-project --with dist/<wheel> shikiri-yaku --version`, whose output must contain
   the release version; fail otherwise.
4. `pypi`: set `skip-existing: true` on the publish action. `github`: stop downloading `dist` and attaching it
   (`gh release create` gets no files); it keeps the notes, `--target`, `--latest`.
5. Docs: `CONTRIBUTING.md` "Releasing" says what is left out of releases (the list above), that a failed run is
   finished by the next run (or a manual run), and that the release has no attached files.

Acceptance criteria:
* The workflow test checks the `skip-existing` setting, that `github` does not download `dist`, the
  smoke step before upload, and the ancestor check; the pin test still passes.
* A test parses `cliff.toml` and checks the skip parser comes after both breaking-change parsers and before
  the catch-all.
* No custom script is added. Nothing is pushed or released by the task.
* The gate passes.

### E43. Delete `record_telegram.py` (normal)

The script records real Bot API replies into `tests/fixtures/telegram/recorded/`. That folder has never
existed; the fixtures are curated by hand, and the script handles a bot token for no recorded gain. Git
history keeps it.

1. Delete `scripts/record_telegram.py` and its entry in `pyproject.toml`.
2. `CONTRIBUTING.md`: remove its bullet; `tests/fixtures/telegram/README.md`: rewrite the sentence that points
   to it (replacing fixtures with real replies is a manual, by-hand task done with a test bot; say no script
   does it). Keep the rule that real replies are redacted of tokens and ids before they are committed.
3. `grep` finds no other reference to `record_telegram` outside git history and `tasks/plan.md`.

Acceptance criteria:
* The gate passes. Nothing is pushed by the task.

### E44. The contract check runs in CI (normal)

`scripts/contract_check.py` is the only guard against a Shikiru release that breaks the Operator, and nothing
runs it. See "Compatibility with Shikiru" in `docs/design.md`.

1. New `.github/workflows/contract.yml` named "Shikiru contract": triggers `push` to `main`, `pull_request`,
   `schedule` (`0 1 * * *`) and `workflow_dispatch`; `permissions: contents read`; a `concurrency` group per
   ref that cancels older runs.
2. One job on `ubuntu-24.04` (timeout 20 minutes): check out the Operator; set up uv exactly as `ci.yml` does
   (same pinned actions and versions); `uv sync --locked`; find the latest Shikiru release tag with
   `gh release view --repo ferrum-code-dev/shikiru --json tagName --jq .tagName` (`GH_TOKEN` from
   `github.token`); check out `ferrum-code-dev/shikiru` at that tag into `shikiru-src` with
   `actions/checkout` (pinned like the others, `persist-credentials: false`); `uv sync --locked --project
   shikiru-src`; run `uv run python scripts/contract_check.py --shikiru-checkout shikiru-src`. Print the tag in
   the job summary.
3. `release.yml` is not touched: it looks only at runs of `ci.yml`, so a red contract run never blocks or
   triggers a release. A test says so (the release workflow names `ci.yml` and not `contract.yml`).
4. Update the `contract_check.py` docstring (CI runs it; the manual form stays valid) and `CONTRIBUTING.md`
   (what the workflow does, how to run it by hand: `scripts/contract_check.py --shikiru-checkout <path>`,
   needs git and tmux).
5. If `contract_check.py` fails on a fresh Ubuntu runner for a reason of the runner (for example a missing
   tool), fix the script or the workflow; do not skip the check. If the script cannot run unattended for a
   reason you cannot fix within the task, stop and report.

Acceptance criteria:
* The existing pin test covers the new workflow and passes; a test checks the triggers and that
  `release.yml` does not mention `contract.yml`.
* The gate passes. Nothing is pushed by the task.

### E45. The contract check is a job of CI; scripts live in `.github/` (normal)

E44 added the contract check as a workflow of its own. It belongs to `ci.yml`, the script belongs under
`.github/`, and `tasks/drills.md` goes. See "Compatibility with Shikiru" and "Verification" in
`docs/design.md`.

1. `git mv scripts/contract_check.py .github/scripts/contract_check.py`; the `scripts/` folder disappears.
   Update its docstring, the `pyproject.toml` per-file lint entry and every reference to the old path.
2. `ci.yml`: add a second job `contract` (name "Shikiru contract", `ubuntu-24.04`, no matrix, 20-minute
   timeout) next to `check`, with the steps of `.github/workflows/contract.yml` (latest Shikiru release tag
   in the job summary, Shikiru checked out at that tag into `shikiru-src`, tmux installed, both locked
   environments synced, the script run from its new path). Delete `.github/workflows/contract.yml`. No
   schedule: `ci.yml` runs on push and pull request only. The job is part of the CI run, so a failure turns
   the run red and, as for any CI failure, no release takes that commit.
3. Delete `tasks/drills.md`. `CONTRIBUTING.md`: remove the paragraph that points to it and update the
   contract-check paragraph (a CI job; the manual form is `uv run python
   .github/scripts/contract_check.py --shikiru-checkout <path>`, needing git and tmux). Do not edit
   `tasks/plan.md` or `tasks/todo.md` history for it, except ticking your own line.
4. Tests: the workflow tests describe the new layout (a `contract` job in `ci.yml`, no `contract.yml`; the
   release workflow still names only `ci.yml`); the pin test passes.

Acceptance criteria:
* `grep -r "scripts/contract_check\|drills.md\|contract.yml"` finds nothing outside `tasks/` and git
  history.
* The gate passes. Nothing is pushed by the task.

### E46. The contract job runs with a tmux that Shikiru supports (normal)

CI run 42851887323: the `Shikiru contract` job failed at the first tmux call of Shikiru's engine with
`invalid option: allow-set-title`. The Ubuntu 24.04 runner installs tmux 3.4 from apt; Shikiru requires
tmux 3.5 or newer (its README) and its own CI builds 3.5a from source on Linux and uses `brew install tmux`
on macOS. Nothing is wrong with the contract; the job's tool is too old.

1. In `ci.yml`, the `contract` job runs on `macos-15` (same timeout) and installs tmux with `brew install
   tmux` in place of the apt steps. A step after it runs `tmux -V` so the version is in the log.
2. The job keeps everything else (latest Shikiru release tag, checkout at that tag, both locked environments,
   the script). If `brew` leaves tmux older than 3.5, the step fails with a message that says so.
3. `.github/scripts/contract_check.py` prints `tmux -V` at the start of its report.
4. `CONTRIBUTING.md` says the contract check needs tmux 3.5 or newer.
5. Workflow tests describe the job on macOS; the pin test passes.

Acceptance criteria:
* No Linux build of tmux and no `sudo` in the workflow.
* The gate passes. Nothing is pushed by the task.

### E47. A command no longer fails on macOS when its process group has just exited (normal)

This is a bug in `src/shikiri_yaku/adapters/commands.py`, not only a flaky test. CI run 42854345693 (macOS):
`test_a_child_outliving_its_leader_is_killed_at_the_timeout` failed with `PermissionError: [Errno 1]
Operation not permitted` raised by `os.killpg(group_id, 0)` in `_group_exists`. The same test failed the same
way in run 42829345466's predecessor on `1abcf83`. macOS answers `EPERM`, not `ESRCH`, when a process group
holds only processes that have just exited and not yet been reaped; the host of the Operator is macOS, so a
real command can hit this while the runner waits for its group to end. The group is ours (we started its
leader), so a permission error can only mean the group is gone.

1. `_group_exists` returns `False` for `PermissionError` as well as `ProcessLookupError`, with a comment that
   says why (macOS reports `EPERM` for a group of exited, unreaped processes; the group is ours).
2. `_kill_group` already suppresses `ProcessLookupError` around `os.killpg(..., SIGKILL)`; suppress
   `PermissionError` there for the same reason.
3. A unit test makes `os.killpg` raise `PermissionError` for the signal 0 probe (monkeypatch of the stdlib
   function, not of an internal class) and shows `_wait_for_group_exit` returns instead of raising, and that a
   command whose group reports `EPERM` after its leader exited returns its result.

Acceptance criteria:
* The test in 3 fails without the change and passes with it.
* `test_a_child_outliving_its_leader_is_killed_at_the_timeout` passes 20 consecutive runs locally
  (`for i in $(seq 20); do uv run pytest tests/unit/test_commands.py -q || break; done`); report the result.
* The commit subject is `fix(commands): ...` written for a user.
* The gate passes. Nothing is pushed by the task.

### E48. Check the Shikiru contract every day at 01:00 UTC (normal)

Shikiru releases at 00:00 UTC. The contract job should run an hour later even when the Operator has no new
commit, so a Shikiru release that breaks the Operator shows up the same night. Change `ci.yml` and the docs
only.

1. `ci.yml` gets `schedule` with `cron: "0 1 * * *"` next to `push` and `pull_request`.
2. The `check` matrix job (ubuntu and macOS) gets `if: github.event_name != 'schedule'`, so a scheduled run
   runs only the `contract` job.
3. The concurrency group of a scheduled run is its own, so it never cancels or is cancelled by a CI run of
   a push: for example `group: ${{ github.workflow }}-${{ github.event_name == 'schedule' && 'schedule' ||
   github.ref }}`. `cancel-in-progress` stays true.
4. The release workflow is not touched: it reads only runs of `ci.yml` with event `push`, so a scheduled run,
   green or red, never blocks or enables a release. A test in the release workflow tests says so (the
   run lookup keeps `--event push`).
5. `CONTRIBUTING.md` and the contract paragraph of `docs/design.md` are not edited by the task (the owner
   updates the design); in `CONTRIBUTING.md` add one sentence: the contract job also runs every day at 01:00
   UTC against the latest Shikiru release.

Acceptance criteria:
* Workflow tests check the schedule, the `if` on `check`, the separate concurrency group for scheduled runs
  and that `contract` has no `if` on the event.
* The pin test passes. The gate passes. Nothing is pushed by the task.

### E49. The daily contract check runs only after a Shikiru release (normal)

E48 runs the contract job every night at 01:00 UTC. It should run on a scheduled run only when Shikiru
published a release in the last 24 hours; pushes and pull requests always run it. Change `ci.yml` and the
docs only. No secret, no trigger from the Shikiru repository.

1. New job `shikiru-release` ("Latest Shikiru release") on `ubuntu-24.04`, with a short timeout, that runs
   on every event: `gh release view --repo ferrum-code-dev/shikiru --json tagName,publishedAt` (`GH_TOKEN`
   from `github.token`), outputs `tag` and `fresh`; `fresh` is `true` when `publishedAt` is less than 24
   hours ago (the window is a named value in the step). It writes the tag and its age to the job summary.
2. `contract` gets `needs: shikiru-release` and `if: github.event_name != 'schedule' ||
   needs.shikiru-release.outputs.fresh == 'true'`; it uses the `tag` output for its checkout of Shikiru
   instead of looking the release up itself (remove its own lookup step).
3. `check` and the concurrency group stay as E48 left them. A scheduled run with no fresh release is green
   with `contract` skipped.
4. `CONTRIBUTING.md`: the sentence added by E48 says the daily run happens only when Shikiru released in the
   last 24 hours.

Acceptance criteria:
* Workflow tests check the new job, the `needs` and the `if` of `contract`, and that the lookup step is gone
  from `contract`.
* The pin test passes. The gate passes. Nothing is pushed by the task.

## Retired outline

The outline of Phases B to E that stood here before the phases were written in detail is retired.
Every Phase B to E entry in `tasks/todo.md` is checked. One conditional item from it stays open:
`RuleClassifier` (`src/shikiri_yaku/domain/rule_classifier.py`, `_check_claims`) rejects two rules that
claim one reason. Relax that to (reason, verdict) pairs only when a second category shares
`decision_required`. Today only infrastructure's `HOST_TOOL_RULE`
(`src/shikiri_yaku/extensions/infrastructure/rules.py`) claims it.

## T-204: Tools, part 1 of 2

Add the tool port, configuration, item synchronization and presentation, topic lifecycle,
health and doctor support, with an empty adapter registry. Leave answering, commands and tool
changes to status, details, pending and help for part 2. Do not migrate the journal.

Acceptance criteria:

- Without tools configured, no new job, topic, command, help line or status line appears and
  existing behavior is unchanged.
- Fake-tool tests cover new items shown once, first-sync questions without old notices, closing
  unlisted questions, replacing changed questions by a new id, failed handlers leaving questions
  open, and arbitrary exceptions or hangs not stopping the Operator.
- An unknown adapter or invalid tool name stops startup with the key named.
- Document the configuration and that no tool adapter ships yet; `uv run poe check` passes.

## T-205: Tools, part 2 of 2

Implement tool answers and commands, including confirmation, task submission, journaled
operations and recovery. Share the tool sync lock and synchronize after each act or command.
Add tool support to status, details, pending and help, and document the chat commands.

Acceptance criteria:

- Without `[tools]`, behavior is unchanged and existing tests keep their expectations; report
  any expectation that must change and why.
- Fake-tool tests cover every act result, a crash after issue, double tap, Confirm, reply answer,
  task choice including unknown submission and restart, command outcomes, and pending re-showing
  an open question.
- A task choice uses the existing submit path and is never submitted twice.
- `uv run poe check` passes.

## T-214: Fix three defects in tool answers

Fix three defects in tool answers, found with a fake tool. Without configured tools nothing
changes, and `docs/design.md` is not edited.

Acceptance criteria:

- A reply whose text is a command takes the command route and never reaches `act`.
- A tap, reply or Confirm on a tool question the tool cannot read tells the PO that the answer
  was not sent and to try again; the question stays open and nothing is journaled. A Details tap
  on such a question tells the PO the tool did not answer.
- A task choice with a request longer than the channel limit shows the component and the whole
  request in parts within the limit, in order, with Confirm on the last part; the text is
  screened for a secret before it is split, and Confirm submits the request.
- One behavior test per defect in `tests/unit/test_tool_answers.py`; `uv run poe check` passes.
