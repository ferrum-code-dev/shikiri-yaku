# Todo

## Planned work: Google Antigravity CLI (agy) Expert adapter and `_expert-fs` (T-215)

### G4

- [ ] G4. Add pure-Python, read-only, scope-confined filesystem MCP server (`src/shikiri_yaku/adapters/expert_fs.py`, `shikiri-yaku _expert-fs` in `bootstrap.py`) and offline unit tests (`tests/unit/test_expert_fs.py`).

## Acceptance criteria
- `src/shikiri_yaku/adapters/expert_fs.py` implements pure-Python, read-only `list_dir`, `find_files`, and `grep_search` with bounded output (named constants or settings), `.git` and binary-file skipping, and `Path.resolve()` confinement to the allowed root directories.
- `src/shikiri_yaku/bootstrap.py` exposes `shikiri-yaku _expert-fs <dir1> [<dir2> ...]` over FastMCP stdio following the `_expert-web` pattern, naming no agent in `bootstrap.py`, `common.py`, or `settings.py`.
- `tests/unit/test_expert_fs.py` covers scope confinement across multiple allowed roots, `..` traversal refusal, symlink escape refusal (both target path and symlinked children), output bounds/caps, `.git` and binary skipping, and normal `list_dir`, `find_files`, and `grep_search` behavior without subprocesses or network calls.
- `tests/unit/test_agent_registry.py` and `uv run poe check` pass.

### G5

- [ ] G5. Implement `AgyExpert` in `src/shikiri_yaku/adapters/agents/agy.py` with per-turn workspace plugin (`expert_web` + `expert_fs`), `PreToolUse` allowlist hook, offline unit tests (`tests/unit/test_agy_expert.py`, `tests/unit/test_composition.py`), and docs (`README.md`, `docs/reference.md`), after G4.

## Acceptance criteria
- `src/shikiri_yaku/adapters/agents/agy.py` implements `AgyExpert(CliExpert)` and exports `AGENT = AgentAdapter(name="agy", reasoner=AgyRung, expert=AgyExpert)` (`sketcher=None`), generating per-turn `.agents/plugins/expert-web/{plugin.json,mcp_config.json}` (`expert_web` and `expert_fs`), `.agents/{hook.py,hooks.json}` (strict allowlist with fail-closed shell fallback), concurrent-safe `-p <prompt>` argv with empty stdin, exact `--settings` `permissions.deny`/`permissions.allow` (never `--dangerously-skip-permissions`), envelope parsing, `ExpertAnswer`/`AdminAnswer` validation, and `_check_session` continuity checks.
- `tests/unit/test_agy_expert.py` provides table-driven offline tests covering first and resumed turn argv, effort override, per-turn plugin/hook file generation (including turn-2 `event_id` updates and hook script allow/deny decisions), `ExpertAnswer` and `AdminAnswer` validation, session validation/mismatch, scope and conversation-file checks, error/non-zero/timeout shapes, and ladder resume/handoff.
- `tests/unit/test_composition.py` is updated for the sorted Expert adapter list (`agy, claude, codex, muse`) and accepts `agy:<model>[:<effort>]` in `[expert].ladder`; `tests/unit/test_agent_registry.py` passes untouched.
- `README.md` and `docs/reference.md` document `agy` Expert support, effort support, `_expert-fs` read-only tools, hook-timeout fail-open residual risk, and `~/.gemini/antigravity-cli/` session and MCP descriptor storage; `docs/design.md` is unchanged.
- `uv run poe check` passes.

### G6

- [ ] G6. Run live smoke probe against real `agy` 1.5.28 in isolated temp dirs verifying `_expert-web`, `_expert-fs`, multi-turn `--conversation` resume, `ExpertAnswer` output, and tool denials, record findings in `tests/fixtures/agy/README.md`, and clean up all probe artifacts, after G5.

## Acceptance criteria
- Live smoke probes against real `agy` 1.5.28 verify `shikiri-yaku _expert-web` (`web_fetch` grant/refusal) and `shikiri-yaku _expert-fs` (`list_dir`, `find_files`, `grep_search`) through the workspace plugin, `permissions.allow`, and `PreToolUse` allowlist hook without modifying `~/.gemini/config/mcp_config.json`.
- Live probes verify multi-turn `--conversation <id>` resume with an updated `event_id` on turn 2, valid `ExpertAnswer` structured JSON output, and denial of `search_web`, `run_command`, and `write_file`.
- `tests/fixtures/agy/README.md` records the redacted live smoke-probe results, date, `agy` version, and updated Expert verdict; `docs/design.md` is unchanged.
- All temporary probe directories are removed, started processes are stopped, and all probe conversations are cleaned up by exact id with `agy conversations clean --yes <id>`.
- `uv run poe check` passes (or `git diff --check` if only documentation/fixtures changed).

## Planned work: Google Antigravity CLI (agy) adapter (T-206, T-210)

### G1

- [x] G1. Probe `agy` CLI (1.5.28+) in isolated temp directories and capture redacted fixtures under `tests/fixtures/agy/` (done in T-207; initial gates failed, superseding cancelled T-208/T-209 with G1b–G3 below).

### G1b

- [x] G1b. Probe `agy` 1.5.28 workspace hooks (`.agents/hooks.json` `PreToolUse`), workspace plugins (`.agents/plugins/expert-web/`), and `trustedWorkspaces` in isolated temp directories and update `tests/fixtures/agy/`.

## Acceptance criteria
- Redacted fixtures and updated verdicts/documentation in `tests/fixtures/agy/README.md` are committed under `tests/fixtures/agy/`, recording the tested `agy` version, date, redactions, exact verified hook/plugin/settings shapes, `trustedWorkspaces` effect, broken-hook fail-open behavior and residual risk, and explicit pass/fail verdicts for both the Reasoner and Expert gates.
- The Reasoner gate is verified by real probes with `<cwd>/.agents/hooks.json` deny-all `PreToolUse` paired with `permissions.deny` (`command(*)`, `write_file(*)`), confirming `search_web`, `read_file`, `write_file`, `edit_file`/`replace_file_content`, `run_command`, and subagent/workflow calls are blocked without hanging while schema-constrained `BlockerAnswer` JSON still succeeds, and recording whether `permissions.deny` alone blocks `read_file(*)` or other tools.
- The Expert gate is verified by real probes with `<cwd>/.agents/plugins/expert-web/` (`plugin.json` + `mcp_config.json`) and a `PreToolUse` allowlist hook without modifying `~/.gemini/config/mcp_config.json`, confirming only read-only file inspection tools and `expert_web` are allowed while `search_web`, `read_url_content`, browser tools, `run_command`, write/edit tools, and subagents/workflows are denied, and confirming multi-turn `--conversation <id>` resume works when `mcp_config.json` is updated with a new `event_id` on turn 2.
- No production code changes, no files outside `tests/fixtures/agy/` and `tasks/todo.md` are modified, all temporary probe directories are removed and started processes stopped, and `git diff --check` passes.

### G2

- [x] G2. Implement `AgyRung` in `src/shikiri_yaku/adapters/agents/agy.py` (with scratch `.agents/hooks.json` and verified `--settings`), register `agy` in `registry.py`, add unit tests and update docs, after G1b (supersedes cancelled T-208).

## Acceptance criteria
- `src/shikiri_yaku/adapters/agents/agy.py` implements `AgyRung` (creating the per-call scratch `.agents/hooks.json` and verified `--settings`) and exports `AGENT = AgentAdapter(name="agy", reasoner=AgyRung, expert=None)`, and `src/shikiri_yaku/adapters/agents/registry.py` registers `agy` by module only; `tests/unit/test_agent_registry.py` passes untouched.
- Table-driven offline tests in `tests/unit/test_agy_rung.py` fix the argument list (with and without effort, verified safety flags/settings present, forbidden unsafe flags absent), verify scratch `.agents/hooks.json` creation and content, and cover captured-fixture cases: valid `BlockerAnswer` with usage extraction, error/failed result, missing result, invalid schema, malformed/non-JSON output, non-zero exit, timeout, `agy --version` probe failure, and ladder fallback.
- `tests/unit/test_composition.py` is updated for the sorted Reasoner adapter list (`agy, claude, codex, muse`), and `agy:<model>` / `agy:<model>:<effort>` are accepted in `[reasoner].ladder`.
- `README.md` and `docs/reference.md` document `agy` as a Reasoner adapter, its effort support, `doctor` probe behavior, and its verified hook/permission defense-in-depth, fail-open and session-storage limits; `docs/design.md` is unchanged and any design gaps are noted in the report.
- `uv run poe check` passes.

### G3

- [x] G3. Implement `AgyExpert` in `src/shikiri_yaku/adapters/agents/agy.py` using verified per-turn `.agents/plugins/expert-web/mcp_config.json` and `.agents/hooks.json` allowlist (or fail closed with `expert=None` if G1b's Expert gate failed), add unit tests and update docs, after G2 (supersedes cancelled T-209).

## Acceptance criteria
- If G1b's Expert safety and MCP gate passed: `AgyExpert` is implemented in `src/shikiri_yaku/adapters/agents/agy.py` and wired into `AGENT` with `sketcher=None`, using verified per-turn `.agents/plugins/expert-web/mcp_config.json` (without touching `~/.gemini/config/mcp_config.json`) and `.agents/hooks.json` allowlist; `tests/unit/test_agy_expert.py` has table-driven offline tests covering first and resumed turn argv, per-turn plugin/hook file generation including turn-2 `event_id` updates, `--add-dir` scope, effort override, session tracking/mismatch, `ExpertAnswer` and `AdminAnswer` validation, scope and conversation-file checks, `expert_web` MCP wiring and web-grant flow, failure/timeout cases, and ladder resume/handoff; `tests/unit/test_composition.py` is updated for the sorted Expert adapter list (`agy, claude, codex, muse`).
- If G1b's Expert safety and MCP gate failed: `AGENT` keeps `expert=None`, no safety boundary is weakened, a unit test confirms `agy` is rejected in `[expert].ladder`, and the exact verified limitation is documented in `README.md` and `docs/reference.md`.
- `README.md` and `docs/reference.md` accurately describe `agy` Expert support (or its Reasoner-only limitation), effort support, and verified hook/permission, fail-open, scope and session-storage limits; `docs/design.md` is unchanged and any design gaps are listed in the report.
- `tests/unit/test_agent_registry.py` and `uv run poe check` pass.

## Planned work: Replace a pull request's older message (T-203)

- [x] T-203. Delete the older review message of a pull request: the T-216 conflict retry's same-URL re-announcement closes the old signal and deletes its review copy; an interrupted deletion is tried again, and scheduled reminders remain separate.

## Planned work: Keep a stopped macOS service stopped (T-202)

- [x] T-202. Keep a stopped macOS service stopped: stop unloads the job; start, restart and status follow `launchctl print`.

## Planned work: Close the channel contract (T-201)

- [x] T-201. Close the channel contract gaps: health scope, neutral wording, refused-secret test.

## Planned work: Channel contract (F6–F11)

### F6

- [x] F6. Move message policy out of the channel adapter.

## Acceptance criteria
- The channel adapter does not use `Copies` and screens no secrets. Its send, edit and delete only talk to the platform and check the platform's own limits.
- `OutboxSender` refuses a message that carries a secret form before any channel call, with the form as the reason; the PO gets the same notice as today.
- `CopyEditor`: an edit that carries a secret form is not made; the sent copy is deleted, with the attempt and the notice journaled before the platform call, a failed deletion is not repeated, and the edit is given up. An edit the platform refuses is journaled on its copy, the PO is told, and the edit is given up.
- The notice about an interrupted admin command goes through the outbox, once per op and tagged with its conversation. Only `OutboxSender` calls send, so a failed delivery after a restart is tried again.
- `PlaceGoneError` replaces the comparison with `TOPIC_GONE_REASON`; the stored refusal reason is `place_gone`.

### F7

- [x] F7. Bundle the channel and inject its limits, after F6.

## Acceptance criteria
- Each consumer takes only the part it uses.
- `max_text` and `max_file_bytes` come from the channel. `MESSAGE_TEXT_LIMIT`, `CALLBACK_DATA_LIMIT` and `DOWNLOAD_LIMIT_BYTES` live in the adapter. The core, the extensions and the journal get the limits through constructors or arguments, and the file size notice is built from the limit.
- One function in `bootstrap.py` builds the channel from its settings section. The rest of the composition uses only the bundle: it builds and names no Telegram class outside that function, its transport factory and the topic repair commands, and takes secrets from the bundle without an `isinstance` check. Until F8 that function also hands over the Expert topic operations, and the composition still reads `group_id` and `shared_group`.
- The inbound health scope keeps its value, so an open health signal still closes after an upgrade.
- No migration and no configuration change.

### F8

- [x] F8. Rooms and shared chat, after F7.

## Acceptance criteria
- No module of `app`, `domain` or `extensions` takes a group id or builds a destination from a group and a thread. A conversation keeps its room id as text; `ExpertTopics` and `TopicDeletion` are gone. No migration: the journal converts the stored thread number. The journal stops writing conversation rows into the `topics` table, after checking that nothing reads them.
- An event belongs to a conversation when `room_of` names its open room.
- Without `rooms`, `/expert` and `/admin` are refused as today.
- Shared chat behaves as today: a command in a place that is not main, not a component's and not an open room gets no reply; an unaddressed `/expert` or `/admin` in the main place offers the selection button, only to listed admins for `/admin`; one addressed to another instance is ignored; `/submit` for an unknown component gets no reply.
- Web and admin taps count only from the recorded message of that request or proposal.
- The notice about a refused room deletion goes to the Operator's own places.
- One `Inbound.command` property reads a command's name, instance and arguments, and replaces the separate parsing in `domain/inbound.py`, `commands.py`, `inbound_service.py`, `expert.py` and `expert_turns.py`.

### F9

- [x] F9. Channel-neutral event identity, after F8.

## Acceptance criteria
- `Inbox.fetch(cursor, wait_s)` and its documented confirmation rule match the contract.
- Ids come from a stored counter per channel: strictly increasing, never used again, also after a conversation is erased, and greater than every id the journal already holds and than the stored offset minus one.
- An event delivered again is not stored twice, including one stored before the upgrade.
- `sender` is text in the journal and in code; `bootstrap.py` converts configured owners and admins. Settings do not change, and old audit payloads are not rewritten.
- The Telegram cursor is the last update id plus one, and the stored offset is carried over.
- One test upgrades a journal of schema 28 that holds a pending inbound item, a pending Expert turn, an offered proposal, an admin op, a sent question and a stored offset: nothing is lost or handled twice, the old buttons work, and `PRAGMA foreign_key_check` is empty.
- The commit type is marked `!`.

### F10

- [x] F10. One opaque place, after F9.

## Acceptance criteria
- No module of `app`, `domain`, `extensions` or `ports` reads, splits or builds a place id.
- The migration turns stored chat and thread into the place of every message; keeps a notice unique per key, channel and place and a sent reference unique per channel and direction; gives conversations an origin place and a text room id; rewrites the destination inside stored submit ops; and renames the stored kind `topic_closed` to `room_closed`. The topic table of the Telegram adapter stays as it is.
- A sent copy is looked up by channel and message reference.
- Behavior change: a tap carries the place of the tapped message, so a reply to it appears where the button is. The adapter takes a tapped message's thread only when the platform marks it as a topic message, and General is no thread.
- One test upgrades a journal that holds messages in a private chat, in General, in a component topic and in a room, a pending message, a copy waiting for its final edit, a signal waiting for reminders, an open conversation and an unfinished submit op. Afterwards each pending message goes to the same chat and thread, taps resolve, reminders and replacements work, and ending the conversation removes all its rows.
- The commit type is marked `!`.

### F11

- [x] F11. Neutral words and proof, after F10.

## Acceptance criteria
- Texts the core sends speak of the conversation and its chat, not of topics or forum groups. The button of a new conversation reads *Open conversation*. The README and `docs/reference.md` match.
- No file under `app`, `domain`, `extensions` or in `ports.py` contains `topic`, `forum` or `update_id`; `tests/unit/test_channel_boundary.py` enforces it.
- A fake channel in the tests, with text ids that are not numbers, a limit of 2000 characters and a deleter that refuses messages it did not send, passes offline: a forwarded signal answered by a tap; an Expert conversation opened, continued, closed and erased; and a refused secret.
- A fake channel without `rooms` and `shared` refuses `/expert` and serves signals.

## Planned work: An ended conversation leaves no command replies (T-193)

- [x] T-193. Erase the reply keys of an ended conversation's messages.

## Planned work: View the tasks of a proposal

- [x] F5. Show the tasks of a proposal on request.

## Planned work: Expert file selection and sketch progress

- [x] F3. Name only the files a task needs.
- [x] F4. Give sketches their own time limit and show progress, after F3.

## Planned work: Expert conversation files (T-184)

### F1. Resolve the file-transfer design

- [x] F1. Resolve the design conflict and specify file transfers after explicit authorization.

## Acceptance criteria
- Authorization is obtained before any design edit; otherwise the conflict is reported and implementation remains blocked.
- The design specifies file transfer, security, lifecycle, failures, recovery and detection limits; `git diff --check` passes.

### F2. Attach files to tasks and draw sketches

- [x] F2. Attach files to submitted tasks and draw sketches on request, after F1.

## Acceptance criteria
- Attached files reach the Expert and are named by absolute path in submitted tasks; a requested sketch reaches the topic; failures are reported to the PO.
- The README states the limits; offline tests pass with `uv run poe check`, or unrelated failures are reported.

## Planned work: Show why no Expert rung answered (T-183)

- [x] T-183. Show bounded, secret-screened rung failure reasons in the Expert topic reply.

## Planned work: Expert first answer fails (T-181)

- [x] T-181. Require every field of the Expert answer schema, which the offline test verifies; Codex has not been checked live since the fix. Claude's expired login, the installed build without the fix and Muse's quota are not fixed by this change (see plan.md).

## Planned work: Submit Expert planning tasks to Shikiru (T-178)

- [x] T-178. Submit planning tasks in Shikiru's plan mode with a plan-and-execute request, and show the planning marker in the task list.
- [ ] T-178d. Update docs/design.md as requested; prohibited by AGENTS.md, so report the conflict.

## Planned work: Telegram command rename (T-175)

- [x] T-175a. Rename the three commands, preserve upgrade behavior, and update README.md and docs/reference.md.
- [x] T-175b. Document the default menu and configured scope and language overrides, including shared-group coordination.
- [ ] T-175c. Update docs/design.md as requested; prohibited by AGENTS.md, so report the conflict.

## Planned work: Expert task proposal settle (T-165)

E1 and E2 execute in order; details are in tasks/plan.md.

- [x] E1. Stop the false refusal notice after a proposal settles
- [x] E2. Show how many proposed tasks were submitted

## Planned work: opt-in admin mode (T-161)

A1 to A5 execute in order, and A4a follows A4; details and shared constraints are in tasks/plan.md.

### A1

- [x] A1. Document the admin command exception

## Acceptance criteria

- The design describes the model-suggested command exception, exact human approval and code execution, while retaining existing fixed-recipe rules for other host actions.
- The design specifies the requested opt-in authorization, full display, one-use expiry, execution limits, audit, secret handling, idle expiry and uncertain restart behavior.
- The documentation diff is reviewed and git diff --check passes.

### A2

- [x] A2. Open opt-in admin conversations

## Acceptance criteria

- Without a configured admin list /admin is unavailable; only listed admins can open and participate in admin conversations, including in shared groups and across duplicate updates.
- Admin conversations use each configured Expert provider with unchanged read-only tool restrictions, warn that chat is not private, and end after a short configurable idle period.
- The Expert can return a schema-validated optional command and short reason in admin mode, but no command can execute or be approved in this task.
- Existing non-admin Expert conversations and owner commands retain their behavior; offline tests cover authorization, providers, expiry and duplicate delivery.
- uv run poe check passes; unrelated failures are reported with evidence.

### A3

- [x] A3. Propose, show, approve or decline admin commands

## Acceptance criteria

- A proposed command and reason are journaled as an `admin` op in state `intended` before the message is sent, and shown in full as model-written with Run and Decline; a proposal with a known secret, a character that cannot be shown exactly or a size that does not fit one message is refused without keeping its text, and the Expert gets a turn saying so.
- Only a Run tap from a listed admin on an `intended` op of an open conversation, within `admin.approval_expiry_min` of journaling, moves it to `approved` in one conditional change; non-admin owners, duplicate taps, duplicate updates and expired taps change nothing and get the reason.
- A new proposal voids the pending one and edits its message; an unapproved one expires and loses its buttons; Decline ends the op `declined` and gives the Expert a turn saying so.
- Approval, decline, expiry and voiding are journaled with the approver and update id; nothing executes in this task.
- Offline tests cover authorization, the conditional approval under duplicate delivery, expiry, voiding and decline using fakes; uv run poe check passes; unrelated failures are reported with evidence.

### A4

- [x] A4. Run approved admin commands

## Acceptance criteria

- An approved op moves to `issued` and is recorded before the stored text runs once as `<shell> -l -c <text>` in the instance directory, outside every repository, under the host lock, with a closed stdin and no terminal; one approval never produces a second run.
- After `admin.command_timeout_s` the whole process group is killed and the op ends `failed`; output beyond `admin.output_max_bytes` is dropped and the record says so; the exit code, duration and cut flag are recorded and the op ends `confirmed` or `failed`.
- Secret values loaded at start are hidden from the output before it is written, posted or given to the Expert; the raw output is never journaled.
- The tail of the output is posted in the topic and becomes the next Expert turn.
- After a restart an `approved` op that never issued becomes `void`, an `issued` op with no result becomes `unknown` and is never run again, and the admin is told once to check the host.
- Offline tests use fakes and harmless commands through `CommandRunner` and cover one run per approval, the timeout kill, the output cut, secret hiding, concurrency under the lock, and void and unknown after a restart; uv run poe check passes; unrelated failures are reported with evidence.

### A4a

- [x] A4a. Show the result status of an admin command

## Acceptance criteria

- The posted result and the Expert turn each begin with a status line that carries the exit code, the duration, a timeout when killed, and the cut flag; the output tail follows and the whole text fits one message.
- `admin_tap` has one execution path and `ExpertProposals` has no `admin_executor` attribute.
- Offline tests, table-driven over clean exit, non-zero exit, timeout and cut output, check that the exit code, the timeout and the cut reach both the notice and the Expert turn, without asserting the exact wording; existing admin tests still pass.
- docs/reference.md mentions the status line in one sentence; uv run poe check passes; unrelated failures are reported with evidence.

### A5

- [x] A5. Report passwordless sudo in doctor

## Acceptance criteria

- With `[admin]` configured, doctor reports an *admin sudo* check that passes when `sudo -n true` fails or sudo is absent and fails when it succeeds, in both text and JSON output; without `[admin]` no check is added.
- Run, approval and execution do not read the result of the check.
- Offline tests use a fake runner for the three outcomes; no test runs `sudo`; uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: closed Expert replies (T-158)

- [x] X5a. Close the `/ask` reply when its conversation ends

## Acceptance criteria

- Each ending (topic closed, `/close`, expiry, a send to a gone topic) changes the `/ask` reply of that conversation, and only that one, to the closed text with no button; the reply of the other conversation is untouched. Table-driven over the endings and both reply kinds.
- The closed time is the time the conversation ended, and a deletion retried later keeps it.
- The ending state and its time are durable together; recovery after that write but before the reply edit uses the first time.
- Closing associates a shared-group selection reply even if the process stopped after the topic was opened but before that reply was tagged; the rows remain until its edit is confirmed or given up.
- The conversation's rows are not erased before the reply edit is confirmed or given up, and are erased after it.
- uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: T-155 risk follow-up

### X3c

- [x] X3c. Resolve the reported shared-group selection risks

## Acceptance criteria

- Each risk reported for T-155 is identified from its report and checked against the current workspace, with evidence for any already resolved or unresolvable risk.
- Each remaining risk within the task's scope is resolved and protected by behavior-focused offline verification.
- Shared-group selection preserves owner authorization and does not duplicate topics or turns across retries and restarts.
- uv run poe check passes; unrelated failures are reported with evidence.

## Current work: T-153 MCP doctor output

- [x] T-152. Suppress routine MCP request logs in doctor output
- [x] T-153. Keep doctor output readable in the real Rich log format

Acceptance criteria:
- Doctor output contains the final check results and summary without low-level application or MCP request-processing logs, including in the reported real-use path.
- When a check fails, doctor reports a human-readable cause and exits unsuccessfully; successful checks and the summary remain readable in the style of Shikiru doctor.
- Doctor continues to perform its checks, and its JSON output remains a usable report without extraneous logging.
- Offline regression coverage covers the observed logging path and failed-check reporting using fakes or harmless local commands; `uv run poe check` passes.

## Historical work: release documentation cleanup

R1 to R9 replace the T-81 parent request. Details and shared constraints are in tasks/plan.md.

### R1

- [x] R1. Document installation and instance configuration

## Acceptance criteria

- README.md gives an installation and first-run sequence for the existing Python 3.14 package, Shikiru prerequisite, instance directory, protected token file, doctor and foreground run, without claiming an unverified package release exists.
- The documented TOML parses with load_settings using a temporary fake token and local paths; required keys, optional settings/defaults, local-only components, owner IDs, forum prerequisites and Reasoner syntax match the implementation.
- Only README.md and this task's checklist entry change; no host setup, live service, network probe or real secret is used for verification.
- uv run poe check passes; unrelated failures are reported with evidence.

### R2

- [x] R2. Document daily operation and recovery

## Acceptance criteria

- README.md covers current global option placement, CLI verbs and JSON output, /status, /open, /help and /goal in private chats and topics, confirmation/Details/Stop reminders behavior and exact-command install approval.
- Service instructions distinguish writing a unit from activating it and cover macOS launchd and Linux user systemd; topic adoption/forgetting, duplicate-topic risk, doctor, logs, configuration changes and uncertain restart recovery match current code.
- README.md states the current safety and operational limits, including data sent to Telegram, authorized owners, optional-model behavior, supported install recipes, uncertain goal submissions and clean-stop timing, without speculative roadmap promises.
- uv run poe check passes; unrelated failures are reported with evidence.

### R3

- [x] R3. Clean core contract and journal references

## Acceptance criteria

- Domain, ports and journal documentation contains no obsolete design section numbers or historical task citations and still explains relevant safety/recovery invariants.
- Python syntax trees excluding docstrings are unchanged in edited files; SQL, migration data, stored identities, public interfaces and other runtime literals are unchanged.
- The comment rule remains satisfied without removing a useful why-comment merely to satisfy a search.
- uv run poe check passes; unrelated failures are reported with evidence.

### R4

- [x] R4. Clean application and adapter references

## Acceptance criteria

- The scoped source files contain no obsolete design section or historical-task citations; retained comments explain the actual behavior without assuming removed prose.
- Python syntax trees excluding docstrings are unchanged, including prompts, command recipes, error text, settings, composition, imports and public interfaces.
- Any behavior mismatch discovered while editing is reported rather than fixed in production code.
- uv run poe check passes; unrelated failures are reported with evidence.

### R5

- [x] R5. Clean test script and gate references

## Acceptance criteria

- Tests, scripts and gate descriptions no longer cite obsolete design section numbers or historical build phases; behavior explanations, fixture provenance and human-run script instructions remain useful.
- Test assertions, fixture payloads, executable statements, test collection and script arguments are unchanged; any test-name adjustment updates retained drill mappings in the same change.
- pyproject.toml changes only comments and human-readable gate/contract descriptions; dependencies, banned APIs, ignores, contract boundaries and gate commands retain the same enforcement.
- uv run poe check passes; unrelated failures are reported with evidence.

### R6

- [x] R6. Remove migrated operational detail from the design

## Acceptance criteria

- The old configuration example, user message/button walkthroughs, recipe/tutorial details and long signal/rule/handler operational tables are removed from docs/design.md, with user-facing guidance available in README.md.
- The intermediate design still explains the signal-to-handler/channel flow, fallback, typed outcomes and approval boundary, and has no broken internal links caused by this pruning.
- Only documentation and this task's checklist entry change; missing or contradictory old-design details are resolved from implementation or explicitly reported.
- uv run poe check passes; unrelated failures are reported with evidence.

### R7

- [x] R7. Finish the concise purpose and architecture document

## Acceptance criteria

- docs/design.md is a concise description of the implemented purpose and architecture, including source/classifier/router/scheduler/handler/reply/channel roles, SQLite recovery and registration in bootstrap.
- The final design contains no speculative roadmap, implementation staging, no-code claim, duplicated user setup guide or stale numbered cross-reference; retained internal links resolve.
- Architecture descriptions match the current ports, outcomes and composition, and preserve the approval and stored-argument guarantees without introducing new requirements or behavior.
- uv run poe check passes; unrelated failures are reported with evidence.

### R8

- [x] R8. Retire obsolete planning artifacts and contributor citations

## Acceptance criteria

- docs/plan.md and tasks/reasoner-spike.md are removed; useful current Reasoner constraints, contributor validation instructions and fixture provenance are retained in appropriate existing documentation.
- AGENTS.md accurately points to the concise architecture, README and active trackers without weakening gate, dependency, safety or task-size instructions.
- The drill map and fixture READMEs have no broken references to deleted files or removed design sections; human-only checks remain explicitly outside the offline gate.
- uv run poe check passes; unrelated failures are reported with evidence.

### R9

- [x] R9. Clean historical tracker references and verify documentation

## Acceptance criteria

- tasks/plan.md and tasks/todo.md retain all active release entries and historical completion states, clearly separate current work from historical implementation records, and no longer depend on deleted artifacts or obsolete design section numbers.
- A repository-wide audit finds no broken retained local Markdown links/anchors or obsolete numbered-design citations in maintained docs, source, tests, scripts or gate descriptions; intentional runtime tracker text and historical records are distinguished from documentation dependencies.
- Final diff review confirms production behavior, prompts, public interfaces, SQL/migrations, dependencies, assertions and gate enforcement are unchanged, and reports any unresolved mismatch or unavailable live verification.
- uv run poe check passes; unrelated failures are reported with evidence.


Details and acceptance criteria are in `tasks/plan.md`. Mark a task `[x]` only when its change is
merged and `uv run poe check` passes.

## Planned work: README readability

R10 and R11 replace T-126. Details and shared constraints are in `tasks/plan.md`.

### R10

- [ ] R10. Condense setup and reference guidance

## Acceptance criteria

- README.md presents the product purpose, prerequisites, installation, instance creation, configuration, command line and chat commands in concise, scannable sections without omitting supported instructions.
- All documented TOML keys, defaults, command syntax, Telegram requirements and Reasoner ladder syntax remain consistent with the implementation.
- The change is limited to README.md, docs/reference.md (where T-129 moved the full reference detail) and this task's checklist entry; production code, tests, package metadata and service state are unchanged.
- uv run poe check passes; unrelated failures are reported with evidence.

### R11

- [ ] R11. Condense operations, recovery and safety guidance

## Acceptance criteria

- README.md presents approvals, automatic actions, service operation, recovery, local state, limits and contributor validation in concise, scannable sections without omitting essential instructions.
- Documented safety and recovery behavior remains accurate, including owner authorization, exact-command install approval, topic repair, uncertain goal handling and clean-stop behavior.
- The complete README has valid retained local Markdown links and headings, and uses the Shikiru README only as a readability reference.
- The change is limited to README.md, docs/reference.md (where T-129 moved the full reference detail) and this task's checklist entry; production code, tests, package metadata and service state are unchanged.
- uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: service command group

S1 to S5 move the service commands into a `service` command group. Details and shared constraints
are in tasks/plan.md.

### S1

- [x] S1. Group the service commands under `service`

### S2

- [x] S2. Add `service start` and `service stop`

### S3

- [x] S3. `service install` starts the service

### S4

- [x] S4. Add `service status`

### S5

- [x] S5. Add `service uninstall`

## Planned work: the Expert

X1 to X7 add the Expert, a read-only agent the PO talks to in a forum topic. Details and shared
constraints are in tasks/plan.md.

### X1

- [x] X1. Describe the Expert in the design

## Acceptance criteria

- docs/design.md describes the Expert completely, and nothing in it contradicts the new text (the Reasoner's rule on file reading stays, as a rule of the Reasoner).
- The proposed Expert design file is deleted and no tracked file refers to it, except tasks/plan.md.
- Only documentation changes. `git diff --check` is clean.

### X2

- [x] X2. Expert agents and ladder

## Acceptance criteria

- A table test fixes the argument list of each adapter for a first turn and a resumed turn, including every flag that removes the agent's own web tools and write access.
- The ladder is tested with fake rungs: it stays on the last rung that answered, resumes within a provider, hands off across providers with findings and the last `handoff_turns` turns, skips a cooled-down rung, and reports when no rung answers.
- An answer outside the schema or the scope is never returned to the caller.
- Without `[expert]` nothing new runs and `doctor` is unchanged.
- uv run poe check passes; unrelated failures are reported with evidence.

### X3

- [x] X3. `/ask` opens a conversation and answers

## Acceptance criteria

- `/ask` in a component topic scopes the conversation to that component, in General to all, tested with fakes for the Channel, the topics and the Expert.
- A duplicate delivery of the same update opens one conversation and one topic.
- Each refusal and the shared-group rule are tested as a table.
- Crash points: after the journal row, after the topic, during the turn. None opens a second topic or runs a turn twice.
- `/goal`, `/status`, `/open` and `/help` outside Expert topics behave as before.
- uv run poe check passes; unrelated failures are reported with evidence.

### X3a

- [x] X3a. Reply to each `/ask` with its topic button

## Acceptance criteria

- With concurrent `/ask` commands, each button message names its own command as the message it replies to, and its button opens the topic of its own conversation.
- The reply target survives a failed send. The Telegram payload carries it with `allow_sending_without_reply`, so a command the PO deleted does not lose the button.
- uv run poe check passes; unrelated failures are reported with evidence.

### X3b

- [ ] X3b. Select an Expert in a shared group

## Acceptance criteria

- Independent instances offer their own buttons; only a selected instance opens a conversation.
- The reply targets the original command and becomes the conversation topic link after selection.
- Unauthorized or forged taps do nothing; retries and restarts do not duplicate topics or turns.
- uv run poe check passes; unrelated failures are reported with evidence.

### X4

- [x] X4. Conversation turns and topic commands

## Acceptance criteria

- Two messages sent during a running turn are answered in order, each once.
- A second turn resumes the session of the first; the effort set by `/effort` reaches the agent's argument list.
- A message in an Expert topic from someone who is not an owner starts nothing.
- Commands of other topics are not available in an Expert topic, and Expert commands are not available elsewhere.
- uv run poe check passes; unrelated failures are reported with evidence.

### X5

- [x] X5. End of a conversation

## Acceptance criteria

- Each of the three endings, and the failed send, leaves no row, no directory and no topic of that conversation, and touches no other conversation or component topic.
- Expiry counts from the last message of the conversation, by the Clock.
- A deletion Telegram refuses is retried later and reported once; the rows stay until it succeeds or the topic is found gone.
- Without the right, start-up fails with a message that names it; without `[expert]` the right is not required.
- uv run poe check passes; unrelated failures are reported with evidence.

### X6

- [x] X6. Task proposals with Submit all and Reject all

## Acceptance criteria

- Submit all issues exactly one `submit_task` per task, to the component the task names, tested with a fake ShikiruClient.
- Two taps, or a tap after a restart, submit nothing twice.
- A crash after some tasks were submitted leaves the rest unsubmitted or unknown, never repeated, and the PO is told which.
- A tap on a voided or rejected proposal submits nothing and says so.
- uv run poe check passes; unrelated failures are reported with evidence.

### X7

- [x] X7. Web access through grants

## Acceptance criteria

- A host without a grant is never contacted: tested with a fake transport, including a redirect from a granted host to another one and a URL that is not `https`.
- One request per host and turn is shown once; two taps store one grant and start one turn.
- A grant given in one conversation serves the next conversation without a question.
- The argument lists of X2 still remove every other web tool, and the web tool is the only MCP server the agents get.
- uv run poe check passes; unrelated failures are reported with evidence.

## Planned work: the Muse Code agent

M1 to M5 add Muse Code as a third agent of the Reasoner and the Expert. Execute each entry as a
separate task in order; M2 must establish the component write boundary before M5 starts. Details and
shared constraints are in tasks/plan.md.

### M1

- [x] M1. Move the CLI adapters into one module per agent

## Acceptance criteria
- The existing Reasoner and Expert tests pass with only their imports and construction calls changed; no assertion changes.
- No agent module imports another, and `common.py` and `registry.py` contain no agent name; a test enforces it.
- `bootstrap.py` and `settings.py` contain no agent name. An unknown adapter is rejected with the same message as before, from `doctor` and from `run`.
- A test registers a fake agent through the registry and runs a rung built for it, without editing `common.py`.
- import-linter passes and the contracts are not weakened.
- uv run poe check passes; unrelated failures are reported with evidence.

### M2

- [x] M2. Probe Muse for the Expert and capture fixtures

## Acceptance criteria
- `edit_file` and `write_file` are tried under the Expert's flags in the scratch directory, in a temporary directory outside it and in a directory that stands for a component, by absolute path, by a symlink and by a `../` path; a subagent, `monitor` and `workflow` are tried too. The report states where each succeeds. If a component can be written by any route, M5 is not started.
- The results match the hand probe recorded in tasks/plan.md, or the report says how they differ. Another installed `muse` version is run over the same probes, or the report says that only 1.4.15 was checked.
- The fixtures include the refusals `absolute path is outside the workspace`, `path escapes workspace` and `tool policy denied shell execution`.
- Where `add_memory` writes is confirmed, and the report says whether the conversation's directory keeps it to one memory directory per conversation.
- The real `_expert-web` server is loaded through `-c mcpServers.expert_web=...`, its tool is called, and an ungranted host is refused as in X7.
- Three turns with one `--session-id` and a schema resume correctly; the session id in the stream equals the one passed.
- A new UUID, a used UUID and a SIGTERM then resume are recorded with exit code and last record.
- Redacted fixtures for success with usage, each seen failure text, an interrupted run and a policy-denied tool call are committed under `tests/fixtures/muse/` with a README.
- Nothing outside temporary directories and `tests/fixtures/muse/` is written; probe directories are removed. `git diff --check` is clean.

### M3

- [x] M3. Muse Reasoner rung

## Acceptance criteria
- A table test fixes the argument list: required flags present, `--disable-write`, `--trust-workspace`, `--yolo`, `--disable-sandbox` and `--disable-approval` absent, the prompt last, the effort passed only when named.
- Fixture cases: valid answer, failed terminal, no terminal, schema mismatch, non-zero exit, timeout, non-JSON output; each is a `ReasonerError` naming the rung.
- The call record has summed token counts and `None` for duration and cost, and is `None` without `run.usage`.
- `muse:<model>[:<effort>]` is accepted in a ladder and shown by `doctor` and `/status`.
- README.md and docs/reference.md list `muse` and its limits.
- uv run poe check passes; unrelated failures are reported with evidence.

### M4

- [x] M4. Doctor and the owner's check of the Muse rung

## Acceptance criteria
- `doctor` names a missing `muse` binary and a failing `muse --version` as a failed probe, in the form used for Claude and Codex.
- The report lists the owner's checks that tests do not run: `doctor` under the service environment, a real Reasoner call, and `muse login` as the service's user.
- README.md says how to give the service a `PATH` that finds `muse`, if the probe fails only because of it.
- uv run poe check passes; unrelated failures are reported with evidence.

### M5

- [x] M5. Muse Expert rung

## Acceptance criteria
- Started only if M2 shows that a component directory cannot be written under the Expert's flags by any route; otherwise stop and report.
- A scope with a component under the system temporary directory is refused before Muse runs; components elsewhere are accepted.
- Every turn runs with `request.directory` as its working directory; the schema and prompt files are in a temporary directory inside it, removed after the turn.
- README.md says that Muse's per-workspace memory for a conversation outlives it and where it is.
- A table test fixes the argument lists for a first and a resumed turn: required flags present, `--disable-write`, `--yolo`, `--disable-sandbox` and `--disable-approval` absent, the prompt file inside the scratch directory, and the web tool the only MCP server.
- A first turn passes a fresh UUID and returns it; a resumed turn returns the stored id; a stream with a different or missing session id is a failure.
- Schema, scope, failed-run, no-terminal, non-zero-exit and timeout failures are never returned; the ladder resumes and hands off with Muse as one provider.
- The web-grant tests of X7 pass with a Muse rung in the ladder.
- README.md and docs/reference.md state the rung's limits; the report lists the docs/design.md places that must change, without editing it.
- uv run poe check passes; unrelated failures are reported with evidence.

## Historical implementation records

The entries below from Phase 0 (T0) to Phase E are historical records. They are not current guidance,
and their § numbers refer to the design before the R6 and R7 rewrites.

## Phase 0: setup

- [x] T0. Scaffold with the quality gate

## Phase A: relay

- [x] A1. Settings and instance directory
- [x] A2. Journal
- [x] A3. Signals, classification and extensions
- [x] A4. Ports, composition root and CLI (ports, Clock, bootstrap entry point, run and doctor in; lint-imports green)
- [x] A4b. Install service (`service install` writes the launchd plist or systemd unit; doctor shows a held lock as running)
- [x] A5a. Shikiru MCP link and read verbs
- [x] A5b. Shikiru commands, `start` and the contract check
- [x] A6. Event source
- [x] A6b. First sync opens pull requests that are waiting
- [x] A7. Liveness and health sources (runtime synchronizes lifecycle events before down decisions)
- [x] A8a. Loop guard and journal queries
- [x] A8b. Router
- [x] A8c. Scheduler (notice reminder eligibility registered in bootstrap)
- [x] A8d. Source cleanup and failing sources
- [x] A8e. Dispatcher and start-up recovery
- [x] A9. Product handler
- [x] A10a. Recoverable outbox
- [x] A10b. Telegram send and edit (adapter, size limits, terminal and secret refusal with notices, journaled deletion; fixtures documentation-based, see tests/fixtures/telegram/README.md)
- [x] A10c. Composition and the source-to-delivery test
- [x] A10d. Bot API transport
- [x] A11a. Inbound transport and parsing
- [x] A11a2. Durable inbound ingestion
- [x] A11b. Replies
- [ ] A11c. Polling, answers and composition
  - [x] A11c1. Polling and delivery job, unreadable-batch health signal, offline composition test
  - [x] A11c2. Delete secret inbound messages in the chat (journal the attempt first)
  - [x] A11c3. "Already resolved: … at …" from the journal (resolve op's updated_at and option label)
  - [x] A11c4. Journaled edits that remove the buttons from every copy after a later answer
- [x] A12a. Rejected, queued and command-id confirmation
- [x] A12b. Start-up reconcile and lost commands
- [x] A12c. Resolved elsewhere (after A11c4)
- [x] A13. Status, open, help and measures
- [x] A14. `/goal`

## Later

- [x] B1. Destinations with topics
- [x] B2. Topic reconcile at start-up
- [x] B3. Inbound in topics
- [x] B4. Telegram topics belong to the adapter
- [x] C1. Infrastructure handler and Retry
- [x] C2. Quota wait
- [x] C3. Engine restart
- [x] C4. Review handler
- [x] C5. Review closing
- [x] C6. Notice handler
- [x] C7. Phase C paths through the composed app
- [x] C8. Fixes from the first live run
- [x] C9. Readable messages
- [x] C10. An engine that is up again closes its signal
- [x] C11. A message in a topic is not a reply to the topic
- [x] C12. Commands answer when they have nothing to show
- [x] Phase D: Install
  - [x] D1. Reasoner spike (note removed; its constraints are in `src/shikiri_yaku/adapters/reasoner_cli.py`)
  - [x] D2. Reasoner adapters and `assess_blocker`
  - [x] D3. Ladder and the safe tool list
  - [x] D3b. Wiring, host facts, health and doctor
  - [x] D4. Names, recipes and the existence check
  - [x] D5. Install approval
    - [x] D5b. Proposal persistence and host managers
    - [x] D5c. Install action and approval message
      - [x] D5c1. Install op payload, journal port and callbacks
      - [x] D5c2. Install preparation
      - [x] D5c3. Persisted approval and outbox delivery
    - [x] D5d. Install and Decline replies
      - [x] D5d1. Conditional install decisions
      - [x] D5d2. Callback routing and origin binding
      - [x] D5d3. Install decision effects
    - [x] D5e. Composition, `/open` and end-to-end approval
      - [x] D5e1. Journaled install approval replay in `/open`
      - [x] D5e2. Production composition and end-to-end approval
  - [x] D6. Executor and resolution
  - [x] D7. Interrupted installs and measures (component removal, lost-ack, durable rejection retry)
- [x] Phase E: Hardening
  - [x] E1. Recovery of an uncertain topic creation
  - [x] E2. Drills as tests
  - [x] E3. Recording real Telegram replies
  - [x] E4. Install path hardening from the security review
  - [x] E5. Command line in Shikiru's style
  - [x] E6. A cancelled task closes its open signals
  - [x] E7. A replaced message disappears
  - [x] E8. Reconcile an answer by Shikiru's real resolution text
  - [x] E9. Every signal of a component goes to its topic
  - [x] E10. The Acknowledge button says what it does
  - [x] E11. A group may have other members
  - [x] E12. Adopt a topic that was made by hand
    - [x] E5a. Typer app, global options, product resolution, flat verbs, telegram group
    - [x] E5b. Help palette and help layout
    - [x] E5c. Doctor lines and summary, error lines, colour on a terminal only
    - [x] E5d. Stats as titled rich tables
    - [x] E5e. --json for doctor and stats
  - [x] E13. Findings from the topics documentation
  - [x] E14. No channel names in the CLI checks and the journal
  - [x] E15. `/status` and `/open` in a component topic show only that component
  - [x] E16. Several instances in one group (`shared_group`)
  - [x] E17. `service restart` command and `poe deploy`
  - [x] E18. Deploy a tagged release, roll back on failure
  - [x] E19. `doctor` checks the Shikiru version
  - [x] E20. Open-source files
  - [x] E21. CI
  - [x] E22. GitHub Release on a version tag
  - [x] E23. First-run messages and install from a release
  - [x] E24. Deploy verification waits for the service
  - [x] E25. The help test does not depend on the CI environment
  - [x] E26. The release waits for a green CI on the tagged commit
  - [x] E27. Release notes from commits
  - [x] E28. One-command release
  - [x] E29. `update --wheel` replaces `poe deploy`
  - [x] E30. `update` downloads the newest release
  - [x] E31. The version comes from the git tag
  - [x] E32. Remove `update`, the release scripts and the pins
  - [x] E33. The release workflow: check CI once, publish to PyPI
  - [x] E34. Back up the journal before a migration
  - [x] E35. A failed journal backup leaves no file that looks like a backup
  - [x] E36. The release notes name the commit and install the exact version
  - [x] E37. Propose the next version
  - [x] E38. The Release workflow starts from a button
  - [x] E39. Support every newer Shikiru, with a minimum version only
  - [x] E40. git-cliff writes the notes and the version
  - [x] E41. A daily release marked Latest
  - [x] E42. A resilient daily release
  - [x] E43. Delete record_telegram.py
  - [x] E44. The contract check runs in CI
  - [x] E45. The contract check is a job of CI; scripts live in .github/
  - [x] E46. The contract job runs with a tmux that Shikiru supports
  - [x] E47. A command no longer fails on macOS when its process group has just exited
  - [x] E48. Check the Shikiru contract every day at 01:00 UTC
  - [x] E49. The daily contract check runs only after a Shikiru release

## Planned work: tools

- [x] T-204. Add the tool port, configuration, synchronization and presentation.
- [x] T-205. Add tool answers, commands and recovery.
- [x] T-214. Fix three defects in tool answers: command replies, unreadable tools, long task confirmations.
