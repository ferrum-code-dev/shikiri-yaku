# Shikiri-yaku (仕切り役)

[![Release](https://img.shields.io/github/v/release/ferrum-code-dev/shikiri-yaku?include_prereleases)](https://github.com/ferrum-code-dev/shikiri-yaku/releases)
[![License](https://img.shields.io/github/license/ferrum-code-dev/shikiri-yaku)](https://github.com/ferrum-code-dev/shikiri-yaku/blob/main/LICENSE)
[![CI](https://github.com/ferrum-code-dev/shikiri-yaku/actions/workflows/ci.yml/badge.svg)](https://github.com/ferrum-code-dev/shikiri-yaku/actions/workflows/ci.yml)

Autonomous Operator for product development with Shikiru.

Shikiri-yaku is a small background service between a Product Owner (PO) and
[Shikiru](https://github.com/ferrum-code-dev/shikiru), which runs coding agents. When Shikiru raises
an escalation, it waits for a person. Shikiri-yaku takes that seat:

1. It watches the escalations of every Shikiru project in a product.
2. It sorts each escalation into a category and hands it to a handler.
3. The handler resolves it, or forwards it to the PO in chat (Telegram first).

Resolving can mean a retry, a wait for a quota reset, an engine restart, or an install of a missing
tool after the owner approves the exact command. Forwarding means one tap applies the answer in Shikiru.

- **Every route ends at the owner.** Anything unknown, unsure or failed is forwarded.
- **Agents propose, code acts.** The Reasoner cannot change anything. Code builds each command and
  runs it only after owner approval.
- **Shikiru is the source of truth.** Shikiri-yaku reads and commands it through MCP.
- **One instance per product,** with its own chat bot.

## Contents

- [Requirements](#requirements)
- [Install](#install)
- [Quick start](#quick-start)
- [Telegram](#telegram)
- [Chat commands](#chat-commands)
- [Approvals and automatic actions](#approvals-and-automatic-actions)
- [Service](#service)
- [Applying changes](#applying-changes)
- [Recovery](#recovery)
- [Safety and limits](#safety-and-limits)
- [Reference](#reference)
- [Contributing](#contributing)

## Requirements

- Python 3.14 and [uv](https://docs.astral.sh/uv/).
- [Shikiru](https://github.com/ferrum-code-dev/shikiru) installed as `shikiru` on `PATH`, for example
  with `uv tool install shikiru-cli`. Each component must be an existing local Shikiru project that
  `shikiru init` has set up.
- A Telegram bot token from [BotFather](https://t.me/BotFather). Keep it private. The bot uses long
  polling, so do not configure a webhook.
- Optional: local agent CLIs (`agy`, `claude`, `codex` and/or `muse`) for a Reasoner ladder.

`doctor` fails on a Shikiru older than this release's minimum, and names that minimum.

## Install

```sh
uv tool install shikiri-yaku
```

This repository holds the Python implementation and CLI. For development, see
[CONTRIBUTING.md](CONTRIBUTING.md). A service must run a release, not a checkout. See
[Applying changes](#applying-changes).

## Quick start

An instance lives at `~/.shikiri-yaku/<product>/` by default. This example uses the product `shop`.

1. Create the instance and its secrets directory:

   ```sh
   mkdir -p "$HOME/.shikiri-yaku/shop/secrets"
   ```

2. Save `$HOME/.shikiri-yaku/shop/config.toml`. Set `path` to an existing Shikiru project. Set
   `owners` to your numeric Telegram account ID.

   ```toml
   product = "shop"

   [[components]]
   name = "api"
   path = "~/src/shop-api"

   [channels.telegram]
   token_file = "secrets/telegram.token"
   owners = [123456789]
   ```

3. Put only the bot token in `secrets/telegram.token`, and keep it out of source control. It must be
   a regular file with mode `0600`:

   ```sh
   chmod 600 "$HOME/.shikiri-yaku/shop/secrets/telegram.token"
   ```

4. Check the instance, then start it in the foreground:

   ```sh
   shikiri-yaku --product shop doctor
   shikiri-yaku --product shop run
   ```

`doctor` checks the config, the token-file mode, Telegram, each Shikiru link, and any Reasoner CLI.
It contacts Telegram and Shikiru. `run` stays attached until you stop it. For a background service,
see [Service](#service).

To enable the Reasoner, add a `[reasoner]` table. See [Reasoner settings](docs/reference.md#reasoner).

To add Expert agents, set the optional `[expert]` table. Telegram needs a forum group to open an
Expert conversation. See [Expert settings](docs/reference.md#expert).

External tools can be configured by name with an adapter and its options:

```toml
[tools.example-mac]
adapter = "example"

[tools.example-mac.options]

[operator]
tool_poll_s = 5
```

Tool names follow the component naming rules and cannot duplicate a component or be `operator`.
Each adapter defines its own options. No tool adapter ships yet, so the example adapter is not
available in this build. Configured tools are checked by `doctor` and get their own forum topics.

The other configuration keys and defaults are in the [reference](docs/reference.md#configuration).

## Telegram

Only the user IDs in `channels.telegram.owners` can issue commands or press buttons.

- **Private chat:** each owner must open the bot and press **Start** first.
- **Forum group (optional):** set `group_id` to a forum supergroup. The bot must be an administrator
  with permission to manage topics, and every owner must be a member. With `[expert]`, the bot also
  needs permission to delete messages (`can_delete_messages`). By default, the group should hold only the bot and the owners, plus the
  other instances' bots in a shared group, because other members can read its messages.
  Non-owners' messages and button taps are ignored.

Several instances can share one group, each with its own bot. See
[Several instances in one group](docs/reference.md#several-instances-in-one-group). If Telegram
topics go wrong, see [Recovery](#recovery).

## Chat commands

Commands work in private chats and forum topics. Replies go to the chat and topic where the command
was sent.

| Command | What it does |
| --- | --- |
| `/status` | Shows one line per component, those that need attention first: engine state, running count, items waiting for you and exhausted quotas. |
| `/details` | Shows every running, queued and escalated task, each agent's quota with its reset time, and why a component is down or unreachable. |
| `/pending` | Re-shows open questions and pending approvals. |
| `/help` | Lists the commands. Free text also returns this list, except in a tool topic. |
| `/submit <component> <request>` | Submits a request to that component's Shikiru project. |
| `/tool <name> <text>` | Sends a command to a configured tool. |
| `/expert <question>` | Opens an Expert conversation and answers the question. |
| `/admin <question>` | Opens an admin conversation, for admins listed in `[admin]`. The chat is not private. |

In a Telegram forum group, each component has its own topic. Write `/submit <request>` in that
component's topic to scope it:

```text
/submit api Add CSV export to the reports page
```

The request goes to Shikiru as written. If the outcome is uncertain, the bot offers **Submit again**
and never retries on its own. Check the Shikiru project before you tap it, because the first request
may have been accepted. Details are in [Request outcomes](docs/reference.md#request-outcomes).

A configured tool has its own topic. Plain text in that topic sends a command to the tool;
`/status`, `/details` and `/pending` cover that tool. An uncertain tool command is never retried
automatically; check the tool before sending it again.

### `/expert`

- **Scope:** in a Telegram component topic, the Expert sees that component. In General, it sees all
  components.
- **Shared groups:** an unaddressed `/expert` in General gets a button from each Expert. Tap one, or
  write `/expert@bot <question>`.
- **Expert conversation:** in Telegram, each conversation has its own topic; each message there is
  a follow-up turn. `/effort [level]`, `/summarize` and `/help` work there. `/close` or closing the
  topic in Telegram ends the conversation.
- **Files:** a photo or document sent in an Expert conversation is a turn. Its caption, if any, comes with
  the file's absolute path, which the Expert reads. The Expert names in each task only the files that
  task needs. Files over 20 MB, the Bot API's download limit, are not saved and get a notice. A caption with a secret is refused, and its file is not
  downloaded. Files sent outside Expert conversations, and files from other users, are ignored. The
  contents of attached files and rendered pictures are not searched for secrets, and group members can see them.
- **Sketches:** any Expert agent can answer a picture request with a self-contained SVG, which is
  rendered as a PNG, sent to the conversation and kept with its files for later tasks. Drawings
  must use basic shapes and text without external references, stay within 100,000 bytes and 2,048
  pixels per dimension, and pass the secret screen. A refused or failed drawing gets a notice;
  the reply and tasks are still delivered. Generating the SVG is part of the Expert turn's timeout.
- **Task proposals:** **Submit all**, **Reject all** and **View all** appear after the proposed tasks
  are listed, and each task lists the names of its files. **View all** sends each task in full,
  grouped by component and numbered as in the list, and submits nothing; a long task continues in
  further messages. Each proposal submits at most once. **Submit all**
  copies only the files its tasks name to `task_files/` in the instance directory, and each task
  names the absolute paths of its own copies. If a copy fails or a named file is gone, nothing is
  submitted. The copies are never deleted; the conversation's own files are deleted when it ends.
- **Restarts and uncertain conversations:** an interrupted turn is not repeated. If conversation
  creation is uncertain, ask again.

Details are in [Chat commands](docs/reference.md#chat-commands) and
[Task proposals](docs/reference.md#task-proposals). Check Shikiru before you resubmit a task.

## Approvals and automatic actions

An escalation arrives with its question and the choices Shikiru offers. Tap a choice to apply it.
Open questions are reminded after 4 hours, then every 24 hours.

**Install approvals** show the tool, the exact command and its effect. Code builds the install
command from a fixed recipe, such as `uv tool install` or `brew install`. **Install**
runs that exact command on the Operator host, and only after you tap it. **Decline** runs nothing.
Approvals expire after 24 hours. After Install or Decline the approval message is edited to
remove its buttons and show the outcome; a failed edit leaves the buttons but the op still wins.

In an admin conversation, the Expert may propose a command for a listed admin to approve or
decline. **Run** executes the exact command as the service user on the host. Review it and its
effects before approving; the group can read the command and its output. `doctor` fails its
*admin sudo* check when the service user can run `sudo` without a password, since an approved
command would then run as root. Whether the service user may use `sudo` is host configuration.

The Operator acts on its own only in these cases. Everything else reaches you as a question:

- **Agent and integration errors:** retried a limited number of times per day, then forwarded.
- **Quota exhausted:** retried after the reset, if the reset is within 24 hours. Otherwise forwarded.
- **Engine down:** the bot asks Shikiru to start the engine, up to one restart per component per hour.
- **Missing tool:** installed only after you tap **Install**.
- **Pull requests, finished work and health:** the bot posts notices. The Operator never merges,
  comments on or reviews a pull request.

Full rules are in [Automatic actions](docs/reference.md#automatic-actions).

## Service

After you install the command and create a valid instance, run:

```sh
shikiri-yaku --product shop service install
```

This writes a per-product service unit and starts it, replacing the running service on repeat installs.
Stop any other process holding the instance lock, such as a foreground `run`, first. The unit uses
the `PATH` of the shell that ran the command, so `shikiru` and the Reasoner CLIs are found.

A service manager starts with a smaller `PATH` than a terminal. If a configured agent CLI is in a
directory the service does not have (Homebrew on Apple silicon uses `/opt/homebrew/bin`),
`doctor` passes in a terminal but the service cannot run that rung. Run `service install` again from
a shell whose `PATH` includes that directory; the unit takes that `PATH` and the service restarts
with it.

On macOS the unit is a LaunchAgent; on Linux it is a user service. Start and stop it with:

```sh
shikiri-yaku --product shop service start
shikiri-yaku --product shop service stop
```

`service stop` returns once the service has stopped. On macOS it unloads the LaunchAgent and returns
once launchd no longer holds it. A stopped service stays down until you run `service start` or
`service restart`, or log in again.

To stop the service and remove its unit, run `service uninstall`. It keeps `config.toml`, the token file, the journal and its backups:

```sh
shikiri-yaku --product shop service uninstall
```

Logs, status and rewritten units are covered in [Service](docs/reference.md#service).

## Applying changes

A running service reads its code and `config.toml` only when it starts.

- **After a config change:** run `shikiri-yaku service restart`.
- **After a code change:** the owner runs the Release workflow, as
  [CONTRIBUTING.md](CONTRIBUTING.md#releasing) describes. Then, on each host:

  ```sh
  uv tool upgrade shikiri-yaku
  shikiri-yaku service restart
  ```

- **Never use `--editable`.** The service would follow unreviewed checkout changes.
- **Rollback** installs an older version with `uv tool install shikiri-yaku==<version>`, then restarts.
  It restores code, not data. See [Rolling back](docs/reference.md#rolling-back).

## Recovery

- **Restart:** the journal survives restarts. The Operator checks Shikiru and the host before it
  resumes interrupted work. An install that was already issued never runs twice.
- **Uncertain Telegram topic:** check the forum yourself. Then adopt the topic's thread ID, or forget
  the uncertain row if no topic was created:

  ```sh
  shikiri-yaku --product shop telegram adopt api 123
  shikiri-yaku --product shop telegram forget api
  ```

  Details are in [Topic recovery](docs/reference.md#topic-recovery).
- **Diagnostics:** `doctor` checks the setup, and `stats` reads the local journal. A foreground `run`
  needs the service stopped first, because both use the instance lock.

More cases, including engine-down signals and clean stops, are in
[Recovery](docs/reference.md#recovery).

## Safety and limits

- The bot sends Shikiru's question, choices, task and component names, and handler notes to Telegram.
  Group members can read posts, including non-owners when `allow_other_members = true`. Only owners
  can act.
- Components must be local Shikiru project directories. Telegram is the only chat channel.
- The Reasoner is optional. Without it, or when every rung fails, escalations go to the PO.
- An `agy` Reasoner rung runs no tool but its answer: a workspace `PreToolUse` hook default-denies
  every tool call and allows only the terminal answer step, so it cannot read files, search the web
  or run commands; `permissions.deny` rules (`command(*)`, `write_file(*)`, `read_file(*)`,
  `read_url(*)`, `execute_url(*)`) stand behind the hook as defence in depth. An `agy` Expert rung
  (`AgyExpert`) reuses the same hook pattern per turn with a default-deny allowlist (the answer
  step, file reads, one plain `ls`, `grep` or `find` call without shell metacharacters, and the Operator's
  `expert-web`/`web_fetch` call), a per-turn
  `expert-web` plugin, `--conversation` resume, `--effort` and one `--add-dir` per component in
  scope; its `permissions.deny` rules cover `write_file(*)`, `read_url(*)` and `execute_url(*)`. The built-in `generate_image` stays denied, and sketches come from
  `ExpertAnswer.image` as for every other adapter. The Expert's read scope is an instruction
  rather than a boundary, because agy can read any file your user account can read. agy fails
  open when the hook times out, crashes or prints invalid output, and web search has no
  permission rule, so injected text could then send readable local files out or run commands; it keeps each
  Expert conversation under `~/.gemini/antigravity-cli/` and reads your own user settings and MCP
  servers. Reasoner rung conversations are removed after each call, and an Expert conversation is removed
  when the Operator's conversation ends or is replaced, with `agy conversations clean --yes` on a
  best-effort basis.
  See the [reference](docs/reference.md#reasoner-agy).
- Codex and Muse Reasoner rungs can read any file your user account can read. A Muse Expert rung
  can also read any such file. It cannot write components outside the system temporary directory;
  its protection is the workspace boundary and the absent shell. Components under the system
  temporary directory are refused.

Local state, data flow and all limits are in the [reference](docs/reference.md#local-state).

## Reference

The [reference](docs/reference.md) covers:

- [Configuration](docs/reference.md#configuration) and every setting and default
- [Command line](docs/reference.md#command-line), including [JSON output](docs/reference.md#json-output)
- [Telegram](docs/reference.md#telegram), [several instances](docs/reference.md#several-instances-in-one-group) and [topic recovery](docs/reference.md#topic-recovery)
- [Questions, approvals and reminders](docs/reference.md#questions-approvals-and-reminders)
- [Service](docs/reference.md#service), [applying changes](docs/reference.md#applying-changes) and [recovery](docs/reference.md#recovery)
- [Local state](docs/reference.md#local-state) and [limits](docs/reference.md#limits)

## Contributing

A change needs the offline quality gate to pass:

```sh
uv run poe check
```

Run `uv run poe fix` first to format the code. The gate uses fakes and local fixtures, not a live
Telegram bot or agent CLI. [CONTRIBUTING.md](CONTRIBUTING.md) covers how to propose a change, the
architecture and safety rules, and the release process.
